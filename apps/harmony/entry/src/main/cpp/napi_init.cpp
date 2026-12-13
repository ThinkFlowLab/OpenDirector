#include "napi/native_api.h"
#include "probe_runner.h"
#include "host_supervisor.h"
#include <algorithm>
#include <atomic>
#include <new>
#ifdef OPENDIRECTOR_DEVELOPMENT_DIAGNOSTICS
#include <deque>
#include <mutex>
#include "diagnostics_runner.h"
#endif
namespace {
std::atomic_bool linkRunning{false},linkCancelled{false};
hnp::HostSupervisor host;
struct Job {napi_async_work work=nullptr;napi_deferred deferred=nullptr;std::string config,filesDir;hnp::Result result;};
void String(napi_env env,napi_value object,const char *key,const std::string &text){napi_value value;napi_create_string_utf8(env,text.c_str(),text.size(),&value);napi_set_named_property(env,object,key,value);}
void Int(napi_env env,napi_value object,const char *key,int number){napi_value value;napi_create_int32(env,number,&value);napi_set_named_property(env,object,key,value);}
void Bool(napi_env env,napi_value object,const char *key,bool flag){napi_value value;napi_get_boolean(env,flag,&value);napi_set_named_property(env,object,key,value);}
void Reject(napi_env env,napi_deferred deferred,const char *text){napi_value message,error;napi_create_string_utf8(env,text,NAPI_AUTO_LENGTH,&message);napi_create_error(env,nullptr,message,&error);napi_reject_deferred(env,deferred,error);}
bool ReadString(napi_env env,napi_value value,std::string &out,size_t max){
    napi_valuetype type;size_t size=0;
    if(napi_typeof(env,value,&type)!=napi_ok||type!=napi_string||napi_get_value_string_utf8(env,value,nullptr,0,&size)!=napi_ok||size>max)return false;
    std::vector<char> buffer(size+1);size_t copied=0;
    if(napi_get_value_string_utf8(env,value,buffer.data(),buffer.size(),&copied)!=napi_ok||copied!=size)return false;
    out.assign(buffer.data(),copied);return out.find('\0')==std::string::npos;
}
void Execute(napi_env,void *raw){
    auto *job=static_cast<Job*>(raw);
    try{job->result=hnp::RunPythonLink(job->config,job->filesDir,[](const std::string&){},linkCancelled);}
    catch(...){job->result.stage="native-exception";}
    std::fill(job->config.begin(),job->config.end(),'\0');job->config.clear();
}
void Complete(napi_env env,napi_status status,void *raw){
    auto *job=static_cast<Job*>(raw);linkRunning.store(false);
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
napi_value StartJob(napi_env env,napi_callback_info info){
    auto &active=linkRunning;
    auto &cancel=linkCancelled;
    size_t argc=2;napi_value argv[2];
    if(napi_get_cb_info(env,info,&argc,argv,nullptr,nullptr)!=napi_ok||argc!=2){napi_throw_type_error(env,nullptr,"Expected request JSON and application filesDir");return nullptr;}
    std::string config,work;
    if(!ReadString(env,argv[0],config,40000)||!ReadString(env,argv[1],work,4096)){
        napi_throw_type_error(env,nullptr,"Invalid request arguments");return nullptr;
    }
    if(active.exchange(true)){napi_throw_error(env,nullptr,"Another host link request is active");return nullptr;}
    cancel.store(false);
    auto *job=new(std::nothrow)Job();
    if(!job){active.store(false);napi_throw_error(env,nullptr,"Out of memory");return nullptr;}
    job->config=std::move(config);job->filesDir=std::move(work);
    napi_value promise,name;
    if(napi_create_promise(env,&job->deferred,&promise)!=napi_ok){active.store(false);delete job;return nullptr;}
    napi_create_string_utf8(env,"OpenDirectorHostLink",NAPI_AUTO_LENGTH,&name);
    if(napi_create_async_work(env,nullptr,name,Execute,Complete,job,&job->work)!=napi_ok){
        Reject(env,job->deferred,"Cannot create worker");active.store(false);delete job;return promise;
    }
    if(napi_queue_async_work(env,job->work)!=napi_ok){
        Reject(env,job->deferred,"Cannot queue worker");napi_delete_async_work(env,job->work);active.store(false);delete job;
    }
    return promise;
}
napi_value Link(napi_env env,napi_callback_info info){return StartJob(env,info);}
#ifdef OPENDIRECTOR_DEVELOPMENT_DIAGNOSTICS
#include "diagnostics_napi.inc"
#endif
napi_value HostRead(napi_env env,napi_callback_info){
    const auto state=host.Read();napi_value object;napi_create_object(env,&object);
    String(env,object,"state",state.state);String(env,object,"statusJson",state.statusJson);String(env,object,"code",state.code);
    String(env,object,"startupJson",state.startupJson);String(env,object,"livenessJson",state.livenessJson);String(env,object,"probeJson",state.probeJson);String(env,object,"startupPhase",state.startupPhase);
    Int(env,object,"startupElapsedMs",state.startupElapsedMs);Int(env,object,"phaseElapsedMs",state.phaseElapsedMs);
    Bool(env,object,"running",state.running);Int(env,object,"exitCode",state.exitCode);Int(env,object,"signal",state.signal);Int(env,object,"nativeError",state.nativeError);
    return object;
}
napi_value HostStart(napi_env env,napi_callback_info info){
    size_t argc=2;napi_value argv[2];std::string config,files;
    if(napi_get_cb_info(env,info,&argc,argv,nullptr,nullptr)!=napi_ok||argc!=2||
        !ReadString(env,argv[0],config,40000)||!ReadString(env,argv[1],files,4096)){
        napi_throw_type_error(env,nullptr,"Invalid host configuration");return nullptr;
    }
    if(!host.Start(config,files)){napi_throw_error(env,nullptr,"Host launch rejected; inspect existing host state");return nullptr;}
    return HostRead(env,info);
}
napi_value HostStop(napi_env env,napi_callback_info info){linkCancelled.store(true);host.Stop();return HostRead(env,info);}
void EnvironmentCleanup(void*){
#ifdef OPENDIRECTOR_DEVELOPMENT_DIAGNOSTICS
    cancelled.store(true);
#endif
    linkCancelled.store(true);host.Stop();
}
napi_value Init(napi_env env,napi_value exports){
    napi_property_descriptor properties[]={
        {"runHostLink",nullptr,Link,nullptr,nullptr,nullptr,napi_default,nullptr},
        {"startHost",nullptr,HostStart,nullptr,nullptr,nullptr,napi_default,nullptr},
        {"readHost",nullptr,HostRead,nullptr,nullptr,nullptr,napi_default,nullptr},
        {"stopHost",nullptr,HostStop,nullptr,nullptr,nullptr,napi_default,nullptr}};
    napi_add_env_cleanup_hook(env,EnvironmentCleanup,nullptr);
    napi_define_properties(env,exports,4,properties);
#ifdef OPENDIRECTOR_DEVELOPMENT_DIAGNOSTICS
    AddDiagnosticExports(env,exports);
#endif
    return exports;
}
}
static napi_module module={1,0,nullptr,Init,"opendirectorprobe",nullptr,{0}};
extern "C" __attribute__((constructor)) void RegisterOpenDirectorProbeModule(){napi_module_register(&module);}
