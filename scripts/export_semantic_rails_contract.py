#!/usr/bin/env python3
"""Compose a dbt binding with an engine-produced Semantic Rails contract."""

from __future__ import annotations

import argparse
import copy
import inspect
import sys
from pathlib import Path
from typing import Any, Callable

try:
    import yaml
except ModuleNotFoundError:
    yaml = None  # type: ignore[assignment]


EngineExporter = Callable[..., dict[str, Any]]
SUPPORTED_ENGINES = "semantic-rails>=0.3,<0.5"


def engine_exporter() -> EngineExporter:
    """Return the one supported engine producer API.

    Keeping this import at one boundary makes an API rename explicit while the
    dbt package remains Python-free at dbt parse and execution time.
    """

    try:
        from semantic_rails.contracts import export_semantic_contract
    except (ImportError, ModuleNotFoundError) as exc:
        raise SystemExit(
            "Semantic Rails with the public contract producer API is required for export. "
            f"Install {SUPPORTED_ENGINES}; dbt runtime macros do not import it."
        ) from exc
    return export_semantic_contract


def _accepts_physical_types(producer: EngineExporter) -> bool:
    try:
        return "physical_types" in inspect.signature(producer).parameters
    except (TypeError, ValueError):
        return False


def _keep_every_column(untyped: Any, typed: Any) -> Any:
    """The typed export, plus each column the warehouse lacked, in the untyped export's order.

    Engine 0.4 drops a column its table lacks when it reads warehouse types. A
    contract must keep it, so the gate fails on it instead of forgetting it.
    Engine 0.3 never drops one, so its typed export comes back unchanged.
    """
    try:
        typed_resources = {
            (package["package_id"], resource["semantic_model_id"]): resource
            for package in typed["semantic"]["packages"]
            for resource in package["resources"]
        }
        for package in untyped["semantic"]["packages"]:
            for resource in package["resources"]:
                found = typed_resources[package["package_id"], resource["semantic_model_id"]]
                typed_columns = {column["name"]: column for column in found["columns"]}
                resource["columns"] = [typed_columns.get(column["name"], column) for column in resource["columns"]]
    except (KeyError, TypeError) as exc:
        raise SystemExit("Cannot reconcile typed and untyped Semantic Rails contract resources") from exc
    return untyped


def load_semantic_contract(
    path: Path,
    exporter: EngineExporter | None = None,
    *,
    physical_types: bool = True,
) -> dict[str, Any]:
    """Ask the engine for the semantic contract of one package.

    With ``physical_types`` (the engines' own default), column types come from
    the package's local DuckDB file where it has the column. Without it, the
    export reads the package files alone. Either way every column the package
    needs stays in the contract.
    """
    producer = exporter or engine_exporter()
    if not _accepts_physical_types(producer):
        payload = producer(path)
    elif physical_types:
        payload = _keep_every_column(producer(path, physical_types=False), producer(path, physical_types=True))
    else:
        payload = producer(path, physical_types=False)
    if not isinstance(payload, dict):
        raise SystemExit("semantic_rails.contracts.export_semantic_contract must return a mapping")
    if payload.get("contract_format_version") != 1:
        raise SystemExit("Semantic Rails producer returned an unsupported contract_format_version; expected 1")
    semantic = payload.get("semantic")
    if not isinstance(semantic, dict):
        raise SystemExit("Semantic Rails producer returned no semantic mapping")
    packages = semantic.get("packages")
    if not isinstance(packages, list) or not packages:
        raise SystemExit("Semantic Rails producer returned no semantic packages")
    return copy.deepcopy(payload)


