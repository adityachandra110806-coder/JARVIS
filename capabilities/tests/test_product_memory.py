import subprocess
import sys
import textwrap

from capabilities.product_memory import ProductMemory


def test_remember_recall_roundtrip(tmp_path):
    db = str(tmp_path / "mem.db")
    m = ProductMemory(db)
    m.remember("user:aditya", "favorite_language", "python")
    assert m.recall("user:aditya", "favorite_language") == "python"
    m.close()


def test_namespace_boundary_enforced(tmp_path):
    db = str(tmp_path / "mem.db")
    m = ProductMemory(db)
    m.remember("user:a", "secret", "a-secret")
    m.remember("user:b", "secret", "b-secret")
    assert m.recall("user:a", "secret") == "a-secret"
    assert m.recall("user:b", "secret") == "b-secret"
    assert m.recall("user:c", "secret") is None
    m.close()


def test_update_overwrites(tmp_path):
    db = str(tmp_path / "mem.db")
    m = ProductMemory(db)
    m.remember("ns", "k", "v1")
    m.remember("ns", "k", "v2")
    assert m.recall("ns", "k") == "v2"
    m.close()


def test_survives_real_process_boundary(tmp_path):
    """Not an in-process check: two genuinely separate `python` subprocesses,
    the second started only after the first has fully exited."""
    import os

    db = str(tmp_path / "mem.db")
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    writer = (
        "from capabilities.product_memory import ProductMemory\n"
        f"m = ProductMemory({db!r})\n"
        "m.remember('user:aditya', 'last_topic', 'jarvis tier-1 campaign')\n"
        "m.close()\n"
    )
    reader = (
        "from capabilities.product_memory import ProductMemory\n"
        f"m = ProductMemory({db!r})\n"
        "print(m.recall('user:aditya', 'last_topic'))\n"
        "m.close()\n"
    )
    proc1 = subprocess.run(
        [sys.executable, "-c", writer],
        cwd=repo_root, capture_output=True, text=True, timeout=15,
    )
    assert proc1.returncode == 0, proc1.stderr
    proc2 = subprocess.run(
        [sys.executable, "-c", reader],
        cwd=repo_root, capture_output=True, text=True, timeout=15,
    )
    assert proc2.returncode == 0, proc2.stderr
    assert proc2.stdout.strip() == "jarvis tier-1 campaign"
