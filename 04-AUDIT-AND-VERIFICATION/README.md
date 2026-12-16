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

## Limits of the generated files (notes added 2026-12-15)

These notes were added after the 2026-12-15 audit read `graph.json` and `index.json` line by line. The JSON files themselves are unchanged. For current status see [`CURRENT-STATUS-2026-12-15.md`](../CURRENT-STATUS-2026-12-15.md).

- **`graph.json` is a snapshot of 2026-09-25 (JV-MNT-1950).** It is historical reachability evidence only and carries no baseline marker inside the file. It does not contain modules added later (for example the `f108_*`, `safety_binding`, `safety_reader`, `state_*` and `interlock_marker` modules) or imports added later to the safety gates. Never cite it as current reachability evidence.
- **`graph.json` fields `strmod_by`, `dashm_by` and `path_ref_by` are string-mention fields (JV-MNT-1951).** They record that a module name, a `-m` reference or a path appears as text in another file. They are not imports and do not show that code is reached.
- **`index.json` is a historical snapshot (JV-MNT-1962).** It was produced by the same 2026-09-25/26 audit against baseline HEAD `3433984` (the baseline named in `integrity.md` and `REPO_MAP.md`) and carries no marker inside the file. It does not describe the current tree.
- **`index.json` is unsuitable as a secret scan (JV-SEC-1960).** Its `secret_keys` detector missed a PEM private-key test fixture that was present in a test file. An empty or clean `secret_keys` result proves nothing; use a real secret scanner.
- **`index.json` field `constants` omits annotated constants (JV-MNT-1963).** Constants declared with a type annotation (for example `FORBIDDEN_RELATIVE`, `ALLOWED_STRATEGIES`, `A2_HIGH_RISK_MEANS`) are missing from that field, so the field is not a complete list of module constants.
- **`index.json` headings are unreliable (JV-MNT-1964).** Heading text is truncated at 40 characters, and some entries are contaminated by code comments (lines starting with `#` inside code were recorded as headings).
- **`index.json` field `path_refs` contains regex artefacts and dangling references (JV-MNT-1965).** Some entries are fragments produced by the extraction pattern, not real paths, and some name files that do not exist in the tree. Check a path against the tree before relying on it.
- **Reference limitations of the retained snapshot (JV-SEC-1961, accepted).** `index.json` `path_refs` also includes references of these types: an assistant memory file name and tool session identifiers. The values are not repeated here.

Banners and redactions added on 2026-12-15 (fix1215 W6c) are the only changes made to these files since they were copied: `SUPERSEDED` banners on `REPO_MAP.md`, `IMPORT_GRAPH.md` and `ENTRY_POINTS.md`, historical banners on `AUDIT_PROMPT.md` and `SESSION_LEDGER_2026-09-26.md`, and replacement of a local profile path and tool session identifiers with placeholders. Apart from those marked changes the files are as copied.
