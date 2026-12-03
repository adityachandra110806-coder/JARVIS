# Contributing to JARVIS H0

Two people work on this private repository: **adityachandra110806-coder** (owner) and **Javed2104**. These are our working rules.

## 1. Never change `master` directly
`master` is the reviewed, tested version. Every change goes through:

```
branch  ->  commit  ->  push the branch  ->  pull request  ->  review  ->  merge
```

```powershell
git switch master ; git pull                 # start from the latest master
git switch -c feature/short-name             # one branch per task
# ... edit ...
git add path/to/file                         # add files BY NAME
git commit -m "What changed"
git push -u origin feature/short-name
gh pr create --base master                   # or use the GitHub website
```

Branch names: `feature/...` (new work), `fix/...` (bug fix), `docs/...` (documentation), `wip/...` (unfinished, opened as a draft PR).

## 2. Every pull request needs the other person's approval
- The author never merges their own PR without the other person's **Approve** on GitHub.
- The reviewer checks the code **and** runs the tests on their own machine:
  ```powershell
  git fetch origin
  git switch <branch-name>
  pytest -q
  ```
- Unfinished work is opened as a **draft** PR and marked "Ready for review" when done.
- Merge with **Merge pull request**, then delete the branch.

## 3. Tests must be green before asking for review
```powershell
pip install pytest
pip install -r 01-CORE-ENGINE/capabilities/requirements.txt
pytest -q                                    # from the repo root: 0 failed
cd 01-CORE-ENGINE
python -m pytest -q tests/test_h0.py         # single files: run from 01-CORE-ENGINE
cd ..
```
Write in the PR description what you ran and the result (Windows and/or Linux).
Known intermittent test on Windows: `test_sync_requires_authentication_for_reads_and_writes` (network socket) — re-run before investigating.

## 4. Add files by name — never `git add -A` / `git add .`
The working folder contains local scratch, logs and test databases. `.gitignore` covers most of it, but naming files is the safe habit. Check `git status` before every commit.

## 5. Things that must never be committed
- Secrets: passwords, tokens, API keys, `.env` files.
- `.claude/settings.local.json` (personal permissions) — git-ignored.
- Contents of `03-WORKSPACE-AND-SCRATCH/` and `05-BACKUP-ARCHIVES/` (local only; only their README is tracked).
- Large files (GitHub rejects files over 100 MB).

## 6. Protected files — change only with an explicit decision
These are governance files: changing them changes the safety rules themselves. A PR that touches them must say why in its description, and both of us must agree.
- `01-CORE-ENGINE/core/{safety,autonomy,identity,audit_log,bootstrap,recovery_authorization,tool_registry,mission_runner}.py`
- everything in `01-CORE-ENGINE/security/`
- `01-CORE-ENGINE/configs/objectives.json`, `01-CORE-ENGINE/pytest.ini`
- `01-CORE-ENGINE/campaigns/` (review and governance records)
- `02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md`

The project's Claude Code hooks (`.claude/settings.json`, `.claude/hooks/`) ask for confirmation before Claude edits these, and block risky git commands. They need `python` on the PATH.

## 7. `HANDOVER.md` warning
`HANDOVER.md` has mixed line endings. Never run `git checkout`, `git restore`, `git reset` or `git stash` on it — this can rewrite or damage the file. If it shows as modified when you did not edit it, do not commit it; ask first.

## 8. Never rewrite shared history
No `git push --force` on `master` or on a branch the other person is using. No `git push --all` / `--mirror`. To undo a pushed commit, use `git revert <commit-id>`.

## 9. Keep the repository private
The history contains personal data (author email, local paths). Do not make the repository public or share it without both of us agreeing.

## 10. Where things are
- Code and tests: `01-CORE-ENGINE/` (its contents are the deployable app).
- Findings register: `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md`.
- Deployment runbook: `02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md`.
- Project guidance for Claude Code: `CLAUDE.md`.
