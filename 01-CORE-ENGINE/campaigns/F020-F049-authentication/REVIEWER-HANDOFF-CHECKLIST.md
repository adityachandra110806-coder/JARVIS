# External Security Reviewer — Handoff Checklist

**Purpose of this file**: a short, scannable companion to `EXTERNAL-SECURITY-REVIEW-BRIEF.md`
(the full package). This file organizes what is already in the brief into a checklist —
it introduces no new technical claims, design content, or findings of its own. Prepared
per Council ruling SS183 and the Human Principal's own instructions; assembling this
checklist is a packaging step, not a review, and no AI has attempted the review it
describes.

**This document does not select, contact, or commission a reviewer.** That decision and
action belong to the Human Principal.

---

## 1. What the reviewer is being asked to review

The JARVIS trusted-controller-service design: an isolated OS process/account (separate
from the ordinary JARVIS process) intended to hold and grant autonomous-authority raises
in a way that survives a fully compromised ordinary JARVIS process. Two documents
together constitute "the design":

- `G0-implementation-design-controller.md` — the main architecture document (trust
  boundary, autonomy-raise protocol, database separation, publication protocol,
  adversarial test matrix).
- `SS177-package-resolution-report.md` — authoritative over the main document wherever
  they overlap; covers four mechanisms in more depth, backed by real (but
  provenance-disclosed) executable experiments.

Both are reproduced in full inside `EXTERNAL-SECURITY-REVIEW-BRIEF.md` (Parts 3 and 4).

## 2. The threat model (do not weaken or strengthen it)

**The ordinary JARVIS process may be fully compromised and attacker-controlled.**
The governing question: can that compromised process cause itself to gain, retain,
forge, replay, substitute, or indirectly obtain autonomous authority from the trusted
controller — through lifecycle, transport, identity, persistence, race-condition, or
recovery behavior?

## 3. The four held mechanisms/packages

1. **Peer-to-polkit transport** — how the controller authenticates a request to polkit
   using the requesting process's real identity (pidfd-based), not a spoofable one.
2. **Daemon identity / trusted registration** — how the controller establishes and
   maintains its own trusted identity with polkit across restarts, and how it
   distinguishes a legitimate re-registration from an attacker's.
3. **Transaction / attempt-lifecycle** — the SQLite-backed state machine governing an
   in-flight authorization attempt: creation, commit, cancellation, expiry, crash
   recovery, concurrent attempts.
4. **Migration quiescence** — how the controller proves a cgroup/service subtree is
   fully drained (no live JARVIS processes) before treating a migration/cutover as safe.

## 4. Specific unresolved questions (per Council's SS183 ruling — not exhaustive, see brief Part 5.3 for full detail)

- **Package 1**: real Subject construction tied to a real `CheckAuthorization` call has
  never been exercised end-to-end against a real polkitd. Descriptor ownership/cleanup
  across failure paths, dead-process pidfd behavior, and cancellation-transport
  correctness are open.
- **Package 2**: no working process-identity-comparison mechanism has been verified to
  close the race it claims to close. Registration-validity treats an unchanged
  `systemd` `ActiveState` as sufficient evidence against a newly restarted polkit
  instance — Council said this is not proven. Runtime credentials and the
  protected-presentation (interactive-prompt) mechanism are undecided.
- **Package 3**: the "consolidated" transaction algorithm had a real schema/column
  mismatch and an incomplete error-cleanup branch on Council's last direct inspection.
  The generation-CAS mechanism doesn't by itself bound overlapping in-flight attempts.
  Full lifecycle (cancellation, ack failure, late callbacks, terminal-state retention,
  cleanup) is incompletely specified.
- **Package 4**: the core `cgroup.events`/`populated` claim has sound reasoning but its
  own demonstrating experiment has twice been shown flawed (observer contamination,
  then a `systemd` `ExitType=main` teardown bug) on Council's own inspection. The
  broader quiescence protocol (legacy-consumer discovery, no-subgroup-escape boundary,
  the true recovery-relevant unit set, an admission barrier against repopulation) is
  still open.

