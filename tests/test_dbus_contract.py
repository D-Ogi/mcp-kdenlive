"""Contract test: script* D-Bus methods used by Python vs declared in the fork's ScriptApi header.

(a) names called from kdenlive-api / mcp-kdenlive (AST, string constants and attribute calls)
(c) Q_SCRIPTABLE declarations in <fork>/src/scripting/scriptapi.h
(b) optional interface XML (env KDENLIVE_SCRIPTING_XML), (d) live introspection with --run-live is not implemented here.
Set KDENLIVE_FORK_SRC to the fork source dir (default F:/kdenlive-work/kdenlive-fork).
"""
import ast
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FORK_SRC = Path(os.environ.get("KDENLIVE_FORK_SRC", "F:/kdenlive-work/kdenlive-fork"))
HEADER = FORK_SRC / "src" / "scripting" / "scriptapi.h"
UPSTREAM_METHODS_ON_SCRIPTAPI = set()  # upstream rendering methods live on MainWindow, not ScriptApi
UPSTREAM_METHODS = {"setRenderingProgress", "setRenderingFinished", "addProjectClip", "addTimelineClip"}


def called_via_underscore_call():
    """Every method name passed as the first argument of self._call(...)."""
    names = set()
    for sub in ("kdenlive-api/kdenlive_api", "mcp-kdenlive/mcp_kdenlive"):
        for path in (ROOT / sub).rglob("*.py"):
            if path.name == "kdenlive_backend.py":
                continue  # its _call(name) dispatches to Python client methods, not D-Bus names
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_call"
                        and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                    names.add(node.args[0].value)
    return names


def python_called_names():
    names = set()
    for sub in ("kdenlive-api/kdenlive_api", "mcp-kdenlive/mcp_kdenlive"):
        for path in (ROOT / sub).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"script[A-Z]\w*", node.value):
                    names.add(node.value)
                elif isinstance(node, ast.Attribute) and re.fullmatch(r"script[A-Z]\w*", node.attr):
                    names.add(node.attr)
    return names


def header_scriptable():
    text = HEADER.read_text(encoding="utf-8")
    return set(re.findall(r"Q_SCRIPTABLE\s+[^;(]*?\b(\w+)\s*\(", text))


@pytest.mark.skipif(not HEADER.exists(), reason="fork ScriptApi header not found (set KDENLIVE_FORK_SRC)")
def test_python_calls_are_declared():
    missing = python_called_names() - header_scriptable()
    assert not missing, f"called from Python but not declared Q_SCRIPTABLE: {sorted(missing)}"


@pytest.mark.skipif(not HEADER.exists(), reason="fork ScriptApi header not found (set KDENLIVE_FORK_SRC)")
def test_every_underscore_call_is_declared():
    """All names passed to _call, not only script* ones (e.g. a leftover addProjectClip)."""
    missing = called_via_underscore_call() - header_scriptable() - UPSTREAM_METHODS_ON_SCRIPTAPI
    assert not missing, f"_call targets missing on ScriptApi: {sorted(missing)}"


@pytest.mark.skipif(not HEADER.exists(), reason="fork ScriptApi header not found (set KDENLIVE_FORK_SRC)")
def test_header_has_no_duplicates():
    text = HEADER.read_text(encoding="utf-8")
    found = re.findall(r"Q_SCRIPTABLE\s+[^;(]*?\b(\w+)\s*\(", text)
    assert len(found) == len(set(found))


@pytest.mark.skipif(not os.environ.get("KDENLIVE_SCRIPTING_XML"), reason="no generated interface XML given")
def test_xml_matches_header():
    root = ET.parse(os.environ["KDENLIVE_SCRIPTING_XML"]).getroot()
    xml_names = {m.get("name") for i in root.iter("interface") if i.get("name") == "org.kde.kdenlive.scripting" for m in i.iter("method")}
    assert xml_names - UPSTREAM_METHODS == header_scriptable()
