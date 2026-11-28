# B10 — F-111 durability evidence and proposed Runtime integration

B10 authorizes durability evidence and planning at `87aaf21`. F-002 remains open. Production wiring and activation require a separate ruling. Before wiring, require Claude’s cross-review of the F-111 evidence and plan, a separately authorized, implemented and verified F-015 sub-claim 2 fix, and explicit reopening for any frozen file in scope. Javed reviews any PR and controls merges. No repository files were changed, and the scratch tests below were source-reviewed only. [B10 ruling](C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/COUNCIL-batchB-session2-r1/RESULT.md) · [FINDINGS.md](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md)

## 1. F-111 scratch evidence

The earlier Windows and Linux evidence injected an error at `BEGIN IMMEDIATE`. These two tests use the real checkpoint append, including flush, `fsync` and close, then kill the child before it reaches `BEGIN IMMEDIATE`. The child holds the real checkpoint lock at the kill point. The parent reopens the store and checks the public API, the checkpoint bytes and the committed SQLite rows, head and pointer. The assertions describe the expected behavior at `87aaf21`.

| Case | Expected baseline behavior |
|---|---|
| One kill after checkpoint 2 | SQLite retains row 1 and the pointer to row 1. Verification, history and current report an uncommitted checkpoint. The next write succeeds at sequence 3. The checkpoint for 2 remains, its payload is absent from history, and verification passes with rows 1 and 3. |
| Two consecutive kills after checkpoints 2 and 3 | SQLite retains row 1 and the pointer to row 1. Verification reports multiple uncommitted checkpoints. Two healthy write attempts, each through a fresh `ObjectionLog`, return `RecordingResult(None, False, "ValueError")`. Neither attempt extends the checkpoint, rows, head or pointer. |

[ObjectionLog implementation](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/objection.py:289) · [Existing tests](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_objection.py)

Claude can save this as `test_b10_f111.py` in an external scratch directory. Use a checkout at `87aaf21` with clean tracked files and a Python environment that already has pytest.

