# Certification Evaluation — 2026-08-22 (post-closure)

**This is a CURRENT CERTIFICATION DECISION, performed after the verification
campaign closed** (`CAMPAIGN_CLOSURE_2026-08-22.md`), per the operator's
explicit "CERTIFICATION-ONLY DIRECTIVE." It is the certification-evaluation
step the campaign itself never performed on its own authority (doctrine §1:
the implementation agent may propose, not self-certify — this document is
that evaluation, now explicitly authorized).

**It does not reopen, rewrite, or expand the closed campaign.** No code, no
tests, and no capability contracts were modified to produce this document.
The historical accounting in `CERTIFICATION_LEDGER_2026-08-22.md` (31
findings, 22 fixed, 1 blocked, 8 deferred, 0 cross-scope) is unchanged and
is not restated here except where a specific finding's status is directly
relevant to a certification determination.

**HISTORICAL CAMPAIGN RESULT** (unchanged, cited for reference):
`CAMPAIGN_CLOSURE_2026-08-22.md` §1 — 0/8 GREEN, because the campaign
itself never performed a certification evaluation, not because evidence was
assumed insufficient.

**CURRENT CERTIFICATION DECISION** (this document): performed the
evaluation. Result below.

---

## 1. Executive summary

**0 of 8 contracts are certifiable GREEN today.** This is not the same
conclusion as the campaign's closing statement for the same reason — the
campaign said "not certified because no evaluation was performed"; this
document says "evaluated, and every one of the 8 has at least one
concrete, cite-able reason it fails a *mandatory* dimension of the
governing 16-dimension model." Five of the eight (C6, C9, C4, C11A, C12A)
share the same root structural cause: **zero Authorization/Audit evidence
(E0)**, because none of them are wired into `core.mission_runner.MissionRunner`
at all — not "weak" evidence, *no* evidence, for two dimensions the
doctrine treats as mandatory for every contract. The other three (C2, C3,
C5) do have real Authorization/Audit evidence (E3–E4) because they run
through `LocalDispatcher`→`MissionRunner` — but each has a live, unresolved
dispute about whether a specific action's declared `risk_tier` is correct,
which is itself an Authorization-dimension gap of a different, narrower
kind. **C5 is the closest to a defensible GREEN** — its blocker (F-C5-2) is
the smallest-scope open question of the eight, and every other dimension
for C5 already sits at E3–E4 with no other open questions.

No number was targeted. This is what the evidence, read rigorously against
the mandatory-dimension requirement, actually supports.

---

## 2. 8-capability certification table

| # | Contract | Status | Decision | Primary blocking reason |
|---|---|---|---|---|
| 1 | C2-CODEEXEC-1.0 | NOT GREEN | **BLOCKED** | F-C2-3 — unresolved `run_python` Tier dispute (HUMAN_DECISION_REQUIRED) |
| 2 | C3-PROJECTEXEC-1.0 | NOT GREEN | **BLOCKED** | F-C2-3 — same instance, C3's own demo composition contains the disputed `run_python` step |
| 3 | C5-FS-1.0 | NOT GREEN | **BLOCKED** | F-C5-2 — unresolved `move_file` Tier dispute (narrower, lower-severity than F-C2-3) |
| 4 | C6-RESEARCH-1.0 | NOT GREEN | **BLOCKED** | E0 Authorization/Audit (never wired into `MissionRunner`) + F-C6-2 (SSRF, real, unaddressed) |
| 5 | C9-SCHEDULING-1.0 | NOT GREEN | **BLOCKED** | Product contract (firing) is E0, external/environmental, root-caused; wrapper also has E0 Authorization/Audit |
| 6 | C4-MESSAGING-1.0 | NOT GREEN | **BLOCKED** | Product contract (send/receive) has zero implementation; external dependency (no account, no display) |
| 7 | C11A-IMAGE-1.0 | NOT GREEN | **BLOCKED** | E0 Authorization/Audit (never wired into `MissionRunner`) |
| 8 | C12A-VIDEO-1.0 | NOT GREEN | **BLOCKED** | E0 Authorization/Audit (never wired into `MissionRunner`) |

