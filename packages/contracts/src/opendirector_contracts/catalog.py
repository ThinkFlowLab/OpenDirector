"""Offline JSON loading, schema resolution, composition, and transport validation."""
from __future__ import annotations

from copy import deepcopy
from collections import OrderedDict
from dataclasses import dataclass
from importlib.resources import files
import json
import math
from pathlib import Path
from threading import RLock
from typing import Any, Iterable
from urllib.parse import urldefrag

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

CORE_ID = "urn:opendirector:contracts:v1:core"
MAX_SAFE_INTEGER = 9007199254740991
_SHARED_BUILTINS = {}
_SHARED_BUILTIN_LOCK = RLock()


def _native_schema_json(value: Any) -> bool:
    """Only exact JSON types can share a serialized structural proof.

    json.dumps also converts tuples and non-string keys. Those conversions
    must never let an invalid Python schema reuse a valid JSON schema's proof.
    Other inputs still go through the original meta-schema checker.
    """
    kind = type(value)
    if kind in (str, int, bool, type(None)):
        return True
    if kind is float:
        return math.isfinite(value)
    if kind is list:
        return all(_native_schema_json(item) for item in value)
    if kind is dict:
        return all(type(key) is str and _native_schema_json(item) for key, item in value.items())
    return False


class _SchemaProofCache:
    """Bounded process-local proofs of exact schema contents, never payloads.

    Composed catalogs own separate documents, registries and validators. Only
    successful meta-schema checks are reusable; formats and references still
    use each catalog's own validation context. No proof survives a process.
    """
    def __init__(self, *, max_entries=256, max_bytes=8 * 1024 * 1024, max_document_bytes=256 * 1024):
        self.values = OrderedDict()
        self.bytes = 0
        self.max_entries, self.max_bytes, self.max_document_bytes = max_entries, max_bytes, max_document_bytes
        self.lock = RLock()

    def check(self, value: Any) -> None:
        check = Draft202012Validator.check_schema
        try:
            raw = (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)
                   if _native_schema_json(value) else None)
        except (TypeError, ValueError, RecursionError, OverflowError):
            raw = None
        if raw is None or len(raw) > min(self.max_bytes, self.max_document_bytes):
            check(value)
            return
        # Checker replacement creates a new context too (e.g. an extension or
        # controlled test), rather than inheriting another checker's proofs.
        key = (Draft202012Validator, getattr(check, '__func__', check), raw)
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return
            check(value)
            self.values[key] = len(raw)
            self.bytes += len(raw)
            while len(self.values) > self.max_entries or self.bytes > self.max_bytes:
                _, size = self.values.popitem(last=False)
                self.bytes -= size


_SCHEMA_PROOFS = _SchemaProofCache()


@dataclass
class ContractError(ValueError):
    code: str
    message: str
    path: str = ""

    def __str__(self) -> str:
        return f"{self.code}: {self.message} ({self.path or '/'})"


def check_json(value: Any, path: str = "") -> None:
    """Apply transport limits that standard JSON Schema cannot fully express."""
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        if abs(value) > MAX_SAFE_INTEGER or (isinstance(value, float) and not math.isfinite(value)):
            raise ContractError("INVALID_JSON_NUMBER", "Number exceeds the transport range", path)
    elif isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ContractError("INVALID_UNICODE", "Unpaired Unicode surrogate", path) from error
    elif isinstance(value, list):
        for index, child in enumerate(value):
            check_json(child, f"{path}/{index}")
    elif isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ContractError("INVALID_JSON_KEY", "Object keys must be strings", path)
            check_json(key, path)
            pointer = key.replace("~", "~0").replace("/", "~1")
            check_json(child, f"{path}/{pointer}")
    else:
        raise ContractError("INVALID_JSON_VALUE", "Value is not JSON serializable", path)


def loads(text: str | bytes) -> Any:
    def pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in entries:
            if key in result:
                raise ContractError("DUPLICATE_JSON_KEY", f"Duplicate key: {key}")
            result[key] = value
        return result

    try:
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        value = json.loads(text, object_pairs_hook=pairs)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ContractError("INVALID_JSON", "Cannot decode JSON") from error
    check_json(value)
    return value


