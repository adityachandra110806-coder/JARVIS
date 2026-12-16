"""
Identity / ID validation.  v1.5-H0 item 1.4 (corrected — this one was dangerous).

The plan proposes replacing

    ^(mis|agt|...)_[A-Za-z0-9_]+$
with
    ^(mis|agt|...)_[A-Za-z2-7]{10}$      # comment says "Crockford base32"

Three defects.

DEFECT 1 — the alphabet is not Crockford.
    Crockford base32 is 0123456789ABCDEFGHJKMNPQRSTVWXYZ: all ten digits,
    minus I, L, O, U (the characters people mistranscribe).
    `[A-Za-z2-7]` is RFC 4648 base32: letters A-Z plus digits 2-7 only.
    They share no design goal. The plan's own test case asserts
    `mis_1234567890` must FAIL "contains 1" — but 1 is *valid* Crockford.
    The comment and the regex and the test disagree three ways.

DEFECT 2 — it accepts mixed case.
    `[A-Za-z...]` makes `mis_ABCDEFGHIJ` and `mis_abcdefghij` distinct IDs
    that compare equal on a case-insensitive filesystem or a MySQL default
    collation. For a Fixed identity scheme this is a latent corruption bug.

DEFECT 3 — and this is the serious one — IT IS A BREAKING CHANGE WITH NO
MIGRATION. Every ID already written under `[A-Za-z0-9_]+` will fail the new
pattern: every mission, task, memory, approval, and audit row in every
existing database. If validation runs on read, prior history becomes
unloadable. Volume I item 1 defines the invariant as "IDs never change"; a
validator that rejects existing IDs breaks that invariant just as thoroughly
as rewriting them would.

Corrected approach below:
  * one canonical alphabet, actually Crockford, uppercase only
  * THREE validation modes, so the tightening can be rolled out safely:
      STRICT  — new IDs must be canonical (use on the write path today)
      LEGACY  — accept canonical or legacy (use on the read path today)
      SEALED  — canonical only, everywhere (switch on after migration)
    SEALED currently has the same validation behavior as STRICT: validate()
    accepts exactly the canonical IDs in both modes. A distinct SEALED
    behavior is deferred until the migration is reviewed (JV-MNT-1551).
  * `audit_ids()` — reports how many stored IDs would fail STRICT, and
    changes nothing. Run this before deciding anything.

Fix B (recovery_id typed as MEMORY) is handled by adding EntityType.RECOVERY
with its own prefix — but note this adds a prefix to a Fixed contract, and
Volume I Ch.1 is unwritten. Write the chapter first, or accept that the
prefix set is being extended before the spec that governs it exists.
"""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
from enum import Enum
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

# Crockford base32, as intended: digits plus letters minus I, L, O, U.
CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CROCKFORD_CLASS = "[0-9A-HJKMNP-TV-Z]"
ID_LENGTH = 10


class EntityType(str, Enum):
    MISSION = "mis"
    AGENT = "agt"
    AGENT_TYPE = "agtype"
    MEMORY = "mem"
    TOOL = "tool"
    TASK = "tsk"
    EVENT = "evt"
    APPROVAL = "apr"
    CORRELATION = "cor"
    RECOVERY = "rcv"   # Fix B: recovery attempts are not memories


_PREFIXES = "|".join(sorted((e.value for e in EntityType), key=len, reverse=True))

CANONICAL_PATTERN = re.compile(rf"^({_PREFIXES})_{_CROCKFORD_CLASS}{{{ID_LENGTH}}}$")
LEGACY_PATTERN = re.compile(rf"^({_PREFIXES})_[A-Za-z0-9_]+$")


class IdMode(str, Enum):
    STRICT = "strict"   # canonical only — write path
    LEGACY = "legacy"   # canonical or legacy — read path during migration
    SEALED = "sealed"   # canonical only, everywhere — post-migration


class InvalidId(ValueError):
    pass


def new_id(entity: EntityType) -> str:
    body = "".join(secrets.choice(CROCKFORD_ALPHABET) for _ in range(ID_LENGTH))
    return f"{entity.value}_{body}"


def is_canonical(value: str) -> bool:
    # F-119: fullmatch rejects the trailing newline that $ alone permits.
    return bool(CANONICAL_PATTERN.fullmatch(value or ""))


