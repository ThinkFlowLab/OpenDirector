// Adapted from the reference HarmonyPythonCanvas process runner regression.
#include "probe_runner.h"
#include "diagnostics_runner.h"
#include <atomic>
#include <cassert>
#include <chrono>
#include <dirent.h>
#include <iostream>
#include <string>
#include <thread>
#include <sys/wait.h>
#include <unistd.h>

static int Fds(){int n=0;DIR *d=opendir("/proc/self/fd");assert(d);while(readdir(d))++n;closedir(d);return n;}
int main(int argc,char **argv){
    assert(argc==3);const std::string python=argv[1],work=argv[2];std::atomic_bool cancel{false};
    int checks=0;std::vector<std::string> lines;const auto collect=[&](const std::string &line){lines.push_back(line);};
    auto run=[&](const std::string &code,const std::string &input,int timeout=3000){lines.clear();return hnp::RunProcess(python,{"-u","-c",code},{"PYTHONUTF8=1"},work,input,collect,cancel,timeout);};
    const std::string key="sensitive-stdin-test";
    auto result=run("import sys,json; d=json.load(sys.stdin); print(json.dumps({'prompt':d['prompt'],'key_len':len(d['key']),'argv':sys.argv},ensure_ascii=False)); print('separate error',file=sys.stderr)","{\"prompt\":\"你好，小狗跳舞\",\"key\":\""+key+"\"}");
    assert(result.ok&&lines.size()==1&&result.output.find("你好，小狗跳舞")!=std::string::npos&&result.output.find(key)==std::string::npos&&result.errorOutput=="separate error\n");++checks;
    auto start=std::chrono::steady_clock::now();long firstMs=-1;
    lines.clear();result=hnp::RunProcess(python,{"-u","-c","import time;print('started',flush=True);time.sleep(0.5);print('finished',flush=True)"},{},work,"",[&](const std::string &line){if(firstMs<0)firstMs=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count();lines.push_back(line);},cancel,3000);
    assert(result.ok&&lines.size()==2&&firstMs>=0&&firstMs<result.elapsedMs-250);++checks;
    result=run("import os,time; b='中文分段'.encode(); [(os.write(1,bytes([c])),time.sleep(.001)) for c in b];os.write(1,b'\\nlast-line')","");
    assert(result.ok&&lines.size()==2&&lines[0]=="中文分段"&&lines[1]=="last-line");++checks;
    result=run("import sys;print('expected');print('trace',file=sys.stderr);sys.exit(7)","");
    assert(!result.ok&&result.exitCode==7&&result.signal==0&&result.stage=="finished");++checks;
    result=run("import time;print('timeout-start');time.sleep(60)","",180);
    assert(result.timedOut&&!result.cancelled&&result.signal==9&&result.elapsedMs<1500&&result.output.find("timeout-start")!=std::string::npos);++checks;
    std::thread stop([&](){std::this_thread::sleep_for(std::chrono::milliseconds(180));cancel.store(true);});
    result=run("import time;print('cancel-start');time.sleep(60)","",3000);stop.join();
    assert(result.cancelled&&!result.timedOut&&result.signal==9&&result.elapsedMs<1500);++checks;cancel.store(false);
    result=run("import sys;d=sys.stdin.buffer.read();print(len(d))",std::string(39000,'x'));
    assert(result.ok&&result.output=="39000\n");++checks;
    // Child may close stdin before parent sends the payload. MSG_NOSIGNAL keeps the host alive.
    result=run("import os,time;os.close(0);time.sleep(.05)",std::string(1000000,'x'));
    assert(!result.ok&&result.nativeError!=0);++checks;
    result=run("import sys;print('x'*10000);print('tail');sys.stderr.write('e'*600000)","");
    assert(!result.ok&&result.truncated&&result.errorOutput.size()==524288&&lines.size()==1&&lines[0]=="tail");++checks;
    const int initial=Fds();
    for(int i=0;i<20;++i){result=run("print('again')","");assert(result.ok);}
    assert(Fds()==initial);++checks;
    int status=0;assert(waitpid(-1,&status,WNOHANG)==-1);++checks;
    result=hnp::RunPython("{}",work,collect,cancel);assert(!result.ok&&result.stage=="arguments");++checks;
    result=hnp::RunProcess("/missing-python",{},{},work,"",collect,cancel,1000);assert(!result.ok&&result.nativeError!=0);++checks;
    cancel.store(true);result=run("print('must not run')","");assert(result.cancelled&&result.output.empty());++checks;
    std::cout<<checks<<" native process checks passed: live events, UTF-8, stdin, cancellation, timeout, caps, reaping.\n";
}
