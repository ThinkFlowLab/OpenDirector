"""Explicit node registration independent of transport, storage, and React."""
from copy import deepcopy
from typing import Any, Iterable

from opendirector_contracts import ContractCatalog, ContractError


class NodeTypeRegistry:
    def __init__(self, catalog: ContractCatalog, definitions: Iterable[dict[str, Any]]):
        profiles = [deepcopy(d) for d in definitions]
        self._catalog = catalog.compose_nodes(profiles)
        # A reference participant declares the operation, not a per-kind pairing list.
        # Editor-only sources may expose results without owning a generation config.
        targets = [d['kind'] for d in profiles if 'reference.add' in d['capabilityKeys']
                   and (set(d['allowedBindings']) & {'text', 'empty', 'generation'} or 'generation.save' in d['capabilityKeys'])]
        for profile in profiles:
            profile.pop('referenceTargets', None)
            if 'reference.add' in profile['capabilityKeys'] and profile['resultKinds']:
                profile['referenceTargets'] = [*targets,*[d['kind'] for d in profiles if profile['kind'] in d.get('inputKinds',[])]]
        self._definitions = {d["kind"]: d for d in profiles}

    @property
    def catalog(self) -> ContractCatalog:
        return self._catalog

    def definitions(self) -> list[dict[str, Any]]:
        return [deepcopy(d) for d in self._definitions.values()]

    def get(self, kind: str) -> dict[str, Any]:
        try:
            return deepcopy(self._definitions[kind])
        except KeyError as error:
            raise ContractError("UNSUPPORTED_NODE_TYPE", kind) from error

    def validate_node(self, value: dict[str, Any]) -> dict[str, Any]:
        definition = self.get(value.get("kind", ""))
        self._catalog.validate_cached(definition["nodeSchemaRef"], value)
        return value
