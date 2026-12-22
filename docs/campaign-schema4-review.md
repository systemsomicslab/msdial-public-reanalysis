# Schema-4 next-campaign review

`plan-schema4` reads a **reviewed snapshot**, never migrates it, and writes a new
review directory. It cannot approve, download, launch a Console, start a backend,
change a pin or create a ledger. Existing stage4/stage4b processes are unaffected.

```shell
python scripts/campaign-runner.py --workspace-root <analysis-root> \
  --interactive-root <reviewed-interactive-checkout> \
  --catalog-root <catalog-checkout> plan-schema4 \
  --catalog <schema4-snapshot.sqlite> --purpose "Your analysis purpose" \
  --ledger <earlier-campaign/ledger.sqlite> \
  --out <NEW-review-directory> --inventory-out <NEW-inventory-directory> \
  --aif-manifest <earlier-campaign/campaign-manifest.json>
```

Repeat `--ledger` for all earlier campaigns. Every ledger is opened with
`mode=ro`, `query_only` and a read transaction, **never immutable**: committed WAL
rows must be included. The bundle records a digest of the read unit rows, not a
misleading hash of the base database without its WAL. No `Ledger` constructor is
used. Read-only SQLite can still need access to WAL shared-memory coordination.

## Pool policy

- Only a decided LC-MS separation enters; no text-based scientific fallback.
- Decided DDA/DIA/AIF/SWATH enters. Unknown acquisition or untargeted is
  header-pending. Contested classification is reviewed, never run.
- Unit-structured/unit-text targeted evidence excludes. Study-text-only targeted
  evidence enters last as header-pending. Stronger structured/manual targeted
  declarations exclude rather than being silently downgraded to study text.
- FullScan/MS1-only, PRM/product-only, MRM/SRM/SIM, non-CID fragmentation (including OAD/EAD/ETD/UVPD) and decided mobility
  exclude. Dispositions remain auditable. Historical outcomes are not inherited
  by changed scopes; current execution dispositions still exclude them.
- Only applicable execution-scoped dispositions prove completion/exclusion.
  Alias resolution proves identity, not execution coverage. A historical done or
  excluded ledger row without current coverage proof stays in review as
  `historical_scope_unverified`; a subset or positive-only execution cannot finish
  a whole Both unit. Administrative skips/cancellations are not permanent
  scientific exclusions. No possible duplicate is automatically scheduled.
- Both/Switching has two proposed run parts using the existing stage4b
  `curated.polarity_split_key` and parent/sibling contract. Bytes are counted once;
  hours cover the selected primary files per polarity. Ambiguous Both metadata
  gets a file-count range; switching files count twice. This review does not forge an approved triage or bypass
  the existing derived-selection validation at activation.

Decided units precede header-pending units, then study-text-only targeted units.
Inside each tier, AIF units estimated at >=24 hours go last. This threshold is an
ordering heuristic, **not** a scientific exclusion. Estimates are DDA 81 files/h,
DIA/SWATH 36, AIF 15-30. Unknown mode uses a clearly labelled 15-81 range, never a
guessed acquisition. Counts missing from metadata are flagged, not zero-hour jobs.

## Class and handoffs

Current projections and `unit_classification` supply scientific settings;
`analysis_unit` is used only for identity/study joins, never `_POOL_WHERE`.
Changed membership uses fresh projected sample factors and Catalog's Class
selection, with a ratifiable `All` abstention where no declared contrast exists.
Unchanged scopes retain the original sample rows and original file listing.
No saved acceptance is copied. Each proposal has its digest, assignment count,
sample-scope digest and explicit `requires_approval`.

An unresolved header-member/biological-sample mapping is **not** missing grouping
information. Such units stay `class_needed`, with selected/matched/expected member
counts, and emit no Class proposal, even `All`. Identity coverage with provenance
must be established first; no approval is inferred from a technical routing rule.

`manifest.json` uses `msdial-campaign-schema4-review.v1` and is explicitly
unapprovable by the executable campaign approval path. `class-proposals/` and
`handoffs/` contain **drafts**; handoff-review v1 carries every classification's
value/state/level/rule version, source projection hash, dispositions and proposed
run parts. These drafts deliberately are not accepted runnable handoffs.
Review/exclusion TSVs, per-repository/tier byte and hour summaries and Class
counts are included. An existing output directory is never overwritten.

## Activation boundary

This task builds the review, not an activated campaign. After WS0 and author
review, activation needs a **separate executable manifest and approval**, agreed
Console/library/runner pins, ratified current-scope Class records and validated
polarity triage. The Interactive pin must be >=0.5.73 (AIF amplitude cutoff fix).
Check the actual deployed commit, not only whether a stacked PR says merged.
Interactive's current schema-4 entry guard may still refuse review dispositions
for changed scope or study-text-only targeted evidence; reconcile those guards
explicitly before activation, never omit dispositions to sneak past them.
The same guard (`verify_handoff`) refuses the eight author-decided IC units, whose
Catalog separation stays Unknown, before it reads their approved decision
(`docs/campaign-ic-separation.md`). It fails closed; settle it before Interactive is
given a schema-4 Catalog.

## Inventory interpretation

Distinct download URLs are counted once within each repository/tier and once
globally. Shared objects can occur in multiple tier rows, so their bytes must not
be summed. Zero/unlisted/conflicting sizes are reported as unknown; byte totals
are lower bounds. Multiple distinct members of a shared project bundle are summed
once per path, not mistaken for conflicting sizes. The whole transfer includes
other units' members; required SCIEX scan sidecars and vendor-folder dependencies
are retained without becoming extra samples. Role filters come from the Catalog's current member projection;
mzXML-only inputs are not supported or converted by this tool.

The optional inventory lists all current units and exact MetaboBank/MB-POST
remaining units, separating excluded/finished scopes from review cases. Frozen
download-only AIF estimates use manifest Class assignment counts as a **proxy**
for files; raw headers may refine them. Shared archive claims are not additive.
No raw data, private paths, library inventory or local unit lists belong in the
public repository; keep generated bundles outside it.
