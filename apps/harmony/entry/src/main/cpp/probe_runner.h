#pragma once
#include <atomic>
#include <functional>
#include <string>
#include <vector>
namespace hnp {
struct Result {
    bool ok = false;
    std::string stage = "locate", path, output, errorOutput;
    int exitCode = -1, signal = 0, nativeError = 0, elapsedMs = 0;
    bool timedOut = false, truncated = false, cancelled = false;
};
using LineCallback = std::function<void(const std::string &)>;
struct ProcessPolicy {
    bool keepInputOpen = false;
    int gracefulStopMs = 0;
};
Result RunProcess(const std::string &path, const std::vector<std::string> &arguments,
    const std::vector<std::string> &environment, const std::string &workDir, const std::string &input,
    const LineCallback &onLine, const std::atomic_bool &cancel, int timeoutMs,
    ProcessPolicy policy = {});
Result RunPythonLink(const std::string &config, const std::string &workDir,
    const LineCallback &onLine, const std::atomic_bool &cancel);
Result RunPythonHost(const std::string &config, const std::string &workDir,
    const LineCallback &onLine, const std::atomic_bool &cancel);
}
