# FABLE ADVERSARIAL REVIEW — 2026-08-22 Session

Target: uncommitted, real changes made by a separate "Director" session on
2026-08-22 to seven capability areas under `capabilities/`, following the
same evidence-over-completion campaign directive as the prior
`FABLE_ADVERSARIAL_REPORT_2026-08-21.md`. Reviewer role: independent
adversarial auditor (Fable), same role as that prior report — this document
does not make freeze/architecture decisions. All experiments described as
"run" or "reproduced" were actually executed against the real code in this
repository during this review (Windows 11, Python 3.12.10, this repo's
`.venv`), not reasoned about hypothetically, unless explicitly marked
"not executed — reasoned from code inspection." No files in the repository
were modified by this review; all adversarial probes ran from isolated
scratch scripts and a throwaway sandbox directory outside the repo.

Scope note on "diff": most of the touched files (`scheduling.py`,
`messaging_whatsapp.py`, `research.py`, `image_understanding.py`,
`video_understanding.py`, and their test files) had never been committed to
git before this session, so `git diff`/`git status` shows them as entirely
untracked (`??`) rather than modified — there is no tracked prior version to
diff against. This was confirmed independently via filesystem mtimes
(`Get-ChildItem -Recurse | Sort-Object LastWriteTime`), which cleanly
separates this session's edits (all timestamped 2026-08-22 00:1x–00:2x) from
everything written in earlier sessions. Only `local_dispatcher.py`,
`demo_harness.py`, and `test_local_dispatcher.py` are tracked and produced a
real `git diff`, which was inspected directly.

## Executive Verdict

| # | Area | Verdict | Confidence |
|---|---|---|---|
| 1 | Scheduling — past-time rejection fix | PASS | HIGH |
| 2 | Messaging WhatsApp — `_detect_login_surface()` fix | PARTIAL | HIGH |
| 3 | Research — hermetic local-HTTP-server tests | PASS | HIGH |
| 4 | Image understanding — boundary tests + occlusion regression | PASS | HIGH |
| 5 | Video understanding — `direction` param + sign-correctness tests | PASS | HIGH |
| 6 | Local dispatcher — OSError-wrapping fix, subprocess-isolation test, delete/move_file | PASS | HIGH |
| 7 | Demo harness — AuditLog WAL-handle cleanup fix | PASS | HIGH |

No fabricated test results were found anywhere in this diff: every test I
re-ran actually exercises real code, and every "fix" I probed produces a
measurably different, correct result compared to the pre-fix code path (verified
directly for local_dispatcher and demo_harness via real before/after
comparison; verified for scheduling via direct reproduction of the
underlying `schtasks` defect; verified for image/video understanding via my
own independently-constructed adversarial inputs, not just the shipped
fixtures). One finding is flagged **CRITICAL** below (area 2): the specific
factual narrative used to justify the messaging-WhatsApp fix does not
reproduce under my own live, independent re-test of the real page — the
resulting code is still defensible and the tests still pass, but the
evidence trail for *why* the fix was needed does not hold up under
scrutiny, which is exactly the kind of gap the campaign directive's
"no invented test results, honest documentation" standard is meant to
catch.

---

## Area 1 — Scheduling: past-start-time rejection

**1. Original Requirement:** Capability #9 (scheduling) MMI. Specific claim
under review: `capabilities/scheduling.py`'s `create_one_shot_task()` now
validates that `start_time_hhmm` is in the future *before* calling
`schtasks`, closing `FABLE_ADVERSARIAL_REPORT_2026-08-21.md` Finding F-05
("`schtasks /create` does NOT itself reject a past time — it silently
creates the task anyway").

**2. Atomic claims:** (a) a past `HH:MM` is rejected with `SchedulingError`
before any OS call; (b) the real scheduler genuinely accepted past times
before this validation existed (i.e. the bug is real, not invented); (c) the
create/query/delete contract for valid inputs is unaffected.

**3. Implementation:** `datetime.datetime.combine(now.date(), requested) <=
now` computed and checked before `subprocess.run([... "schtasks", "/create"
...])`.

**4. Independent oracle / direct repro:** I bypassed the module entirely and
called `schtasks /create` directly with a deliberately past time
(`/st 01:43` when the real clock read `01:53:24`). Real result:
`rc=0`, `stdout="SUCCESS: ... has successfully been created."`,
`stderr="WARNING: Task may not run because /ST is earlier than current
time."`, and `/query /v` confirmed the task was actually created
(`Next Run Time: N/A`). This independently confirms the underlying defect
is real: `schtasks` returns success (rc=0) for a past time, with only an
easily-missed stderr warning that this module's pre-fix code (which only
checked `returncode != 0`) would never have surfaced. The module's
characterization as "silently accepts" is accurate for any caller that
follows this module's own error-handling contract (return-code only).

**5. Normal execution:** Ran `pytest capabilities/tests/test_scheduling.py
-v` — all 10 tests passed in 1.40s, including real create → query → delete
round trips against the live Windows Task Scheduler (not mocked).

**6. Failure matrix (adversarially extended beyond the shipped tests):**
- Exact-boundary second precision: verified in code review that the check
  uses second-level granularity (`datetime.time` has zero seconds when
  parsed from `HH:MM`), so a request for the *current* minute after any
  seconds have elapsed in it is correctly rejected as past — this closes a
  real edge case the naive "compare HH:MM strings" version would have
  missed.
- **Real, documented scope gap (not a bug, but worth flagging):** the
  validation only ever compares against *today's* date — a legitimate
  "5 minutes after midnight" request made late at night (e.g. now=23:58,
  requesting "00:05") is rejected as "past," because there is no way to
  express "tomorrow" in this module's `HH:MM`-only interface. This is
  consistent with the module's own docstring ("must be in the future
  today"), so it is an honest, documented limitation, not a
  misrepresentation.
