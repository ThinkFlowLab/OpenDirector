"""Web tools use the same public research service and immutable request IDs."""
import json
from opendirector_contracts import ContractError
from .rules import fingerprint,require

READS={'web_search','web_read'}


class WebTools:
    def __init__(self,bridge,service):self.bridge,self.service=bridge,service

    def binding(self):return self.service.binding() if self.service else None

    def configuration(self,pid,rid):
        with self.bridge.ledger.store.transaction() as db:
            values=[v for v in self.bridge.ledger._records(db,rid,'read_basis') if v['snapshot'].get('scope')=='web_configuration']
        require(len(values)==1,'WEB_POLICY_REQUIRED','缺少本次运行接受时固定的联网策略。')
        value=values[0];require(value['projectId']==pid and value['fingerprint']==fingerprint({k:value[k] for k in ['objectVersions','selections','snapshot']}),'AGENT_BASIS_INVALID','联网策略依据无效。')
        return value['snapshot']['binding']

    @staticmethod
    def request(pid,rid,cid,name,args):
        return dict(contractVersion=1,projectId=pid,scopeId=rid,requestId=cid,operation='web.search' if name=='web_search' else 'web.read',arguments=args)

    def result(self,name,value):
        if value['status']=='succeeded':return self.bridge._result(name,data=value['data'])
        if value['status']=='failed':return self.bridge._result(name,'failed',code=value['error']['code'],message=value['error']['message'])
        return self.bridge._result(name,'failed',code='WEB_REQUEST_UNKNOWN',message='原网络请求没有已保存结果，未重新发起；如需重试需新请求并重新计量。')

    def read(self,pid,rid,cid,run,name,args):
        require(self.service is not None,'WEB_UNAVAILABLE','联网服务尚未装配。')
        binding=self.configuration(pid,rid)
        def check():
            ledger=self.bridge.ledger;ledger.check_execution(pid,rid)
            with ledger.store.transaction() as db:current=ledger.store.run(db,pid,rid)
            ledger._dispatchable(current)
        from datetime import datetime,timezone
        wall=run['budget']['wallTimeMs']/1000-(datetime.now(timezone.utc)-datetime.fromisoformat(run['createdAt'].replace('Z','+00:00'))).total_seconds()
        remaining=min(wall,(run['budget']['activeTimeMs']-run['usage']['activeTimeMs'])/1000)
        require(remaining>0,'AGENT_BUDGET_EXHAUSTED','本次运行已无剩余联网执行时间。')
        value=self.service.execute(self.request(pid,rid,cid,name,args),binding=binding,check=check,max_bytes=max(256,run['budget']['toolResultBytes']-512),timeout=remaining)
        return self.result(name,value)

    def recover(self,pid,rid,run,call):
        require(self.service is not None,'WEB_UNAVAILABLE','联网服务尚未装配。')
        try:value=self.service.lookup(dict(contractVersion=1,projectId=pid,requestId=call['id']))
        except ContractError as error:
            if error.code!='WEB_REQUEST_NOT_FOUND':raise
            value=None
        result=self.result(call['intent']['name'],value) if value else self.bridge._result(call['intent']['name'],'failed',code='WEB_REQUEST_NOT_STARTED',message='原网络请求未登记，未通过恢复自动发起搜索或读取。')
        return self.bridge._settle(pid,rid,call['id'],run,result,recovered=True)
