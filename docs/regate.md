# Append-only Re-gate

`campaign-runner.py regate` evaluates explicitly named `done` units with the gate
exported by `git archive` from a named commit. It starts no campaign, backend,
download, preflight, Console or cleanup. It requires the retained workspace,
not retained raw data. The gate itself remains read-only.

```powershell
python scripts/campaign-runner.py --workspace-root <root> regate --campaign <id> `
  --unit <exact-unit-key> --unit <another-done-key> --gate-commit <reviewed-commit> `
  --resources <local-resource-map.json>
```

`--gate-repo` names the Git repository containing that commit when the runner is
an archive export. The command resolves the revision to a full commit id before
exporting it, so dirty working files are never executed. Only trusted, reviewed
gate commits should be named: this is execution of code, not a sandbox for it.
Every selected unit must already be `done`; missing/non-done units, duplicate
keys and claimed campaign runners refuse. Revoked execution approval does not
authorize a run, but does not prevent this gate-only operation. Historical ledger
schemas 5, 6 and 7 use a restricted, non-migrating open. Only inserts into
`gate_verdict` and `campaign_event` are authorized by default. Schema/meta and
all other tables remain unchanged; this is not authority for general Ledger
writes or run/resume migration. Other schema versions refuse.

`--resources` loads the local map exactly as `run` does (default:
`campaign-resources.local.json` beside this code). Its library locations and
directories are redacted with `policy.redactor(libraries)` before the verdict
reaches either the ledger or the supplement. No library contents are read.
Every library pinned by the campaign must be located by that map, as for `run`.
A missing entry refuses with exit 2 before exporting or running the gate, or
writing a report, verdict or supplement. A partial map is not enough for redaction.

For each evaluation it creates a unique `gate/<unit>/regate-<id>/report.json`,
appends a `final` row to `gate_verdict` with detail `regate`, and atomically appends
a `regate` campaign event binding the verdict id, gate commit, report path/hash
and new per-unit campaign-record supplement path/hash. Supplements live at
`<workspace>/provenance/campaign-regate/<id>.json`. Existing reports, verdicts,
events and `campaign-record.json` are not replaced. A repeated command appends
again. A crash or refused append can leave an unreferenced report/supplement;
only a committed ledger row/event records a verdict. A batch can be partially
recorded if a later gate/file operation fails. Retrying never replaces prior rows.

The command exits 0 when its requested evaluations were recorded, including a
failing gate; read each recorded `exit_code`, `outcome`, and `report_parsed`.
Timeouts/errors append an evaluation attempt too, possibly without a report/hash,
and are never represented as a passing verdict. Existing runner exit semantics
and gate run policy are unchanged.

## Author-only Opt-in

Without `--update-terminal-catalog`, even a passing re-gate leaves terminal
terms and the Catalog unchanged. The switch is **off by default**. Using it on
a real campaign remains solely the author's future decision; development and
tests do not authorize production use.

With `--update-terminal-catalog`, every selected unit must be `done` with
`terminal_reason=outputs_produced` and an existing `run_job_id`. The existing
Catalog run `<unit_key>:<run_job_id>` must have the same Catalog unit, campaign
id and manifest digest, and status `outputs_produced`. Missing/mismatched rows
refuse before evaluation. Identity is checked again after the gate, inside the
local update transaction. No new Catalog run is intentionally created.

Only a parsed strict gate with exit 0, no failures and no strict holds updates:

- `unit.terminal_reason` to `completed`, `gate_exit_final` to 0, `updated_at`,
  and `terminal_detail` to the new verdict id and report path/hash.
- The existing Catalog run via `CatalogPort.record_run`: status `completed`,
  final gate exit/token, and re-gate commit/report hash provenance. Other
  Catalog fields are preserved by its existing merge semantics.

The unit remains `done`. Original campaign records, prior verdicts, events and
reports remain immutable. The evaluation supplement and `regate` event describe
the append-only evaluation, before optional updates; the CLI result and the
subsequent `regate_update_intent` / `regate_update_result` events describe updates.

There is **no atomic cross-database transaction**. First the verdict is appended;
then local terminal terms and an intent event commit together; then the Catalog
port is called and a result event is appended. A crash after intent leaves
`unknown_pending`; an unacknowledged response is `unconfirmed` and does not prove
that no remote write occurred. An exception is `unknown_exception` (the remote
write may have happened). The real `CatalogPort` catches tool exceptions and
returns `{ok: false, reason: 'exception'}`; this shape is also `unknown_exception`,
not a definitive negative response. Only an acknowledged
success is `confirmed` / `catalog_updated=true`. Audit-write failure propagates,
leaving the intent, never a fabricated success. Local changes are not rolled back
on a Catalog failure. The author must reconcile pending/unconfirmed outcomes;
blind retries after partial updates are not a recovery protocol. Quiesce other
Catalog writers for future use: the existing port has no cross-database compare
and swap, so a Catalog race after the identity read cannot be made atomic here.
Failing/malformed/crashed/timed-out gates append attempts but update neither store.
