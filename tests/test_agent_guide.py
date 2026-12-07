"""The agent guide cannot drift from the code: every runnable block runs and prints its shown output.

Blocks marked ``needs=ffmpeg`` or ``needs=melt`` are skipped when the program is missing,
or when GUIDE_NO_EXTERNAL=1. Rebuild outputs with docs/agent-guide/tools/build_reference.py.
"""

import importlib
import os
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GUIDE = REPO / "docs" / "agent-guide"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(GUIDE / "tools"))

from blocks import NOT_RUN, blocks, missing, run_file  # noqa: E402

PAGES = sorted([GUIDE / "SKILL.md", *(GUIDE / "reference").glob("*.md")])
NO_EXTERNAL = os.environ.get("GUIDE_NO_EXTERNAL") == "1"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_runnable_blocks_print_what_the_guide_shows(page):
    mismatches, skipped, ran = [], 0, 0
    for block, printed in run_file(page, allow_needs=not NO_EXTERNAL):
        if printed is None:
            skipped += 1
            continue
        ran += 1
        if printed != (block.output or ""):
            mismatches.append(f"block at {block.start}:\n--- guide\n{block.output}--- now\n{printed}")
    assert not mismatches, f"{page.name}: rebuild with build_reference.py\n" + "\n".join(mismatches)
    if skipped:
        pytest.skip(f"{ran} block(s) ran, {skipped} skipped (needs a missing program or GUIDE_NO_EXTERNAL=1)")


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_no_block_left_unrun_when_its_programs_exist(page):
    for block in blocks(page.read_text(encoding="utf-8")):
        if block.needs and not missing(block.needs) and not NO_EXTERNAL:
            assert block.output != NOT_RUN.format(needs=",".join(block.needs)), \
                f"{page.name}: a block needing {block.needs} was never run; rebuild the page"


def test_every_public_name_has_a_reference_entry():
    text = "\n".join(p.read_text(encoding="utf-8") for p in (GUIDE / "reference").glob("*.md"))
    documented = set(re.findall(r"^### `(\w+)`", text, re.M))
    for mod in ("mcp_kdenlive.edit", "mcp_kdenlive.audio_analysis", "mcp_kdenlive.shaders", "mcp_kdenlive.checks",
                "mcp_kdenlive.text"):
        names = set(importlib.import_module(mod).__all__)
        assert names <= documented, f"{mod}: not in the reference: {sorted(names - documented)}"


def test_skill_front_matter_and_length():
    text = (GUIDE / "SKILL.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) <= 200
    assert lines[0] == "---" and lines[1] == "name: kdenlive-toolset" and lines[2].startswith("description: ")
    assert lines[3] == "---"
    for n in range(1, 7):
        assert re.search(rf"^## {n}\. ", text, re.M), f"section {n} missing"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_no_em_dashes(page):
    assert "—" not in page.read_text(encoding="utf-8")  # em dash


def test_ease_table_covers_ease_map():
    from mcp_kdenlive.edit import EASE_MAP
    text = (GUIDE / "reference" / "ease-table.md").read_text(encoding="utf-8")
    for name in EASE_MAP:
        assert f"| `{name}` |" in text