**GREEN: 0/8. BLOCKED: 8/8. YELLOW: 0/8. RED: 0/8. DEFERRED (per-capability):
0/8** (the one DEFERRED item in this campaign — `run_python` sandboxing —
is cross-cutting, already recorded, not a capability-level disposition).

---

## 3. Capabilities certified GREEN

**None.** See §5–6 for exactly why, per capability.

---

## 4. Per-capability evaluation

### Capability: #2 — Code execution
**Contract:** `C2-CODEEXEC-1.0` (trusted, hand-authored `run_python`
execution only)
**Status:** VERIFIED / EVIDENCE COMPLETE for what it covers — NOT
CERTIFIABLE
**Certification decision:** BLOCKED
**Evidence:** Real subprocess execution, independently proven separate-OS-
process (PID-diff test), sys.exit containment; negative testing for
missing/non-str/empty `code` (F-C2-1) and non-Mapping `args` (F-C2-4), both
mutation-tested and confirmed load-bearing; Council's adversarial finding
that `run_python` is unconfined (E4, correctly scopes the contract to (A)
trusted-only, §1 of the contract). Real execution E3–E4 across the board.
**Relevant tests:** `test_run_python_success`,
`test_run_python_executes_in_a_genuinely_separate_os_process`,
`test_run_python_sys_exit_does_not_kill_the_calling_process`,
`test_run_python_rejects_missing_code`/`_non_str_code`/`_empty_code`,
`test_non_mapping_args_raises_localdispatcherror_not_raw_attributeerror[run_python]`.
**Relevant findings:** F-C2-1 (FIXED), F-C2-2 (FIXED), F-C2-4 (FIXED).
**Remaining findings:** F-C2-3 — HUMAN_DECISION_REQUIRED, untouched.
**Why it blocks GREEN:** Dimension 9 (Authorization) of the contract's own
scoring (`C2-CODEEXEC-1.0.md` line 113) reads: *"Both production call sites
declare `run_python` at `risk_tier: 1`... this is the same class of
mislabeling Council already found and fixed for `delete_file`... and it has
not been corrected for `run_python`... an unresolved architectural
question."* A mandatory dimension with a live, undecided correctness
dispute cannot be marked satisfied — this is not a documentation gap, it is
a genuine unresolved question about whether the certified contract's
current authority level is even correct.
**Final certification rationale:** BLOCKED. Not touched, not reinterpreted,
per explicit standing instruction. Every other dimension for this contract
is at E3–E4; this is the sole blocker.

---

### Capability: #3 — Autonomous project execution
**Contract:** `C3-PROJECTEXEC-1.0` (gated structured-plan execution via
`MissionRunner`, hand-authored plans only)
**Status:** VERIFIED / EVIDENCE COMPLETE for structured-plan execution —
NOT CERTIFIABLE
**Certification decision:** BLOCKED
**Evidence:** Real 3-step DAG through the unmodified `MissionRunner` gate
sequence; fail-stop behavior now demonstrated for this exact composition
(F-C3-1) rather than only generically elsewhere; plan-safety validation
inherited from the frozen, unmodified `core/plan_safety.py`.
**Relevant tests:** `demo_autonomous_project` (via `demo_harness.py`),
`test_autonomous_project_composition_stops_at_the_failing_step`.
**Relevant findings:** F-C3-1 (FIXED).
**Remaining findings:** F-C2-3 — inherited, not borrowed. C3's own dimension
9 (`C3-PROJECTEXEC-1.0.md` §2) states explicitly this is "the same instance"
because C3's demo composition's middle step **is** a `run_python` step at
the disputed tier — this is C3's own evidence gap, not an artificial
downgrade imported from C2's status (the directive's "don't downgrade for
another capability's issue" concern does not apply here, since the
disputed action is literally inside C3's own certified composition).
**Why it blocks GREEN:** Same reasoning as C2 — an unresolved,
correctness-disputed Authorization dimension is disqualifying, and this
dispute is intrinsic to C3's own demonstrated behavior, not inherited
cross-contract.
**Final certification rationale:** BLOCKED, same root cause as C2, own
evidence.

---

