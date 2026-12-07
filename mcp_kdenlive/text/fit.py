"""Text measuring and fitting for titles, with Pillow and fontTools (plan item M13).

Rules implemented here:

- Fonts are found by family name in the Windows font folders (``%WINDIR%\\Fonts`` and the
  per-user ``%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts``). Family and style come from each
  file's name table (typographic family, name ID 16, else family, name ID 1), weight from
  ``OS/2.usWeightClass``, italic from ``OS/2.fsSelection``. Collections (.ttc) are read
  face by face. The scan runs once per process and is cached in memory.
- ``find_font`` picks the face of that family with normal width, then the wanted italic,
  then the nearest weight (a family without italic falls back to upright, as Qt synthesises the slant).
- ``size_px`` is the em size in pixels (Qt's ``QFont::setPixelSize``), not points.
- ``measure`` returns per line the advance width (pen movement, with ``letter_spacing``
  pixels added between characters) and the ink box; ``line_height`` is ascent + descent.
  A block of n lines is ``n * line_height`` high (no extra leading).
- ``fit_size`` searches sizes to 0.01 px, so the width at the result is within a pixel
  of the limit unless the height limit or ``max_size`` binds first.
- ``wrap`` breaks greedily at spaces and keeps existing line breaks; a single word wider
  than the limit stays on its own line (``check_text`` reports it).

Accuracy: Kdenlive's titler draws text with Qt (QPainter/QTextLayout), which has its own
hinting, kerning and shaping. These numbers are FreeType's through Pillow, so they are
estimates until a live check through Kdenlive exists. The difference to Qt is unmeasured:
no Qt binding is available to Python on this machine. Kerning is applied when Pillow is
built with libraqm; otherwise Pillow's basic layout uses the font's kern table only.
"""

from __future__ import annotations

import difflib
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from ..edit.spec import Problem

_FONT_EXT = {".ttf", ".otf", ".ttc", ".otc"}
_SCAN: list["FontFace"] | None = None


@dataclass(frozen=True)
class FontFace:
    family: str
    style: str
    weight: int
    italic: bool
    path: str
    index: int = 0
    stretch: int = 5  # OS/2 usWidthClass: 5 is normal, 3 condensed (Arial Narrow shares family "Arial")


@dataclass
class LineMetrics:
    text: str
    advance: float
    ink: tuple[float, float, float, float]  # left, top, right, bottom relative to the pen at the top line


@dataclass
class Measurement:
    width: float
    height: float
    line_height: float
    lines: list[LineMetrics] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)  # font_missing; then all sizes are 0


@dataclass
class FitResult:
    size_px: float
    width: float
    height: float
    problems: list[Problem] = field(default_factory=list)


class Wrapped(list):
    """Lines from ``wrap``; ``problems`` holds ``font_missing`` when the font was not found."""

    def __init__(self, lines=(), problems=None):
        super().__init__(lines)
        self.problems: list[Problem] = list(problems or [])


class FontNotFoundError(LookupError):
    def __init__(self, problem: Problem):
        super().__init__(problem.message)
        self.problem = problem


def font_dirs() -> list[Path]:
    dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    return [d for d in dirs if d.is_dir()]


def _name(names, *ids: int) -> str | None:
    for nid in ids:
        rec = names.getName(nid, 3, 1, 0x409) or names.getName(nid, 3, 1) or names.getName(nid, 1, 0)
        if rec is None:
            rec = next((r for r in names.names if r.nameID == nid), None)
        if rec is not None:
            try:
                return rec.toUnicode().strip()
            except UnicodeDecodeError:
                continue
    return None


def _faces(path: Path) -> list[FontFace]:
    from fontTools.ttLib import TTCollection, TTFont

    try:
        if path.suffix.lower() in (".ttc", ".otc"):
            fonts = list(TTCollection(str(path), lazy=True).fonts)
        else:
            fonts = [TTFont(str(path), lazy=True, fontNumber=0)]
    except Exception:  # noqa: BLE001 - damaged or unsupported font files are skipped
        return []
    out = []
    for index, font in enumerate(fonts):
        try:
            names = font["name"]
            family = _name(names, 16, 1)
            style = _name(names, 17, 2) or "Regular"
            os2 = font["OS/2"] if "OS/2" in font else None
            weight = int(os2.usWeightClass) if os2 is not None else (700 if "bold" in style.lower() else 400)
            italic = bool(os2.fsSelection & 1) if os2 is not None else "italic" in style.lower()
            stretch = int(os2.usWidthClass) if os2 is not None else 5
        except Exception:  # noqa: BLE001
            continue
        if family:
            out.append(FontFace(family, style, weight, italic, str(path), index, stretch))
    return out


