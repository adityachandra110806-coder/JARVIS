"""
Evidence-backed rule confidence WITH A CONTROL ARM.

Replaces the supporting/counter counters used by the JARVIS v1.5 Phase 2
learning system and the Phase 3 recovery-strategy learning.

Why this exists
---------------
The Phase 2/3 design records "supporting evidence" whenever a mission
succeeds while a lesson was applied. That is correlation, not causation.
If a rule triggers on common keywords (build/write/create/script), it will
be applied to easy missions, those missions will succeed anyway, and the
rule's confidence will march to 1.0 while carrying zero information.

The fix is a control arm: on a fraction of eligible missions the rule is
deliberately NOT applied, and that outcome is recorded separately. A rule
is only credited for the *lift* it produces over the no-rule baseline in
the same trigger context.

Design notes
------------
* Counters are exponentially decayed on write, so stale evidence fades.
* Confidence is a Wilson lower bound, not a point estimate. Low-sample
  rules are correctly untrusted instead of being certain after one hit.
* Lifecycle is three-state with hysteresis: provisional -> active -> retired.
* Retired rules keep a small shadow-apply rate so a rule that stopped
  working can be revived if the environment changes back. Without this,
  retirement is a one-way door.

Pure stdlib. No repo coupling. Serialize with to_dict()/from_dict() into
whatever column your memory DB uses.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

DAY = 86400.0

Arm = str
ARM_APPLIED: Arm = "applied"
ARM_HOLDOUT: Arm = "holdout"
ARM_SHADOW: Arm = "shadow"

STATUS_PROVISIONAL = "provisional"
STATUS_ACTIVE = "active"
STATUS_RETIRED = "retired"


def wilson_bounds(successes: float, total: float, z: float = 1.96) -> Tuple[float, float]:
    """Wilson score interval. Handles fractional (decayed) counts."""
    if total <= 0:
        return (0.0, 1.0)
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    centre = (p + z2 / (2 * total)) / denom
    margin = (z / denom) * math.sqrt(max(0.0, (p * (1 - p) / total) + (z2 / (4 * total * total))))
    return (max(0.0, centre - margin), min(1.0, centre + margin))


@dataclass
class ArmCounter:
    """Exponentially decayed success/trial counter."""

    successes: float = 0.0
    trials: float = 0.0
    last_update: float = 0.0
    half_life_days: float = 30.0

    def _decay_to(self, now: float) -> None:
        if self.last_update <= 0.0:
            self.last_update = now
            return
        if self.half_life_days <= 0 or now <= self.last_update:
            return
        age_days = (now - self.last_update) / DAY
        factor = 0.5 ** (age_days / self.half_life_days)
        self.successes *= factor
        self.trials *= factor
        self.last_update = now

    def record(self, success: bool, now: float, weight: float = 1.0) -> None:
        self._decay_to(now)
        self.trials += weight
        if success:
            self.successes += weight

    def view(self, now: float) -> Tuple[float, float]:
        """Decayed (successes, trials) without mutating."""
        if self.last_update <= 0.0 or self.half_life_days <= 0 or now <= self.last_update:
            return (self.successes, self.trials)
        age_days = (now - self.last_update) / DAY
        factor = 0.5 ** (age_days / self.half_life_days)
        return (self.successes * factor, self.trials * factor)


@dataclass
class EvidenceConfig:
    holdout_rate: float = 0.10          # control-arm rate once a rule is active
    provisional_holdout_rate: float = 0.35  # explore harder while unproven
    shadow_rate: float = 0.03           # revival probe rate for retired rules
    min_applied_trials: float = 6.0     # before any promotion/retirement
    min_holdout_trials: float = 4.0
    promote_lift_lower: float = 0.02    # lower bound of lift must clear this
    retire_lift_upper: float = 0.0      # upper bound below this => actively harmful
    half_life_days: float = 30.0
    z: float = 1.96


@dataclass
class RuleEvidence:
    """Evidence ledger for one persistent rule (rule_id)."""

    rule_id: str
    strategy: str
    priority: int = 50
    status: str = STATUS_PROVISIONAL
    applied: ArmCounter = field(default_factory=ArmCounter)
    holdout: ArmCounter = field(default_factory=ArmCounter)
    created_at: float = 0.0
    last_observed_at: float = 0.0
    status_changed_at: float = 0.0
    config: EvidenceConfig = field(default_factory=EvidenceConfig)

    def __post_init__(self) -> None:
        self.applied.half_life_days = self.config.half_life_days
        self.holdout.half_life_days = self.config.half_life_days

    # ---------------------------------------------------------------- decide

    def choose_arm(self, rng: Optional[random.Random] = None) -> Arm:
        """Decide whether this rule is applied on an eligible mission.

        Call this once per eligible mission and pass the result back into
        record_outcome(). ARM_HOLDOUT means: plan WITHOUT this lesson.
        """
        r = rng or random
        if self.status == STATUS_RETIRED:
            return ARM_SHADOW if r.random() < self.config.shadow_rate else ARM_HOLDOUT
        rate = (
            self.config.provisional_holdout_rate
            if self.status == STATUS_PROVISIONAL
            else self.config.holdout_rate
        )
        return ARM_HOLDOUT if r.random() < rate else ARM_APPLIED

    def should_inject_into_plan(self, arm: Arm) -> bool:
        return arm in (ARM_APPLIED, ARM_SHADOW)

    # ---------------------------------------------------------------- record

    def record_outcome(self, arm: Arm, success: bool, now: float) -> None:
        if self.created_at == 0.0:
            self.created_at = now
        if arm in (ARM_APPLIED, ARM_SHADOW):
            self.applied.record(success, now)
        elif arm == ARM_HOLDOUT:
            self.holdout.record(success, now)
        else:
            raise ValueError(f"unknown arm: {arm!r}")
        self.last_observed_at = now
        self._reassess(now)

    # ------------------------------------------------------------- inference

    def lift(self, now: float) -> Tuple[float, float, float]:
        """(point, lower, upper) estimate of P(success|applied) - P(success|holdout)."""
        sa, na = self.applied.view(now)
        sh, nh = self.holdout.view(now)
        pa = sa / na if na > 0 else 0.0
        ph = sh / nh if nh > 0 else 0.0
        a_lo, a_hi = wilson_bounds(sa, na, self.config.z)
        h_lo, h_hi = wilson_bounds(sh, nh, self.config.z)
        return (pa - ph, a_lo - h_hi, a_hi - h_lo)

    def confidence(self, now: float) -> float:
        """Conservative belief the rule helps. Never 1.0 off a single event."""
        sa, na = self.applied.view(now)
        lo, _ = wilson_bounds(sa, na, self.config.z)
        if self.holdout.view(now)[1] <= 0:
            # No control data yet: cap so an unproven rule cannot outrank a proven one.
            return min(lo, 0.5)
        point, lift_lo, _ = self.lift(now)
        if point <= 0:
            return min(lo, 0.2)
        return max(0.0, min(1.0, lo * (0.5 + 0.5 * max(0.0, lift_lo) / max(point, 1e-9))))

    def score(self, now: float) -> float:
        """Ranking utility for lesson retrieval. Replaces 'newest lesson wins'."""
        if self.status == STATUS_RETIRED:
            return 0.0
        _, na = self.applied.view(now)
        maturity = min(1.0, na / max(self.config.min_applied_trials, 1.0))
        return self.confidence(now) * (self.priority / 100.0) * (0.5 + 0.5 * maturity)

    # ------------------------------------------------------------- lifecycle

    def _reassess(self, now: float) -> None:
        _, na = self.applied.view(now)
        _, nh = self.holdout.view(now)
        if na < self.config.min_applied_trials or nh < self.config.min_holdout_trials:
            return  # not enough evidence to move in either direction
        _, lo, hi = self.lift(now)
        new_status = self.status
        if hi < self.config.retire_lift_upper:
            new_status = STATUS_RETIRED
        elif lo > self.config.promote_lift_lower:
            new_status = STATUS_ACTIVE
        elif self.status == STATUS_RETIRED and hi > self.config.promote_lift_lower:
            new_status = STATUS_PROVISIONAL  # revival path via shadow arm
        if new_status != self.status:
            self.status = new_status
            self.status_changed_at = now

    # --------------------------------------------------------- serialization

    def to_dict(self) -> Dict:
        return {
            "rule_id": self.rule_id,
            "strategy": self.strategy,
            "priority": self.priority,
            "status": self.status,
            "created_at": self.created_at,
            "last_observed_at": self.last_observed_at,
            "status_changed_at": self.status_changed_at,
            "applied": vars(self.applied).copy(),
            "holdout": vars(self.holdout).copy(),
            "config": vars(self.config).copy(),
        }

    @classmethod
    def from_dict(cls, d: Dict) -> "RuleEvidence":
        obj = cls(
            rule_id=d["rule_id"],
            strategy=d["strategy"],
            priority=d.get("priority", 50),
            status=d.get("status", STATUS_PROVISIONAL),
            created_at=d.get("created_at", 0.0),
            last_observed_at=d.get("last_observed_at", 0.0),
            status_changed_at=d.get("status_changed_at", 0.0),
            config=EvidenceConfig(**d.get("config", {})),
        )
        obj.applied = ArmCounter(**d.get("applied", {}))
        obj.holdout = ArmCounter(**d.get("holdout", {}))
        return obj


def select_rules(
    rules,
    now: float,
    limit: int = 3,
    rng: Optional[random.Random] = None,
) -> Dict[str, Arm]:
    """Pick which eligible rules to inject, honouring each rule's control arm.

    Returns {rule_id: arm}. Feed the ARM_APPLIED/ARM_SHADOW ones to the
    planner; record every arm (including holdouts) after the mission ends.
    """
    scored = sorted(rules, key=lambda r: r.score(now), reverse=True)
    out: Dict[str, Arm] = {}
    injected = 0
    for rule in scored:
        arm = rule.choose_arm(rng)
        if rule.should_inject_into_plan(arm):
            if injected >= limit:
                arm = ARM_HOLDOUT  # budget exhausted; still a valid control observation
            else:
                injected += 1
        out[rule.rule_id] = arm
    return out
