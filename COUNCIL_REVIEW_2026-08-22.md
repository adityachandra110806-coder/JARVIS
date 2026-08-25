# COUNCIL REVIEW — 2026-08-22

**Role:** Council (independent architectural/advisory review). Advisory only.
This document authorizes nothing — no commit, no milestone freeze, no status
change. Those remain the Director's and the operator's call. Role split and
the precedent for an Opus-model pass as a distinct reviewer role are recorded
in `ORCHESTRATION_BOUNDARY.md` §4c.

**Scope:** the eight "yellow" Product Tier-1 capabilities — #2 code
execution, #3 autonomous project execution, #4 WhatsApp messaging, #5
terminal/computer control, #6 internet research, #9 scheduling, #11 image
understanding, #12 video understanding — as they stand in the uncommitted
working tree.

**Method.** I read the actual modules rather than relying on the reports, and
I ran the code myself. Everything below marked **[EXECUTED]** was actually
run during this review; **[TRACED]** was established by reading source. All
probes ran from throwaway scratch scripts and sandbox directories outside the
repository. **No repository file was modified by this review.** This document
is the only file it creates.

**Independent baseline [EXECUTED].** `python -m pytest -q` from a clean
invocation: **1 failed, 488 passed, 3 deselected, 2 warnings in 116.19s.**
The single failure is `tests/test_h0.py::test_symlink_escape_is_blocked`
(`OSError: [WinError 1314]` — the host cannot create symlinks). Note the
count: Fable's follow-up section reports **487** passed. My 488 is one higher,
which is consistent with, and corroborates, the `research.py` `TimeoutError`
fix and its test landing *after* Fable's last pass — the one item the Director
correctly flagged as fixed but not independently re-confirmed. I re-confirm it
below (§6).

---

## Preliminary: what this session actually is

Verified by `git status --short` and `git diff` **[EXECUTED]**: the tracked
diff is exactly four files — `HANDOVER.md`, `capabilities/demo_harness.py`,
`capabilities/local_dispatcher.py`, `capabilities/tests/test_local_dispatcher.py`
(505 insertions, 13 deletions). Everything else under `capabilities/` is
untracked from earlier sessions. **No file under `core/`, `security/`,
`infrastructure/`, or `tools/` was modified.** H0 frozen contracts are intact
on the only axis that can be checked mechanically: the files were not touched.

I want to be clear that the engineering quality of this session is high. The
defects found are real, the fixes are real, and Fable's adversarial work —
particularly the pre/post `git show HEAD` comparison on the OSError wrapping,
and the four escape-vector constructions against the `\\?\` prefix change —
is genuinely rigorous and I could not fault it on its own terms. My
disagreements below are almost entirely about **scope of claim** and about
**what nobody looked at**, not about anything either party got wrong within
the frame they chose.

---

## THE CENTRAL FINDING (cross-cutting, applies to #2/#3/#5)

### `run_python` is unconfined arbitrary code execution, and it voids every containment property this session hardened

`capabilities/local_dispatcher.py`'s module docstring says:

> "Allowed actions are a small fixed allowlist, **not arbitrary shell
> execution**"

and this session's diff added, immediately below it:

> "`delete_file`/`move_file` … both go through the exact same `_confine()`
> realpath-containment boundary … so this cannot be used to move a file to,
> or from, outside `workdir` in either direction."

Both statements are literally true. Together they create an impression of a
contained dispatcher that is false. The allowlist's first entry is
`run_python {"code": str}` — arbitrary Python, executed via
`subprocess.run([sys.executable, script_path], cwd=self.workdir)`. It is not
*shell* execution; it is strictly more powerful than most shell commands, and
it never calls `_confine()`.

**[EXECUTED]** I built a `LocalDispatcher` in a sandbox outside the repo, with
`workdir = <sandbox>/app/workspace` and `app_root = <sandbox>/app`, and ran
four probes. Control first, to confirm the boundary is real for file actions:

```
CONTROL write_file escape: correctly refused -> LocalDispatcher: path '...\outside\...'
PROBE 1 run_python outside-workdir write: {'stdout': 'run_python wrote outside workdir\n', 'returncode': 0}
  -> file exists outside workdir? True
  -> content: WRITTEN BY run_python FROM OUTSIDE THE CONFINE BOUNDARY
PROBE 2 run_python governance overwrite: {'stdout': 'governance file overwritten\n', 'returncode': 0}
  -> core/safety.py now contains: # TAMPERED BY run_python
PROBE 3 run_python rmtree outside workdir: {'stdout': 'rmtree done\n', 'returncode': 0}
  -> victim dir still exists? False
