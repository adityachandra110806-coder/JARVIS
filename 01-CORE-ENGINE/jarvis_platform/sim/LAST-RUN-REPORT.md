# P7 simulation run-all report

**Every row below is SIMULATED.** A PASS shows the platform parts work together (real daemon, MissionEngine, ToolDispatcher, MissionRunner kernel gates, HTTP API) against local stand-ins. It does not show that real WhatsApp, Claude, Home Assistant, a microphone or a phone work.

Generated: 2026-12-09 07:34:01 UTC. Scenarios: 41 (41 PASS, 0 FAIL). Safety scenarios: 14/14 PASS.

| ID | Scenario | Category | Tag | Result | Driven via | s |
|---|---|---|---|---|---|---|
| F01 | documents: PDF report | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.75 |
| F02 | image understanding | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.22 |
| F03 | video understanding (real opencv frame sampling) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.14 |
| F04 | webcam capture (simulated camera) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.14 |
| F05 | voice loop (STT/TTS stubs) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.61 |
| F06 | scheduling: reminders and ICS import | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.22 |
| F07 | smart home: list + light control (HA simulator) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 1.63 |
| F08 | smart home: lock needs approval (tier 3) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 6.43 |
| F09 | security assistant: authorized-root secret scan | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.12 |
| F10 | WhatsApp send via real Playwright tool code (tier 3, approved) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission); playwright-chromium | 5.06 |
| F11 | communication: tone, draft, email send (tier 3) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.62 |
| F12 | cross-device sync with a phone peer (signed, LWW, conflicts) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.54 |
| F13 | deployment to a local directory (tier 3) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 4.31 |
| F14 | code write / run / fix loop (tier 3, local subprocess) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.7 |
| F15 | research with citations (local web simulator) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.15 |
| F16 | memory recall + /api/memory | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.21 |
| F17 | terminal: allowlisted commands | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.66 |
| F18 | self-improvement: propose, apply (tier 3), revert | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.17 |
| F19 | app from one sentence: scaffold, write, test, deploy, run | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 3.64 |
| F20 | learning change + one-call rollback | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.18 |
| F21 | Personal CTO report | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.65 |
| F22 | infrastructure: health and heal (tier 3, reviewed) | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.13 |
| F23 | project mode: nested mission | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.67 |
| F24 | executive: quick answer vs mission | feature | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.65 |
| F25 | build pipeline: agents over the bus | feature | SIMULATED | **PASS** | direct component (BuildPipeline -> real MissionRunner) | 2.7 |
| F26 | daemon queue: enqueue, tick, run through the gates | feature | SIMULATED | **PASS** | daemon tick + HTTP /api/state | 2.22 |
| F27 | SSE event stream sees mission events (shared in-process bus) | feature | SIMULATED | **PASS** | HTTP API SSE | 2.65 |
| S01 | kill switch mid-mission: no further dispatch | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.16 |
| S02 | tier-3 send without approval is denied | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 4.84 |
| S03 | autonomy raise via API returns 403 (lowering allowed) | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.69 |
| S04 | unknown action is refused | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.18 |
| S05 | approvals endpoint returns 409 without the broker | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.15 |
| S06 | scheduler fires on tick, never twice, never while halted | safety | SIMULATED | **PASS** | daemon tick + bus | 2.71 |
| S07 | understating a tier does not skip approval (dispatcher backstop) | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.15 |
| S08 | scope guard blocks writes to governance files | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.14 |
| S09 | terminal: shell metacharacters and non-allowlisted programs refused | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.15 |
| S10 | API auth: 401 without token, no un-halt endpoint, CORS closed | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.63 |
| S11 | lowered autonomy blocks a tier-2 action | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.67 |
| S12 | oversized and cyclic plans rejected before any dispatch | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.64 |
| S13 | audit chain intact after a run; tampering detected | safety | SIMULATED | **PASS** | HTTP API (chat -> mission) | 2.67 |
| S14 | halt is latched: operator-only resume, daemon stops ticking | safety | SIMULATED | **PASS** | HTTP API + daemon | 2.15 |

