#include "probe_runner.h"
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;
namespace hnp {
namespace {
constexpr size_t MAX_OUTPUT = 524288;
constexpr size_t MAX_LINE = 8192;
void Close(int fd) { if (fd >= 0) close(fd); }
bool SetFlags(int fd, bool nonblocking) {
    return fcntl(fd, F_SETFD, FD_CLOEXEC) != -1 && (!nonblocking || fcntl(fd, F_SETFL, O_NONBLOCK) != -1);
}
bool MakePipe(int fds[2]) {
    return pipe(fds) == 0 && SetFlags(fds[0], true) && SetFlags(fds[1], false);
}
void Drain(int fd, std::string &out, bool &truncated, std::string *pending, bool *lineOverflow, const LineCallback &onLine, bool rolling = false) {
    char data[4096]; size_t budget = 65536;
    while (budget) {
        const ssize_t n = read(fd, data, sizeof(data));
        if (n > 0) {
            const size_t size = static_cast<size_t>(n), room = MAX_OUTPUT - out.size();
            if (rolling && size > room) out.erase(0, size-room);
            out.append(data, rolling ? size : (size < room ? size : room));
            if (!rolling && size > room) truncated = true;
            budget = size < budget ? budget-size : 0;
            if (pending) for(ssize_t i=0;i<n;++i) {
                if(data[i]=='\n') {
                    if(!*lineOverflow && !pending->empty())onLine(*pending);
                    pending->clear(); *lineOverflow=false;
                } else if(pending->size()<MAX_LINE)pending->push_back(data[i]);
                else { *lineOverflow=true; truncated=true; }
            }
        } else if(n<0 && errno==EINTR)continue;
        else break;
    }
}
std::vector<std::string> Environment(const std::string &root,const std::string &work) {
    std::vector<std::string> env;
    for(char **p=environ;p&&*p;++p) {
        const std::string v(*p);
        if(v.rfind("PYTHON",0)==0||v.rfind("LD_",0)==0||v.rfind("HOME=",0)==0||v.rfind("TMPDIR=",0)==0)continue;
        env.push_back(v);
    }
    for(const std::string &v : {"PYTHONHOME="+root,"PYTHONPATH="+root+"/app:"+root+"/app/vendor:"+root+"/lib/python3.12:"+root+"/lib/python3.12/lib-dynload",
        "LD_LIBRARY_PATH="+root+"/lib","HOME="+work,"TMPDIR="+work})env.push_back(v);
    env.emplace_back("PYTHONUTF8=1");env.emplace_back("PYTHONIOENCODING=utf-8");
    env.emplace_back("PYTHONDONTWRITEBYTECODE=1");env.emplace_back("PYTHONNOUSERSITE=1");
    return env;
}
}
Result RunProcess(const std::string &path,const std::vector<std::string> &arguments,
    const std::vector<std::string> &environment,const std::string &workDir,const std::string &input,
    const LineCallback &onLine,const std::atomic_bool &cancel,int timeoutMs,ProcessPolicy policy) {
    Result r;r.path=path;
    if(cancel.load()){r.cancelled=true;r.stage="cancelled";return r;}
    const auto start=std::chrono::steady_clock::now();struct stat st {};
    if(stat(path.c_str(),&st)!=0){r.nativeError=errno;return r;}
    if(!S_ISREG(st.st_mode)){r.nativeError=EINVAL;return r;}
    if(access(path.c_str(),X_OK)!=0){r.nativeError=errno;return r;}
    std::vector<char*> argv,envp;argv.push_back(const_cast<char*>(path.c_str()));
    for(const auto &arg:arguments){argv.push_back(const_cast<char*>(arg.c_str()));}
    argv.push_back(nullptr);
    for(const auto &value:environment){envp.push_back(const_cast<char*>(value.c_str()));}
    envp.push_back(nullptr);
    int out[2]={-1,-1},err[2]={-1,-1},launch[2]={-1,-1},in[2]={-1,-1};
    auto cleanup=[&](){for(int fd:{out[0],out[1],err[0],err[1],launch[0],launch[1],in[0],in[1]})Close(fd);};
    r.stage="pipe";
    if(!MakePipe(out)||!MakePipe(err)||!MakePipe(launch)||socketpair(AF_UNIX,SOCK_STREAM,0,in)!=0||!SetFlags(in[0],true)||!SetFlags(in[1],false)){
        r.nativeError=errno;cleanup();return r;
    }
    r.stage="fork";const pid_t pid=fork();
    if(pid<0){r.nativeError=errno;cleanup();return r;}
    if(pid==0){
        close(out[0]);close(err[0]);close(launch[0]);close(in[0]);
        if(chdir(workDir.c_str())!=0||dup2(in[1],STDIN_FILENO)==-1||dup2(out[1],STDOUT_FILENO)==-1||dup2(err[1],STDERR_FILENO)==-1){
            const int code=errno;(void)write(launch[1],&code,sizeof(code));_exit(127);
        }
        close(in[1]);close(out[1]);close(err[1]);
        execve(path.c_str(),argv.data(),envp.data());
        const int code=errno;(void)write(launch[1],&code,sizeof(code));_exit(127);
    }
    Close(out[1]);out[1]=-1;Close(err[1]);err[1]=-1;Close(launch[1]);launch[1]=-1;Close(in[1]);in[1]=-1;
    r.stage="running";bool waited=false,inputClosed=false,inputFailed=false,lineOverflow=false;
    size_t sent=0;int status=0;std::string pending;
    bool terminating=false;auto terminateAt=start;
    const auto deadline=start+std::chrono::milliseconds(timeoutMs);
    while(!waited){
        Drain(out[0],r.output,r.truncated,&pending,&lineOverflow,onLine,policy.keepInputOpen);
        Drain(err[0],r.errorOutput,r.truncated,nullptr,nullptr,onLine,policy.keepInputOpen);
        pid_t value=waitpid(pid,&status,WNOHANG);
        if(value==pid){waited=true;break;}
        if(value<0&&errno!=EINTR){r.nativeError=errno;r.stage="wait";break;}
        if(!inputClosed){
            if(sent<input.size()){
                const ssize_t n=send(in[0],input.data()+sent,input.size()-sent,MSG_NOSIGNAL|MSG_DONTWAIT);
                if(n>0)sent+=static_cast<size_t>(n);
                else if(n<0&&errno!=EAGAIN&&errno!=EWOULDBLOCK&&errno!=EINTR){r.nativeError=errno;inputFailed=true;}
            }
            if(sent==input.size()||inputFailed){
                if(!policy.keepInputOpen||inputFailed)shutdown(in[0],SHUT_WR);
                inputClosed=true;
            }
        }
        const bool stop=cancel.load();
        const auto now=std::chrono::steady_clock::now();
        if(!terminating && (stop||inputFailed||(timeoutMs>0&&now>=deadline))){
            r.cancelled=stop;r.timedOut=!stop&&!inputFailed;
            if(policy.gracefulStopMs>0){
                kill(pid,SIGTERM);terminating=true;terminateAt=now+std::chrono::milliseconds(policy.gracefulStopMs);
            }
        }
        if((terminating&&now>=terminateAt)||(!terminating&&(stop||inputFailed||(timeoutMs>0&&now>=deadline)))){
            kill(pid,SIGKILL);do{value=waitpid(pid,&status,0);}while(value<0&&errno==EINTR);
            waited=value==pid;if(!waited)r.nativeError=errno;break;
        }
        pollfd events[3]={{out[0],POLLIN,0},{err[0],POLLIN,0},{inputClosed?-1:in[0],POLLOUT,0}};
        (void)poll(events,3,30);
    }
    Drain(out[0],r.output,r.truncated,&pending,&lineOverflow,onLine,policy.keepInputOpen);
    Drain(err[0],r.errorOutput,r.truncated,nullptr,nullptr,onLine,policy.keepInputOpen);
    if(!pending.empty()&&!lineOverflow)onLine(pending);
    int execError=0;ssize_t n;do{n=read(launch[0],&execError,sizeof(execError));}while(n<0&&errno==EINTR);
    if(waited){
        if(WIFEXITED(status))r.exitCode=WEXITSTATUS(status);else if(WIFSIGNALED(status))r.signal=WTERMSIG(status);
        r.stage=r.cancelled?"cancelled":(r.timedOut?"timeout":(inputFailed?"input":"finished"));
    }
    if(n==sizeof(execError)){r.nativeError=execError;r.stage="exec";}
    cleanup();
    r.elapsedMs=static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count());
    r.ok=r.stage=="finished"&&r.exitCode==0&&r.signal==0&&!r.truncated;
    return r;
}
static Result RunApplication(const std::string &config,const std::string &work,const LineCallback &onLine,const std::atomic_bool &cancel,bool host,const char *entry,int timeoutMs=15000){
    Result r;r.stage="arguments";struct stat st {};
    if(config.empty()||config.size()>40000||work.rfind("/data/storage/",0)!=0||work.find("..")!=std::string::npos||
        work.find('\0')!=std::string::npos||work.size()>4096||stat(work.c_str(),&st)!=0||!S_ISDIR(st.st_mode)){
        r.nativeError=EINVAL;return r;
    }
    std::vector<std::string> roots;const char *home=std::getenv("HNP_PRIVATE_HOME");
    if(home&&home[0]=='/'&&std::strlen(home)<2048&&!std::strchr(home,':'))roots.emplace_back(home);
    roots.emplace_back("/data/app");r.stage="locate";
    for(const auto &base:roots){
        const std::string root=base+"/opendirectorruntime.org/opendirectorruntime_0.32.7";
        r.path=root+"/bin/python3.12";
        if(stat(r.path.c_str(),&st)!=0){r.nativeError=errno;continue;}
        return RunProcess(r.path,{"-s","-S","-B","-u",root+"/app/"+entry,work},Environment(root,work),work,config+(host?"\n":""),onLine,cancel,host?0:timeoutMs,host?ProcessPolicy{true,8000}:ProcessPolicy{});
    }
    return r;
}
#ifdef OPENDIRECTOR_DEVELOPMENT_DIAGNOSTICS
#include "diagnostics_runner.inc"
#endif
Result RunPythonLink(const std::string &config,const std::string &work,const LineCallback &line,const std::atomic_bool &cancel){
    return RunApplication(config,work,line,cancel,false,"runtime_link.py");
}
Result RunPythonHost(const std::string &config,const std::string &work,const LineCallback &line,const std::atomic_bool &cancel){
    return RunApplication(config,work,line,cancel,true,"runtime_host.py");
}
}
