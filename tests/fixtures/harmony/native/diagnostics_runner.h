#pragma once
#include "probe_runner.h"
namespace hnp {
Result RunPython(const std::string &,const std::string &,const LineCallback &,const std::atomic_bool &);
}
