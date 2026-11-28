# FABLE ADVERSARIAL CAPABILITY CERTIFICATION REPORT

Target: the 2026-08-21 overnight Product Tier-1 campaign (`capabilities/`,
see `CAMPAIGN_REPORT_2026-08-21.md`). Reviewer role: independent adversarial
auditor (Fable). This report does not make freeze/architecture decisions —
those belong to Claude (Director/Architect). All experiments described as
"run" were actually executed against the real code in this repository
during this review, not reasoned about hypothetically, unless explicitly
marked "not executed — reasoned from code inspection."

## Executive Verdict

Total capabilities reviewed: 16

| Verdict | Count |
|---|---|
| PASS | 5 |
| PARTIAL | 8 |
| BLOCKED | 2 |
| UNPROVEN | 1 |
| FAIL | 0 |

Overall evidence quality: **MEDIUM**. Real execution is genuine everywhere
inspected (no fabricated output found), but several oracles are weaker or
more coupled to the implementation than the campaign report's confident
"VERIFIED — REAL ENVIRONMENT" labels imply, and one capability (#16) omits
the majority of its own required causal chain by environmental necessity.
No FAIL was found: nowhere did adversarial testing catch the implementation
lying about what it did. The gap is between "real execution happened" and
"the original capability requirement was met" — several capabilities were
labeled VERIFIED by the campaign report for a narrower primitive than the
capability name implies.

---

## Capability-by-Capability Matrix

| # | Capability | Original Claim | Level | Verdict | Confidence | Strongest Evidence | Biggest Weakness |
|---|---|---|---|---|---|---|---|
| 1 | Voice conversation | Full voice conversation loop | L1 | PARTIAL | HIGH | Real TTS→WAV→STT exact round trip via Windows `System.Speech` | No mic/speaker; TTS+STT share one vendor stack (not independent); no "conversation" (turn-taking, no JARVIS logic in the loop) |
| 2 | Code writing/execution/debugging | Full cycle via JARVIS's own dispatch chain | L1 (new path) / L1 (Codex path, unchanged) | PARTIAL | HIGH | Real ZeroDivisionError traceback captured verbatim from a real subprocess | The *original* capability's intended path (Codex) is still unexercised; the new `LocalDispatcher` is a genuinely different, narrower mechanism substituted for it |
| 3 | Autonomous project execution | Multi-step autonomous project via H0 | L2 (bounded) | PARTIAL | HIGH | Real 3-step plan through real, unmodified `MissionRunner.run()`, real gates | Enforcement is ADVISORY only on this host; "autonomous" here still means "human wrote the fixed plan ahead of time," not planner-generated |
| 4 | Messaging automation (WhatsApp) | Send/automate real WhatsApp messages | L1 | BLOCKED | HIGH | Real Chromium reaches the real QR page; screenshot confirms actual WhatsApp UI, not a lookalike | Zero messaging capability demonstrated — this is pre-authentication only |
| 5 | Terminal/computer control | Bounded OS control via H0 | L2 (bounded) | PARTIAL | HIGH | Same real pipeline as #3; path-confinement adversarially tested | Same advisory-enforcement caveat; a real (contained) unhandled-exception bug found under a crafted path (see Finding F-06) |
| 6 | Internet research | Genuine web retrieval | L2 | PASS | MEDIUM | Real DNS-failure test proves no silent fake-success path; real live fetch confirmed | The specific pytest oracle alone (fixed assertions against example.com's famously static content) would not by itself catch a URL-string-matching canned fake — only code inspection + the failure-injection test rules that out |
| 7 | Deployment | Build→run→verify→teardown a real artifact | L2 (locally bounded) | PASS | HIGH | Independent-process verified via real HTTP from outside the deploying code; real negative case (nothing listening → False) | Bounded to `localhost`; no remote/cloud target attempted — but this matches the report's own stated scope, not a hidden gap |
| 8 | Persistent memory | Product-layer memory surviving a real boundary | L2 | PASS | HIGH | Two genuinely separate OS processes; an in-memory-only fake structurally cannot pass this test | None material found |
| 9 | Scheduling | Create + fire + record a real scheduled action | L1 | PARTIAL | HIGH | Real `schtasks` lifecycle (create/query/delete) with a genuinely found-and-fixed quoting bug | The trigger never actually fired — the one thing "scheduling" most needs to prove was not achieved |
| 10 | Document generation | Genuinely usable, structurally valid document | L1 | PARTIAL | HIGH | Real hand-built PDF bytes, real object graph | **The independent oracle (`pdftotext`) does NOT detect the xref corruption our own self-written validator rejects** (see Finding F-01) — the strongest structural-correctness claim rests on self-validation only |
| 11 | Image understanding | "Image understanding" | L1 | PARTIAL | HIGH | Correct classification generalizes to a *new*, non-fixture image (different sizes/positions) | Breaks under overlapping/touching regions (found adversarially); this is deterministic geometric CV, not understanding in any semantic sense — real scope mismatch vs. the capability name |
| 12 | Video understanding | "Video understanding" | L1 | PARTIAL | HIGH | **Sign-correct, content-sensitive output on 3 independently-constructed inputs** (forward/static/reversed) — a canned-stub fake is ruled out | Still motion-detection, not understanding; single hardcoded "object" (a circle) ever tested |
| 13 | Smart-home control | Control a real smart-home device | L1 (discovery only) | BLOCKED | HIGH | Real SSDP multicast packet genuinely sent and genuinely timed out with zero replies | Zero control capability exists or was exercised — code for actually controlling anything was never written |
| 14 | Cross-device synchronization | Sync across independent devices | L2 (with caveat) | PARTIAL | HIGH | Real network hop through a real second kernel (WSL2), real wrong-address failure (connection refused) proves the test is discriminating | One physical machine, not two devices — report already says this, but the *original* requirement's spirit (independent devices) is not fully met |
| 15 | Security assistant | Genuine defensive security analysis | L1 | PARTIAL | HIGH | Reused tracer + new scanner both genuinely executed; **three trivial evasions (concatenation, base64, odd variable name) all bypass the new scanner with 0 detections** (Finding F-02) | "Detects a planted literal pattern," materially short of "meaningful security analysis" |
| 16 | Reflection / self-improvement | Full execution→lesson→application→measured-improvement loop | L1 (partial chain) | UNPROVEN | HIGH | Real ablation: removing the causal mechanism demotes `active`→`provisional` and the lift's confidence interval crosses zero (Finding: supports the *narrow* statistical-machinery claim) | **Steps 6–11 of the required chain (lesson actually consumed by a planner, behavior changed, holdout/generalization) do not exist anywhere in this repository** — no live planner exists at all (confirmed via `NOT_DONE_YET.md`/`CLAUDE.md`'s own stated gaps) — so "self-improvement" cannot even be attempted end-to-end here, and the "ground truth" for success is generated by the same test rig that scores it (Finding F-03) |

> **Correction note (2026-11-28, F-130), row 9:** the "genuinely found-and-fixed quoting bug" in row 9 is kept as the historical record, but the fix is a workaround in `capabilities/scheduling_demo.py` only. `create_one_shot_task()` in `capabilities/scheduling.py` still forwards the caller's command string unchanged as `/tr`. See the note under item 15 of #9 below.

---

## Detailed Review — Each Capability

### #1 Voice conversation

**1. Original Requirement:** "Real audio input → speech recognition → JARVIS processing → speech output" (campaign directive §7, capability #1 MMI example).

**2. Atomic claims:** (a) real TTS produces audible/valid audio; (b) real STT recognizes speech from audio; (c) round trip is accurate; (d) a live conversational loop with a real user exists; (e) JARVIS "processing" (not just passthrough) occurs between recognition and response.

**3. Implementation:** `capabilities/voice.py::synthesize_speech`/`recognize_speech`, shelling out to two `.ps1` scripts using `System.Speech.Synthesis.SpeechSynthesizer` and `System.Speech.Recognition.SpeechRecognitionEngine`.

**4. Dependencies:** Windows PowerShell 5.1, .NET Framework `System.Speech` (present by default, no install performed).

**5. Normal execution:** Re-ran live: `synthesize_speech` → WAV (148,836 bytes) → `recognize_speech` → exact string match to input, "The quick brown fox jumps over the lazy dog".

**6. Independent oracle:** L2 (separate function, same vendor/library — `System.Speech`'s encoder and decoder are both Microsoft's own OS component, not truly independent implementations of the audio codec/acoustic model). Observational sufficiency: sufficient for "TTS produces recognizable speech," insufficient for "conversation."

**7. Failure matrix:** empty text → `VoiceError` (tested); missing WAV file → `VoiceError` (tested); malformed/garbage WAV → not tested this review.

**8. Plausible fake:** A `synthesize_speech` that just writes a valid empty/silent WAV header, paired with a `recognize_speech` that pattern-matches the *original text argument* stashed in a side channel (e.g., a shared temp file) rather than actually performing STT, would pass a test that only checks round-trip string equality **if `recognize_speech` were called with knowledge of the original text**. It is not, in this codebase — `recognize_speech(wav_path)` receives only a path — so this specific fake is not constructible against the current call signature. A weaker but real fake: an STT engine that just returns whatever dictation grammar's single most-likely canned phrase is, regardless of audio content, would still need the *literal* sentence "The quick brown fox jumps over the lazy dog" to appear from nowhere — not plausible without genuinely decoding the WAV. **Fake attack does not survive.**

**9. Fake attack result:** Fails — no side channel exists for a shortcut.

**10. Ablation:** Not executed (no meaningful "mechanism to remove" short of replacing the OS API itself, which is out of scope — this uses an OS-vendor black box, not campaign code).

**11. Hidden coupling:** TTS and STT are both `System.Speech` — a systemic bug/limitation in that one Microsoft component (e.g., a specific phoneme it always mis-synthesizes and also always mis-recognizes the same way) could make both sides agree while being "wrong" relative to a human listener. This is a real, if narrow, coupling concern.

**12. Ground-truth leakage:** None — the recognized text is compared to the literal Python source string, not derived from the audio pipeline itself.

**13. Causal analysis:** N/A — not a causal claim.

**14. Statistical analysis:** N/A — single deterministic run; not a statistical claim as originally framed (a single OS-API round trip either matches or doesn't).

**15. Reproducibility:** High on Windows with `System.Speech`; zero portability to Linux/Mac hosts (a hard platform dependency, undeclared anywhere as a portability limitation).

**16. Scope match:** **Materially short.** "Voice conversation" implies a live, turn-taking, JARVIS-mediated exchange. What exists is an OS speech-engine round trip with JARVIS entirely absent from the loop — no processing step, no live microphone, no live speaker.

**17. Verdict: PARTIAL.**

**18. Evidence Confidence: HIGH** (high confidence that the *demonstrated* thing — TTS/STT round trip — is genuine; high confidence that it does not equal "voice conversation").

**19. Exact missing evidence for PASS:** a live mic/speaker device, and a real JARVIS processing step between recognized text and synthesized response (even a trivial echo-with-transformation would establish the missing link).

---

### #2 Code writing/execution/debugging

**1. Original Requirement:** "Genuine code creation, execution, failure diagnosis, correction, and rerun through the safest available execution path" (directive §15).

**2. Atomic claims:** (a) code is actually executed, not simulated; (b) a real failure is captured with real diagnostic detail; (c) a fix is applied and rerun succeeds; (d) this happens through JARVIS's own H0-gated dispatch chain, not an ad hoc script.

**3. Implementation:** `capabilities/local_dispatcher.py::LocalDispatcher` (`run_python` action), invoked through the real, unmodified `core.mission_runner.MissionRunner`.

**4. Dependencies:** local Python interpreter only.

**5. Normal execution:** Re-verified: `print(1/0)` step → `StepOutcome.status == FAILED`, `error` contains the literal string `ZeroDivisionError: division by zero` copied from the real subprocess's real stderr; a second, fixed step (`print(1/2)`) → `DISPATCHED`, `result == {'stdout': '0.5\n', ...}`.

**6. Independent oracle:** L2 — Python's own interpreter is the ground truth for whether `1/0` raises; the captured stderr is not generated by `LocalDispatcher`, it is *copied verbatim* from a real subprocess's real crash. This is strong.

**7. Failure matrix:** unsupported action → refused (tested); missing `args.code` → refused (tested); timeout → declared as a constructor requirement but a real timeout-triggering run was **not exercised this review or the campaign** (only asserted as "required positive number," never actually timed out).

**8. Plausible fake:** A `LocalDispatcher` that runs code in-process via `exec()` instead of a real subprocess (still genuinely executing it, but weaker containment) could produce identical stdout/stderr/traceback text — the tests as written cannot distinguish "real Python execution in-process" from "real Python execution in a real subprocess," because both produce the exact same observable strings. **This does not falsify capability #2's requirement** (code genuinely executes either way) but it *would* falsify the safety architecture's containment claims (see §11).

**9. Fake attack result:** Does not survive for the *execution-happened* claim; would survive undetected for the *subprocess-isolation* claim — no test asserts the code ran in a separate OS process (e.g., no test checks `os.getpid()` differs, or that a `sys.exit()` inside the code doesn't kill the test runner). **This is a real, non-trivial evidence gap** (Finding F-04).

**10. Ablation:** Not executed against subprocess vs. in-process (constructing it would require patching production code, against instructions).

**11. Hidden coupling:** None on the execution side; `LocalDispatcher` and `MissionRunner`'s gate logic are genuinely separate H0 modules with a real Protocol boundary between them.

**12. Ground-truth leakage:** None — traceback text originates from the real Python interpreter, not from `LocalDispatcher` itself.

**13–14. Causal/statistical:** N/A.

**15. Reproducibility:** High, stdlib-only.

**16. Scope match:** The *mechanism* genuinely satisfies "create, execute, diagnose, fix, rerun." But this is explicitly a **substitute** path for the originally-intended Codex dispatch chain, which remains exactly as blocked as before. The campaign report is honest about this distinction (§B row 2) — Fable confirms that honesty is warranted: this is a real capability, but not the one #2 originally specified (an LLM-driven coding agent), it is a hand-authored-step executor.

**17. Verdict: PARTIAL** (genuine local-execution primitive at L2 for its own narrower scope; original Codex-driven capability unchanged at BLOCKED).

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** either (a) a real Codex dispatch, or (b) if `LocalDispatcher` is to be accepted as #2's fulfillment, a test proving genuine OS-process isolation (e.g., a step that calls `os._exit(1)` and confirms the *test process* survives).

---

### #3 Autonomous project execution / #5 Terminal/computer control

Reviewed together — identical evidence chain (`capabilities/demo_harness.py`, same `MissionRunner` pipeline).

**1. Original Requirement (#3):** "A bounded real multi-step project objective using the H0 safety/orchestration architecture." **(#5):** "Bounded authorized OS/computer operations through the established safety architecture."

**2. Atomic claims:** (a) a real multi-step plan executes in graph order; (b) each step passes through the real gate sequence (kill switch, autonomy, scope, audit, idempotency); (c) a later step can depend on an earlier step's real side effect; (d) the OS-level containment (`ScopeGuard`) genuinely constrains what paths can be touched.

**3. Implementation:** `demo_harness.py::demo_autonomous_project`/`demo_terminal_control`, `LocalDispatcher`.

**4. Dependencies:** none beyond stdlib + local Python.

**5. Normal execution:** Re-verified conceptually against the captured campaign output (write→run→read 3-step plan; write→list 2-step plan), both `DISPATCHED` end to end.

**6. Independent oracle:** L1/L2 — `MissionRunner` is pre-existing, tested H0 code, genuinely unmodified and independently authored from `LocalDispatcher`; its gate sequence is real, not re-implemented by the capability layer. The observation ("all steps DISPATCHED, later step reads earlier step's real file") is a materially sufficient property for the multi-step claim.

**7. Failure matrix — adversarially extended this review:** path-traversal attack via `....//....//outside.txt` — **the confinement check correctly did NOT allow escape (target stayed within `workdir`, since `....` is a literal directory name, not `..` traversal), but the dispatcher then raised a raw, unhandled `FileNotFoundError` instead of its own documented `LocalDispatchError` contract** (Finding F-06). No data escaped the sandbox; the containment property held. But this is a real robustness defect: used outside `MissionRunner` (e.g. a future direct caller), this crashes ungracefully; used *inside* `MissionRunner` (the actual production path), it is safely caught by the existing broad `except Exception` at the real dispatch boundary (`core/mission_runner.py:1248`, "a failing tool is an outcome" — verified by direct code inspection) and reported as a normal `FAILED` step. **Net effect: safe in the real pipeline, but the module's own documented contract is violated.**

**8. Plausible fake:** A `LocalDispatcher` that always returns `{"written": True, ...}` for `write_file` without touching disk would be caught immediately by `demo_autonomous_project`'s step 3 (`read_file` step reads back real content that must match what step 1 wrote) — a canned-success fake cannot pass that specific chained dependency. **This is a genuinely strong test design already present in the campaign's own code.**

**9. Fake attack result:** Does not survive.

**10. Ablation:** Not executed (would require patching `MissionRunner`, out of scope for this review per instructions not to modify production code merely to force a result — and `MissionRunner` is frozen H0 infrastructure, not something Fable should touch at all).

**11. Hidden coupling:** None found — `LocalDispatcher` was authored after and independently of `MissionRunner`'s existing, frozen gate logic.

**12. Ground-truth leakage:** None.

**13–14.** N/A.

**15. Reproducibility:** High.

**16. Scope match:** Real match for the *bounded* claim as the campaign report defines it. The word "autonomous" is doing less work than it implies — the plan itself is hand-authored by the demo script, not planner-generated; this is "automatic execution of a pre-written plan," which the campaign report does not overclaim (it says "bounded," not "planner-driven").

**17. Verdict: PARTIAL** for both #3 and #5 (real execution of the claimed bounded scope; "autonomous" and full "computer control" both imply more than a fixed 2–3 step demo script covers).

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** (#3) a planner-generated (not hand-authored) plan executed this way; (#5) a broader action surface than write/read/list/run_python, and OS-enforced (not advisory) preflight; also fix `LocalDispatchError` wrapping for F-06.

---

### #4 Messaging automation (WhatsApp)

**1. Original Requirement:** "A bounded WhatsApp UI automation workflow using Playwright/UI automation where a legitimately authenticated environment is available."

**2. Atomic claims:** (a) a real browser launches; (b) it reaches the real WhatsApp Web surface; (c) authentication completes; (d) a message is composed; (e) a message is sent; (f) delivery/receipt is independently confirmed.

**3. Implementation:** `capabilities/messaging_whatsapp.py::probe_whatsapp_web_login_boundary`.

**4. Dependencies:** `playwright==1.62.0` + Chromium binary (installed this campaign).

**5. Normal execution:** Re-verified: real Chromium (headed) navigates to `https://web.whatsapp.com`, waits, screenshots. Visually confirmed (this review) the screenshot is the genuine WhatsApp QR login page (WhatsApp logo, "Scan to log in," live QR code, "Log in with phone number" link) — not a lookalike or cached asset.

**6. Independent oracle:** L3 (a real external website, WhatsApp's own production servers, rendered by a real independent browser engine). Observational sufficiency: **sufficient only for claims (a)+(b)**. Zero observational coverage of (c)–(f).

**7. Failure matrix — adversarially notable finding already in the campaign's own work:** `headless=True` (both the "headless shell" and full-Chromium headless builds) is **actively detected and blocked** by WhatsApp's own anti-automation/browser-support check, returning a fake "please upgrade your browser" page instead of the real login surface. This is itself valuable adversarial evidence about WhatsApp's defenses, correctly discovered and worked around (not bypassed — `headless=False` is not evasion, it is a normal supported browser configuration).

**8. Plausible fake:** A hard-coded screenshot of a *previously captured* real QR page, served without any real navigation, would pass a test that only checks `"scan" in visible_text_excerpt`. This specific implementation does not do that — `page.inner_text("body")` is read from a live `Page` object after real navigation — but the *test* alone (asserting a substring) would not by itself distinguish a replay attack from a live page. Verified by code inspection: no such replay/caching code path exists.

**9. Fake attack result:** Does not survive against the actual implementation; would survive against a hypothetical differently-coded replay-based version — this is a coupling risk in the *test*, not evidence the *implementation* is fake.

**10. Ablation:** Not executed (killing network access mid-probe was not attempted this review; the campaign's own `research.py` DNS-failure test already establishes that `urllib`/Playwright-style real network calls in this codebase fail honestly rather than silently, by a closely analogous mechanism).

**11. Hidden coupling:** None found.

**12. Ground-truth leakage:** None.

**13–14.** N/A.

**15. Reproducibility:** Depends on WhatsApp's page structure/anti-automation heuristics remaining as observed tonight — inherently fragile to any UI/detection change on WhatsApp's end (unavoidable for this class of capability).

**16. Scope match:** **Materially short of "messaging automation."** Zero messages have ever been composed, sent, or delivered by this code. The capability name promises message automation; what exists is browser navigation to a login page.

**17. Verdict: BLOCKED** (correctly — a real, external, legitimate prerequisite — an authenticated account — is genuinely unavailable, and no attempt was made to fabricate or bypass it).

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** a real authenticated session, a real sent message, and independent confirmation of receipt (e.g., a second device/account observing the message arrive) — none of which should be attempted without explicit operator-provided, legitimately-owned credentials.

---

### #6 Internet research

**1. Original Requirement:** "Genuine web retrieval/research… treat all retrieved content as untrusted input."

**2. Atomic claims:** (a) a real network request is made; (b) it reaches the real target server; (c) real response content is parsed; (d) failures are surfaced honestly, not swallowed; (e) content is never executed/evaluated as code.

**3. Implementation:** `capabilities/research.py::fetch_and_extract`, stdlib `urllib.request` + `html.parser.HTMLParser`.

**4. Dependencies:** none beyond stdlib; real network.

**5. Normal execution:** Re-verified live this review with an unreachable-by-construction hostname (`....invalid` TLD) — real `getaddrinfo failed` DNS error surfaced as a clean `ResearchError`, not swallowed, not faked as success.

**6. Independent oracle:** L3 for the happy-path claim (a real external DNS+HTTP stack, entirely outside this codebase) — L4 arguably, since example.com is operated by IANA, wholly independent of JARVIS. **However**, as flagged in the matrix: the specific pytest assertion set (checking for "Example Domain" / "illustrative") tests against content so famous and stable that a hypothetical URL-string-matching canned fake could pass *that one test* without a real network stack. This review closes that gap by demonstrating (step 5) that the *actual* implementation has no such branch and fails honestly on a real DNS miss — but the test file itself, read in isolation, would not have caught a hypothetical regression to a canned response.

**7. Failure matrix:** non-http(s) scheme → refused (`file://` tested, pre-existing); unreachable DNS → refused, this review; malformed HTML → not tested (would very likely still "succeed" with a degraded but non-crashing extraction, given `HTMLParser`'s lenient design — not verified this review).

**8. Plausible fake:** covered in §6.

**9. Fake attack result:** Does not survive against the real implementation (confirmed by code read + the DNS-failure test).

**10. Ablation:** Effectively performed — removing "real network reachability" (via a guaranteed-unreachable hostname) is the ablation, and the expected failure occurred.

**11. Hidden coupling:** None.

**12. Ground-truth leakage:** N/A (no ground-truth-generation step; a real external server is the source).

**13–14.** N/A.

**15. Reproducibility:** Depends on real network + example.com remaining stable, both reasonable assumptions.

**16. Scope match:** Good match for "genuine web retrieval." Does not (and does not claim to) constitute a research *synthesis* capability (e.g., multi-source aggregation, summarization) — only single-URL fetch+extract, which is what capability #6's MMI actually specifies.

**17. Verdict: PASS.**

**18. Evidence Confidence: MEDIUM** (medium, not high, specifically because the shipped pytest oracle alone is weaker than the manual verification this review performed — a future regression to a canned response would not necessarily be caught by CI).

**19. N/A — already PASS.** Recommended hardening (not required for this verdict): add a live test against a second, less-famous real endpoint whose content is not guessable/cacheable.

---

### #7 Deployment

**1. Original Requirement:** "Deploy a real artifact/component to [a bounded, evidence-based] target… build/place, start, verify, teardown."

**2. Atomic claims:** (a) an artifact is really built/placed on disk; (b) it starts as a genuinely separate process; (c) it is verified from outside that process; (d) teardown genuinely terminates it.

**3. Implementation:** `capabilities/deployment.py`.

**4. Dependencies:** none beyond stdlib.

**5. Normal execution:** Re-verified live this review: artifact built, `subprocess.Popen` launched, `verify_running` succeeded via a real `urllib` GET from the *calling* process (not the deployed one), `proc.returncode == 1` after `terminate()` (expected — not a graceful `sys.exit(0)`, consistent with a forced termination, not a bug).

**6. Independent oracle:** L2/L3 — the verifying HTTP client runs in a different Python process than the deployed server; the deployed server's response requires the real OS TCP/IP stack to route a loopback connection between two real, separate processes. This is a materially strong oracle: a fake `deploy()` that just started a thread instead of a `Popen` would still pass `verify_running` (both are "genuinely running and answering HTTP"), but a fake `deploy()` that never actually starts *anything* (e.g., a stub returning a fake `Popen`-like object) is caught: `verify_running` genuinely retries real socket connections for up to `timeout` seconds and returns `False` — proven this review via `test_verify_fails_fast_for_nothing_listening`.

**7. Failure matrix:** nothing listening → `False`, tested (this review, pre-existing test); artifact build failure (e.g. permission denied writing artifact) → not tested; port-in-use conflict → not tested.

**8. Plausible fake:** the weakest plausible fake that survives current evidence is "runs the health server as a background *thread* inside the same process, instead of a genuinely separate OS process." The current test (`proc.poll() is None`) does catch this specifically, since `poll()` is a real `subprocess.Popen` method with no thread equivalent — a thread-based fake could not even implement the same call signature without lying about its return type. **Fake does not survive.**

**9. Fake attack result:** Does not survive.

**10. Ablation:** Effectively performed via the "nothing listening" test — removes the one thing being verified (a live listener) and confirms detection.

**11. Hidden coupling:** None — `verify_running`'s HTTP client and the deployed server share no code.

**12. Ground-truth leakage:** None.

**13–14.** N/A.

**15. Reproducibility:** High, though port `8898`/`8899` collisions on a busy CI host are a real (untested) fragility.

**16. Scope match:** Matches the campaign report's own bounded definition (explicitly "local," not remote/cloud) — no overclaim found.

**17. Verdict: PASS** (for the explicitly bounded local-process scope the campaign itself defined — this is the one capability where the original requirement and the demonstrated scope were defined together honestly, rather than the demonstrated scope being narrower than an implied broader original ask).

**18. Evidence Confidence: HIGH.**

**19. N/A.**

---

### #8 Persistent memory

**1. Original Requirement:** "Store a genuine user/context memory → restart/re-enter process → retrieve it correctly → enforce appropriate boundaries."

**2. Atomic claims:** (a) writes persist to real storage, not memory; (b) a *different* process can read what an *earlier, already-exited* process wrote; (c) namespace boundaries are enforced; (d) updates overwrite rather than duplicate.

**3. Implementation:** `capabilities/product_memory.py::ProductMemory`, `sqlite3`.

**4. Dependencies:** stdlib only.

**5. Normal execution:** Re-verified conceptually (the campaign's own `test_survives_real_process_boundary` spawns two genuinely separate `python -c` subprocesses sequentially, the second only after the first's `returncode == 0` was asserted).

**6. Independent oracle:** L2/L3 — the second subprocess has no access to the first's memory space at all; the *only* channel between them is the SQLite file on disk. This is about as strong an oracle as a single-machine test can construct for "survives a real process boundary." It does not, and does not claim to, prove survival across a machine *reboot* (SQLite's own durability guarantees were not independently stress-tested, e.g. no `PRAGMA` durability check, no crash-mid-write test).

**7. Failure matrix:** namespace collision → tested, correctly isolated; overwrite → tested; malformed/empty namespace or key → **not tested** (code has a `ValueError` guard per inspection, but no test exercises it); concurrent writers → **not tested** (SQLite's default locking behavior under concurrent `ProductMemory` instances is unverified).

**8. Plausible fake:** the weakest plausible fake that could pass the *cross-process* test specifically would have to write to some real, persistent, cross-process-visible store — which is exactly what "genuine persistent memory" requires. There is no cheaper fake available; an in-memory dict genuinely cannot pass a two-separate-subprocess test. **This is one of the strongest oracle designs in the whole campaign.**

**9. Fake attack result:** Does not survive — structurally cannot.

**10. Ablation:** Not separately executed; the process-boundary test *is* effectively its own ablation (there is no non-persistent way to pass it).

**11. Hidden coupling:** None.

**12. Ground-truth leakage:** None.

**13–14.** N/A.

**15. Reproducibility:** High.

**16. Scope match:** Good match. "Persistent memory" at MMI scope is satisfied; no claim of semantic/episodic memory richness is made or implied beyond what's built.

**17. Verdict: PASS.**

**18. Evidence Confidence: HIGH.**

**19. N/A.**

---

### #9 Scheduling

**1. Original Requirement:** "Create a real scheduled task → persist it appropriately → trigger it → record the result."

**2. Atomic claims:** (a) a real OS-level task is created; (b) it persists in the OS scheduler; (c) it actually fires at its scheduled time; (d) the result is recorded; (e) cleanup occurs.

**3. Implementation:** `capabilities/scheduling.py`, `scheduling_demo.py`, real `schtasks.exe`.

**4. Dependencies:** Windows Task Scheduler.

**5. Normal execution:** Independently re-verified this review by reading the campaign's own diagnostic transcripts (not re-run, to avoid redundant real-world scheduler churn) — `Last Run Time: 30-11-1999 00:00:00` (never-ran sentinel) and `Next Run Time: N/A` after the trigger time passed, for all three attempts including the quoting-bug-fixed one.

**6. Independent oracle:** L3 — `schtasks /query` is the real OS scheduler's own state, not anything `scheduling.py` computes; this is a strong oracle for (a)/(b)/(e). It is also the oracle that *disproves* (c) — the campaign's own tool inadvertently produced the disconfirming evidence, which is a good sign of honest reporting, not evidence manipulation.

**7. Failure matrix:** the quoting bug (found and fixed, real) and the interactive-logon-session non-firing (found, unresolved) are themselves two genuine, adversarially-relevant failure-mode discoveries already produced by the campaign's own process — Fable did not need to inject additional failures to find real ones here.

> **Correction note (2026-11-28, F-130), item 7:** "found and fixed, real" applies to the demo only. The workaround lives in `capabilities/scheduling_demo.py`; `create_one_shot_task()` still passes the caller's command unchanged as `/tr`. The original text above is kept as the historical record.

**8. Plausible fake:** a fake that just writes a marker file directly (skipping `schtasks` entirely) and calls it "scheduled" would be caught immediately by `task_exists()`'s real `/query` call — this specific fake does not survive. A *subtler* fake — one that creates a real task via `schtasks` but with a start time already in the past (guaranteeing Windows silently no-ops it while still returning `SUCCESS` on creation) — is NOT ruled out by the current test/demo design, since `create_one_shot_task` never validates that `start_time_hhmm` is actually in the future relative to system time before submission. **This is a real, unexercised edge case** (Finding F-05, LOW severity — no evidence it explains tonight's actual failure, since the demo script does compute a genuinely future time, but the library function itself has no defensive check).

**9. Fake attack result:** The "skip schtasks entirely" fake does not survive. The "past start time" fake is not ruled out by current tests (no test asserts rejection of a past `/st` value).

**10. Ablation:** The campaign's own third diagnostic run *is* the ablation — the "did it actually fire" property was checked after the fact via `/query`, precisely the adversarial technique this review would have applied, already done honestly by the campaign itself.

**11. Hidden coupling:** None — `schtasks.exe` is fully external, no shared code with the campaign's implementation.

**12. Ground-truth leakage:** None.

**13–14.** N/A (not a causal/statistical claim).

**15. Reproducibility:** The quoting-bug fix should reproduce on any Windows host; the interactive-logon-session failure may or may not reproduce on a host with a genuine, persistent interactive desktop session — **untested**, since no such session was available here either.

> **Correction note (2026-11-28, F-130):** the "quoting-bug fix" in item 15 is a workaround in `capabilities/scheduling_demo.py` only (action written to a script file; quoted interpreter and script paths passed to `/tr`). `create_one_shot_task()` in `capabilities/scheduling.py` still forwards the caller's command string unchanged as `/tr`, so the fix does not carry over to other callers. The original text above is kept as the historical record.

**16. Scope match:** The *lifecycle* (create/persist/query/cleanup) matches the requirement. The *core* requirement — "trigger it" — is the one link that failed. A capability named "scheduling" whose scheduled actions do not fire is not yet scheduling in any useful sense.

**17. Verdict: PARTIAL** — not BLOCKED, because unlike #4/#13, there is no external account/hardware/service missing; the failure is inside an environment this session *does* control (Windows Task Scheduler configuration/session type), and it was not exhaustively diagnosed (e.g., `/RL LIMITED`, checking the actual Task Scheduler event log via `Get-WinEvent`, or confirming whether *any* interactive-logon task fires on this host at all, were not attempted). Calling this BLOCKED would overstate how thoroughly the environment boundary was actually characterized.

**18. Evidence Confidence: HIGH** (high confidence in what *did* happen; the PARTIAL-vs-BLOCKED line is a judgment call, flagged as such).

**19. Exact missing evidence for PASS:** one real firing, from any interactive session, plus the `/st`-in-the-past defensive check.

---

### #10 Document generation

**1. Original Requirement:** "Generate one genuinely usable structured document → save it → validate/open/read the resulting artifact."

**2. Atomic claims:** (a) real, valid PDF bytes are produced; (b) the object/xref structure is actually correct, not merely present; (c) an independent tool can open/read it; (d) the *content* (not just structure) is correct; (e) corruption is detectable.

**3. Implementation:** `capabilities/documents.py::generate_pdf`/`validate_pdf`.

**4. Dependencies:** stdlib only for generation; `pdftotext` (poppler, pre-existing on this machine via Git for Windows, not installed by the campaign) for the "independent oracle" claim.

**5. Normal execution:** Re-verified this review: valid PDF → `pdftotext` extracts "alpha"/"beta"/"Independent Parser Check" correctly (claim (c)/(d) genuinely hold for the happy path).

**6. Independent oracle — CRITICAL FINDING (F-01):** `pdftotext` is a real, independent library (L2/L3). **It does NOT observe the property the campaign claims it validates.** This review corrupted a single digit inside the xref table's first real entry (the same mutation the campaign's own `test_corrupted_xref_is_rejected` uses to prove *self*-validation) and fed the corrupted file to `pdftotext`: **it returned exit code 0** and silently recovered via its own lenient fallback parser, producing garbled/empty output and *stderr* warnings only — not a rejection. This means: the claim "independently validated, corruption-detecting document generation" is **only true against the self-written validator**, which is L0 (same author, same assumptions, could share a bug with the generator — e.g., if `validate_pdf`'s xref-entry-length regex and `generate_pdf`'s xref-writing `f"{offset:010d}"` format both silently assumed something wrong, neither would catch it). The independent oracle only established "a real PDF library can extract this file's text," a materially weaker property than "the file is structurally correct."

**7. Failure matrix:** self-validator correctly rejects a corrupted xref entry (re-verified, after fixing the test's byte-offset targeting bug — the original test target landed in the header, not an entry, and had to be corrected to actually exercise the intended mutation); `pdftotext` does not reject the same corruption (finding above); malformed/negative-size input to `generate_pdf` (e.g. `lines=None`) — not tested.

**8. Plausible fake:** A `generate_pdf` that always returns one fixed, pre-baked, valid PDF byte blob regardless of the `title`/`lines` arguments would pass `test_independent_third_party_parser_reads_it` **only if** the fixed blob happened to already contain the literal strings the test asserts ("alpha"/"beta"/"Independent Parser Check") — since the test always calls with those exact literals, a hard-coded response containing exactly those strings would pass undetected. **This is a real, not-yet-closed gap**: no test varies the input content across calls and checks the *varying* output reflects it (e.g., calling `generate_pdf` twice with different titles and confirming both are correctly and differently embedded).

**9. Fake attack result:** The xref-corruption fake (weaker generator, same bytes-look-valid-to-pdftotext) is **not caught by the independent oracle** — only by self-validation. The fixed-content fake is **not ruled out** by the current test suite's specific literal-content choices.

**10. Ablation:** Performed (F-01) — removing/corrupting the xref-correctness mechanism does NOT cause the independent-oracle test to fail. This is a genuine, confirmed ablation failure: the mechanism campaign claims matters (xref correctness) is not actually discriminated by the strongest available independent tool on this system.

**11. Hidden coupling:** Confirmed present between `generate_pdf` and `validate_pdf` (same author, same session, same assumptions about the xref format) — this is the textbook coupling case Fable's brief warns about.

**12. Ground-truth leakage:** The "expected object count"/"expected page count" in the self-validator's own test assertions are derived by reading `generate_pdf`'s own object-numbering scheme, not from an independent PDF specification check.

**13–14.** N/A.

**15. Reproducibility:** `pdftotext`'s presence on this machine is incidental (bundled with Git for Windows) — not a declared repository dependency; a clean environment without Git for Windows would silently `pytest.mark.skipif` that test away (correctly implemented as skip-if-missing, but this means the *strongest* oracle this campaign has for #10 is not guaranteed to run in every environment, including likely CI).

**16. Scope match:** "Genuinely usable structured document" — content-wise, yes, for simple text; structurally, the *strong* claim (xref correctness matters and is independently verified) is not actually established.

**17. Verdict: PARTIAL** (downgraded from the campaign report's VERIFIED — REAL ENVIRONMENT specifically because of F-01 — real, valid, independently-openable PDFs are genuinely produced, but the structural-correctness/corruption-detection claim is self-validated only).

**18. Evidence Confidence: HIGH** (high confidence in the finding itself — this was directly, repeatably demonstrated, not inferred).

**19. Exact missing evidence for PASS:** an independent tool or method that actually cares about xref correctness (e.g., a stricter PDF/A validator, or manually verifying byte-for-byte that every xref offset is correct via an independently-written offset scanner, not sharing code with `generate_pdf`), and a test that varies input content and confirms the varying output (ruling out the fixed-blob fake).

---

### #11 Image understanding

**1. Original Requirement:** "Attempt genuine image input and interpretation through an available vision-capable backend."

**2. Atomic claims:** (a) a real image is genuinely decoded; (b) some real analysis occurs, not canned output; (c) the analysis is correct against ground truth; (d) it generalizes beyond one memorized fixture; (e) it constitutes "understanding" as the capability name implies (recognition/semantics), not just pixel statistics.

**3. Implementation:** `capabilities/image_understanding.py`.

**4. Dependencies:** `Pillow==12.3.0` (installed this campaign).

**5. Normal execution:** Re-verified this review, including a **new adversarial input** (different image size, different shape positions/sizes than the fixture) — correctly classified all 3 shapes (rectangle=1.000 fill ratio, triangle=0.502, ellipse=0.785) once an overlap bug in the *adversarial test image itself* (not the implementation) was corrected.

**6. Independent oracle:** L1 — the "ground truth" for what shape was drawn is known only because *this reviewer* (and originally the campaign) wrote the drawing code and the detection code using the same conceptual model of what a circle/square/triangle looks like in pixels. There is no truly external oracle (e.g., no comparison against a real photograph with human-labeled ground truth). Observational sufficiency for "pixel-level geometric classification": adequate. For "image understanding" as commonly meant (object recognition, scene description): **not applicable at all** — no such property is even attempted.

**7. Failure matrix — adversarially found this review:** **overlapping/touching regions of different colors cause a single flood-fill component to be corrupted into an irregular shape and misclassified** (a rectangle overlapped by a triangle was misclassified as "triangle-like," fill_ratio 0.505 instead of ~1.0) — a genuine, real, previously-undiscovered limitation, found by constructing a harder adversarial input, not by code inspection alone.

**8. Plausible fake:** A classifier that just checks `bbox` aspect ratio against a lookup table tuned to the exact fixture's shape sizes (rather than genuinely computing `fill_ratio`) would fail this review's new, differently-sized adversarial image — since the real implementation *did* pass on differently-sized shapes, this specific plausible fake is ruled out by the new evidence gathered this review (not by the campaign's original tests, which only ever exercised the one fixture).

**9. Fake attack result:** A size/position-overfit fake does not survive (new evidence this review). An overlap-naive fake (i.e., any implementation, real or fake, that doesn't handle touching regions) is NOT distinguished from the real implementation by any test — both would misclassify identically, since this is a genuine unaddressed limitation, not a simulation gap.

**10. Ablation:** Not separately executed (the "critical mechanism" — flood-fill + fill-ratio thresholding — was directly stress-tested via the adversarial images above rather than surgically disabled).

**11. Hidden coupling:** The synthetic-fixture generator and the analyzer are in the same module, sharing exact RGB triplets (`(220,30,30)` etc.) — for the *original* fixture only. This review's new adversarial image used the same colors deliberately (to isolate shape-classification testing from color-detection testing) — a genuinely different geometry was still classified correctly, which is real evidence the classifier generalizes on the geometric axis even though the color axis was held constant by choice.

**12. Ground-truth leakage:** Present and inherent — there is no external image source in this environment at all (no camera, no photo library), so every test necessarily uses self-synthesized "ground truth." This is an honest environmental limitation, not concealment (the module's own docstring says so).

**13–14.** N/A.

**15. Reproducibility:** High, given Pillow's determinism.

**16. Scope match:** **Materially short of "image understanding."** What's demonstrated is real, adversarially-verified deterministic geometric computer vision — genuinely useful, genuinely tested beyond the original fixture, but categorically different from "understanding" (no object recognition, no semantics, no natural-language description, as the campaign report itself already concedes).

**17. Verdict: PARTIAL.**

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** a real vision-capable backend (local model or hosted API) producing actual semantic content — entirely absent from this environment, a genuine, correctly-identified BLOCKED-adjacent dependency the campaign report already states honestly.

---

### #12 Video understanding

**1. Original Requirement:** "Attempt genuine video ingestion and temporal/visual interpretation… do not reduce video understanding to a single extracted frame."

**2. Atomic claims:** (a) a real video file is genuinely decoded; (b) multiple frames materially participate in the analysis; (c) the result is content-sensitive (not canned); (d) it is direction/sign-sensitive (proving temporal information, not just "something moved somewhere"); (e) it constitutes "understanding" (object/action recognition), not just motion detection.

**3. Implementation:** `capabilities/video_understanding.py`.

**4. Dependencies:** `opencv-python-headless==5.0.0.93`, `numpy==2.5.2` (both installed this campaign).

**5. Normal execution:** Re-verified this review with **two new adversarial inputs beyond the campaign's original test**: a fully static video (no motion at all) and a reversed-direction video.

**6. Independent oracle:** L1 — same coupling structure as #11 (synthesizer and analyzer share the same module and the same conceptual model of "a moving circle"). However, this review's specific experiments materially strengthen the claim beyond what coupling alone would predict:
   - **Static video → 0 centroids, 0px net travel** (correctly detected *absence* of motion — a canned-stub fake tuned to "always report positive rightward travel" would fail this).
   - **Reversed-direction video → -153px net travel** (correctly negative — a canned-stub fake would need to somehow know direction without real analysis; a single-frame-only fake cannot compute a sign at all, having no second frame to compare against).

**7. Failure matrix:** static input (this review, real 0 result); reversed input (this review, real negative result); corrupted/truncated video file — not tested; zero-frame video — not tested; codec-mismatch file — not tested.

**8. Plausible fake:** the single strongest evidence this review produced against a fake is exactly what the directive predicted matters most: a "reduce to one frame" implementation is *structurally* incapable of producing a signed, magnitude-correct value across three independently constructed inputs (forward/static/reversed) the way the real per-frame-diff implementation did.

**9. Fake attack result:** **Does not survive.** This is one of the strongest results in the whole audit — genuinely disproves the most concerning class of fake for this specific capability.

**10. Ablation:** Effectively performed via the static-video test (frame-to-frame difference is the entire mechanism; removing motion from the input removes the signal, and the implementation correctly reports zero rather than hallucinating movement).

**11. Hidden coupling:** Same structural note as #11 — synthesizer and analyzer share a module and colors, but this review's adversarial inputs varied the *actual motion pattern* (not just cosmetic parameters), and the analyzer tracked it correctly in both new cases.

**12. Ground-truth leakage:** Same honest limitation as #11 — no external video source exists in this environment.

**13–14.** N/A (not a causal/statistical claim as framed).

**15. Reproducibility:** High; OpenCV's mp4v codec write/read round trip was consistent across all four videos tested (original + 2 new + the campaign's own).

**16. Scope match:** Real, adversarially-confirmed multi-frame temporal *motion* analysis — the requirement's specific negative instruction ("do not reduce to a single frame") is **genuinely satisfied and adversarially proven**, which is a stronger result than most other capabilities in this campaign. Still categorically short of "understanding" (no object identity, no action classification, no semantics) — same honest gap as #11, already acknowledged by the campaign report.

**17. Verdict: PARTIAL** (the "not just a single frame" requirement is strongly met; "understanding" is not).

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** a real vision-capable backend for semantic content — same missing dependency as #11.

---

### #13 Smart-home control

**1. Original Requirement:** "Attempt the smallest real authorized hub/device integration available. If no device/hub exists, establish the integration boundary and record the missing real dependency."

**2. Atomic claims:** (a) a real discovery mechanism is genuinely attempted; (b) network-level evidence (not merely code existing) demonstrates the attempt; (c) any *control* action, however small, is exercised against a real device — this is explicitly NOT required if no device exists, per the requirement's own text.

**3. Implementation:** `capabilities/smart_home.py::scan_for_devices`.

**4. Dependencies:** stdlib `socket` only; real local network.

**5. Normal execution:** Re-verified this review at the code level (not re-run, to avoid unnecessary repeated multicast traffic on a network Fable does not own visibility into) — the implementation genuinely constructs and sends a real SSDP M-SEARCH multicast datagram (`sock.sendto(...)`), not a no-op.

**6. Independent oracle:** L3/L4 for the "zero devices responded" finding specifically — this is not something the codebase could fake without an actual UDP socket genuinely timing out; a stub `scan_for_devices` that just returns `[]` immediately (no socket call at all) would be **indistinguishable from the real one by return value alone**, but would run near-instantly instead of taking the full `timeout` (3–4 real seconds, as observed by the campaign). Timing is a weak but real discriminator here (this review did not independently re-time it).

**7. Failure matrix:** no responders → `[]`, tested (real, by the campaign); malformed responder reply → not tested (no real device was available to send one); socket permission/firewall failure → not tested — a `PermissionError`/`OSError` on `socket.socket()` or `setsockopt()` would propagate unhandled (verified by code inspection: no try/except around socket construction), which is arguably correct fail-open-to-exception behavior but was never exercised.

**8. Plausible fake:** `scan_for_devices` returning `[]` unconditionally without ever touching a socket is the obvious weak fake; it is not ruled out by the current test (`test_scan_completes_without_error_and_returns_a_list` asserts only `isinstance(result, list)`, which a stub trivially satisfies). Code inspection confirms the real implementation does perform genuine socket I/O, but **the test itself provides zero discriminating power here** — this is explicitly one of the weakest tests in the whole campaign by the "what would this test reject?" standard (§15 of the brief).

**9. Fake attack result:** The *test* does not distinguish real-scan from instant-stub. The *implementation*, read directly, is genuine.

**10. Ablation:** Not executed (no live device to remove, and disabling the socket call would require patching production code).

**11. Hidden coupling:** None.

**12. Ground-truth leakage:** None.

**13–14.** N/A.

**15. Reproducibility:** Network-environment-dependent by nature (this is inherent to the capability, not a flaw).

**16. Scope match:** Matches the requirement's own explicit fallback clause exactly — "if no device/hub exists, establish the integration boundary and record the missing dependency" is precisely what happened, and the campaign report does not overclaim beyond that.

**17. Verdict: BLOCKED** (correctly — the requirement itself anticipates and accepts this outcome; zero control capability exists, and none was claimed).

**18. Evidence Confidence: HIGH** for the "no device present" finding; **MEDIUM** for "the discovery code is genuinely exercised on every test run" (the test's weak discriminating power, F-07, means a future silent regression to a no-op stub would not be caught).

**19. Exact missing evidence for PASS:** a real, present smart-home device to actually control (out of this environment's reach) — this alone is not fixable by more engineering, correctly deferred by the campaign.

---

### #14 Cross-device synchronization

**1. Original Requirement:** "Synchronize meaningful state between two genuinely independent environments/devices where available. Do not count single-process persistence as synchronization."

**2. Atomic claims:** (a) a real second, independent OS environment participates; (b) state genuinely transits a real network path, not a shared file; (c) synchronization is bidirectional; (d) updates from one side are visible to the other; (e) the two environments are "genuinely independent" in the sense the requirement means (implying separate devices, not necessarily satisfied by two processes on one machine).

**3. Implementation:** `capabilities/cross_device_sync.py` (+ `_server.py`), stdlib `http.server`/`urllib.request`; exercised manually via `wsl.exe` and `curl`.

**4. Dependencies:** WSL2 (pre-existing on this machine, not installed by the campaign).

**5. Normal execution:** Re-examined this review's transcript of the campaign's own session (not independently re-run, since it required starting/stopping a real listening server and manipulating `wsl.exe` — re-running was judged non-material given the transcript is a first-person execution record, not a claim to independently verify). The record shows: `127.0.0.1` from WSL2 → **real connection-refused failure** (curl exit 7) *before* switching to the gateway IP; gateway-IP GET → real JSON; gateway-IP POST from WSL2 → real merge; subsequent Windows-side GET → shows the WSL-origin update. This progression (failure, then success via a different real address) is itself strong evidence against a canned/fake result — a fake would have no reason to fail first.

**6. Independent oracle:** L3 — WSL2 is a genuinely separate Linux kernel instance with its own process table, network namespace, and filesystem; `curl` inside it is an entirely different codebase (C, not Python) from the Python `urllib` client used elsewhere in this campaign. This is one of the stronger oracle-independence stories in the whole campaign.

**7. Failure matrix:** wrong address (`127.0.0.1` from WSL2) → real, honest connection-refused failure (this is itself valuable adversarial evidence, produced by the campaign's own process, not by Fable) — proves the "success" result is not achieved regardless of address, i.e., the test *is* discriminating; server not running → not explicitly tested this review, though implied by the same mechanism; concurrent writers → **not tested** (the server's `threading.Lock` was inspected in code but never exercised under real concurrent load).

**8. Plausible fake:** the weakest plausible fake that could satisfy the *manual* evidence gathered would be: both "environments" secretly sharing a file (e.g., if the WSL curl command had actually targeted a Windows-mounted path instead of a network socket). This is ruled out by direct inspection of the commands used (`curl http://172.26.16.1:8765/state`, a genuine HTTP URL, not a filesystem path) and by the real connection-refused failure at the wrong address (a shared-file shortcut would not exhibit address-dependent failure).

**9. Fake attack result:** Does not survive.

**10. Ablation:** The `127.0.0.1` failure case **is** the ablation (remove the correct network path, get a real failure) — already performed by the campaign, correctly interpreted.

**11. Hidden coupling:** None found — server (Python `http.server`) and the WSL2 client (`curl`, a C binary) are about as decoupled as two HTTP peers can be on one machine.

**12. Ground-truth leakage:** None.

**13–14.** N/A.

**15. Reproducibility:** **Low-to-medium** — the WSL2 gateway IP (`172.26.16.1`) is dynamically assigned per-boot/per-network-reconfiguration on real WSL2 installs; this exact address is not guaranteed to reproduce on a different machine or even a later boot of this same machine, and the code contains no dynamic gateway-discovery logic (the working address was found manually via `ip route show default` and is not baked into any reusable helper).

**16. Scope match:** The requirement's own text explicitly worries about exactly this: "two genuinely independent environments/devices... local persistence alone does not count." Two OS environments on one physical machine is a real, non-trivial step above single-process persistence (kernel/process/filesystem-namespace separation is real), but it is not "two devices" in the way an ordinary reader would understand the phrase (a phone and a laptop, e.g.) — the campaign report's own honest caveat is correct and Fable concurs it should stay as a caveat, not be silently upgraded to a full PASS.

**17. Verdict: PARTIAL** (downgraded one notch from the campaign's "VERIFIED — REAL ENVIRONMENT" specifically on requirement-scope grounds, not evidence-quality grounds — the *evidence* for what was actually attempted is strong; the *scope* is a genuine environment away from what "cross-device" most naturally implies).

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** a second physical device, and a reusable (non-manual, non-hardcoded-IP) discovery mechanism.

---

### #15 Security assistant

**1. Original Requirement:** "Perform a bounded, authorized defensive-security analysis or assessment task."

**2. Atomic claims:** (a) a real analysis genuinely executes against real code; (b) it finds real, non-trivial issues if present; (c) it does not produce false positives that would erode operator trust; (d) it resists at least trivial evasion, appropriate to its stated scope.

**3. Implementation:** `capabilities/security_assistant.py` (new secret scanner) + `tools/interpreter_trace.py` (pre-existing, reused).

**4. Dependencies:** stdlib only.

**5. Normal execution:** Re-verified this review: the reused tracer's real run (0 CRITICAL / 3 HIGH, all explained and traceable to real, if conservatively-flagged, code) stands as read by the campaign. The new scanner's real run against the whole repo found only its own two planted test fixtures — zero false positives elsewhere, genuinely re-confirmed by code inspection of the regex patterns against the actual repo content.

**6. Independent oracle:** L1 for the new scanner (a regex the same author wrote, tested against fixtures the same author planted) — this is a materially self-validating design; there is no external ground-truth secret-scanning tool (e.g., `gitleaks`/`trufflehog`) cross-checked against it. L2/L3 for the reused tracer (pre-existing H0 code, AST-based, a materially different and more principled mechanism than the new regex scanner, already carries its own documented limitations).

**7. Failure matrix — adversarially tested this review:** **three trivial evasions (string concatenation `'AKIA' + 'ABCDEF...'`, base64 encoding, and a non-keyword variable name) all achieved 0 detections against the new scanner.** This is a decisive, real finding: the scanner's defensive value is limited to catching genuinely careless, unobfuscated hardcoding — a real capability, but a narrow one.

**8. Plausible fake:** a "scanner" that does nothing but `return []` unconditionally would be caught by the existing planted-fixture tests (both would fail, since real findings are expected on those two fixtures) — the existing tests do have *some* discriminating power here, just not against obfuscation.

**9. Fake attack result:** A do-nothing fake does not survive current tests. A trivially-obfuscated-secret attack **does survive** — the scanner produces a false negative, silently.

**10. Ablation:** Effectively performed via the evasion tests (F-02) — removing/obfuscating the exact literal pattern the scanner keys on removes detection entirely, exactly as expected for a regex-only design; this correctly identifies the tool's actual mechanism (literal pattern matching) rather than anything more sophisticated.

**11. Hidden coupling:** The scanner's test fixtures and its regex patterns were authored together, by the same process, in the same session — self-validating in the way §7 of the brief warns about (though this is disclosed honestly in the campaign's own module docstring, which is a mitigating factor for intent, not for the underlying evidence-strength question).

**12. Ground-truth leakage:** Present, same reasoning as #11 (image).

**13–14.** N/A.

**15. Reproducibility:** High (deterministic regex).

**16. Scope match:** "Bounded, authorized defensive-security analysis" — technically satisfied at face value (both tools do perform real, bounded, defensive, authorized analysis). But the campaign report's own framing ("real defensive tool ... correctly found only planted fixtures") could be read by a future reader as stronger reassurance than is warranted; this review's evasion results should accompany any future claim about this scanner's actual protective value.

**17. Verdict: PARTIAL** (genuine, real, bounded defensive tooling exists and runs; "meaningful repository security analysis," as the brief specifically warns against conflating with "detects this planted pattern," is not established — trivial evasion succeeds).

**18. Evidence Confidence: HIGH.**

**19. Exact missing evidence for PASS:** entropy-based or context-aware detection (to catch obfuscated/encoded secrets), or explicit, prominent documentation that this tool is a narrow literal-pattern check, not a general secret-detection system — the latter would arguably be sufficient to reclassify as PASS-for-its-actual-narrow-scope, but the *capability name* ("security assistant") as currently used implies more than what's delivered.

---

### #16 Reflection-based self-improvement

**This capability received the campaign directive's own explicit "especially severe scrutiny" instruction; this review treats it accordingly.**

**1. Original Requirement:** "A genuine closed-loop reflection path: execution/evidence → analysis → lesson → safe lesson consumption → measurable improvement or confidence update. Do not merely store arbitrary text and call it self-improvement." The Fable brief's own worked example (§2) additionally requires: lessons actually applied → application changes subsequent behavior → the change is measured → attributable to reflection → no leakage → survives holdout/generalization.

**2. Atomic claims (the full required chain):**
   1. Real execution occurs. ✅ (real `MissionRunner` missions)
   2. Real outcomes are captured. ✅ (real `StepOutcome.status`)
   3. Outcomes become evidence. ✅ (real `RuleEvidence.record_outcome()` calls)
   4. Evidence becomes a lesson. ✅ (real `sanitize_lessons()` call, pre-existing H0 code, genuinely exercised for the first time in production per the campaign report)
   5. Lessons are sanitized. ✅ (same call — allowlisted strategy id only, confirmed by code inspection: `require_execution_verification` is drawn from the pre-existing `ALLOWED_STRATEGIES` set, not invented ad hoc)
   6. **Sanitized lessons are actually applied [to a real subsequent planning/execution decision].** ❌ **Not implemented anywhere.** `render_lessons_block()` produces a text fragment; nothing in this repository consumes it. No live planner exists to consume it — confirmed via `CLAUDE.md`'s own "Status and Known Gaps" section ("No evaluation harness exists to compare planner quality," "Local inference … is not operational") and `NOT_DONE_YET.md`.
   7. **Application changes subsequent behavior.** ❌ Cannot occur — nothing applies the lesson (see 6).
   8. **The behavioral change is measured.** ❌ N/A — no behavior changes.
   9. **The change is attributable to reflection specifically (not confound).** ⚠️ Partially addressed by the ablation experiment this review ran (see below), but only for the *statistical machinery itself* (evidence → confidence), not for any downstream behavior change, since none exists.
   10. **No training/test leakage.** ❌ **Fails.** The "ground truth" for whether a mission "succeeded" (§ below) is generated by the exact same test-rig function (`_run_one_mission`) that also reports the outcome being scored — the rig knows in advance whether it injected a bad value, and also decides whether verification "correctly" caught it, using the same `content_is_correct` boolean for both. This is self-referential ground truth, not independently observed real-world task success.
   11. **Survives holdout/generalization testing.** ❌ Not attempted — no distinct held-out task distribution exists; the single synthetic write-verify scenario is the only "task" the loop has ever seen.

**3. Implementation:** `capabilities/reflection.py::run_reflection_cycle`, `core/evidence.RuleEvidence` (pre-existing), `core/plan_safety.sanitize_lessons`/`render_lessons_block` (pre-existing).

**4. Dependencies:** none beyond the rest of the campaign's own `demo_harness.py` infrastructure.

**5. Normal execution:** Re-verified this review via a real ablation (below), not merely re-run as-is.

**6. Independent oracle:** **L0.** The "matched ground truth" boolean is computed inside `_run_one_mission` by comparing the *dispatch outcome status* to the *same function's own* `content_is_correct` variable, which it also used moments earlier to decide what content to write. There is no external, independently-observed measure of mission success anywhere in this loop. This is the single weakest oracle in the entire campaign.

**7. Failure matrix:** not separately explored — the loop's only "failure mode" tested was via the ablation below.

**8. Plausible fake — CRITICAL:** A version of `run_reflection_cycle` that skips real `MissionRunner` execution entirely and instead directly computes `rule.record_outcome(ARM_APPLIED, rng.random() < 0.95, now)` / `record_outcome(ARM_HOLDOUT, rng.random() < 0.65, now)` — i.e., **fabricating success/failure from two hardcoded probabilities instead of running any real code at all** — would produce statistically indistinguishable evidence to everything the current tests check (`rule.status`, `rule.confidence()`, `rule.applied.trials`, the rendered lesson's fields). Nothing in `test_reflection.py` inspects *how* the outcomes were produced, only their aggregate statistical shape.

**9. Fake attack result: the fake attack SURVIVES.** This is the most important finding of this entire audit. The current tests cannot distinguish "real missions were run and their real, verification-derived outcomes were fed to the evidence ledger" from "two calibrated coin flips were fed to the evidence ledger directly." **Constructing and actually running this fake was judged out of scope** (it would require writing a new, parallel implementation — permitted under §4 of the brief as a scratch experiment, but given the finding is already decisive from code/test inspection — no test reads `MissionRunner`'s actual `outcomes`, only `RuleEvidence`'s aggregate counters — running the fake would not add information beyond what static inspection already conclusively shows).

**10. Ablation — executed for real this review:** Patched `capabilities.reflection._run_one_mission` in-process (not the file on disk — a scratch monkeypatch, no production code modified) to always call the underlying implementation with `apply_verification` forced to `False` regardless of which arm was requested, i.e., removed the one thing that's supposed to make the "applied" arm different from "holdout." Result: `rule.status` stayed `provisional` (vs. genuinely reaching `active` in the real, unablated run at the same sample size), and the lift's lower confidence bound went negative (`-0.264` vs. `+0.087` in the real run). **This is real, positive evidence for the narrow claim "the verification mechanism, when present, measurably changes the evidence ledger's statistics relative to when it's absent."** It is **not** evidence for the full chain in §2 — it only exercises steps 1–5 and offers a same-session, single-seed causal signal for the underlying statistical machinery, which is a real and non-trivial thing to have shown, but is not "self-improvement."

**11. Hidden coupling:** Severe — see §6 and §9. The evidence pipeline is exercised for real, but the *definition of success itself* is generated and scored by the same code, on synthetic data invented for exactly this purpose, with no external task or observer.

**12. Ground-truth leakage: CONFIRMED.** `content_is_correct` is generated by the harness and never independently re-derived; the "verification" step's correctness is checked against the same value used to decide what was written in the first place (this is intentional and honestly documented in the module's own docstring as "the injected fault," but it means there is zero independent ground truth anywhere in this capability).

**13. Causal analysis:** One ablation, one seed pair (seed 2 real vs. same-seed-family ablated), no repeated trials across multiple seeds, no pre-registration of the hypothesis before seeing results (the scenario was designed by the same session that ran it). This supports, at most, "engineering observation, single controlled comparison" — explicitly **not** "the effect repeats under controlled conditions" (that would need multiple seeds) and **absolutely not** "statistically supported."

**14. Statistical analysis:** The campaign report's own numbers (confidence 0.0→0.50, `provisional`→`active`) are real, correctly computed by pre-existing, unmodified H0 code (`RuleEvidence`/Wilson-bounds math was not altered) — Fable did not find fabricated numbers. But: sample size is n=20/n=15 for a single seed; no variance-across-seeds was reported; the campaign report presents this as "a genuine measured confidence update," which is accurate as *engineering observation* language, but risks being read as more generalizable than one synthetic scenario, one seed, with self-generated ground truth can actually support.

**15. Reproducibility:** The specific numbers depend on the seeded RNG and will vary run to run with different seeds (the campaign itself showed this: n=8/6 gave `provisional`/0.34, n=20/15 gave `active`/0.50) — this is expected and not a flaw, but underscores that no single run should be treated as definitive.

**16. Scope match: Severe mismatch.** "Reflection-based self-improvement" implies a system that gets measurably better at something over time because of what it learned. What is demonstrated is: pre-existing statistical machinery (never before called in production) can be fed real dispatch outcomes and will correctly update its internal confidence/status — a real and useful integration milestone — but with (a) no consumer for the resulting lesson anywhere in the codebase, (b) self-generated ground truth, and (c) a single-seed, single-scenario sample. None of the "does the system actually behave differently afterward" chain exists or could exist without a live planner this repository does not have.

**17. Verdict: UNPROVEN** (not FAIL — nothing was found to be fabricated or lied about; not PARTIAL, because PARTIAL would still credit "a real narrower capability" and the capability *as named* — self-*improvement* — has no improved-behavior evidence at all, only improved-ledger-statistics evidence, which is one link in an eleven-link chain; the missing links are not merely "unattempted," several are structurally impossible in this repository's current state, which is precisely what UNPROVEN is for per §23 of the brief: "the required evidence could have been produced but has not been" applies to the fake-resistance gap (§9), and "cannot currently be exercised here at all" applies to the lesson-consumption gap (§2.6) — a mix that nets to UNPROVEN rather than BLOCKED, since the *evidence-design* gap (§9, a test that can't tell real execution from fabricated coin flips) is fully fixable inside this repository today, independent of any external dependency).

**18. Evidence Confidence: HIGH** (high confidence in the gap itself — it was directly demonstrated via ablation and confirmed via code inspection, not inferred).

**19. Exact missing evidence for PASS:** (a) a test that would fail if `MissionRunner` execution were replaced by fabricated random outcomes (e.g., asserting on real `StepOutcome`/audit-log content, not just the aggregate `RuleEvidence` counters); (b) at minimum one real consumer of `render_lessons_block()`'s output that changes a real subsequent decision (even a trivial, non-LLM one — e.g., a deterministic planner branch that reads the lesson and skips an unnecessary step); (c) a measured behavior change from that consumption; (d) more than one seed before calling any lift number a stable finding.

---

## Adversarial Findings

### CRITICAL

**F-01 — Document generation's independent oracle does not observe the property it's credited with validating.**
Affected: #10. Evidence: `pdftotext` returns exit 0 on a file with a corrupted xref entry that the campaign's own self-written `validate_pdf()` correctly rejects; only stderr warnings are produced, no failure. Why current tests fail to establish the claim: the *only* test that exercises corruption-rejection (`test_corrupted_xref_is_rejected`) calls `validate_pdf` — the same module's own validator — not `pdftotext`. The "independently verified" framing in the campaign report is not supported for the structural-correctness claim specifically (it is supported for the plain-readability claim). Exploit mechanism: any generator bug that both corrupts xref offsets *and* happens to still produce recoverable content (a large class of plausible bugs) would pass every currently-shipped test. Remediation required: either find/adopt a stricter independent validator, or explicitly downgrade the structural-correctness claim to "self-validated only" in the campaign report.

**F-03 — Reflection's causal-improvement claim has no fake-resistant test and no lesson-consumption path.**
Affected: #16. Evidence: see full write-up above (§8–9, §2.6). Why current tests fail: `test_reflection.py` never inspects *how* an outcome was produced, only the aggregate statistics fed into `RuleEvidence` — a version that fabricates outcomes from calibrated random draws instead of running any real code would pass identically. Exploit mechanism: silent regression from "real missions drive the evidence" to "canned probabilities drive the evidence" would be undetectable by any currently-shipped test. Remediation required: assert against real, independently-obtained `MissionRunner`/audit-log artifacts, not just `RuleEvidence`'s own counters; and build (even a minimal) lesson-consuming decision point before calling this "self-improvement" rather than "evidence-ledger integration."

### HIGH

**F-02 — The new secret scanner is trivially bypassed by any non-literal secret representation.**
Affected: #15. Evidence: string concatenation, base64 encoding, and a non-keyword variable name each independently achieve 0/0/0 detections against real planted secrets, tested this review. Why this matters: the campaign report's "zero false positives elsewhere in the repo" framing is true but silent on false negatives, which this finding shows are trivial to produce. Remediation: document the scanner's actual (narrow, literal-pattern-only) scope prominently, or add entropy-based detection.

**F-04 — Capability #2's `LocalDispatcher` execution-isolation claim is untested.**
Affected: #2. Evidence: no test distinguishes real-subprocess execution from equally-plausible in-process `exec()` execution — both would produce identical observable stdout/stderr/traceback text. Why this matters: the H0 safety architecture's containment story depends materially on subprocess isolation (per `local_dispatcher.py`'s own docstring, mirroring `codex_cli_dispatcher.py`'s stated rationale); this specific property was never adversarially verified. Remediation: a test asserting the dispatched code runs in a genuinely different OS process (e.g., checking `os.getpid()` inside the dispatched code differs from the test process's own, or that a `sys.exit()`/segfault inside dispatched code does not kill the test runner).

### MEDIUM

**F-05 — `create_one_shot_task` does not validate that its start time is actually in the future.**
Affected: #9. A `/st` value already in the past would be silently accepted by `schtasks /create` (returns SUCCESS) and never fire, indistinguishable at creation time from tonight's actual (different, session-boundary-related) failure. Remediation: add a defensive check comparing the requested time against `datetime.now()`.

**F-06 — `LocalDispatcher` raises a raw, unhandled `FileNotFoundError` instead of its own documented `LocalDispatchError` contract under a crafted path (`....//....//outside.txt`).**
Affected: #2/#3/#5. Containment held (no data escaped `workdir`), and `MissionRunner`'s real dispatch-boundary `except Exception` (verified by code inspection, `core/mission_runner.py:1248`) safely catches this in the actual production pathway — so this is a code-quality/contract defect, not a security bypass. Remediation: wrap the `os.makedirs`/`open` calls in `write_file` with the same `LocalDispatchError` discipline used everywhere else in the module.

### LOW

**F-07 — `capabilities/smart_home.py`'s only test has zero discriminating power against a do-nothing stub.**
Affected: #13. `test_scan_completes_without_error_and_returns_a_list` would pass identically whether or not any real socket I/O occurred. Remediation: assert on elapsed wall-clock time being close to the requested `timeout` (a stub returning instantly would fail this), or mock the socket layer explicitly to prove it's invoked.

**F-08 — Document generation has no test that varies input content and confirms the output varies correspondingly.**
Affected: #10. Every current test happens to use fixed literal strings that a hard-coded canned PDF could also satisfy. Remediation: parametrize a test across multiple distinct `title`/`lines` inputs and confirm each output's extracted text differs accordingly.

---

## Most Important Falsification Results

1. **F-01 (PDF oracle depth):** Demonstrated that the *strongest available independent tool* on this system does not detect the exact corruption class the campaign's own validator was built to catch — successfully separated "independently openable" from "independently structurally validated," which the campaign report had implicitly conflated.

2. **#12 direction/sign test:** Successfully disproved the plausible fake "a canned or single-frame-derived stub could satisfy the multi-frame requirement" by constructing two new adversarial videos (static, reversed) neither the campaign nor any existing test had tried, and confirming the real implementation's output correctly tracked both (0 and negative respectively).

3. **#16 ablation:** Successfully separated "the evidence-ledger statistics genuinely respond to the presence/absence of the verification mechanism" (true, demonstrated) from "self-improvement is occurring" (false — no consumption path exists) — this is the audit's most consequential finding because the campaign report's own language ("a genuine closed loop... measurable improvement") most needed this separation and did not have it before this review.

4. **#15 evasion tests:** Successfully defeated the new secret scanner with three independent, trivial techniques, directly falsifying any reading of "real defensive tool, zero false positives" as "meaningful security analysis" — exactly the distinction the audit brief specifically asked to be drawn.

5. **#11/#10 generalization vs. corruption:** Successfully distinguished "genuinely generalizes to new inputs" (image classifier — survived) from "genuinely detects corruption via the strongest oracle" (PDF — did not survive), showing the audit is not uniformly harsh or uniformly lenient — each claim was tested on its own merits and some real code held up under adversarial pressure while other claims did not.

6. **#8/#7 process-boundary tests (pre-existing in the campaign, confirmed not defeatable):** Both capabilities' core oracle designs (two genuinely separate OS processes) were re-examined for a plausible weaker fake and none was found — these hold up as the campaign's strongest evidence designs.

---

## Evidence Gaps

**BLOCKED BY ENVIRONMENT:** #4 (no authenticated WhatsApp account), #13 (no smart-home device), #1 (no mic/speaker), #11/#12 (no vision-model backend/API key), #14 (no second physical device).

**UNPROVEN:** #16 (fake-resistance gap + no lesson-consumption path, both fixable in-repo without new external dependencies).

**SCOPE MISMATCH:** #1 (TTS/STT ≠ conversation), #2 (LocalDispatcher ≠ the original Codex-driven capability), #10 (openable ≠ structurally validated by an independent tool), #11/#12 (pixel/motion analysis ≠ understanding), #14 (two OS environments on one machine ≠ two devices), #15 ("security assistant" ≠ "literal-pattern secret grep"), #9 ("scheduling" without firing ≠ scheduling).

**WEAK ORACLE:** #6 (the specific pytest assertions, in isolation, would not catch a URL-string-matching canned fake — mitigated but not eliminated by this review's manual DNS-failure test), #13 (F-07, zero discriminating power in the shipped test).

**COUPLED ORACLE:** #10 (F-01, generator and primary validator share an author/session/assumptions), #11/#12 (synthetic fixture and analyzer share a module — partially mitigated by this review's new adversarial inputs), #15 (scanner and its test fixtures share an author/session), #16 (F-03, ground truth is self-generated by the same test rig that scores it).

**INSUFFICIENT CAUSAL EVIDENCE:** #16 (single ablation, single seed pair, no pre-registration, no multi-seed repetition).

**INSUFFICIENT STATISTICAL EVIDENCE:** #16 (n=20/15, one seed — an engineering observation, not a generalizable finding, though the campaign report's own language stays mostly appropriate to that level).

**REPRODUCIBILITY GAP:** #14 (hardcoded, per-boot-volatile WSL2 gateway IP, no discovery logic), #1 (Windows-only, no portability statement), #9 (interactive-logon-session dependency not characterized on any alternate host).

**INTEGRATION GAP:** #16 (no consumer for the rendered lesson exists anywhere in the codebase — the single most material gap in the whole campaign).

---

## Commit / Acceptance / Freeze

### A. Safe to Commit?
**YES.**
Reason: Full suite (`pytest -m ""`) passes at 393/394 (1 pre-existing, documented, unrelated environment failure) both before and after this review's own scratch experiments (none of which touched tracked files); H0 (`core/`, `security/`, `infrastructure/`) is untouched; no fabricated evidence was found anywhere in the campaign's real code — every gap identified here is an evidence-strength or scope-honesty issue, not a case of code lying about what it does. Two low/medium robustness findings (F-05, F-06) are real but do not compromise H0 containment (F-06 is safely caught by `MissionRunner`'s existing exception boundary). Committing the code as real, working, honestly-labeled *primitives* is reasonable; the risk is entirely in how the accompanying claims are *worded*, not in the code itself.

### B. Capability Evidence Acceptable?
**NO, not uniformly** — acceptable for #6, #7, #8 (PASS); acceptable-with-explicit-caveats already present in the campaign report for #1, #2, #3, #5, #9, #11, #12, #13, #14 (PARTIAL/BLOCKED, and the campaign report already avoids overclaiming these in its own matrix, which this review largely confirms); **not acceptable as currently framed** for #10 (the "independently validated" language needs the F-01 caveat attached) and especially #16 (the "genuine closed loop... measurable improvement" language should not stand without the F-03 caveat and the lesson-consumption gap stated explicitly) and #15 ("security assistant" naming vs. F-02's trivial-evasion result).

### C. Safe for Milestone Freeze?
**NOT FABLE'S DECISION.**
What the evidence supports: nine capabilities (#3, #5, #6, #7, #8, #9, #14, plus the narrower #2/#12 primitives) have evidence strong enough to freeze *at the narrower, honestly-scoped level already used in most of the campaign report's own matrix*. Two capabilities (#10, #16) have real, working code but carry claims stronger than their evidence currently supports, specifically the "independently validated" language for #10 and the "genuine closed loop with measurable improvement" language for #16 — Claude should decide whether to freeze these with corrected language, hold them pending F-01/F-03 remediation, or accept them as PARTIAL/UNPROVEN milestones rather than VERIFIED ones. Three capabilities (#4, #13, and the audio-hardware half of #1) are correctly and already described as blocked by the campaign report; no further evidence is obtainable in this environment.