```python
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from core.campaign_state import CampaignStateStore
from core.objection import Objection, ObjectionCategory, ObjectionLog, RecordingResult

MISSION = "mis_0123456789"


def objection(number):
    return Objection(
        MISSION, f"cor_b10_{number}", ObjectionCategory.SAFETY_RISK,
        f"synthetic B10 evidence {number}", float(number),
    )


def child(directory, ready, number):
    log = ObjectionLog(directory)
    append_checkpoint = log._append_checkpoint

    def publish_then_wait(sequence, row_hash, entries):
        append_checkpoint(sequence, row_hash, entries)
        ready.mkdir()
        threading.Event().wait()

    log._append_checkpoint = publish_then_wait
    raise AssertionError(log.raise_objection(objection(number)))


def kill_after_checkpoint(directory, ready, number):
    with subprocess.Popen(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--child",
         str(directory), str(ready), str(number)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            deadline = time.monotonic() + 45
            while not ready.is_dir():
                if process.poll() is not None:
                    pytest.fail(f"Child exited before publication: {process.stderr.read()}")
                if time.monotonic() >= deadline:
                    pytest.fail("Child did not reach the publication barrier")
                time.sleep(0.01)

            assert process.poll() is None
            process.kill()
            _, stderr = process.communicate(timeout=15)
            expected = 1 if os.name == "nt" else -signal.SIGKILL
            assert process.returncode == expected, stderr
            print(f"checkpoint barrier reached for input {number}, exit={expected}")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=15)


def sqlite_state(log):
    with closing(sqlite3.connect(log.db_path.as_uri() + "?mode=ro", uri=True)) as conn:
        rows = conn.execute(
            "SELECT seq, row_hash FROM objections ORDER BY seq"
        ).fetchall()
        head = conn.execute(
            "SELECT rows, tip FROM objection_head WHERE id=1"
        ).fetchone()
    with closing(CampaignStateStore.open_readonly(str(log.state_path))) as store:
        pointer = store.read(MISSION)
    return rows, head, (pointer.state, pointer.generation, pointer.payload)


def witness(log, expected_sequences):
    raw = log.checkpoint_path.read_bytes()
    assert raw.endswith(b"\n")
    entries = [json.loads(line) for line in raw.splitlines()]
    assert [entry["seq"] for entry in entries] == expected_sequences
    return raw, entries


def seeded_store(tmp_path):
    log = ObjectionLog(tmp_path / "objections")
    assert log.raise_objection(objection(1)) == RecordingResult(1, True, None)
    state = sqlite_state(log)
    raw, entries = witness(log, [1])
    tip = entries[0]["row_hash"]
    assert state[0] == [(1, tip)]
    assert state[1] == (1, tip)
    assert state[2][0] == "objection"
    assert state[2][2] == {"seq": 1, "row_hash": tip}
    return log, state, raw


def assert_read_refusal(log, reason):
    assert log.verify_chain() == {"intact": False, "reason": reason}
    with pytest.raises(ValueError, match=reason):
        log.history()
    with pytest.raises(ValueError, match=reason):
        log.current(MISSION)


def test_one_kill_leaves_orphan_and_next_append_skips_it(tmp_path):
    log, original_state, original_witness = seeded_store(tmp_path)
    directory = log.db_path.parent
    kill_after_checkpoint(directory, tmp_path / "ready-2", 2)

    log = ObjectionLog(directory)
    orphan_witness, _ = witness(log, [1, 2])
    assert orphan_witness.startswith(original_witness)
    assert sqlite_state(log) == original_state
    assert_read_refusal(log, "uncommitted checkpoint")

    assert log.raise_objection(objection(3)) == RecordingResult(3, True, None)
    log = ObjectionLog(directory)
    final_witness, entries = witness(log, [1, 2, 3])
    assert final_witness.startswith(orphan_witness)
    tip = entries[2]["row_hash"]
    rows, head, pointer = sqlite_state(log)
    assert rows == [original_state[0][0], (3, tip)]
    assert head == (2, tip)
    assert pointer == ("objection", original_state[2][1] + 1,
                       {"seq": 3, "row_hash": tip})
    assert log.history() == (objection(1), objection(3))
    assert log.history(correlation_id="cor_b10_2") == ()
    assert log.current(MISSION) == objection(3)
    assert log.verify_chain() == {"intact": True, "rows": 2, "tip": tip}


def test_two_consecutive_kills_refuse_further_recording(tmp_path):
    log, original_state, original_witness = seeded_store(tmp_path)
    directory = log.db_path.parent
    kill_after_checkpoint(directory, tmp_path / "ready-2", 2)

    log = ObjectionLog(directory)
    first_witness, _ = witness(log, [1, 2])
    assert first_witness.startswith(original_witness)
    assert sqlite_state(log) == original_state
    assert_read_refusal(log, "uncommitted checkpoint")

    kill_after_checkpoint(directory, tmp_path / "ready-3", 3)
    log = ObjectionLog(directory)
    second_witness, _ = witness(log, [1, 2, 3])
    assert second_witness.startswith(first_witness)
    assert sqlite_state(log) == original_state

    reason = "objection rollback detected: multiple uncommitted checkpoints"
    for number in (4, 5):
        log = ObjectionLog(directory)
        assert_read_refusal(log, reason)
        assert log.raise_objection(objection(number)) == RecordingResult(
            None, False, "ValueError"
        )
        assert log.checkpoint_path.read_bytes() == second_witness
        assert sqlite_state(log) == original_state
    assert_read_refusal(ObjectionLog(directory), reason)


if __name__ == "__main__":
    assert sys.argv[1] == "--child"
    child(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))
```

Run from the repository root. Put the test in the indicated directory before running pytest.

**Windows PowerShell**

```powershell
$scratch = Join-Path ([IO.Path]::GetTempPath()) ("b10-f111-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $scratch | Out-Null
$scratch
# Save test_b10_f111.py in the directory printed above.
git rev-parse HEAD
git status --short --untracked-files=no
$env:PYTHONPATH = (Resolve-Path -LiteralPath ".\01-CORE-ENGINE").Path
python -B -c "import platform, sqlite3; from core import objection; print(platform.platform(), platform.python_version(), sqlite3.sqlite_version, objection.__file__)"
python -B -m pytest -q -s -p no:cacheprovider --basetemp (Join-Path $scratch "pytest") (Join-Path $scratch "test_b10_f111.py")
```

**Linux shell**

