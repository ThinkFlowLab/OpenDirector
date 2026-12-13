#include "host_supervisor.h"
#include <algorithm>
#include <utility>
#include <fcntl.h>
#include <unistd.h>
#include <cstdio>

namespace {
std::string JsonString(const std::string &input){
    std::string output="\"";const char *hex="0123456789abcdef";
    for(unsigned char c:input){if(c=='"'||c=='\\'){output+='\\';output+=c;}
        else if(c<32){output+="\\u00";output+=hex[c>>4];output+=hex[c&15];}else output+=c;}
    return output+'"';
}
void SaveExit(const std::string &files,const hnp::HostSnapshot &s){
    // Called only after the owned Python process has returned and been reaped.
    // Never persist config, stdout/stderr or the discovery bearer token.
    const std::string path=files+"/opendirector-host-exit.json",temp=path+".tmp";
    const auto at=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
    const std::string data="{\"schemaVersion\":1,\"observedAtMs\":"+std::to_string(at)+",\"state\":"+JsonString(s.state)+
        ",\"code\":"+JsonString(s.code)+",\"running\":false,\"exitCode\":"+std::to_string(s.exitCode)+
        ",\"signal\":"+std::to_string(s.signal)+",\"nativeError\":"+std::to_string(s.nativeError)+",\"statusJson\":"+JsonString(s.statusJson)+"}\n";
    const int fd=open(temp.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW|O_CLOEXEC,0600);if(fd<0)return;
    size_t offset=0;while(offset<data.size()){const auto n=write(fd,data.data()+offset,data.size()-offset);if(n<=0){close(fd);unlink(temp.c_str());return;}offset+=n;}
    const bool synced=fsync(fd)==0;close(fd);if(!synced||rename(temp.c_str(),path.c_str())!=0){unlink(temp.c_str());return;}
    const int directory=open(files.c_str(),O_RDONLY|O_DIRECTORY|O_CLOEXEC);if(directory>=0){fsync(directory);close(directory);}
}
}

