#include "host_supervisor.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <thread>
using namespace std::chrono_literals;
static hnp::HostSnapshot Wait(hnp::HostSupervisor &host,const std::string &state){
    const auto end=std::chrono::steady_clock::now()+5s;
    while(std::chrono::steady_clock::now()<end){auto s=host.Read();if(s.state==state)return s;std::this_thread::sleep_for(10ms);}
    std::cerr<<host.Read().state<<" "<<host.Read().code<<"\n";assert(false);return {};
}
int main(int argc,char **argv){
    assert(argc==3);const std::string python=argv[1],work=argv[2];int checks=0;
    auto fixture=[&](const std::string &code,int initial=200,hnp::StartupPolicy limits={500,300,1500}){
        return hnp::HostSupervisor([&,code](const std::string &,const std::string &,const hnp::LineCallback &line,const std::atomic_bool &cancel){
            return hnp::RunProcess(python,{"-u","-c",code},{},work,"",line,cancel,0,{true,150});
        },initial,250,limits);
    };
    {
        auto h=fixture("import time;time.sleep(.1);print('OPENDIRECTOR_HOST_PHASE recovering {\"step\":\"project-open\"}');time.sleep(.3);print('OPENDIRECTOR_HOST_PHASE http {}');time.sleep(.1);print('OPENDIRECTOR_HOST_HTTP_READY {\"state\":\"ready\"}');\nwhile True: print('OPENDIRECTOR_HOST_LIVE {}');time.sleep(.05)");
        h.Start("{}",work);auto r=Wait(h,"ready");assert(r.startupPhase=="http" && r.startupElapsedMs>=450 && !r.livenessJson.empty());
        std::this_thread::sleep_for(400ms);assert(h.Read().startupElapsedMs==r.startupElapsedMs);++checks;
        h.Stop();Wait(h,"stopped");++checks;
    }
    for(const auto name:{"initializing","recovering","http"}){
        auto h=fixture(std::string("import time;\nwhile True: print('OPENDIRECTOR_HOST_PHASE ")+name+" {}');time.sleep(.04)",180,{180,180,1500});
        h.Start("{}",work);auto r=Wait(h,"failed");
        assert(r.code==(std::string(name)=="initializing"?"HOST_INITIALIZATION_TIMEOUT":(std::string(name)=="recovering"?"HOST_RECOVERY_TIMEOUT":"HOST_HTTP_READY_TIMEOUT")));++checks;
    }
    {
        auto h=fixture("import time;time.sleep(.14);print('OPENDIRECTOR_HOST_PHASE recovering {}');time.sleep(.14);print('OPENDIRECTOR_HOST_PHASE http {}');time.sleep(60)",250,{250,250,350});
        h.Start("{}",work);assert(Wait(h,"failed").code=="HOST_START_TOTAL_TIMEOUT");++checks;
    }
    {
        auto h=fixture("import time;print('OPENDIRECTOR_HOST_PHASE recovering {}');time.sleep(60)");h.Start("{}",work);
        std::this_thread::sleep_for(80ms);h.Stop();assert(Wait(h,"stopped").state=="stopped");++checks;
    }
    std::cout<<checks<<" startup checks passed (phase budgets, fixed per-phase deadlines, total bound, HTTP proof, frozen startup duration, stop).\n";
}
