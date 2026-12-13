#include "host_supervisor.h"
#include <cassert>
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <signal.h>
#include <thread>
#include <sys/wait.h>
using namespace std::chrono_literals;
static hnp::HostSnapshot Wait(hnp::HostSupervisor &host,const std::string &state,int ms=20000){
    const auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(ms);
    while(std::chrono::steady_clock::now()<deadline){
        auto value=host.Read();if(value.state==state && (state!="stopped"||!value.running))return value;
        if(value.state=="failed" && state!="failed"){std::cerr<<value.code<<" "<<value.statusJson<<"\n";assert(false);}
        std::this_thread::sleep_for(20ms);
    }
    std::cerr<<"Waiting for "<<state<<"; current "<<host.Read().state<<" "<<host.Read().statusJson<<" exit="<<host.Read().exitCode<<" signal="<<host.Read().signal<<" code="<<host.Read().code<<"\n";assert(false);return {};
}
int main(int argc,char **argv){
    assert(argc==5);const std::string python=argv[1],entry=argv[2],work=argv[3],config=argv[4];
    auto launcher=[&](const std::string &request,const std::string &dir,const hnp::LineCallback &line,const std::atomic_bool &cancel){
        return hnp::RunProcess(python,{"-u",entry,dir},{},dir,request+"\n",line,cancel,0,{true,8000});
    };
    int checks=0;
    {
        hnp::HostSupervisor host(launcher);
        assert(host.Start(config,work));const auto first=Wait(host,"ready");
        assert(host.Start(config,work));assert(host.Read().statusJson==first.statusJson);++checks;
        assert(!host.Start(config,"/different-workspace"));assert(host.Read().running);++checks;
        // Cross the old finite diagnostic's 90-second boundary with a real HTTP host.
        const char *seconds=std::getenv("OPENDIRECTOR_LONG_HOST_TEST_SECONDS");
        std::this_thread::sleep_for(std::chrono::seconds(seconds?std::stoi(seconds):91));assert(host.Read().state=="ready" && host.Read().running);++checks;
        host.Stop();auto stopped=Wait(host,"stopped");assert(stopped.exitCode==0 && stopped.signal==0);++checks;
        assert(host.Start(config,work));const auto second=Wait(host,"ready");assert(second.statusJson!=first.statusJson);++checks;
        const std::string marker="\"pid\": ";const auto at=second.statusJson.find(marker);assert(at!=std::string::npos);
        const int pid=std::stoi(second.statusJson.substr(at+marker.size()));assert(kill(pid,SIGKILL)==0);
        Wait(host,"failed");assert(host.Read().signal==9 && host.Read().code=="HOST_UNEXPECTED_EXIT");++checks;
        assert(host.Start(config,work));Wait(host,"ready");host.Stop();Wait(host,"stopped");++checks;
        assert(host.Start(config,work));host.Stop();Wait(host,"stopped");++checks;
        assert(host.Start(config,work));Wait(host,"ready");host.Stop();Wait(host,"stopped");++checks;
    }
    auto fixture=[&](const std::string &code,int readyMs,int heartbeatMs,int graceMs){
        return hnp::HostSupervisor([&,code,graceMs](const std::string &,const std::string &dir,const hnp::LineCallback &line,const std::atomic_bool &cancel){
            return hnp::RunProcess(python,{"-u","-c",code},{},dir,"",line,cancel,0,{true,graceMs});
        },readyMs,heartbeatMs);
    };
    {
        std::cout<<"ready-timeout fixture\n"<<std::flush;
        auto host=fixture("import time;time.sleep(60)",200,1000,100);
        host.Start("{}",work);Wait(host,"failed");while(host.Read().running)std::this_thread::sleep_for(20ms);
        assert(host.Read().code=="HOST_INITIALIZATION_TIMEOUT");++checks;
    }
    {
        std::cout<<"signal fixture\n"<<std::flush;
        auto host=fixture("import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);print('OPENDIRECTOR_HOST_READY {}');time.sleep(60)",2000,200,150);
        host.Start("{}",work);Wait(host,"ready");Wait(host,"failed");while(host.Read().running)std::this_thread::sleep_for(20ms);
        assert(host.Read().code=="HOST_HEARTBEAT_TIMEOUT" && host.Read().signal==9);++checks;
    }
    {
        std::cout<<"signal fixture\n"<<std::flush;
        auto host=fixture("import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);print('OPENDIRECTOR_HOST_READY {}');time.sleep(60)",2000,5000,150);
        host.Start("{}",work);Wait(host,"ready");host.Stop();Wait(host,"failed");assert(host.Read().code=="HOST_STOP_TIMEOUT");++checks;
    }
    int status;assert(waitpid(-1,&status,WNOHANG)==-1);++checks;
    std::cout<<checks<<" host supervisor checks passed (real host lifecycle, reuse, stop/restart, crash, ready/heartbeat/stop timeouts, no children).\n";
}
