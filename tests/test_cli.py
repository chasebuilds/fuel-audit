"""The command line, in process and as a child process with PYTHONPATH set to src."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import VEHICLES_CSV, tel_csv, txn

from fuel_audit import __version__
from fuel_audit.cli import build_parser, main
from fuel_audit.model import TXN_COLUMNS
from fuel_audit.policy import POLICY_TOML

SRC = str(Path(__file__).resolve().parents[1] / "src")


def write(tmp_path, rows, vehicles=True, tel=True):
    f = tmp_path / "transactions.csv"
    f.write_text(",".join(TXN_COLUMNS) + "\n" + "".join(
        ",".join(r[c] for c in TXN_COLUMNS) + "\n" for r in rows), encoding="utf-8")
    if vehicles:
        (tmp_path / "vehicles.csv").write_text(VEHICLES_CSV, encoding="utf-8")
    if tel:
        (tmp_path / "telematics.csv").write_text(tel_csv(), encoding="utf-8")
    return f


def child_env():
    return {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (SRC, os.environ.get("PYTHONPATH")) if p)}


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and f"fuel-audit {__version__}" in capsys.readouterr().out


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
    assert len(out) == 16 and out[0].startswith("DQ001") and out[-1].startswith("FA010")
    assert "review" in out[-1] and "error" in out[0]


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
    assert main(["check", str(write(tmp_path, [txn()]))]) == 0
    assert capsys.readouterr().out.count("\n") == 1


def test_check_review_pattern_only_exits_zero(tmp_path, capsys):
    assert main(["check", str(write(tmp_path, [txn(gallons=30.0)]))]) == 0
    assert "FA001" in capsys.readouterr().out


def test_check_data_error_exits_one(tmp_path, capsys):
    assert main(["check", str(write(tmp_path, [txn(vehicle="V9")]))]) == 1
    assert "DQ002" in capsys.readouterr().out


def test_check_rule_filter(tmp_path, capsys):
    f = write(tmp_path, [txn(vehicle="V9"), txn(txn="B", gallons=30.0)])
    assert main(["check", str(f), "--rule", "fa001"]) == 0
    out = capsys.readouterr().out
    assert "FA001" in out and "DQ002" not in out


def test_check_unknown_rule(tmp_path, capsys):
    assert main(["check", str(write(tmp_path, [txn()])), "--rule", "FA999"]) == 2
    assert "unknown rule" in capsys.readouterr().err


def test_check_output_file(tmp_path):
    out = tmp_path / "f.csv"
    main(["check", str(write(tmp_path, [txn(vehicle="V9")])), "-o", str(out)])
    assert out.read_text(encoding="utf-8").startswith("line,txn,vehicle,card,driver,rule")


def test_explicit_vehicles_and_telematics(tmp_path):
    f = write(tmp_path, [txn()], vehicles=False, tel=False)
    v, t = tmp_path / "v.csv", tmp_path / "t.csv"
    v.write_text(VEHICLES_CSV, encoding="utf-8")
    t.write_text(tel_csv(), encoding="utf-8")
    assert main(["check", str(f), "--vehicles", str(v), "--telematics", str(t)]) == 0


def test_missing_vehicles_file_exit_two(tmp_path, capsys):
    assert main(["report", str(write(tmp_path, [txn()], vehicles=False))]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_bad_telematics_exit_two(tmp_path, capsys):
    f = write(tmp_path, [txn()])
    (tmp_path / "telematics.csv").write_text("vehicle\nV1\n", encoding="utf-8")
    assert main(["report", str(f)]) == 2
    assert "missing column" in capsys.readouterr().err


def test_report_text(tmp_path, capsys):
    assert main(["report", str(write(tmp_path, [txn()]))]) == 0
    assert "Review queue" in capsys.readouterr().out


def test_report_json(tmp_path, capsys):
    main(["report", str(write(tmp_path, [txn()])), "--format", "json"])
    assert json.loads(capsys.readouterr().out)["totals"]["analyzed"] == 1


def test_report_html(tmp_path):
    out = tmp_path / "r.html"
    main(["report", str(write(tmp_path, [txn()])), "--format", "html", "-o", str(out)])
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
    assert main(["report", str(write(tmp_path, [txn()])), "--policy", str(p)]) == 2
    assert "TOML" in capsys.readouterr().err


def test_custom_policy_changes_findings(tmp_path, capsys):
    p = tmp_path / "p.toml"
    p.write_text(POLICY_TOML.replace("tank_tolerance_pct = 5", "tank_tolerance_pct = 50"),
                 encoding="utf-8")
    main(["report", str(write(tmp_path, [txn(gallons=30.0)])), "--policy", str(p), "--format",
          "json"])
    assert json.loads(capsys.readouterr().out)["totals"]["review_findings"] == 0


def test_python_dash_m_entry_point():
    r = subprocess.run([sys.executable, "-m", "fuel_audit", "rules"], capture_output=True,
                       text=True, check=False, env=child_env())
    assert r.returncode == 0 and "FA010" in r.stdout


def test_python_dash_m_version():
    r = subprocess.run([sys.executable, "-m", "fuel_audit", "--version"],
                       capture_output=True, text=True, check=False, env=child_env())
    assert r.returncode == 0 and __version__ in r.stdout


def test_python_dash_m_demo(tmp_path):
    r = subprocess.run([sys.executable, "-m", "fuel_audit", "demo", str(tmp_path / "d"),
                        "--inputs-only"], capture_output=True, text=True, check=False,
                       env=child_env())
    assert r.returncode == 0 and (tmp_path / "d" / "transactions.csv").exists()
