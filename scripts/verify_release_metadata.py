#!/usr/bin/env python3
"""Verify adapter, contract, tag, and approved engine identities."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parent.parent
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ENGINE_RELEASE_STATES = {"candidate", "released"}
PACKAGE_RELEASE_STATES = {"unreleased", "released"}
INSTALL_DOCS = ("README.md", "examples/packages.yml")
REVISION_RE = re.compile(r"""^\s*revision:\s*["']?([^"'\s#]+)""", re.MULTILINE)
VERSION_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
LINE_RE = re.compile(r"^\d+\.\d+$")


def _normalized_requirement(value: str) -> str:
    return value.lower().replace("_", "-").replace(" ", "")


def _requirement_present(rows: list[str], name: str, specifier: str) -> bool:
    expected = _normalized_requirement(name + specifier)
    return any(_normalized_requirement(row) == expected for row in rows)


def _resolve_remote_tag(repository: str, tag: str) -> str:
    result = subprocess.run(
        [
            "git",
            "ls-remote",
            repository,
            f"refs/tags/{tag}",
            f"refs/tags/{tag}^{{}}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    direct: str | None = None
    peeled: str | None = None
    for line in result.stdout.splitlines():
        sha, ref = line.split(maxsplit=1)
        if ref.endswith("^{}"):
            peeled = sha
        elif ref == f"refs/tags/{tag}":
            direct = sha
    resolved = peeled or direct
    if resolved is None:
        raise SystemExit(f"Engine tag {tag} was not found in {repository}.")
    return resolved


def _version_key(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in value.lstrip("v").split("."))


def _next_line(line: str) -> str:
    major, minor = line.split(".")
    return f"{major}.{int(minor) + 1}"


def _engine_lines(engine: dict) -> list[dict]:
    """Each supported engine line: its range, exact release-test version, tag and commit."""
    lines = engine.get("lines")
    if not isinstance(lines, list) or not lines:
        raise SystemExit("compatibility.json engine.lines must list at least one engine line.")
    names = [str(row.get("line")) for row in lines]
    if any(LINE_RE.fullmatch(name) is None for name in names):
        raise SystemExit("Every compatibility.json engine line must be MAJOR.MINOR, such as 0.4.")
    if names != sorted(names, key=_version_key) or len(set(names)) != len(names):
        raise SystemExit("compatibility.json engine.lines must be unique and in version order.")
    for row in lines:
        line = str(row["line"])
        version = str(row.get("release_test_version"))
        if row.get("specifier") != f">={line},<{_next_line(line)}":
            raise SystemExit(f"Engine line {line} specifier must be >={line},<{_next_line(line)}.")
        if VERSION_RE.fullmatch(version) is None or not version.startswith(f"{line}."):
            raise SystemExit(f"Engine line {line} release_test_version must be an exact {line}.x release.")
        if row.get("tag") != f"v{version}":
            raise SystemExit(f"Engine line {line} tag must be v{version}.")
        if row.get("release_state") not in ENGINE_RELEASE_STATES:
            raise SystemExit(f"Engine line {line} release_state must be candidate or released.")
        candidate_sha = row.get("engine_candidate_sha")
        if not isinstance(candidate_sha, str) or SHA_RE.fullmatch(candidate_sha) is None:
            raise SystemExit(f"Engine line {line} requires an exact engine_candidate_sha.")
    expected = f">={names[0]},<{_next_line(names[-1])}"
    if engine.get("specifier") != expected:
        raise SystemExit(f"compatibility.json engine.specifier must be {expected}, spanning every line.")
    return lines


def _check_install_revisions(version: str, package_release_state: str) -> None:
    """Documented installs must name a ref that exists.

    A released package documents its own tag. Before that, the docs name main,
    a full commit SHA, or an earlier version's tag.
    """
    tag = f"v{version}"
    for name in INSTALL_DOCS:
        revisions = REVISION_RE.findall((ROOT / name).read_text(encoding="utf-8"))
        if not revisions:
            raise SystemExit(f"{name} must document an install revision.")
        for revision in revisions:
            if package_release_state == "released":
                ok = revision == tag
            elif VERSION_TAG_RE.fullmatch(revision):
                ok = _version_key(revision) < _version_key(version)
            else:
                ok = revision == "main" or SHA_RE.fullmatch(revision) is not None
            if not ok and package_release_state == "released":
                raise SystemExit(
                    f"{name} installs revision {revision}; package {tag} is released, "
                    f"so document {tag}."
                )
            if not ok:
                raise SystemExit(
                    f"{name} installs revision {revision}, but {tag} is not released yet. "
                    "Use main, a full commit SHA, or an earlier tag."
                )


def _append_github_values(path: Path, rows: dict[str, str]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        for key, value in rows.items():
            if "\n" in value or "\r" in value:
                raise SystemExit(f"GitHub output {key} must be a single line.")
            handle.write(f"{key}={value}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default=None)
    parser.add_argument("--verify-engine-tag", action="store_true")
    parser.add_argument("--github-env", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    args = parser.parse_args(argv)

    manifest = json.loads((ROOT / "compatibility.json").read_text(encoding="utf-8"))
    project = yaml.safe_load((ROOT / "dbt_project.yml").read_text(encoding="utf-8"))
    package = manifest["package"]
    engine = manifest["engine"]
    dbt = manifest["dbt"]
    adapter = manifest["dbt_adapter"]
    package_release_state = package.get("release_state")

    version = str(project["version"])
    if (
        package.get("name") != "dbt-semantic-rails-contracts"
        or package.get("dbt_project_name") != project["name"]
        or package.get("version") != version
        or package.get("runtime_python") != ">=3.10"
        or package.get("export_python") != ">=3.11"
    ):
        raise SystemExit(
            "compatibility.json package identity must match dbt_project.yml."
        )
    if args.tag is not None and args.tag != f"v{version}":
        raise SystemExit(
            f"Release tag {args.tag} does not match package version v{version}."
        )
    if package_release_state not in PACKAGE_RELEASE_STATES:
        raise SystemExit(
            "compatibility.json package.release_state must be unreleased or released."
        )
    if args.tag is not None and package_release_state != "released":
        raise SystemExit(
            f"Set compatibility.json package.release_state to released before tagging {args.tag}."
        )
    _check_install_revisions(version, package_release_state)
    if manifest.get("manifest_version") != 2:
        raise SystemExit("compatibility.json manifest_version must be 2.")
    if engine.get("name") != "semantic-rails":
        raise SystemExit("compatibility.json engine.name must be semantic-rails.")
    lines = _engine_lines(engine)

    requirements = [
        row.strip()
        for row in (ROOT / "requirements-dev.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if row.strip() and not row.lstrip().startswith("#")
    ]
    expected_requirements = (
        ("semantic-rails", str(engine["specifier"])),
        ("dbt-core", str(dbt["specifier"])),
        (str(adapter["name"]), str(adapter["specifier"])),
    )
    for name, specifier in expected_requirements:
        if not _requirement_present(requirements, name, specifier):
            raise SystemExit(
                f"requirements-dev.txt must contain the compatibility requirement {name}{specifier}."
            )

    expected_prefix = "https://semantic-rails.com/schemas/"
    local_schema_names = set(manifest["adapter_owned_schema_files"]) | {
        "validation_report.v1.json"
    }
    baseline_schema_names = {
        path.name
        for path in (ROOT / "compatibility" / "baseline" / "v1").glob("*.json")
    }
    if baseline_schema_names != set(manifest["adapter_owned_schema_files"]):
        raise SystemExit(
            "The immutable v1 baseline must contain every adapter-owned schema exactly once."
        )
    for contract_name, contract in manifest["contracts"].items():
        schema_id = str(contract["schema_id"])
        if not schema_id.startswith(expected_prefix):
            raise SystemExit(f"{contract_name} schema_id must use {expected_prefix}.")
        schema_name = Path(urlparse(schema_id).path).name
        if schema_name not in local_schema_names:
            continue
        schema_path = ROOT / "schemas" / schema_name
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        if schema.get("$id") != schema_id:
            raise SystemExit(
                f"{schema_path.name} $id does not match compatibility.json."
            )

    resolved_tags: dict[str, str] = {}
    if args.verify_engine_tag:
        for row in lines:
            if row["release_state"] != "released":
                raise SystemExit(
                    f"Set engine line {row['line']} release_state to released only "
                    "after the approved engine artifact is on PyPI."
                )
            resolved = _resolve_remote_tag(str(engine["repository"]), str(row["tag"]))
            if resolved != row["engine_candidate_sha"]:
                raise SystemExit(
                    f"Engine tag {row['tag']} resolves to {resolved}, "
                    f"not approved candidate {row['engine_candidate_sha']}."
                )
            resolved_tags[str(row["tag"])] = resolved

    engine_lines = {
        str(row["line"]): {
            "release_state": str(row["release_state"]),
            "pin": f"{engine['name']}=={row['release_test_version']}",
            "candidate_sha": str(row["engine_candidate_sha"]),
        }
        for row in lines
    }
    if args.github_env is not None:
        rows = {
            "ADAPTER_VERSION": version,
            "DBT_RELEASE_TEST_VERSION": str(dbt["release_test_version"]),
            "DBT_ADAPTER_RELEASE_TEST_VERSION": str(adapter["release_test_version"]),
            "ENGINE_PINS": " ".join(row["pin"] for row in engine_lines.values()),
        }
        _append_github_values(args.github_env, rows)
    if args.github_output is not None:
        _append_github_values(
            args.github_output,
            {"engine_lines": json.dumps(engine_lines, sort_keys=True, separators=(",", ":"))},
        )

    print(
        json.dumps(
            {
                "ok": True,
                "package": package,
                "engine": {
                    "specifier": engine["specifier"],
                    "lines": lines,
                    "resolved_tag_shas": resolved_tags,
                },
                "dbt": dbt,
                "dbt_adapter": adapter,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
