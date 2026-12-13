"""Once-per-process loading of the published assistant SDK."""
from importlib import metadata, util
from threading import Lock

from opendirector_contracts import ContractError

SDK_VERSION = '0.1.20'
_lock = Lock()
_ready = False


class QuietLogger:
    """SDK diagnostics must not copy prompts/tools into unrelated log files."""
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        return lambda *args, **kwargs: False if name.startswith('is') else None


def load():
    global _ready
    with _lock:
        if _ready:
            return
        spec = util.find_spec('openjiuwen')
        if spec is None:
            raise ContractError('AGENT_ENGINE_UNAVAILABLE',
                '助手运行依赖未安装，请完成安装后重新启动工作台。')
        if metadata.version('openjiuwen') != SDK_VERSION:
            raise ContractError('AGENT_ENGINE_VERSION_MISMATCH', '助手运行环境版本不匹配，请修复安装后重新启动工作台。')
        from openjiuwen.core.common.logging import LogManager, reset_lazy_loggers
        LogManager.set_default_logger_class(QuietLogger)
        # Some package-level registrations initialize loggers during import.
        # Replace them through the public registry before any user data flows.
        for name in ('common', 'interface', 'performance', 'prompt_builder', 'agent', 'multi_agent',
                     'workflow', 'session', 'controller', 'runner', 'sys_operation', 'llm', 'tool',
                     'prompt', 'store', 'memory', 'retrieval', 'context_engine', 'graph', 'operator',
                     'mcp', 'team', 'server'):
            LogManager.register_logger(name, QuietLogger())
        reset_lazy_loggers()
        from openjiuwen.core.single_agent import ReActAgent  # noqa: F401
        _ready = True


def tool_schema(value):
    """Translate JSON Schema for SDK's Pydantic formatter, not authorization.

    The pinned formatter passes uniqueItems as removed Pydantic unique_items.
    Keep the authoritative registry/model schema intact: the bridge validates
    the original durable JSON (including uniqueness) before every dispatch.
    """
    if isinstance(value,list):return [tool_schema(v) for v in value]
    if not isinstance(value,dict):return value
    return {k:tool_schema(v) for k,v in value.items() if k!='uniqueItems'}
