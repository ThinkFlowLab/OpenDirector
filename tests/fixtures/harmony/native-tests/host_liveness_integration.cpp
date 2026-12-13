#include "host_supervisor.h"
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <thread>
#include <unistd.h>
using namespace std::chrono_literals;
int main(int argc,char **argv){
    if(argc!=7)return 2;
    const std::string python=argv[1],entry=argv[2],work=argv[3],config=argv[4],status=argv[5],stop=argv[6];
    std::vector<std::string> environment;
    for(const auto name:{"PATH","PYTHONPATH"})if(const char *value=std::getenv(name))environment.push_back(std::string(name)+"="+value);
    hnp::HostSupervisor host([&](const std::string &request,const std::string &dir,const hnp::LineCallback &line,const std::atomic_bool &cancel){
        return hnp::RunProcess(python,{"-u",entry,dir},environment,dir,request+"\n",line,cancel,0,{true,8000});
    });
    host.Start(config,work);
    const auto deadline=std::chrono::steady_clock::now()+240s;
    while(true){
        if(access(stop.c_str(),F_OK)==0 || std::chrono::steady_clock::now()>=deadline)host.Stop();
        const auto s=host.Read();
        {std::ofstream out(status+".tmp");out<<"{\"state\":\""<<s.state<<"\",\"code\":\""<<s.code<<"\",\"running\":"<<(s.running?"true":"false")<<",\"signal\":"<<s.signal<<",\"status\":"<<(s.statusJson.empty()?"null":s.statusJson)<<",\"startup\":"<<(s.startupJson.empty()?"null":s.startupJson)<<",\"liveness\":"<<(s.livenessJson.empty()?"null":s.livenessJson)<<",\"startupPhase\":\""<<s.startupPhase<<"\",\"startupElapsedMs\":"<<s.startupElapsedMs<<",\"probe\":"<<(s.probeJson.empty()?"null":s.probeJson)<<"}";}
        std::rename((status+".tmp").c_str(),status.c_str());
        if(!s.running)break;
        std::this_thread::sleep_for(50ms);
    }
}
