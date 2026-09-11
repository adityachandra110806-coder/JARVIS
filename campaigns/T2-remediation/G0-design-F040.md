# G0 Design/Investigation — F-040: `192.88.99.0/24` (deprecated 6to4 relay) `is_global` discrepancy

**Status: investigation/design only. Implementation NOT authorized.** Per Council's ruling,
2026-09-11 (recorded verbatim in `HANDOVER.md` SS106): this document must establish registry
ground truth, reproduce Python-version behavior, separate the application-policy decision from
registry conformance, trace genuine operational relevance to a real consumer, and conclude
with a disposition recommendation before any remedy is proposed. Disposition for F-040 remains
`OPEN` throughout this document.

## 1. Registry ground truth

Retrieved 2026-09-11 from IANA's IPv4 Special-Purpose Address Registry
(`https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml`):

| Field | Value |
|---|---|
| Address Block | `192.88.99.0/24` |
| Name | "Deprecated (6to4 Relay Anycast)" |
| RFC | RFC 7526 |
| Allocation Date | 2001-06 |
| Termination Date | 2015-03 |
| Source | False |
| Destination | False |
| Forwardable | False |
| **Globally Reachable** | **False** |
| Reserved-by-Protocol | False |

RFC 7526 (published 2015) formally deprecated the 6to4 anycast relay mechanism this block was
allocated for, and IANA's registry has recorded it with `Globally Reachable = False` since that
termination date. Registry "Globally Reachable" is a distinct field from "Reserved-by-Protocol"
or "Source"/"Destination"/"Forwardable" — none of which are set, meaning this block is not
classified as private, reserved, or protocol-special in the way `10.0.0.0/8` or
`192.168.0.0/16` are. It occupies a narrower, specific category: publicly-allocated address
space whose intended global-reachability use case has been formally deprecated. **This
registry classification is not interchangeable with Python's `is_global`/`is_private`
dichotomy**, which is a binary partition with no analog for "allocated, not private, but no
longer intended to be globally reachable."

## 2. Python-version behavior

This application's stated supported runtime is Python 3.12, standard library only
(`CLAUDE.md`: "This repo uses Python 3.12 and the standard library only"). No other Python
version is documented as supported or deployed. Reproduced on the actual runtime in use this
session, Python 3.12.10 (`campaigns/T2-remediation/repro_f040_6to4_classification.py`,
committed and independently re-runnable):

```
192.88.98.255    is_global=True   (control, one address below the block)
192.88.99.0      is_global=True   (network base)
192.88.99.1      is_global=True   (interior)
192.88.99.128    is_global=True   (interior)
192.88.99.254    is_global=True   (interior)
192.88.99.255    is_global=True   (last address of the block)
192.88.100.0     is_global=True   (control, one address above the block)
```

All five addresses inside `192.88.99.0/24` report `is_global=True`; the discrepancy is scoped
exactly to the block (the two control addresses immediately outside it behave identically and
correctly, ruling out a broader boundary-arithmetic bug).

