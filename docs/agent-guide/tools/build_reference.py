"""Build docs/agent-guide/reference/*.md from the code, then fill every runnable output.

    python docs/agent-guide/tools/build_reference.py [--no-external] [page ...]

Function lists come from each package's ``__all__``, signatures from ``inspect``, and
problem codes with their fix lines from the source (every ``Problem(...)``, ``fail(...)``
and ``_add(...)`` call with a literal code). Examples are written here and run; their
printed output is written under each example. ``--no-external`` skips examples that need
ffmpeg or melt and keeps their earlier output.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUIDE = HERE.parent
REPO = GUIDE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

from blocks import fill  # noqa: E402
from examples import PAGES  # noqa: E402


def signature(obj) -> str:
    try:
        sig = str(inspect.signature(obj))
    except (TypeError, ValueError):
        return "(...)"
    return sig.replace("'", "")


def first_paragraph(obj) -> str:
    doc = inspect.getdoc(obj) or ""
    if doc.startswith(type(obj).__name__ + "(") or doc.startswith(getattr(obj, "__name__", "?") + "("):
        return ""  # dataclass default docstring repeats the signature
    return doc.split("\n\n")[0].replace("\n", " ").replace("``", "`")


def _fix_text(node: ast.AST) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                out.append(str(part.value))
            else:
                out.append("{" + ast.unparse(part.value) + "}")
        return "".join(out)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _fix_text(node.left) + _fix_text(node.right)
    if isinstance(node, ast.Name):
        return "{" + node.id + "}"
    if isinstance(node, ast.IfExp):
        return _fix_text(node.body) + " | " + _fix_text(node.orelse)
    return "(built at run time: " + ast.unparse(node)[:60] + ")"


def problem_codes(files: list[str]) -> list[tuple[str, str, str]]:
    """``(code, file, fix template)`` for every literal problem code in ``files``."""
    seen: dict[tuple[str, str, str], None] = {}
    for rel in files:
        tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else \
                node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name not in ("Problem", "fail", "_add") or len(node.args) < 4:
                continue
            code = node.args[0]
            if isinstance(code, ast.Constant) and isinstance(code.value, str):
                fix = _fix_text(node.args[3]).replace("\n", " ").replace("|", "/")
                seen[(code.value, Path(rel).name, fix)] = None
    return sorted(seen)


def render(page: dict) -> str:
    if "raw" in page:
        return page["raw"]()
    lines = [f"# {page['title']}", "", page["intro"].strip(), ""]
    for section in page.get("before", []):
        lines += [section.strip(), ""]
    for mod_name, names in page["modules"]:
        mod = importlib.import_module(mod_name)
        lines += [f"## Functions and types in `{mod_name}`", ""]
        for name in names:
            obj = getattr(mod, name)
            lines.append(f"### `{name}`")
            lines.append("")
            if callable(obj):
                lines += ["```text", f"{name}{signature(obj)}", "```", ""]
            else:
                lines += [f"Constant: `{type(obj).__name__}`.", ""]
            text = page.get("notes", {}).get(name) or first_paragraph(obj)
            if text:
                lines += [text, ""]
            example = page.get("examples", {}).get(name)
            if example:
                code, needs = example if isinstance(example, tuple) else (example, "")
                tag = f" needs={needs}" if needs else ""
                lines += [f"```python runnable{tag}", code.strip("\n"), "```", "", "```text output", "```", ""]
    codes = [c for c in problem_codes(page["sources"]) if not c[2].startswith("(built at run time")]
    codes = sorted(codes + list(page.get("extra_codes", [])))
    lines += ["## Problem codes", "",
              "Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.",
              "Text in braces is filled in at run time.", "",
              "| Code | Source | Fix line |", "|---|---|---|"]
    for code, f, fix in codes:
        lines.append(f"| `{code}` | {f} | {fix} |")
    lines.append("")
    for section in page.get("after", []):
        lines += [section.strip(), ""]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    allow = "--no-external" not in argv
    wanted = [a for a in argv if not a.startswith("--")]
    errors = []
    out_dir = GUIDE / "reference"
    out_dir.mkdir(exist_ok=True)
    for file_name, page in PAGES.items():
        if wanted and file_name not in wanted and Path(file_name).stem not in wanted:
            continue
        path = out_dir / file_name
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        path.write_text(render(page), encoding="utf-8", newline="\n")
        if not allow and old:  # keep outputs of skipped blocks from the earlier build
            from blocks import blocks as parse
            previous = {b.code: b.output for b in parse(old)}
            text = path.read_text(encoding="utf-8")
            for b in parse(text):
                if b.needs and previous.get(b.code):
                    text = text.replace(f"{b.code}```\n\n```text output\n```",
                                        f"{b.code}```\n\n```text output\n{previous[b.code]}```", 1)
            path.write_text(text, encoding="utf-8", newline="\n")
        errors += fill(path, allow)
    for extra in ("SKILL.md",):
        if not wanted or extra in wanted:
            errors += fill(GUIDE / extra, allow)
    for e in errors:
        print(e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
