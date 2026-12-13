// Development-only NAPI observation entry; uses the shared process runner.
std::atomic_bool running{false},cancelled{false};
std::mutex queueMutex;
std::deque<std::string> events;
struct DiagnosticJob {napi_async_work work=nullptr;napi_deferred deferred=nullptr;std::string config,filesDir;hnp::Result result;};
void Push(const std::string &line){std::lock_guard<std::mutex> lock(queueMutex);if(events.size()>=256)events.pop_front();events.push_back(line);}
void DiagnosticExecute(napi_env,void *raw){
    auto *job=static_cast<DiagnosticJob*>(raw);
    try{job->result=hnp::RunPython(job->config,job->filesDir,Push,cancelled);}
    catch(...){job->result.stage="native-exception";}
    std::fill(job->config.begin(),job->config.end(),'\0');job->config.clear();
}
void DiagnosticComplete(napi_env env,napi_status status,void *raw){
    auto *job=static_cast<DiagnosticJob*>(raw);running.store(false);
    if(status!=napi_ok)Reject(env,job->deferred,"Native task cancelled");
    else{
        const auto &r=job->result;napi_value object;napi_create_object(env,&object);
        Bool(env,object,"ok",r.ok);Bool(env,object,"cancelled",r.cancelled);Bool(env,object,"timedOut",r.timedOut);Bool(env,object,"truncated",r.truncated);
        String(env,object,"stage",r.stage);String(env,object,"path",r.path);String(env,object,"output",r.output);String(env,object,"errorOutput",r.errorOutput);
        Int(env,object,"exitCode",r.exitCode);Int(env,object,"signal",r.signal);Int(env,object,"nativeError",r.nativeError);Int(env,object,"elapsedMs",r.elapsedMs);
        napi_resolve_deferred(env,job->deferred,object);
    }
    napi_delete_async_work(env,job->work);delete job;
}
napi_value StartDiagnostics(napi_env env,napi_callback_info info){
    auto &active=running;
    auto &cancel=cancelled;
    size_t argc=2;napi_value argv[2];
    if(napi_get_cb_info(env,info,&argc,argv,nullptr,nullptr)!=napi_ok||argc!=2){napi_throw_type_error(env,nullptr,"Expected request JSON and application filesDir");return nullptr;}
    std::string config,work;
    if(!ReadString(env,argv[0],config,40000)||!ReadString(env,argv[1],work,4096)){
        napi_throw_type_error(env,nullptr,"Invalid request arguments");return nullptr;
    }
    if(active.exchange(true)){napi_throw_error(env,nullptr,"Another diagnostic run is active");return nullptr;}
    cancel.store(false);{std::lock_guard<std::mutex> lock(queueMutex);events.clear();}
    auto *job=new(std::nothrow)DiagnosticJob();
    if(!job){active.store(false);napi_throw_error(env,nullptr,"Out of memory");return nullptr;}
    job->config=std::move(config);job->filesDir=std::move(work);
    napi_value promise,name;
    if(napi_create_promise(env,&job->deferred,&promise)!=napi_ok){active.store(false);delete job;return nullptr;}
    napi_create_string_utf8(env,"OpenDirectorRuntimeDiagnostics",NAPI_AUTO_LENGTH,&name);
    if(napi_create_async_work(env,nullptr,name,DiagnosticExecute,DiagnosticComplete,job,&job->work)!=napi_ok){
        Reject(env,job->deferred,"Cannot create worker");active.store(false);delete job;return promise;
    }
    if(napi_queue_async_work(env,job->work)!=napi_ok){
        Reject(env,job->deferred,"Cannot queue worker");napi_delete_async_work(env,job->work);active.store(false);delete job;
    }
    return promise;
}
napi_value Take(napi_env env,napi_callback_info){
    std::deque<std::string> batch;{std::lock_guard<std::mutex> lock(queueMutex);batch.swap(events);}
    napi_value array;napi_create_array_with_length(env,batch.size(),&array);uint32_t index=0;
    for(const auto &line:batch){napi_value item;napi_create_string_utf8(env,line.c_str(),line.size(),&item);napi_set_element(env,array,index++,item);}
    return array;
}
napi_value Cancel(napi_env env,napi_callback_info){const bool active=running.load();if(active)cancelled.store(true);napi_value result;napi_get_boolean(env,active,&result);return result;}
void AddDiagnosticExports(napi_env env,napi_value exports){
    napi_property_descriptor properties[]={
        {"runDiagnostics",nullptr,StartDiagnostics,nullptr,nullptr,nullptr,napi_default,nullptr},
        {"takeEvents",nullptr,Take,nullptr,nullptr,nullptr,napi_default,nullptr},
        {"cancelDiagnostics",nullptr,Cancel,nullptr,nullptr,nullptr,napi_default,nullptr}};
    napi_define_properties(env,exports,3,properties);
}
