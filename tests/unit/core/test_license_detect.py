"""License detection feeds the capsule manifest's redistribution gate."""

from __future__ import annotations

from pathlib import Path

from revive_core.capsule.builder import detect_license


def test_mit_license_file_is_recognised(tmp_path: Path) -> None:
    (tmp_path / "LICENSE").write_text("MIT License\n\nCopyright (c) 2020 Someone\n", encoding="utf-8")
    assert detect_license(tmp_path) == ("MIT", "LICENSE")


def test_apache_license_file_is_recognised(tmp_path: Path) -> None:
    (tmp_path / "LICENSE.txt").write_text(
        "                                 Apache License\n                           Version 2.0, January 2004\n",
        encoding="utf-8",
    )
    assert detect_license(tmp_path) == ("Apache-2.0", "LICENSE.txt")


def test_pyproject_spdx_expression_is_used_when_no_license_file(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nlicense = {text = "BSD-3-Clause"}\n', encoding="utf-8"
    )
    assert detect_license(tmp_path) == ("BSD-3-Clause", "pyproject.toml")


def test_package_json_license_field_is_used(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"name": "x", "license": "ISC"}\n', encoding="utf-8")
    assert detect_license(tmp_path) == ("ISC", "package.json")


def test_unlicensed_package_json_is_not_treated_as_a_license(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"name": "x", "license": "UNLICENSED"}\n', encoding="utf-8")
    assert detect_license(tmp_path) == ("NOASSERTION", "NOASSERTION")


def test_no_license_at_all_returns_noassertion(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# hello\n", encoding="utf-8")
    assert detect_license(tmp_path) == ("NOASSERTION", "NOASSERTION")


def test_missing_tree_returns_noassertion() -> None:
    assert detect_license(None) == ("NOASSERTION", "NOASSERTION")
    assert detect_license(Path("does-not-exist")) == ("NOASSERTION", "NOASSERTION")
