"""Secret redaction for stored evidence (WP-07).

BEST-EFFORT pattern redaction, NOT a guarantee: it removes values that look like credentials
(known token shapes, `name=value` pairs whose name says secret/token/password/api key, private-key
blocks, credentials in URLs) and the literal values of secret-looking environment variables of this
process. A secret in an unrecognised shape is not removed. Stdlib only; never raises.

`redact_patterns` is the pattern pass alone (no environment literals): the Morning Report uses it
on every untrusted value it prints, so that the daemon that renders and the CLI that verifies give
the same text whatever their environments hold. `redact_argv` handles a command line, where a
secret is often its own argument (`--password X`, `-u user:pass`, `-H "Authorization: ..."`).
"""
from __future__ import annotations

import os
import re
from typing import Iterable, List, Optional, Tuple

REDACTED = "[REDACTED]"
LABEL = "best-effort pattern redaction, not a guarantee"

# JV-SEC-954: a name ending in _URL / _DSN (DATABASE_URL, REDIS_URL, SENTRY_DSN) is a secret name
# too: such values routinely carry credentials.
_SECRET_ENV_NAME = re.compile(r"(?i)(secret|token|api_?key|passw(or)?d|credential|private_?key"
                              r"|[_\-](?:url|dsn)$)")
_MIN_ENV_VALUE = 8

_NAME = (r"(?:[A-Za-z0-9_.\-]*(?:api[_\-]?key|secret|token|passw(?:or)?d|credential|private[_\-]?key|"
         r"access[_\-]?key)[A-Za-z0-9_.\-]*"
         r"|[A-Za-z0-9_.\-]*[A-Za-z0-9][_\-](?:url|dsn))")

# (pattern, replacement). Order matters: whole blocks first, then shaped tokens, then name=value.
_PATTERNS: List[Tuple["re.Pattern[str]", str]] = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
                re.S), REDACTED),
    (re.compile(r"(?i)\b((?:proxy-)?authorization\s*[:=]\s*(?:bearer|basic|token|digest|negotiate)\s+)"
                r"[^\s\"']+"), r"\1" + REDACTED),
    # no scheme word: only a long token-shaped value (so "authorization: denied" stays readable)
    (re.compile(r"(?i)\b((?:proxy-)?authorization\s*[:=]\s*)[A-Za-z0-9._~+/=\-]{12,}"), r"\1" + REDACTED),
    (re.compile(r"(?i)\b((?:set-)?cookie\s*:\s*)(?!\s|\[REDACTED\])[^\r\n\"']+"), r"\1" + REDACTED),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{16,}"), r"\1" + REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),                     # OpenAI / Anthropic style
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),                 # GitHub tokens
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), REDACTED),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"), REDACTED),                  # GitLab
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), REDACTED),                # AWS access key id
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), REDACTED),              # Slack
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), REDACTED),                    # Google API key
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), REDACTED),  # JWT
    # credentials in a URI; the user part may be empty (redis://:password@host), JV-SEC-954
    (re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s/:@]*:)[^\s/@]+@"), r"\1" + REDACTED + "@"),
    # name='quoted value' / "name": "quoted value" (the whole quoted value, spaces included)
    (re.compile(r"(?i)(\b" + _NAME + r"\b[\"']?\s*[=:]\s*)([\"'])[^\"'\r\n]{4,}\2"), r"\1\2" + REDACTED + r"\2"),
    # name=value / name: value / "name": "value" (value is 6+ chars and not a plain number)
    # (`name::rest` is not a value: a pytest node id such as tests/test_token.py::test_x stays readable)
    (re.compile(r"(?i)(\b" + _NAME + r"\b[\"']?\s*(?:=|:(?!:))\s*[\"']?)(?!\d{1,11}\b)[^\s\"',;&]{6,}"),
     r"\1" + REDACTED),
]


def _env_secrets() -> List[str]:
    out = []
    try:
        for k, v in os.environ.items():
            if isinstance(v, str) and len(v) >= _MIN_ENV_VALUE and _SECRET_ENV_NAME.search(k):
                out.append(v)
    except Exception:
        return []
    return sorted(set(out), key=len, reverse=True)