### Capability: #5 — Terminal / computer control (filesystem scope)
**Contract:** `C5-FS-1.0` (five bounded filesystem actions:
`write_file`/`read_file`/`list_dir`/`delete_file`/`move_file`)
**Status:** VERIFIED / EVIDENCE COMPLETE — the strongest of the 8 — NOT YET
CERTIFIABLE
**Certification decision:** BLOCKED (narrowest, closest-to-resolvable
blocker of the eight)
**Evidence:** Extensive adversarial escape-vector testing (Fable), real
symlink-escape attack independently constructed and blocked on the hardened
Linux host (E4), real mutation testing across four protections
(`_confine()`, reserved-device-name filter, `max_file_bytes`,
`workdir`/`app_root` separation) — one genuine test-quality gap found and
fixed (F-C5-4: two "escape" tests were passing incidentally, not via real
containment), atomicity proof for `move_file`'s partial-failure case, real
Tier-3-delete-DENIED demonstration with the file independently verified
untouched afterward.
**Relevant tests:** `test_path_escape_is_refused`,
`test_delete_file_path_escape_is_refused` (both strengthened this session),
`test_symlink_inside_workdir_pointing_outside_is_not_followed`,
`demo_delete_is_correctly_gated_as_tier_3`,
`test_move_file_silently_overwrites_existing_destination`, plus 20+ other
negative/adversarial tests.
**Relevant findings:** F-C5-1, F-C5-3, F-C5-4, F-C5-5, F-C5-6, F-C5-7 (all
FIXED).
**Remaining findings:** F-C5-2 — open, parked.
**Why it blocks GREEN:** Dimension 9 (`C5-FS-1.0.md` line 67): `delete_file`
is correctly Tier 3 and demonstrated as such, but `move_file`'s Tier 1
declaration is now an open question — F-C5-1 demonstrated it silently,
irreversibly overwrites an existing destination file, and nobody has
adjudicated whether that still warrants unattended (Tier 1) eligibility.
This is structurally the same *kind* of gap as F-C2-3 (a live tier
dispute), not a documented-and-accepted limitation like F-C5-3's original
resource cap gap (which was fixed) or F-C11-3/F-C12-3's honestly-scoped
algorithmic boundaries. A disputed Authorization declaration blocks E5 the
same way regardless of how narrow it is.
**Final certification rationale:** BLOCKED, but this is the smallest,
fastest-to-resolve blocker of the eight — narrower in scope than F-C2-3
(requires the plan author to target an *existing* path, not inherent to
every call) and every other dimension for C5 is already at E3–E4 with
nothing else open. If the operator resolves F-C5-2, C5 is the most
plausible candidate to reach GREEN next among the eight — stated as an
observation, not a recommendation to act on it now.

---

### Capability: #6 — Internet research
**Contract:** `C6-RESEARCH-1.0` (bounded HTTP(S) GET + text extraction,
standalone, ungated)
**Status:** VERIFIED / EVIDENCE COMPLETE for the standalone mechanism — NOT
CERTIFIABLE
**Certification decision:** BLOCKED
**Evidence:** Real local-HTTP-server tests plus a real live fetch; four
real, independently-found-and-fixed defects this session (size cap,
wall-clock deadline, `TimeoutError` wrap, and — the most significant —
F-C6-3: the scheme check's own test didn't actually prove local-file-
disclosure prevention on Windows, fixed and re-verified against the same
mutation); mutation testing on all four protections, all confirmed
load-bearing.
**Relevant tests:** `test_response_exceeding_max_response_bytes_raises_researcherror`,
`test_slow_drip_response_is_bounded_by_total_timeout_not_per_read`,
`test_full_hang_after_headers_raises_researcherror_not_raw_timeouterror`,
`test_rejects_non_http_scheme` (rewritten this session).
**Relevant findings:** F-C6-3, F-C6-4, F-C6-5 (all FIXED).
**Remaining findings:** F-C6-1 (structural, open), F-C6-2 (SSRF, open,
explicitly out of scope).
**Why it blocks GREEN:** Dimension 9/10 (`C6-RESEARCH-1.0.md` lines 76–77):
*"N/A — not applicable, because this function has never been declared as a
`Step` with a `risk_tier` at all. No authorization model of any kind wraps
it"* — E0. *"None. No `AuditLog` row is ever written... because nothing
routes this call through `MissionRunner`"* — E0. The contract's own text
calls this "the central finding of this contract," not a minor gap. Two
mandatory dimensions with **zero** evidence, not weak evidence, is
disqualifying regardless of how strong the other 14 dimensions are.
Separately, F-C6-2 (no SSRF/destination-address protection) is a real,
unaddressed security gap for the "unrestricted destination" risk surface —
a second, independent reason this cannot be GREEN even setting the E0 issue
aside.
**Final certification rationale:** BLOCKED by a structural architecture
fact (not wired into any gate sequence — resolving this requires new
integration work, out of scope for a documentation-only certification
pass) plus a real, separately unaddressed security gap (F-C6-2).