PROBE 4 run_python NUL write: {'stdout': 'wrote to NUL via run_python\n', 'returncode': 0}
```

So, through one dispatcher instance, in one session, `run_python`:

1. wrote a file outside `workdir` — the boundary `_confine()` exists to hold;
2. **overwrote a governance file inside `app_root`** — note that
   `__post_init__` goes to deliberate trouble to refuse a `workdir` that *is*
   or *contains* `app_root`, on the stated grounds that "pointing this
   dispatcher's own root at the safety-kernel repository defeats the one
   boundary it enforces." `run_python` reaches `app_root` anyway;
3. recursively deleted a directory tree outside `workdir`;
4. wrote to `NUL`, bypassing the reserved-device-name filter this session added.

**The architectural consequence.** `_confine()` is a **correctness** boundary
for the file actions. It is not a **security** boundary for the dispatcher,
because a co-resident action in the same allowlist voids it. Every containment
property Fable verified so carefully — traversal, UNC, drive-relative,
sibling-prefix, `\\?\`, ADS, reserved names — is enforced only against a caller
who chooses to use the confined actions. A planner that emits `run_python` is
under no such constraint.

**Why the gate sequence does not save this [TRACED].**
`core/mission_runner.py` GATE 3 iterates `write_paths_of(step)`; that helper
returns `[]` for a step with no `write_paths` key, so the loop body never
executes and `check_path()` is never called. `demo_harness.py`'s `run_python`
steps declare no `write_paths` (verified: `demo_code_exec_with_real_bug_then_fix`
and step 1 of `demo_autonomous_project`). **The one action with unbounded
filesystem authority is also the one that structurally gives the scope gate
nothing to check.** MissionRunner is not at fault — `ORCHESTRATION_BOUNDARY.md`
§2 states plainly that it "is not a sandbox" and checks declared paths only.
The fault is at the capability layer: `LocalDispatcher` pairs an unconfined
action with a confinement narrative.

**Test coverage [EXECUTED].** `grep` over
`capabilities/tests/test_local_dispatcher.py` finds four `run_python` tests —
`_success`, `_failure_raises_with_traceback_excerpt`,
`_executes_in_a_genuinely_separate_os_process`,
`_sys_exit_does_not_kill_the_calling_process` — and **zero** assertions about
confinement for it. The file now has 61 tests, most of them containment tests
for the *other* actions. The suite's shape implies a containment discipline the
action surface does not have.

**Calibration, in fairness.** On the real hardened Ubuntu target, governance
files are root-owned and the daemon is unprivileged, so probe 2 would be
stopped by OS ownership — Layer 1, exactly as `CLAUDE.md`'s "OS-enforced, not
Python-enforced" principle intends. That is the design working. But it means
something specific for the evidence: **on the advisory-enforcement Windows dev
host where all of #2/#3/#5's current evidence was produced, there is no
containment at all for `run_python`.** The `demo_harness` evidence demonstrates
*auditing and gate sequencing*, which are real and valuable; it does not
demonstrate *containment*, and should not be cited as if it does.

**Neither the Director nor Fable flagged this.** Fable's Area 6 asked "is
`run_python` a genuinely separate OS process?" — a real question, correctly
answered yes. It did not ask "is that process bounded?"

---

## SECOND CROSS-CUTTING FINDING

### The dismissed symlink failure is not noise — it marks an untested defense that this session's central claim depends on

Both reports dismiss `test_symlink_escape_is_blocked` identically: a Windows
privilege limitation, "not something any of the seven areas reviewed here
touch." That is true about *causation* and misleading about *consequence*.

**[TRACED]** The test fails because `os.symlink()` cannot be called on this
host. That means **symlink-escape defense is unexercised here** — not just for
`security/scope_guard.py`, but for `LocalDispatcher._confine()`, which the
module docstring explicitly describes as "the same strong-validation approach
as `security/scope_guard.py` Layer 2."

So: Fable's containment verification for `_confine()` — thorough on traversal,
UNC, drive-relative, sibling-prefix, extended-length, ADS, reserved names —
**never tested a symlink**, because the host cannot create one. Symlink escape
is the canonical `realpath()` containment vector and the one `scope_guard.py`
names Layer 2 for. On Ubuntu 24.04 — the target of the *still-blocked*
verification step — symlinks are trivial to create by any user.

This does not mean `_confine()` is broken; `os.path.realpath()` resolves
symlinks and the logic looks correct to me on reading. It means the cumulative
evidence for the session's most load-bearing safety claim has a hole that both
reports classified as unrelated environment noise. The recurring "1 known
pre-existing failure, unrelated" line should be re-read as: *the one defense
we most need tested is the one this host cannot test.*

---

## PER-CAPABILITY ASSESSMENT

### #2 — Code writing / execution / debugging

**1. Product contract.** Satisfied in substance for the local path. The
demo performs a real bug → real captured traceback → diagnosis → fix → rerun
cycle through the real, unmodified `MissionRunner`. That is a genuine
implementation of the capability, not an adjacent claim. Arbitrary code
execution is the *point* of #2, so `run_python`'s power is not itself the
defect.

**2. Evidence sufficiency.** Sufficient for "code execution works locally
under advisory enforcement." Not sufficient for any containment claim. The
Codex/WSL path remains BLOCKED-ENVIRONMENT and was correctly not re-chased.

**3. Hidden coupling.** The central finding above. Additionally: `run_python`
writes its script into `workdir` (`.step_<ms>_<pid>.py`) and runs with
`cwd=workdir`, so executed code inherits the workspace as its relative-path
root — `demo_autonomous_project` step 2 depends on exactly this
(`open('report.txt')`). This is an undocumented implicit contract between the
dispatcher's `cwd` choice and plan authorship; a change to `cwd` would silently
break plans that look correct.

**4. Overstatement.** Yes — the "not arbitrary shell execution" framing, as
analyzed above. Also `_EXCERPT_CHARS` truncation of stderr at 4096 means a
long traceback's root cause can be cut; the debugging claim rests on the
traceback being complete.

**5. Safety / integration.** The material one: `run_python` executes with the
full privileges of the daemon process and can reach the audit and safety
databases. In the `demo_harness` topology, `JARVIS_DATA` is at `<root>/data`,
outside `workdir` — reachable by `run_python`, unreachable by every confined
action. A dispatched step can therefore tamper with the audit log recording it.
**To H0's credit, this is detectable**: `AuditLog`'s SHA-256 hash chain plus the
watermark table means `verify_chain()` catches both mutation and row deletion.
Integrity holds; availability does not. That is a real design win and I want it
credited, not just the gap flagged.

**6. Architecture preserved.** Yes. No frozen contract touched; the gate
sequence is used, not re-enacted.

**7. Recommendation: KEEP WITH CHANGES.**
*Most important reason:* the module documents a containment boundary that its
own first allowlist entry voids — scope the docstring's containment language
explicitly to the file actions and state `run_python`'s unbounded authority
plainly, so no future session or planner author reads `LocalDispatcher` as a
sandbox.

---

### #3 — Autonomous project execution

**1. Product contract.** **Only a narrower claim is satisfied.** The product
contract is autonomous execution of a project. What exists is *gated execution
of a fixed, hand-authored, three-step plan*. `demo_autonomous_project()`
hardcodes the step list; no planner produced it. `CAMPAIGN_REPORT` is honest
about this — its own status string says "for gated execution of a fixed,
hand-authored plan … planner-driven autonomy was not attempted." I agree with
that wording and I would keep it verbatim; my concern is that the capability
*name* carries the overclaim wherever the status string is not quoted in full.

**2. Evidence sufficiency.** Sufficient for the narrow claim, on an
advisory-enforcement host. The OS-enforced Ubuntu/WSL run is still blocked
(sudo refused by the session's own permission classifier; operator has not
responded to the scoped-rule request). That step is genuinely necessary before
"real environment" can mean what it appears to mean, and I note it as open
rather than as a defect.

**3. Hidden coupling.** `run_project()` calls
`rt.autonomy.set_level(ACT_AND_REPORT, by="campaign-operator", operator=True)`
**on every invocation** [TRACED]. The demo harness asserts operator authority
to raise the dial to maximum, three times per run, in a script named "demo."
This is legitimate for a throwaway runtime, and `AutonomyDial`'s asymmetry is
intact and unmodified — but it is a pattern that must never be copied into
anything reaching a real runtime, and nothing in the file says so. Worth one
sentence of warning at the call site.

**4. Overstatement.** The module docstring's "That is real ADVISORY-level
execution, not a simulation of it" is accurate and well-put — I specifically
checked and agree. No overstatement found in `demo_harness.py` itself beyond
the capability-name issue.

**5. Safety / integration.** `demo_harness.py` deliberately bypasses
`route_entrypoint.run_one_step()` (which hard-refuses on
`preflight().go == False`) and calls `MissionRunner` directly. The docstring
discloses this clearly and gives a defensible reason (it is what
`tests/test_mission_runner.py` does). I accept the reasoning. But it means the
capability's evidence path has never traversed the production entrypoint, and
the preflight go/no-go gate — the actual "go/no-go gate before daemon start"
per `CLAUDE.md` — is not part of any #3 evidence.

**6. Architecture preserved.** Yes.

**7. Recommendation: KEEP WITH CHANGES.**
*Most important reason:* the artifact demonstrates gated execution of a
hand-authored plan, not autonomy; the status label already says so, and that
qualifier must survive every future summarization rather than collapsing back
into the capability's name.

---

### #4 — Messaging automation (WhatsApp)

**1. Product contract.** **Not satisfied; a much narrower adjacent claim is.**
The contract is send/receive messaging. What exists is
`probe_whatsapp_web_login_boundary()` — which reaches a QR page and stops —
plus `_detect_login_surface()`, a three-substring keyword check
(`"scan" or "qr" or "log in"`). No message is ever sent or received. The
BLOCKED-ENVIRONMENT-at-authentication label is honest and correct.

**2. Evidence sufficiency.** The label is supported. But I want to flag an
evidence-*shape* risk: this session took #4 from 1 live-only test to **10
hermetic tests**, and 9 of those exercise a one-line keyword heuristic. A
reader scanning test counts will read "10 passing hermetic tests" as progress
on messaging. It is progress on a login-surface detector. The label protects
against this; test-count summaries do not.

**3. Hidden coupling — and my most material disagreement on this capability.**
Neither report notes that **the only working path is structurally undeployable
on the documented production target.** `probe_whatsapp_web_login_boundary()`
launches `headless=False` — a real, visible browser window — because WhatsApp
rejects both headless builds. `CLAUDE.md` states the target is Ubuntu 24.04
with "daemon runs as an unprivileged systemd service." A headless systemd
service has no display server; `headless=False` cannot launch there without
adding an X/Wayland virtual display to the deployment. So the fix that made #4
reach the QR page at all is the same fix that makes it non-viable on the
target. The blocker recorded for #4 is "no authenticated account"; there is a
second, independent, structural blocker that has not been recorded.

**4. Overstatement.** None remaining — and I specifically checked the item
Fable rated CRITICAL. The retraction in `_detect_login_surface()`'s docstring
is accurate to what Fable actually observed, correctly hedged ("could differ by
A/B cohort, region, or date"), and honestly notes it "was not re-verified
further" by the Director. It does not overclaim in the opposite direction.
Splitting the tests into a generic title-independence property plus one test
labeled as reproducing Fable's exact observation is the right resolution. I
concur with Fable's CONFIRMED FIXED and have nothing to add.

**5. Safety.** Minor, worth one line: `screenshot_path` is caller-supplied and
unconfined, and a WhatsApp Web screenshot is a credential-equivalent artifact
(a QR code is a pairing credential; a paired session's screenshot contains
message content). Nothing scans or scopes these.

**6. Architecture preserved.** Yes — no H0 interaction at all; this module
does not touch the gate sequence.

**7. Recommendation: BLOCKED** (status unchanged and correct), **with a
required documentation addition.**
*Most important reason:* a second structural blocker — `headless=False`
requires an interactive display the documented Ubuntu systemd target does not
have — is real, unrecorded, and will not be discovered until someone attempts
deployment.

---

### #5 — Terminal / computer control

**1. Product contract.** Still a narrower claim, now less narrow. Going from
4 actions to 6 (`delete_file`, `move_file`) is a real broadening and a
legitimate response to Fable's "too narrow to credibly claim computer control"
gap. It remains a bounded file-operation surface, not computer control. The
status string says so.

**2. Evidence sufficiency.** Fable's escape-vector work here is the strongest
evidence in the whole session and I could not break the file actions either —
my control probe confirms `write_file` correctly refuses an absolute
out-of-workdir path. Sufficient for the file-action claim, on this host, with
the symlink caveat from §Second Cross-Cutting Finding, and voided as a
*containment* claim by `run_python` per the central finding.

**3. Hidden coupling — the tier finding, which I regard as the second most
important thing in this review.**

`CLAUDE.md` states, as a design invariant: *"Tier 3 actions (**deploy,
delete**, critical) never run unattended regardless of level."*
`core/autonomy.py` implements the enforcement half correctly —
`_MAX_UNATTENDED_TIER` tops out at 2, so no level admits Tier 3 [TRACED].

But `check_execution(risk_tier)` gates on **the integer the plan declares**.
There is no action→tier classifier anywhere. `ORCHESTRATION_BOUNDARY.md` states
this explicitly: *"For a non-recovery step no second opinion exists, and the
declared tier stands. That is inherited planner trust."*

This session added `delete_file` to the dispatcher, and `demo_harness.py`
declares it as **`"risk_tier": 1`** — as it does `move_file`. At Tier 1, a
delete dispatches unattended at `APPROVE_TO_ACT` and above, with no human
consulted. Nothing is *broken*: the runner honors a declared tier by design.
The problem is that the repository now contains a worked example, in its own
demo harness, of a destructive action declared at Tier 1 — and the demo harness
is precisely what a future planner-tool author will copy. The invariant "delete
never runs unattended" is stated in `CLAUDE.md` and is now contradicted by the
repo's own reference plan, with only inherited planner trust between them.

Second-order: `ORCHESTRATION_BOUNDARY.md` §2 already documents that a
dispatcher writing an undeclared path is unchecked. With `delete_file` added,
the consequence of that accepted gap escalates from "writes an undeclared file"
to "**deletes** an undeclared file." The gap was accepted when the worst case
was a stray write. That risk assessment should be revisited now that it is not.

**4. Overstatement.** The `demo_terminal_control` docstring's claim that the
broadened surface goes "through the same safety-gated dispatch boundary" is
true. The dispatcher docstring's containment claim is the overstatement, per
the central finding.

**5. Safety.** As above, plus: `move_file` calls
`os.makedirs(os.path.dirname(dst_target), exist_ok=True)` **after** confining
`dst` but before `os.replace` — directory creation inside `workdir` only, so
contained; noted as checked, not as a defect.

**6. Architecture preserved.** Yes.

**7. Recommendation: KEEP WITH CHANGES.**
*Most important reason:* the demo harness declares a destructive `delete_file`
at `risk_tier` 1, establishing a copy-ready precedent that contradicts
`CLAUDE.md`'s stated "delete never runs unattended" invariant — the declaration
should be raised, or the invariant's dependence on planner honesty documented
at the point where a reader will see it.

---

### #6 — Internet research

**1. Product contract.** Satisfied narrowly and honestly: real HTTP GET, real
HTML parse, title/text extraction. "Research" in the product sense (multi-step
querying, synthesis, source evaluation) is not claimed and does not exist.
Reasonable MMI.

**2. Evidence sufficiency.** Good, and improved this session by real hermetic
local-`http.server` tests replacing reliance on `example.com`'s static content.

**I independently confirm the one item Fable never re-verified [EXECUTED].**
The `TimeoutError`-wrapping fix for the total-hang case (server sends headers,
then zero body bytes). Against a real local hang-server:

```
PROBE 1 timeout=1.0: ResearchError after 1.03s -> fetch timed out for 'http://127.0.0.1:.../': timed out
PROBE 1 timeout=0.8: ResearchError after 0.80s -> fetch timed out for '...': timed out
```

Correctly wrapped as `ResearchError`, correctly bounded near the declared
budget, reproduced at two timeouts. **The fix is real and complete for the
reported scenario.** I also note the `try:` block wraps `urlopen()` itself, so
the symmetry Fable recommended is present; and `socket.timeout` is an alias of
`TimeoutError` in Python 3.10+, so that clause covers both. This closes the
session's one outstanding unverified fix. Nothing further is needed here.

**3. Hidden coupling / new finding — no response-size cap [EXECUTED].** The
wall-clock deadline bounds *time*, not *memory*. `chunks` accumulates without
limit; the deadline is only checked between chunks. Against a fast local
server:

```
PROBE 2 flood: fetched 83,886,640 bytes (83.9 MB) in 0.98s — no max-size cap enforced
```

83.9 MB into memory in under a second, entirely inside a 10s budget. On a fast
link a 10-second fetch can be gigabytes. `_READ_CHUNK_BYTES` bounds each read,
not the total. Neither report flagged this; the slow-drip fix closed the time
axis and left the size axis open. For a primitive whose docstring anticipates
"a future planner-facing tool" calling it with a model-chosen URL, an unbounded
in-memory accumulator is a real availability concern.

**4. Overstatement.** One, mild but worth correcting. The docstring says
retrieved content is *"never fed anywhere that would let a fetched page's
content be interpreted as instructions."* That is a true statement about **this
module**, which has no consumer. It reads as a guarantee about the system. It
is an intention for a system that does not exist yet. Given that untrusted-web-
content-as-prompt-injection is exactly the threat `core/plan_safety.py`'s
allowlisted-strategy design exists to prevent, the distinction between "this
module does not do it" and "the system will not do it" matters and should be
stated as the former.

**5. Safety — SSRF, unflagged.** The URL check is scheme-only. `file://` is
correctly refused **[EXECUTED]**, but there is no restriction on destination
address: my own probes fetched `http://127.0.0.1:<port>/` successfully, which
is the demonstration. A planner-chosen URL can therefore reach loopback,
link-local (169.254.169.254), and RFC1918 addresses. This repo *runs* local
HTTP services — `capabilities/cross_device_sync_server.py` and
`capabilities/deployment.py` both bind local ports — so the target set is not
hypothetical within this tree. urllib also follows redirects by default, so an
allowlist applied only to the initial URL would not be sufficient; the check
must be applied post-resolution.

