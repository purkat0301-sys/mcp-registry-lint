import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import BASE
from mcp_registry_lint.cli import lint_text, main

ROOT = Path(__file__).resolve().parent.parent


def write(tmp_path, doc, name="server.json"):
    p = tmp_path / name
    p.write_text(json.dumps(doc))
    return p


def test_clean_file_exits_zero(tmp_path, capsys):
    assert main([str(write(tmp_path, BASE))]) == 0
    assert "ok" in capsys.readouterr().out


def test_error_exits_one(tmp_path, capsys):
    d = dict(BASE, version="latest")
    assert main([str(write(tmp_path, d))]) == 1
    assert "version-reserved" in capsys.readouterr().out


def test_warning_only_passes_unless_strict(tmp_path):
    d = json.loads(json.dumps(BASE))
    d["packages"][0]["runtimeHint"] = "node"
    p = write(tmp_path, d)
    assert main([str(p)]) == 0
    assert main([str(p), "--strict"]) == 1


def test_invalid_json_message():
    issues = lint_text('{"name": ')
    assert issues[0].code == "invalid-json" and "line 1" in issues[0].message


def test_missing_file_is_usage_error(tmp_path, capsys):
    assert main([str(tmp_path / "nope.json")]) == 2


def test_folder_search_and_default(tmp_path, capsys):
    (tmp_path / "a").mkdir()
    write(tmp_path / "a", BASE)
    write(tmp_path, BASE, "other.json")
    assert main([str(tmp_path)]) == 0
    assert "1 file(s)" in capsys.readouterr().out


def test_groups_and_ignore(tmp_path, capsys):
    d = json.loads(json.dumps(BASE))
    d["packages"][0]["registryType"] = "gem"
    p = write(tmp_path, d)
    assert main([str(p)]) == 1
    assert main([str(p), "--groups", "validate"]) == 0
    assert main([str(p), "--ignore", "registry-type-unsupported"]) == 0
    assert main([str(p), "--groups", "bogus"]) == 2


def test_json_and_github_formats(tmp_path, capsys):
    p = write(tmp_path, dict(BASE, version="^1"))
    main([str(p), "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert data[0]["issues"][0]["code"] == "version-range"
    main([str(p), "--format", "github"])
    assert capsys.readouterr().out.startswith("::error file=")


def test_project_flag(tmp_path, capsys):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text(json.dumps({"name": "@acme/widget-mcp", "version": "1.2.3"}))
    p = write(tmp_path, BASE)
    assert main([str(p)]) == 0
    assert main([str(p), "--project", str(proj)]) == 1
    assert "own-npm-mcpname-missing" in capsys.readouterr().out


def test_level_filter(tmp_path, capsys):
    d = json.loads(json.dumps(BASE))
    d["packages"][0]["runtimeHint"] = "node"
    p = write(tmp_path, d)
    main([str(p), "--level", "error"])
    assert "runtime-hint-mismatch" not in capsys.readouterr().out


def test_examples_behave_as_documented():
    run = lambda *a: subprocess.run([sys.executable, "-m", "mcp_registry_lint", *a], cwd=ROOT, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT / "src"), "PATH": ""})
    assert run("examples/good/server.json").returncode == 0
    bad = run("examples/broken/server.json")
    assert bad.returncode == 1 and "version-range" in bad.stdout
    owned = run("examples/unowned-pypi/server.json", "--project", "examples/unowned-pypi")
    assert owned.returncode == 1 and "own-token-glued" in owned.stdout