def redact_count(text: Optional[str], extra_secrets: Iterable[str] = (), *,
                 env: bool = True) -> Tuple[str, int]:
    """(redacted text, number of replacements). Non-strings become ''. env=False skips the
    environment-literal pass (patterns only: the same result in every process)."""
    if not isinstance(text, str) or not text:
        return "", 0
    n = 0
    try:
        literals = list(_env_secrets()) if env else []
        literals += [s for s in extra_secrets if isinstance(s, str) and len(s) >= 4]
        for secret in literals:
            if secret in text:
                n += text.count(secret)
                text = text.replace(secret, REDACTED)
        for pat, repl in _PATTERNS:
            text, k = pat.subn(repl, text)
            n += k
    except Exception:
        # Fail closed: if redaction itself breaks, store nothing rather than raw text.
        return "[REDACTION FAILED: text withheld]", n + 1
    return text, n


def redact(text: Optional[str], extra_secrets: Iterable[str] = ()) -> str:
    return redact_count(text, extra_secrets)[0]


def redact_patterns(text: Optional[str]) -> str:
    """Pattern pass only (no environment literals); deterministic across processes."""
    return redact_count(text, env=False)[0]


# ------------------------------------------------------------------ command lines
_FLAG_NAME = re.compile(r"(?i)^--?(?:" + _NAME + r"|pass|passphrase|pwd|auth|bearer)$")
_ASSIGN = re.compile(r"(?i)^((?:--?|/)?(?:" + _NAME + r"|pass|passphrase|pwd|auth)[=:])(?!:)(.+)$", re.S)
_USER_EQ = re.compile(r"^(--(?:proxy-)?user=)(.+)$", re.S)
_USER_FLAGS = ("-u", "--user", "--proxy-user")
_HEADER_FLAGS = ("-H", "--header", "--proxy-header")
_HEADER_SECRET = re.compile(r"(?i)^\s*((?:proxy-)?authorization|(?:set-)?cookie|[a-z0-9\-]*(?:api[_\-]?key|"
                            r"token|secret|auth)[a-z0-9\-]*)\s*:")
# Clients whose `-p<value>` / `-p <value>` is a password (elsewhere -p means something else).
_P_IS_PASSWORD = ("mysql", "mysqldump", "mysqladmin", "mariadb", "mariadb-dump", "sshpass")


def _base(arg0: str) -> str:
    name = re.split(r"[\\/]", arg0)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _user_pass(value: str) -> str:
    """`user:pass` -> `user:[REDACTED]` (a value with no colon is a bare user name: kept)."""
    user, sep, secret = value.partition(":")
    return f"{user}:{REDACTED}" if sep and secret else value


def redact_argv(argv: Iterable[str], *, env: bool = True) -> List[str]:
    """A command line with its secrets removed, best-effort. Beyond the per-argument pattern pass:
    the value after a secret-named flag (`--password X`, `--token X`, `--api-key X`), `name=value`
    / `--name=value` of any length, `-u user:pass`, a secret header after `-H`, and `-p<value>` for
    known password-taking clients. Last, the pattern pass runs over the joined line (a secret split
    across arguments, e.g. `Authorization:` `Bearer` `<token>`); if that changes anything the result
    is ONE joined, redacted string. Never raises: on any error the whole command is withheld."""
    try:
        one = (lambda t: redact(t)) if env else redact_patterns
        args = [a if isinstance(a, str) else str(a) for a in argv]
        out: List[str] = []
        p_client = bool(args) and _base(args[0]) in _P_IS_PASSWORD
        pending = ""                       # what the previous flag says about this argument
        for i, a in enumerate(args):
            if pending:
                kind, pending = pending, ""
                if kind == "hide":
                    out.append(REDACTED)
                elif kind == "user":
                    out.append(one(_user_pass(a)))
                else:                      # header
                    m = _HEADER_SECRET.match(a)
                    out.append(f"{m.group(1)}: {REDACTED}" if m else one(a))
                continue
            if i == 0:
                out.append(one(a))
                continue
            if p_client and a.startswith("-p") and not a.startswith("--") and len(a) > 2:
                out.append("-p" + REDACTED)
            elif _FLAG_NAME.match(a) or (p_client and a == "-p"):
                pending = "hide"
                out.append(a)
            elif a in _USER_FLAGS:
                pending = "user"
                out.append(a)
            elif a in _HEADER_FLAGS:
                pending = "header"
                out.append(a)
            elif _ASSIGN.match(a):
                out.append(_ASSIGN.match(a).group(1) + REDACTED)
            elif _USER_EQ.match(a):
                m = _USER_EQ.match(a)
                out.append(m.group(1) + one(_user_pass(m.group(2))))
            else:
                out.append(one(a))
        joined = " ".join(out)
        whole = redact_patterns(joined)
        return [whole] if whole != joined else out
    except Exception:
        return ["[REDACTION FAILED: command withheld]"]