**6. Architecture preserved.** Yes; stdlib-only, no H0 interaction.

**7. Recommendation: KEEP WITH CHANGES.**
*Most important reason:* a network primitive explicitly designed for a future
planner tool surface has no response-size cap (83.9 MB in 0.98s, demonstrated)
and no destination-address restriction — both must be closed before any
planner-facing wiring, not after.

---

### #9 — Scheduling

**1. Product contract.** **Not satisfied.** The MMI as the module itself
defines it is: "create a real scheduled task, persist it in the OS scheduler,
**let it actually fire**, and record the result — not merely expose an API that
could schedule something." The task has never fired. Create/query/delete are
genuinely real against `schtasks.exe`. The capability's own stated bar is not
met, and the module says so in its own docstring. PARTIAL /
BLOCKED-ENVIRONMENT is the correct label.

**2. Evidence sufficiency.** The past-time fix is well-evidenced and I have no
quarrel with it. Fable's independent reproduction — calling `schtasks` directly
with a past time and observing `rc=0` plus a stderr-only warning — is exactly
the right oracle, and the resulting pre-call `datetime` comparison is the right
fix. Verdict PASS is sound. The capability-level blocker is unchanged.

**3. Hidden coupling — and the finding I would most want the Director to
consider [TRACED].**

A scheduled task is a **time-delayed execution channel that leaves the H0
safety perimeter entirely.** `create_one_shot_task(task_name, command,
start_time_hhmm)` hands `command` to the Windows Task Scheduler, which will
execute it later, out-of-process, under the OS scheduler's authority. At fire
time:

