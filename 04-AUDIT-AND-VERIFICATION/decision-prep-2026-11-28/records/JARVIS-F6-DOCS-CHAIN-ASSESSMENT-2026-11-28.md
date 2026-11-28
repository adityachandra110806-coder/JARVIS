# F6 — revive-or-drop assessment of the old reviewed-but-uncommitted docs chain (Claude, 2026-11-28; preparation only)

Decision-list row F6. **Each revive/drop choice is Aditya's.** DEC-48 is already recorded as dropped (G-1(f)).
Method: dry-run `git apply --check` against master `87aaf21` (nothing was applied), both at the repo root and with `--directory=01-CORE-ENGINE` for code paths moved by the five-section layout; verdict lines read from each review's `RESULT.md`. Paths are relative to `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\`.

| Item | File(s) touched | Last review | Applies to 87aaf21? | Overtaken by later work? | Evidence suggests (not a decision) |
|---|---|---|---|---|---|
| DEC-48 CLAUDE.md v3c | `CLAUDE.md` | — | — | — | **Recorded DROPPED** (G-1(f), 2026-11-28). |
| CLAUDE.md v4 (A8's 8 inaccuracies) — `commit-prep-2026-10-19\claude-md-v4\out\CLAUDE-v4.diff` | `CLAUDE.md` | (no RESULT.md found beside it) | **No**: hunk at `CLAUDE.md:20` fails | Partly. The 2026-11-26/27 layout commits rewrote CLAUDE.md, and draft PR #4 corrects two more CLAUDE.md points. Some of A8's eight may already be fixed, but none were checked one by one. | Don't apply as-is. If revived, re-derive the still-valid corrections against current CLAUDE.md (and PR #4) as a fresh small PR. |
| C4 v2 — `sol-wave-2026-10-03\W-claude-md-c4-v2\C4-v2.patch` | `CLAUDE.md` | R-claude-md-c4-v2-6b2eec8: **PASS** (at 6b2eec8) | **No**: hunk at `CLAUDE.md:53` fails | CLAUDE.md now describes `core/objection.py` (C-4) in its Status section; overlap is likely but unchecked. | Same as v4: re-derive or drop. |
| Executor docs v6 (hardlink/link-count wording) — `evidence-gaps-2026-10-10\EXECUTOR-DOCS-CORRECTION-CLAUDE-DRAFT.patch` | `core/executor.py` (docstrings/comments only) | R-executor-docs-correction-v6: **PASS** (at 6b179c0) | The v4 file in that folder applies under `01-CORE-ENGINE`; v6 was not checked by name here. | No. `core/executor.py` docstrings are unchanged since. | Low-risk revive candidate: docstring-only, reviewed PASS. Would need a fresh apply check + re-review on 87aaf21 and the A3 (executor) owner context. |
| D1D2 — `sol-wave-2026-10-03\W-exec-d1d2-docs\D1D2.patch` | `core/executor.py` | R-exec-d1d2-6b2eec8: **PASS** | **Yes** (under `01-CORE-ENGINE`) | No | Revive candidate (docs-only, still applies). |
| R123 v4 — `sol-wave-2026-10-03\W-exec-r123-v4\R123-v4.patch` | `core/executor.py` (runtime messages) | R-exec-r123-v4-6b2eec8: **PASS** | **No** standalone (fails at `core/executor.py:171`). It was reviewed as the last of an **ordered** series (D1D2 → R123 → v3 → v4), so it likely applies only after its predecessors. | No | If revived, apply as the reviewed ordered series on a branch and re-run the executor tests. It changes runtime message strings, so it isn't docs-only. |

**Notes**
- Every "PASS — ready for Council" above is a historical review verdict. Under A1, Council no longer authorizes anything, so each revive needs your explicit decision and a branch/PR with a fresh review on the current base.
- CLAUDE.md known errors called out in row F6 ("SS95-adjacent" should be SS101; the preflight claim at line 131) weren't re-checked here. PR #4 touches CLAUDE.md, so any CLAUDE.md revive should be based on PR #4 to avoid conflicts.
