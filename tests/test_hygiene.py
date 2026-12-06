"""Repo hygiene: fleet domain only, review language, no em dash, no local paths, packaging."""

import csv
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "build", "dist", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"}
TEXT_EXT = {".py", ".md", ".toml", ".csv", ".json", ".txt", ".html", ".yml", ".yaml", ".cfg", ""}
EM_DASH = chr(0x2014)
LOCAL_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]|[\\/](Users|home)[\\/]")


def text_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in SKIP_DIRS or part.endswith(".egg-info")
                                  for part in p.relative_to(ROOT).parts):
            continue
        if p.suffix in TEXT_EXT or p.name in {"LICENSE", ".gitignore", ".gitattributes"}:
            out.append(p)
    return sorted(out)


FILES = text_files()
ID = {"ids": lambda p: p.relative_to(ROOT).as_posix()}


def test_found_text_files():
    names = {p.name for p in FILES}
    assert {"README.md", "pyproject.toml", "LICENSE", "ci.yml", "findings.csv",
            "transactions.csv", "vehicles.csv", "telematics.csv", "policy.toml", "report.html",
            "report.json", "report.txt", "example-report.html", "_style.py"} <= names


@pytest.mark.parametrize("path", FILES, **ID)
def test_no_em_dash(path):
    assert EM_DASH not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", FILES, **ID)
def test_unix_line_endings(path):
    assert b"\r" not in path.read_bytes()


# Words from the project this repo was cut from. Built in pieces so this file does not trip
# its own check.
OLD_WORDS = [re.compile(x, re.I) for x in (
    "dis" + "patch", "inci" + "dent", "ambu" + "lance", "turn" + "out", "mutual" + " aid",
    r"\bnf" + r"pa\b", "para" + "medic", "pati" + "ent", "hospi" + "tal", "ems" + "_response",
    "ems" + "-response", "on" + "_scene", "en" + "_route", "response" + " time")]
OLD_CASED = [re.compile(x) for x in (r"\bE" + r"MS\b", r"\bC" + r"AD\b", r"\bE" + r"R0\d\d")]
DOMAIN = [p for p in FILES if p.relative_to(ROOT).parts[0] in ("src", "tests", "docs")
          or p.name == "README.md"]


@pytest.mark.parametrize("path", DOMAIN, **ID)
def test_no_words_from_the_old_domain(path):
    text = path.read_text(encoding="utf-8")
    for rx in OLD_WORDS + OLD_CASED:
        assert not rx.search(text), (rx.pattern, path.name)


def test_old_word_check_catches_them():
    sample = ("the " + "ambu" + "lance " + "dis" + "patch " + "E" + "MS " + "inci" + "dent "
              + "turn" + "out")
    assert sum(bool(rx.search(sample)) for rx in OLD_WORDS + OLD_CASED) >= 5
    assert not any(rx.search("fuel card vehicle telematics odometer") for rx in
                   OLD_WORDS + OLD_CASED)


# Findings are patterns to review. No output may accuse anyone.
ACCUSING = re.compile(r"\b(" + "|".join(("the" + "ft", "fra" + "ud\\w*", "sto" + "le",
                                         "sto" + "len", "ste" + "al\\w*", "guil" + "ty",
                                         "cul" + "prit", "embez" + "zl\\w*", "thi" + "ef",
                                         "thie" + "ves", "pil" + "fer\\w*", "skim" + "ming",
                                         "wrong" + "doer")) + r")\b", re.I)
SPEAKS = [p for p in FILES if p.relative_to(ROOT).parts[0] in ("src", "docs", "examples")
          or p.name == "README.md"]


@pytest.mark.parametrize("path", SPEAKS, **ID)
def test_no_accusing_words(path):
    m = ACCUSING.search(path.read_text(encoding="utf-8"))
    assert not m, (m.group(0) if m else "", path.name)


def test_accusing_check_catches_them():
    for w in ("the" + "ft", "Fra" + "ud", "fra" + "udulent", "sto" + "le", "guil" + "ty",
              "ste" + "aling"):
        assert ACCUSING.search(f"a {w} here"), w
    assert not ACCUSING.search("a pattern to review, steady fall, guilder, theme")


