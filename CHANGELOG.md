# Changelog

## 0.3.0

Not tagged yet. The contract stays format 1, binding version 1, and the dbt
macros read the same payloads as before.

- CI checks the dbt v2 (Fusion) CLI with DuckDB, including a contract that
  must fail for a missing column.
- Supports Semantic Rails engine 0.3.x and 0.4.x side by side. The export helper
  needs `semantic-rails>=0.3,<0.5`; dbt runtime still needs no engine.
- `compatibility.json` is manifest version 2: `engine.lines` declares each
  supported line's range, exact release-test version (0.3.8 and 0.4.3), tag,
  approved commit and `release_state`. CI tests every line at its exact pin
  from PyPI, with minimum and latest dbt, and the release workflow tests the
  source archive against each line's wheel. Release provenance is version 2 and
  lists one engine wheel per line.
- Engine fixtures live per line in `integration_tests/engine_0_3/` and
  `integration_tests/engine_0_4/` (0.4 loads no 0.3 package), and the
  integration script picks the installed engine's line. Set
  `SEMANTIC_RAILS_ENGINE_SPEC` to run it against one line with `uv`.
- When engine 0.4 reads warehouse types, it drops each column the table lacks.
  The exporter keeps those columns, typed where the warehouse has them, so the
  gate still fails on a missing column. Engine 0.3 exports are unchanged.
- `--physical-types false` exports from the package files alone, so a committed
  contract can be compared with a fresh export with or without a warehouse.
- Tests cover the 0.4 contract shape in the macros: schema-qualified relations,
  untyped columns and an empty `required_by`.
- The assertion compares the table name in a schema-qualified `relation` with
  the dbt alias, or a source's identifier. A model that builds another table
  name than the package reads now fails with `DBT_RELATION_MISMATCH`: set
  `alias` in dbt, or change `table:` in the package. A `dbt_alias`,
  `dbt_identifier` or `dbt_relation_name` in the binding wins. The name of
  dbt's latest version pointer matches too, when dbt builds one.
- `export_semantic_rails_contract.py --check FILE` exits 1 with
  `CONTRACT_OUT_OF_DATE` when a committed contract and the package differ in
  models, table names or columns. It writes nothing.
- `ValidationReportV1` reports validator version 0.3.0.
- CI checks the engine's metric portability corpus against the native dbt
  validation binding.
- The metric portability lane exports an authored package
  (now `integration_tests/engine_0_3/portable_customers`) checked against the engine corpus's
  package identity and metric IDs, instead of translating the corpus with the
  MetricFlow importer that engine 0.3.2 removes. The export fixture uses the
  package shapes engine 0.3.2 requires (list entity keys, one model per
  `model:` file); engine 0.3.0 loads them too.
- `compatible` type checks accept a `uuid` column for `string` (and a string
  column for `uuid`), and a zoned column (`timestamptz`,
  `timestamp with time zone`, `timestamp_tz`) for `timestamp`. A `timestamp_tz`
  requirement needs a zoned column. `exact` is unchanged.
- Macro argument types in `macros/schema.yml` use dbt's type names, so dbt 1.12
  parses the package without warnings.
- `run_semantic_rails_contract_matrix.py --contract-file` checks one dbt project
  against a committed contract file.
- The README installs from `main` until `v0.3.0` is tagged.
  `compatibility.json` records `package.release_state`, and
  `verify_release_metadata.py` rejects a documented install revision that is
  not yet published.

## 0.2.0

Never tagged; its changes first ship in 0.3.0.

- Adds strict composed contract format v1 and dbt binding v1 validation.
- Joins engine-owned semantic requirements to dbt bindings by package and
  semantic model identifiers.
- Delegates semantic parsing and fingerprinting to the public Semantic Rails
  producer API.
- Adds `ValidationReportV1`, schemas, golden fixtures, and stable version and
  composition error codes.
- Preserves legacy combined payload reads with an explicit deprecation warning;
  all tooling now writes composed v1.
- Adds minimum/latest dbt compatibility CI, immutable engine-candidate
  qualification, and a build-once verified tag release workflow.
- Adds machine-readable compatibility and release-provenance manifests tying
  adapter artifacts to the exact approved engine commit and wheel.
- Uses dbt Core 1.11.2 as the minimum supported release because 1.11.0 and
  1.11.1 were yanked for installation issues.

## 0.1.0

Initial public release candidate.

- Adds `semantic_rails_assert_contracts` for dbt graph contract checks.
- Adds `semantic_rails_contract_report` for non-failing adoption reports.
- Adds `semantic_rails_required_columns` as an optional live relation test.
- Adds `scripts/export_semantic_rails_contract.py` for generating dbt vars from Semantic Rails YAML.
- Adds integration tests covering positive and negative contract drift cases.
- Adds support for dbt source, seed, and snapshot graph resources plus optional relation metadata checks.
- Adds `scripts/run_semantic_rails_contract_matrix.py` for aggregating contract checks across multiple dbt projects/connectors.
- Adds `scripts/run_live_adapter_smoke_tests.py` for optional live connector smoke tests across Athena, BigQuery, Databricks, MotherDuck, Redshift, and Snowflake.
