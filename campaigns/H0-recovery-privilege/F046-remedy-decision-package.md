# F-046 Remedy Decision Package

**Status: comparison and evidence only. No remedy is selected here.** Per the JARVIS A5
Finalization Campaign Order §6, this document compares the four nonbinding options recorded in
`campaigns/H0-recovery-privilege/G0-systemctl-privilege-F046.md` against the ten named dimensions,
so Council can make the actual selection. The Director explicitly declines to choose, including
declining to recommend the option that happens to be easiest to implement — per the order's own
instruction ("Do not let Claude choose this architecture merely because one option is easier to
implement").

## Options recapped (full detail in the G0 document)

- **A — documentation only.** No code/config change; disclose the gap plainly.
- **B1 — sudo-based grant, paired with relaxing `NoNewPrivileges=true` for the recovery path.**
  Requires the privileged action to run in a genuinely separate systemd unit (not a forked child of
  `jarvis.service` — a child would inherit `NoNewPrivileges`), triggered via an authorized D-Bus
  request from the confined daemon, with its own sudoers rule matching `RecoveryExecutor`'s exact
  argv (`systemctl <verb> -- <unit>`, including the health-check's `is-active` call).
- **C — polkit-based grant.** A `/etc/polkit-1/rules.d/` rule scoped to the `jarvis` account, the
  `org.freedesktop.systemd1.manage-units` action (or narrower), specific unit-name patterns, and an
  explicit verb restriction in the rule's own predicate. No code change to `RecoveryExecutor` —
  its existing, unmodified `systemctl` invocation already goes through D-Bus/polkit when not run as
  root.
- **D — retarget Stage 10's demo from Docker to a real systemd unit.** Not a privilege mechanism by
  itself — a verification-story fix, relevant as a companion to whichever of B1/C is chosen (or to
  A, if the goal is just to demonstrate the gap honestly), not a standalone remedy for the
  underlying privilege gap.

## Comparison

| Dimension | A (docs only) | B1 (sudo + relaxed confinement) | C (polkit) |
|---|---|---|---|
| **Least privilege** | Trivially satisfied (nothing granted) | Weak — a sudoers rule can be scoped narrowly, but relaxing `NoNewPrivileges` for an entire separate unit reintroduces general setuid-escalation capability for that unit's whole process tree, not just the one systemctl action | Strong — polkit rule can be scoped to specific unit-name patterns *and* specific verbs (per G0's finding #7 correction), with zero confinement relaxation anywhere |
| **Attack surface** | None added | Larger — a second systemd unit exists without `NoNewPrivileges`; any other exploitable path inside that unit's process (not just the intended systemctl call) becomes viable again if compromised | Minimal — no new process, no new setuid surface; only a policy file evaluated by the already-privileged, already-running `polkitd`, over the existing D-Bus channel `systemctl` already uses |
| **Privilege escalation risk** | None | Higher — sudoers misconfiguration is a well-known footgun class (wildcard arguments especially); even a correct rule reintroduces general setuid-based escalation *if* the separate unit is compromised by an unrelated vector | Low — the confined `jarvis` process never itself gains privilege; it only ever requests a specific, polkit-authorized action from the already-privileged `systemd` manager, per-call |
| **Operational reliability** | N/A (no function) | Good once correctly configured, but sudo+argv-exact-matching is fragile (G0's finding #5: a rule text mismatching the executor's real argv, e.g. a missing `--`, silently fails to apply — already caught once in this campaign) | Good — this is systemd/polkit's own standard mechanism for unprivileged callers needing bounded `systemctl` access; not a bespoke design |
| **Failure behavior** | Recovery actions fail closed (permission denial), now honestly documented rather than silently gapped | Clean once working; but two independent binaries (`sudo`, `systemctl`) and an extra D-Bus trigger hop each add a distinct failure mode to reason about | Clean — an unauthorized request is denied by `polkitd` with an unambiguous D-Bus error; one moving part (the existing `systemctl` invocation itself, unmodified) |
| **Auditability** | Failure is an ordinary `FAILED` `StepOutcome`, same as any other failure (already true) | `sudo` logs to syslog/journal (common `auditd` integration) in addition to JARVIS's own `AuditLog` — a real, independent OS-level trail | `polkitd` can log authorization decisions (including denials) in addition to JARVIS's own `AuditLog` — comparable independent trail |
| **`NoNewPrivileges` compatibility** | Trivial (nothing changes) | **Poor — this is the central problem with B1.** Requires carving an explicit exception into the confinement model for at least one component; the opposite of "compatible" | **Excellent — the entire point.** `jarvis.service`'s `NoNewPrivileges=true` stays untouched, no relaxation anywhere |
| **Recovery functionality** | **None** — the core drawback; A4/`RecoveryExecutor` remains non-functional against real system-scope services | Full, once correctly implemented | Full, once the policy exists — `RecoveryExecutor`'s *existing, unmodified* code already works this way |
| **Deployment complexity** | None | Higher — new separate unit file with its own confinement design, new sudoers file (exact-argv-matched, including the health-check's `is-active` call), new D-Bus trigger wiring/authorization for *that* — three new provisioning artifacts, each independently capable of misconfiguration | Moderate — one new provisioning artifact (a polkit rules file), but polkit rule authoring is a genuinely new mechanism for this repo (Stage 9/10 currently use only `sudoers` for everything) — needs its own from-scratch design and the same wildcard-footgun scrutiny, with no existing in-repo precedent to build from |
| **Containment if compromised** | Best possible (no new surface to contain) | Weaker — a compromised instance of the separate, non-confined unit is a genuine setuid-escalation-capable foothold, strictly worse than C | Strong — a compromised `jarvis` process gains only what the polkit rule explicitly authorizes (specific verb+unit combinations); zero setuid-escalation surface reintroduced anywhere |

## What this comparison does and doesn't establish

- **Recovery functionality is currently zero under every option except B1/C once correctly
  implemented** — Option A trades away the entire point of A4 for zero security cost; this is a
  real, disclosed tradeoff, not a hidden one.
- **On every security-relevant dimension where B1 and C differ, C comes out ahead** — this is a
  factual pattern in the comparison above, not a recommendation. C's disadvantage is unfamiliarity
  (no existing polkit precedent in this repo's provisioning story), which is a real, legitimate cost
  but is about *this repo's current tooling maturity*, not about the security properties of the
  mechanism itself.
- **This document does not attempt to quantify or weight these dimensions against each other** —
  that weighting (e.g., how much deployment-complexity cost is worth how much attack-surface
  reduction) is exactly the kind of security-posture tradeoff this campaign order reserves to
  Council, not the Director.
- **Option D is not a competing remedy** — whichever of A/B1/C Council selects, D should likely be
  considered as a companion fix (so the runbook's own verification story actually exercises the real
  code path), but that is itself a secondary question, not addressed further here.
- No implementation, configuration change, or repository modification has been made to produce this
  document.

## Disposition

**Awaiting Council's remedy ruling.** This document, plus the full G0 investigation
(`G0-systemctl-privilege-F046.md`), constitute the decision package. Per campaign order §6/§7: no
implementation may begin until Council selects a remedy and separately authorizes implementation of
exactly that remedy.
