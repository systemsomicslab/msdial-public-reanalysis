# Campaign resource pause

`minimum_available_commit_gib` in the approved campaign policy defaults to **40 GiB**.
Before either diagnostic or production Console starts, Windows
`GlobalMemoryStatusEx.ullAvailPageFile` must report at least that capacity. This is
available commit, not physical RAM. A probe failure waits safely. Other platforms
do not substitute physical RAM; this Windows-specific probe is unavailable there.
An explicit policy value of zero disables the check; negative/nonfinite values refuse.

MemoryError, SQLite NOMEM, BUSY or LOCKED in the run loop/ledger work enters a
`resource` pause rather than counting a unit failure. `resource_wait` records the
reason, retry time and policy floor. Backoff is 60, 120, 300, then 600 seconds, capped
at 600. Recovery probes the ledger and memory floor and lifts only the resource pause.
An operator's pause is not lifted. A ledger unable to allocate cannot write its own
failure; the runner retains the reason for its first successful retry.

Startup/final ledger reads also back off rather than terminating on NOMEM/BUSY;
before a ledger is writable these waits can only be reported to stderr.
The heartbeat thread retries transient database/allocation failures. In-flight jobs
keep being polled, using cached job identities if the ledger cannot be read. No new
Console is admitted while resources are low, and observation never starts a second
Console. Existing backend timeout/cancellation rules still apply.

## Deployment

This change needs a new approved pin, **not** an in-place update of an active campaign.
Ledger schema **7** adds `resource` to its pause constraint. Opening a schema 1-6
ledger with the new runner migrates it transactionally, preserving rows, triggers
and foreign keys. Old runners must not open the resulting schema-7 ledger.
Do not repin or migrate a running campaign without its operator's deployment review.

The resource tests use fake clocks, synthetic ledgers and injected memory probes; they neither
stop processes nor start Console or download raw data.
