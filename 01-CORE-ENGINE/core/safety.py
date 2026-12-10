"""
Kill switch.  v1.5-H0 item 1.1 (corrected).

The plan as written stores the switch in a SQLite table and states "JARVIS
code never writes ARMED — only external operator does." That is a convention,
not an enforcement. JARVIS runs as a process with shell access and write
permission to its own database file, so the switch it is supposed to obey is
one `sqlite3` invocation away from being cleared by the thing it governs.

A control cannot be enforced by the component it constrains. Everything below
follows from that.

What this module actually provides
----------------------------------
1. THREE independent halt sources, OR-ed. Any one halts.
   - the presence of a halt file (operator-owned, ideally root:root 0644)
   - a row in the safety table
   - an in-process latch that, once set, cannot be cleared without a restart
2. FAIL-CLOSED. Unreadable DB, missing directory, corrupt row, permission
   error, unexpected exception -> HALTED. There is no code path in which an
   error results in "keep running". The halt file reads "absent" only when
   its parent is an existing directory and the entry itself is truly absent;
   a missing or mistyped parent directory, or a dangling halt symlink, is
   HALTED (F-146).
3. NO CLEAR API. This module cannot arm the system. There is deliberately no
   function that writes ARMED. Clearing is an operator action taken outside
   the process (delete the halt file, update the row, restart).
4. AN HONEST SELF-REPORT. `enforcement_report()` states whether the OS is
   actually protecting the halt file from this process. If it is not, the
   switch is advisory and the report says so in those words rather than
   implying a guarantee that is not there.

Deployment requirement (this is the actual boundary, not the code):

    sudo install -o root -g root -m 0644 /dev/null /etc/jarvis/HALT
    sudo rm /etc/jarvis/HALT          # armed = file absent
    sudo touch /etc/jarvis/HALT       # halted = file present
    # JARVIS must run as a user with no write access to /etc/jarvis

With that in place the switch is enforced. Without it, this module is a
tripwire and a log line.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import time
from dataclasses import dataclass
from enum import Enum
from typing import List

from security import path_containment

DEFAULT_HALT_FILE = "/etc/jarvis/HALT"

SCHEMA = """
CREATE TABLE IF NOT EXISTS safety_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at REAL NOT NULL,
    updated_by TEXT NOT NULL
);
"""

KEY_KILL_SWITCH = "KILL_SWITCH"
ARMED = "ARMED"
TRIPPED = "TRIPPED"


class SystemHalted(RuntimeError):
    """Raised at every gate when the system is halted. Never caught internally."""


class HaltSource(str, Enum):
    HALT_FILE = "halt_file"
    DATABASE = "database"
    PROCESS_LATCH = "process_latch"
    FAIL_CLOSED = "fail_closed"


@dataclass(frozen=True)
class SafetyStatus:
    halted: bool
    sources: List[HaltSource]
    detail: str

    @property
    def running(self) -> bool:
        return not self.halted


class KillSwitch:
    def __init__(
        self,
        db_path: str = "jarvis_safety.db",
        halt_file: str = DEFAULT_HALT_FILE,
    ):
        self.db_path = db_path
        self.halt_file = halt_file
        self._latched = False
        self._latch_reason = ""
        try:
            conn = sqlite3.connect(self.db_path, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")
            conn.executescript(SCHEMA)
            conn.close()
        except Exception as exc:  # noqa: BLE001 - fail closed on any init failure
            self._latched = True
            self._latch_reason = f"safety store unavailable at init: {exc}"

    # ------------------------------------------------------------------ query

    def status(self) -> SafetyStatus:
        sources: List[HaltSource] = []
        details: List[str] = []

        if self._latched:
            sources.append(HaltSource.PROCESS_LATCH)
            details.append(self._latch_reason or "latched earlier this process")

        # F-007 (Tranche 1, 2026-09-10): os.path.exists() is stdlib-guaranteed
        # to catch (OSError, ValueError) internally and return False rather
        # than raise -- so a PermissionError on stat could never reach the
        # except clause that was wrapped around exists() here, and a halt
        # file that exists but cannot be stat'ed read as "absent" instead of
        # fail-closed. os.stat() raises directly, so FileNotFoundError (truly
        # absent) can be distinguished from every other OSError (cannot be
        # established -> fail closed), preserving this branch's original
        # fail-closed intent for the failure mode it could never actually see.
        try:
            os.stat(self.halt_file)
        except FileNotFoundError:
            # F-146 (COUNCIL-halt-parent-fix-scope-1209-r1): os.stat() also
            # raises FileNotFoundError for a dangling symlink and for a halt
            # path whose parent directory does not exist (a mistyped
            # /etc/jarvsi/HALT hides the operator's /etc/jarvis/HALT). Only a
            # truly absent entry inside an existing directory means "no halt
            # file"; everything else fails closed.
            halt_path_problem = None
            try:
                os.lstat(self.halt_file)
            except FileNotFoundError:
                halt_dir = os.path.dirname(self.halt_file) or os.curdir
                try:
                    halt_dir_st = os.stat(halt_dir)
                except Exception as exc:  # noqa: BLE001
                    halt_path_problem = (
                        f"halt directory missing or unreadable: {halt_dir}: {exc}"
                    )
                else:
                    if not stat.S_ISDIR(halt_dir_st.st_mode):
                        halt_path_problem = (
                            f"halt directory is not a directory: {halt_dir}"
                        )
            except Exception as exc:  # noqa: BLE001
                halt_path_problem = f"cannot lstat halt file: {exc}"
            else:
                halt_path_problem = (
                    "halt path exists but does not resolve (dangling symlink?): "
                    f"{self.halt_file}"
                )
            if halt_path_problem is not None:
                sources.append(HaltSource.FAIL_CLOSED)
                details.append(halt_path_problem)
        except OSError as exc:
            sources.append(HaltSource.FAIL_CLOSED)
            details.append(f"cannot stat halt file: {exc}")
        except Exception as exc:  # noqa: BLE001
            sources.append(HaltSource.FAIL_CLOSED)
            details.append(f"cannot stat halt file: {exc}")
        else:
            sources.append(HaltSource.HALT_FILE)
            details.append(f"halt file present: {self.halt_file}")

        try:
            conn = sqlite3.connect(self.db_path, isolation_level=None)
            row = conn.execute(
                "SELECT value FROM safety_state WHERE key = ?", (KEY_KILL_SWITCH,)
            ).fetchone()
            conn.close()
            if row is not None and row[0] != ARMED:
                sources.append(HaltSource.DATABASE)
                details.append(f"safety_state.KILL_SWITCH = {row[0]}")
        except Exception as exc:  # noqa: BLE001
            sources.append(HaltSource.FAIL_CLOSED)
            details.append(f"safety store unreadable: {exc}")

        if sources:
            self._latched = True
            if not self._latch_reason:
                self._latch_reason = "; ".join(details)
            return SafetyStatus(True, sources, "; ".join(details))
        return SafetyStatus(False, [], "armed")

    # ------------------------------------------------------------------ gates

    def assert_running(self, context: str = "") -> None:
        """Call at the top of the initiative loop and before every task dispatch."""
        st = self.status()
        if st.halted:
            where = f" [{context}]" if context else ""
            raise SystemHalted(f"JARVIS is halted{where}: {st.detail}")

    def permits_new_work(self) -> bool:
        """Non-raising form for loops that need to exit cleanly rather than crash."""
        return self.status().running

    # ------------------------------------------------------------------- trip

    def trip(self, reason: str, by: str = "operator") -> None:
        """Halt. Available to JARVIS itself — halting is always allowed.

        There is no matching arm(). Asymmetry is the point: the system may
        stop itself, never start itself.
        """
        self._latched = True
        self._latch_reason = reason
        try:
            conn = sqlite3.connect(self.db_path, isolation_level=None)
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute(
                "INSERT INTO safety_state (key, value, updated_at, updated_by) "
                "VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                "value=excluded.value, updated_at=excluded.updated_at, "
                "updated_by=excluded.updated_by",
                (KEY_KILL_SWITCH, TRIPPED, time.time(), by),
            )
            conn.close()
        except Exception:  # noqa: BLE001
            pass  # the in-process latch already halts us; persistence is best-effort

    # ------------------------------------------------------- honesty about self

    def enforcement_report(self) -> dict:
        """Is the OS actually preventing this process from clearing the switch?"""
        # F-146: ENFORCED requires an absolute halt path whose parent is an
        # existing directory this process cannot write. os.access() is False
        # for a directory that does not exist, so it alone is not evidence.
        halt_path_absolute = os.path.isabs(self.halt_file)
        halt_dir = os.path.dirname(self.halt_file) or os.curdir
        try:
            halt_dir_exists = stat.S_ISDIR(os.stat(halt_dir).st_mode)
        except Exception:  # noqa: BLE001 - cannot establish -> not enforced
            halt_dir_exists = False
        can_write_halt_dir = os.access(halt_dir, os.W_OK)
        try:
            os.stat(self.db_path)
        except FileNotFoundError:
            can_write_db = True
        except OSError:
            # Cannot confirm writability; do not claim protection on a stat error.
            can_write_db = True
        else:
            can_write_db = os.access(self.db_path, os.W_OK)
        # F-006 (COUNCIL-f002-f006-scope-1209-r1 T3): an unwritable halt
        # directory is not enough if a writable ancestor can rename it away
        # and substitute an attacker-owned directory.
        halt_ancestors_writable = path_containment.ancestor_write_exposure(
            self.halt_file
        )
        # The safety-DB halt source is OS-protected only if the DB exists, is
        # not writable, and neither its directory nor any ancestor is exposed.
        # Any error establishing that counts as not enforced.
        db_source_enforced = False
        if not can_write_db:
            try:
                db_dir = os.path.dirname(os.path.realpath(self.db_path))
                db_dir_ok = (
                    stat.S_ISDIR(os.stat(db_dir).st_mode)
                    and not os.access(db_dir, os.W_OK)
                )
                db_source_enforced = db_dir_ok and not (
                    path_containment.ancestor_write_exposure(self.db_path)
                )
            except Exception:  # noqa: BLE001 - cannot establish -> not enforced
                db_source_enforced = False
        # os_enforced keeps its halt-channel meaning: the daemon must be able
        # to write the safety DB to trip, so DB protection is disclosed
        # separately rather than required here.
        enforced = (
            halt_path_absolute
            and halt_dir_exists
            and not can_write_halt_dir
            and not halt_ancestors_writable
        )
        if enforced and db_source_enforced:
            verdict = "ENFORCED: this process cannot create or remove the halt file"
        elif enforced:
            verdict = (
                "ENFORCED (halt file only): this process cannot create or "
                "remove the halt file; the safety-DB halt source is writable "
                "by this process and is advisory."
            )
        elif not halt_path_absolute:
            verdict = (
                f"ADVISORY ONLY: halt path not absolute: {self.halt_file}. "
                "The kill switch is not enforced. Configure an absolute halt "
                "path in a root-owned directory before running autonomously."
            )
        elif not halt_dir_exists:
            verdict = (
                "ADVISORY ONLY: halt directory does not exist or is not a "
                f"directory: {halt_dir}. The kill switch is not enforced. "
                "Create the root-owned halt directory before running "
                "autonomously."
            )
        elif can_write_halt_dir:
            verdict = (
                "ADVISORY ONLY: this process can modify its own halt file. "
                "The kill switch is not enforced. Move the halt file to a "
                "root-owned directory before running autonomously."
            )
        else:
            verdict = (
                "ADVISORY ONLY: an ancestor of the halt directory is writable "
                "by this process or could not be verified ("
                + ", ".join(halt_ancestors_writable)
                + "), so the halt directory can be replaced. The kill switch "
                "is not enforced. Make every directory above the halt file "
                "root-owned and unwritable before running autonomously."
            )
        return {
            "halt_file": self.halt_file,
            "halt_dir_exists": halt_dir_exists,
            "halt_dir_writable_by_this_process": can_write_halt_dir,
            "halt_ancestors_writable": halt_ancestors_writable,
            "safety_db_writable_by_this_process": can_write_db,
            "safety_db_source_enforced": db_source_enforced,
            "os_enforced": enforced,
            "verdict": verdict,
        }


def abort_or_finish(task_is_side_effect_free: bool, mid_side_effect: bool) -> str:
    """Resolve the plan's ambiguous 'finishes or aborts current tasks'.

    The distinction is not stylistic. Aborting mid-write leaves torn state;
    finishing a destructive task defeats the halt.
    """
    if task_is_side_effect_free:
        return "abort"           # nothing to tear; stop immediately
    if mid_side_effect:
        return "finish_then_halt"  # completing is safer than a torn write
    return "abort"               # side effect not started; do not start it
