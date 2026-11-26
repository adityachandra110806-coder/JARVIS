# 04-AUDIT-AND-VERIFICATION

Read-only products of the 2026-09-25/26 repository audit (inventory, import
graph, dead-code and duplicate analysis, docs drift, session ledgers, Council
ruling on the audit follow-ups) and the scripts in `tools/` that produced them.

These files were copied byte-for-byte from the original audit folder
(`jarvis-audit-2026-09-25`, top level and `tools/`; its `baseline/` and
`followups/` subfolders were not copied). They describe the repository as it
was on 2026-09-25/26 and use its old, pre-layout paths (`core/...` meaning
`01-CORE-ENGINE/core/...` today). They are historical records, not current
status: for current open findings see
`02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md`.

The scripts in `tools/` are kept only as a record of how these files were
made. They cannot be re-run as-is: they hard-code the original machine's
local folders (`C:\Users\...\jarvis-h0`, `...\jarvis-audit-2026-09-25`),
expect the old pre-layout repository paths, and read inputs from the
`baseline/` and `followups/` subfolders, which were not copied.
`AUDIT_STATE.yaml` is likewise kept verbatim, although it is not strictly
valid YAML.
