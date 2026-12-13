Result RunPython(const std::string &config,const std::string &work,const LineCallback &line,const std::atomic_bool &cancel){
    return RunApplication(config,work,line,cancel,false,"runtime_probe.py",90000);
}
