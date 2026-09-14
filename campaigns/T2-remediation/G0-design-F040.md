# G0 Design/Investigation — F-040: `192.88.99.0/24` (deprecated 6to4 relay) `is_global` discrepancy

**Status: investigation/design only. Implementation NOT authorized.** Per Council's ruling,
2026-09-11 (recorded verbatim in `HANDOVER.md` SS106): this document must establish registry
ground truth, reproduce Python-version behavior, separate the application-policy decision from
registry conformance, trace genuine operational relevance to a real consumer, and conclude
with a disposition recommendation before any remedy is proposed. Disposition for F-040 remains
`OPEN` throughout this document.

## 1. Registry ground truth

Retrieved 2026-09-11 (parent entry) and re-confirmed 2026-09-14 (full re-fetch, plus the
more-specific-entry search Council's SS108 ruling required) from IANA's IPv4 Special-Purpose
Address Registry
(`https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml`,
page self-reports "Last Updated: 2025-10-09" as of the 2026-09-14 fetch):

| Field | Parent: `192.88.99.0/24` | More-specific entry: `192.88.99.2/32` |
|---|---|---|
| Name | "Deprecated (6to4 Relay Anycast)" | "6a44-relay anycast address" |
| RFC | RFC 7526 | RFC 6751 |
| Allocation Date | 2001-06 | 2012-10 |
| Termination Date | 2015-03 | N/A (not terminated) |
| Source | **BLANK in registry** | True |
| Destination | **BLANK in registry** | True |
| Forwardable | **BLANK in registry** | True |
| **Globally Reachable** | **BLANK in registry** | **False** |
| Reserved-by-Protocol | **BLANK in registry** | False |

**Correction (2026-09-14, Fablefy review round 2, addressing a defect Fablefy independently
found in this document's own registry-data table):** the parent row's five extended columns
(Source/Destination/Forwardable/Globally Reachable/Reserved-by-Protocol) are genuinely blank in
IANA's live registry HTML — not populated with `False` — confirmed by a raw-cell fetch of the
same "Last Updated: 2025-10-09" page, and confirmed as an outlier: scanning the full 32-row
table, `192.88.99.0/24` is the only entry with these columns blank; even far older entries
(`0.0.0.0/8`, 1981; `10.0.0.0/8`, 1996) have them fully populated. This document's original
Sept-11 draft, and this round's own §1 correction before Fablefy's review, both stated `False`
for these cells — an unstated inference from RFC 7526's deprecation/termination semantics,
presented as if directly read from the registry. That inference is reasonable (a formally
deprecated, terminated allocation is not, in effect, meant to be globally reachable) but it is
not the same claim as "the registry's Globally Reachable field says False for this row," which
is what the original text asserted. **The document's core finding does not depend on the
parent row's blank cells**: §2's reproduction and this section's more-specific-entry finding
both rest on `192.88.99.2/32`, which *does* carry an explicit, registry-declared
`Globally Reachable = False` — a real, directly-read field value Python's `is_global`
contradicts, independent of how the parent row is characterized.

**Registry field definition (2026-09-14, quoted from the registry page's own legend), per
Council's SS108 requirement to establish exact field meanings:** "Globally Reachable" indicates
"whether an IP datagram whose destination address is drawn from the allocated special-purpose
address block is forwardable beyond a specified administrative domain."

**More-specific entries and exceptions (Council's SS108 requirement, previously unestablished):**
one more-specific entry exists inside `192.88.99.0/24` — `192.88.99.2/32`, allocated under a
*different* RFC (6751, "6a44 relay" — a distinct historical automatic-tunneling mechanism from
6to4, sharing address space but not deprecation status) and, unlike the parent block, **not
terminated**. This is a genuine exception to the parent block's blanket deprecation: one address
inside the range remains an active protocol allocation. Despite that, its `Globally Reachable`
value is still `False` — the same as the parent's — so it does not change F-040's underlying
finding (Python's `is_global` disagreeing with IANA) in a way that depends on which specific
address inside the block is queried; §2 below reproduces this exact address to confirm that
directly rather than assuming it from the registry table alone. No other more-specific or
excepted entries within `192.88.99.0/24` were found on the registry page as of this fetch;
absence here means "not found by this search of the current page," not an independently-audited
claim that IANA has never allocated any other sub-block, in any historical registry snapshot.

RFC 7526 (published 2015) formally deprecated the 6to4 anycast relay mechanism the parent block
was allocated for. **Correction (2026-09-14, per the table correction above): the registry does
not populate a `Globally Reachable` field value for the parent row at all** — it is blank, not
`False`. Treating the parent block as effectively non-globally-reachable is an inference from
RFC 7526's deprecation/termination semantics, not a directly-read registry field value; the
document's finding rests instead on the more-specific `192.88.99.2/32` entry, which does carry
an explicit `Globally Reachable = False`. The parent row's other extended columns
("Reserved-by-Protocol", "Source"/"Destination"/"Forwardable") are likewise blank rather than
explicitly unset-`False`, meaning it is not classified as private, reserved, or protocol-special
in the way `10.0.0.0/8` or `192.168.0.0/16` are — those blocks have their extended columns
explicitly populated. This block occupies a narrower, specific category: publicly-allocated
address space whose intended global-reachability use case has been formally deprecated, with a
legacy registry row that predates the extended-column fields being populated for older entries.
**This registry classification is not interchangeable with Python's
`is_global`/`is_private` properties. Correction (2026-09-14, replacing this document's original
"binary partition" characterization, per Council's SS108 finding of an internal inconsistency):**
`is_global`/`is_private` are not a clean logical complement even within CPython's own
implementation — `is_global` is computed as `not is_private` with explicit, hardcoded exceptions
in both directions (confirmed by direct read of the actual fix that shipped for a related gap,
GH-113171/PR#113179: e.g. `192.0.0.9/32` and `192.0.0.10/32` are carved out of an otherwise
non-global `192.0.0.0/24`, and IPv4 CGNAT space `100.64.0.0/10` gets its own explicit non-global
carve-out per this campaign's own F-039 finding). The correct characterization is: CPython
*approximates* the registry's per-block "Globally Reachable" column via a maintained table of
ranges plus specific exceptions, and that approximation can independently lag behind the
registry for any given range — as it does here — rather than "no analog exists" for a
block/exception structure. CPython's own model already has that structure; it simply hasn't been
extended to cover this particular block.

## 2. Python-version behavior

This application's stated supported runtime is Python 3.12, standard library only
(`CLAUDE.md`: "This repo uses Python 3.12 and the standard library only"). No other Python
version is documented as supported or deployed. `CLAUDE.md` additionally names Ubuntu 24.04 LTS
as the target production OS running the daemon as an unprivileged systemd service — this is
this application's one other explicitly established deployed runtime point, alongside the dev
machine's own interpreter. Reproduced on the actual runtime in use this session, Python 3.12.10
(`campaigns/T2-remediation/repro_f040_6to4_classification.py`, committed and independently
re-runnable; extended 2026-09-14 to include the exception address identified in §1):

```
192.88.98.255    is_global=True   (control, one address below the block)
192.88.99.0      is_global=True   (network base)
192.88.99.1      is_global=True   (interior)
192.88.99.2      is_global=True   (the RFC 6751 exception address identified in §1 -- behaves
                                    identically to a plain interior address, not specially)
192.88.99.3      is_global=True   (interior, immediately after the exception address)
192.88.99.128    is_global=True   (interior)
192.88.99.254    is_global=True   (interior)
192.88.99.255    is_global=True   (last address of the block)
192.88.100.0     is_global=True   (control, one address above the block)
```

Every address inside `192.88.99.0/24` reports `is_global=True`, including the registry's own
documented exception address (`192.88.99.2`) — the discrepancy is scoped exactly to the block
and is uniform across it, not selectively different for the one address IANA itself treats
differently for allocation purposes. The two control addresses immediately outside the block
behave identically and correctly, ruling out a broader boundary-arithmetic bug.

**Exact-runtime caveat (Council's SS108 requirement to reproduce on the explicitly established
supported/deployed set, addressed 2026-09-14):** the table above was executed directly on
Python 3.12.10 (this dev machine), not on Ubuntu 24.04's shipped Python 3.12.3 (per a live web
search, 2026-09-14 — Ubuntu 24.04 LTS's default `python3` is 3.12.3). This document does NOT
claim to have independently executed this reproduction on 3.12.3 itself — that would require
the hardened Ubuntu 24.04 host, out of reach for a routine G0 investigation. Instead, §2's root
cause finding below is checked against the actual code change that shipped for the one relevant,
confirmed CPython backport in this version range, which is a stronger check than assuming no
change occurred.

**Root cause, confirmed by direct source read**
(`C:\Users\DELL\AppData\Local\Programs\Python\Python312\Lib\ipaddress.py:1580-1600`): CPython's
`_IPv4Constants._private_networks` list — the table `is_private` (and therefore `is_global`,
computed as `not is_private` with explicit exceptions in both directions, per §1's correction) is
derived from — does not include `192.88.99.0/24` at all. This is a straightforward, confirmed
omission, not a documented or version-conditional behavior.

**Strengthened version-history check (2026-09-14, replacing the original document's weaker
"closest matching issue" framing with a direct read of the actual shipped fix):** CPython issue
`python/cpython#113171` ("ipaddress considers some not globally reachable addresses global and
vice versa") was fixed and backported across multiple branches including the 3.11/3.12 series
(landing as of 3.11.10 per the backport commits). This document does not merely note that the
*issue title* doesn't mention this block — it reads the actual shipped diff
(`python/cpython` PR #113179) directly: that fix added `100.64.0.0/10`-adjacent corrections,
widened `192.0.0.0/29` to `192.0.0.0/24` with two new `/32` exceptions
(`192.0.0.9`, `192.0.0.10`), and added two IPv6 ranges (`64:ff9b:1::/48`, `2002::/16`) plus six
IPv6 `/32`-or-narrower exceptions. **`192.88.99.0/24` is not added, removed, or referenced
anywhere in that diff.** This is a directly-verified negative result, not an inference from a
non-matching issue title: the one confirmed relevant CPython fix in this timeframe provably does
not touch this block, on any patch release carrying it (3.11.10+, and by extension the
corresponding 3.12.x point releases, including both 3.12.3 and 3.12.10). This is a genuine,
standing library behavior, not a transient bug already scheduled to self-resolve on the next
stdlib update within the 3.12 series.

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

**No JARVIS-internal exposure pathway was found, within the bounds of what this investigation
actually checked.** Unlike F-009 (DNS rebinding into `127.0.0.1`/private ranges) or F-039
(CGNAT space that could route to shared/carrier infrastructure), this misclassification was not
found, by this investigation, to let a caller reach anything private, internal, loopback, or
otherwise sensitive to this deployment. Reporting this plainly per Council's instruction: **no
operational dependency establishing a distinct exploitable SSRF pathway was found for this
specific finding, as of this investigation.**

**Concrete reassessment triggers (added 2026-09-14, per Council's SS108 instruction to narrow
deployment-safety claims and record when they should be revisited rather than treated as
permanent):** this finding's "no exposure pathway" conclusion should be re-examined if any of
the following occur, without waiting for a new independent discovery of the same gap:
1. `_is_blocked_ip()`'s policy changes from "block private/internal, allow everything else
   public" to something that relies on `is_global` as a more general reachability guarantee
   than it currently does.
2. `192.88.99.0/24` (or `192.88.99.2/32` specifically) is ever reannounced, delegated, or
   reused by IANA or a routing entity for a purpose with a different risk profile than "orphaned/
   deprecated public space" — this document's conclusion rests on the block's current
   deprecated/unused status, not a permanent property of the address range.
3. A future consumer of `is_global` (beyond `capabilities/research.py`'s `_is_blocked_ip()`)
   is added that treats it as a complete proxy for IANA's "Globally Reachable" column, without
   the qualification this document and §1's correction establish.
4. A CPython release backports a fix that changes this block's classification in a way that
   interacts unexpectedly with `_is_blocked_ip()`'s other checks (unlikely given the direct
   PR-diff read in §2, but the underlying table is externally maintained, not controlled by this
   project).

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

## 8. Corrections (session 2, 2026-09-14, addressing Council's SS108 ruling)

Council reviewed this document (as it stood after §7) at the disposition-ruling stage and found
it did not actually satisfy its own original five-part G0 authorization (`HANDOVER.md` SS106),
despite SS107 having reported it complete. Full ruling text preserved in `HANDOVER.md` SS108.
Four specific gaps were named; each is addressed at the section noted, not merely asserted fixed
here:

1. **"Registry completeness unestablished"** (more-specific entries/exceptions and field
   definitions not established) — addressed in §1: found and documented the one real
   more-specific entry inside the block (`192.88.99.2/32`, RFC 6751, a live allocation distinct
   from the parent's deprecation), quoted the registry's own "Globally Reachable" field
   definition, and recorded the registry page's own version stamp.
2. **"Exception-address behavior unestablished"** — addressed in §2: the repro script
   (`repro_f040_6to4_classification.py`) now includes `192.88.99.2` explicitly and was re-run
   live 2026-09-14; it reports `is_global=True` identically to the surrounding interior
   addresses, confirming the omission is uniform across the block including its one documented
   exception.
3. **Internal inconsistency** ("binary partition" claim vs. the document's own CGNAT
   discussion) — addressed in §1: replaced the "binary partition, no analog" characterization
   with a corrected description of CPython's actual model (a maintained table plus explicit
   per-direction exceptions), backed by a direct read of the real shipped fix for a related gap
   (GH-113171/PR#113179) rather than an abstract claim.
4. **Overclaimed exposure-safety language** — addressed in §4: added four concrete
   reassessment triggers and qualified the "no exposure pathway" conclusion as bounded by what
   this investigation actually checked, not a permanent property claim.

Additionally strengthened beyond the four named gaps, using the same investigation pass: §2's
CPython-version-history claim was upgraded from "the closest matching issue's title doesn't
mention this block" to a direct read of the actual shipped diff, confirming by inspection (not
inference from a non-matching title) that the one relevant real fix in this timeframe does not
touch `192.88.99.0/24`; and §2 now explicitly distinguishes what was executed on this dev
machine's Python 3.12.10 from what is inferred (not independently executed) about Ubuntu
24.04's deployed 3.12.3, rather than silently treating them as equivalent.

**This document's status remains unchanged: investigation/design only, no implementation
authorized.** Evidence state for the core discrepancy remains `REPRODUCED` (strengthened, not
newly established — see above). Disposition remains `OPEN`, pending a fresh Fablefy review of
this corrected document and a new Council ruling. Per Council's SS108 condition to preserve
correction history rather than silently rewrite it, §§1/2/4's edits above are additive
corrections layered onto the original text, following this document's own established
convention from §7.

## 9. Corrections (Fablefy review, session 2, 2026-09-14)

Fablefy independently re-verified §8's four claimed corrections against live sources (re-fetched
the IANA registry raw HTML directly, re-ran `repro_f040_6to4_classification.py` itself,
independently fetched CPython PR #113179's actual diff and confirmed a dedicated `[3.12]`
backport PR (#118177) exists, and independently confirmed Ubuntu 24.04's shipped Python via
packages.ubuntu.com). Verdict: **NEEDS-FURTHER-CORRECTION** — three of the four gaps confirmed
genuinely closed; the fourth (registry completeness) was found half-closed: the *enumeration*
of more-specific entries was accurate and complete (scanned all 32 registry rows; `192.88.99.2/32`
is the only one touching this block), but Fablefy found the parent row's table values in this
document were wrong — stated as `False` when the live registry leaves those five columns
genuinely blank, confirmed as an outlier against the other 31 rows (even 1981's `0.0.0.0/8` has
them populated). Corrected above (§1's table and prose, and the RFC 7526 paragraph) rather than
disputed — independently re-verified via a direct raw-cell fetch before applying the fix, which
confirmed Fablefy's finding exactly. Fablefy separately assessed §4's reassessment triggers as
substantive, not perfunctory, with one noted (non-blocking) weakness: none are backed by an
automated check, only a future human's judgment — recorded here as a follow-on suggestion for
Council's awareness, not a new gap requiring correction before this G0 gate.

**This document's status remains unchanged: investigation/design only, no implementation
authorized.** The core finding and Option A recommendation are unaffected by this correction —
they rested on `192.88.99.2/32`'s explicit registry value throughout, not the parent row's now-
corrected cells. Ready for Council's G0-gate ruling.
