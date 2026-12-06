"""Repo hygiene: EMS domain only, no em dash, no local paths, fictional data, packaging."""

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
    assert {"README.md", "pyproject.toml", "LICENSE", "ci.yml", "issues.csv", "incidents.csv",
            "units.csv", "zones.csv", "policy.toml", "report.html", "report.json",
            "report.txt", "example-report.html"} <= names


@pytest.mark.parametrize("path", FILES, **ID)
def test_no_em_dash(path):
    assert EM_DASH not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", FILES, **ID)
def test_unix_line_endings(path):
    assert b"\r" not in path.read_bytes()


# Words from the project this repo was cut from. Built in pieces so this file does not trip
# its own check.
OLD_WORDS = [re.compile(x, re.I) for x in (
    "spec" + "imen", "acces" + "sion", "turn" + "around", "labor" + "atory", "phleb" + "otom",
    "la" + "b_tat", "la" + "b-tat", r"\bla" + r"bs?\b", "veri" + "fied", "hl7" + "-lint")]
OLD_CASED = [re.compile(x) for x in (r"\bT" + r"AT\b", r"\bST" + r"AT\b", r"\bL" + r"T0\d\d")]
DOMAIN = [p for p in FILES if p.relative_to(ROOT).parts[0] in ("src", "tests", "docs")
          or p.name == "README.md"]


def _strip_related(text):
    return text.replace("readmit-lab", "")


@pytest.mark.parametrize("path", DOMAIN, **ID)
def test_no_words_from_the_old_domain(path):
    text = _strip_related(path.read_text(encoding="utf-8"))
    for rx in OLD_WORDS + OLD_CASED:
        assert not rx.search(text), (rx.pattern, path.name)


def test_old_word_check_catches_them():
    sample = "the " + "spec" + "imen " + "T" + "AT is " + "ST" + "AT in the " + "la" + "b"
    assert sum(bool(rx.search(sample)) for rx in OLD_WORDS + OLD_CASED) >= 4
    assert not any(rx.search("label available stations status") for rx in OLD_WORDS + OLD_CASED)


PUBLIC = [p for p in FILES
          if p.relative_to(ROOT).parts[0] in ("docs", "examples") or p.name == "README.md"]


@pytest.mark.parametrize("path", PUBLIC, **ID)
def test_no_local_paths_in_public_files(path):
    assert not LOCAL_PATH.search(path.read_text(encoding="utf-8"))


def test_local_path_regex_works():
    assert LOCAL_PATH.search("C:" + chr(92) + "x") and LOCAL_PATH.search("/" + "home" + "/x")
    assert not LOCAL_PATH.search("https://github.com/chasebuilds/ems-response")


SRC = sorted((ROOT / "src" / "ems_response").glob("*.py"))


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_no_builtin_hash_or_global_seed(path):
    text = path.read_text(encoding="utf-8")
    assert "hash" + "(" not in text and "random.seed(" not in text


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_stdlib_only_imports(path):
    import sys

    allowed = set(sys.stdlib_module_names) | {"ems_response", "__future__"}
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
    text = (ROOT / "src" / "ems_response" / "demo.py").read_text(encoding="utf-8")
    assert "random.Random(seed)" in text
    assert "import time" not in text and "datetime.now" not in text and "today(" not in text


def _rows(name):
    with (ROOT / "examples" / "demo" / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_demo_has_no_patient_or_caller_columns():
    head = (ROOT / "examples" / "demo" / "incidents.csv").read_text(
        encoding="utf-8").splitlines()[0].lower()
    for word in ("name", "mrn", "dob", "birth", "address", "phone", "patient_id", "caller",
                 "lat", "lon", "street"):
        assert word not in head.split(","), word


def test_demo_zones_are_fictional():
    names = [r["name"] for r in _rows("zones.csv")]
    assert names and all(re.fullmatch(r"(Urban|Suburban|Rural) [a-z]+", n) for n in names)


def test_demo_stations_are_numbered_not_named():
    for r in _rows("units.csv"):
        assert re.fullmatch(r"Station \d|Neighbouring agency \(fictional\)", r["station"])


def test_no_email_addresses_or_phone_numbers_in_examples():
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    phone = re.compile(r"\b\d{3}[-.]\d{3}[-.]\d{4}\b")
    for p in PUBLIC:
        if p.suffix == ".html" or p.name == "README.md":
            continue
        text = p.read_text(encoding="utf-8")
        assert not email.search(text) and not phone.search(text), p.name


def test_no_street_addresses_anywhere_public():
    rx = re.compile(r"\b\d{2,5} [A-Z][a-z]+ (Street|St|Avenue|Ave|Road|Rd|Drive|Lane)\b")
    for p in PUBLIC:
        assert not rx.search(p.read_text(encoding="utf-8")), p.name


def test_fictional_county_named_plainly():
    assert "Synthetic County (fictional)" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_script_and_python(pyproject):
    assert pyproject["project"]["scripts"]["ems-response"] == "ems_response.cli:main"
    assert pyproject["project"]["requires-python"] == ">=3.11"
    assert pyproject["project"]["dependencies"] == []


def test_pyproject_identity(pyproject):
    assert pyproject["project"]["authors"] == [{"name": "chasebuilds"}]
    assert pyproject["project"]["name"] == "ems-response"
    assert pyproject["project"]["urls"]["Homepage"] == \
        "https://github.com/chasebuilds/ems-response"


def test_pyproject_description_is_ems_domain(pyproject):
    d = pyproject["project"]["description"]
    for word in ("EMS", "response", "CAD", "dispatch", "turnout", "travel", "unit hour"):
        assert word in d, word
    assert not any(rx.search(d) for rx in OLD_WORDS + OLD_CASED)


def test_pyproject_keywords_are_ems_domain(pyproject):
    kw = pyproject["project"]["keywords"]
    assert {"ems", "response-time", "cad", "dispatch"} <= set(kw)
    assert not any(rx.search(" ".join(kw)) for rx in OLD_WORDS + OLD_CASED)


def test_readme_is_ems_domain():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert text.startswith("# ems-response")
    for word in ("EMS", "CAD", "turnout", "travel", "unit hour utilization", "mutual aid",
                 "NFPA 1710"):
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
    from ems_response import __version__

    assert pyproject["project"]["version"] == __version__


def test_readme_urls_are_allowlisted():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for url in re.findall(r"https?://[^\s)\]>\"'`]+", text):
        assert url.startswith(("https://github.com/chasebuilds/", "https://img.shields.io/",
                               "https://chasebuilds.github.io/")), url


def test_no_compliance_claim():
    for p in DOMAIN:
        text = " ".join(p.read_text(encoding="utf-8").lower().split())
        assert "nfpa 1710 " + "compliant" not in text and "complies " + "with nfpa" not in text


def test_docs_folder_contents():
    names = sorted(p.name for p in (ROOT / "docs").iterdir())
    assert names == ["example-report.html", "overview-light.png", "trend-dark.png"]
