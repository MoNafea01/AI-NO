"""A version is published by itself once it is on main, so its text must be there before."""

from pathlib import Path

import app


def test_the_changelog_has_this_version():
    changelog = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
    assert f"\n## {app.__version__}\n" in changelog.read_text(encoding="utf-8")
