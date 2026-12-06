import lite_prompt
from lite_prompt.errors import GitError, GitTimeout, LitePromptError, SourceError


def test_version() -> None:
    assert lite_prompt.__version__ == "0.0.1"


def test_errors_hierarchy() -> None:
    assert issubclass(GitTimeout, GitError)
    assert issubclass(SourceError, LitePromptError)
    assert issubclass(GitError, LitePromptError)
