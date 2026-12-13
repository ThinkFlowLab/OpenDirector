"""Validate source contracts or export the deterministic web catalog."""
import argparse
import json
from pathlib import Path
import sys

from .catalog import ContractCatalog, ContractError, builtin_node_definitions, builtin_storage_definitions, data_directory, loads


def composed_catalog() -> ContractCatalog:
    return ContractCatalog.builtin().compose_nodes(builtin_node_definitions()).compose_project_collections(builtin_storage_definitions())


def check_examples(catalog: ContractCatalog) -> int:
    count = 0
    for filename, group in [("nodes.example.json", "core"), ("commands.example.json", "commands"), ("files.example.json", "files"), ("host.example.json", "host"), ("sync.example.json", "sync"), ("recycle.example.json", "recycle"), ("canvas.example.json", "canvas"),('models.example.json','models'),('jobs.example.json','jobs'),('assistant.example.json','assistant'),('assistant-tools.example.json','assistant-tools'),('skills.example.json','skills'),('web.example.json','web'),('motion.example.json','motion')]:
        # Counterexample containers intentionally include invalid transport values.
        # Validate each payload, not the enclosing test fixture, with strict limits.
        example = json.loads((data_directory("examples") / filename).read_bytes())
        for case in example["valid"]:
            catalog.validate(f"urn:opendirector:contracts:v1:{group}#/$defs/{case['schema']}", case["value"])
            count += 1
        for case in example.get("invalid", []):
            try:
                catalog.validate(f"urn:opendirector:contracts:v1:{group}#/$defs/{case['schema']}", case["value"])
            except ContractError:
                count += 1
            else:
                raise ContractError("INVALID_EXAMPLE_ACCEPTED", case["name"])
    catalog.validate("urn:opendirector:contracts:v1:project", loads(
        (data_directory("examples") / "complete-project.example.json").read_bytes()))
    return count + 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "export"])
    parser.add_argument("--check", action="store_true", help="Fail on generated schema drift")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        catalog = composed_catalog()
        if args.action == "check":
            count = check_examples(catalog)
            print(json.dumps({"status": "passed", "schemas": len(catalog.documents()), "examples": count}))
        else:
            output = args.output or data_directory("schema").parent / "generated/catalog.schema.json"
            content = json.dumps(catalog.bundle(), indent=2, ensure_ascii=False) + "\n"
            if args.check:
                if not output.is_file() or output.read_text(encoding="utf-8") != content:
                    raise ContractError("GENERATED_SCHEMA_DRIFT", str(output))
            else:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(content, encoding="utf-8")
            print(json.dumps({"status": "passed", "checked": args.check, "output": str(output)}))
        return 0
    except (ContractError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
