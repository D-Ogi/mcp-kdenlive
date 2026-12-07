# Reference: text fitting (`mcp_kdenlive.text`)

Measure title text before it goes into Kdenlive: find an installed font, measure, fit a size, wrap,
and check against title-safe and the font's glyphs. Sizes are pixels per em (Qt `setPixelSize`).
A missing font is a `font_missing` problem with three close families in the fix line. Only `find_font`
and `content_box` raise `FontNotFoundError` (its `.problem` is that problem); `measure` (result
`.problems`), `fit_size`, `wrap` (result `.problems`) and `check_text` return it and never raise.
The numbers come from FreeType through Pillow. Kdenlive's titler draws with Qt, so they are estimates;
the difference to Qt is not measured yet.

## Functions and types in `mcp_kdenlive.text`

### `find_font`

```text
find_font(family: str, weight: int = 400, italic: bool = False) -> FontFace
```

The installed face nearest to `weight` and `italic`. Raise `FontNotFoundError`.

```python runnable
from mcp_kdenlive.text import find_font, FontNotFoundError
face = find_font("Arial", weight=700)
print(face.family, face.style, face.weight)
try:
    find_font("Ariel")
except FontNotFoundError as exc:
    print(exc.problem.fix)
```

```text output
Arial Bold 700
Use an installed family such as Arial, Gabriola, Ravie, or install 'Ariel'.
```

### `measure`

```text
measure(text: str, family: str, size_px: float, weight: int = 400, letter_spacing: float = 0.0, italic: bool = False) -> Measurement
```

Advance width and ink box per line, in pixels.

```python runnable
from mcp_kdenlive.text import measure
m = measure("NIGHT DRIVE\nZażółć Nova", "Arial", 120)
print(round(m.width, 1), m.height, [round(line.advance, 1) for line in m.lines])
```

```text output
771.2 270.0 [771.2, 666.9]
```

### `fit_size`

```text
fit_size(text: str, family: str, max_width_px: float, max_height_px: float | None = None, weight: int = 400, min_size: float = 8, max_size: float = 2000, letter_spacing: float = 0.0) -> FitResult
```

Largest size (0.01 px steps) at which the text fits; a problem when even `min_size` does not.

```python runnable
from mcp_kdenlive.text import fit_size
fit = fit_size("NIGHT DRIVE", "Arial", 1536)
print(round(fit.size_px, 2), round(fit.width, 2))
```

```text output
239.01 1535.98
```

### `wrap`

```text
wrap(text: str, family: str, size_px: float, max_width_px: float, weight: int = 400, letter_spacing: float = 0.0) -> Wrapped
```

Greedy line breaks at spaces; existing newlines are kept.

```python runnable
from mcp_kdenlive.text import wrap
print(wrap("The city lights were burning bright along the empty road", "Arial", 96, 1536))
```

```text output
['The city lights were burning bright', 'along the empty road']
```

### `check_text`

```text
check_text(text: str, family: str, size_px: float, frame_size: tuple[int, int], safe: float = 0.8, weight: int = 400, letter_spacing: float = 0.0) -> list[Problem]
```

Problems for a title: font missing, glyphs missing, wider or taller than title-safe.

```python runnable
from mcp_kdenlive.text import check_text
for p in check_text("Zażółć gęślą jaźń, night drive ✈", "Arial", 140, (1920, 1080)):
    print(p.code, "|", p.message, "|", p.fix)
```

```text output
glyph_missing | Arial has no glyph for ✈ (U+2708) | Use a font that has them, such as Segoe UI Symbol, Segoe UI Emoji, or replace the characters.
outside_title_safe | at 140 px the text is 1949 px wide, over the title-safe 1536 x 864 px (80% of 1920x1080) | Set the size to 110 px or less, or wrap it into 2 lines at 140 px.
```

### `missing_glyphs`

```text
missing_glyphs(text: str, face: FontFace) -> list[str]
```

Characters of `text` the font has no glyph for (whitespace ignored), in order of appearance.

```python runnable
from mcp_kdenlive.text import missing_glyphs
print(missing_glyphs("ąęłńóśźż ✈", find_font("Arial")))
```

```text output
['✈']
```

### `installed_faces`

```text
installed_faces(refresh: bool = False) -> list[FontFace]
```

All font faces in the Windows font folders (scanned once, then cached).

```python runnable
from mcp_kdenlive.text import installed_faces
print(any(f.family == "Segoe UI" for f in installed_faces()))
```

```text output
True
```

### `content_box`

```text
content_box(text: str, family: str, size_px: float, frame_size: tuple[int, int], align: str = center, weight: int = 400, letter_spacing: float = 0.0, anchor_y: float = 0.5, safe: float = 0.8) -> dict
```

`{"w", "h", "anchor"}` of a title's drawn text, for a clip's `content` field.

```python runnable
from mcp_kdenlive.text import content_box
print(content_box("Sample Name", "Arial", 72, (1920, 1080)))
print(content_box("Sample Name", "Arial", 72, (1920, 1080), align="left", anchor_y=0.85))
```

```text output
{'w': 456.2, 'h': 82.0, 'anchor': [0.5, 0.5]}
{'w': 456.2, 'h': 82.0, 'anchor': [0.2188, 0.85]}
```

### `FontFace`

```text
FontFace(family: str, style: str, weight: int, italic: bool, path: str, index: int = 0, stretch: int = 5) -> None
```

### `Measurement`

```text
Measurement(width: float, height: float, line_height: float, lines: list[LineMetrics] = <factory>, problems: list[Problem] = <factory>) -> None
```

### `FitResult`

```text
FitResult(size_px: float, width: float, height: float, problems: list[Problem] = <factory>) -> None
```

### `Wrapped`

```text
Wrapped(lines=(), problems=None)
```

Lines from `wrap`; `problems` holds `font_missing` when the font was not found.

### `FontNotFoundError`

```text
FontNotFoundError(problem: Problem)
```

Base class for lookup errors.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `does_not_fit` | fit.py | Shorten the text, wrap it into more lines, or allow a smaller minimum size. |
| `font_missing` | fit.py | Use an installed family such as {', '.join(close)}, or install {family}. |
| `glyph_missing` | fit.py | Use a font that has them, such as {', '.join(covering[:3])} / Use a font that has these characters, or replace the characters. |
| `outside_title_safe` | fit.py | {fix}. |
