"""Kinetic text: a line split into words, letters or lines, each piece entering on its own.

``split_layout`` places the pieces exactly where one title with the whole text would draw them
(the same greedy wrapping as ``wrap``; x from the advance of the text before the piece, so
kerning is kept). Measured with melt on 2026-12-07: a Kdenlive title item at ``x, y`` draws
its line with the pen at ``x`` and the line top at ``y``, as PIL measures it.

``kinetic_text`` writes title files and returns edit-spec clips: one clip per piece while it
enters (or leaves), and one clip with every piece that is standing still, which changes as
pieces land. So the tracks needed are 1 plus the most pieces moving at the same time, not one
track per piece. ``hold_time`` is how long a line must stay readable; ``check_holds`` reports
titles that leave sooner.
"""

from __future__ import annotations

import html
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import Problem, parse_time
from .fit import FontNotFoundError, _pil_font, find_font, wrap


@dataclass
class Piece:
    """One word, letter or line: ``x``, ``y`` is the pen at the line top (title item position)."""

    text: str
    x: float
    y: float
    w: float
    h: float
    line: int
    index: int

    @property
    def centre(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2


@dataclass
class Layout:
    pieces: list[Piece]
    lines: list[str]
    line_height: float
    problems: list[Problem] = field(default_factory=list)


def _ink_shift(font, line: str) -> float:
    """Half of (left bearing of the first letter - right bearing of the last): how far the ink
    centre of ``line`` lies right of its advance centre (PIL ``font``). Centred lines move left by it."""
    body = line.strip()
    if not body:
        return 0.0
    first, last = font.getmask2(body[0]), font.getmask2(body[-1])
    fb, lb = first[0].getbbox(), last[0].getbbox()
    if fb is None or lb is None:
        return 0.0
    lsb = first[1][0] + fb[0]
    rsb = float(font.getlength(body[-1])) - (last[1][0] + lb[2])
    return (lsb - rsb) / 2


def ink_shift(line: str, family: str, size_px: float, weight: int = 400) -> float:
    """How far the ink centre of ``line`` lies right of its advance centre, in pixels; 0.0 when the
    font is missing. A line centred by its ink starts this much further left."""
    try:
        face = find_font(family, weight)
    except FontNotFoundError:
        return 0.0
    return _ink_shift(_pil_font(face, size_px), line)


def split_layout(text: str, family: str, size_px: float, box: tuple[float, float, float, float], by: str = "word",
                 weight: int = 400, letter_spacing: float = 0.0, align: str = "center",
                 valign: str = "center") -> Layout:
    """Pieces of ``text`` laid out in ``box`` (x, y, w, h in frame pixels), wrapped as ``wrap`` does.

    ``by`` is ``word``, ``letter`` (spaces are not pieces) or ``line``. Lines are stacked one line
    height apart, aligned in the box by ``align`` (left, center, right) and ``valign`` (top,
    center, bottom); a centred line is centred by its ink, not by its advance (a line from W to D
    would sit 5 px left at 168 px). Text is NFC-normalised first, so a decomposed Polish letter stays one piece.
    A missing font never raises: the layout is empty with the ``font_missing`` problem.
    """
    if by not in ("word", "letter", "line"):
        raise ValueError("by must be 'word', 'letter' or 'line'")
    text = unicodedata.normalize("NFC", text)
    bx, by_, bw, bh = (float(v) for v in box)
    try:
        face = find_font(family, weight)
    except FontNotFoundError as exc:
        return Layout([], [], 0.0, [exc.problem])
    font = _pil_font(face, size_px)
    ascent, descent = font.getmetrics()
    lh = float(ascent + descent)

    def adv(s: str) -> float:
        return float(font.getlength(s)) + letter_spacing * len(s)

    lines = list(wrap(text, family, size_px, bw, weight, letter_spacing))
    top = {"top": by_, "center": by_ + (bh - lh * len(lines)) / 2, "bottom": by_ + bh - lh * len(lines)}[valign]
    pieces: list[Piece] = []
    for n, line in enumerate(lines):
        width = adv(line) - (letter_spacing if line else 0)
        x0 = {"left": bx, "center": bx + (bw - width) / 2 - _ink_shift(font, line), "right": bx + bw - width}[align]
        y = top + n * lh
        if by == "line":
            spans = [(0, line)] if line.strip() else []
        elif by == "word":
            spans = [(m.start(), m.group()) for m in re.finditer(r"\S+", line)]
        else:
            spans = [(i, ch) for i, ch in enumerate(line) if not ch.isspace()]
        for start, part in spans:
            pieces.append(Piece(part, round(x0 + adv(line[:start]), 2), round(y, 2),
                                round(adv(part) - letter_spacing, 2), round(lh, 2), n, len(pieces)))
    return Layout(pieces, lines, lh)


# -- title files ------------------------------------------------------------------------------------

def _rgba(colour: str) -> str:
    from ..vector.geometry import parse_color
    r, g, b, a = parse_color(colour)
    return f"{round(r * 255)},{round(g * 255)},{round(b * 255)},{round(a * 255)}"


def pieces_title(pieces: list[Piece], family: str, size_px: float, frame_size: tuple[int, int], frames: int,
                 colour: str = "#ffffff", weight: int = 400, role: str = "full", args: dict | None = None,
                 letter_spacing: float = 0, colours: list[str] | None = None) -> str:
    """A full-frame ``.kdenlivetitle`` with each piece as its own left-aligned item at its place.

    ``letter_spacing`` (pixels, whole numbers: the title's ``letter-spacing``) must be the one the
    pieces were laid out with (``split_layout``), or the text is drawn narrower than its place.
    ``colours``: one colour per piece (in the order of ``pieces``) in place of ``colour``.

    ``role`` (``full``, ``part`` or ``piece``) is kept in the root element for ``check_holds``;
    ``args`` (the ``kinetic_text`` arguments) as JSON in ``kinetic-args``, so ``variants.reframe``
    can lay the text out again for another frame size."""
    import json
    extra = f' kinetic-args="{html.escape(json.dumps(args, sort_keys=True), quote=True)}"' if args else ""
    w, h = frame_size
    ls = int(round(letter_spacing))
    spacing = f' letter-spacing="{ls}"' if ls else ""
    items = "".join(
        f'<item type="QGraphicsTextItem" z-index="{i}"><position x="{p.x:g}" y="{p.y:g}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform></position>'
        f'<content font="{html.escape(family)}" font-pixel-size="{int(round(size_px))}" font-weight="{weight}" '
        f'font-color="{_rgba(colours[i] if colours else colour)}" alignment="1"{spacing}>{html.escape(p.text)}'
        '</content></item>'
        for i, p in enumerate(pieces))
    return (f'<kdenlivetitle width="{w}" height="{h}" duration="{frames}" out="{frames - 1}" LC_NUMERIC="C" '
            f'kinetic="{role}"{extra}>{items}<startviewport rect="0,0,{w},{h}"/><endviewport rect="0,0,{w},{h}"/>'
            f'<background color="0,0,0,0"/></kdenlivetitle>\n')


def title_text(path: str | Path) -> tuple[str, str]:
    """The words of a ``.kdenlivetitle`` (its items, in order) and its ``kinetic`` role (or "")."""
    root = ET.parse(str(path)).getroot()
    words = [(c.text or "").strip() for c in root.iter("content")]
    return " ".join(w for w in words if w), root.get("kinetic", "")


# -- hold time --------------------------------------------------------------------------------------

def hold_time(text: str, last: bool = False) -> float:
    """Seconds a line must stay fully visible to be read: 0.5 s plus 0.3 s a word; the last line
    of a film at least 2 s."""
    t = 0.5 + 0.3 * len(text.split())
    return max(t, 2.0) if last else t


def _full_frames(clip: dict, fps: float) -> int:
    from ..edit.animate import _value_at, track_keys
    n = clip["duration"]
    track = next((t for t in clip.get("animate") or [] if t.get("property") == "opacity"), None)
    if track is None:
        return n
    keys = track_keys(track, fps)
    return sum(1 for f in range(n) if _value_at(keys, f, fps) >= 0.999)


def check_holds(spec: dict, fps: float, texts: dict[str, str] | None = None, last: str | None = None) -> list[Problem]:
    """``short_hold`` for each title shown fully for less than ``hold_time`` of its text.

    Titles are clips with a ``.kdenlivetitle`` source (text read from the file) or an id in
    ``texts``. A clip's hold is its frames at full opacity. The title that ends last (or
    ``last``) needs at least 2 s. Pieces that ``kinetic_text`` writes for moving or partial
    text are skipped; its full title is checked. ``spec`` is canonical (``normalize``).
    """
    texts = texts or {}
    titles = []
    for c in spec["clips"]:
        text = texts.get(c["id"])
        if text is None and str(c["source"]).lower().endswith(".kdenlivetitle"):
            try:
                text, role = title_text(c["source"])
            except (OSError, ET.ParseError):
                continue
            if role in ("piece", "part"):
                continue
        if text:
            titles.append((c, text))
    if not titles:
        return []
    final = last or max(titles, key=lambda t: t[0]["start"] + t[0]["duration"])[0]["id"]
    problems = []
    for c, text in titles:
        need = hold_time(text, last=c["id"] == final)
        held = _full_frames(c, fps)
        if held < math.ceil(need * fps - 1e-9):
            short = math.ceil(need * fps - 1e-9) - held
            problems.append(Problem("short_hold", f"clip '{c['id']}'", f"'{text[:40]}' is fully visible "
                                    f"{held / fps:.2f} s; {len(text.split())} word(s) need {need:.2f} s"
                                    + (" (the last title)" if c["id"] == final else ""),
                                    f"Hold '{c['id']}' {short} frame(s) longer: lengthen the clip or start its "
                                    "exit later."))
    return problems


# -- kinetic text -------------------------------------------------------------------------------------

@dataclass
class KineticText:
    """Clips (edit-spec form), the title files, the tracks they use and the timing in frames."""

    clips: list[dict]
    files: list[str]
    tracks: list[str]
    tracks_needed: int
    duration: int
    hold: int
    layout: Layout
    notes: list[Problem] = field(default_factory=list)
    mode: str = "titles"
    ass_path: str = ""
    events: list[dict] = field(default_factory=list)
    """``mode="ass"``: one dict per Dialogue event: ``start_frame``, ``end_frame`` (exclusive,
    project frames), ``text`` (override tags and the piece, as the client's subtitle import takes
    it), ``start``/``end`` (ASS times)."""


def _content(pieces: list[Piece], frame_size: tuple[int, int]) -> dict:
    x0 = min(p.x for p in pieces)
    y0 = min(p.y for p in pieces)
    x1 = max(p.x + p.w for p in pieces)
    y1 = max(p.y + p.h for p in pieces)
    w, h = frame_size
    return {"w": round(x1 - x0, 1), "h": round(y1 - y0, 1),
            "anchor": [round((x0 + x1) / 2 / w, 4), round((y0 + y1) / 2 / h, 4)]}


def title_clip(text: str, family: str, size_px: float, out_dir: str | Path, fps: float, clip_id: str = "title",
               track: str = "V2", start: Any = 0, duration: Any = "3s",
               box: tuple[float, float, float, float] | None = None, frame_size: tuple[int, int] = (1920, 1080),
               colour: str = "#ffffff", weight: int = 400, letter_spacing: float = 0, align: str = "center",
               **fields: Any) -> dict:
    """One line (or a few wrapped lines) of still text as a title clip, in one call.

    Writes ``<out_dir>/<clip_id>.kdenlivetitle`` and returns the clip: ``content`` is the text's box
    (so ``staysInFrame`` and the phone sheet measure the text). ``box`` (x, y, w, h) defaults to the
    title-safe area (10 % in from each side); the text wraps to its width and is centred in it.
    Extra fields (``animate``, ``effects``, ``end`` instead of ``duration``: pass ``duration=None``)
    go into the clip. Add an entrance with ``edit.recipes.add_entrance(clip, ...)``."""
    w, h = frame_size
    box = box or (0.1 * w, 0.1 * h, 0.8 * w, 0.8 * h)
    ls = int(round(letter_spacing))
    layout = split_layout(text, family, size_px, box, "line", weight, ls, align)
    if layout.problems:
        raise FontNotFoundError(layout.problems[0])
    if not layout.pieces:
        raise ValueError("the text is empty")
    frames = parse_time(duration, fps) if duration is not None else round(600 * fps)  # 'end' clips: a long file
    folder = Path(out_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{clip_id}.kdenlivetitle"
    path.write_text(pieces_title(layout.pieces, family, size_px, frame_size, frames, colour, weight,
                                 letter_spacing=ls), encoding="utf-8")
    clip = {"id": clip_id, "source": path.as_posix(), "track": track, "start": start,
            "content": _content(layout.pieces, frame_size)}
    if duration is not None:
        clip["duration"] = duration
    clip.update(fields)
    return clip


def _piece_colours(colours: dict | list | None, colour: str, n: int) -> list[str]:
    """``colours`` ({index: colour} or a list, None for the default) as one colour per piece."""
    from ..edit.recipes import RecipeError
    from ..vector.geometry import parse_color
    if colours is None:
        return [colour] * n
    items = colours.items() if isinstance(colours, dict) else enumerate(colours)
    out = [colour] * n
    for key, value in items:
        try:
            i = int(key)
        except (TypeError, ValueError):
            i = -1
        if not 0 <= i < n:
            raise RecipeError(Problem("bad_value", f"colours[{key!r}]", f"piece {key!r} does not exist: the text has "
                                      f"{n} pieces (0 to {n - 1})", "Key colours by the index of the piece, "
                                      "0 for the first word, letter or line."))
        if value is None:
            continue
        try:
            parse_color(value)
        except (TypeError, ValueError) as exc:
            raise RecipeError(Problem("bad_value", f"colours[{key!r}]", f"{value!r} is not a colour ({exc})",
                                      "Give a colour such as '#b0001a'.")) from exc
        out[i] = value
    return out


def kinetic_text(text: str, family: str, size_px: float, box: tuple[float, float, float, float],
                 out_dir: str | Path, fps: float, start: Any = 0, by: str = "word", entrance: str = "blur_in",
                 exit: str | None = "blur_out", stagger: Any = None, exit_stagger: Any = 0, hold: Any = None,
                 tracks: list[str] | None = None, frame_size: tuple[int, int] = (1920, 1080),
                 colour: str = "#ffffff", weight: int = 400, align: str = "center", prefix: str = "kt",
                 last: bool = False, entrance_params: dict | None = None,
                 exit_params: dict | None = None, exit_length: Any = None, mode: str | None = None,
                 context: dict | None = None, spec: dict | None = None, exact: bool = False,
                 letter_spacing: float = 0, entrance_length: Any = None, exit_at: Any = None,
                 land_at: Any = None, colours: dict | list | None = None) -> KineticText:
    """Write the titles (or one ASS file) for ``text`` split ``by`` word, letter or line.

    ``mode``: ``"titles"`` (title clips, every ease exact, tracks needed), ``"ass"`` (one
    ``.ass`` subtitle file with override tags: no video tracks, one subtitle layer in Kdenlive;
    see ``kinetic_ass``) or None: ``"ass"`` for ``by="letter"`` and for more than 4 pieces, else
    ``"titles"``. ASS events have absolute times: ``start`` is a time or a frame number, or any
    edit-spec position (``"beat:8"``, ``"marker:drop+0.5"``, ``"after:intro"``) when ``context``
    (bpm, markers) and, for clip ids, ``spec`` are passed; ``clips`` is empty and ``events``
    lists the Dialogue events. A piece is one event with a straight ``\\move`` (a note says
    the slide is linear); ``exact=True`` cuts an eased move into straight pieces (about one event a
    frame, within 0.5 px of the ease).

    Piece ``i`` starts its ``entrance`` recipe ``i * stagger`` after ``start`` (default stagger:
    the recipe's for ``by``); every piece holds ``hold`` (default ``hold_time(text, last)``)
    after the last one lands; then pieces leave with ``exit`` (None: no exit), ``exit_stagger``
    apart (0: all at once, as one clip), over ``exit_length`` (default 55 % of the entrance: exits
    are 40 to 50 % shorter). Pass ``last=True`` for the film's last line (hold at least 2 s);
    ``check_holds`` treats the title that ends last as that line. ``tracks`` are the video track ids to use, bottom
    first; ``tracks_needed`` says how many it takes, and too few raises ``ValueError``.
    The first clip starts at ``start`` (any position, such as ``"beat:8"``); the others start
    ``with:`` it. ``letter_spacing`` adds that many pixels after each letter (tracking; whole
    pixels, as a title stores it); the layout is centred with it.

    Lengths and placing: ``entrance_length`` is each piece's entrance (default the recipe's own,
    e.g. ``scale_settle`` 0.5 s), ``exit_length`` the exit. ``exit_at`` is where the exit starts,
    as any position (``"beat:18"``, ``"9s"``, a frame; positions need ``context``): the hold is
    then what fills the time from the last landing to it, so ``hold`` and ``exit_at`` do not go
    together. ``entrance_params`` and ``exit_params`` are the recipe's own params
    (``recipes.recipe_params``): ``slide_in`` takes ``direction`` (left, right, up, down) and
    ``distance`` (pixels), ``grey_to_ink`` takes ``grey`` (a colour); the other recipes take none.
    A key a recipe does not take, or a length given there (``duration``), raises ``RecipeError``
    (a ``ValueError`` whose ``problem`` has the fix line).

    Beats: ``stagger``, ``exit_stagger``, ``entrance_length``, ``exit_length`` and ``hold`` also take
    a length in beats (``"1beat"``, ``"0.5beats"``; ``context`` with ``bpm`` needed). A stagger in
    beats keeps every piece on the beat grid (``edit.beat_steps``): with ``start="beat:4"`` and
    ``stagger="1beat"`` piece ``i`` starts on beat ``4 + i`` exactly, where ``"0.5s"`` at a 12.5-frame
    beat puts piece 1 a frame late. ``land_at`` (any position) is where the first piece's entrance
    ENDS, in place of ``start`` (the entrance then starts ``entrance_length`` before it; with a
    stagger in beats piece ``i`` lands on ``land_at + i`` beats).

    ``colours``: a colour per piece, as ``{index: colour}`` or a list (None keeps ``colour``);
    index 0 is the first piece (word, letter or line) of the whole text, so the colours stay with
    their words when ``reframe`` wraps the text again.
    """
    from ..edit.recipes import RecipeError, add_entrance, add_exit, check_params, exit_duration, recipe
    record = {"text": text, "family": family, "size_px": size_px, "box": list(box), "fps": fps, "by": by,
              "entrance": entrance, "exit": exit, "stagger": stagger, "exit_stagger": exit_stagger, "hold": hold,
              "tracks": tracks, "frame_size": list(frame_size), "colour": colour, "weight": weight, "align": align,
              "prefix": prefix, "last": last, "entrance_params": entrance_params, "exit_params": exit_params,
              "exit_length": exit_length, "mode": mode, "exact": exact}
    for key, value in (("entrance_length", entrance_length), ("exit_at", exit_at), ("land_at", land_at),
                       ("colours", colours)):
        if value is not None:
            record[key] = value
    if context and context.get("bpm") is not None:  # so reframe_ass can resolve beats without a context
        record["beat_grid"] = {k: context[k] for k in ("bpm", "beat_offset", "beat_corrections") if k in context}
    bad = check_params(entrance, "entrance", entrance_params, "entrance_params", "entrance_length")
    if exit:
        bad += check_params(exit, "exit", exit_params, "exit_params", "exit_length")
    if exit_at is not None and hold is not None:
        bad.append(Problem("hold_and_exit_at", "hold", "hold and exit_at both place the exit",
                           "Pass exit_at (where the exit starts) or hold (how long after the last landing), not both."))
    if land_at is not None and start != 0:
        bad.append(Problem("start_and_land_at", "land_at", "start and land_at both place the entrance",
                           "Pass land_at (where the first entrance ends) or start (where it begins), not both."))
    if exit_at is not None and not exit:
        bad.append(Problem("exit_at_without_exit", "exit_at", "exit_at is given but exit is None",
                           "Remove exit_at, or name an exit recipe such as 'blur_out'."))
    if bad:
        raise RecipeError(bad[0])
    ls = int(round(letter_spacing))
    if ls:
        record["letter_spacing"] = ls
    layout = split_layout(text, family, size_px, box, by, weight, letter_spacing=ls, align=align)
    if layout.problems:
        raise FontNotFoundError(layout.problems[0])
    pieces = layout.pieces
    if not pieces:
        raise ValueError("the text has no pieces to animate")
    if mode is None:
        mode = "ass" if by == "letter" or len(pieces) > 4 else "titles"
    if mode not in ("titles", "ass"):
        raise ValueError("mode must be 'titles', 'ass' or None")
    rin = recipe(entrance, "entrance")
    rout = recipe(exit, "exit") if exit else None
    from ..edit.positions import PositionError, beat_steps, length_frames
    try:
        e_len = length_frames(entrance_length if entrance_length is not None else rin["duration"], fps, context,
                              "entrance_length")
        x_len = (length_frames(exit_length, fps, context, "exit_length") if exit_length is not None
                 else exit_duration(rin["duration"], fps)) if rout else 0
        hold_given = length_frames(hold, fps, context, "hold") if hold is not None else None
    except PositionError as exc:
        raise RecipeError(exc.problem) from exc
    if e_len < 1:
        raise RecipeError(Problem("bad_length", "entrance_length", "the entrance needs at least 1 frame",
                                  "Pass a longer entrance_length, such as '0.3s'."))
    if rout and x_len < 2:
        raise ValueError("the exit needs at least 2 frames; pass a longer exit_length")
    n = len(pieces)
    piece_colours = _piece_colours(colours, colour, n)
    if land_at is not None:
        try:
            start = ass_start(land_at, fps, context, spec) - e_len
        except ValueError as exc:
            raise RecipeError(Problem("land_at_unresolved", "land_at", f"land_at {land_at!r} did not resolve to a "
                                      f"frame: {exc}", "Pass context= (bpm, markers) and spec= (clip ids), or give "
                                      "land_at as a time.")) from exc
        if start < 0:
            raise RecipeError(Problem("land_before_entrance", "land_at", f"the entrance would start {-start} "
                                      "frame(s) before frame 0", "Move land_at later or use a shorter "
                                      "entrance_length."))
    try:
        t_in = beat_steps(land_at if land_at is not None else start,
                          stagger if stagger is not None else rin["stagger"][by], n, fps, context, spec)
        xst = beat_steps(0, exit_stagger, n, fps, context, spec, "exit_stagger")
    except PositionError as exc:
        raise RecipeError(exc.problem) from exc
    landed = [t + e_len for t in t_in]
    if exit_at is not None:
        try:
            first, at = ass_start(start, fps, context, spec), ass_start(exit_at, fps, context, spec)
        except ValueError as exc:
            raise RecipeError(Problem("exit_at_unresolved", "exit_at", f"start {start!r} or exit_at {exit_at!r} did "
                                      f"not resolve to a frame: {exc}", "Pass context= (bpm, markers) and spec= "
                                      "(clip ids) so both positions resolve, or give both as times.")) from exc
        hold_frames = at - first - max(landed)
        if hold_frames < 0:
            raise RecipeError(Problem("exit_before_landing", "exit_at", f"the exit at frame {at} starts "
                                      f"{-hold_frames} frame(s) before the last piece lands (frame "
                                      f"{first + max(landed)})", "Move exit_at later, or use a shorter "
                                      "entrance_length or stagger."))
    else:
        hold_frames = hold_given if hold_given is not None else math.ceil(hold_time(text, last) * fps - 1e-9)
    hold_end = max(landed) + hold_frames
    t_out = [hold_end + xst[i] for i in range(n)] if rout else [hold_end] * n
    end = max(t_out) + x_len

    if mode == "ass":
        first = ass_start(start, fps, context, spec)
        rec = dict(record, mode="ass", start_frame=first)
        if isinstance(start, str) and land_at is None:
            rec["start_position"] = start  # reframe_ass replays it, so a stagger in beats stays on the grid
        return _ass_text(text, layout, family, size_px, out_dir, fps, first, rin,
                         rout, entrance_params or {}, exit_params or {}, t_in, t_out, e_len, x_len, end, hold_frames,
                         frame_size, colour, weight, prefix, exact, rec, ls, piece_colours)

    # moving clips: pieces that start moving together share one clip
    moving: list[tuple[int, int, list[int], str]] = []
    for kind, times, length in (("in", t_in, e_len), ("out", t_out if rout else [], x_len)):
        groups: dict[int, list[int]] = {}
        for i, t in enumerate(times):
            groups.setdefault(t, []).append(i)
        moving += [(t, t + length, idx, kind) for t, idx in sorted(groups.items())]
    # still clips: the set of landed pieces between two changes
    cuts = sorted(set(landed) | set(t_out))
    still: list[tuple[int, int, list[int]]] = []
    for a, b in zip(cuts, cuts[1:]):
        idx = [i for i in range(n) if landed[i] <= a and t_out[i] >= b]
        if not idx:
            continue
        if still and still[-1][2] == idx and still[-1][1] == a:
            still[-1] = (still[-1][0], b, idx)
        else:
            still.append((a, b, idx))

    # tracks: still clips on the first, moving clips on the lowest free one above it
    busy: list[list[tuple[int, int]]] = [[]]
    placed = []
    for a, b, idx in still:
        busy[0].append((a, b))
        placed.append((a, b, idx, "still", 0))
    for a, b, idx, kind in sorted(moving):
        k = 1
        while k < len(busy) and any(a < e and s < b for s, e in busy[k]):
            k += 1
        if k == len(busy):
            busy.append([])
        busy[k].append((a, b))
        placed.append((a, b, idx, kind, k))
    needed = len(busy)
    track_ids = list(tracks) if tracks is not None else [f"{prefix.upper()}{k + 1}" for k in range(needed)]
    if len(track_ids) < needed:
        raise ValueError(f"kinetic text {text[:30]!r} needs {needed} tracks (1 for still pieces, "
                         f"{needed - 1} for pieces moving at once) and got {len(track_ids)}: pass {needed} track ids, "
                         "or use a longer stagger or a shorter entrance")

    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    clips, files, notes = [], [], []
    placed.sort(key=lambda p: (p[0], p[4]))
    first_id = None
    for a, b, idx, kind, tk in placed:
        group = [pieces[i] for i in idx]
        role = "full" if kind == "still" and len(idx) == n else ("part" if kind == "still" else "piece")
        cid = f"{prefix}_{kind}{idx[0]}" if kind != "still" else f"{prefix}_still{sum(1 for c in clips if '_still' in c['id'])}"
        path = folder / f"{cid}.kdenlivetitle"
        path.write_text(pieces_title(group, family, size_px, frame_size, b - a, colour, weight, role, record, ls,
                                     [piece_colours[i] for i in idx]), encoding="utf-8")
        files.append(str(path))
        clip = {"id": cid, "source": path.as_posix(), "track": track_ids[tk],
                "start": start if first_id is None else f"with:{first_id}+{a}", "duration": b - a,
                "content": _content(group, frame_size)}
        first_id = first_id or cid
        box_ = clip["content"]
        pivot = (box_["anchor"][0] * frame_size[0], box_["anchor"][1] * frame_size[1])
        if kind == "in":
            clip = add_entrance(clip, entrance, fps, frame_size, duration=e_len, pivot=pivot,
                                **(entrance_params or {}))
        elif kind == "out":
            clip = add_exit(clip, exit, fps, frame_size, duration=x_len - 1, pivot=pivot,
                            **(exit_params or {}))  # the last frame shows the end of the exit
        clips.append(clip)
    return KineticText(clips, files, track_ids[:needed], needed, end, hold_frames, layout, notes)


def _ass_text(text, layout, family, size_px, out_dir, fps, start, rin, rout, in_params, out_params, t_in, t_out,
              e_len, x_len, end, hold_frames, frame_size, colour, weight, prefix, exact, record=None,
              letter_spacing: int = 0, piece_colours: list[str] | None = None) -> KineticText:
    from .kinetic_ass import ass_document, ass_font_size, ass_time, piece_events
    first = start
    events = []
    notes: list[Problem] = []
    for i, piece in enumerate(layout.pieces):
        phases = [(rin, in_params, t_in[i], t_in[i] + e_len)]
        life_end = t_out[i] + x_len if rout else end
        if rout:
            phases.append((rout, out_params, t_out[i], t_out[i] + x_len - 1))  # the last frame shows the end
        where = f"piece {i} {piece.text!r}"
        own = piece_colours[i] if piece_colours else colour
        pieces = piece_events(piece, size_px, fps, own, phases, (t_in[i], life_end), where, first, exact,
                              style_colour=colour)
        if not exact and any("\\move" in tags for _, _, tags in pieces) and not notes:
            notes.append(Problem("ass_linear_move", where, "in mode='ass' each slide is one straight \\move: "
                                 "the piece moves at constant speed, not on the recipe's ease",
                                 "Pass exact=True for the eased slide (about one event a frame), or mode='titles'."))
        for a, b, tags in pieces:
            if letter_spacing:
                # libass adds the spacing after the last letter too and centres (\an5) that wider line:
                # move it right by half the spacing so the ink is centred where the layout put it
                tags = f"\\fsp{letter_spacing}" + _shift_x(tags, letter_spacing / 2)
            events.append({"start_frame": first + a, "end_frame": first + b, "start": ass_time(first + a, fps),
                           "end": ass_time(first + b, fps), "tags": tags, "piece": piece.text,
                           "text": "{" + tags + "}" + piece.text})
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{prefix}.ass"
    path.write_text(ass_document(events, family, ass_font_size(family, size_px, weight), frame_size, colour, weight,
                                 record), encoding="utf-8")
    return KineticText([], [str(path)], [], 0, end, hold_frames, layout, notes, "ass", str(path), events)


def _shift_x(tags: str, dx: float) -> str:
    """``tags`` with the x of each ``\\pos`` and ``\\move`` point moved by ``dx`` pixels."""
    import re

    from .kinetic_ass import _num

    def pos(m):
        return f"\\pos({_num(float(m[1]) + dx)},{m[2]})"

    def move(m):
        a = m[1].split(",")
        a[0], a[2] = _num(float(a[0]) + dx), _num(float(a[2]) + dx)
        return "\\move(" + ",".join(a) + ")"
    return re.sub(r"\\move\(([^)]*)\)", move, re.sub(r"\\pos\(([-\d.]+),([^)]*)\)", pos, tags))


def ass_start(start: Any, fps: float, context: dict | None = None, spec: dict | None = None) -> int:
    """The project frame of ``start``: a time or a frame number, or with ``context`` (and
    ``spec`` for clip ids) any edit-spec position, resolved by ``resolve_positions``."""
    try:
        return parse_time(start, fps)
    except Exception as exc:  # noqa: BLE001 - a position such as "beat:8" has no time of its own
        if context is None and spec is None:
            raise ValueError(f"mode='ass' needs start as a time or a frame number, not {start!r}: pass context= "
                             "(bpm, markers) and spec= (clip ids) to resolve it, or use mode='titles'") from exc
    from ..edit.positions import resolve_positions
    label = "\x00kinetic start"
    base = dict(spec or {})
    markers = base.get("markers") if isinstance(base.get("markers"), list) else []
    base["markers"] = [*markers, {"label": label, "at": start}]
    resolved, problems = resolve_positions(base, fps, context)
    own = [p for p in problems if p.where == f"markers[{len(markers)}].at"]
    at = resolved["markers"][-1]["at"]
    if own or not isinstance(at, int):
        p = (own or problems or [Problem("bad_position", "start", f"start {start!r} did not resolve",
                                         "Set start to a time, a frame number or an edit-spec position.")])[0]
        raise ValueError(f"start {start!r}: {p.message}. {p.fix.replace(p.where, 'start')}")
    return at


__all__ = ["KineticText", "Layout", "Piece", "ass_start", "check_holds", "hold_time", "kinetic_text", "pieces_title",
           "split_layout", "title_text"]
