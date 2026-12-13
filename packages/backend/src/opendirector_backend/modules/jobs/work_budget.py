"""Conservative workspace pressure checks outside project/dispatch transactions."""
from pathlib import Path
import shutil
from threading import RLock
from time import monotonic

from opendirector_contracts import ContractError

MIB=1024**2


class WorkBudget:
    def __init__(self,projects,resources):
        self.projects,self.resources=projects,resources;self.lock=RLock();self.at=0;self.bytes=0

    @staticmethod
    def size(root):
        if not root.is_dir() or root.is_symlink():return 0
        total=0
        for path in root.iterdir():
            if path.is_symlink():continue
            try:total+=WorkBudget.size(path) if path.is_dir() else path.stat().st_size
            except FileNotFoundError:pass  # A completed publication/cleanup may remove it.
        return total

    def footprint(self,*,refresh=False):
        with self.lock:
            if refresh or monotonic()-self.at>=1:
                self.bytes=sum(self.size(self.projects.store.directory(p['id'])/'staging')
                               for p in self.projects.list_projects()['projects'])
                self.at=monotonic()
            return self.bytes

    def check(self,project_id):
        with self.resources.condition:reserved=self.resources.used['workspace']*MIB
        actual=self.footprint();limit=self.resources.policy.working_disk_mb*MIB
        if actual+reserved>limit:
            raise ContractError('TEMP_WORKSPACE_BUDGET','临时工作空间已达预算；保留已有产物，请释放临时文件后继续原任务。')
        if shutil.disk_usage(self.projects.store.directory(project_id)).free<reserved+64*MIB:
            raise ContractError('TEMP_WORKSPACE_DISK_FULL','可用磁盘空间不足；保留原任务和已有产物。')

    def download_bytes(self):
        return sum(self.size(self.projects.store.directory(p['id'])/'staging'/'render-downloads')
                   for p in self.projects.list_projects()['projects'])