**Root cause, confirmed by direct source read**
(`C:\Users\DELL\AppData\Local\Programs\Python\Python312\Lib\ipaddress.py:1580-1600`): CPython's
`_IPv4Constants._private_networks` list — the table `is_private` (and therefore `is_global`,
computed as `not is_private` with a separate carve-out for `100.64.0.0/10`, per this
campaign's own F-039 investigation) is derived from — does not include `192.88.99.0/24` at
all. This is a straightforward, confirmed omission, not a documented or version-conditional
behavior: CPython's `ipaddress` module's private-ranges table has simply never incorporated
this specific 2015 deprecation. A targeted search of CPython's own issue tracker
(`python/cpython#113171`, "ipaddress considers some not globally reachable addresses global
and vice versa" — the closest matching known issue) confirms active, ongoing work correcting
several `is_global`/`is_private` special-purpose-registry mismatches in recent CPython
versions, but that specific issue's tracked diff does not mention `192.88.99.0/24` — this
exact gap does not appear to be a currently-tracked, already-scheduled CPython fix as of this
investigation. This is a genuine, standing library behavior, not a transient bug expected to
self-resolve on the next stdlib update.

## 3. Application policy — presented for Council's decision, not decided here

`capabilities/research.py`'s `_is_blocked_ip()` (the sole consumer of `is_global` relevant to
this finding) implements a **block-private/internal, allow-everything-else** policy:

```python
def _is_blocked_ip(ip: "ipaddress._BaseAddress") -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    )
```

The `or not ip.is_global` clause (added by F-039's fix) exists to catch address classes that
are *neither* `is_private` *nor* `is_global` under Python's model — the CGNAT `100.64.0.0/10`
shared-address-space case F-039 found. `192.88.99.0/24` is a different shape of problem: it
*is* `is_global=True` under Python's model (so the `or not ip.is_global` clause does not catch
it), while IANA's own registry says it should not be treated as globally reachable.

Two genuinely distinct policy options exist, and this document does not choose between them —
that decision belongs to Council per its explicit instruction:

- **Option A — no blocklist change.** Leave `_is_blocked_ip()` as-is. Rationale: the policy's
  stated purpose (per its own name and the surrounding SSRF-prevention design established in
  F-009/F-039) is preventing `web_fetch` from reaching **JARVIS's own private/internal address
  space** — not from reaching every corner of the public internet a registry entry happens to
  flag as historically deprecated. `192.88.99.0/24` is not private or internal address space
  under any of the six other explicit checks; it is publicly-allocated space with a deprecated
  *intended use*, which is a materially different category from the private-network ranges
  this blocklist exists to stop.
- **Option B — add `192.88.99.0/24` to the blocklist as a one-off, defense-in-depth/
  registry-conformance measure.** Rationale: even though it isn't private address space, IANA
  explicitly says it should not be treated as globally reachable, and a security-focused
  blocklist arguably should track the authoritative registry's "Globally Reachable" column
  directly rather than relying on Python's own approximation of it — closing this specific,
  now-confirmed gap removes one instance of "the tool's own model of the internet disagrees
  with the authoritative source."
- **Option C — a systematic fix: maintain a local table mirroring IANA's full "Globally
  Reachable" registry column, rather than a one-off hardcoded range.** Rationale: §2 found
  this gap via a targeted, single-block investigation; there is no reason to believe
  `192.88.99.0/24` is the only IANA special-purpose entry Python's `_private_networks` table
  has never incorporated (the campaign's own F-039 investigation and the CPython issue tracker
  citation in §2 both point at other known mismatches, e.g. `100.64.0.0/10`, `192.0.0.0/24`
  sub-entries). Closing only this one block leaves the same class of gap open for the next
  IANA deprecation this stdlib table never catches up to. This option was implicit in this
  document's own §2 discussion ("without waiting for a broader `is_global` redesign") in its
  first draft, but not presented to Council as a formal, weighable choice — corrected here per
  Fablefy's review (`campaigns/T2-remediation/G1-review-T2-F040-G0.md`), which found the
  narrower framing unnecessarily limited Council's visible decision space. This option is a
  materially larger undertaking than B (it requires establishing and maintaining a table
  against a registry that itself changes over time, not a single boolean check) and was not
  investigated in depth here — flagged for Council's awareness, not fully scoped.

## 4. Genuine operational relevance

Traced the real consumer per Council's requirement: `capabilities/local_dispatcher.py`'s
`LocalDispatcher` wires `web_fetch` in as a genuine, `MissionRunner`-dispatched action (line
510-567, resolving the pre-existing F-C6-1 gap where this capability previously had zero
Authorization/Audit evidence), calling `fetch_and_extract(url, ..., allow_private_networks=
False)` — so `_is_blocked_ip()` is a live, operative control on a real dispatch path, not a
dormant or demo-only code path. This establishes that `web_fetch` genuinely exists and is
reachable through the gate sequence; it does not by itself establish that this specific
misclassification is exploitable.

**Concrete consequence of misclassification, examined:** a `web_fetch` call directed at an
address inside `192.88.99.0/24` would currently be **allowed** (not blocked) by
`_is_blocked_ip()`. What could an attacker (or a misbehaving planner) actually reach there?
`192.88.99.0/24` is publicly-allocated IPv4 space — it is not, and has never been, part of any
RFC 1918 private range, loopback, link-local, or CGNAT space that could route to JARVIS's own
internal network or a co-located private resource. Fetching an address in this block behaves,
from JARVIS's own network perspective, identically to fetching any other arbitrary public IPv4
address the tool is explicitly designed to allow — which is `web_fetch`'s entire intended
function as a research capability. The block being "deprecated" means the address space is
unlikely to have a live, legitimate 6to4-relay service listening there anymore (RFC 7526's own
termination note), so in the ordinary case a request to it most likely times out or reaches
whatever unrelated entity currently holds routing for that space (an "orphaned prefix" —
these can occasionally be reannounced by third parties in ways the original allocation didn't
intend, a general internet-routing hygiene concern, not a JARVIS-specific one). This is the
same category of exposure as fetching any other public IP whose current operator is unknown
and untrusted to the caller — a property `web_fetch` already accepts by design for the entire
rest of the public internet, not a new or distinct SSRF pathway into JARVIS's own
infrastructure.

**No JARVIS-internal exposure pathway was found.** Unlike F-009 (DNS rebinding into
`127.0.0.1`/private ranges) or F-039 (CGNAT space that could route to shared/carrier
infrastructure), this misclassification does not let a caller reach anything private,
internal, loopback, or otherwise sensitive to this deployment. Reporting this plainly per
Council's instruction: **no operational dependency establishing a distinct exploitable
SSRF pathway was found for this specific finding.**

## 5. Disposition — recommendation, not a final decision

Given §4's finding, this document's recommendation is: **Option A (no blocklist code change)
combined with an explicit documentation note**, rather than Option B or C. Rationale: the
evidence does not show this discrepancy creates a concrete SSRF exposure distinct from what
`web_fetch` already accepts by design; adding code to block one specific deprecated-but-still-
public /24 without a broader principled criterion for "which deprecated public ranges should
also be blocked" risks exactly the kind of narrow, unprincipled patch Council's earlier F-040
deferral ruling warned against ("Council does not authorize a blanket address-range policy
change on the strength of the current summary") — and Option C, while more principled than B,
is a materially larger undertaking not investigated in depth by this document, per §3's note.
A documentation-only remedy — a code comment near `_is_blocked_ip()` recording that Python's
`is_global` does not track every IANA special-purpose registry entry, with this specific block
named as a confirmed, known instance — would accurately disclose the limitation without an
unjustified code change.

This is a recommendation for Council's decision, not a self-authorization: per Council's own
instruction, "present the decision for Council approval," this document does not implement any
option. If Council disagrees with this reading of the operational-relevance evidence, believes
registry-conformance itself (independent of a concretely demonstrated exposure) is sufficient
justification for Option B, or wants Option C's systematic-table approach scoped as a
follow-on G0 given its broader value beyond this single finding, that is Council's call to
make.

## 6. Evidence-state update

F-040's evidence state moves from `CODE-READ-ONLY` to `REPRODUCED` (the classification
discrepancy itself, confirmed via direct IANA registry fetch and CPython source read,
independently re-runnable via `campaigns/T2-remediation/repro_f040_6to4_classification.py`).
Disposition remains `OPEN` — this document authorizes no code change and reaches no final
policy decision; that is reserved for Council.

## 7. Corrections (Fablefy review, 2026-09-11)

Fablefy independently re-verified every checkable claim in this document (re-fetched the IANA
registry itself, re-ran the repro script, independently read the CPython source and the cited
issue tracker, and independently confirmed the `web_fetch` dispatch wiring) and found no
factual errors or false citations. One scoping gap was found and corrected: §3's first draft
presented only two policy options (A: no change, B: add this one range to the blocklist), while
implicitly acknowledging a third, more systematic option ("without waiting for a broader
`is_global` redesign") only as a parenthetical aside rather than a formal, weighable choice —
unnecessarily narrowing Council's visible decision space. Corrected by adding Option C
(a systematic table mirroring IANA's full registry) as a named, explicit option in §3, and
updating §5's disposition recommendation to reference it. Full review write-up:
`campaigns/T2-remediation/G1-review-T2-F040-G0.md`.
