"""Explicit document-editor declarations. Delivery never follows from a UI name."""
from dataclasses import dataclass
from opendirector_contracts import ContractError


@dataclass(frozen=True)
class DocumentEditor:
    node_kind: str
    document_kind: str
    operation_key: str
    save_command: str | None = None
    execute_command: str | None = None


class DocumentEditorRegistry:
    def __init__(self, definitions=()):
        self._definitions={}
        for value in definitions:
            key=(value.node_kind,value.document_kind,value.operation_key)
            if key in self._definitions:raise ContractError('INVALID_EDITOR_REGISTRY','Duplicate document editor')
            self._definitions[key]=value

    def describe(self, definition, available):
        delivered=any(key and key in available for key in [definition.save_command,definition.execute_command])
        return {'nodeKind':definition.node_kind,'documentKind':definition.document_kind,'operationKey':definition.operation_key,
                'readQuery':'document.get','saveCommand':definition.save_command,'executeCommand':definition.execute_command,
                'availability':{'available':delivered,'reason':None if delivered else 'not_implemented','plannedMilestone':None}}

    def definitions(self, available=()):
        return [self.describe(value,available) for value in self._definitions.values()]

    def context(self, node, document, available=()):
        operation=document['data'].get('operationKey',document['kind']+'.edit')
        definition=self._definitions.get((node['kind'],document['kind'],operation))
        editor=self.describe(definition,available) if definition else None
        operations=[{'key':'document.get','available':True,'reason':None}]
        if definition:
            for key in [definition.save_command,definition.execute_command]:
                if not key:continue
                reason='not_implemented' if key not in available else 'node_locked' if node['locked'] else None
                operations.append({'key':key,'available':reason is None,'reason':reason})
        editable=any(row['available'] for row in operations if row['key']!='document.get')
        return {'documentId':document['id'],'kind':document['kind'],'revision':document['revision'],
                'primary':node['binding'].get('documentId')==document['id'],'editor':editor,'editable':editable,
                'editingReason':None if editable else 'node_locked' if node['locked'] else 'not_implemented',
                'operations':operations}


def builtin_document_editors():
    # These stored document kinds are readable. Actual editing commands arrive
    # with their domains; declarations alone never enable an editing tool.
    return DocumentEditorRegistry([
        DocumentEditor('image','media_edit','image.crop'),
        DocumentEditor('video','media_edit','media.trim'),
        DocumentEditor('audio','media_edit','media.trim'),
        DocumentEditor('subject','subject','subject.edit'),
        DocumentEditor('timeline','timeline','timeline.edit',save_command='timeline.edit',execute_command='timeline.render'),
        DocumentEditor('timeline','subtitle','subtitle.edit',save_command='timeline.edit'),
        DocumentEditor('motion','motion','motion.edit',save_command='motion.edit'),
    ])