---

### Capability: #9 — Scheduling
**Contract:** `C9-SCHEDULING-1.0` (Windows Task Scheduler create/query/
delete wrapper; the product contract is the trigger firing)
**Status:** VERIFIED / EVIDENCE COMPLETE for create/query/delete — E0 for
the actual product contract
**Certification decision:** BLOCKED
**Evidence:** Real `schtasks.exe` round-trips (11+ tests), real mutation
testing across three protections (past-time check, delete-failure
distinction, malformed-time parsing) — one genuine test-hygiene gap found
and fixed (F-C9-3: the past-time test left a real orphaned OS task on
failure, confirmed via `schtasks /query`, cleaned up, fixed, re-verified).
**Relevant tests:** `test_create_with_past_time_raises_schedulingerror_before_calling_schtasks`,
`test_delete_task_genuine_failure_raises_schedulingerror`,
`test_create_with_malformed_time_raises_schedulingerror`.
**Relevant findings:** F-C9-3, F-C9-4, F-C9-5 (all FIXED).
**Remaining findings:** F-C9-1 (open, highest-severity non-blocking item of
the campaign), F-C9-2 (external, root-caused).
**Why it blocks GREEN:** F-C9-2 — the capability's own declared product
contract ("schedule something to happen later") is the trigger firing,
which has E0 evidence, root-caused to an environment limitation
(`Logon Mode: Interactive only`), not assumed. This alone is
disqualifying — it is the actual thing the capability exists to do. The
wrapper additionally shares the E0 Authorization/Audit structural gap with
C6/C4/C11A/C12A, and F-C9-1 (no content validation on the scheduled
`command`, combined with the already-documented fact that a fired task runs
entirely outside every H0 gate) remains real and open.
**Final certification rationale:** BLOCKED, dominant reason external
(firing never observed, root-caused) — unchanged from every prior session's
classification of this capability. Not re-probed per standing instruction
against repeatedly chasing the same environment boundary.

---

### Capability: #4 — Messaging automation (WhatsApp)
**Contract:** `C4-MESSAGING-1.0` (pre-authentication login-boundary probe
only; no send/receive exists)
**Status:** VERIFIED / EVIDENCE COMPLETE for the pre-auth probe — ZERO
evidence for the actual product contract (there is no code to evaluate)
**Certification decision:** BLOCKED
**Evidence:** Real Playwright browser reaches the real WhatsApp Web QR
page; real mutation testing on the login-surface detection logic (clean);
F-C4-3 this session — the most interesting finding of the whole campaign —
`screenshot_path=None` doesn't crash, Playwright silently skips saving and
returns a fake-looking success (a genuine silent-wrong-success case,
confirmed by a real 12.6-second browser launch during the mutated test
run), now fixed.
**Relevant tests:** `test_real_browser_reaches_whatsapp_qr_login_surface`,
`test_probe_wraps_playwright_error_as_messagingerror`,
`test_probe_rejects_non_str_screenshot_path`.
**Relevant findings:** F-C4-1, F-C4-3 (both FIXED).
**Remaining findings:** F-C4-2 (open, non-blocking — no clear ordinary-
engineering fix without more infrastructure than a zero-caller probe
warrants).
**Why it blocks GREEN:** No authenticated account exists (genuine external
dependency), no send/receive implementation exists at all (not
under-evidenced — literally zero code), and the documented production
target has no display for the `headless=False` requirement this probe
needs (a second, structurally distinct blocker). This is the cleanest
BLOCKED case of the eight: no ordinary engineering defect hides behind the
label.
**Final certification rationale:** BLOCKED. Unchanged from every prior
session's classification — correctly so.

