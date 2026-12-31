# Contributing

This is a dbt package. Keep runtime behavior dbt-native: macros should inspect
dbt graph metadata and user-provided vars rather than importing Python packages
or reading external files during dbt parse.

Semantic Rails owns the semantic contract schema, common validation-report
schema, and producer. Do not fork those contracts or copy the loader or
fingerprint implementation here. A vendored compatibility schema must remain
byte-identical to the engine artifact and have a CI drift check. The authoring
helper may call the public
`semantic_rails.contracts.export_semantic_contract` API outside dbt; runtime
macros must remain independent.

## Local verification

Use uv to run the integration checks in an isolated environment.

```shell
uv run --no-project --python 3.12 --with-requirements requirements-dev.txt bash scripts/run_integration_tests.sh
```

Run the checks relevant to your change during development. To test both
engine lines, run the command above once with each exact engine pin from
`compatibility.json` added before `bash`, for example
`--with semantic-rails==0.4.3`. CI verifies both lines and the runtime alone.
Release qualification requires the exact engine artifact for each line.

Each engine line has its own fixtures under `integration_tests/engine_<line>/`,
because engine 0.4 loads no 0.3 package. The script picks the installed
engine's line and fails for a line with no fixtures.

The macro runtime supports Python 3.10, but the engine-backed exporter follows
the engine floor of Python 3.11. Set `SKIP_EXPORT_TESTS=true` only for the
dedicated Python 3.10 runtime lane; release and candidate lanes must exercise
the exporter against an exact engine artifact.

### dbt v2 (Fusion)

Run the v2 smoke test in its own environment. The script pins the dbt CLI,
which includes DuckDB, and uses a temporary copy of the basic project.

```shell
uv run --python 3.12 scripts/check_dbt_v2.py
```

The expected `DBT_COLUMN_MISSING` error in the assertion verifies
that the macro rejects a contract that requires a missing column. The final
operation checks the same error in the JSON validation report.

## Release Rules

- Keep `dbt_project.yml` version aligned with `CHANGELOG.md`.
- Add or update integration tests for every new error code.
- Preserve stable error-code strings unless the changelog calls out a breaking change.
- Classify contract changes as `none`, `additive`, or `breaking`.
- Update the dbt binding schema, golden fixture, and compatibility tests together.
- Add dual-read support before any producer starts emitting a new major version.
- Do not add adapter-specific SQL to the main assertion macro.
- Keep `compatibility.json` aligned with dbt metadata, owned schema IDs, and
  exact release-test versions. Each engine line in `engine.lines` names its
  range, its newest tested release, that release's tag and commit, and its own
  `release_state`; the CI matrix and the release workflow test every line.
- Qualify an immutable engine commit, release the engine first, and require the
  engine tag to resolve to that approved commit before tagging this adapter.
- Keep each engine line's `release_state` at `candidate` while CI builds the
  approved commit, then change it to `released` only after the matching PyPI
  artifact is available. Released mode never falls back to source.

The engine-backed conformance lane (skipped only in the Python 3.10 runtime
lane) exports the authored package in
`integration_tests/engine_<line>/portable_customers`,
requires the package identity and metric IDs that the installed engine wheel's
metric portability corpus expects, and checks the resulting validation binding
against the native framework graph. It binds each semantic model to the
same-named model in `integration_tests/basic`, so a model or column that fixture
lacks fails here. Keep the corpus in the engine; do not copy it into this
repository or add engine imports to native runtime validation.