def installed_faces(refresh: bool = False) -> list[FontFace]:
    """All font faces in the Windows font folders (scanned once, then cached)."""
    global _SCAN
    if _SCAN is None or refresh:
        faces: list[FontFace] = []
        logging.disable(logging.ERROR)  # some system fonts have damaged tables; fontTools warns per file
        try:
            for d in font_dirs():
                for f in sorted(d.iterdir()):
                    if f.suffix.lower() in _FONT_EXT:
                        faces += _faces(f)
        finally:
            logging.disable(logging.NOTSET)
        _SCAN = faces
    return _SCAN


def families() -> list[str]:
    return sorted({f.family for f in installed_faces()}, key=str.lower)


def _missing_font(family: str) -> Problem:
    names = families()
    lower = {n.lower(): n for n in names}
    close = [lower[n] for n in difflib.get_close_matches(family.lower(), list(lower), n=3, cutoff=0.0)]
    return Problem("font_missing", "family", f"font family {family!r} is not installed",
                   f"Use an installed family such as {', '.join(close)}, or install {family!r}.")


def find_font(family: str, weight: int = 400, italic: bool = False) -> FontFace:
    """The installed face nearest to ``weight`` and ``italic``. Raise ``FontNotFoundError``."""
    candidates = [f for f in installed_faces() if f.family.lower() == str(family).strip().lower()]
    if not candidates:
        raise FontNotFoundError(_missing_font(str(family)))
    return min(candidates, key=lambda f: (abs(f.stretch - 5), f.italic != italic, abs(f.weight - weight),
                                          f.path, f.index))


def _pil_font(face: FontFace, size_px: float):
    from PIL import ImageFont

    return ImageFont.truetype(face.path, size=size_px, index=face.index)


def measure(text: str, family: str, size_px: float, weight: int = 400, letter_spacing: float = 0.0,
            italic: bool = False) -> Measurement:
    """Advance width and ink box per line, in pixels.

    A missing font never raises: the result has zero sizes and the ``font_missing`` problem.
    """
    try:
        face = find_font(family, weight, italic)
    except FontNotFoundError as exc:
        return Measurement(0.0, 0.0, 0.0, [], [exc.problem])
    font = _pil_font(face, size_px)
    ascent, descent = font.getmetrics()
    line_height = float(ascent + descent)
    lines = []
    for i, line in enumerate(text.split("\n")):
        extra = letter_spacing * max(0, len(line) - 1)
        advance = float(font.getlength(line)) + extra
        if line.strip():
            left, top, right, bottom = font.getbbox(line)
            ink = (float(left), float(top) + i * line_height, float(right) + extra, float(bottom) + i * line_height)
        else:
            ink = (0.0, i * line_height, 0.0, i * line_height)
        lines.append(LineMetrics(line, advance, ink))
    width = max((ln.advance for ln in lines), default=0.0)
    return Measurement(width, line_height * len(lines), line_height, lines)


def fit_size(text: str, family: str, max_width_px: float, max_height_px: float | None = None, weight: int = 400,
             min_size: float = 8, max_size: float = 2000, letter_spacing: float = 0.0) -> FitResult:
    """Largest size (0.01 px steps) at which the text fits; a problem when even ``min_size`` does not."""
    try:
        find_font(family, weight)
    except FontNotFoundError as exc:
        return FitResult(0.0, 0.0, 0.0, [exc.problem])

    def fits(size: float) -> tuple[bool, Measurement]:
        m = measure(text, family, size, weight, letter_spacing)
        ok = m.width <= max_width_px and (max_height_px is None or m.height <= max_height_px)
        return ok, m

    ok, m = fits(min_size)
    if not ok:
        return FitResult(min_size, m.width, m.height, [Problem(
            "does_not_fit", "text", f"even at {min_size:g} px the text is {m.width:.0f} x {m.height:.0f} px, "
            f"over the {max_width_px:g}" + (f" x {max_height_px:g}" if max_height_px else "") + " px limit",
            "Shorten the text, wrap it into more lines, or allow a smaller minimum size.")])
    ok, m_hi = fits(max_size)
    if ok:
        return FitResult(float(max_size), m_hi.width, m_hi.height)
    lo, hi, best = float(min_size), float(max_size), m
    while hi - lo > 0.01:
        mid = (lo + hi) / 2
        ok, m = fits(mid)
        if ok:
            lo, best = mid, m
        else:
            hi = mid
    return FitResult(lo, best.width, best.height)


def wrap(text: str, family: str, size_px: float, max_width_px: float, weight: int = 400,
         letter_spacing: float = 0.0) -> Wrapped:
    """Greedy line breaks at spaces; existing newlines are kept.

    Returns a list of lines with a ``problems`` attribute. A missing font never raises: the
    text comes back split only at its own newlines, with the ``font_missing`` problem.
    """
    try:
        face = find_font(family, weight)
    except FontNotFoundError as exc:
        return Wrapped(text.split("\n"), [exc.problem])
    font = _pil_font(face, size_px)

    def width(s: str) -> float:
        return float(font.getlength(s)) + letter_spacing * max(0, len(s) - 1)

    out: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if not line or width(candidate) <= max_width_px:
                line = candidate
            else:
                out.append(line)
                line = word
        out.append(line)
    return Wrapped(out)