---

### Capability: #11A — Image understanding (deterministic)
**Contract:** `C11A-IMAGE-1.0` (deterministic region/shape detection,
synthetic input only; C11B — learned understanding — is a separate,
unscored, zero-implementation claim)
**Status:** VERIFIED / EVIDENCE COMPLETE for the narrowly-scoped
deterministic claim — NOT CERTIFIABLE
**Certification decision:** BLOCKED
**Evidence:** Real algorithmic execution against synthesized PNGs;
Fable-generalized honest-failure regression (occlusion-driven
misclassification, kept as a documented limitation, not hidden); real
mutation testing on two protections this session (`max_pixels` cap,
corrupt-file guard), both confirmed load-bearing; F-C11-4 (non-str `path`
leaked a raw `AttributeError`, fixed — and a useful cross-check:
`video_understanding.analyze_video(None)` was probed at the same time and
found to already be correct, no fix needed there).
**Relevant tests:** `test_shape_classification_matches_ground_truth`,
`test_overlapping_regions_of_different_colors_corrupt_shape_classification`,
`test_find_regions_rejects_image_exceeding_max_pixels`,
`test_describe_image_rejects_corrupt_file`,
`test_describe_image_rejects_non_str_path`.
**Relevant findings:** F-C11-1, F-C11-2, F-C11-4 (all FIXED).
**Remaining findings:** F-C11-3 (open, structural — synthetic-only,
exact-RGB-equality boundary).
**Why it blocks GREEN:** Same structural Authorization/Audit gap as C6 —
never declared as a `Step`, never routed through `MissionRunner`, E0 on
both mandatory dimensions. F-C11-3 is a separate consideration: because the
contract (§0) already explicitly scopes itself to synthetic,
un-antialiased input, F-C11-3 is an *honestly disclosed* limitation of a
narrowly-stated claim, not a broken promise — it does not, by itself, block
GREEN for the contract as literally written. The E0 gap does, regardless.
**Final certification rationale:** BLOCKED by the structural
zero-integration fact, not by F-C11-3's scope limitation (which the
contract already accounts for honestly).

---

### Capability: #12A — Video understanding (deterministic)
**Contract:** `C12A-VIDEO-1.0` (deterministic frame-differencing motion
tracking, single-object synthetic input only; C12B is separate, unscored,
zero-implementation)
**Status:** VERIFIED / EVIDENCE COMPLETE for the narrowly-scoped
deterministic claim — NOT CERTIFIABLE
**Certification decision:** BLOCKED
**Evidence:** Real multi-frame video synthesis and analysis; sign-
correctness independently measured in both directions (not assumed);
static-video zero-motion correctly demonstrated (the "silent wrong answer"
failure class explicitly shown absent); real mutation testing on two
protections this session (`max_frames` cap, `isOpened()` guard) — the
latter revealing that without it, `analyze_video()` would silently report
`frame_count=0` instead of erroring (a real silent-wrong-success risk, now
closed).
**Relevant tests:** `test_detects_real_left_to_right_motion`,
`test_reversed_direction_video_produces_negative_net_travel`,
`test_static_video_produces_zero_motion_not_hallucinated_travel`,
`test_analyze_video_rejects_frame_count_exceeding_max_frames`,
`test_analyze_video_rejects_corrupt_file`.
**Relevant findings:** F-C12-1, F-C12-2 (both FIXED).
**Remaining findings:** F-C12-3 (open, structural — single-object-only
centroid method, mathematically inherent to the technique).
**Why it blocks GREEN:** Same structural Authorization/Audit gap as
C6/C11A — E0 on both mandatory dimensions, never wired into `MissionRunner`.
F-C12-3, like F-C11-3, is an honestly-scoped limitation the contract
already discloses (§0), not itself disqualifying on its own.
**Final certification rationale:** BLOCKED by the structural
zero-integration fact.

---

## 5. Findings that block certification