- Malformed-input fuzzing (`"24:00"`, `"-1:30"`, `"14:30:00"`, `" 14:30"`,
  extremely large minute values via Python's arbitrary-precision `int()`):
  all correctly raise `SchedulingError` via the existing
  `except (ValueError, AttributeError)` clause — no crash, no silent
  pass-through.
- A microsecond-scale TOCTOU race exists in principle (the validation reads
  `datetime.now()` once, then several milliseconds elapse before the actual
  `schtasks` call) but is not practically exploitable — `schtasks`'
  granularity is minutes, so a few milliseconds of scheduling jitter cannot
  flip a genuinely-future minute into a genuinely-past one in any way a
  caller could reliably trigger.

**7. Plausible fake / fake attack:** A fake that merely swallowed the
`schtasks` stderr `WARNING` line and re-raised on it (rather than doing a
real pre-call datetime comparison) would also make the existing tests pass
— but this is a distinction without a difference in outcome; either
approach genuinely prevents the silent-wrong-success. What a fake attack
*would* catch: if the fix only checked `hour`/`minute` parsing without
comparing to `now`, `test_create_with_past_time_raises_schedulingerror_before_calling_schtasks`
would fail — I confirmed this test's assertions are load-bearing (it also
asserts `task_exists(name) is False` afterward, i.e. it proves the OS call
never happened, not just that an exception was raised).

**8. Verdict: PASS.** Real, reproduced underlying defect; real, targeted
fix; real test coverage that would fail without the fix; no regression in
create/query/delete for valid inputs.

**9. Evidence Confidence: HIGH.**

---

## Area 2 — Messaging (WhatsApp): `_detect_login_surface()` extraction

**1. Original Requirement:** Capability #4 MMI (messaging automation).
Specific claim under review: the login-surface detector was changed from a
"title OR body-keywords" check to a body-only check, because (per the
module's docstring and the new regression test's comment) "WhatsApp's real
'unsupported browser' interstitial ... also titles itself 'WhatsApp'," so
the old title check would misreport the interstitial as a real login page.

**2. Atomic claims:** (a) `_detect_login_surface()` is pure, hermetically
testable logic extracted from the live-browser probe; (b) it correctly
returns `False` for WhatsApp's own unsupported-browser interstitial and
`True` for the real QR/login surface; (c) the *specific reason given* — that
the interstitial's `<title>` is `"WhatsApp"` and this previously caused a
false positive — is a real, previously observed defect.

**3. Implementation:** `capabilities/messaging_whatsapp.py::_detect_login_surface(title, body_text)`
takes `title` as a parameter but the function body never reads it —
detection is 100% based on `"scan"`/`"qr"`/`"log in"` substrings in the
lowercased body text.