def data_directory(name: str) -> Path:
    """Wheel resources first; editable source data live next to pyproject.toml."""
    installed = Path(str(files("opendirector_contracts").joinpath(name)))
    if installed.is_dir():
        return installed
    source = Path(__file__).resolve().parents[2] / name
    if source.is_dir() and (source.parent / "pyproject.toml").is_file():
        return source
    raise ContractError("CONTRACT_RESOURCES_MISSING", f"Missing packaged resources: {name}")


class ContractCatalog:
    def __init__(self, documents: Iterable[dict[str, Any]]):
        self._documents: dict[str, dict[str, Any]] = {}
        for document in documents:
            value = deepcopy(document)
            identity = value["$id"]
            if identity in self._documents:
                raise ContractError("DUPLICATE_SCHEMA", identity)
            _SCHEMA_PROOFS.check(value)
            self._documents[identity] = value
        self._registry = Registry().with_resources(
            (key, Resource.from_contents(value)) for key, value in self._documents.items()
        )
        self._formats = FormatChecker()
        self._compiled_validators = OrderedDict()
        self._validator_lock = RLock()
        self._valid_values = OrderedDict()
        self._valid_bytes = 0
        self._valid_lock = RLock()
        def require_formats(value: Any) -> None:
            if isinstance(value, dict):
                name = value.get("format")
                if isinstance(name, str) and name not in self._formats.checkers:
                    raise ContractError("CONTRACT_FORMAT_UNAVAILABLE", name)
                for child in value.values():
                    require_formats(child)
            elif isinstance(value, list):
                for child in value:
                    require_formats(child)
        for document in self._documents.values():
            require_formats(document)

    @classmethod
    def builtin(cls) -> ContractCatalog:
        return cls(loads(path.read_bytes()) for path in sorted(data_directory("schema").glob("*.schema.json")))

    @classmethod
    def shared_builtin(cls) -> ContractCatalog:
        """One validated immutable builtin snapshot per class/process.

        Composition returns new catalogs; callers can still request a fresh
        builtin() for development resource checks. Failed builds are not cached.
        """
        with _SHARED_BUILTIN_LOCK:
            if cls not in _SHARED_BUILTINS:
                _SHARED_BUILTINS[cls] = cls.builtin()
            return _SHARED_BUILTINS[cls]

    def documents(self) -> list[dict[str, Any]]:
        return [deepcopy(self._documents[key]) for key in sorted(self._documents)]

    def schema(self, reference: str) -> dict[str, Any]:
        identity, fragment = urldefrag(reference)
        try:
            value = self._documents[identity]
            if fragment:
                if not fragment.startswith("/"):
                    raise KeyError(fragment)
                for part in fragment[1:].split("/"):
                    key = part.replace("~1", "/").replace("~0", "~")
                    value = value[int(key)] if isinstance(value, list) else value[key]
            return deepcopy(value)
        except (KeyError, IndexError, ValueError) as error:
            raise ContractError("UNKNOWN_SCHEMA", reference) from error

    def validate(self, reference: str, value: Any) -> Any:
        check_json(value)
        validator = self._validator(reference)
        first = next(validator.iter_errors(value), None)
        if first is not None:
            pointer = "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in first.absolute_path)
            raise ContractError("SCHEMA_VALIDATION_FAILED", first.message, "/" + pointer if pointer else "")
        return value

    def errors(self, reference: str, value: Any, *, limit: int = 32) -> list[ContractError]:
        """Bounded diagnostics; choose a discriminated variant before explaining it.

        Validation semantics are unchanged. Missing/ambiguous discriminators keep
        the union error instead of presenting failures from unrelated variants.
        """
        if type(limit) is not int or not 1 <= limit <= 32:
            raise ValueError('Diagnostic limit must be an integer from 1 to 32')
        check_json(value)
        result = []

        def variant_matches(variant, instance):
            if '$ref' in variant:
                variant = self.schema(variant['$ref'])
            props = variant.get('properties', {})
            # The operation/type discriminator selects a variant even when an
            # ordinary enum field (e.g. easing) is the invalid input itself.
            tags = {key: spec for key, spec in props.items() if 'const' in spec}
            if not tags:
                tags = {key: spec for key, spec in props.items() if 'enum' in spec}
            if tags:
                return all(key in instance and
                    (instance[key] == spec['const'] if 'const' in spec else instance[key] in spec['enum'])
                    for key, spec in tags.items())
            if 'oneOf' in variant:
                return any(variant_matches(v, instance) for v in variant['oneOf'])
            return variant.get('type') == 'object'

        def visit(error):
            variants = error.schema.get('oneOf') if isinstance(error.schema, dict) else None
            if variants and isinstance(error.instance, dict):
                selected = []
                for index, variant in enumerate(variants):
                    if variant_matches(variant, error.instance):
                        selected.append(index)
                if len(selected) == 1:
                    children = [child for child in error.context if child.schema_path and child.schema_path[0] == selected[0]]
                    if children:
                        for child in children:
                            visit(child)
                            if len(result) >= limit:
                                return
                        return
            parts = list(error.absolute_path)
            if error.validator == 'required' and isinstance(error.instance, dict):
                missing = next((key for key in error.validator_value if key not in error.instance), None)
                if missing is not None:
                    parts.append(missing)
            pointer = '/'.join(str(part).replace('~', '~0').replace('/', '~1') for part in parts)
            diagnostic = ContractError('SCHEMA_VALIDATION_FAILED', error.message[:2048], '/' + pointer if pointer else '')
            diagnostic.details = dict(field=pointer[-256:],
                expected=json.dumps({error.validator: error.validator_value}, ensure_ascii=False)[:512],
                actual=json.dumps(error.instance, ensure_ascii=False)[:512])
            result.append(diagnostic)

        for error in self._validator(reference).iter_errors(value):
            visit(error)
            if len(result) >= limit:
                break
        return result[:limit]

    def _validator(self, reference):
        with self._validator_lock:
            validator = self._compiled_validators.get(reference)
            if validator is None:
                self.schema(reference)
                validator = Draft202012Validator(
                    {"$ref": reference}, registry=self._registry, format_checker=self._formats)
                self._compiled_validators[reference] = validator
                if len(self._compiled_validators) > 128:
                    self._compiled_validators.popitem(last=False)
            else:
                self._compiled_validators.move_to_end(reference)
            return validator

    def prepare(self, *references):
        """Warm validator structures, never payload/identity/freshness decisions."""
        for reference in references:
            self._validator(reference)
        return self

    def validate_cached(self, reference: str, value: Any) -> Any:
        """Bounded, exact-value structural proofs; never cache domain relations.

        Catalogs are immutable after composition. Check transport limits before
        serialization, including on hits (JSON encoders otherwise coerce keys).
        """
        check_json(value)
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        size = len(raw.encode('utf-8'))
        if size > 256 * 1024:
            return self.validate(reference, value)
        key = (reference, raw)
        with self._valid_lock:
            if key in self._valid_values:
                self._valid_values.move_to_end(key)
                return value
        self.validate(reference, json.loads(raw))
        with self._valid_lock:
            if key not in self._valid_values:
                self._valid_values[key] = size
                self._valid_bytes += size
            while len(self._valid_values) > 4096 or self._valid_bytes > 8 * 1024 * 1024:
                _, removed = self._valid_values.popitem(last=False)
                self._valid_bytes -= removed
        return value

    def extend(self, documents: Iterable[dict[str, Any]]) -> ContractCatalog:
        return ContractCatalog([*self.documents(), *documents])

    def compose_nodes(self, definitions: Iterable[dict[str, Any]]) -> ContractCatalog:
        """Composition is explicit; declarations continue to own variant fields."""
        profiles = list(definitions)
        kinds = [profile["kind"] for profile in profiles]
        if len(kinds) != len(set(kinds)) or not kinds:
            raise ContractError("INVALID_NODE_TYPES", "Node type IDs must be unique and nonempty")
        references = []
        for profile in profiles:
            self.validate("urn:opendirector:contracts:v1:runtime#/$defs/NodeTypeDefinition", profile)
            schema = self.schema(profile["nodeSchemaRef"])
            if schema.get("properties", {}).get("kind", {}).get("const") != profile["kind"]:
                raise ContractError("NODE_TYPE_SCHEMA_MISMATCH", profile["kind"])
            references.append({"$ref": profile["nodeSchemaRef"]})
        documents = self.documents()
        core = next(d for d in documents if d["$id"] == CORE_ID)
        core["$defs"]["NodeKind"] = {"enum": kinds}
        core["$defs"]["Node"] = {"oneOf": references}
        return ContractCatalog(documents)

    def compose_project_collections(self, definitions: Iterable[dict[str, Any]]) -> ContractCatalog:
        profiles = list(definitions)
        documents = self.documents()
        project = next(d for d in documents if d["$id"] == "urn:opendirector:contracts:v1:project")
        state = project["$defs"]["ProjectState"]
        common = {"formatVersion", "project", "changeCursor"}
        declared = {d["collection"] for d in profiles}
        if not (set(state["properties"]) - common).issubset(declared):
            raise ContractError("INVALID_STORAGE_REGISTRY", "Cannot omit published collections")
        for definition in profiles:
            self.validate("urn:opendirector:contracts:v1:storage#/$defs/CollectionDefinition", definition)
            self.schema(definition["schemaRef"])
            name = definition["collection"]
            state["properties"][name] = {"type": "array", "items": {"$ref": definition["schemaRef"]}}
            if name not in state["required"]:
                state["required"].append(name)
        core = next(d for d in documents if d["$id"] == CORE_ID)
        core["$defs"]["ObjectVersion"]["properties"]["objectType"]["enum"] = [
            "project", *[d["recordType"] for d in profiles if d["mutable"]]]
        return ContractCatalog(documents)

    def extend_union(self, reference: str, variants: Iterable[str]) -> ContractCatalog:
        identity, fragment = urldefrag(reference)
        if not fragment.startswith("/$defs/") or fragment.count("/") != 2:
            raise ContractError("UNSUPPORTED_SCHEMA_REFERENCE", reference)
        name = fragment.rsplit("/", 1)[1]
        documents = self.documents()
        target = next(d for d in documents if d["$id"] == identity)["$defs"][name]
        if "oneOf" not in target:
            raise ContractError("INVALID_SCHEMA_EXTENSION", reference)
        for variant in variants:
            self.schema(variant)
            target["oneOf"].append({"$ref": variant})
        return ContractCatalog(documents)

    def bundle(self) -> dict[str, Any]:
        """Flatten the offline catalog for JS validation and TypeScript generation."""
        aliases: dict[tuple[str, str], str] = {}
        for identity, document in self._documents.items():
            group = identity.rsplit(":", 1)[1].replace("-", "_").title().replace("_", "")
            for name in document.get("$defs", {}):
                alias = group + name
                if alias in aliases.values():
                    raise ContractError("SCHEMA_NAME_COLLISION", alias)
                aliases[(identity, name)] = alias

        def rewrite(value: Any, identity: str) -> Any:
            if isinstance(value, list):
                return [rewrite(child, identity) for child in value]
            if not isinstance(value, dict):
                return value
            result = {key: rewrite(child, identity) for key, child in value.items()}
            if "$ref" in result:
                target, fragment = urldefrag(result["$ref"])
                target = target or identity
                prefix = "/$defs/"
                if not fragment.startswith(prefix):
                    raise ContractError("UNSUPPORTED_SCHEMA_REFERENCE", result["$ref"])
                name, *remaining = fragment[len(prefix):].split("/")
                alias = aliases.get((target, name))
                if not alias:
                    raise ContractError("UNKNOWN_SCHEMA", result["$ref"])
                result["$ref"] = "#/$defs/" + alias + ("/" + "/".join(remaining) if remaining else "")
            return result

        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "urn:opendirector:contracts:v1:bundle",
            "$ref": "#/$defs/RuntimeCapabilityCatalog",
            "$defs": {aliases[(identity, name)]: rewrite(schema, identity)
                      for identity, document in sorted(self._documents.items())
                      for name, schema in document.get("$defs", {}).items()},
        }


def builtin_node_definitions() -> list[dict[str, Any]]:
    return loads((data_directory("definitions") / "nodes.json").read_bytes())


def builtin_storage_definitions() -> list[dict[str, Any]]:
    return loads((data_directory("definitions") / "storage.json").read_bytes())