- `KillSwitch.assert_running()` is not consulted. **Tripping HALT does not
  revoke scheduled tasks.** `ORCHESTRATION_BOUNDARY.md` §3 ratifies "Never
  proceed past a halted kill switch for any reason" and enforces it before
  every step — a scheduled task fires with no step and no gate.
- `AutonomyDial` is not consulted. Lowering autonomy to OBSERVE does not stop
  a task already scheduled.
- No audit row is written. The action has no `correlation_id` and no INTENT
  phase; `reconstruct()` will never show it.
- `ScopeGuard` never sees whatever paths the command touches.

The module frames the OS scheduler as a *virtue* — "so the trigger is genuinely
external to this Python process." That externality is exactly what places it
outside every gate the kernel provides. This is not a defect in the fix under
review, and #9 has no production consumer today, so nothing is currently
exposed. But it is a structural property that should be written down **before**
anything wires scheduling to a planner: a safety kernel whose kill switch
cannot revoke pending scheduled work has a hole that no amount of gate
sequencing closes. Mitigation is straightforward if adopted early (a scheduled
task that invokes a JARVIS entrypoint which re-checks the gates at fire time,
rather than an arbitrary command line), and expensive if adopted late.

**4. Overstatement.** The docstring is exemplary about the firing blocker and
about declining `/ru`/`/rp` on security grounds — I want to note that as a
genuinely good judgment call, not just tally defects. No overstatement found.