```bash
scratch="$(mktemp -d "${TMPDIR:-/tmp}/b10-f111.XXXXXXXX")"
printf '%s\n' "$scratch"
# Save test_b10_f111.py in the directory printed above.
git rev-parse HEAD
git status --short --untracked-files=no
export PYTHONPATH="$PWD/01-CORE-ENGINE"
python3 -B -c "import platform, sqlite3; from core import objection; print(platform.platform(), platform.python_version(), sqlite3.sqlite_version, objection.__file__)"
python3 -B -m pytest -q -s -p no:cacheprovider --basetemp "$scratch/pytest" "$scratch/test_b10_f111.py"
```

Retain the script, commit and import path, OS/Python/SQLite versions, pytest transcript and scratch datasets for Claude’s review. A passing run would establish behavior after process death at this specific boundary. Power loss, physical storage durability, real SQLite contention, and authorized operator recovery each need their own evidence.

## 2. Proposed Runtime and operator scope

- **Construction.** Reopen the bounded composition scope in protected `core/bootstrap.py` for a later wiring proposal. Resolve the objection storage binding alongside `Runtime.__init__`’s `JARVIS_DATA` and `ScopeGuard` setup. Construct `ObjectionLog` once in an explicitly enabled recorder startup role, under a dedicated writer identity. The action Runtime would have an independent submission interface. Keep constructor I/O, SQLite waits, checkpoint fsync, replay and acknowledgement off the `/route` and dispatch paths. Generic `Runtime()` construction is also used by status, preflight, supervision and reconciliation, so putting the writer in every constructor would broaden startup behavior. Keep action decisions with the existing gates. Test action behavior while the recorder is unavailable or slow. [Runtime composition](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/bootstrap.py:37) · [C-4 authority and persistence decision](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/campaigns/C4-disagree-loudly/HUMAN-PRINCIPAL-DEC-1.md:195)
- **Storage.** Propose an operator-bound, dedicated `JARVIS_DATA/objections/` directory outside the action workspace. The registry currently records ObjectionLog as `UNRESOLVED`. At authorized wiring, classify its bound directory and artifacts as `PROTECTED`. Use a shared resolver for the binding and enumerate `objections.sqlite3`, `objection_state.sqlite3`, `objections.checkpoint`, `objections.checkpoint.lock`, SQLite sidecars and any pending/replay state. `ScopeGuard` checks exact paths, so a directory entry alone leaves descendants uncovered by that check. Enforce directory and descendant protection at the OS layer. Give the recorder only the access needed for its SQLite files, sidecars and lock. Protect the witness against rewriting, truncation and replacement while allowing append. Check parent permissions as well as file permissions. Validate under the action identity, since `ScopeGuard.enforcement_report()` evaluates writability as its caller. [Protected state registry](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/security/protected_state_registry.py:195) · [ScopeGuard](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/security/scope_guard.py)
- **F-107 admission hold.** Proposed disposition is **no application to objection writes**. F-107 A/B and D1 cover the separate `AuditLog` path. An AuditLog admission hold still governs the action wherever applicable. The independent recorder may accept an objection while AuditLog admission is held, subject to its own integrity and availability checks. Objection recording conveys no action permission. [F-107 and F-111](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:290)
- **Failure reporting and refusal authority.** The recorder may refuse its own writes for invalid input, integrity faults, storage or lock failures, or an operator-imposed maintenance hold. Surface recorder startup failure, submission failure or unconfirmed delivery, and recording results through a separate, access-controlled operator status and alert channel. Report the sequence if committed, pointer status, and error class. Without confirmed commit, report the record as unconfirmed. With a committed sequence and a failed pointer publication, report that history is durable and the pointer needs attention. Keep evidence text in the protected operator read surface. A restart should inspect outstanding durable requests and recorder integrity. The existing action authority decides action refusal. [Recording result and verification API](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/objection.py:340)
- **Recovery and rollback.** Propose that Aditya or a specifically delegated operator authorize recovery, with the designated custodian executing the approved procedure. The recorder may perform only the mechanical replay covered by the approved protocol. On an integrity refusal, pause objection ingestion, quiesce the writer, and preserve a consistent set of both SQLite stores and their live sidecars where applicable, the checkpoint, the lock path and any pending state. Record hashes, chain tip and sequence metadata in operator custody, and rehearse recovery on a copy. Roll back code or disable the recorder while retaining the latest objection history and witness as a matched set. If older code cannot read the current format, keep that store sealed for a compatible reader. A restore needs an independently held tip or equivalent trusted receipt to detect coordinated rollback of the DB and witness. Confirm the chain and pointer before re-enabling writes. If an old hash-only orphan lacks its payload, record the evidence gap. Preserve the original witness and history across any separately authorized repair or new chain. [ObjectionLog durability contract](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/objection.py:1)