def parse_model_map(values: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for value in values:
        left, sep, right = value.partition("=")
        if not sep or not left.strip() or not right.strip():
            raise SystemExit(f"Invalid --model-map value {value!r}; expected semantic_model=dbt_model")
        out[left.strip()] = right.strip()
    return out


def selected_semantic_contract(payload: dict[str, Any], include: set[str]) -> dict[str, Any]:
    if not include:
        return payload
    found: set[str] = set()
    packages: list[dict[str, Any]] = []
    for raw_package in payload["semantic"]["packages"]:
        package = dict(raw_package)
        resources: list[dict[str, Any]] = []
        for raw_resource in package.get("resources", []):
            resource_id = str(raw_resource.get("semantic_model_id") or "")
            if resource_id in include:
                resources.append(dict(raw_resource))
                found.add(resource_id)
        if resources:
            package["resources"] = resources
            packages.append(package)
    missing = sorted(include - found)
    if missing:
        raise SystemExit("Unknown --include-model value(s): " + ", ".join(missing))
    payload["semantic"]["packages"] = packages
    return payload


def validate_args(args: argparse.Namespace) -> None:
    if args.dbt_resource_type != "model" and any(
        value is not None for value in (args.dbt_version, args.latest_version, args.access)
    ):
        raise SystemExit("--dbt-version, --latest-version, and --access only apply to --dbt-resource-type model")
    if args.dbt_resource_type != "model" and args.require_model_version:
        raise SystemExit("--require-model-version only applies to --dbt-resource-type model")
    if args.dbt_resource_type == "source" and not args.dbt_source_name:
        raise SystemExit("--dbt-source-name is required when --dbt-resource-type source is used")


def dbt_binding_resource(
    semantic_resource: dict[str, Any],
    args: argparse.Namespace,
    model_map: dict[str, str],
) -> dict[str, Any]:
    model_id = str(semantic_resource.get("semantic_model_id") or "")
    if not model_id:
        raise SystemExit("Engine-produced semantic resources must include semantic_model_id")
    dbt_model = model_map.get(model_id, f"{args.dbt_model_prefix}{model_id}{args.dbt_model_suffix}")
    row: dict[str, Any] = {
        "semantic_model_id": model_id,
        "dbt_resource_type": args.dbt_resource_type,
        "dbt_model": dbt_model,
    }
    if args.dbt_package:
        row["dbt_package"] = args.dbt_package
    if args.dbt_resource_type == "source":
        row["dbt_source_name"] = args.dbt_source_name
        row["dbt_source_table"] = dbt_model
    elif args.dbt_resource_type == "model":
        if args.dbt_version is not None:
            row["dbt_version"] = args.dbt_version
            row["latest_version"] = (
                args.latest_version if args.latest_version is not None else args.dbt_version
            )
        elif args.latest_version is not None:
            row["latest_version"] = args.latest_version
        if args.access is not None:
            row["access"] = args.access
        row["contract_enforced"] = args.contract_enforced

    for output_key, arg_value in {
        "dbt_alias": args.dbt_alias,
        "dbt_schema": args.dbt_schema,
        "dbt_database": args.dbt_database,
        "dbt_identifier": args.dbt_identifier,
        "dbt_relation_name": args.dbt_relation_name,
    }.items():
        if arg_value is not None:
            row[output_key] = arg_value
    return row


def build_contract(
    args: argparse.Namespace,
    *,
    exporter: EngineExporter | None = None,
) -> dict[str, Any]:
    validate_args(args)
    semantic_path = Path(args.semantic_package).expanduser().resolve()
    physical_types = getattr(args, "physical_types", True)
    payload = load_semantic_contract(semantic_path, exporter=exporter, physical_types=physical_types)
    payload = selected_semantic_contract(payload, set(args.include_model or []))
    model_map = parse_model_map(args.model_map or [])

    binding_packages: list[dict[str, Any]] = []
    for semantic_package in payload["semantic"]["packages"]:
        package_id = semantic_package.get("package_id")
        if not isinstance(package_id, str) or not package_id:
            raise SystemExit("Engine-produced semantic packages must include package_id")
        resources = [
            dbt_binding_resource(dict(resource), args, model_map)
            for resource in semantic_package.get("resources", [])
        ]
        if not resources:
            raise SystemExit(f"Engine-produced semantic package {package_id} has no selected resources")
        binding_packages.append(
            {
                "package_id": package_id,
                "policy": {
                    "severity": args.severity,
                    "require_model_contract": (
                        args.contract_enforced if args.dbt_resource_type == "model" else False
                    ),
                    "require_model_version": (
                        args.require_model_version if args.dbt_resource_type == "model" else False
                    ),
                    "type_check": args.type_check,
                    "allow_extra_columns": args.allow_extra_columns,
                },
                "resources": resources,
            }
        )

    payload["binding"] = {
        "kind": "dbt",
        "binding_version": 1,
        "packages": binding_packages,
    }
    return payload


def contract_resources(payload: Any) -> dict[str, dict[str, tuple[str, dict[str, str]]]]:
    """Per package and semantic model: its relation and its columns, keyed by lowercase name."""
    return {
        package["package_id"]: {
            resource["semantic_model_id"]: (
                str(resource.get("relation") or ""),
                {column["name"].lower(): column["name"] for column in resource["columns"]},
            )
            for resource in package["resources"]
        }
        for package in payload["semantic"]["packages"]
    }


def out_of_date(args: argparse.Namespace) -> list[str]:
    """What the committed contract no longer shares with the package files, one line each."""
    path = Path(args.check).expanduser()
    try:
        committed = yaml.safe_load(path.read_text(encoding="utf-8"))
        committed = committed.get("vars", committed)
        contract = contract_resources(committed.get("semantic_rails_contracts", committed))
    except (OSError, yaml.YAMLError, AttributeError, KeyError, TypeError) as exc:
        raise SystemExit(f"{path} holds no readable composed Semantic Rails contract: {exc!r}") from exc
    include = set(args.include_model or [])
    payload = load_semantic_contract(Path(args.semantic_package).expanduser().resolve(), physical_types=False)
    lines: list[str] = []
    for package_id, models in contract_resources(selected_semantic_contract(payload, include)).items():
        if package_id not in contract:
            lines.append(f"{package_id}: the contract doesn't have this package")
            continue
        committed_models = {k: v for k, v in contract[package_id].items() if not include or k in include}
        for model in sorted(models.keys() | committed_models.keys()):
            if model not in committed_models:
                lines.append(f"{model}: the package has this model, the contract doesn't have it")
                continue
            if model not in models:
                lines.append(f"{model}: the contract has this model, the package doesn't have it")
                continue
            (relation, columns), (old_relation, old_columns) = models[model], committed_models[model]
            if relation.lower() != old_relation.lower():
                lines.append(f"{model}: the package reads table {relation}, the contract has {old_relation}")
            for key in sorted(columns.keys() - old_columns.keys()):
                lines.append(f"{model}: the package reads column {columns[key]}, the contract doesn't have it")
            for key in sorted(old_columns.keys() - columns.keys()):
                lines.append(f"{model}: the contract has column {old_columns[key]}, the package doesn't read it")
    return lines


def bool_arg(value: str) -> bool:
    return value.lower() in {"1", "true", "yes", "on"}


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description=__doc__)
    value.add_argument("semantic_package", help="Semantic Rails package directory or single-file package")
    value.add_argument("--output", "-o", help="Write YAML to this path instead of stdout")
    value.add_argument(
        "--check",
        metavar="FILE",
        help=(
            "Write nothing; exit 1 when the contract in FILE (an exported contract, or a dbt_project.yml "
            "with vars.semantic_rails_contracts) no longer has the package's models, tables and columns"
        ),
    )
    value.add_argument(
        "--dbt-package",
        default="",
        help="Expected dbt package/project name; defaults to the active root project when omitted",
    )
    value.add_argument(
        "--dbt-resource-type",
        default="model",
        choices=["model", "source", "seed", "snapshot"],
        help="dbt graph resource type to bind Semantic Rails resources to",
    )
    value.add_argument("--dbt-source-name", default=None)
    value.add_argument("--dbt-model-prefix", default="")
    value.add_argument("--dbt-model-suffix", default="")
    value.add_argument(
        "--model-map",
        action="append",
        default=[],
        help="Explicit mapping semantic_model=dbt_model; may be repeated",
    )
    value.add_argument(
        "--include-model",
        action="append",
        default=[],
        help="Only export this Semantic Rails model id; may be repeated",
    )
    value.add_argument("--dbt-version", type=int, default=None)
    value.add_argument("--latest-version", type=int, default=None)
    value.add_argument("--access", default=None, choices=["private", "protected", "public"])
    value.add_argument("--dbt-alias", default=None)
    value.add_argument("--dbt-schema", default=None)
    value.add_argument("--dbt-database", default=None)
    value.add_argument("--dbt-identifier", default=None)
    value.add_argument("--dbt-relation-name", default=None)
    value.add_argument("--severity", default="error", choices=["error", "warn"])
    value.add_argument("--type-check", default="ignore", choices=["ignore", "compatible", "exact"])
    value.add_argument("--contract-enforced", default=True, type=bool_arg)
    value.add_argument("--allow-extra-columns", default=True, type=bool_arg)
    value.add_argument("--require-model-version", default=False, type=bool_arg)
    value.add_argument(
        "--physical-types",
        default=True,
        type=bool_arg,
        help=(
            "Read column types from the package's local DuckDB file (default true). "
            "false exports from the package files alone, the same with or without a warehouse"
        ),
    )
    return value


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    if yaml is None:
        raise SystemExit("PyYAML is required. Install requirements-dev.txt or run with uv.")
    if args.check:
        if args.output:
            raise SystemExit("--check writes nothing; drop --output")
        lines = out_of_date(args)
        for line in lines:
            print(f"CONTRACT_OUT_OF_DATE {line}")
        print("Export the contract again and commit it." if lines else f"{args.check} is up to date.")
        return 1 if lines else 0
    payload = build_contract(args)
    text = yaml.safe_dump(payload, sort_keys=False)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