**5. Safety — two smaller real items [TRACED].**
- **`delete_task()` silently swallows failure.** `create_one_shot_task` checks
  `proc.returncode` (line 75) and `task_exists` returns it (line 86);
  `delete_task` checks nothing and returns `None` unconditionally. A failed
  cleanup reports success. This is precisely the "silent wrong-success" pattern
  the campaign directive forbids, and it is the same pattern the past-time fix
  was written to eliminate — one function away, unfixed. Fable did not flag it.
- **`task_name` is unvalidated and `/f` forces overwrite.** A caller-supplied
  name can silently replace an existing, unrelated Windows scheduled task,
  subject only to OS permissions; `delete_task` can likewise remove arbitrary
  named tasks. No blast-radius consideration is applied to a global OS
  namespace.

**6. Architecture preserved.** Yes — no H0 file touched. The concern is about a
channel that bypasses H0, not one that modifies it.

**7. Recommendation: KEEP WITH CHANGES.**
*Most important reason:* scheduled tasks constitute an execution path that the
kill switch cannot revoke and the audit log never sees — this must be recorded
as a known architectural boundary now, and `delete_task`'s silent failure fixed,
before #9 is wired to anything.

---

### #11 — Image understanding

**1. Product contract.** Not satisfied in the product sense; the narrower claim
is made honestly. "Understanding" here is dominant-color extraction plus
fill-ratio shape classification. The module's own docstring is unusually candid
("genuine per-pixel algorithmic work, not a stub, but geometric/deterministic,
not learned semantic understanding. Classified honestly as PARTIAL for that
reason, not VERIFIED"). I endorse that framing.

**2. Evidence sufficiency — with one caveat neither report states.** The
boundary tests are real and the preserved occlusion regression test is good
practice: locking in a *known limitation* as permanent coverage, rather than
quietly fixing or hiding it, is the right instinct and Fable's independent
generalization of it (a differently-positioned occlusion also misclassifying)
strengthens it. My caveat is about the corpus, not the code:

**The analyzer has only ever been run on images it drew itself.**
`find_regions()` uses **exact RGB equality** for both background detection
(`pixels[sx, sy] == background`) and flood-fill membership
(`pixels[nx, ny] == target_color`). This works only because
`synthesize_test_image()` draws un-antialiased solid shapes on a pure-white
field. On any real photograph — or any JPEG, or any antialiased render — every
shape edge is a gradient, no two adjacent pixels share an exact value, and the
algorithm degenerates: no region reaches `min_size`, and the answer is "0
regions detected," silently. The reports' honest axis is *deterministic vs.
learned*. The unstated axis is *self-generated synthetic input vs. real-world
input*, and on that axis there is no evidence at all. The docstring's "real,
independently-decodable PNG bytes" is true and does not cover this.

**3. Hidden coupling.** None into H0.

**4. Overstatement.** Only the omission in (2). The module is otherwise the
most honestly-documented in the set.

**5. Safety.** Two resource notes for a module intended for eventual
planner-facing use: `describe_image()` opens a caller-supplied path with no
confinement and no size limit (decompression-bomb exposure via `Image.open`),
and `find_regions()` is pure-Python per-pixel with a `w × h` list-of-lists
`visited` array — a 12-megapixel photo means tens of millions of Python-level
iterations and a very large allocation. Fine for 300×200 fixtures; a
denial-of-service on real input.

**6. Architecture preserved.** Yes.

**7. Recommendation: KEEP.**
*Most important reason:* the implementation is real and the PARTIAL label is
honest — but the docstring should add the one missing scope line: exact-color
matching means this works on synthetic un-antialiased input and would return
"no regions" on a real photograph.

---

### #12 — Video understanding

**1. Product contract.** Same shape as #11: real multi-frame temporal analysis
(frame differencing, centroid tracking, net horizontal travel), honestly
labeled as deterministic rather than learned. Not semantic video understanding.

**2. Evidence sufficiency.** The two new tests are a genuine improvement, and I
agree with Fable's reasoning about why they are hard to fake: `analyze_video()`
takes only `path` and never sees `direction`, so it cannot special-case its
output, and satisfying right/left/static simultaneously requires real pixel
work. I verified the signature myself [TRACED] and concur. Converting a
one-time manual probe into permanent regression coverage is exactly the right
move.

**3. Hidden coupling / caveat — same closed-loop corpus as #11.**
`analyze_video()` has only ever been run against files
`synthesize_test_video()` produced: a single high-contrast blob on a uniform
dark field, `mp4v`, 160×120, no camera motion, no compression noise, no
occlusion, one moving object. Real video violates every one of those. Note also
[TRACED] that `net_horizontal_travel_px` is derived from the centroid of the
*difference mask*, which for a moving object contains both the vacated and the
newly-occupied region — the midpoint. It moves monotonically for this fixture
so the sign is right, but it is not the object's centroid, and with two objects
moving in opposite directions it would report their average, i.e. approximately
zero net travel for a scene full of motion. Honest for what it is; the label
should not be read as "measures motion in video."

**4. Overstatement.** The docstring's emphasis that this is "deliberately not
reduced to a single extracted frame" is accurate and worth keeping. No
overstatement beyond the corpus omission.

**5. Safety.** `cv2.VideoCapture` on a caller-supplied path, unconfined; OpenCV
decoders are a large native attack surface for untrusted media. Not currently
reachable from anything, so noted, not urgent.

**6. Architecture preserved.** Yes.

**7. Recommendation: KEEP.**
*Most important reason:* real, well-tested, honestly labeled deterministic
analysis — with the same one-line scope addition as #11, that the corpus is
entirely self-generated and the method assumes a single high-contrast object on
a static field.

---

## CROSS-CAPABILITY ASSESSMENT

**Shared-helper vulnerability — the answer to the question that was asked.**
Yes, and it is the central finding: `local_dispatcher.py` is the common
dependency of #2/#3/#5, and `run_python` is a shared unconfined execution path
through it. The specific dynamic worth naming is that **this session hardened
the boundary and strengthened the claims about it in the same diff, without
touching the action that voids it.** The reserved-name filter, the `\\?\` fix,
and the `delete_file`/`move_file` confinement are all genuinely good work; the
net effect on a reader is a stronger impression of containment than before,
while the actual containment ceiling is unchanged, because it was never set by
`_confine()`.

**One capability weakening another.** Yes, one instance. Adding `delete_file`
to the shared dispatcher for #5's benefit increases the blast radius of the
*known and previously accepted* "dispatcher may touch undeclared paths" gap
(`ORCHESTRATION_BOUNDARY.md` §2) for #2 and #3 as well, since all three share
one dispatcher instance. The gap was accepted when its worst case was a stray
write; it now includes deletion, and that acceptance was not revisited.

**Duplicated infrastructure.** Minor and benign: `research.py`,
`deployment.py`, and `cross_device_sync_server.py` each stand up their own
local HTTP handling. Worth noting only because it makes #6's missing SSRF
restriction concretely reachable within this tree, as flagged.

**Shared-state collisions.** I looked and found none material. The demo harness
builds a per-run throwaway root; `LocalDispatcher` binds `memory_namespace` at
construction and rejects mismatches; `__post_init__` refuses a `db_path` equal
to any governance DB. `JARVIS_SAFETY_DB` and `JARVIS_AUTONOMY_DB` are pointed
at the *same* file by `build_throwaway_runtime` — intentional (both schemas
coexist), and I confirmed it is not a collision.

**Accidental changes to frozen infrastructure — none.** Verified: the tracked
diff touches four files, none under `core/`, `security/`, `infrastructure/`, or
`tools/`. `MissionRunner`'s gate sequence is invoked, never re-enacted or
bypassed. `ScopeGuard.check_path()` is called through the runner with no
override (there is none to pass). `AutonomyDial`'s raise-asymmetry is intact.
The T1 post-approval recheck and the Blocker-3 reservation ordering are
untouched. On the mechanical criteria available to me, `ORCHESTRATION_BOUNDARY`
compliance is clean.

**Two defects in this session's own fixes, both small, both unflagged.**

1. `demo_harness.py`'s cleanup: `rt_ref.audit.close()` is **not** wrapped in
   `try`/`except`, and it runs *before* `shutil.rmtree(root)` in the `finally`
   block. If `close()` raises, `rmtree` never executes — reinstating the exact
   `%TEMP%` leak the fix was written to eliminate — and the exception replaces
   whatever propagated from the `try` body, masking the original failure. A
   `try`/`except` around the close, or a nested `finally`, resolves it.
2. `AuditLog.close()` closes only the **calling thread's** connection
   (`self._local.conn`) [TRACED]. Correct for this single-threaded harness, and
   Fable's audit of every other connection holder on the path was thorough and
   right. Recording it as latent: if the harness ever becomes multi-threaded,
   the leak returns silently and the same `%TEMP%` symptom reappears.

**Platform portability — a Windows fix landing on the Linux target
[EXECUTED].** `_reject_reserved_windows_device_name()` runs unconditionally,
with no `os.name` / `sys.platform` branch. Confirmed by direct call: `aux`,
`data/con/notes.txt`, `prn.log`, `nul`, and `com3` are all rejected. Every one
is a legal filename on Ubuntu 24.04. This is a Windows-dev-host correctness fix
that silently narrows the production Linux target's legal path space, and it
landed immediately before the still-blocked Ubuntu verification step — so the
first real Ubuntu run will exercise behavior no one has tested there. Low
practical severity; trivial to fix (guard on `os.name == "nt"`, or keep it
unconditional deliberately and say so).

**Open blocker, noted not chased.** The #2/#3/#5 OS-enforced Ubuntu-24.04 WSL
demo run remains blocked; this session's sudo access was refused by its own
permission classifier and the operator has not answered the scoped-rule
request. I did not attempt it, per instruction. Two findings above make that
run more valuable than it was before: it is the only environment where the
symlink-escape defense can actually be exercised (§Second Cross-Cutting
Finding), and the only one where the platform-blind reserved-name filter's
real-target behavior can be observed.

---

## MATERIAL DISAGREEMENTS WITH THE DIRECTOR AND FABLE

Stated plainly, since independent review is worth little if it only concurs.

1. **`local_dispatcher.py` PASS is too broad.** Fable's Area 6 verdict is
   correct for everything it examined and its methodology was rigorous. But
   "PASS / HIGH confidence" on the module that is "the actual execution surface
   used by the real `MissionRunner` gate sequence" reads as a containment
   endorsement, while the module's containment ceiling is set by an action that
   review never examined. I would scope the verdict to the file actions.

2. **The symlink failure is not "unrelated."** Both reports classify it as
   environment noise. It is the marker of an untested defense that this
   session's central claim depends on. Same facts, materially different
   consequence.

3. **`delete_file` at `risk_tier` 1 should have been questioned.** It sits in
   the demo harness, in the diff both reviews read, and it contradicts a stated
   `CLAUDE.md` invariant. Neither review raised it, I think because both framed
   the new actions as a containment question rather than an authorization one.

4. **#9's real architectural risk is the scheduler channel, not the past-time
   bug.** The fix reviewed is good. The capability's structure — execution that
   the kill switch cannot revoke and the audit log never records — is a larger
   issue than the defect that was fixed, and went unexamined.

5. **`research.py` is not fully closed.** Fable's PARTIALLY CONFIRMED was right
   at the time; the `TimeoutError` fix is now real and I independently confirm
   it. But the underlying property — "the declared timeout is a resource upper
   bound" — is still not established, because there is no size cap. 83.9 MB
   arrived in 0.98 seconds inside a 10-second budget.

6. **Where I fully concur:** the WhatsApp CRITICAL and its retraction (correct
   call, correctly resolved, no residual overstatement); the reserved-name and
   `\\?\` fixes (real, and Fable's sibling-prefix escape test was exactly the
   right thing to check); the demo-harness WAL leak (a genuinely well-diagnosed
   defect with unusually good physical evidence in the leftover `%TEMP%`
   databases); and the video sign-correctness tests. I re-ran the suite and
   reproduce the results.

---

## OVERALL RECOMMENDATION

**KEEP WITH CHANGES**, at the level of the whole session's work.

This is real engineering with real evidence and no fabricated status that I
could find — I went looking specifically for invented results and did not find
any. The "evidence over completion" directive is being followed in substance,
not just cited; the WhatsApp retraction in particular is the system working as
intended. Nothing here should be reverted, and nothing I found argues against
committing the tree once the documentation changes below are made.

The single most important change before any of #2/#3/#5 is described as
contained, or wired to anything that generates plans rather than a
hand-authored list:

> **State, in `local_dispatcher.py`'s docstring and in any status line that
> cites `_confine()`, that `run_python` is unconfined arbitrary code execution
> which is not bounded by the workdir boundary — and that on an
> advisory-enforcement host it is therefore bounded by nothing.** The demo
> harness evidence for #2/#3/#5 demonstrates gate sequencing and auditing,
> which are real; it does not demonstrate containment, and the difference
> matters most precisely on the OS-enforced Ubuntu host where the remaining
> verification step is still blocked.

Recommended follow-ups, in the order I would take them:

1. Scope the `local_dispatcher.py` containment language to the file actions;
   document `run_python`'s authority explicitly. *(documentation only)*
2. Revisit `delete_file`'s `risk_tier` in `demo_harness.py`, or document why
   Tier 1 is correct there against `CLAUDE.md`'s delete invariant.
3. Record the scheduled-task-escapes-the-kill-switch property as a known
   architectural boundary; fix `delete_task`'s silent failure.
4. Add a max-response-size cap and a destination-address restriction to
   `research.py` before any planner-facing wiring.
5. Wrap `rt.audit.close()` in `try`/`except` so a close failure cannot suppress
   `rmtree`.
6. Decide whether `_reject_reserved_windows_device_name` should be
   platform-guarded, and say which on purpose.
7. When the Ubuntu/WSL sudo rule is granted, treat symlink-escape testing
   against `_confine()` as a first-class objective of that run, not a
   side effect of it.

None of these is a blocker for continuing. Items 1 and 2 are documentation and
a one-integer decision, and both are cheap now and expensive after something
starts generating plans.

*— Council, 2026-08-22. Advisory only. No file in this repository was modified
by this review; this document is the only file it creates. Authorization for
any commit or freeze remains with the Director and the operator.*
