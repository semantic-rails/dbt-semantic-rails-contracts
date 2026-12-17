#!/usr/bin/env python3
"""Generate checksums and machine-readable provenance for verified release bytes."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def artifact(path: Path) -> dict[str, Any]:
    return {
        "filename": path.name,
        "sha256": sha256(path),
        "size": path.stat().st_size,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-archive", type=Path, required=True)
    parser.add_argument("--engine-wheel-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--git-sha", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args(argv)

    manifest_path = ROOT / "compatibility.json"
    compatibility = json.loads(manifest_path.read_text(encoding="utf-8"))
    adapter_version = str(compatibility["package"]["version"])
    engine_lines = compatibility["engine"]["lines"]
    dbt_version = str(compatibility["dbt"]["release_test_version"])
    dbt_adapter_name = str(compatibility["dbt_adapter"]["name"])
    dbt_adapter_version = str(compatibility["dbt_adapter"]["release_test_version"])

    tested_engines = {str(row["release_test_version"]) for row in engine_lines}
    if version("semantic-rails") not in tested_engines:
        raise SystemExit("Installed engine is not a compatibility.json release-test version.")
    if version("dbt-core") != dbt_version:
        raise SystemExit("Installed dbt-core does not match compatibility.json release_test_version.")
    if version(dbt_adapter_name) != dbt_adapter_version:
        raise SystemExit(
            f"Installed {dbt_adapter_name} does not match compatibility.json release_test_version."
        )
    if not args.source_archive.is_file():
        raise SystemExit(f"Release source archive does not exist: {args.source_archive}")

    engine_candidates = []
    for row in engine_lines:
        wheels = sorted(args.engine_wheel_dir.glob(f"semantic_rails-{row['release_test_version']}-*.whl"))
        if len(wheels) != 1:
            raise SystemExit(f"Expected one exact semantic-rails {row['release_test_version']} wheel.")
        engine_candidates.append(
            {
                "distribution": compatibility["engine"]["name"],
                "line": row["line"],
                "version": row["release_test_version"],
                "tag": row["tag"],
                "source_commit": row["engine_candidate_sha"],
                "wheel": artifact(wheels[0]),
            }
        )

    schemas = []
    for path in sorted((ROOT / "schemas").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        schemas.append({**artifact(path), "schema_id": payload.get("$id")})

    source_artifact = artifact(args.source_archive)
    provenance = {
        "provenance_format_version": 2,
        "release": {
            "package": compatibility["package"]["name"],
            "version": adapter_version,
            "tag": args.tag,
            "source_commit": args.git_sha,
        },
        "engine_candidates": engine_candidates,
        "resolved_test_environment": {
            "python": platform.python_version(),
            "dbt-core": version("dbt-core"),
            dbt_adapter_name: version(dbt_adapter_name),
            "semantic-rails": sorted(tested_engines),
        },
        "artifacts": [source_artifact],
        "schemas": schemas,
        "compatibility_manifest": {
            **artifact(manifest_path),
            "manifest_version": compatibility["manifest_version"],
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(provenance, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (args.output.parent / "SHA256SUMS").write_text(
        f"{source_artifact['sha256']}  {source_artifact['filename']}\n",
        encoding="utf-8",
    )
    print(json.dumps(provenance, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