def content_box(text: str, family: str, size_px: float, frame_size: tuple[int, int], align: str = "center",
                weight: int = 400, letter_spacing: float = 0.0, anchor_y: float = 0.5, safe: float = 0.8) -> dict:
    """``{"w", "h", "anchor"}`` of a title's drawn text, for a clip's ``content`` field.

    ``w`` and ``h`` come from ``measure`` (advance width, line height times lines).
    ``anchor`` is the box centre as fractions of the frame: x is 0.5 for ``align="center"``;
    for ``"left"``/``"right"`` the box touches the title-safe edge (``safe`` of the frame).
    Raises ``FontNotFoundError`` (with ``.problem``) like ``find_font``, because there is no
    box to return without the font.
    """
    if align not in ("center", "left", "right"):
        raise ValueError("align must be 'center', 'left' or 'right'")
    m = measure(text, family, size_px, weight, letter_spacing)
    if m.problems:
        raise FontNotFoundError(m.problems[0])
    width, _height = frame_size
    edge = (1 - safe) / 2 * width
    cx = {"center": width / 2, "left": edge + m.width / 2, "right": width - edge - m.width / 2}[align]
    return {"w": round(m.width, 1), "h": round(m.height, 1), "anchor": [round(cx / width, 4), anchor_y]}


def missing_glyphs(text: str, face: FontFace) -> list[str]:
    """Characters of ``text`` the font has no glyph for (whitespace ignored), in order of appearance."""
    from fontTools.ttLib import TTFont

    logging.disable(logging.ERROR)  # damaged tables in some system fonts
    try:
        cmap = TTFont(face.path, lazy=True, fontNumber=face.index).getBestCmap() or {}
    finally:
        logging.disable(logging.NOTSET)
    seen: list[str] = []
    for ch in text:
        if not ch.isspace() and ord(ch) not in cmap and ch not in seen:
            seen.append(ch)
    return seen


_FALLBACKS = ("Segoe UI", "Arial", "Calibri", "Times New Roman", "Noto Sans", "Segoe UI Symbol",
              "Segoe UI Emoji", "Nirmala UI", "Microsoft YaHei", "Yu Gothic", "Malgun Gothic")


def _covers(family: str, chars: list[str]) -> bool:
    try:
        return not missing_glyphs("".join(chars), find_font(family))
    except FontNotFoundError:
        return False


def check_text(text: str, family: str, size_px: float, frame_size: tuple[int, int], safe: float = 0.8,
               weight: int = 400, letter_spacing: float = 0.0) -> list[Problem]:
    """Problems for a title: font missing, glyphs missing, wider or taller than title-safe."""
    try:
        face = find_font(family, weight)
    except FontNotFoundError as exc:
        return [exc.problem]
    problems = []
    missing = missing_glyphs(text, face)
    if missing:
        shown = " ".join(f"{c} (U+{ord(c):04X})" for c in missing)
        covering = [f for f in _FALLBACKS if f.lower() != face.family.lower() and _covers(f, missing)]
        problems.append(Problem("glyph_missing", "text", f"{face.family} has no glyph for {shown}",
                                (f"Use a font that has them, such as {', '.join(covering[:3])}"
                                 if covering else "Use a font that has these characters")
                                + ", or replace the characters."))
    width, height = frame_size
    safe_w, safe_h = width * safe, height * safe
    m = measure(text, family, size_px, weight, letter_spacing)
    if m.width > safe_w or m.height > safe_h:
        fit = fit_size(text, family, safe_w, safe_h, weight, min_size=1, max_size=max(size_px, 1),
                       letter_spacing=letter_spacing)
        lines = wrap(text, family, size_px, safe_w, weight, letter_spacing)
        what = (f"{m.width:.0f} px wide" if m.width > safe_w else "") + \
               (" and " if m.width > safe_w and m.height > safe_h else "") + \
               (f"{m.height:.0f} px high" if m.height > safe_h else "")
        fix = f"Set the size to {int(fit.size_px)} px or less"
        if m.width > safe_w and len(lines) > len(text.split("\n")):
            fix += f", or wrap it into {len(lines)} lines at {size_px:g} px"
        problems.append(Problem("outside_title_safe", "text",
                                f"at {size_px:g} px the text is {what}, over the title-safe "
                                f"{safe_w:.0f} x {safe_h:.0f} px ({safe:.0%} of {width}x{height})", fix + "."))
    return problems
