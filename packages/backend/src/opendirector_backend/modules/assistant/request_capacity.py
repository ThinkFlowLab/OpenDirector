"""Wait before durable model dispatch and its active-request clock starts."""
from opendirector_contracts import ContractError


async def reserve_request(owner,config):
    resources=getattr(owner.models.adapter,'resources',None)
    if resources is None:return None
    def check():
        if owner.stop.is_set():raise ContractError('AGENT_STOP_REQUESTED','已停止本次运行，未派发等待中的请求。')
        run=owner.current();owner.ledger._dispatchable(run)
        if owner.wall_remaining(run)<=0:raise ContractError('AGENT_BUDGET_EXHAUSTED','等待资源时已达到运行总时限，未派发模型请求。')
    lease=resources.async_model(config,check=check)
    await lease.__aenter__()
    return lease