def is_legacy(value: str) -> bool:
    return bool(LEGACY_PATTERN.fullmatch(value or "")) and not is_canonical(value or "")


def validate(value: str, mode: IdMode = IdMode.LEGACY, field: str = "id") -> str:
    """Validate `value` under `mode`. SEALED currently has the same
    validation behavior as STRICT (canonical only); a distinct SEALED
    behavior is deferred until the migration is reviewed (JV-MNT-1551)."""
    # JV-GOV-1004: every supported mode is an explicit branch; an unknown
    # mode raises instead of falling through to the permissive LEGACY path.
    if mode == IdMode.STRICT or mode == IdMode.SEALED:
        if not is_canonical(value):
            raise InvalidId(
                f"{field}={value!r} is not a canonical ID "
                f"(expected <prefix>_ + {ID_LENGTH} Crockford base32 chars)"
            )
        return value
    if mode == IdMode.LEGACY:
        if is_canonical(value) or is_legacy(value):
            return value
        raise InvalidId(f"{field}={value!r} matches neither canonical nor legacy ID format")
    raise ValueError(f"unknown ID validation mode {mode!r}")


def entity_of(value: str) -> Optional[EntityType]:
    m = CANONICAL_PATTERN.fullmatch(value or "") or LEGACY_PATTERN.fullmatch(value or "")
    if not m:
        return None
    try:
        return EntityType(m.group(1))
    except ValueError:
        return None


# ---------------------------------------------------------------- migration

# JV-MNT-1005: a plain SQL identifier (table or column name) for audit_ids().
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")

def audit_ids(db_path: str, columns: Iterable[Tuple[str, str]]) -> Dict[str, Dict[str, int]]:
    """READ-ONLY. Count canonical / legacy / invalid IDs before changing anything.

    columns: iterable of (table, column) pairs, e.g. [("missions", "mission_id")].

    Run this and read the output before enabling STRICT anywhere. If the
    legacy count is non-zero — which it will be — tightening the validator
    without a plan for those rows makes existing history unloadable.
    """
    # JV-MNT-1005: identifiers are validated (all of them, before the
    # database is opened) and quoted; the database is opened read-only by URI
    # (a missing path is never created); the connection is closed on every
    # path; a non-string stored ID counts as invalid instead of crashing.
    columns = [tuple(p) if isinstance(p, (list, tuple)) else p for p in columns]
    for pair in columns:
        if (not isinstance(pair, tuple) or len(pair) != 2
                or not all(isinstance(n, str) and _IDENTIFIER.fullmatch(n) for n in pair)):
            raise ValueError(f"audit_ids: invalid table/column identifier {pair!r}")
    if not os.path.exists(db_path):
        return {}
    report: Dict[str, Dict[str, int]] = {}
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        for table, column in columns:
            counts = {"canonical": 0, "legacy": 0, "invalid": 0, "null": 0}
            try:
                rows = conn.execute(f'SELECT "{column}" FROM "{table}"').fetchall()
            except sqlite3.Error as exc:
                report[f"{table}.{column}"] = {"error": str(exc)}  # type: ignore[dict-item]
                continue
            for (val,) in rows:
                if val is None:
                    counts["null"] += 1
                elif not isinstance(val, str):
                    counts["invalid"] += 1
                elif is_canonical(val):
                    counts["canonical"] += 1
                elif is_legacy(val):
                    counts["legacy"] += 1
                else:
                    counts["invalid"] += 1
            report[f"{table}.{column}"] = counts
    finally:
        conn.close()
    return report


def migration_verdict(report: Dict[str, Dict[str, int]]) -> str:
    legacy = sum(c.get("legacy", 0) for c in report.values() if isinstance(c, dict))
    invalid = sum(c.get("invalid", 0) for c in report.values() if isinstance(c, dict))
    if invalid:
        return (
            f"STOP: {invalid} IDs match neither format. Investigate before any "
            f"validator change — these are already corrupt."
        )
    if legacy:
        return (
            f"DO NOT ENABLE SEALED: {legacy} legacy IDs exist. Run STRICT on the "
            f"write path and LEGACY on the read path until this reaches zero. "
            f"Do not rewrite existing IDs — Volume I requires that IDs never change."
        )
    return "SAFE: no legacy IDs remain. SEALED mode can be enabled."
