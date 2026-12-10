"""Secret redaction for stored evidence (WP-07).

BEST-EFFORT pattern redaction, NOT a guarantee: it removes values that look like credentials
(known token shapes, `name=value` pairs whose name says secret/token/password/api key, private-key
blocks, credentials in URLs) and the literal values of secret-looking environment variables of this
process. A secret in an unrecognised shape is not removed. Stdlib only; never raises.
"""
from __future__ import annotations

import os
import re
from typing import Iterable, List, Optional, Tuple

REDACTED = "[REDACTED]"
LABEL = "best-effort pattern redaction, not a guarantee"

_SECRET_ENV_NAME = re.compile(r"(?i)(secret|token|api_?key|passw(or)?d|credential|private_?key)")
_MIN_ENV_VALUE = 8

_NAME = (r"[A-Za-z0-9_.\-]*(?:api[_\-]?key|secret|token|passw(?:or)?d|credential|private[_\-]?key|"
         r"access[_\-]?key)[A-Za-z0-9_.\-]*")

# (pattern, replacement). Order matters: whole blocks first, then shaped tokens, then name=value.
_PATTERNS: List[Tuple["re.Pattern[str]", str]] = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
                re.S), REDACTED),
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*(?:bearer|basic|token)\s+)[^\s\"']+"), r"\1" + REDACTED),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{16,}"), r"\1" + REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),                     # OpenAI / Anthropic style
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),                 # GitHub tokens
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), REDACTED),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"), REDACTED),                  # GitLab
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), REDACTED),                # AWS access key id
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), REDACTED),              # Slack
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), REDACTED),                    # Google API key
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), REDACTED),  # JWT
    (re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s/:@]+:)[^\s/@]+@"), r"\1" + REDACTED + "@"),
    # name='quoted value' / "name": "quoted value" (the whole quoted value, spaces included)
    (re.compile(r"(?i)(\b" + _NAME + r"\b[\"']?\s*[=:]\s*)([\"'])[^\"'\r\n]{4,}\2"), r"\1\2" + REDACTED + r"\2"),
    # name=value / name: value / "name": "value" (value is 6+ chars and not a plain number)
    (re.compile(r"(?i)(\b" + _NAME + r"\b[\"']?\s*[=:]\s*[\"']?)(?!\d{1,11}\b)[^\s\"',;&]{6,}"),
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


def redact_count(text: Optional[str], extra_secrets: Iterable[str] = ()) -> Tuple[str, int]:
    """(redacted text, number of replacements). Non-strings become ''."""
    if not isinstance(text, str) or not text:
        return "", 0
    n = 0
    try:
        literals = list(_env_secrets())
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