namespace hnp {
HostSupervisor::HostSupervisor(Launcher launcher,int readyMs,int heartbeatMs,StartupPolicy startup)
    :launcher_(std::move(launcher)),readyMs_(readyMs),heartbeatMs_(heartbeatMs),startup_(startup){}
HostSupervisor::~HostSupervisor(){Stop();if(worker_.joinable())worker_.join();}
bool HostSupervisor::Start(const std::string &config,const std::string &files){
    std::lock_guard<std::mutex> lock(mutex_);
    if(snapshot_.running)return config_==config && files_==files;
    if(worker_.joinable())worker_.join(); // Previous worker has already published its final state.
    config_=config;files_=files;cancel_.store(false);
    snapshot_=HostSnapshot{};snapshot_.state="starting";snapshot_.running=true;
    lastSeen_=startedAt_=phaseStartedAt_=std::chrono::steady_clock::now();phase_=0;startupComplete_=false;
    try{worker_=std::thread(&HostSupervisor::Run,this,config,files);}
    catch(...){snapshot_.state="failed";snapshot_.running=false;snapshot_.code="HOST_THREAD_FAILED";return false;}
    return true;
}
void HostSupervisor::Stop(){
    std::lock_guard<std::mutex> lock(mutex_);
    if(snapshot_.running){if(snapshot_.code.empty())snapshot_.state="stopping";cancel_.store(true);}
}
HostSnapshot HostSupervisor::Read(){
    std::lock_guard<std::mutex> lock(mutex_);auto result=snapshot_;
    if(snapshot_.running && !startupComplete_){const auto now=std::chrono::steady_clock::now();
        result.startupElapsedMs=std::chrono::duration_cast<std::chrono::milliseconds>(now-startedAt_).count();
        result.phaseElapsedMs=std::chrono::duration_cast<std::chrono::milliseconds>(now-phaseStartedAt_).count();}
    return result;
}
void HostSupervisor::Run(std::string config,std::string files){
    std::atomic_bool finished{false};
    std::thread watchdog([&](){
        auto dispatched=std::chrono::steady_clock::now();
        auto resumeUntil=dispatched;
        while(!finished.load()){
            {std::lock_guard<std::mutex> lock(mutex_);
             const auto now=std::chrono::steady_clock::now();
             const auto gap=now-dispatched;dispatched=now;
             // A stopped/frozen owner cannot drain the child's liveness pipe.
             // Give resumed I/O one bounded heartbeat interval to catch up;
             // this does not publish ready or manufacture a liveness response.
             if(gap>std::chrono::milliseconds(std::max(250,std::min(heartbeatMs_,1000))) && !cancel_.load()){
                 if(snapshot_.state=="starting"){
                     const auto paused=gap-std::chrono::milliseconds(50);
                     startedAt_=std::min(now,startedAt_+paused);
                     phaseStartedAt_=std::min(now,phaseStartedAt_+paused);
                 }else if(snapshot_.state=="ready")resumeUntil=now+std::chrono::milliseconds(heartbeatMs_);
             }
             const auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(now-lastSeen_).count();
             const auto total=std::chrono::duration_cast<std::chrono::milliseconds>(now-startedAt_).count();
             const auto phaseTime=std::chrono::duration_cast<std::chrono::milliseconds>(now-phaseStartedAt_).count();
             const bool starting=snapshot_.state=="starting";
             std::string failure;
             if(starting){
                 const int limit=phase_==0?readyMs_:(phase_==1?startup_.recoveryMs:startup_.httpMs);
                 if(total>startup_.totalMs)failure="HOST_START_TOTAL_TIMEOUT";
                 else if(phaseTime>limit)failure=phase_==0?"HOST_INITIALIZATION_TIMEOUT":(phase_==1?"HOST_RECOVERY_TIMEOUT":"HOST_HTTP_READY_TIMEOUT");
             }else if(elapsed>heartbeatMs_ && now>=resumeUntil)failure="HOST_HEARTBEAT_TIMEOUT";
             if(!cancel_.load() && !failure.empty()){
                 snapshot_.state="failed";snapshot_.code=failure;cancel_.store(true);
             }}
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
    });
    Result result;
    try{
        result=launcher_(config,files,[&](const std::string &line){
            const std::string ready="OPENDIRECTOR_HOST_READY ",state="OPENDIRECTOR_HOST_STATE ",live="OPENDIRECTOR_HOST_LIVE ";
            const std::string http="OPENDIRECTOR_HOST_HTTP_READY ",phase="OPENDIRECTOR_HOST_PHASE ",probe="OPENDIRECTOR_HOST_PROBE ";
            if(line.rfind(ready,0)!=0 && line.rfind(state,0)!=0 && line.rfind(live,0)!=0 && line.rfind(http,0)!=0 && line.rfind(phase,0)!=0 && line.rfind(probe,0)!=0)return;
            std::lock_guard<std::mutex> lock(mutex_);const auto now=std::chrono::steady_clock::now();
            const auto completeStartup=[&](){
                if(!startupComplete_){
                    snapshot_.startupElapsedMs=std::chrono::duration_cast<std::chrono::milliseconds>(now-startedAt_).count();
                    snapshot_.phaseElapsedMs=std::chrono::duration_cast<std::chrono::milliseconds>(now-phaseStartedAt_).count();
                    startupComplete_=true;
                }
            };
            if(line.rfind(probe,0)==0){
                // Diagnostic attempts, including failures, never renew liveness.
                snapshot_.probeJson=line.substr(probe.size());
            }else if(line.rfind(phase,0)==0){
                if(snapshot_.state!="starting" || cancel_.load())return;
                const auto separator=line.find(' ',phase.size());if(separator==std::string::npos)return;
                const auto name=line.substr(phase.size(),separator-phase.size());
                const int next=name=="initializing"?0:(name=="recovering"?1:(name=="http"?2:-1));
                if(next<0 || next<phase_)return;
                if(next>phase_){phase_=next;phaseStartedAt_=now;}
                // Repeating progress within a phase never extends its deadline.
                snapshot_.startupPhase=name;snapshot_.startupJson=line.substr(separator+1);
            }else if(line.rfind(http,0)==0){
                if(!cancel_.load()){
                    snapshot_.state="ready";snapshot_.livenessJson=line.substr(http.size());lastSeen_=now;
                    completeStartup();
                }
            }else if(line.rfind(live,0)==0){
                if(snapshot_.state!="starting" && !cancel_.load()){lastSeen_=now;snapshot_.livenessJson=line.substr(live.size());}
            }else if(line.rfind(ready,0)==0){
                if(!cancel_.load()){snapshot_.state="ready";completeStartup();}
                lastSeen_=now;snapshot_.statusJson=line.substr(ready.size());
            }else snapshot_.statusJson=line.substr(state.size());
        },cancel_);
    }catch(...){result.stage="native-exception";}
    finished.store(true);watchdog.join();
    std::lock_guard<std::mutex> lock(mutex_);
    if(!startupComplete_){
        const auto now=std::chrono::steady_clock::now();
        snapshot_.startupElapsedMs=std::chrono::duration_cast<std::chrono::milliseconds>(now-startedAt_).count();
        snapshot_.phaseElapsedMs=std::chrono::duration_cast<std::chrono::milliseconds>(now-phaseStartedAt_).count();
    }
    snapshot_.running=false;snapshot_.exitCode=result.exitCode;snapshot_.signal=result.signal;snapshot_.nativeError=result.nativeError;
    if(snapshot_.code.empty()){
        if(cancel_.load() && ((result.exitCode==0 && result.signal==0)||result.signal==15||
           (result.cancelled && result.stage=="cancelled" && result.exitCode==-1 && result.signal==0 && result.nativeError==0)))snapshot_.state="stopped";
        else{snapshot_.state="failed";snapshot_.code=result.signal==9 && cancel_.load()?"HOST_STOP_TIMEOUT":(result.nativeError?"HOST_NATIVE_ERROR":"HOST_UNEXPECTED_EXIT");}
    }
    // Native results contain no stdout/stderr or bearer tokens in UI reports.
    SaveExit(files,snapshot_);
    config_.clear();files_.clear();
}
}
