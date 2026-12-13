"""Storage registration and relationship contracts; no database dependency."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Callable,Iterable

from opendirector_contracts import ContractCatalog,ContractError


@dataclass(frozen=True)
class Dependency:
    target_collection: str
    target_id: str
    field: str
    required: bool = True
    usage: str = "current"
    asset: dict | None = None


@dataclass(frozen=True)
class RecordAdapter:
    dependencies: Callable[[dict,"ProjectView"],Iterable[Dependency]] = lambda _r,_v: ()
    validate: Callable[[dict,"ProjectView"],None] = lambda _r,_v: None
    normalize: Callable[[dict,"ProjectView"],dict] = lambda r,_v: r
    restrictions: Callable[[dict,"ProjectView"],dict] = lambda _r,_v: {}
    validate_update: Callable[[dict,dict],None] = lambda _before,_after: None


class ProjectView:
    def __init__(self,state:dict):
        self.state=state
        self.maps={key:{r['id']:r for r in rows} for key,rows in state.items() if isinstance(rows,list)}

    def get(self,collection:str,identity:str) -> dict:
        value=self.maps.get(collection,{}).get(identity)
        if value is None:
            raise ContractError('PROJECT_REFERENCE_MISSING',f'{collection}/{identity}')
        return value

    def require(self,condition:bool,code:str,message:str) -> None:
        if not condition:raise ContractError(code,message)


class StorageRegistry:
    def __init__(self,catalog:ContractCatalog,definitions:Iterable[dict],adapters:dict[str,RecordAdapter]|None=None):
        profiles=[deepcopy(d) for d in definitions]
        names=[d['collection'] for d in profiles]
        types=[d['recordType'] for d in profiles]
        if len(names)!=len(set(names)) or len(types)!=len(set(types)):
            raise ContractError('INVALID_STORAGE_REGISTRY','Duplicate collection or record type')
        self.catalog=catalog.compose_project_collections(profiles)
        # The public ProjectState contains each collection's record schema.
        # Check its envelope once, then each record once with the same schema.
        shape=self.catalog.schema('urn:opendirector:contracts:v1:project#/$defs/ProjectState')
        self._format_version=shape['properties']['formatVersion']['const']
        for profile in profiles:
            shape['properties'][profile['collection']]['items']={}
        self._shape_ref='urn:opendirector:internal:storage-envelope'
        self._shape_catalog=self.catalog.extend([{'$schema':'https://json-schema.org/draft/2020-12/schema',
            '$id':self._shape_ref,**shape}])
        self._definitions={d['collection']:d for d in profiles}
        self._adapters=dict(adapters or {})
        if not set(self._adapters).issubset(self._definitions):
            raise ContractError('INVALID_STORAGE_REGISTRY','Adapter has no collection declaration')

    def definitions(self) -> list[dict]:
        return deepcopy(list(self._definitions.values()))

    def definition(self,collection:str) -> dict:
        if collection not in self._definitions:
            raise ContractError('UNSUPPORTED_COLLECTION',collection)
        return deepcopy(self._definitions[collection])

    def empty(self,project:dict) -> dict:
        return {'formatVersion':self._format_version,'project':deepcopy(project),'changeCursor':0,
                **{name:[] for name in self._definitions}}

    def validate_record(self,collection:str,value:dict) -> None:
        definition=self.definition(collection)
        self.catalog.validate_cached(definition['schemaRef'],value)
        expected=definition['mutable']
        if expected!=('revision' in value):
            raise ContractError('RECORD_MUTABILITY_MISMATCH',collection)

    def normalize_record(self,collection:str,value:dict,view:ProjectView) -> dict:
        """Explicit preparation for migrations and owning use cases; never an implicit commit mutation."""
        self.definition(collection)
        return self._adapters.get(collection,RecordAdapter()).normalize(deepcopy(value),view)

    def operation_restrictions(self,collection:str,value:dict,view:ProjectView) -> dict:
        self.definition(collection)
        return self._adapters.get(collection,RecordAdapter()).restrictions(value,view)

    def validate_update(self,collection:str,before:dict,after:dict) -> None:
        self.definition(collection)
        self._adapters.get(collection,RecordAdapter()).validate_update(before,after)

    def validate(self,state:dict,*,checkpoint=None) -> list[tuple[str,str,Dependency]]:
        self._shape_catalog.validate(self._shape_ref,state)
        view=ProjectView(state)
        identities={state['project']['id']}
        dependencies=[]
        for collection in self._definitions:
            for value in state[collection]:
                if checkpoint:checkpoint()
                self.validate_record(collection,value)
                view.require(value['id'] not in identities,'DUPLICATE_OBJECT_ID',value['id'])
                identities.add(value['id'])
                view.require(value['projectId']==state['project']['id'],'CROSS_PROJECT_OBJECT',value['id'])
                adapter=self._adapters.get(collection,RecordAdapter())
                adapter.validate(value,view)
                for dependency in adapter.dependencies(value,view):
                    if dependency.required:
                        target=view.get(dependency.target_collection,dependency.target_id)
                        if dependency.asset is not None:
                            expected={'assetId':target['id'],'kind':target['kind'],'fingerprint':target['fingerprint']}
                            view.require(expected==dependency.asset,'ASSET_REF_MISMATCH',dependency.field)
                    dependencies.append((collection,value['id'],dependency))
        return dependencies


def fixed_asset(value:dict,field:str,usage:str='current') -> Dependency:
    return Dependency('assets',value['assetId'],field,usage=usage,asset=value)
