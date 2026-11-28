# G6 /route skill draft review (independent, read-only, Claude in place of Codex)

Date: 2026-11-28
Brief: `followups\codex-2026-11\QUEUE\R-g6-skill-draft-r1.BRIEF.md`
Ruling: `COUNCIL-batchE-g1-g6-r1\RESULT.md` section G6, conditions 2-4
Code checked at: `C:\Users\DELL\Downloads\jarvis-h0` master `87aaf21` (clean apart from untracked `.claude/`)

## Inputs and hashes

| File | SHA-256 | Bytes |
|---|---|---|
| `D:\jarvis-work\wave1-research\_drafts\SKILL.route.ORIGINAL.md` | `484E779863FEADE227659244E0A165DAD56E9755FC688D2130F8BD30532D8A5B` (matches the ruling) | 25260 |
| `D:\jarvis-work\wave1-research\_drafts\SKILL.route.NEW.md` | `92C6A074973F7955132F2F9C88974DAC335D5001FCF53A725C18B207A7CFB067` | 25017 (243 shorter) |
| Live `C:\Users\DELL\.claude\skills\route\SKILL.md` (hashed only, not touched) | `484E7798...8A5B` (unchanged) | |

NEW starts with `---` (bytes 45,45,45), so it has no BOM. Method: `git diff --no-index` of ORIGINAL against NEW, then each changed hunk checked against `core/route_entrypoint.py`, `core/mission_runner.py`, `core/f108_supervision.py`, `core/f108_worker.py`, `core/f108_launcher.py`, `core/codex_cli_dispatcher.py` and `core/autonomy.py`. All line refs below are to NEW unless marked "orig".

## Condition checklist

| Check | Result |
|---|---|
| Recovery prohibited. Stop before invocation if any step contains `service` | PASS. 41-47, 92-93, 172-174, 191-192, 226, 301-302, 348-349. This is stricter than the code (presence of the key, even null or empty) and is acceptable. |
| Planner prohibition kept (orig 113-114) | PASS. 111-112 |
| Engine recovery wiring accurate | PASS. 41-45 match route_entrypoint.py:530-538 (real `SystemctlHealthCheck`, `RecoveryExecutor` as `recovery_dispatcher`, guard provider), mission_runner.py:1497-1517 (routing decided only by `service`), the `{start, stop, restart}` vocabulary (route_entrypoint.py:62-64) and the heartbeat hard-gate (route_entrypoint.py:142-154) |
| Codex OS-permission boundary accurate | PASS. 48-53 and 319-322 match codex_cli_dispatcher.py:9-43 ("can read and write anywhere its own OS-level permissions allow"; sandbox strength not verified) |
| Tier 3 approval object (approved, note, principal, canonical step_id, content_digest over the exact step, computed before asking) | PASS. 194-211 match route_entrypoint.py:71-85, 209-220 (`approval_digest` = SHA-256 of canonical JSON of {mission_id, index, step}), 283-295 (step_id and digest fail closed), 516-523; `step_id_for(step, index)` exists at mission_runner.py:564 |
| `mission_id` top-level; ask again if the step changes | PASS. 208, 215, 224 |
| `recovery` omitted or null; `codex_bin`/`systemctl_bin` forbidden | PASS. 221, 224-225, 244; matches route_entrypoint.py:305-314 |
| No stale model reference | PASS. The only Codex model named is `gpt-6.2-sol` (3, 29-34, 84, 238, 259, 288, 298). `gpt-6-sol`, `gpt-6.1-sol`, "astra" and bare "Sol" are gone. "Fable 5" / `model: "fable"` remains as the Claude planner and reviewer (29, 97, 293). That is not a Codex model and is not stale. |
| Stop on rejection, no fallback | PASS. 29-34, 238, 259, 288-289 |
| BOM-free payload + `cmd.exe /d /c "python -X utf8 -m core.route_entrypoint < payload.json"` run from 01-CORE-ENGINE; capture stdout, stderr and exit code | PASS. 226-231 |
| `blocked` result and absolute prohibition (orig 334-336) updated | PASS. 261-263 and 340-342. The `blocked_by_autonomy:` prefix is real (mission_runner.py:1012, 1192; autonomy.py:169-171). Other BLOCKED reasons use different prefixes (mission_runner.py:923, 1206, 1217, 1297, 1316). |
| Exit table matches route_entrypoint.py:602-660 | PARTIAL. Codes 0 and 2-9 are listed correctly. The `legacy_exception` handling is misdescribed: see C-1. |
| YAML front matter valid | PASS. Lines 1-4 have `name` and `description`. The description is a plain scalar with no `": "` or `" #"` sequence. |
| Nothing unrelated removed | FAIL. See C-2, plus S-2 and the NITs. |

## CONFIRMED

**C-1 (medium): the `legacy_exception` instruction contradicts the code's meaning for exits 4-8.** NEW 236-237 says to handle `status: legacy_exception` "as a passthrough even if its code overlaps a listed exit". The 251 table row adds that it should just "Stop and report". In the code, `legacy_exception` exists to keep the original meanings across the F-108 worker handoff:
- f108_worker.py:25 says "Keep the existing entrypoint meanings through the result handoff".
- f108_worker.py:27-42 maps SystemHalted to 4, InvalidId to 5, ClaimReconciled to 6, RecordRecoveryRetryExhausted to 7 and RecoveryAuthorizerUnavailable to 8.
- f108_launcher.py:81 rejects any `legacy_exception` whose `cli_exit` is not in (4, 5, 6, 7, 8).
- route_entrypoint.py:656-657 returns that `cli_exit` unchanged.