def test_outputs_frame_patterns_to_review():
    for name in ("report.txt", "report.html"):
        text = " ".join((ROOT / "examples" / "demo" / "out" / name).read_text(
            encoding="utf-8").split())
        assert "pattern to review" in text and "if a pattern is confirmed" in text


PUBLIC = [p for p in FILES
          if p.relative_to(ROOT).parts[0] in ("docs", "examples") or p.name == "README.md"]


@pytest.mark.parametrize("path", PUBLIC, **ID)
def test_no_local_paths_in_public_files(path):
    assert not LOCAL_PATH.search(path.read_text(encoding="utf-8"))


def test_local_path_regex_works():
    assert LOCAL_PATH.search("C:" + chr(92) + "x") and LOCAL_PATH.search("/" + "home" + "/x")
    assert not LOCAL_PATH.search("https://github.com/chasebuilds/fuel-audit")


SRC = sorted((ROOT / "src" / "fuel_audit").glob("*.py"))


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_no_builtin_hash_or_global_seed(path):
    text = path.read_text(encoding="utf-8")
    assert "hash" + "(" not in text and "random.seed(" not in text


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_stdlib_only_imports(path):
    import sys

    allowed = set(sys.stdlib_module_names) | {"fuel_audit", "__future__"}
    for m in re.finditer(r"^(?:from|import)\s+([A-Za-z_]\w*)", path.read_text(encoding="utf-8"),
                         re.M):
        assert m.group(1) in allowed, m.group(1)


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_is_typed_with_future_annotations(path):
    if path.name in ("__init__.py", "__main__.py"):
        pytest.skip("no annotations here")
    assert "from __future__ import annotations" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_functions_have_return_annotations(path):
    text = path.read_text(encoding="utf-8")
    for m in re.finditer(r"^\s*def \w+\((?:[^()]|\([^()]*\))*\)(\s*->)?", text, re.M):
        assert m.group(1), m.group(0)[:60]


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_has_a_docstring_or_is_tiny(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith('"""') or len(text) < 100


def test_generator_uses_an_explicit_seeded_random():
    text = (ROOT / "src" / "fuel_audit" / "demo.py").read_text(encoding="utf-8")
    assert "random.Random(seed)" in text
    assert "import time" not in text and "datetime.now" not in text and "today(" not in text


def _rows(name):
    with (ROOT / "examples" / "demo" / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_demo_has_no_personal_columns():
    head = (ROOT / "examples" / "demo" / "transactions.csv").read_text(
        encoding="utf-8").splitlines()[0].lower().split(",")
    for word in ("name", "address", "phone", "email", "dob", "license", "ssn", "pan",
                 "card_number"):
        assert word not in head, word


def test_drivers_are_synthetic_ids():
    assert all(re.fullmatch(r"D\d{3}", r["driver"]) for r in _rows("transactions.csv"))


def test_merchant_names_are_fictional():
    names = {r["merchant_name"] for r in _rows("transactions.csv")}
    assert names and all(re.fullmatch(r"[A-Z][a-z]+( [A-Z][a-z]+)? (Fuel Stop|Corner Fuel|"
                                      r"Fuel Depot)", n) for n in names)


BRANDS = re.compile(r"\b(" + "|".join(("Sh" + "ell", "Exx" + "on", "Mob" + "il", "Chev" + "ron",
                                       "Tex" + "aco", "Mara" + "thon", "Sun" + "oco",
                                       "Cit" + "go", "Val" + "ero", "Phil" + "lips 66",
                                       "Spee" + "dway", "Wa" + "wa", "Sh" + "eetz",
                                       "Love" + "'s", "Pil" + "ot", "Fly" + "ing J",
                                       "Ca" + "sey's", "Q" + "uikTrip", "Kwik " + "Trip",
                                       "Circle " + "K", "7-" + "Eleven", "Cost" + "co",
                                       "B" + "P", "Ar" + "co", "Sin" + "clair",
                                       "Con" + "oco")) + r")\b")


@pytest.mark.parametrize("path", PUBLIC + SRC, **ID)
def test_no_real_station_brands(path):
    m = BRANDS.search(path.read_text(encoding="utf-8"))
    assert not m, (m.group(0) if m else "", path.name)


def test_no_email_addresses_or_phone_numbers_in_examples():
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    phone = re.compile(r"\b\d{3}[-.]\d{3}[-.]\d{4}\b")
    for p in PUBLIC:
        if p.suffix == ".html" or p.name == "README.md":
            continue
        text = p.read_text(encoding="utf-8")
        assert not email.search(text) and not phone.search(text), p.name


def test_no_street_addresses_anywhere_public():
    rx = re.compile(r"\b\d{2,5} [A-Z][a-z]+ (Street|St|Avenue|Ave|Road|Rd|Drive|Lane|Hwy)\b")
    for p in PUBLIC:
        assert not rx.search(p.read_text(encoding="utf-8")), p.name


def test_fictional_company_named_plainly():
    assert "Synthetic Fleet Co. (fictional)" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_script_and_python(pyproject):
    assert pyproject["project"]["scripts"]["fuel-audit"] == "fuel_audit.cli:main"
    assert pyproject["project"]["requires-python"] == ">=3.11"
    assert pyproject["project"]["dependencies"] == []


def test_pyproject_identity(pyproject):
    assert pyproject["project"]["authors"] == [{"name": "chasebuilds"}]
    assert pyproject["project"]["name"] == "fuel-audit"
    assert pyproject["project"]["urls"]["Homepage"] == \
        "https://github.com/chasebuilds/fuel-audit"


def test_pyproject_description_is_fleet_fuel_domain(pyproject):
    d = pyproject["project"]["description"]
    for word in ("fleet", "fuel card", "telematics", "MPG", "tank capacity", "odometer",
                 "review queue", "if confirmed"):
        assert word in d, word
    assert not any(rx.search(d) for rx in OLD_WORDS + OLD_CASED)
    assert not ACCUSING.search(d)


def test_pyproject_keywords_are_fleet_fuel_domain(pyproject):
    kw = pyproject["project"]["keywords"]
    assert {"fleet", "fuel-card", "telematics", "mpg"} <= set(kw)
    assert not any(rx.search(" ".join(kw)) for rx in OLD_WORDS + OLD_CASED)


def test_readme_is_fleet_fuel_domain():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert text.startswith("# fuel-audit")
    for word in ("fleet", "fuel card", "telematics", "MPG", "odometer", "tank capacity",
                 "review queue", "patterns to review"):
        assert word in text, word


def test_pytest_config(pyproject):
    ini = pyproject["tool"]["pytest"]["ini_options"]
    assert ini["pythonpath"] == ["src"] and ini["testpaths"] == ["tests"]


def test_ruff_config(pyproject):
    assert {"build", "dist"} <= set(pyproject["tool"]["ruff"]["extend-exclude"])
    assert pyproject["tool"]["ruff"]["target-version"] == "py311"


def test_license_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License") and "Copyright (c) 2026 chasebuilds" in text


def test_ci_workflow():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for s in ("ubuntu-latest", "windows-latest", '"3.11"', '"3.14"', "actions/checkout@v7",
              "actions/setup-python@v7", "contents: read", "ruff check .", "pytest"):
        assert s in ci, s


def test_gitignore_covers_caches():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for s in (".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", "*.egg-info/"):
        assert s in text


def test_gitattributes_normalizes_line_endings():
    assert "text=auto eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


def test_version_matches(pyproject):
    from fuel_audit import __version__

    assert pyproject["project"]["version"] == __version__


def test_readme_urls_are_allowlisted():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for url in re.findall(r"https?://[^\s)\]>\"'`]+", text):
        assert url.startswith(("https://github.com/chasebuilds/", "https://img.shields.io/",
                               "https://chasebuilds.github.io/")), url


def test_docs_folder_contents():
    names = sorted(p.name for p in (ROOT / "docs").iterdir())
    assert names == ["example-report.html", "mpg-dark.png", "overview-light.png"]
