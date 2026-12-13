#pragma once
#include "probe_runner.h"
#include <chrono>
#include <mutex>
#include <thread>

namespace hnp {
struct HostSnapshot {
    std::string state = "stopped", statusJson, code, startupJson, livenessJson, probeJson, startupPhase="initializing";
    int startupElapsedMs=0,phaseElapsedMs=0;
    bool running = false;
    int exitCode = -1, signal = 0, nativeError = 0;
};
struct StartupPolicy { int recoveryMs=90000, httpMs=30000, totalMs=180000; };
class HostSupervisor {
public:
    using Launcher = std::function<Result(const std::string &,const std::string &,const LineCallback &,const std::atomic_bool &)>;
    explicit HostSupervisor(Launcher launcher = RunPythonHost, int readyMs = 60000, int heartbeatMs = 10000, StartupPolicy startup = {});
    ~HostSupervisor();
    bool Start(const std::string &config,const std::string &files);
    void Stop();
    HostSnapshot Read();
private:
    void Run(std::string config,std::string files);
    Launcher launcher_;
    int readyMs_,heartbeatMs_;
    StartupPolicy startup_;
    int phase_=0;
    bool startupComplete_=false;
    std::mutex mutex_;
    std::thread worker_;
    std::atomic_bool cancel_{false};
    HostSnapshot snapshot_;
    std::string config_,files_;
    std::chrono::steady_clock::time_point lastSeen_,startedAt_,phaseStartedAt_;
};
}
