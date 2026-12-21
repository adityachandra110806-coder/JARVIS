"""JV-SEC-1700 / JV-SEC-1712 / JV-GOV-1701 (Council fix1215 W3 item 29): supply-chain lint for
HARDWARE_RUNBOOK.md and the deploy trees.

* no command pipes anything into a shell (`curl ... | sh`, `wget ... | sudo bash`, ...);
* every `pip install` in the runbook's Stage 4 block is hash-locked and binary-only;
* Stage 14 installs a version-pinned artifact only after `sha256sum -c` against a recorded hash,
  and says truthfully where JARVIS_PLANNER_PROVIDER is read.

Read-only text checks. They do not prove that the documented commands work on a host."""
import pathlib
import re

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
RUNBOOK = REPO / "02-DOCUMENTATION" / "03-governance" / "HARDWARE_RUNBOOK.md"
DEPLOY_TREES = (REPO / "deploy", REPO / "01-CORE-ENGINE" / "deploy")
pytestmark = pytest.mark.skipif(not RUNBOOK.is_file(),
                                reason="02-DOCUMENTATION absent (deployed JARVIS_APP layout)")

# `|` then (optionally sudo/env/exec with flags or VAR=value words) then a shell name.
_PIPE_TO_SHELL = re.compile(
    r"\|\s*(?:(?:sudo|env|exec|nohup|command)\s+(?:(?:-\S+|\w+=\S*)\s+)*)*"
    r"(?:/\S*/)?(?:ba|z|da|k|a|c|tc|fi)?sh\b(?![.\w-])")
_PIP_INSTALL = re.compile(r"\bpip3?\s+install\b|-m\s+pip\s+install\b")
_SCRIPT_SUFFIXES = {".sh", ".bash", ".service", ".timer", ".socket", ".conf", ".yml", ".yaml",
                    ".ps1", ".py", ".rules", ".env", ".example", ".txt", ".sql", ""}


def code_lines(markdown: str):
    """(line number, line) for every non-comment line inside a fenced code block."""
    out, fenced = [], False
    for n, ln in enumerate(markdown.splitlines(), 1):
        if ln.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced and ln.strip() and not ln.lstrip().startswith("#"):
            out.append((n, ln))
    return out


def command_lines(name: str, text: str):
    """Lines to lint: fenced code of a Markdown file, or every non-comment line of another file."""
    if name.lower().endswith(".md"):
        return code_lines(text)
    return [(n, ln) for n, ln in enumerate(text.splitlines(), 1)
            if ln.strip() and not ln.lstrip().startswith("#")]


def pipe_to_shell_problems(name: str, text: str):
    return [f"{name}:{n}: pipes into a shell: {ln.strip()[:120]}"
            for n, ln in command_lines(name, text) if _PIPE_TO_SHELL.search(ln)]


def unhashed_pip_problems(name: str, text: str):
    """A pip install must carry --require-hashes AND --only-binary=:all: (continuation lines are
    joined first)."""
    joined, buf, start = [], "", 0
    for n, ln in command_lines(name, text):
        if not buf:
            start = n
        buf += ln.rstrip()
        if buf.endswith("\\"):
            buf = buf[:-1] + " "
            continue
        joined.append((start, buf))
        buf = ""
    if buf:
        joined.append((start, buf))
    out = []
    for n, ln in joined:
        if _PIP_INSTALL.search(ln) and not ("--require-hashes" in ln
                                           and "--only-binary=:all:" in ln):
            out.append(f"{name}:{n}: pip install without --require-hashes --only-binary=:all:: "
                       f"{ln.strip()[:120]}")
    return out


def stage(runbook: str, title_prefix: str) -> str:
    m = re.search(rf"^## {re.escape(title_prefix)}.*?(?=^## |\Z)", runbook, re.S | re.M)
    assert m, f"runbook section {title_prefix!r} not found"
    return m.group(0)


def _runbook() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


# ------------------------------------------------------------------ the linters diagnose fixtures

UNSAFE = [
    "curl -fsSL https://ollama.com/install.sh | sh",
    "curl -fsSL https://example.test/i.sh | sudo bash",
    "wget -qO- https://example.test/i.sh | sudo -E bash -",
    "curl https://example.test/i.sh |sh -s -- --yes",
    "curl https://example.test/i.sh | env FOO=1 /bin/sh",
    "curl https://example.test/i.sh | /usr/bin/dash",
    "  curl https://example.test/i.sh | zsh",
]
SAFE = [
    'echo "${OLLAMA_SHA256}  ${ARTIFACT}" | sha256sum -c -',
    "systemctl show jarvis | grep MainPID",
    "git log | head -n 5",
    "cat keys | ssh host 'cat >> authorized_keys'",
    "printf '%s' x | shasum -a 256",
    "ls | sh-wrapper",
    "bash ./install.sh",
]
VERIFIED_INSTALL = '''```bash
( set -euo pipefail
OLLAMA_VERSION='v9.9.9'
OLLAMA_SHA256='0000000000000000000000000000000000000000000000000000000000000000'
d="$(mktemp -d)"
curl -fsSL -o "$d/ollama.tgz" "https://example.test/${OLLAMA_VERSION}/ollama-linux-amd64.tgz"
( cd "$d" && echo "${OLLAMA_SHA256}  ollama.tgz" | sha256sum -c - )
sudo tar -C /usr/local -xzf "$d/ollama.tgz"
)
```'''


