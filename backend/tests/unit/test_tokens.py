"""Token estimates (design §11). These tests never download: tiktoken's download boundary
(`tiktoken.load.read_file`) is replaced by a stub that fails, and the in-process encoding cache is
emptied, so the only way to an encoding is a file already in the cache directory."""

import hashlib
import os
import pwd
import shutil
import tempfile
from pathlib import Path

import pytest
import tiktoken.load
import tiktoken.registry

from lite_prompt.contracts import TokenCount
from lite_prompt.tokens import Counter, FakeCounter, TiktokenCounter

O200K_URL = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
O200K_CACHE_NAME = hashlib.sha1(O200K_URL.encode()).hexdigest()


class DownloadBlocked(Exception):
    pass


@pytest.fixture
def downloads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Blocks tiktoken's downloads; returns the URLs it tried."""
    tried: list[str] = []

    def blocked(blobpath: str) -> bytes:
        tried.append(blobpath)
        raise DownloadBlocked(f"test blocked the download of {blobpath}")

    monkeypatch.setattr(tiktoken.load, "read_file", blocked)
    monkeypatch.setattr(tiktoken.registry, "ENCODINGS", {})
    return tried


def test_fake_counter_is_deterministic() -> None:
    counter: Counter = FakeCounter()
    assert counter.count("one two  three\nfour") == TokenCount(estimate=4)
    assert counter.count("") == TokenCount(estimate=0)


def test_missing_encoding_gives_no_estimate_with_a_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, downloads: list[str]
) -> None:
    cache = tmp_path / "empty-cache"
    cache.mkdir()
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(cache))

    counter = TiktokenCounter()
    result = counter.count("hello world")

    assert result.estimate is None
    assert result.encoding == "o200k_base"
    assert result.reason == "o200k_base encoding unavailable (DownloadBlocked)"
    assert downloads == [O200K_URL]
    assert list(cache.iterdir()) == []
    # The failure is remembered: no second download attempt per count.
    assert counter.count("again") == result
    assert downloads == [O200K_URL]


def test_cache_dir_defaults_under_lite_prompt_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, downloads: list[str]
) -> None:
    monkeypatch.delenv("TIKTOKEN_CACHE_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    TiktokenCounter().count("x")
    assert os.environ["TIKTOKEN_CACHE_DIR"] == str(tmp_path / ".cache/lite-prompt/tiktoken")


def test_cache_dir_set_by_the_environment_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, downloads: list[str]
) -> None:
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path / "mine"))
    TiktokenCounter().count("x")
    assert os.environ["TIKTOKEN_CACHE_DIR"] == str(tmp_path / "mine")


def _cached_o200k() -> Path | None:
    """An o200k_base file already on this machine, in a directory tiktoken caches into."""
    real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    for directory in (
        real_home / ".cache/lite-prompt/tiktoken",
        Path(tempfile.gettempdir()) / "data-gym-cache",
    ):
        candidate = directory / O200K_CACHE_NAME
        if candidate.is_file():
            return candidate
    return None


def test_real_count_from_a_cached_encoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, downloads: list[str]
) -> None:
    cached = _cached_o200k()
    if cached is None:
        pytest.skip("o200k_base is not cached on this machine; the real count needs no network")
    print(f"using cached o200k_base from {cached}")
    cache = tmp_path / "cache"
    cache.mkdir()
    shutil.copy(cached, cache / O200K_CACHE_NAME)
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(cache))

    counter = TiktokenCounter()
    assert counter.count("hello world") == TokenCount(estimate=2)
    # Special-token text is counted as plain text, never rejected.
    assert counter.count("<|endoftext|>").estimate == 7
    assert counter.count("") == TokenCount(estimate=0)
    assert downloads == []