In production `main()` calls `supervise()` (route_entrypoint.py:589-591), which runs the step in a separate worker. So `legacy_exception` is the normal way exits 4-8 arrive. The in-process `except` arms at route_entrypoint.py:596-649 are not. As drafted, the skill tells the orchestrator to ignore the row meanings on that main path. That drops "stop the mission immediately" for a halt (row 4) and "Do not retry" for possible prior recovery effects (rows 6-7), and replaces them with a generic "stop and report".

Fix: state that a `legacy_exception` carries its `cli_exit` (4-8), and that this code has the same meaning and action as the matching table row. Keep the generic stop-and-report rule for any other unlisted nonzero exit.

**C-2 (medium): the explicit rule that no model may satisfy a Tier-3 approval was removed.** Orig §4.1 said: "No model — not Fable, not Sol, not the orchestrating Claude instance itself — may satisfy this approval." NEW 194-211 drops that sentence. The nearest replacements are "Build the approval from the human's actual decision" and "Genuine human consent must come through the explicit pause" (200-201, 210). Neither forbids a model answer by name. The code relies entirely on the caller for real consent: route_entrypoint.py:212-213 says "It is not a signature: the caller remains responsible for real consent". The ruling's own dissent says the same ("the skill still relies on a genuine human decision"). Condition 2 did not call for this deletion, so it is out-of-scope removal of a safety statement.

Fix: restore the sentence. It is still accurate apart from "Sol", which can be generalised to "no model, including Fable, any Codex model, or the orchestrating Claude instance".

## SUSPECTED

**S-1: exit 2 also covers non-preflight refusals that need a human, not only "report and stop".** `supervise()` returns `dispatched: False` (giving exit 2 through route_entrypoint.py:660) for:
- `status: "escalated"`, "prior F-108 attempt requires independent reconciliation" (f108_supervision.py:223-225)
- `status: "refused"` for an invalid dispatcher timeout (200-201)
- `status: "refused"` because the release was fenced (244-245)

Row 243 ("For any other refusal, report the returned reason and stop") is safe, but it does not say that an exit-2 `escalated` needs a human decision before any retry, as `escalated` does at exit 0 (264). Suggest: "if `status` is `escalated`, stop and ask a human".

**S-2: two prohibitions were dropped from the Absolute prohibitions list.**
- Orig 338-341 forbade passing `sandbox_mode="danger-full-access"` through the payload. It also forbade routing around the dispatcher's refusal by editing `core/codex_cli_dispatcher.py`.
- NEW 343-344 keeps only "no approval-bypass flags or executable overrides".

`danger-full-access` is still forbidden at NEW 82, and the code refuses it anyway (codex_cli_dispatcher.py:107-111, 188-191). The "don't edit the dispatcher source to get around it" clause has no replacement anywhere. This is low risk, but it is a removal the ruling did not ask for.

**S-3: dropped "do not pre-guess a step's tier yourself to skip asking"** (orig §4.1 end). The replacement at NEW 210-211 ("let `MissionRunner` enforce its approval gate") covers most of it.

## NIT

- N-1: The ruling asked for exit 6 and exit 7 to be documented as "stop-and-report with possible prior effects", and NEW 247-248 do that. Exit 6 says "the action may already have run", which matches route_entrypoint.py:125-128.
- N-2: Several sentences of explanation were dropped. They are harmless but did lose context:
  - exit 3 "do not paper over it by hand-simulating" (orig ~244)
  - exit 4 "Do not catch or discard this and continue" (orig ~251)
  - `failed` "retry policy belongs to IdempotencyLedger/MissionRunner" (orig ~233)
  - `denied` examples, including "a Tier-3 decline" (orig ~236)
  - "regardless of who asks for one" (orig 333)
  - "A 'fix' is not exempt from any gate a first-draft step would have to pass" (orig ~294). NEW 299-302 keep the substance.
- N-3: Lines 210 and 226 are over-long. Two sentences were joined onto existing lines. This is cosmetic only.
- N-4: 197-199 say to compute `core.route_entrypoint.approval_digest(...)` but do not say how: a `python -X utf8 -c` call from `01-CORE-ENGINE`, with the same int `index` and the exact step JSON written to the payload. The text does require the "exact step object that will go into the payload". Adding the mechanism would avoid digest mismatches from re-serialisation, which fail closed, so this is low impact.
- N-5: Order of checks. f108_supervision.py:207-215 runs preflight before the forbidden-key check, so a payload with a forbidden key and a failing preflight exits 2, not 3. The table is still correct. Noted for the condition-5 scratch test: use a payload without forbidden keys, which the ruling already specifies.

## Summary

All of conditions 2-4 are present and the code claims are accurate except the `legacy_exception` handling (C-1). One explicit Tier-3 consent safeguard was dropped without being asked for (C-2). Both are small text fixes. Re-review after they are applied.

VERDICT: FAIL
