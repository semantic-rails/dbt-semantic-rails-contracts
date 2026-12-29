# /// script
# requires-python = ">=3.11"
# dependencies = ["dbt==2.0.20", "PyYAML>=6.0"]
# ///
"""Exercise the package through the dbt v2 CLI and its bundled DuckDB adapter."""

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "integration_tests"


def check_project(project: Path) -> None:
    def dbt(*args: str, expect_error: str | None = None) -> str:
        result = subprocess.run(
            ["dbt", *args, "--profiles-dir", "."],
            cwd=project,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        print(result.stdout, flush=True)
        if expect_error is None:
            result.check_returncode()
        elif result.returncode == 0 or expect_error not in result.stdout:
            raise SystemExit(f"Expected a dbt failure with {expect_error}")
        return result.stdout

    dbt("deps")
    dbt("parse")
    dbt("build", "--select", "customers")
    operation = ("run-operation", "semantic_rails_assert_contracts")
    dbt(*operation)  # Project vars cover a model, source, seed and snapshot.
    contract = yaml.safe_load((FIXTURES / "contracts/golden_composed_v1.yml").read_text())
    dbt(*operation, "--args", json.dumps({"contract": contract}))
    # dbt v2 builds customers_v1 and keeps customers as a pointer to the latest version.
    renamed = copy.deepcopy(contract)
    del renamed["binding"]["packages"][0]["resources"][0]["dbt_alias"]
    renamed["semantic"]["packages"][0]["resources"][0]["relation"] = "main.customers"
    dbt(*operation, "--args", json.dumps({"contract": renamed}))
    renamed["semantic"]["packages"][0]["resources"][0]["relation"] = "main.other_customers"
    dbt(*operation, "--args", json.dumps({"contract": renamed}), expect_error="DBT_RELATION_MISMATCH")
    columns = contract["semantic"]["packages"][0]["resources"][0]["columns"]
    columns.append({"name": "missing_v2_column", "required_by": []})
    drift = json.dumps({"contract": contract})
    dbt(*operation, "--args", drift, expect_error="DBT_COLUMN_MISSING")
    output = dbt("run-operation", "semantic_rails_contract_report", "--args", drift)
    reports = [json.loads(line) for line in output.splitlines() if line.lstrip().startswith("{")]
    if len(reports) != 1 or reports[0]["ok"] is not False or [
        issue["code"] for issue in reports[0]["issues"]
    ] != ["DBT_COLUMN_MISSING"]:
        raise SystemExit("Expected one failed report naming only the missing column")


def main() -> None:
    version = subprocess.check_output(["dbt", "--version"], text=True, stderr=subprocess.STDOUT)
    print(version, flush=True)
    if not re.search(r"\b2\.\d+\.\d+\b", version):
        raise SystemExit("Expected dbt v2")

    # Keep v2 artifacts and installed packages separate from the v1 suite.
    with TemporaryDirectory() as folder:
        project = Path(folder)
        for name in ("models", "seeds", "snapshots"):
            shutil.copytree(FIXTURES / "basic" / name, project / name)
        for name in ("dbt_project.yml", "profiles.yml"):
            shutil.copyfile(FIXTURES / "basic" / name, project / name)
        (project / "packages.yml").write_text(yaml.safe_dump({"packages": [{"local": str(ROOT)}]}))
        check_project(project)


if __name__ == "__main__":
    main()
