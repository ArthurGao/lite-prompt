"""Token estimates (design §11): o200k_base through tiktoken, always an estimate.

tiktoken downloads the encoding file on first use into TIKTOKEN_CACHE_DIR; lite-prompt points that
at its own cache unless the environment already sets it. When the encoding cannot be loaded the
count is None with a reason, never 0 and never an exception.
"""

import os
import threading
from pathlib import Path
from typing import Protocol

import tiktoken

from lite_prompt.contracts import TokenCount

ENCODING = "o200k_base"


class Counter(Protocol):
    def count(self, text: str) -> TokenCount: ...


def default_cache_dir() -> Path:
    return Path.home() / ".cache" / "lite-prompt" / "tiktoken"


class TiktokenCounter:
    """Loads the encoding once, on the first count; a failed load is remembered for the life of
    the counter, so a missing network costs one attempt, not one per version."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loaded = False
        self._encoding: tiktoken.Encoding | None = None
        self._reason: str | None = None

    def count(self, text: str) -> TokenCount:
        encoding = self._load()
        if encoding is None:
            return TokenCount(estimate=None, reason=self._reason)
        # encode_ordinary: special-token text such as <|endoftext|> counts as plain text.
        return TokenCount(estimate=len(encoding.encode_ordinary(text)))

    def _load(self) -> tiktoken.Encoding | None:
        with self._lock:
            if not self._loaded:
                os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(default_cache_dir()))
                try:
                    self._encoding = tiktoken.get_encoding(ENCODING)
                except Exception as error:  # network, hash mismatch, disk: all mean "no estimate"
                    self._reason = f"{ENCODING} encoding unavailable ({type(error).__name__})"
                self._loaded = True
            return self._encoding


def default_counter() -> Counter:
    """The counter an app uses unless given one; tests replace this (no download in tests)."""
    return TiktokenCounter()


class FakeCounter:
    """Deterministic counter for tests: one token per whitespace-separated word."""

    def count(self, text: str) -> TokenCount:
        return TokenCount(estimate=len(text.split()))
