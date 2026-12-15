# Integrity record

## Baseline (Phase 0, taken 2026-09-25 22:56 IST, before any audit read)

The baseline files are in `baseline/`.

| Item | Baseline value | File |
|---|---|---|
| HEAD | `3433984e095882908c74dd379b26f3606e567252` | `head.txt` |
| `git status --porcelain` | ` M HANDOVER.md` plus 45 untracked top-level entries | `status_porcelain.txt` |
| Index stage entries (`git ls-files -s`) | recorded | `ls_files_stage.txt` |
| Tracked file list (`git ls-files -z`) | 319 files | `tracked.z` |
| Untracked directory set | recorded | `untracked_dirs.txt` |
| SHA-256 of `HANDOVER.md` | recorded | `handover_sha.txt` |
| Recent log, branches, remotes | recorded | `recent_log.txt`, `branches.txt`, `remotes.txt` (0 remotes) |

## Safeguards used throughout

- **Git:** `GIT_OPTIONAL_LOCKS=0` was set for every git command, so `git status` could not refresh `.git/index`.
- **Python:** `PYTHONDONTWRITEBYTECODE=1`. Every analysis script lived in `tools/` in this directory and read repository files as text. **No repository module was imported or executed.**
- **Not run:** pytest, any project CLI or service.
- **Databases:** no database was opened.
- **Writes:** none into the repository. All artifacts went to `C:\Users\<user>\Downloads\jarvis-audit-2026-09-25\`.
- **HANDOVER.md:** not edited during the audit.

## Final verification (Phase 12)

| Check | Result |
|---|---|
| `git status --porcelain` vs. baseline | **IDENTICAL** (`final_status_porcelain.txt`) |
| HEAD vs. baseline | **IDENTICAL** |
| `git ls-files -s` (every index entry, mode, blob hash) vs. baseline | **IDENTICAL** |
| SHA-256 of `HANDOVER.md` vs. baseline | **IDENTICAL** |
| Untracked directory set vs. baseline | **IDENTICAL** |
| Tracked files with mtime newer than the baseline | **0** |
| New non-hidden `__pycache__` directories since the baseline | **0** |

**Coverage invariant:** tracked (319) = inventoried with status (313) + excluded (0) + uncertain (6). **Reconciles.**

**Repository mutation: NONE. Incidents: none.**

## Explicit confirmations

- No files were deleted, moved or renamed.
- No source, configuration, tests or documentation were modified.
- No generated artifacts were created in the repository.
- No recommendation was implemented.

**Post-audit note:** after this verification, the Director appended a HANDOVER SS212 record of the audit, per the repository's normal append-only practice. That append happened after the audit's final integrity check and is not part of the audit itself.