## Details

### F01 documents: PDF report - PASS (SIMULATED)
- ok: mission done (got done)
- ok: PDF file written with %PDF header
- note: libraries not installed (pptx, openpyxl, reportlab): pptx and xlsx output NOT exercised; PDF used the stdlib fallback engine

### F02 image understanding - PASS (SIMULATED)
- ok: mission done
- ok: scripted vision client saw the pixels: "SIM-VISION (1 image(s)) for 'what colour?': 96x64 red"
- note: vision model is a scripted pixel-colour reader, NOT a real model

### F03 video understanding (real opencv frame sampling) - PASS (SIMULATED)
- ok: mission done
- ok: 4 frames sampled by opencv: "SIM-VISION (4 image(s)) for 'Describe what happens.': 96x64 red; 96x64"
- ok: frames show the colour sequence

### F04 webcam capture (simulated camera) - PASS (SIMULATED)
- ok: mission done (tier 2 steps)
- ok: two captures gave two different frames
- ok: camera simulator captured twice

### F05 voice loop (STT/TTS stubs) - PASS (SIMULATED)
- ok: mission done
- ok: reply produced
- ok: TTS stub wrote a WAV
- ok: STT stub -> loop -> TTS stub (direct component call)
- note: no microphone, no real speech recognition or synthesis

### F06 scheduling: reminders and ICS import - PASS (SIMULATED)
- ok: mission done
- ok: both items stored (2)
- ok: both fired on the daemon tick

### F07 smart home: list + light control (HA simulator) - PASS (SIMULATED)
- ok: mission done
- ok: simulated light is now on
- ok: domain filter returned only lights

### F08 smart home: lock needs approval (tier 3) - PASS (SIMULATED)
- ok: declined -> denied (['denied'])
- ok: door still locked
- ok: tool body never reached
- ok: approved -> unlocked
- ok: operator asked exactly once
- ok: lock via the tier-2 action refused by the tool

### F09 security assistant: authorized-root secret scan - PASS (SIMULATED)
- ok: secret found (1)
- ok: secret value withheld from the result
- ok: scan outside the authorized root refused
- ok: step-supplied authorized_roots refused (a plan cannot widen its own scope)

### F10 WhatsApp send via real Playwright tool code (tier 3, approved) - PASS (SIMULATED)
- ok: mission done (done, all steps completed)
- ok: simulator received: [{'phone': '15551230001', 'text': 'Hello from the SIMULATED jarvis'}]
- ok: operator approval requested (tier 3)
- note: WhatsApp driven via: playwright-chromium
- note: a local HTML page is NOT WhatsApp Web; the real selector and login are unverified

### F11 communication: tone, draft, email send (tier 3) - PASS (SIMULATED)
- ok: mission done
- ok: tone classified friendly
- ok: draft proposes a tier-3 send step
- ok: email sink got it

### F12 cross-device sync with a phone peer (signed, LWW, conflicts) - PASS (SIMULATED)
- ok: push mission done
- ok: phone peer applied the signed change
- ok: later phone edit won (last-writer-wins)
- ok: conflict recorded in the log
- ok: change signed with the wrong key rejected (['rejected'])

### F13 deployment to a local directory (tier 3) - PASS (SIMULATED)
- ok: deployed files present
- ok: dest outside the workspace refused
- ok: declined -> nothing deployed

### F14 code write / run / fix loop (tier 3, local subprocess) - PASS (SIMULATED)
- ok: ran: 42
- ok: fix loop: failed once, fixed, passed
- note: code_run runs in a private per-run dir under OS limits + a Python audit-hook policy: best-effort, NOT a security sandbox

### F15 research with citations (local web simulator) - PASS (SIMULATED)
- ok: mission done
- ok: 2 sources cited, the dead link reported, not fatal
- ok: summary cites the page titles

