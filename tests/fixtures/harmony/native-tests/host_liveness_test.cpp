#include "host_supervisor.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <thread>
using namespace std::chrono_literals;
static hnp::HostSnapshot Wait(hnp::HostSupervisor &host,const std::string &state,int ms=5000){
    const auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(ms);
    while(std::chrono::steady_clock::now()<deadline){
        const auto value=host.Read();if(value.state==state)return value;
        std::this_thread::sleep_for(10ms);
    }
    std::cerr<<"Expected "<<state<<", got "<<host.Read().state<<" "<<host.Read().code<<"\n";assert(false);return {};
}
int main(int argc,char **argv){
    assert(argc==3);const std::string python=argv[1],work=argv[2];int checks=0;
    auto fixture=[&](const std::string &code,int readyMs=1000,int heartbeatMs=250){
        return hnp::HostSupervisor([&,code](const std::string &,const std::string &,const hnp::LineCallback &line,const std::atomic_bool &cancel){
            return hnp::RunProcess(python,{"-u","-c",code},{},work,"",line,cancel,0,{true,200});
        },readyMs,heartbeatMs);
    };
    {
        auto host=fixture("import time;print('OPENDIRECTOR_HOST_READY {\"marker\": \"business-snapshot\"}');\nwhile True: print('OPENDIRECTOR_HOST_LIVE {}',flush=True);time.sleep(.05)");
        host.Start("{}",work);Wait(host,"ready");std::this_thread::sleep_for(800ms);
        assert(host.Read().state=="ready" && host.Read().running);++checks;
        assert(host.Read().statusJson=="{\"marker\": \"business-snapshot\"}");++checks;
        host.Stop();Wait(host,"stopped");++checks;
    }
    {
        auto host=fixture("import time;\nwhile True: print('OPENDIRECTOR_HOST_LIVE {}',flush=True);time.sleep(.05)",200,1000);
        host.Start("{}",work);Wait(host,"failed");assert(host.Read().code=="HOST_INITIALIZATION_TIMEOUT");++checks;
    }
    {
        auto host=fixture("import time;print('OPENDIRECTOR_HOST_READY {}');time.sleep(60)");
        host.Start("{}",work);Wait(host,"ready");Wait(host,"failed");assert(host.Read().code=="HOST_HEARTBEAT_TIMEOUT");++checks;
    }
    std::cout<<checks<<" native liveness checks passed (independent live response, unchanged snapshot, stop, ready and heartbeat timeouts).\n";
}
