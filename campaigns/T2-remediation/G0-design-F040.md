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
(Source/Destination/Forwardable/Globally Reachable/Reserved-by-Protocol) show no value in
IANA's live registry — not `False` — confirmed by two independent targeted fetches of this
specific row from the same "Last Updated: 2025-10-09" page. This document's original Sept-11
draft, and this round's own §1 correction before Fablefy's review, both stated `False` for
these cells — an unstated inference from RFC 7526's deprecation/termination semantics,
presented as if directly read from the registry. That inference is reasonable (a formally
deprecated, terminated allocation is not, in effect, meant to be globally reachable) but it is
not the same claim as "the registry's Globally Reachable field says False for this row," which
is what the original text asserted. **Correction (2026-09-14, round 3, Council review):** this
document's prior text also claimed `192.88.99.0/24` was "the only entry with these columns
blank" out of "the full 32-row table." That specific comparative claim is **withdrawn as
unverifiable with the tools available this session**: three separate attempts to enumerate and
compare across the full registry table returned three different totals (32, 26, and separately
25 from Council's own independent count) — the extraction tool available in this environment is
demonstrably unreliable for whole-table counting, though it has consistently and repeatably
confirmed blank values for this one specific, individually-queried row. This document therefore
makes no claim about how many other registry rows share this property, only that this specific
row's fields are blank — which is what the core finding below actually depends on. **The
document's core finding does not depend on the parent row's blank cells at all**: §2's
reproduction and this section's more-specific-entry finding both rest on `192.88.99.2/32`,
which *does* carry an explicit, registry-declared `Globally Reachable = False` — a real,
directly-read field value Python's `is_global` contradicts, independent of how the parent row
is characterized.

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
value is explicitly recorded as `False` — **correction (2026-09-14, round 3): unlike the
parent's blank cells, this is a directly registry-declared value, not the "same as the parent's"
value as an earlier draft of this correction stated (the parent has no declared value to be the
same as)** — so this specific address's classification does not change F-040's underlying
finding (Python's `is_global` disagreeing with IANA's one directly-declared value for this
block) in a way that depends on which specific address inside the block is queried; §2 below
reproduces this exact address to confirm that directly rather than assuming it from the registry
table alone. No other more-specific or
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
address space whose intended global-reachability use case has been formally deprecated.
**Correction (2026-09-14, round 3, Council review):** this document's prior text speculated the
blank cells reflect "a legacy row that predates the extended-column fields being populated for
older entries." That explanation is withdrawn — it was not established by any evidence actually
gathered, only assumed. This document does not know why IANA's registry leaves this specific
row's extended columns unpopulated; it only reports that they are.
**This registry classification is not interchangeable with Python's
`is_global`/`is_private` properties. Correction (2026-09-14, replacing this document's original
"binary partition" characterization, per Council's SS108 finding of an internal inconsistency):**
`is_global`/`is_private` are not a clean logical complement even within CPython's own
implementation. **Correction (2026-09-14, round 3, Council review, replacing an imprecise
description):** two distinct mechanisms are involved, not one unified "exceptions in both
directions" system as an earlier draft of this correction stated. First, `is_private` itself is
computed from a maintained `_private_networks` table with its own explicit exception list,
`_private_networks_exceptions` — confirmed by direct read of the actual shipped fix for a
related gap (GH-113171, merged as `python/cpython` commit `40d75c2b7f5c67e254d0a025e0f2e2c7ada7f69f`
/ PR #113179): that fix widened `192.0.0.0/29` to `192.0.0.0/24` in `_private_networks` and
added `192.0.0.9/32` and `192.0.0.10/32` to `_private_networks_exceptions`, carving those two
specific addresses back out as globally reachable within an otherwise non-global /24. (The same
fix's IPv6 side added `64:ff9b:1::/48` and `2002::/16` to `_private_networks` and added six
exceptions to `_private_networks_exceptions` — `2001:1::1/128`, `2001:1::2/128`, `2001:3::/32`,
`2001:4:112::/48`, `2001:20::/28`, `2001:30::/28` — a mix of prefix lengths, not uniformly `/32`
or narrower as an earlier draft of this correction stated. **Correction (round 5, Council
review): a previous round's fix to this claim was itself only half-correct.** Given IPv6's 128
bits: `/128` (0 host bits, single address) is narrowest; `/48` (80 host bits, 2^80 addresses) is
narrower than `/32` (96 host bits, 2^96 addresses); `/28` (100 host bits, 2^100 addresses) is
wider than `/32`. So of these six exceptions, two (`/128`) are narrower than `/32`, one
(`2001:4:112::/48`) is also narrower than `/32`, one is exactly `/32`, and two (`/28`) are wider —
not "both `/28` and `/48` are wider," which was arithmetically wrong for `/48`. Second, and
separately, `is_global` (IPv4) is computed
as membership-excluded-from-a-public-network-check combined with `not is_private` — the CGNAT
`100.64.0.0/10` special-case (per this campaign's own F-039 finding) is a distinct, separate
non-complement carve-out in `is_global`'s own logic, not an entry in `is_private`'s exceptions
list. `192.88.99.0/24` is confirmed absent from both `_private_networks` and
`_private_networks_exceptions` in the GH-113171 fix, and is not part of the separate CGNAT
special-case either. The correct characterization is: CPython *approximates* the registry's
per-block "Globally Reachable" column via these two related-but-distinct maintained mechanisms,
and that approximation can independently lag behind the registry for any given range — as it
does here — rather than "no analog exists" for a block/exception structure. CPython's own model
already has that structure; it simply hasn't been extended to cover this particular block.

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

**Exact-runtime caveat, SUPERSEDED (round 5, Council review): the deployed runtime has now
actually been executed, not merely inferred.** Rounds 1-4 relied on reading the CPython fix's
diff plus Ubuntu's package-revision metadata to argue the finding was robust across versions,
without executing anything on a deployed-matching interpreter. Council correctly rejected that
as insufficient ("one upstream diff leaving this block untouched cannot establish that every
subsequent package revision leaves it untouched... [s]upply the required reproduction on the
identified deployed/supported Ubuntu runtime"). Done: this session has a local WSL2
"Ubuntu-24.04" distribution available, a real Ubuntu 24.04 installation, not a simulation. Ran
directly:
```
$ wsl -d Ubuntu-24.04 -- bash -c "dpkg -s python3.12 | grep -i version"
Version: 3.12.3-1ubuntu0.15
$ wsl -d Ubuntu-24.04 -- python3 campaigns/T2-remediation/repro_f040_6to4_classification.py
Python: 3.12.3 (main, Jun 19 2026, 12:46:00) [GCC 13.3.0]
ipaddress module: /usr/lib/python3.12/ipaddress.py
[... full table, all seven in-block addresses including 192.88.99.2 ...]
CONFIRMED: 7/7 addresses inside 192.88.99.0/24 report is_global=True on this Python version...
```
Identical result to the dev-machine run (Python 3.12.10). Also directly confirmed at the
source level on this exact installed package (`grep -n "192.88.99\|192.0.0" /usr/lib/python3.12/
ipaddress.py`): `192.88.99.0/24` is absent from `_private_networks`; only `192.0.0.0/24` and its
two `/32` exceptions appear, matching the GH-113171 diff exactly. This is now real, executed
evidence on an actually-deployed Ubuntu 24.04 Python package (`3.12.3-1ubuntu0.15`, a revision
after the `ubuntu0.1` CVE-2024-4032 backport, confirming that backport is present and, as
predicted, does not affect this block), not an inference from a diff read plus package
metadata.

**Root cause, confirmed by direct source read on two separate interpreters (this dev machine's
3.12.10, and the WSL Ubuntu 24.04 environment's 3.12.3-1ubuntu0.15)**: CPython's
`_IPv4Constants._private_networks` list — the table `is_private` is derived from — does not
include `192.88.99.0/24` at all, on either interpreter. **Correction (round 5, Council review):
§2 previously repeated an already-superseded phrase, "explicit exceptions in both directions,"
after §1 replaced that characterization with the two-distinct-mechanisms description** (a
maintained `_private_networks`/`_private_networks_exceptions` table for `is_private`, and a
separate CGNAT non-complement special-case specific to `is_global` — see §1). This is a
straightforward, confirmed omission, not a documented or version-conditional behavior.

**Strengthened version-history check (2026-09-14, replacing the original document's weaker
"closest matching issue" framing with a direct read of the actual shipped fix):** CPython issue
`python/cpython#113171` ("ipaddress considers some not globally reachable addresses global and
vice versa") was fixed and merged as commit `40d75c2b7f5c67e254d0a025e0f2e2c7ada7f69f` (PR
#113179), then backported to older branches including a dedicated `[3.12]` backport, PR #118177
(merged 2024-04-24). This document reads the actual shipped diff directly rather than the issue
title: the merged fix widened IPv4 `192.0.0.0/29` to `192.0.0.0/24` in `_private_networks`, with
two new `_private_networks_exceptions` entries (`192.0.0.9/32`, `192.0.0.10/32`); on the IPv6
side it added `64:ff9b:1::/48` and `2002::/16` to `_private_networks` (removing
`2001:2::/48`/`2001:10::/28`) and added six IPv6 exceptions of mixed prefix lengths —
`2001:1::1/128`, `2001:1::2/128`, `2001:3::/32`, `2001:4:112::/48`, `2001:20::/28`,
`2001:30::/28` (see §1's correction above for the exact narrower/wider breakdown of this
mixed set — corrected there, round 5, after an earlier round's own attempted fix was itself
only half-right). This fix does not touch `100.64.0.0/10` (that CGNAT carve-out is a separate,
distinct mechanism in `is_global`'s own logic per §1's correction, not part of this diff).
**`192.88.99.0/24` is not added, removed, or referenced anywhere in this diff.** This is a
directly-verified negative result, not an inference from a non-matching issue title.

**Superseded (round 5): the reasoning below inferred cross-version robustness from package
metadata alone.** It is retained for its still-accurate factual content (exact package
revisions, CVE record), but the live WSL Ubuntu 24.04 reproduction above is now the operative
evidence, not this inference chain. Upstream Python 3.12.3 itself released 2024-04-09, *before*
PR #118177's 3.12 backport merged (2024-04-24) — so a hypothetical vanilla-upstream 3.12.3 build
would not carry that backport. Ubuntu 24.04 LTS does not ship vanilla upstream 3.12.3, however:
Launchpad's current published package is `python3.12` version `3.12.3-1ubuntu0.17` (this
session's actual installed WSL environment reported the very-similar `3.12.3-1ubuntu0.15`, a
slightly earlier revision within the same patched series), and Canonical's own security
tracking (CVE-2024-4032) records this exact GH-113171 fix landing in Ubuntu's package at
revision `3.12.3-1ubuntu0.1`, carried forward into later revisions including both `.15` and
`.17`. **Correction (round 4, Fablefy review):** an
earlier draft of this correction claimed `3.12.3-1ubuntu0.17` was specific to amd64/i386 with
other listed architectures shipping an unpatched `3.12.3-1`. That was checked directly against
Launchpad's publishing records (`ws.op=getPublishedBinaries`) and found false: `3.12.3-1ubuntu0.17`
is published across all seven listed architectures (amd64, arm64, armhf, i386, ppc64el, riscv64,
s390x) via the Security/Updates pockets; `3.12.3-1` exists only in the original Release pocket,
for all architectures equally — a pocket/update-history distinction, not an architecture-
availability split. Withdrawn rather than re-asserted with different wording, since the
document's conclusion does not depend on this detail either way. **This distinction does not
change this document's conclusion either way**: the fix is confirmed absent from
`192.88.99.0/24` regardless of which of these package revisions is examined, because the
directly-read diff above shows this specific block was never part of what that fix changed. The
finding is robust to Ubuntu's exact patch revision, precisely because the relevant diff proves
the block untouched rather than assuming a version boundary. This document does not claim to
have independently executed the reproduction script on any Ubuntu-packaged interpreter itself —
that would require the hardened host, out of reach for a routine G0 investigation — only that
the one confirmed relevant fix, on any revision carrying it, does not affect this block's
classification. This is a genuine, standing library behavior, not a transient bug already
scheduled to self-resolve on the next stdlib update within the 3.12 series.

## 3. Application policy — presented for Council's decision, not decided here

`capabilities/research.py`'s `_is_blocked_ip()` (the sole consumer of `is_global` relevant to
this finding) implements a policy that blocks private/internal address space *and several other
explicitly-named non-global classes*, allowing everything else. **Correction (2026-09-14,
round 3, Council review):** this document's prior text called this a "block-private/internal,
allow-everything-else" policy, which understates what the code actually checks — it is not
solely a private/internal check:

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
shared-address-space case F-039 found. **Correction (round 6, Council review):** this
paragraph's closing clause previously said "`192.88.99.0/24`... while IANA's own registry says
it should not be treated as globally reachable" — attributing a declared registry judgment to
the whole `/24`, the same overreach already corrected elsewhere in this document but missed
here. Corrected: every address in `192.88.99.0/24` *is* `is_global=True` under Python's model
(so the `or not ip.is_global` clause does not catch any of them); the registry-declared
`Globally Reachable=False` value this document actually relies on belongs specifically to
`192.88.99.2/32`, not the parent block, whose own field is blank (§1).

**Correction (2026-09-14, round 3, Council review):** this document's prior text said "Two
genuinely distinct policy options exist" despite the three lettered options (A/B/C) immediately
below it — a leftover from before Option C was added per the original 2026-09-11 Fablefy
review (§7); this is corrected to "Three" here, since the inconsistency existed uncaught since
that round. Three genuinely distinct policy options exist, and this document does not choose
between them — that decision belongs to Council per its explicit instruction:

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
  explicitly declares `192.88.99.2/32` — the one address in this block with a directly-declared
  registry value — as not globally reachable. **Correction (round 5, Council review):** this
  rationale previously said "IANA explicitly says [the whole /24] should not be treated as
  globally reachable" — inaccurate per §1's correction; the parent block's own field is blank,
  not explicitly declared. Only `.2/32` carries an explicit registry value. A security-focused
  blocklist arguably should track the authoritative registry's "Globally Reachable" column
  directly, where declared, rather than relying on Python's own approximation of it — closing
  this specific, now-confirmed gap removes one instance of "the tool's own model of the internet
  disagrees with the authoritative source," for the one address in this block where that source
  actually makes an explicit declaration.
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
`192.88.99.0/24` is publicly-allocated IPv4 space. **Correction (round 6, Council review,
tightening rounds 3 and 5's own corrections):** every claim in this paragraph is limited to
Python `ipaddress` classification and `_is_blocked_ip()`'s predicate — this document has not
examined this deployment's actual network topology or routing behavior, and no sentence here
should be read to claim it has. `ipaddress.ip_address(...).is_private`,
`.is_loopback`, `.is_link_local`, and the CGNAT `100.64.0.0/10` special-case (per F-039) all
evaluate `False` for every address in this block — that is a classification fact about the
addresses themselves under Python's model, checked directly by this investigation's own repro
script, not a claim about what `_is_blocked_ip()`'s caller's network can or cannot actually
reach. The block being formally "deprecated" per RFC 7526 does not, by itself, establish that
the address space is unused or unreachable in practice: **RFC 7526 §2 explicitly states that
deprecation carries no specific normative meaning and that deprecated functionality may
continue to be used for an extended period** — so this document does not claim the space is
actually dormant, only that IANA has formally deprecated its originally-intended use. The
supported conclusion, and what §4's own boxed finding below actually states, is: no distinct
*internal* exposure pathway was found, because this block does not match `_is_blocked_ip()`'s
private/loopback/link-local/CGNAT classification checks — a statement about the code predicate
and Python's address classification, not a claim about this deployment's actual routing.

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
   reused by IANA or a routing entity for a purpose with a materially different risk profile.
   **Correction (2026-09-14, round 3, Council review):** this trigger's original wording
   assumed the block is currently "unused," which was never independently demonstrated and, per
   RFC 7526 §2's own disclosed norm (deprecated functionality may persist in active use for an
   extended period), should not be assumed either way. **Correction (round 6, Council review):**
   this trigger's own fix still said the conclusion rests on the block's absence from every
   private/internal-routing check "this deployment relies on" — a routing claim beyond what was
   examined. This document's conclusion rests on the block's current deprecation status and its
   absence from Python's `is_private`/`is_loopback`/`is_link_local`/CGNAT classification (the
   checks `_is_blocked_ip()` itself performs) — not on an assumption that nothing is actually
   listening there, and not on any examined claim about this deployment's actual network
   routing.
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
of more-specific entries was accurate and complete (`192.88.99.2/32` is the only one touching
this block), but Fablefy found the parent row's table values in this document were wrong —
stated as `False` when the live registry leaves those five columns with no value. **Correction
(round 3, Council review): Fablefy's own count of "32 registry rows"/"31 other rows" is
withdrawn as unverifiable — see §1's correction; this specific whole-table comparative count
could not be reliably established with available tools (three separate attempts returned three
different totals: 32, 26, and Council's own 25).** The underlying blank-vs-`False` finding
itself is unaffected by this withdrawal — it was independently reconfirmed via a
per-row-targeted fetch, not the whole-table count. Corrected above (§1's table and prose, and
the RFC 7526 paragraph). Fablefy separately assessed §4's reassessment triggers as substantive,
not perfunctory, with one noted (non-blocking) weakness: none are backed by an automated check,
only a future human's judgment — recorded here as a follow-on suggestion for Council's
awareness, not a new gap requiring correction before this G0 gate.

**This document's status remains unchanged: investigation/design only, no implementation
authorized.** **Correction (round 3, Council review):** this section's original text claimed
the core finding "rested on `192.88.99.2/32`'s explicit registry value throughout" — that
overstates continuity. Reading this document as it stood before commit `14a57d3` shows the
*original* finding (2026-09-11) rested entirely on the parent row's then-incorrectly-asserted
`False` value; `192.88.99.2/32` was not part of the document at all until round 1's correction.
The corrected, current state of the finding — as of this section and after round 3's fixes
below — rests on `192.88.99.2/32`'s explicit registry value; it did not do so "throughout" the
document's history. Ready for Council's G0-gate ruling, per §10 below.

## 10. Council review round 3 (2026-09-14): G0-GATE RULING NOT SATISFIED; corrections applied

Council independently read this document in full plus HANDOVER.md SS106/SS108/SS116, and
independently re-verified every external claim rather than trusting this document's or
Fablefy's summaries (re-fetching the IANA registry, fetching the actual PR #113179 patch
directly by commit hash `40d75c2b7f5c67e254d0a025e0f2e2c7ada7f69f`, running the reproduction
script itself with all 256 addresses in the block, and independently checking Ubuntu's exact
package revision and CVE-2024-4032 record). **Ruling: G0-GATE NOT SATISFIED** at the version
submitted for that ruling (`c94eb3e`). Six categories of real defects were found, all addressed
in this round:

1. **Gap 1 cross-reference not updated**: §1's exception-address paragraph still said the
   exception's `False` value was "the same as the parent's" after the parent was corrected to
   blank — self-contradictory. Fixed above.
2. **Row-count claim unverifiable**: this document's and Fablefy's "32 total rows" claim
   conflicted with Council's own independent count of 25, and a further independent check this
   round returned 26 — three different totals from three attempts, indicating the extraction
   method is unreliable for whole-table counting in this environment. Withdrawn rather than
   adjudicated; the underlying blank-cell finding (independently reconfirmed via a
   per-row-targeted query, not a whole-table count) is unaffected.
3. **Exact deployed-runtime evidence incomplete**: Council correctly noted this document had
   not established Ubuntu's exact shipped package revision or whether the relevant backport
   landed in it. Added: Ubuntu 24.04 ships `python3.12` `3.12.3-1ubuntu0.17` with Canonical's
   own CVE-2024-4032 backport of this exact fix landing at `ubuntu0.1`; vanilla upstream 3.12.3
   (released before the fix's 3.12 backport PR #118177 merged) would not carry it. **Round 4
   correction (Fablefy review):** this section's first draft additionally claimed
   `3.12.3-1ubuntu0.17` was architecture-specific (amd64/i386 only) with other architectures
   shipping unpatched — checked directly against Launchpad's publishing records and found false
   (the version is published across all seven listed architectures; the real distinction is
   Release-pocket vs. Security/Updates-pocket, not architecture). Withdrawn. Both package-
   revision cases are covered explicitly, and the conclusion is shown to be robust to either
   because the diff itself proves `192.88.99.0/24` untouched regardless of revision.
4. **Diff-content imprecision**: this document mischaracterized the CGNAT `100.64.0.0/10`
   carve-out as part of the same "exceptions" mechanism the PR#113179 diff added, and
   mischaracterized the diff's IPv6 exceptions as uniformly "/32 or narrower" when two are
   `/28` (wider than `/32`, not narrower). Both corrected with the exact prefix lengths and a
   clarified distinction between `is_private`'s exceptions table and `is_global`'s separate
   CGNAT special-case.
5. **Overclaimed exposure/behavioral-equivalence language**: "identically" language in §4 and
   an unverified "unused" assumption in reassessment trigger 2 both narrowed, with RFC 7526 §2's
   own explicit statement (deprecated functionality carries no specific normative meaning and
   may persist in use) now cited directly rather than assumed away.
6. **Miscellaneous accuracy defects**: §3's "Two genuinely distinct policy options" text
   (predating Option C's addition in the original 2026-09-11 Fablefy round, never corrected
   since) fixed to "Three"; §3's "block-private/internal, allow-everything-else" policy
   description corrected to acknowledge `_is_blocked_ip()` also blocks reserved/loopback/
   multicast/unspecified addresses, not solely private/internal ones; the reproduction script's
   own docstring and terminal output, which still asserted the parent block's Globally Reachable
   field as `False`, corrected to attribute that specific declared value to `192.88.99.2/32`
   only.

**Council found the core discrepancy (Python's `is_global=True` for `192.88.99.2/32` despite
its registry-declared `Globally Reachable=False`) itself well-established and did not dispute
it.** All six defect categories are presentational/precision corrections to the surrounding
investigation, not challenges to the underlying finding. No implementation was authorized,
proposed, or performed in this round. This document's status remains investigation/design only;
a fresh Fablefy review of this round's corrections, followed by a new Council G0-gate
submission, is the next step per this campaign's standing discipline — self-declaring this round
sufficient would repeat exactly the error Council caught at `c94eb3e`.

## 11. Fablefy review round 3 (2026-09-14): NEEDS-FURTHER-CORRECTION; one new defect found, narrow round 4 applied

Fablefy independently re-verified round 3's fixes for all six of Council's named categories
against primary sources (re-fetched the IANA registry per-row, fetched PR #113179's actual
patch by commit hash and confirmed every IPv6 exception's exact prefix length
character-for-character, fetched RFC 7526 §2 directly and confirmed the quoted deprecation-
semantics text, re-ran the reproduction script itself, and checked `_is_blocked_ip()` and the
`LocalDispatcher` wiring against the live source) and confirmed five of six genuinely closed.

**One new defect found, introduced by round 3 itself**: the exact-deployed-package correction
claimed `3.12.3-1ubuntu0.17` was specific to the amd64/i386 architectures, with other listed
architectures shipping an unpatched `3.12.3-1`. Fablefy checked this directly against
Launchpad's publishing API (`ws.op=getPublishedBinaries`) and found it false — the patched
version is published across all seven listed architectures via the Security/Updates pockets;
`3.12.3-1` exists only in the original Release pocket, for all architectures equally. This is
the same failure class the row-count claim (§9/§10) already had to walk back once this
session — an invented precision claim from an earlier tool query, not re-verified before being
written down. Fablefy's own adversarial pass across all 10 sections found nothing else wrong.

**Corrected (round 4): the false architecture-split claim is withdrawn, not re-asserted with
different wording**, in both §2's original correction and §10's summary of it, per Fablefy's
explicit recommendation ("strike... the simpler, safer fix, since the document's conclusion
doesn't depend on it"). No implementation authorized, proposed, or performed. Ready for a fresh
Council G0-gate submission.

## 12. Council review round 4 (2026-09-14): G0-GATE still NOT SATISFIED; four items corrected (round 5)

Council read the round-4 document (`baf6602`) in full plus HANDOVER.md's SS106/SS108/SS116/SS117/SS118, independently re-ran the reproduction script itself on Python 3.12.10, and independently re-checked the IANA registry. **Ruling: G0-GATE STILL NOT SATISFIED.** Council explicitly confirmed the core discrepancy again and did not dispute it. Four further items, all corrected in this round (round 5):

1. **Deployed-runtime reproduction still missing** — Council correctly rejected diff-reading-plus-package-metadata as a substitute for actual execution: "one upstream diff leaving this block untouched cannot establish that every subsequent package revision leaves it untouched... [s]upply the required reproduction on the identified deployed/supported Ubuntu runtime." **Addressed with real evidence, not another inference chain**: this session has a local WSL2 "Ubuntu-24.04" distribution — an actual Ubuntu 24.04 installation. Ran the real reproduction script on it directly (`python3.12` `3.12.3-1ubuntu0.15`, confirmed via `dpkg -s`): identical result to the dev machine (all seven in-block addresses `is_global=True`), and confirmed at the source level (`grep` on the installed `/usr/lib/python3.12/ipaddress.py`) that `192.88.99.0/24` is genuinely absent from `_private_networks` on this exact deployed-matching package. §2 updated accordingly; the prior inference-based reasoning is retained but marked superseded rather than deleted.
2. **Arithmetic error in a prior round's own fix**: round 3 had corrected "`/32`-or-narrower" to "`/28` and `/48` are both wider than `/32`" — Council correctly caught that this is only half right: within IPv6's 128 bits, `/48` (2^80 addresses) is narrower than `/32` (2^96), while `/28` (2^100) is wider. Fixed with the exact bit-math shown, both places this claim appeared (§1 and §2).
3. **Stale leftover phrase**: §2 still said `is_global` is "`not is_private` with explicit exceptions in both directions" after §1 had already replaced that characterization with the two-distinct-mechanisms description. Fixed to reference §1's corrected description instead of repeating the superseded phrasing.
4. **Registry/exposure qualifications not propagated consistently**: §3's Option B rationale still attributed an explicit non-global declaration to the whole `/24` (only `.2/32` has one); §4 still asserted, categorically, that this block presents "not a new or distinct SSRF pathway" despite the paragraph immediately above acknowledging no deployment-routing evidence was gathered. Both narrowed to the actually-supported claims.

No implementation authorized, proposed, or performed. This document's status remains investigation/design only. Ready for a fresh Council G0-gate submission — round 5.

## 13. Fablefy review round 4 (2026-09-14): PASS

Fablefy independently re-ran the actual commands rather than trusting this document's transcript: confirmed the WSL2 "Ubuntu-24.04" distribution genuinely exists (`wsl -l -v`), independently ran the reproduction script inside it and got an identical result, and independently `grep`-confirmed `192.88.99.0/24`'s absence from the installed `_private_networks` table. Independently re-derived the IPv6 prefix-length arithmetic from first principles (128 total bits; `/48` -> 80 host bits -> 2^80; `/32` -> 96 host bits -> 2^96; `/28` -> 100 host bits -> 2^100) and confirmed it matches the corrected document. Confirmed no live duplicate of the stale "exceptions in both directions" phrase remains, and confirmed §3/§4's narrowed claims are live (the withdrawn categorical claims exist only inside correction notes, not as active text). One trivial, non-blocking cosmetic typo found (a truncated address label, `` `/4:112::/48` `` missing its `2001:` prefix, in §1) — fixed directly rather than treated as a new round. **Recommendation: satisfy the G0 gate.** Ready for a fresh Council G0-gate submission.

## 14. Council review round 5 (2026-09-14): G0-GATE still NOT SATISFIED; propagation completed (round 6)

Council read all 13 sections plus HANDOVER.md SS106/SS108/SS116-SS120, and evaluated the document against each of the original five SS106 criteria individually (see the table in `HANDOVER.md` SS121 for the full breakdown). **Three of the four round-4 findings now fully resolved**: runtime reproduction accepted on the submitted record (Council's own attempt to independently re-run the WSL reproduction hit `Wsl/Service/E_ACCESSDENIED` from its own environment, but explicitly stated this "does not contradict the recorded runs"); IPv6 arithmetic independently re-derived and confirmed correct; the stale §2 phrase confirmed resolved. **The fourth (registry/exposure propagation) was only partially resolved** — two specific active passages, not previously touched by rounds 3 or 5's fixes to *other* sentences making the same category of claim, still overreached:

1. **§3's introductory paragraph** (separate from the Option B rationale already fixed in round 5): still attributed a registry non-global judgment to the whole `192.88.99.0/24` rather than specifically `192.88.99.2/32`. Fixed.
2. **§4's surrounding prose and reassessment Trigger 2**: made claims about "this deployment's own network" and routing "this deployment relies on" — exceeding what was actually examined (Python address classification and the `_is_blocked_ip()` code predicate, not real network topology/routing). Fixed by rewriting both to strictly scope every claim to classification/predicate language.

**Council confirmed, again, the core discrepancy itself** and disputed nothing about it. No implementation authorized, proposed, or performed at any point across six rounds. Ready for a fourth Council G0-gate submission.