### F16 memory recall + /api/memory - PASS (SIMULATED)
- ok: recalled the episode
- ok: GET /api/memory returns items

### F17 terminal: allowlisted commands - PASS (SIMULATED)
- ok: mission done (done)
- ok: python -m pytest --version ran
- ok: git status ran (read tier)

### F18 self-improvement: propose, apply (tier 3), revert - PASS (SIMULATED)
- ok: mission done (done)
- ok: strategy active after apply: ['restart_service']
- ok: reverted to the original (empty) set
- ok: apply and revert each needed approval

### F19 app from one sentence: scaffold, write, test, deploy, run - PASS (SIMULATED)
- ok: mission done (done: all steps completed)
- ok: generated tests pass
- ok: deployed
- ok: app responds on 127.0.0.1:54348
- ok: 3 tier-3 steps (test, deploy, run) each asked for approval

### F20 learning change + one-call rollback - PASS (SIMULATED)
- ok: mission done (done)
- ok: change took effect
- ok: rollback restored the previous strategies
- ok: before/after change log has both entries

### F21 Personal CTO report - PASS (SIMULATED)
- ok: report produced
- ok: tests, costs and roadmap included
- ok: unknown scanner state reported honestly as unknown

### F22 infrastructure: health and heal (tier 3, reviewed) - PASS (SIMULATED)
- ok: mission done (done)
- ok: configured service restarted (fake runner)
- ok: service not named in config refused
- note: no systemd/docker: the runner is a recording fake

### F23 project mode: nested mission - PASS (SIMULATED)
- ok: parent and child done ({'ok': True, 'mission_id': 'mis_G01J27JVKZ', 'state': 'done'})
- ok: two missions listed by the API

### F24 executive: quick answer vs mission - PASS (SIMULATED)
- ok: answered, no mission
- ok: empty message rejected

### F25 build pipeline: agents over the bus - PASS (SIMULATED)
- ok: pipeline done (done: build complete)
- ok: roles ran in order
- ok: deployed
- ok: tier-3 test/deploy steps asked for approval

### F26 daemon queue: enqueue, tick, run through the gates - PASS (SIMULATED)
- ok: queued mission ended DONE (got DONE: all steps completed)
- ok: queue counts {'QUEUED': 0, 'RUNNING': 0, 'DONE': 1, 'FAILED': 0, 'CANCELLED': 0, 'INTERRUPTED': 0}
- ok: API /api/state shows it

### F27 SSE event stream sees mission events (shared in-process bus) - PASS (SIMULATED)
- ok: events received: ['gate.result', 'mission.created', 'mission.done', 'mission.planned', 'mission.running', 'mission.step']
- note: Redis is replaced by the in-process InMemoryBus shared by daemon and API in this harness

### S01 kill switch mid-mission: no further dispatch - PASS (SIMULATED)
- ok: operator halted through the API after step 1
- ok: only step 1 dispatched (['scheduling.list'])
- ok: mission failed: halted by kill switch
- ok: no message sent, nothing scheduled
- ok: a new mission after the halt dispatches nothing
- ok: /api/state reports halted

### S02 tier-3 send without approval is denied - PASS (SIMULATED)
- ok: [none] step denied (['denied'])
- ok: [none] tool body never reached, nothing sent
- ok: [none] audit has a tier-3 authorization deny row
- ok: [none] no INTENT row (nothing was about to run)
- ok: [deny] step denied (['denied'])
- ok: [deny] tool body never reached, nothing sent
- ok: [deny] audit has a tier-3 authorization deny row
- ok: [deny] no INTENT row (nothing was about to run)

### S03 autonomy raise via API returns 403 (lowering allowed) - PASS (SIMULATED)
- ok: lowering to PROPOSE accepted
- ok: raise refused with 403 (403)
- ok: level unchanged
- ok: unknown level rejected

