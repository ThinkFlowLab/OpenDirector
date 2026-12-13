"""Token working budget and a separate bound on ledger/request resources."""
from functools import lru_cache
import gzip
from hashlib import sha256
from pathlib import Path

from opendirector_contracts import ContractError
from ..models.context_window import CHAT_OUTPUT_TOKENS,context_window
from .rules import encoded,require

WORKING_INPUT_TOKENS=128000
MAX_CONTEXT_BYTES=2*1024*1024
MAX_CONTEXT_MESSAGES=512


@lru_cache(maxsize=1)
def deepseek_tokenizer():
    # Official offline data, never remote Python or trust_remote_code.
    from tokenizers import Tokenizer
    path=Path(__file__).parents[1]/'models/data/deepseek-v4-tokenizer.json.gz'
    try:
        raw=gzip.decompress(path.read_bytes())
        require(sha256(raw).hexdigest()==TOKENIZER_SHA256,'AGENT_CONTEXT_TOKENIZER_INVALID','离线分词器校验失败，未请求模型。')
        return Tokenizer.from_str(raw.decode('utf-8'))
    except ContractError:raise
    except Exception:raise ContractError('AGENT_CONTEXT_TOKENIZER_INVALID','无法加载已验证的离线分词器，未请求模型。') from None


class ContextBudget:
    def __init__(self,config=None,*,working_tokens=WORKING_INPUT_TOKENS,output_tokens=CHAT_OUTPUT_TOKENS):
        self.working=working_tokens
        self.window=context_window(config) if config else None
        require(isinstance(output_tokens,int) and not isinstance(output_tokens,bool) and output_tokens>0,
            'AGENT_CONTEXT_LIMIT','输出预留必须为正整数。')
        self.output=output_tokens
        self.safety=max(8192,self.window['tokens']//20) if self.window else 8192
        self.input_limit=min(working_tokens,self.window['tokens']-self.output-self.safety) if self.window else working_tokens
        self.counter=self.window['counter'] if self.window else 'utf8-upper-bound'
        require(self.input_limit>0,'AGENT_CONTEXT_LIMIT','模型窗口无法容纳输出预留及安全余量。')

    def tokens(self,value):
        text=encoded(value)
        if self.counter=='deepseek-v4':return len(deepseek_tokenizer().encode(text,add_special_tokens=False).ids)
        # Unknown tokenizers use an explicitly conservative byte bound, never
        # another model's tokenizer presented as an exact count.
        return len(text.encode('utf-8'))

    def measure(self,messages,tools=(),*,media_count=0):
        payload=dict(messages=messages,tools=list(tools))
        media_tokens=media_count*self.window['imageTokens'] if media_count and self.window and self.window['imageTokens'] is not None else 0 if not media_count else None
        # Provider chat/tool templates differ from the JSON surrogate. Count
        # that surrogate plus framing headroom; API usage stays authoritative.
        tokens=self.tokens(payload)+128*len(messages)+64*len(tools)+512+(media_tokens or 0)
        return dict(policy='context-v2',workingInputTokens=self.working,inputTokenLimit=self.input_limit,
            outputTokenReserve=self.output,safetyTokenReserve=self.safety,
            modelWindowTokens=self.window['tokens'] if self.window else None,
            windowSource=self.window['source'] if self.window else None,counter=self.counter,
            estimatedInputTokens=tokens,mediaTokenEstimate=media_tokens,
            requestTextBytes=len(encoded(payload).encode('utf-8')),
            requestByteLimit=MAX_CONTEXT_BYTES,messageLimit=MAX_CONTEXT_MESSAGES)


# SHA-256 of tokenizer.json from the official download linked by the provider's
# token-usage guide. It is recorded alongside the source URL in development docs.
TOKENIZER_SHA256='89085f12ef79460ac5f66d1119325ddfc694b4ab209d80bbd81d35f081dc9614'
