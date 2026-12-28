import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools.checks import languages
from tools.checks.languages import Declaration

DECLARATION = Declaration(
    required={"code": None, "scroll": "data/scroll.yaml"},
    shared=frozenset({"refusals"}),
    optional=frozenset({"routines"}),
)
BUNDLED = {"data/scroll.yaml": frozenset({"en"})}


def _measure(documents: dict[str, dict[str, object]]) -> languages.Report:
    return languages.measure(DECLARATION, documents, BUNDLED)


def test_every_installed_pack_declares_its_blocks_and_carries_the_required_ones() -> None:
    report = languages.check_installed_packs()

    assert not report.has_failures(), "\n".join(languages.describe(report))


def test_a_missing_required_block_fails_the_check() -> None:
    report = _measure({"fr": {"code": "fr", "refusals": []}})

    assert report.languages[0].missing["required"] == ("scroll",)
    assert report.has_failures()


def test_a_required_block_may_come_from_its_bundled_data_file() -> None:
    report = _measure({"en": {"code": "en", "refusals": []}})

    assert report.languages[0].missing["required"] == ()
    assert not report.has_failures()


def test_a_missing_shared_or_optional_block_is_reported_without_failing() -> None:
    report = _measure({"en": {"code": "en", "refusals": []}, "fr": {"code": "fr", "scroll": {}}})
    french = report.languages[1]

    assert french.missing["shared"] == ("refusals",)
    assert french.missing["optional"] == ("routines",)
    assert not report.has_failures()


def test_an_undeclared_block_fails_the_check() -> None:
    report = _measure({"en": {"code": "en", "refusals": [], "surprise": 1}})

    assert report.languages[0].undeclared == ("surprise",)
    assert report.has_failures()


def test_a_shared_block_no_pack_carries_fails_the_check() -> None:
    report = _measure({"en": {"code": "en"}})

    assert report.unused_shared == ("refusals",)
    assert report.has_failures()


def test_coverage_counts_come_from_the_declaration() -> None:
    report = _measure({"en": {"code": "en", "routines": {}}})

    assert dict(report.languages[0].carried) == {"required": 2, "shared": 0, "optional": 1}
    assert dict(report.languages[0].totals) == {"required": 2, "shared": 1, "optional": 1}


def test_a_block_declared_under_two_kinds_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "blocks.yaml"
    path.write_text("required: {code: {}}\nshared: [code]\noptional: []\n", encoding="utf-8")

    with pytest.raises(ValueError, match="more than one kind"):
        languages.read_declaration(path)


def test_the_command_exits_clean_on_the_shipped_packs(capsys: pytest.CaptureFixture) -> None:
    exit_code = languages.main([])

    assert exit_code == 0
    assert "en: required" in capsys.readouterr().out


@pytest.mark.parametrize("value", [False, 0, {}])
def test_a_false_or_empty_value_still_counts_as_present(value: object) -> None:
    report = _measure({"fr": {"code": "fr", "scroll": value, "refusals": []}})

    assert not report.has_failures()


def test_a_null_shared_block_does_not_cover_other_languages() -> None:
    report = _measure({"en": {"code": "en", "refusals": None}})

    assert report.unused_shared == ("refusals",)
    assert report.has_failures()


def _run_checker(root: Path, pack: str) -> subprocess.CompletedProcess[str]:
    source = Path(__file__).resolve().parents[2]
    for module in ("runtime/__init__.py", "runtime/lang.py", "tools/checks/languages.py"):
        (root / module).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / module, root / module)

    packs = root / "data" / "lang"
    packs.mkdir(parents=True)
    declaration = (
        "required: {code: {}, confirm: {}, scroll: {bundled_in: data/scroll.yaml}}\n"
        "shared: []\noptional: []\n"
    )
    (root / "data/languageblocks.yaml").write_text(declaration, encoding="utf-8")
    (root / "data/scroll.yaml").write_text("es: null\nfr: {}\n", encoding="utf-8")
    (packs / "es.yaml").write_text(pack, encoding="utf-8")
    (packs / "fr.yaml").write_text("code: fr\nconfirm: {}\n", encoding="utf-8")

    return subprocess.run(
        [sys.executable, "-m", "tools.checks.languages"], cwd=root, text=True, capture_output=True, check=False
    )


@pytest.mark.parametrize(
    ("pack", "diagnostic"),
    [
        ("code: es\nconfirm: null\nscroll: {}\n", "missing required: confirm"),
        ("code: es\nconfirm: {}\n", "missing required: scroll"),
        ("confirm: {}\nscroll: {}\n", "es.yaml: expected a mapping with code: es"),
        ("code: fr\nconfirm: {}\n", "es.yaml: expected a mapping with code: es"),
        ("code: [\n", "es.yaml: invalid YAML"),
        ("code: es\nno: []\n", "es.yaml: expected text block names"),
        ("code: es\nextra: {}\n0: {}\n", "es.yaml: expected text block names"),
    ],
)
def test_the_command_reports_a_broken_pack_and_continues(tmp_path: Path, pack: str, diagnostic: str) -> None:
    result = _run_checker(tmp_path, pack)

    assert result.returncode == 1
    assert result.stderr == ""
    assert diagnostic in result.stdout
    assert "fr: required 3/3" in result.stdout
