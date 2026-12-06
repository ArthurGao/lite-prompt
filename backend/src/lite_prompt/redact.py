"""Masking secrets in text that leaves the process (design §13.8)."""

import re

_URL_CREDENTIALS = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^/\s@]+@", re.IGNORECASE)
_KEY_VALUE = re.compile(r"(?P<key>\b(?:token|password|passwd|secret)\s*[=:]\s*)\S+", re.IGNORECASE)
_AUTH_HEADER = re.compile(r"(?P<key>authorization\s*:\s*)\S+(?:\s+\S+)?", re.IGNORECASE)


def redact(text: str) -> str:
    text = _URL_CREDENTIALS.sub(r"\g<scheme>***@", text)
    text = _AUTH_HEADER.sub(r"\g<key>***", text)
    return _KEY_VALUE.sub(r"\g<key>***", text)


def first_line(stderr: str) -> str:
    """The first non-empty line of git's stderr, redacted: what the API shows of a git failure."""
    for line in stderr.splitlines():
        if line.strip():
            return redact(line.strip())
    return ""