| Finding | Capability | Type | Why it blocks |
|---|---|---|---|
| F-C2-3 | C2, C3 | Authorization dispute | Unresolved Tier correctness question, HUMAN_DECISION_REQUIRED |
| F-C5-2 | C5 | Authorization dispute | Unresolved Tier correctness question, narrower scope |
| (structural) | C6, C9, C4, C11A, C12A | E0 Authorization + E0 Audit | Never wired into any gate sequence — zero evidence, not weak evidence, for two mandatory dimensions |
| F-C6-2 | C6 | Security gap (real, unaddressed) | No SSRF/destination-address protection |
| F-C9-2 | C9 | External/environmental | Trigger firing never observed, root-caused |
| F-C9-1 | C9 | Real, unresolved, high-severity | Unconfined scheduled `command` + fires-outside-every-gate |
| (no impl.) | C4 | Zero implementation | Send/receive contract has no code at all |

## 6. Findings that do NOT block certification

| Finding | Capability | Why it doesn't block |
|---|---|---|
| F-C4-2 | C4 | Deferred, non-blocking resource-cap gap on an already-BLOCKED capability |
| F-C6-1 | C6 | Same fact as the structural E0 gap above — not double-counted as a separate blocker |
| F-C11-3 | C11A | Honestly disclosed in the contract's own declared scope (§0) — not a broken promise |
| F-C12-3 | C12A | Same — honestly disclosed, mathematically inherent to the declared method |

---

## 7. F-C2-3 treatment

**Not resolved. Not modified. Not reinterpreted.** Its only role in this
evaluation was as evidence *for the certification determination itself*
(it is the reason C2 and C3 are BLOCKED) — exactly as the operator's
directive specified ("if it affects C2 certification under the governing
doctrine, report that C2 cannot be GREEN until the required decision is
made. Otherwise leave it exactly as-is"). It affects C2 and C3. It is left
exactly as-is.

---

## 8. Evidence references

`C2-CODEEXEC-1.0.md`, `C3-PROJECTEXEC-1.0.md`, `C5-FS-1.0.md`,
`C6-RESEARCH-1.0.md`, `C9-SCHEDULING-1.0.md`, `C4-MESSAGING-1.0.md`,
`C11A-IMAGE-1.0.md`, `C12A-VIDEO-1.0.md` (all repo root, dimension tables
and §Findings sections cited by line number above where feasible);
`CERTIFICATION_LEDGER_2026-08-22.md` (findings ledger, mutation-coverage
matrix); `CAMPAIGN_CLOSURE_2026-08-22.md` (final verification run: 524
passed, 1 known pre-existing failure, 1 skipped, 3 deselected — this run
supports every E3/E4 evidence-level claim cited above; it was **not**
re-run for this evaluation, since no code changed between closure and this
document).

**Item 7 of the certification rules — the Windows symlink-privilege
failure:** not relevant to any of the 8 Gate-1 contracts. It is
`tests/test_h0.py::test_symlink_escape_is_blocked`, an H0-core-suite test
of `security/scope_guard.py` (frozen, separately closed at H0
certification, `0aec86f`) — a different layer entirely from any of these 8
capability contracts. C5's own symlink-escape test
(`test_symlink_inside_workdir_pointing_outside_is_not_followed`) is a
separate, capability-layer test that passes on Windows (graceful skip, no
privilege available) and was independently verified passing for real on
the hardened Linux host in a prior session — that evidence stands on its
own and is unaffected by the unrelated H0-layer failure.

---

## 9. Final certified count

**0/8.**

## 10. Final non-certified count

**8/8**, all BLOCKED (none RED, none YELLOW as a primary disposition —
every one has a specific, identifiable, cite-able blocking condition, not
a vague "not good enough").

## 11. Remaining decisions required from the human

1. **F-C2-3** (unchanged, pre-existing): should `run_python` be Tier 3?
   Blocks C2 and C3.
2. **F-C5-2** (new to this evaluation's attention, though recorded since
   the contract was written): is `move_file`'s Tier 1 declaration still
   correct given its demonstrated silent-overwrite behavior? Blocks C5.
   Smaller-scope than F-C2-3.
3. **Whether to authorize a wiring milestone** for C6/C9/C4/C11A/C12A into
   `MissionRunner` — this is what would be required to close their shared
   E0 Authorization/Audit gap. **Not proposed as a recommendation to act
   on now** — this session performed no scoping for that work, and doing
   so would itself be starting new development, outside this
   certification-only pass's authorization.

No other human decision is required to close this evaluation. This
document is complete.