## 3. F-015 sub-claim 2 prerequisite

PR #6 addresses sub-claims 1 and 3. Sub-claim 2 remains deferred and required before wiring. At `87aaf21`, the checkpoint contains a sequence and hash. If the process dies before SQLite commit, those fields cannot reconstruct the objection payload. The single-orphan baseline test shows the consequence directly. [PR #6 scope](C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/PR-BODY-f015.md) · [Owner decision](C:/Users/DELL/Downloads/JARVIS-OPEN-DECISIONS-2026-11-27.md:131)

1. **Preferred design for review: durable pending payload with idempotent replay.** Under the recorder’s lock and before checkpoint publication, durably stage the canonical payload, a stable recording ID, the reserved sequence, predecessor and expected row hash. Bind the staged record to the expected witness entry. Publish the witness, commit the row and head together, then reconcile the mission pointer through CAS. On restart, validate the staged record against the chain and witness. Finish the same sequence when a matching witness exists and the row is absent. When the matching row is already committed, reconcile remaining work without inserting a duplicate. Treat mismatches, missing required state and conflicting IDs as integrity refusals. Serialize slot allocation and replay before accepting later writes. Specify the durable acknowledgement point and when pending data may be cleared. The existing mission and correlation IDs identify context and may recur across objections.
2. **Alternative: a protected, payload-bearing append-only journal as the durable record.** Treat SQLite history and the CAS pointer as replayable projections. Specify committed framing, handling of partial tails, append protection, confidentiality and the migration from the existing hash-only witness. This changes where full objection evidence lives and would require review against the C-4 persistence decision.

A retry, a one-orphan limit, or publishing the witness after SQLite commit can reduce or move a failure window. The prerequisite is evidence that an accepted payload survives the relevant interruption and can be reconciled without weakening rollback detection. Test interruption before and after each durable boundary, repeated replay interruption, duplicate submissions, concurrent writers, commit before pointer publication, malformed or missing pending state, DB/witness mismatch and legacy gaps. Require evidence that a verified committed history remains available after pointer repair and that a recovered record appears exactly once. Any historical hash-only gaps retain their original evidence limits.

## 4. Linux target-host evidence for the later wiring decision

B4 remains deferred. The Linux scratch run covers the process-crash tests only. Carry these target-host requirements to the separate wiring decision. [B4 and F-017 owner decisions](C:/Users/DELL/Downloads/JARVIS-OPEN-DECISIONS-2026-11-27.md:131) · [PR #1 Gate B requirements](C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/PR-BODY-pr1.md)

- **Actual identities and paths.** Record the deployed commit, effective systemd units and drop-ins, service UIDs/GIDs, resolved directories, mount and filesystem, ownership, modes and ACLs. Under the actual units, demonstrate recorder append and SQLite sidecar operation, plus action-identity denial of direct writes, replacement, unlink or rename through writable parents, and access through relevant symlink or hardlink aliases. Demonstrate witness append with rewrite and truncation denied. Use real, unmocked enforcement and preflight evidence for the scope.
- **Restart and isolation.** On disposable state under the intended Linux service configuration, repeat the post-fsync kill and restart drills with the approved fix. Show lock release, exact-once replay, verified history and pointer recovery after repeated interruption. Demonstrate operator diagnostics and action-path independence with the recorder unhealthy. Include reboot and storage-failure drills appropriate to the durability claim and retain per-invocation journal evidence.
- **Preservation and authority.** Rehearse backup, code rollback and authorized restore on a disposable copy. Verify the same committed rows and witness tip, and demonstrate that an old or mismatched restore is detected. Carry forward PR #1’s real Linux Gate B and the associated F-017 verification under B4. Those results and the objection-specific host drills are separate evidence items.

RESULT: DONE