**4. Hermetic tests:** Ran `pytest capabilities/tests/test_messaging_whatsapp.py
-v` — 9 hermetic tests pass (the one `@pytest.mark.live` test is correctly
excluded from the default run by `pytest.ini`'s `-m "not live"`).

**5. Independent oracle — real, live re-verification (this is where the
finding is):** I launched a real Playwright/Chromium browser three separate
times against the real `https://web.whatsapp.com`, exactly reproducing the
module's own `page.goto(..., wait_until="domcontentloaded")` +
`page.wait_for_timeout(4000)` sequence:
   - `headless=False, channel="chromium"`: reached the real QR login page.
     Real captured body: `"Download WhatsApp for Windows ... Scan to log in
     ... Scan the QR code with your phone's camera ..."` — title was
     `"WhatsApp"`. `_detect_login_surface` on this real content returns
     `True`, correctly.
   - `headless=True, channel="chromium"` (three separate runs, including one
     that polled `page.title()` every second for 10 seconds, and one that
     inspected the raw HTML for a `<title>` tag at all): consistently
     reached the real "unsupported browser" interstitial. Real captured
     body: `"WhatsApp works with Google Chrome 100+ ... Update Google
     Chrome"`. **The real, live title was the empty string `''` in every
     run, and the raw HTML has no `<title>` tag at all** — not `"WhatsApp"`
     as both the module's docstring and the regression test's fixture
     (`title = "WhatsApp"`) assert.

**6. Why this matters:** Since the real interstitial's title is empty, not
`"WhatsApp"`, a hypothetical *old* title-based check
(`title == "WhatsApp" or keyword in body`) would **not** have been fooled by
the real page either — `"" == "WhatsApp"` is `False`. The specific
false-positive scenario the fix claims to have "found and fixed" does not
reproduce against the real, live WhatsApp Web page in this environment,
today. This doesn't mean the resulting code is wrong — a body-only check is
still a reasonable, arguably more robust design regardless of what the
title says — but the causal narrative ("found this real defect while
writing this test") is not independently verifiable, and my direct,
repeated re-test contradicts its specific factual claim. Given the campaign
directive's explicit "no invented test results, honest documentation of
real limitations" standard, an evidence-based narrative that doesn't
survive independent re-verification is a meaningful integrity concern, not
just a documentation nit — **flagged CRITICAL** for what it implies about
how the "real defect found" claims elsewhere in this campaign should be
weighted (some may be real observations at the time that later changed —
WhatsApp's own page is not under this repo's control and could differ by
A/B cohort, region, or date — but that uncertainty should have been stated,
not asserted as settled fact).

**7. Fake attack:** Could a still-broken title-based implementation pass all
9 hermetic tests unchanged? No — `test_detect_login_surface_false_on_unsupported_browser_interstitial`
passes `title="WhatsApp"` and requires `False`; a title-OR-body
implementation would return `True` here and fail this specific test. So the
test *would* catch the specific fake it's aimed at — the issue is narrower
than "the test is fake"; it's that the fixture it tests against
(`title="WhatsApp"`) does not match what I observed on the real page
(`title=""`).

**8. Verdict: PARTIAL.** The resulting code (`_detect_login_surface`) is
correct and defensible on its own merits and is genuinely hermetically
tested; the specific real-environment root-cause narrative used to justify
and motivate the fix does not hold up under my independent live
reproduction.

**9. Evidence Confidence: HIGH** (high confidence in what I observed live,
three times, with two different methodologies — polling `page.title()` and
inspecting raw HTML).

**10. Exact missing evidence for PASS:** either a corrected docstring/test
comment that doesn't assert a specific title value that doesn't reproduce,
or a screenshot/HAR capture from the actual session that first "found" this
defect, timestamped, to rule out environmental drift as the explanation.

---

## Area 3 — Research: hermetic local-HTTP-server tests

**1. Original Requirement:** Capability #6 MMI (internet research). This
session added real, hermetic `http.server`-backed tests
(`test_extracts_title_from_real_local_page`,
`test_script_and_style_content_excluded_from_extracted_text`,
`test_text_excerpt_is_truncated_to_max_excerpt_boundary`,
`test_byte_count_matches_real_response_size`) to replace/augment reliance on
`example.com`'s fixed content (the prior report's Finding F-01-adjacent
weakness for a different capability, but the same underlying pattern).

**2. Normal execution:** Ran `pytest capabilities/tests/test_research.py
-v` — 7 hermetic tests passed in 4.22s (the `@pytest.mark.live` example.com
test correctly deselected).

**3. Independent, self-constructed adversarial inputs (beyond the shipped tests):**
- Confirmed Python's stdlib `HTMLParser` genuinely treats `<script>`/`<style>`
  content as CDATA (not tag-parsed) by feeding it a script block containing
  a literal `<style>leak</style>` string inside a JS string literal — the
  literal text `"leak"` correctly did **not** appear in extracted output,
  ruling out a naive tag-toggle bug I initially hypothesized (a boolean
  `_in_script_or_style` flag that could be prematurely cleared by a nested
  tag) — this hypothesis does not actually apply because of CDATA handling,
  confirmed empirically rather than assumed.
  under an unterminated `<script>` (no closing tag), the entire remainder of
  the document — including a real `<p>` element after it — is silently
  swallowed and `text_excerpt` comes back empty. This is a genuine, real
  limitation of using stdlib `HTMLParser` for extraction (inherent to the
  library, not something this session's changes introduced or claimed to
  fix), reproducible and worth documenting.
- **Found my own new bug via a real local slow-drip HTTP server:** with
  `fetch_and_extract(url, timeout=1.0)` against a server that writes 20-byte
  chunks every 0.4 seconds (each individual read comfortably inside the
  1-second socket timeout), the real fetch took **3.6 seconds** to complete
  — 3.6x the caller's declared timeout. `urllib.request.urlopen`'s
  `timeout` parameter only bounds each individual blocking socket
  operation, not the wall-clock time of `resp.read()`, so a slow/malicious
  server can hold the fetch open far longer than a caller relying on
  `timeout` as a worst-case latency bound would expect. This is a real,
  reproducible, previously-undocumented finding from my own adversarial
  construction (not a claimed fix in this session, so not a "fake fix" —
  a genuine new gap to flag for anyone relying on `timeout` as a hard
  deadline).

**4. Verdict: PASS** for the claimed additions (real hermetic local-server
tests, genuinely exercising real HTML parsing/extraction, not
`example.com`'s static content). The slow-drip timeout gap is a real
finding but is out of scope of what was claimed fixed this session — noted
as a recommendation, not a failure of this session's work.

**5. Evidence Confidence: HIGH.**

---

## Area 4 — Image understanding: boundary tests + occlusion regression

**1. Original Requirement:** Capability #11 MMI. This session added
boundary/negative tests (blank image, sub-`min_size` region, disjoint vs.
touching same-color regions, custom background color, `dominant_colors`
with `n` exceeding actual distinct colors) plus a permanent regression test
(`test_overlapping_regions_of_different_colors_corrupt_shape_classification`)
that locks in a real, previously-adversarially-discovered defect from
`FABLE_ADVERSARIAL_REPORT_2026-08-21.md` (occlusion corrupts the
fill-ratio-based shape classifier) as permanent coverage — not a claimed
fix, an intentionally-preserved known limitation.

**2. Normal execution:** Ran `pytest capabilities/tests/test_image_understanding.py
-v` — all 13 tests passed in 0.73s (two unrelated `Pillow` deprecation
warnings about `Image.getdata`, harmless).

**3. Independent adversarial construction (my own, different from the shipped fixture):**
I built a completely new, differently-shaped/positioned occlusion case: a
large green square (`(20,20)`–`(150,150)`) with a red circle drawn on top,
overlapping its bottom-right corner. Real, independently-run `find_regions()`
result: the green square's `fill_ratio` dropped to `0.867` (below the
`0.90` "square/rectangle" threshold) and was misclassified as
`"circle/ellipse"` — confirming the occlusion defect is a **real,
generalizable class of bug**, not a fixture-specific coincidence tuned to
pass one specific test.

**4. Verdict: PASS.** The new boundary tests are real (genuine PIL image
operations, no mocking), and the occlusion regression test genuinely
reproduces a real defect that I independently confirmed generalizes to
new, self-constructed geometry.

**5. Evidence Confidence: HIGH.**

---

## Area 5 — Video understanding: `direction` parameter + sign-correctness tests

**1. Original Requirement:** Capability #12 MMI. This session added a
`direction: "right"|"left"|"static"` parameter to `synthesize_test_video()`
and two new tests
(`test_static_video_produces_zero_motion_not_hallucinated_travel`,
`test_reversed_direction_video_produces_negative_net_travel`) to turn a
prior one-time manual Fable probe (per the 2026-08-21 report) into permanent
regression coverage.

**2. Normal execution:** Ran `pytest capabilities/tests/test_video_understanding.py
-v` — all 6 tests passed in 0.72s.

**3. Adversarial checks beyond the shipped tests:**
- **Flakiness check:** re-ran `synthesize_test_video(..., direction="static")`
  → `analyze_video()` five times independently; `centroids == []` and
  `net_horizontal_travel_px == 0` every time — the strict, non-fuzzy
  assertion (`centroids == []`, not "close to zero") is not flaky on this
  machine/codec (`mp4v`/OpenCV), i.e. the lossy encoder does not introduce
  spurious motion noise for a static synthetic frame.
- **No cheating path exists:** `analyze_video()`'s signature takes only
  `path`, never `direction` — it cannot special-case its output based on
  which synthesis mode produced the file, so a sign-correct result can only
  come from genuine per-pixel frame differencing.
- **Fake attack:** a fake `analyze_video()` that always returns a fixed
  sign based on file size or frame count (rather than real pixel diffing)
  would need to separately fake correct behavior for 3 independently
  distinguishable inputs (right/left/static) with no shared signal other
  than actual pixel content — I did not find a plausible non-pixel-based
  heuristic that would satisfy all three assertions simultaneously.

**4. Verdict: PASS.** Real per-pixel frame-differencing algorithm (verified
by code reading — no hardcoding, no reliance on the `direction` parameter
which the analysis function never sees), real sign-correct output on
independently-constructed video files, reproducibly deterministic on this
machine.

**5. Evidence Confidence: HIGH.**

---

## Area 6 — Local dispatcher: OSError-wrapping fix, subprocess-isolation test, `delete_file`/`move_file`

This is the highest-stakes area (it is the actual execution surface used by
the real `MissionRunner` gate sequence), and the one with a real, trackable
`git diff` (not a wholly-new untracked file), so it received the deepest
adversarial treatment.

**1. Original Requirement:** Two claimed fixes: (a) raw `OSError` was
leaking out of `write_file`/`read_file`/`list_dir` instead of the
documented "`LocalDispatchError` for any dispatch failure this module
itself detects" contract; (b) no test proved `run_python` executes in a
genuinely separate OS process (vs. an in-process `exec()` that would satisfy
every prior assertion identically — `FABLE_ADVERSARIAL_REPORT_2026-08-21.md`
Finding F-04). Plus two new actions, `delete_file`/`move_file`, claimed to
reuse the exact same `_confine()` realpath-containment boundary as
`read_file`/`write_file`.

**2. Real before/after proof of the OSError-wrapping fix:** I loaded the
pre-session, HEAD-committed version of `local_dispatcher.py` (via `git show
HEAD:...`) under a separate module name alongside the current working-tree
version, and called `read_file` on a real directory (not a file) through
each:
   - **Pre-fix (HEAD):** raised a raw `PermissionError` — confirmed the
     leak was real, not a hypothetical.
   - **Current (working tree):** raises `LocalDispatchError: LocalDispatcher:
     read_file failed for 'subdir': [Errno 13] Permission denied: ...` —
     correctly wrapped.

   I then constructed 6 independent OSError-triggering scenarios not in the
   shipped test file, across every file action including the two brand-new
   ones: `read_file` on a directory, `list_dir` on a plain file,
   `write_file` where a parent path component is itself a file,
   `delete_file` on a directory, `delete_file` on a nonexistent file, and
   `move_file` with a nonexistent source. **All 6 were correctly wrapped as
   `LocalDispatchError` with no raw exception leaking** — the fix is
   comprehensive across the action surface, not just the one diagnosed code
   path.

**3. Real proof of subprocess isolation:** Independently verified the
shipped `test_run_python_executes_in_a_genuinely_separate_os_process`
(`os.getpid()` printed by the child differs from the test process's PID)
and `test_run_python_sys_exit_does_not_kill_the_calling_process` are strong,
non-spoofable oracles: an in-process `exec()`-based fake would read the
*same* `os.getpid()` inside the child code (both tests would fail), and a
`sys.exit()` executed truly in-process would raise `SystemExit` and
terminate/interrupt the calling test process rather than being contained to
a subprocess whose exit code is captured normally.

**4. New adversarial escape-vector construction for `_confine()`/`delete_file`/`move_file`
(beyond the shipped tests), run against an isolated sandbox `LocalDispatcher`
instance outside the repo:**
- Classic path-traversal/UNC/drive-relative vectors (`C:foo.txt`,
  `C:/foo.txt`, `//server/share/x`, `..\\..\\Windows\\System32`, bare `..`)
  all correctly resolve outside `workdir` and are rejected — consistent
  with the prior report's already-validated Layer-2 `realpath()` logic,
  which `delete_file`/`move_file` genuinely reuse unchanged.
- **Self-nested-move attempt:** `move_file(src=".", dst="renamed_root")` —
  attempting to move the entire `workdir` into a subdirectory of itself.
  `_confine(".")` legitimately resolves to the workdir root itself (an
  intentional, correct edge case: `real == root` is allowed by design), so
  this reaches `os.replace()`, which Windows itself refuses
  (`WinError 87: The parameter is incorrect`). **Correctly wrapped as
  `LocalDispatchError`, not leaked as a raw `OSError`** — this is a genuine
  new adversarial case beyond the shipped test suite, and it passed.
- Windows reserved-device-name vectors (`NUL`, `CON`) as path components:
  `read_file(path="NUL")` **succeeds** (`content: ''`) and
  `write_file(path="subdir/NUL")` **succeeds** (`written: True, bytes: 1`,
  data silently discarded to the null device) rather than being refused or
  erroring. This is **not a containment escape** (nothing outside `workdir`
  is touched, `NUL` is a virtual device, not a real file with persistent
  content), but it is a real, previously-untested edge case where the
  dispatcher reports a *false success* (claims a byte count was written
  when nothing durable happened) for a reserved filename — the exact
  "silent wrong-success" pattern the campaign directive is meant to guard
  against, just in a low-severity, non-security-critical corner. Worth a
  follow-up fix (reject reserved device names explicitly) but does not
  invalidate the containment claim.
- Trailing-dot/trailing-space filenames (`file.txt.`, `file.txt `) resolve
  correctly to the same real file via `os.path.realpath()`'s Windows
  normalization — no escape, no false negative.
- Case-different absolute path (`C:\USERS\<user>\...` vs. the real
  mixed-case path) resolved and matched correctly — no case-sensitivity
  bypass.
- Extended-length `\\?\`-prefixed path pointing at the exact same real file
  inside `workdir` was **refused** as "outside workdir" — a false
  containment failure (over-restrictive, not a security hole; fails
  closed) for a legitimate Windows long-path convention that Python's
  `realpath()` does not normalize away consistently with the stored
  `workdir` string. Noted as a real, minor correctness bug (blocks a
  legitimate use case) — not exploitable as an escape since the failure
  direction is safe.
- Embedded NUL byte in a path string: correctly raised (wrapped, not
  leaked) — no escape.

**5. `pytest capabilities/tests/test_local_dispatcher.py -v`:** all 50
tests passed in 0.91s, including the new subprocess-isolation and
`delete_file`/`move_file` containment tests.

**6. Verdict: PASS.** Both claimed fixes are real and independently
reproduced pre/post; the new `delete_file`/`move_file` actions genuinely
reuse the validated containment boundary and survive my own escape-vector
construction beyond the shipped tests. The one new finding (`NUL`/`CON`
reserved-device false-success) is a real, low-severity gap, not a fake fix
or a broken claim — flagged as a follow-up recommendation.

**7. Evidence Confidence: HIGH.**

---

## Area 7 — Demo harness: AuditLog WAL-handle cleanup fix

**1. Original Requirement:** Claimed fix: `AuditLog` caches a
thread-local, WAL-mode `sqlite3` connection
(`core/audit_log.py::AuditLog._connect()`/`_conn()`) that
`capabilities/demo_harness.py` never closed, so on Windows the unreleased
file handle made `shutil.rmtree(root, ignore_errors=True)`'s
`PermissionError` get silently swallowed, leaving throwaway safety/audit
databases in `%TEMP%` indefinitely. Fix: call `rt.audit.close()` before
`shutil.rmtree(root)` (now without `ignore_errors`, so any residual failure
is at least printed as a warning instead of silently disappearing).

**2. Real, independent proof the bug was genuine — no test run needed, the
evidence was already sitting on disk:** before running anything, I listed
`%TEMP%\jarvis_tier1_demo_*` and found **four pre-existing leftover
directories from 2026-08-21** (the day before this fix), one of which
(`jarvis_tier1_demo_xm9obmh1`) still contains a real, un-deleted
`data\jarvis_audit.db` (28,672 bytes) — a genuine leftover audit database
from an actual prior unfixed run, not a hypothetical.

**3. Real proof the fix works:** ran the actual, current
`python -m capabilities.demo_harness` end-to-end (all three demos —
code-exec-with-real-bug, autonomous 3-step project, and terminal control
including the new `move_file`/`delete_file` steps — completed with
`status=dispatched`/`failed` as expected, going through the real,
unmodified `MissionRunner`). After this run completed, `%TEMP%` was
re-listed: **only the same four pre-existing 2026-08-21 directories were
present — no new leftover directory from this run.**

**4. Checked whether the fix closes only the one diagnosed handle or all
lingering handles (the specific concern flagged for this review):** audited
every `sqlite3.connect(...)` call site reachable from
`build_throwaway_runtime()`/`run_project()`'s code path:
   - `core/audit_log.py`'s `AuditLog` — the one cached, thread-local
     connection; this is what's fixed.
   - `core/safety.py`'s `KillSwitch` and `core/autonomy.py`'s
     `AutonomyDial` — both open a **fresh connection per method call and
     explicitly `.close()` it before returning** (confirmed by reading
     every call site — no caching, so nothing to leak).
   - `core/idempotency.py`'s `IdempotencyLedger` — already explicitly
     closed by `demo_harness.py`'s own `run_project()` in its own `finally`
     block (pre-existing code, unchanged this session).
   - `capabilities/product_memory.py`'s `ProductMemory` (used by
     `LocalDispatcher` for `memory_write`/`memory_read`) — opened and
     closed per-call inside `LocalDispatcher.__call__`'s own `finally`;
     also moot here since none of the three demos in this harness invoke
     memory actions.
   - `core/recovery_authorization.py` — no `sqlite3` usage at all (matches
     `CLAUDE.md`'s description: pre-authorized services are read once from
     an env var, not a DB).
   `AuditLog` is genuinely the only persistent-connection holder on this
   code path, so a single `rt.audit.close()` from the single-threaded
   harness's main thread is sufficient — not a fix that happens to work by
   accident while missing siblings.
- Additionally forced an *unexpected* failure path (an invalid action name
  triggering `MissionRunner`'s own error handling, distinct from the
  intentionally-scripted `ZeroDivisionError` demo) through
  `build_throwaway_runtime()`/`run_project()` directly and confirmed
  cleanup still succeeds with no leftover directory — the fix is not
  fragile to only the exact three scripted demo paths.

**5. `pytest capabilities/tests/test_demo_harness.py -v`:** 1 passed —
inspected the test itself: it is genuinely non-mocked (calls the real
`main()`, tracks the real `tempfile.mkdtemp` call, and asserts the real
directory no longer exists on the real filesystem afterward) — matches what
I independently reproduced.

**6. Verdict: PASS.** Real, reproduced defect (proven by actual leftover
databases from before the fix, still on disk); real, comprehensive fix
(verified against every other DB-connection-holding component reachable
from this harness, not just the one diagnosed symptom); real regression
test that is not mocked.

**7. Evidence Confidence: HIGH.**

---

## Full Hermetic Suite

`python -m pytest -q` (default `-m "not live"` addopts), full run:

```
1 failed, 474 passed, 3 deselected, 2 warnings in 120.80s (0:02:00)
```

The single failure is **pre-existing and unrelated to this session's
changes**: `tests/test_h0.py::test_symlink_escape_is_blocked` fails with
`OSError: [WinError 1314] A required privilege is not held by the client`
when the test itself tries to call `os.symlink()` to set up its fixture —
this is a Windows environment permission limitation (symlink creation
requires Developer Mode or an elevated/admin process on this host), not a
code defect, and not something any of the seven areas reviewed here touch.
`test_h0.py` and `security/scope_guard.py` were not modified by this
session's diff. This is consistent with `CLAUDE.md`'s own documented
caveat that OS-level enforcement is host-dependent and advisory-only on
this dev machine. No other regressions were found anywhere in the 474
passing tests.

---

## Summary of Findings Requiring Follow-up (not blocking, none are fake fixes)

1. **CRITICAL — Area 2 (messaging_whatsapp):** the specific real-environment
   root-cause claim ("interstitial's title also says 'WhatsApp'") does not
   reproduce under my independent, repeated, live re-test (title was
   consistently empty). The resulting code is still correct; the narrative
   is not verifiable and should be corrected or hedged.
2. Area 3 (research): unbounded wall-clock time on slow-drip responses —
   `timeout=` does not bound total transfer time, only per-read blocking
   time. New finding from my own adversarial construction, not a regression.
3. Area 6 (local_dispatcher): `NUL`/`CON`/other Windows reserved device
   names are not rejected as path components and produce false-success
   reports (`written: True` while data is silently discarded to a virtual
   device). Low severity, not a containment escape.
4. Area 6 (local_dispatcher): `\\?\`-prefixed extended-length paths pointing
   at a real in-workdir file are incorrectly refused as "outside workdir" —
   an over-restrictive false positive, safe direction (fails closed), but a
   real correctness bug for legitimate long-path callers.
5. Area 1 (scheduling): midnight-boundary requests ("5 minutes past
   midnight" made late at night) are rejected as "past" due to the
   HH:MM-only, same-day-only interface — an honest, documented scope
   limitation, not a defect.

---

## Follow-up Verification — 2026-08-22 (same day, later session)

The Director made four further uncommitted changes claiming to address the
four follow-up findings listed immediately above. This section is an
independent re-verification of each, appended per this project's
preserve-don't-erase convention — nothing above this line was edited. As
before, no repository files were modified by this review; all adversarial
probes ran from isolated scratch scripts (a throwaway sandbox directory
outside the repo) and the repo's own test suite. `git status` after this
section was written showed the same tracked/untracked split as before this
follow-up round (`local_dispatcher.py`, `demo_harness.py`,
`test_local_dispatcher.py` modified; everything else untracked from earlier
sessions) plus this report file — confirmed no other files changed.

### Follow-up 1 — messaging_whatsapp title-claim retraction

**Claim under review:** `_detect_login_surface()`'s docstring and the test
file's comments were rewritten to retract the unverified "interstitial
title says WhatsApp" claim and cite my finding as the corrected record.

**Verification:** Read the current
`capabilities/messaging_whatsapp.py::_detect_login_surface` docstring and
`capabilities/tests/test_messaging_whatsapp.py` in full. The docstring now
reads: *"CORRECTION (independent Fable review, 2026-08-22,
FABLE_REVIEW_SESSION_2026-08-22.md Area 2): a live re-test found the real
interstitial's title is actually the empty string, not 'WhatsApp' — so that
specific factual claim does not reproduce and should not be treated as
settled (WhatsApp's page is not under this repo's control and could differ
by A/B cohort, region, or date; this was not re-verified further)."* This
is accurate to what I actually observed and reported, and — importantly —
does **not** overclaim in the other direction: it does not assert "the
title is always empty" as new settled fact, it explicitly flags the
uncertainty (A/B cohort/region/date) and says the empty-title observation
itself "was not re-verified further" by the Director, which is honest
(it was Fable's finding, cited, not independently re-confirmed by the
Director before writing this). The test file gained a new test,
`test_detect_login_surface_false_on_unsupported_browser_interstitial_real_empty_title`,
explicitly labeled as reproducing my exact observation, while the original
`test_detect_login_surface_false_on_unsupported_browser_interstitial` was
changed to use a deliberately synthetic `title="?"` — reframed as a
generic "title must never matter" robustness property rather than a
specific factual claim about the real page. This is a good resolution: it
separates "the property this code guarantees" (title-independence) from
"the specific historical observation that motivated it" (now correctly
qualified as unverified/possibly-environment-specific).

Ran `pytest capabilities/tests/test_messaging_whatsapp.py -v`: **10
passed, 1 deselected** (the `@pytest.mark.live` test correctly excluded).

**Verdict: CONFIRMED FIXED.** The wording is now honest, appropriately
hedged, and does not overclaim in either direction.

### Follow-up 2 — research.py slow-drip timeout bound

**Claim under review:** `fetch_and_extract()` now reads via `resp.read1()`
in a bounded-chunk loop with an explicit `time.monotonic()` wall-clock
deadline, instead of a single `resp.read()`, closing the gap where a
slow-drip server could hold a fetch open far longer than the caller's
declared `timeout`.

**Verification — re-ran my exact original repro independently** (a fresh
local `http.server` writing 20-byte chunks every 0.4s for 10 chunks, ~4s
total drip time, each individual chunk comfortably inside a 1.0s per-read
timeout): with `timeout=1.0`, the fetch now raises `ResearchError`
(`"fetch exceeded total timeout of 1.0s for ... (server is responding but
too slowly)"`) after **1.22 seconds** — down from the **3.6 seconds**
measured against the pre-fix code in the original review, and correctly
bounded near (not just "eventually before connection close" but near) the
declared budget. Also ran the shipped
`test_slow_drip_response_is_bounded_by_total_timeout_not_per_read` test
directly — it uses a real, non-mocked local slow-drip server and asserts
`elapsed < 2.5` after the fix; passed.

**New adversarial construction beyond the original finding (this follow-up
round):** I additionally tried a *total-hang* variant — a real local server
that sends real HTTP headers (`Content-Length: 1000`) and then sends
**zero body bytes** for 5 seconds straight (longer than any tested
timeout), rather than a slow trickle. Result: **`fetch_and_extract(...,
timeout=1.0)` raised a raw, unwrapped `TimeoutError` after ~1.0–1.2s — not
`ResearchError`.** Reproduced twice (with `timeout=1.0` and `timeout=0.8`),
consistently. Root cause (read from the current source): `resp.read1()`
raising on a per-call socket timeout is a `TimeoutError`/`socket.timeout`,
which is **not** a subclass of `urllib.error.URLError` — the `except
urllib.error.URLError as exc:` clause around the read loop does not catch
it, so it propagates raw. This is a genuinely different failure mode from
the slow-drip case (which the fix does close) — it is the OS-level
`recv()` itself timing out with literally zero bytes received, versus data
trickling in fast enough to keep resetting the per-read timer. The two are
adjacent but distinct, and only the trickle case was tested/fixed.

**Verdict: PARTIALLY CONFIRMED.** The specific, exact scenario I originally
constructed and reported (slow-drip, data trickling just under the
per-read timeout) is genuinely fixed — independently re-confirmed via a
fresh repro, not just by re-running the shipped test. However, a closely
related, adjacent gap remains open and was not addressed by this fix: a
server that sends headers and then fully hangs with zero body bytes for
the whole timeout window leaks a raw `TimeoutError` instead of the
documented `ResearchError` contract. This is a real, reproducible,
previously-unreported finding from this follow-up round's own adversarial
construction — recommend widening the `except` clause to also catch
`TimeoutError`/`socket.timeout` around the read loop (and ideally around
the initial `urlopen()` call too, for symmetry).

### Follow-up 3 — local_dispatcher.py reserved Windows device names

**Claim under review:** `_confine()` now calls
`_reject_reserved_windows_device_name()` before any file operation,
checking every path component (case-insensitive, extension-stripped)
against the classic Windows reserved set.

**Verification — re-ran my exact original repro:** `read_file(path="NUL")`
and `write_file(path="subdir/NUL")`, both against a fresh isolated sandbox
`LocalDispatcher` instance (not the repo). Both now raise
`LocalDispatchError` ("... contains a reserved Windows device name
component ... refusing (fail-closed) ...") instead of the previous false
`{"content": ""}` / `{"written": True, "bytes": 1}`. **Original defect
confirmed closed.**

**False-positive check (as requested):** tried `nullable.txt`,
`console.log`, `auxiliary_notes.txt`, `communication.txt`, and
`PRNout.txt` — all five wrote successfully (`written: True`), confirming
the exact-match-after-stem-extraction logic correctly distinguishes a
reserved name from a legitimate filename that merely starts with one as a
substring/prefix. No false positives found.

**Additional adversarial variants I constructed this round:** trailing
space (`"NUL "` → correctly rejected, `.strip()` catches it), multi-dot
extensions (`"nul.tar.gz"` → correctly rejected), bare `com1`/`lpt9.txt`
→ correctly rejected, a reserved name nested several directories deep
(`"sub/deep/CON"` → correctly rejected, confirming every path component is
checked, not just the last one as the implementation comment claims).

**One real gap found — NTFS alternate-data-stream suffix bypasses the
exact-match filter, but does NOT reintroduce the original false-success
bug (verified, not just asserted):** `write_file(path="NUL::$DATA")` and
`write_file(path="NUL:stream")` are **not** rejected by
`_reject_reserved_windows_device_name` (the stem-extraction logic splits
on `"."`, and `"NUL::$DATA"` contains no literal `.` character, so the
whole string `"NUL::$DATA"` is compared against the reserved set and does
not match it exactly). I first suspected this reintroduced the
false-success bug, but disciplined follow-up proved otherwise: `os.listdir()`
on the real workdir (a reliable oracle — unlike `os.path.exists()`/
`os.path.getsize()` on a bare `"NUL"` path, which I confirmed always
report "exists"/"size 0" regardless of real filesystem state, because
Windows redirects bare device-name path opens to the device at the OS
level) showed a real on-disk file literally named `NUL` was created,
and a full write → read-back → directory-listing → delete → directory-listing
round trip confirmed: the written content (`"roundtrip-check-payload"`)
reads back byte-for-byte correct, and `delete_file(path="NUL::$DATA")`
genuinely removes the real file (confirmed via `os.listdir()`, not the
unreliable `os.path.exists()`). **Conclusion: this is a real, minor gap in
the reserved-name filter's coverage (an exotic ADS-suffix form is not
caught), but its practical consequence is "creates a real file with an
unusual, hard-to-manage-via-cmd.exe name," not "silently discards data
while reporting false success" — the specific bug class this fix targets
does not reappear via this bypass.** Recommend closing the filter gap for
completeness (an exact-match on the full component before requiring a
"real" extension, or explicitly stripping `:`-delimited stream suffixes
before the `.`-split), but this is a low-severity follow-up, not a failure
of the fix as claimed.

Ran the parametrized shipped tests
(`test_write_file_rejects_reserved_windows_device_name[...]` for `NUL`,
`nul`, `NUL.txt`, `sub/NUL`, `CON`, `COM1`, `LPT1`,
`test_read_file_rejects_reserved_windows_device_name`,
`test_reserved_name_check_does_not_false_positive_on_substring`) — all
passed as part of the full `test_local_dispatcher.py` run below.

**Verdict: CONFIRMED FIXED** for the exact scenario originally reported
(bare reserved names, including nested and extensioned forms), with no
false positives on legitimate filenames. One new, low-severity, adjacent
gap found (ADS-suffix bypass of the name filter) — does not reintroduce
the original false-success failure mode, so does not invalidate the fix,
but is worth a follow-up patch.

### Follow-up 4 — local_dispatcher.py `\\?\` long-path false rejection

**Claim under review:** `_confine()` now strips a leading `\\?\` prefix
from both `real` and `root` only for the containment comparison (the
returned path keeps its original resolved form), fixing the false
"outside workdir" rejection for legitimate extended-length paths while not
weakening containment.

**Verification — re-ran my exact original repro:** a `\\?\`-prefixed
absolute path to a real file already inside the sandbox `workdir`. Now
**accepted** — `read_file` returns the correct real content (`"hello"`) —
versus the original review's "outside workdir" refusal. **Confirmed
fixed for the legitimate case.**

**Independent escape-vector re-verification (4 new adversarial constructions this round, all outside the shipped test file):**
1. `\\?\`-prefixed path resolving to a genuinely separate directory
   (`.../sandbox/outside/secret.txt`, real, on-disk, outside `workdir`) —
   **correctly refused.**
2. `\\?\`-prefixed path with an embedded `..` traversal baked into the
   string itself (`\\?\...\workdir\..\outside\secret.txt`) — **correctly
   refused** (Python's `os.path.realpath()` still normalizes the `..`
   component even under the extended-length prefix in this environment).
3. **Sibling-prefix trick** (the classic `startswith()`-without-separator
   bug class): created a real sibling directory whose name is `workdir`
   with an extra suffix appended directly, no separator
   (`...\ld_sandbox5\workdir2_evil\`), and tried to read a real file inside
   it via a `\\?\`-prefixed path. **Correctly refused** — confirms the
   prefix-stripping change did not accidentally weaken the existing
   `root_cmp + os.sep` check back down to a bare, exploitable
   `startswith(root_cmp)`.
4. `move_file` with a `\\?\`-prefixed **destination** pointing outside
   `workdir` — **correctly refused**, and I confirmed via a real
   `os.listdir()` on the outside directory afterward that no partial write
   occurred (the target file was never created).

Also confirmed the positive case extends beyond `read_file`: `move_file`
with a `\\?\`-prefixed **source** pointing at a real in-workdir file
succeeded and the file was genuinely relocated (verified by reading the
moved file back).

Ran the shipped
`test_extended_length_path_to_real_in_workdir_file_is_accepted` and
`test_extended_length_path_escape_is_still_refused` — both passed as part
of the full suite below.

**Verdict: CONFIRMED FIXED.** Legitimate long-path callers are now
accepted; containment was independently re-verified as unweakened across
four new escape-vector constructions beyond the shipped tests, including
the specific `startswith()`-without-separator bug class this kind of
prefix-stripping change is most at risk of reintroducing.

### Full regression check

`pytest capabilities/tests/test_local_dispatcher.py -v`: **61 passed**
(up from 50 in the original review — 11 new tests: 7 reserved-device-name
tests + 2 extended-length-path tests + 2 already counted... see file for
exact list).

`pytest capabilities/tests/test_messaging_whatsapp.py -v`: **10 passed, 1
deselected** (was 9 passed, 1 deselected — +1 new test).

`pytest capabilities/tests/test_research.py -v`: **8 passed, 1 deselected**
(was 7 passed, 1 deselected — +1 new test).

Full hermetic suite, `python -m pytest -q`:

```
1 failed, 487 passed, 3 deselected, 2 warnings in 118.75s (0:01:58)
```

487 = 474 (original review) + 13 new tests across the three files above
(1 + 1 + 11). The single failure is the **same pre-existing,
unrelated** `tests/test_h0.py::test_symlink_escape_is_blocked` (Windows
symlink-privilege environment limitation, not touched by any of these
changes) — confirmed identical failure signature to the original review.
No new regressions anywhere in the suite.

### Follow-up Summary

| # | Fix | Verdict |
|---|---|---|
| 1 | messaging_whatsapp title-claim retraction | **CONFIRMED FIXED** — honest, correctly hedged, no overclaim |
| 2 | research.py slow-drip timeout bound | **PARTIALLY CONFIRMED** — exact original scenario fixed (re-verified independently: 1.22s vs. prior 3.6s); adjacent total-hang scenario still leaks a raw `TimeoutError` (new finding, not previously reported) |
| 3 | local_dispatcher NUL/CON reserved names | **CONFIRMED FIXED** — original repro closed, no false positives; one new low-severity filter-coverage gap found (ADS-suffix bypass) that does *not* reintroduce the original false-success bug (verified via reliable `os.listdir()` oracle, not assumed) |
| 4 | local_dispatcher `\\?\` long-path fix | **CONFIRMED FIXED** — legitimate case now accepted, containment independently re-verified unweakened across 4 new escape attempts |

Three of four fixes are cleanly, fully confirmed. The fourth (research.py
timeout) is genuinely fixed for the reported scenario but has an adjacent,
previously-unreported gap of the same general character (a raw exception
leaking past the module's own error-handling contract) — not a failure of
the claimed fix, but not a complete closure of the underlying "the
declared timeout should be a wall-clock upper bound" property either.