## 5. Evidence/documents to inspect

- `EXTERNAL-SECURITY-REVIEW-BRIEF.md` (this brief) — self-contained; start here.
- If deeper history is wanted: `HANDOVER.md` sections `## SS157` through `## SS190` (the
  full governance record — architecture selection, five independent-review rounds, six
  Council-direct verification rounds, four real experiments, the SS183 hold ruling, a
  supplemental AI assessment recorded at SS189, and SS190's confirmation of the hold).
- `experiments-SS177/` — the actual experiment scripts and their provenance-disclosed
  logs, if the reviewer wants to inspect or independently re-run them.
- `ASTRA-TRANSMITTAL-SUPPLEMENT.md` plus the `ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md`
  it attaches — a separate, AI-generated (Codex/`gpt-6-astra`) technical assessment
  provided as supplemental input only, per Council ruling SS190. It does not substitute
  for this review and its findings should be independently verified, not taken on trust —
  same standard as everything else in this package (see §8 below).

## 6. What constitutes a useful finding

Per finding, state explicitly: **ID; Severity** (CRITICAL/HIGH/MEDIUM/LOW); **Category;
exact design section/mechanism affected; concrete attack or failure scenario; why the
mechanism fails or remains uncertain; evidence or authoritative basis; required
clarification or correction; and whether the issue is a genuine security defect, an
architectural gap, an implementation dependency, or an unverified claim.** A finding
that says a mechanism "seems risky" without a concrete scenario and a basis is not
actionable — the brief's own Part 1 (reviewer instructions) spells this out in full.

## 7. What evidence the reviewer should provide

- Citations to authoritative Linux/systemd/polkit/D-Bus/SQLite behavior for any claim
  about how a real mechanism behaves — not assertion alone.
- For each of the four held mechanisms, one of: **technically correct**, **technically
  incorrect**, or **cannot currently be verified**.
- Concrete race/attack scenarios for at least the nine categories the brief's Part 1
  lists (trust boundary, autonomy-raise protocol, polkit/D-Bus/GDBus, systemd
  lifecycle/cgroups, persistence/databases, publication/handoff, recovery/failure,
  concurrency/races, privilege boundaries).
- Exactly one final disposition: **NO MATERIAL BLOCKER IDENTIFIED**, **CORRECTIONS
  REQUIRED**, **FUNDAMENTAL DESIGN ISSUE**, or **INSUFFICIENT EVIDENCE** (definitions in
  brief Part 1) — not a subjective score or a bare "looks fine."

## 8. What the reviewer should explicitly NOT assume

- That extensive prior review history (five independent-review rounds, six Council
  verification rounds) is itself evidence of correctness — Council's own SS183 ruling
  explicitly rejected that inference and is why this external review exists at all.
- That any "Experimentally observed" label in `SS177-package-resolution-report.md` is
  reliable without independent re-derivation — Council's own review caught real
  overclaims under exactly that label more than once, including a claimed fix that was
  itself later shown wrong.
- That the absence of an immediately-obvious bypass means a mechanism is secure.
- That anything in the brief authorizes them to implement, modify, deploy, or install
  anything, or to treat this as authorization to activate JARVIS.

## 9. How findings should be returned for Council disposition

1. The reviewer returns their findings (per §6/§7 above) to the Human Principal, in
   whatever form the Principal and reviewer agree on.
2. The Human Principal — not the Director, not any AI — decides how and when to bring
   those findings back into this repository's governance chain.
3. From there, the established chain resumes: **findings → Council ruling → corrections
   (if required) → independent verification → Council closure** — with no further
   AI-driven design iteration on this campaign authorized except by a fresh, explicit
   Council ruling that reopens it. Per SS183: if no reviewer is found, the campaign
   simply stays held — that is not, by itself, grounds to resume AI correction.

---

*This checklist introduces no new technical or architectural content. It was assembled
by organizing content already present in `EXTERNAL-SECURITY-REVIEW-BRIEF.md` and
`HANDOVER.md`'s SS157–SS183 record. No AI has attempted the review it describes.*
