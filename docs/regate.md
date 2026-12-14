# Append-only Re-gate

`campaign-runner.py regate` evaluates explicitly named `done` units with the gate
exported by `git archive` from a named commit. It starts no campaign, backend,
download, preflight, Console or cleanup. It requires the retained workspace,
not retained raw data. The gate itself remains read-only.

```powershell
python scripts/campaign-runner.py --workspace-root <root> regate --campaign <id> `
  --unit <exact-unit-key> --unit <another-done-key> --gate-commit <reviewed-commit>
```

`--gate-repo` names the Git repository containing that commit when the runner is
an archive export. The command resolves the revision to a full commit id before
exporting it, so dirty working files are never executed. Only trusted, reviewed
gate commits should be named: this is execution of code, not a sandbox for it.
Every selected unit must already be `done`; missing/non-done units, duplicate
keys and claimed campaign runners refuse. Revoked execution approval does not
authorize a run, but does not prevent this gate-only operation. Historical ledger
schemas that require a migration refuse; this command never migrates them.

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

There is deliberately no terminal/Catalog update option. Even a passing re-gate
leaves `unit.state`, `terminal_reason`, `gate_exit_final`, the original campaign
record and the Catalog run record unchanged. A future opt-in route would need
the author's decision: it could change `outputs_produced` to `completed`, the
stored final exit/report terms and the Catalog gate token. None is done here.
