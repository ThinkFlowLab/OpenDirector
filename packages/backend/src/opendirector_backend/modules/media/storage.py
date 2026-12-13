from dataclasses import replace
from ..projects.records import Dependency,RecordAdapter,fixed_asset


class DocumentStorageRegistry:
    def __init__(self,adapters:dict[str,RecordAdapter]):
        self._adapters=dict(adapters)

    def adapter(self,kind):
        from opendirector_contracts import ContractError
        if kind not in self._adapters:raise ContractError('UNSUPPORTED_DOCUMENT_TYPE',kind)
        return self._adapters[kind]

    def dependencies(self,record,view,historical=False):
        for dependency in self.adapter(record['kind']).dependencies(record,view):
            if historical:
                dependency=replace(dependency,usage='history',required=dependency.required and dependency.target_collection!='editorDocuments')
            yield dependency

    def records(self,historical=False):
        def dependencies(record,view):
            yield Dependency('nodes',record['ownerNodeId'],'ownerNodeId',not historical,'history' if historical else 'current')
            yield from self.dependencies(record,view,historical)
        def validate(record,view):
            if not historical:
                view.get('nodes',record['ownerNodeId'])
            self.adapter(record['kind']).validate(record,view)
            if historical:
                matches=[d for d in view.maps['documentVersions'].values()
                    if d['documentId']==record['documentId'] and d['documentRevision']==record['documentRevision']]
                view.require(len(matches)==1,'DUPLICATE_DOCUMENT_REVISION',record['id'])
        return RecordAdapter(dependencies,validate)


def edit_dependencies(record,view):
    for index,source in enumerate(record['data']['sources']):yield fixed_asset(source,f'data.sources/{index}')


def validate_edit(record,view):
    data=record['data']
    source=view.get('assets',data['sources'][0]['assetId'])
    if data['operationKey']=='image.crop':
        box=data['parameters']['rectangle']
        view.require(source['kind']=='image','EDIT_SOURCE_KIND',record['id'])
        view.require(box['x']+box['width']<=source['metadata']['width'] and box['y']+box['height']<=source['metadata']['height'],
                     'CROP_OUT_OF_BOUNDS',record['id'])
    elif data['operationKey']=='media.trim':
        from fractions import Fraction
        params=data['parameters']
        view.require(source['kind'] in ['video','audio'],'EDIT_SOURCE_KIND',record['id'])
        duration=source['metadata']['duration']
        view.require(0<=params['sourceIn']<params['sourceOut']<=Fraction(duration['ticks']*params['ticksPerSecond'],duration['ticksPerSecond']),
                     'SOURCE_OUT_OF_BOUNDS',record['id'])


def media_edit_adapter():
    return RecordAdapter(edit_dependencies,validate_edit)
