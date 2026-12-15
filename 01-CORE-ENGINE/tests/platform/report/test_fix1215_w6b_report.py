"""fix1215 W6b item 16 (COUNCIL-fix1215-w6b-RULING), JV-MNT-410: a legacy (non-R1) audit read that
fails is rendered NOT RECORDED, worded for its real source (the audit log, not the state writer);
it is never shown as "the audit log has no row"."""
from jarvis_platform.report import morning as M


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _Conn:
    def __init__(self, failing):
        self.failing, self.asked = failing, []

    def execute(self, sql, args=()):
        self.asked.append(args[0])
        if args[0] == self.failing:
            raise OSError("disk I/O error")
        return _Cursor([])                       # a successful read that finds no row


class LegacyAudit:
    """Shaped like the local kernel AuditLog as the report uses it: verify_chain() and .conn."""

    def __init__(self, failing):
        self.conn = _Conn(failing)

    def verify_chain(self):
        return {"intact": True}


def test_failed_read_is_not_recorded_and_empty_read_is_no_row_in_one_report(seeded, env):
    steps = M.collect("T-1")["ev"]["steps"]
    cids = [s["correlation_id"] for s in steps]
    assert len(cids) == 2 and cids[0] != cids[1]
    empty_cid, failed_cid = cids
    audit = LegacyAudit(failed_cid)
    rec = M.collect("T-1", M.Sources(audit=audit))
    assert sorted(audit.conn.asked) == sorted(cids)
    assert rec["audit_rows_unreadable"] == [failed_cid]          # was []: the failure was dropped
    assert rec["audit_source"] == "the audit log"
    lines = M.render_records(rec).splitlines()

    failed = [ln for ln in lines if failed_cid in ln]
    assert any(ln.startswith("- **NOT RECORDED**") and "could not be read from the audit log" in ln
               and "they are not shown" in ln for ln in failed)
    assert any(M.is_verified_line(ln) and "could not be read from the audit log" in ln
               and "not cross-checked" in ln for ln in failed)   # the Unresolved section says so too
    assert not any("has no row" in ln for ln in failed)          # a failed read is not "no row"
    assert not any("state writer" in ln for ln in failed)        # correct source wording

    empty = [ln for ln in lines if empty_cid in ln]
    assert any(M.is_verified_line(ln) and "the audit log has no row for it" in ln for ln in empty)
    assert not any("NOT RECORDED" in ln and "could not be read" in ln for ln in empty)


def test_state_writer_wording_is_unchanged_for_the_r1_source(seeded, env):
    # the R1 path's sentences are byte-for-byte what they were (saved reports still verify)
    cids = [s["correlation_id"] for s in M.collect("T-1")["ev"]["steps"]]
    rec = M.collect("T-1", M.Sources(audit=LegacyAudit(cids[1])))
    for source in ("the state writer", None):            # R1, and a record with no source key
        rec["audit_rows_unreadable"] = [cids[1]]
        rec["audit_source"] = source
        if source is None:
            del rec["audit_source"]
        text = M.render_records(rec)
        assert (f"correlation id `{cids[1]}` could not be read from the state writer; "
                "they are not shown") in text
        assert (f"correlation id `{cids[1]}` could not be read from the state writer; "
                "they were not cross-checked against mission_steps") in text