@pytest.mark.parametrize("line", UNSAFE)
def test_pipe_to_shell_fixture_is_rejected(line):
    assert pipe_to_shell_problems("fixture.sh", line + "\n")
    assert pipe_to_shell_problems("fixture.md", f"text\n```bash\n{line}\n```\n")


@pytest.mark.parametrize("line", SAFE)
def test_safe_pipeline_fixture_is_accepted(line):
    assert pipe_to_shell_problems("fixture.sh", line + "\n") == []


def test_verified_install_fixture_is_accepted_and_prose_or_comments_are_not_linted():
    assert pipe_to_shell_problems("fixture.md", VERIFIED_INSTALL) == []
    prose = "Never run `curl x | sh`.\n```bash\n# never: curl x | sh\ntrue\n```\n"
    assert pipe_to_shell_problems("fixture.md", prose) == []


def test_unhashed_pip_fixture_is_rejected_and_hash_locked_form_accepted():
    bad = ("```bash\nsudo -H /srv/jarvis/venv/bin/python -I -m pip install --upgrade pip\n"
           "pip install pytest==9.2.0 pytest-cov\n"
           "pip3 install --require-hashes -r r.txt\n"
           "pip install --only-binary=:all: -r r.txt\n```\n")
    assert len(unhashed_pip_problems("fixture.md", bad)) == 4
    good = ("```bash\nsudo -H /srv/jarvis/venv/bin/python -I -m pip install \\\n"
            "  --disable-pip-version-check --no-input --require-hashes --only-binary=:all: \\\n"
            "  -r requirements-jarvis-kernel.txt\n```\n")
    assert unhashed_pip_problems("fixture.md", good) == []


# ------------------------------------------------------------------ the repository itself

def test_no_pipe_to_shell_in_runbook_or_deploy():
    problems = pipe_to_shell_problems("HARDWARE_RUNBOOK.md", _runbook())
    scanned = 0
    for tree in DEPLOY_TREES:
        if not tree.is_dir():
            continue
        for p in sorted(tree.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            if p.suffix.lower() not in _SCRIPT_SUFFIXES and p.suffix.lower() != ".md":
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            scanned += 1
            problems += pipe_to_shell_problems(str(p.relative_to(REPO)).replace("\\", "/"), text)
    assert scanned > 20, "the deploy trees were not found; the lint scanned nothing"
    assert problems == [], "\n".join(problems)


def test_runbook_stage4_pip_installs_are_hash_locked_and_binary_only():
    s4 = stage(_runbook(), "STAGE 4 ")
    assert any(_PIP_INSTALL.search(ln) for _n, ln in code_lines(s4)), \
        "the Stage 4 code block no longer installs anything: update this test"
    assert unhashed_pip_problems("HARDWARE_RUNBOOK.md", s4) == []


def test_dev_pytest_pin_matches_the_hash_locked_file_stage4_installs():
    """Replaces the old `pytest==X on a pip install line` runbook check (JV-SEC-1712): the pin the
    host gets is the one in the hash-locked file Stage 4 installs."""
    s4 = stage(_runbook(), "STAGE 4 ")
    assert 'LOCK="$CHECKOUT/deploy/wsl/requirements-jarvis-kernel.txt"' in s4
    assert '-r "$LOCK"' in s4
    lock = (REPO / "deploy" / "wsl" / "requirements-jarvis-kernel.txt").read_text(encoding="utf-8")
    locked = set(re.findall(r"^pytest==([0-9][0-9A-Za-z.]*)\s+--hash=sha256:[0-9a-f]{64}", lock, re.M))
    dev = (REPO / "01-CORE-ENGINE" / "requirements-dev.txt").read_text(encoding="utf-8")
    dev_pins = set(re.findall(r"^pytest==([0-9][0-9A-Za-z.]*)", dev, re.M))
    assert len(locked) == 1 and locked == dev_pins, (locked, dev_pins)


def test_runbook_stage14_installs_a_pinned_artifact_after_sha256_verification():
    s14 = stage(_runbook(), "STAGE 14 ")
    assert "install.sh" not in s14
    lines = [ln for _n, ln in code_lines(s14)]
    check = next((i for i, ln in enumerate(lines) if "sha256sum -c" in ln), None)
    install = next((i for i, ln in enumerate(lines) if re.search(r"\btar\b.*-x|\binstall\b -", ln)),
                   None)
    assert check is not None and install is not None and check < install, \
        "the artifact must be verified with sha256sum -c BEFORE it is unpacked/installed"
    assert any("set -euo pipefail" in ln for ln in lines), "a failed check must stop the block"
    assert any(re.search(r"OLLAMA_VERSION=", ln) for ln in lines)
    assert any(re.search(r"OLLAMA_SHA256=", ln) for ln in lines)
    assert not any(re.search(r"/latest/|releases/latest", ln) for ln in lines), "not version-pinned"


def test_runbook_stage14_says_where_the_planner_provider_is_read():
    s14 = stage(_runbook(), "STAGE 14 ")
    assert "does not read `JARVIS_PLANNER_PROVIDER`" not in s14
    assert "jarvis_platform/planner/factory.py" in s14
    src = (REPO / "01-CORE-ENGINE" / "jarvis_platform" / "planner" / "factory.py").read_text(
        encoding="utf-8")
    assert 'os.environ.get("JARVIS_PLANNER_PROVIDER"' in src, "the runbook claim is stale"
    prov = (REPO / "01-CORE-ENGINE" / "jarvis_platform" / "planner" / "providers.py").read_text(
        encoding="utf-8")
    assert 'os.environ.get("JARVIS_OLLAMA_MODEL"' in prov, "the runbook claim is stale"
