"""Development crash/disconnect fixtures over the unchanged request journal."""
from contextvars import ContextVar
from dataclasses import replace
import os,time
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import ReceiptUnknown
from .harmony_requests import RequestJournal as ProductionRequestJournal

FAULTS={'none','disconnect_before_submit','disconnect_after_commit','malformed_after_commit','wrong_identity_after_commit','delay_before_submit','hold_task_after_accept','exit_after_prepare','exit_after_commit'}
FAULT=ContextVar('harmony_validation_publication_fault',default='none')


def publication_boundaries(definition):
    """Validation host only: fixed crash points, selected for one worker context."""
    if definition.prepare is None:return definition
    def prepare(command,fingerprint):
        result=definition.prepare(command,fingerprint)
        if FAULT.get()=='exit_after_prepare':os._exit(73)
        return result
    def after_commit(command,receipt):
        if FAULT.get()=='exit_after_commit':os._exit(74)
        if definition.after_commit:definition.after_commit(command,receipt)
    return replace(definition,prepare=prepare,after_commit=after_commit)


class FaultCommands:
    def __init__(self,commands):self.commands=commands
    def __getattr__(self,name):return getattr(self.commands,name)
    def submit(self,command,*,origin):
        if FAULT.get()=='disconnect_before_submit':raise ReceiptUnknown(command)
        if FAULT.get()=='delay_before_submit':time.sleep(3)
        return self.commands.submit(command,origin=origin)


class RequestJournal(ProductionRequestJournal):
    def __init__(self,paths,commands,*,validation_faults=False):
        super().__init__(paths,FaultCommands(commands));self.validation_faults=validation_faults
    def listing(self):return dict(super().listing(),validationFaultsEnabled=self.validation_faults)
    def submit(self,identity,*,origin,validation_fault='none'):
        if not isinstance(validation_fault,str) or validation_fault not in FAULTS or validation_fault!='none' and not self.validation_faults:
            raise ContractError('INVALID_ARGUMENT','Unsupported validation fault')
        value=self.get(identity)
        if validation_fault in {'exit_after_prepare','exit_after_commit'} and value['request']['command'] not in {'node.save_text','node.import_file'}:
            raise ContractError('INVALID_ARGUMENT','Publication interruption requires a text or PNG save')
        if validation_fault=='hold_task_after_accept' and value['request']['command']!='creation.submit':
            raise ContractError('INVALID_ARGUMENT','Task dispatch hold requires creation.submit')
        token=FAULT.set(validation_fault)
        try:return super().submit(identity,origin=origin)
        finally:FAULT.reset(token)
