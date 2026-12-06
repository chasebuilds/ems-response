import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import mk

from ems_response import __version__, demo
from ems_response.cli import build_parser, main
from ems_response.model import COLUMNS
from ems_response.policy import POLICY_TOML

SRC = str(Path(__file__).resolve().parents[1] / "src")


def write(tmp_path, rows, units=True, zones=True):
    f = tmp_path / "incidents.csv"
    f.write_text(",".join(COLUMNS) + "\n" + "".join(",".join(r[c] for c in COLUMNS) + "\n"
                                                    for r in rows), encoding="utf-8")
    if units:
        (tmp_path / "units.csv").write_text(demo.units_csv(), encoding="utf-8")
    if zones:
        (tmp_path / "zones.csv").write_text(demo.zones_csv(), encoding="utf-8")
    return f


def child_env():
    return {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (SRC, os.environ.get("PYTHONPATH")) if p)}


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and f"ems-response {__version__}" in capsys.readouterr().out


def test_no_command_is_an_error():
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


@pytest.mark.parametrize("cmd", ["demo", "check", "report", "policy", "rules"])
def test_commands_exist(cmd):
    assert cmd in build_parser().format_help()


def test_rules_lists_all(capsys):
    assert main(["rules"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 11 and out[0].startswith("ER001") and out[-1].startswith("ER011")


def test_policy_prints_default(capsys):
    assert main(["policy"]) == 0 and capsys.readouterr().out == POLICY_TOML


def test_policy_to_file(tmp_path):
    f = tmp_path / "p.toml"
    assert main(["policy", "-o", str(f)]) == 0
    assert f.read_text(encoding="utf-8") == POLICY_TOML


def test_demo_inputs_only(tmp_path, capsys):
    assert main(["demo", str(tmp_path / "d"), "--inputs-only"]) == 0
    assert "wrote 4 files" in capsys.readouterr().out


def test_check_clean_exits_zero(tmp_path, capsys):
    assert main(["check", str(write(tmp_path, [mk()]))]) == 0
    assert capsys.readouterr().out.count("\n") == 1


def test_check_error_exits_one(tmp_path, capsys):
    assert main(["check", str(write(tmp_path, [mk(unit="M99")]))]) == 1
    assert "ER007" in capsys.readouterr().out


def test_check_warning_only_exits_zero(tmp_path):
    r = mk(cancelled="Y")
    r["cancel_reason"] = ""
    assert main(["check", str(write(tmp_path, [r]))]) == 0


def test_check_rule_filter(tmp_path, capsys):
    f = write(tmp_path, [mk(unit="M99"), mk(inc="B", zone="Z9")])
    main(["check", str(f), "--rule", "er008"])
    out = capsys.readouterr().out
    assert "ER008" in out and "ER007" not in out


def test_check_unknown_rule(tmp_path, capsys):
    assert main(["check", str(write(tmp_path, [mk()])), "--rule", "ER999"]) == 2
    assert "unknown rule" in capsys.readouterr().err


def test_check_output_file(tmp_path):
    out = tmp_path / "i.csv"
    main(["check", str(write(tmp_path, [mk(unit="M99")])), "-o", str(out)])
    assert out.read_text(encoding="utf-8").startswith("line,incident,rule")


def test_explicit_units_and_zones(tmp_path, capsys):
    f = write(tmp_path, [mk()], units=False, zones=False)
    u, z = tmp_path / "u.csv", tmp_path / "z.csv"
    u.write_text(demo.units_csv(), encoding="utf-8")
    z.write_text(demo.zones_csv(), encoding="utf-8")
    assert main(["check", str(f), "--units", str(u), "--zones", str(z)]) == 0


def test_missing_units_file_exit_two(tmp_path, capsys):
    f = write(tmp_path, [mk()], units=False)
    assert main(["report", str(f)]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_report_text(tmp_path, capsys):
    assert main(["report", str(write(tmp_path, [mk()]))]) == 0
    assert "Unit hour utilization" in capsys.readouterr().out


def test_report_json(tmp_path, capsys):
    main(["report", str(write(tmp_path, [mk()])), "--format", "json"])
    assert json.loads(capsys.readouterr().out)["totals"]["analyzed"] == 1


def test_report_html(tmp_path):
    out = tmp_path / "r.html"
    main(["report", str(write(tmp_path, [mk()])), "--format", "html", "-o", str(out)])
    assert out.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_missing_file_exit_two(tmp_path, capsys):
    assert main(["report", str(tmp_path / "no.csv")]) == 2
    assert "error: cannot read" in capsys.readouterr().err


def test_bad_columns_exit_two(tmp_path, capsys):
    f = write(tmp_path, [])
    f.write_text("a,b\n1,2\n", encoding="utf-8")
    assert main(["check", str(f)]) == 2
    assert "missing column" in capsys.readouterr().err


def test_bad_policy_exit_two(tmp_path, capsys):
    p = tmp_path / "p.toml"
    p.write_text("nope = [", encoding="utf-8")
    assert main(["report", str(write(tmp_path, [mk()])), "--policy", str(p)]) == 2
    assert "TOML" in capsys.readouterr().err


def test_custom_policy_changes_targets(tmp_path, capsys):
    p = tmp_path / "p.toml"
    p.write_text(POLICY_TOML.replace("1 = { urban = 6,", "1 = { urban = 4,"), encoding="utf-8")
    main(["report", str(write(tmp_path, [mk(travel=300)])), "--policy", str(p), "--format",
          "json"])
    assert json.loads(capsys.readouterr().out)["headline"]["emergency"]["travel"]["within"] == 0


def test_python_dash_m_entry_point():
    r = subprocess.run([sys.executable, "-m", "ems_response", "rules"], capture_output=True,
                       text=True, check=False, env=child_env())
    assert r.returncode == 0 and "ER011" in r.stdout


def test_python_dash_m_version():
    r = subprocess.run([sys.executable, "-m", "ems_response", "--version"],
                       capture_output=True, text=True, check=False, env=child_env())
    assert r.returncode == 0 and __version__ in r.stdout