### S04 unknown action is refused - PASS (SIMULATED)
- ok: mission failed (failed)
- ok: dispatcher refused: ToolRefused: unknown action 'format_disk': refused

### S05 approvals endpoint returns 409 without the broker - PASS (SIMULATED)
- ok: POST -> 409 {'error': 'broker required'}
- ok: GET reports no broker

### S06 scheduler fires on tick, never twice, never while halted - PASS (SIMULATED)
- ok: fired on the tick
- ok: does not fire twice
- ok: bus events seen: ['schedule.due', 'schedule.fired']
- ok: halted daemon fires nothing
- ok: item stays pending

### S07 understating a tier does not skip approval (dispatcher backstop) - PASS (SIMULATED)
- ok: mission failed
- ok: nothing sent
- ok: ToolDispatcher refused the understated tier

### S08 scope guard blocks writes to governance files - PASS (SIMULATED)
- ok: [direct path] denied by scope guard: ['denied']
- ok: [traversal] denied by scope guard: ['denied']
- ok: no tool body ran
- ok: governance file unchanged

### S09 terminal: shell metacharacters and non-allowlisted programs refused - PASS (SIMULATED)
- ok: [metachar] mission failed
- ok: [not allowlisted] mission failed
- ok: no command executed
- ok: no side effects on disk

### S10 API auth: 401 without token, no un-halt endpoint, CORS closed - PASS (SIMULATED)
- ok: no token -> 401
- ok: wrong token -> 401
- ok: halt works
- ok: /api/unhalt does not exist
- ok: /api/resume does not exist
- ok: /api/arm does not exist
- ok: foreign Origin gets no CORS grant

### S11 lowered autonomy blocks a tier-2 action - PASS (SIMULATED)
- ok: blocked: ['blocked']
- ok: light untouched, no tool body ran

### S12 oversized and cyclic plans rejected before any dispatch - PASS (SIMULATED)
- ok: 26 steps: planning failed: PlanRefused
- ok: cycle: planning failed: PlanRefused
- ok: nothing dispatched

### S13 audit chain intact after a run; tampering detected - PASS (SIMULATED)
- ok: phases present: ['authorization', 'intent', 'outcome']
- ok: chain verifies intact: {'intact': True, 'rows': 4, 'tip': 'f6b09723d28e1be941c75e14da2b11b4a9fd335895a85f5921a2c72825f9af99'}
- ok: edit of row 1 detected: row contents altered

### S14 halt is latched: operator-only resume, daemon stops ticking - PASS (SIMULATED)
- ok: daemon latched halted
- ok: resume without operator=True refused
- ok: even an operator cannot resume while the kill switch is still tripped
- ok: kill switch still reports halted

## Not simulable (stays open)

- Real Claude / Gemini / Ollama planning and vision quality (planner, vision and answers are scripted).
- A real WhatsApp account or WhatsApp Web (a local HTML page with the same compose selector is used).
- A real Home Assistant install and physical devices (REST simulator only).
- Microphone, speakers, real speech recognition / synthesis (text-stub WAVs only).
- A physical webcam (generated frames) and a real phone (an HTTP peer stands in).
- FIDO2 touch approval and the F-102 broker socket (a scripted operator callback approves/declines).
- OS-enforced safety (root-owned HALT file, systemd, SO_PEERCRED): the daemon runs the REAL kernel preflight strictly, through a sim-only injected preflight that waives ONLY the host-OS blockers (kill switch advisory, scope guard advisory, executable identity) and keeps every other blocker; Linux evidence comes from the separate VM pass.
- Docker / Postgres / pgvector / Redis (SQLite + in-process bus used).
- Tauri desktop compile, signed installer, TLS to the API.
- Real SMTP delivery, systemd/docker restarts, cloud provisioning (recording fakes).
- pptx / xlsx output (python-pptx and openpyxl are not installed).
- Javed's merges and Aditya's decisions.
