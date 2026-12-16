"""COUNCIL-fix1215-w6a items 2 and 3 (documentation fixes, static tests only)."""
from jarvis_platform.tools import _containment_boot as boot
from jarvis_platform.tools import containment


def _flat(text):
    return " ".join(text.split())


def test_both_docstrings_state_usr_descendants_and_usr_local_are_readable():
    """Item 2, JV-SEC-757: a Linux runtime prefix of /usr makes /usr and all its descendants,
    /usr/local included, readable; narrowing is deferred to Linux tests."""
    for doc in (_flat(boot.__doc__), _flat(containment.__doc__)):
        assert "COUNCIL-fix1215-w6a item 2" in doc
        part = doc.split("COUNCIL-fix1215-w6a item 2", 1)[1][:500]
        assert "runtime prefix of /usr" in part
        assert "/usr AND ALL ITS DESCENDANTS, /usr/local included, readable under the current policy" in part
        assert "Narrowing the roots is DEFERRED until Linux tests establish both the narrower boundary" in part
        assert "compatibility with the approved workloads" in part


def test_hook_clearing_allowlist_entry_is_explained_by_interpreter_finalization():
    """Item 3, JV-SEC-758: the comment directly above the allowlisted hook-clearing event says
    CPython emits it during interpreter finalization and that this is why it is allowed."""
    event = "cpython._PySys_ClearAuditHooks"
    assert event in boot._ALLOWED_EVENTS
    with open(boot.__file__, encoding="utf-8") as f:
        lines = f.read().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("_ALLOWED_EVENTS = frozenset({"))
    entry = next(i for i in range(start, len(lines)) if lines[i].strip() == f'"{event}",')
    comment = []
    i = entry - 1
    while lines[i].strip().startswith("#"):
        comment.insert(0, lines[i].strip().lstrip("#").strip())
        i -= 1
    text = " ".join(comment)
    assert "JV-SEC-758" in text and "COUNCIL-fix1215-w6a item 3" in text
    assert "CPython emits the hook-clearing event below itself during INTERPRETER FINALIZATION" in text
    assert "That is the reason for its allowlist entry" in text
    assert "DEFERRED to a separate review" in text
