"""Bounded, coalesced model text persistence for the later engine adapter."""
from time import monotonic

from opendirector_contracts import ContractError


class ModelTextBuffer:
    """One stream owner; flush before completing/failing a ModelStep.

    append is called on arriving deltas, not by a background polling timer.
    Critical tool batches always bypass this buffer and commit independently.
    The async engine must run persistence off its event-loop thread.
    """
    def __init__(self, service, project_id, run_id, step_id, *, interval=.1, threshold=4096, clock=monotonic):
        self.service = service
        self.project_id, self.run_id, self.step_id = project_id, run_id, step_id
        self.interval, self.threshold, self.clock = interval, threshold, clock
        self.text = self.reasoning = ''
        self._bytes = 0
        self._last = clock()

    def append(self, *, text='', reasoning=''):
        if len(self.text) + len(text) > 262144 or len(self.reasoning) + len(reasoning) > 262144:
            raise ContractError('AGENT_RECORD_TOO_LARGE', 'Model response exceeds the recorded text limit')
        self.text += text
        self.reasoning += reasoning
        self._bytes += len(text.encode('utf-8')) + len(reasoning.encode('utf-8'))
        if self._bytes and (self.clock() - self._last >= self.interval or self._bytes >= self.threshold):
            self.flush()

    def flush(self):
        if not self._bytes:
            return
        self.service.save_partial(self.project_id, self.run_id, self.step_id,
                                  text=self.text, reasoning=self.reasoning)
        self._bytes = 0
        self._last = self.clock()
