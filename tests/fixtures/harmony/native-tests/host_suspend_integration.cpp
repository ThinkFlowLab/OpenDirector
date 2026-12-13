#include "host_supervisor.h"
#include <cstdio>
#include <fstream>
#include <thread>
#include <unistd.h>
using namespace std::chrono_literals;
int main(int argc,char **argv){
    if(argc!=6)return 2;
    const std::string python=argv[1],entry=argv[2],work=argv[3],status=argv[4],stop=argv[5];
    hnp::HostSupervisor host([&](const std::string &,const std::string &,const hnp::LineCallback &line,const std::atomic_bool &cancel){
        return hnp::RunProcess(python,{"-u",entry},{},work,"",line,cancel,0,{true,200});
    },1500,300,{1500,1500,3000});
    host.Start("{}",work);
    const auto until=std::chrono::steady_clock::now()+15s;
    while(true){
        if(access(stop.c_str(),F_OK)==0 || std::chrono::steady_clock::now()>until)host.Stop();
        const auto s=host.Read();
        {std::ofstream out(status+".tmp");out<<"{\"state\":\""<<s.state<<"\",\"code\":\""<<s.code<<"\",\"running\":"<<(s.running?"true":"false")<<",\"startupElapsedMs\":"<<s.startupElapsedMs<<"}";}
        std::rename((status+".tmp").c_str(),status.c_str());
        if(!s.running)break;
        std::this_thread::sleep_for(10ms);
    }
}
