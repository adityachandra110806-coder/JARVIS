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
