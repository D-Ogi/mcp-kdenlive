"""An edit spec as one MLT XML file that melt plays, without Kdenlive (plan C4, Q3).

The file is built the way Kdenlive builds a project (``KdenliveDoc::createEmptyDocument``):

- track 0 is a black background; every spec track is a tractor of two playlists (a same-track
  mix puts the later clip on the other playlist, with a ``luma`` and a ``mix`` transition inside
  that track tractor, as Kdenlive's mixes);
- each video track is composited onto track 0 with ``qtblend`` (``always_active``) and each
  track's sound is added with ``mix`` (``sum=1``), as Kdenlive's internal track transitions;
- each clip is an entry with its filters: the compiled motion (``qtblend`` filter with ``rect``
  and ``rotation``), the compiled effects, the sound (``volume`` ``level`` in dB) and the sound
  fades (``volume`` with ``gain`` and ``end``, as Kdenlive's ``fadein`` / ``fadeout``);
- a speed other than 1 uses the ``timewarp`` producer; a remap (``edit/remap.py``) is a ``chain``
  with the ``timeremap`` link at in point 0;
- a missing source becomes a colour card with the clip id written on it, so a spec can be
  watched before the footage exists.

The preview is an estimate. Kdenlive's own render is the film: compare the two with
``compare_with_render``.
"""

from __future__ import annotations

import hashlib
import html
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..edit.colour import colour_key, is_colour
from ..edit.remap import compile_remap, remap_state
from ..edit.spec import Problem
from ..melt_paths import shader_text
from .subtitles import subtitle_filename

AUDIO_ONLY = frozenset({".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".wma", ".aif", ".aiff"})


class PreviewError(ValueError):
    def __init__(self, problems: list[Problem]):
        super().__init__("; ".join(f"{p.message}. {p.fix}" for p in problems))
        self.problems = problems


@dataclass
class Preview:
    """The MLT file, its length in frames, the clips shown as cards, and notes."""

    path: str
    frames: int
    fps: float
    frame_size: tuple[int, int]
    cards: list[str] = field(default_factory=list)
    notes: list[Problem] = field(default_factory=list)


def _prop(name: str, value: Any) -> str:
    return f'<property name="{name}">{html.escape(str(value), quote=False)}</property>'


def card(clip_id: str, source: str, frame_size: tuple[int, int], folder: Path) -> Path:
    """A PNG of one colour (from the clip id) with the id and the file name written on it."""
    from PIL import Image, ImageDraw

    from ..checks.sheets import _font
    w, h = frame_size
    digest = hashlib.md5(clip_id.encode("utf-8")).digest()
    colour = tuple(60 + b % 120 for b in digest[:3])
    img = Image.new("RGB", (w, h), colour)
    draw = ImageDraw.Draw(img)
    big, small = _font(max(12, h // 10)), _font(max(10, h // 28))
    draw.text((w / 2, h / 2), clip_id, font=big, fill=(255, 255, 255), anchor="mm")
    draw.text((w / 2, h / 2 + h // 8), Path(source).name or source, font=small, fill=(235, 235, 235), anchor="mm")
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"card_{hashlib.md5((clip_id + source).encode('utf-8')).hexdigest()[:10]}_{w}x{h}.png"
    if not out.exists():
        img.save(out)
    return out


def _kind(source: str) -> str:
    from ..edit.validate import IMAGE_EXTENSIONS
    ext = Path(source).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in AUDIO_ONLY:
        return "audio"
    return "video"


def _filters(c: dict, fps: float, origin: int, first: int, last: int) -> list[str]:
    """Filters of one entry, as Kdenlive writes them: no in point, so they cover the whole entry
    (also the head and tail a mix adds) and MLT reads their keys as source frames. Spec keys
    count from the cut, so they move to ``origin`` (the source frame at the cut); before the
    first key and after the last the value holds. Fades sit at the entry's edges (``first`` and
    ``last`` source frames), where Kdenlive's ``adjustFadeLength`` puts them."""
    from ..edit.animate import shift_keyframes
    from ..edit.sound import level, sound_state
    out = []

    def filt(service: str, props: dict, span: tuple[int, int] | None = None) -> str:
        where = f' in="{span[0]}" out="{span[1]}"' if span else ""
        if "shader_path" in props and Path(props["shader_path"]).is_file():
            # placebo opens shader_path with the ANSI file API (black on a non-ASCII path): send the text
            props = {("shader_text" if k == "shader_path" else k): (shader_text(Path(v)) if k == "shader_path" else v)
                     for k, v in props.items()}
        return f'<filter mlt_service="{service}"{where}>{_prop("mlt_service", service)}' + \
            "".join(_prop(k, v if span or k == "shader_text" else shift_keyframes(v, origin))
                    for k, v in props.items()) + "</filter>"
    anim = c.get("animation")
    if anim and anim.get("rect"):
        props = {"rect": anim["rect"], "compositing": 0, "distort": 0}
        if anim.get("rotation"):
            props["rotation"] = anim["rotation"]
        out.append(filt("qtblend", props))
    for e in c.get("effects") or []:
        mlt = e.get("mlt") or {}
        if mlt.get("service") and e.get("enabled", True):
            out.append(filt(mlt["service"], mlt.get("properties", {})))
    state = sound_state(c)
    if state.get("volume") or state.get("envelope"):
        value, _ = level(state, fps)
        out.append(filt("volume", {"level": value}))
    n_in, n_out = int(c.get("fade_in", 0) or 0), int(c.get("fade_out", 0) or 0)
    if n_in:
        out.append(filt("volume", {"gain": 0, "end": 1}, (first, first + n_in - 1)))
    if n_out:
        out.append(filt("volume", {"gain": 1, "end": 0}, (last - n_out + 1, last)))
    return out


def spec_to_mlt(spec: dict, fps: float, frame_size: tuple[int, int] | None = None, context: dict | None = None,
                sources: dict[str, str] | None = None, path: str | Path | None = None,
                subtitles: list[str] | None = None, library: Any = None) -> Preview:
    """Write ``spec`` as an MLT XML file (default: ``preview.mlt`` in the working folder).

    ``sources`` maps a spec source to the file to use instead (a proxy, a test picture).
    ``subtitles`` are ``.ass`` or ``.srt`` files drawn over the whole edit (as Kdenlive's
    subtitle layer; ``kinetic_text(mode="ass")`` writes one). Raise ``PreviewError`` with the
    spec's problems when it does not validate.
    """
    from ..edit.mixes import split
    from ..edit.spec import DEFAULT_FRAME_SIZE
    from ..edit import normalize, validate
    size = tuple(frame_size or spec.get("frame_size") or DEFAULT_FRAME_SIZE)
    problems = validate(spec, fps, context, size, library)
    if problems:
        raise PreviewError(problems)
    canon = normalize(spec, fps, context, size, library)
    out_path = Path(path or "preview.mlt").resolve()
    cards_dir = out_path.parent / "preview_cards"
    sources = sources or {}
    w, h = size
    rate = Fraction(fps).limit_denominator(1001)
    clips = [c for c in canon["clips"]]
    total = max((c["start"] + c["duration"] for c in clips), default=1)
    result = Preview(str(out_path), total, float(fps), (w, h))

    producers, track_xml = [], []
    by_track: dict[str, list[dict]] = {t["id"]: [] for t in canon["tracks"]}
    for c in clips:
        by_track.setdefault(c["track"], []).append(c)
    pid = 0
    for t in canon["tracks"]:
        lanes: list[list[str]] = [[], []]
        ends = [0, 0]
        transitions = []
        lane_of: dict[str, int] = {}
        for c in sorted(by_track.get(t["id"], []), key=lambda c: c["start"]):
            src = sources.get(c["source"], c["source"])
            kind = _kind(src)
            colour = colour_key(src) if is_colour(src) else None
            if colour:
                kind = "image"
            elif not Path(src).exists():
                src = str(card(c["id"], c["source"], (w, h), cards_dir))
                kind = "image"
                result.cards.append(c["id"])
            start, dur, speed = c["start"], c["duration"], float(c.get("speed", 1.0))
            first = round(c.get("in", 0) / speed) if speed != 1 else int(c.get("in", 0))
            remap = remap_state(c) if kind != "image" else {}
            if remap:  # a chain at source frame 0; the map says which source frame plays (edit/remap.py)
                first = 0
            mix = c.get("mix")
            prev = next((p for p in by_track.get(t["id"], []) if p is not c and p["start"] + p["duration"] == start),
                        None) if mix else None
            lane = 0
            head = 0
            if mix and prev is not None and prev["id"] in lane_of:
                before, after = split(int(mix["duration"]))
                lane = 1 - lane_of[prev["id"]]
                head = before
                # Kdenlive: in = mixIn, out = mixIn + duration (TrackModel::requestClipMix), so the last
                # frame of the mix is the later clip alone; the earlier clip ends one frame before that
                transitions.append((start - before, start + after, mix.get("type", "dissolve"), lane, mix))
            lane_of[c["id"]] = lane
            # the earlier clip of a mix plays on past the cut
            tail = 0
            nxt = next((n for n in by_track.get(t["id"], []) if n.get("mix") and n["start"] == start + dur), None)
            if nxt is not None:
                tail = split(int(nxt["mix"]["duration"]))[1]
            pos, length = start - head, dur + head + tail
            first -= head
            props = {"resource": src if speed == 1 else f"{speed:g}:{src}"}
            if speed != 1:
                props["mlt_service"] = "timewarp"
            if colour:  # MLT's colour producer; speed does not change a colour
                props = {"mlt_service": "color", "resource": "0x" + colour[1:]}
            if kind == "image":
                props["length"] = first + length + 1
                props["ttl"] = 1
            if t["kind"] == "audio":
                props["video_index"] = -1
            elif c.get("streams") == "video" or kind == "image":
                props["audio_index"] = -1
            p = f"p{pid}"
            pid += 1
            if remap:
                link = {"mlt_service": "timeremap", "time_map": compile_remap(remap, dur, fps).time_map,
                        "pitch": 1 if remap.get("pitch") else 0, "image_mode": "nearest"}
                producers.append(f'<chain id="{p}" in="0" out="{max(first + length - 1, 0)}">'
                                 + "".join(_prop(k, v) for k, v in props.items())
                                 + "<link>" + "".join(_prop(k, v) for k, v in link.items()) + "</link></chain>")
            else:
                producers.append(f'<producer id="{p}" in="0" out="{max(first + length - 1, 0)}">'
                                 + "".join(_prop(k, v) for k, v in props.items()) + "</producer>")
            gap = pos - ends[lane]
            if gap > 0:
                lanes[lane].append(f'<blank length="{gap}"/>')
            lanes[lane].append(f'<entry producer="{p}" in="{max(first, 0)}" out="{max(first, 0) + length - 1}">'
                               + "".join(_filters(c, fps, max(first, 0) + head, max(first, 0), max(first, 0) + length - 1))
                               + "</entry>")
            ends[lane] = pos + length
        inner = "".join(f'<track producer="{t["id"]}_{k}"/>' for k in (0, 1))
        playlists = "".join(f'<playlist id="{t["id"]}_{k}">{"".join(lanes[k])}</playlist>' for k in (0, 1))
        trans = ""
        for a, b, kind, lane, mx in transitions:
            # alpha_over 0 and fix_background_alpha 1: what Kdenlive writes on a mix. With MLT's default
            # alpha_over the later clip is laid over with the progress as alpha and the ramp is not linear.
            luma = {"a_track": 0, "b_track": 1, "reverse": 1 if lane == 0 else 0, "alpha_over": 0,
                    "fix_background_alpha": 1}
            if kind != "dissolve":
                from ..edit.kdenlive_backend import KdenliveBackend
                luma["resource"] = (KdenliveBackend(None).lumas_dir() / f"{kind}.pgm").as_posix()
                luma["softness"] = f"{float(mx.get('softness', 0)):g}"
                luma["invert"] = 1 if mx.get("invert") else 0
            if t["kind"] == "video":
                trans += f'<transition in="{a}" out="{b}">{_prop("mlt_service", "luma")}' + \
                    "".join(_prop(k, v) for k, v in luma.items()) + "</transition>"
            trans += f'<transition in="{a}" out="{b}">{_prop("mlt_service", "mix")}' + \
                "".join(_prop(k, v) for k, v in {"a_track": 0, "b_track": 1, "reverse": luma["reverse"],
                                                 "start": 0, "end": 1}.items()) + "</transition>"
        track_xml.append(playlists + f'<tractor id="{t["id"]}">'
                         f'<multitrack>{inner}</multitrack>{trans}</tractor>')

    main_tracks = '<track producer="black"/>' + "".join(f'<track producer="{t["id"]}"/>' for t in canon["tracks"])
    comp = ""
    for i, t in enumerate(canon["tracks"], start=1):
        if t["kind"] == "video":
            comp += f'<transition>{_prop("mlt_service", "qtblend")}{_prop("a_track", 0)}{_prop("b_track", i)}' \
                    f'{_prop("always_active", 1)}{_prop("internal_added", 237)}</transition>'
        comp += f'<transition>{_prop("mlt_service", "mix")}{_prop("a_track", 0)}{_prop("b_track", i)}' \
                f'{_prop("always_active", 1)}{_prop("sum", 1)}{_prop("accepts_blanks", 1)}' \
                f'{_prop("internal_added", 237)}</transition>'
    subs = "".join(f'<filter>{_prop("mlt_service", "avfilter.subtitles")}'
                   f'{_prop("av.filename", subtitle_filename(s))}</filter>' for s in subtitles or [])
    xml = (f'<?xml version="1.0" encoding="utf-8"?>\n<mlt LC_NUMERIC="C" producer="main">'
           f'<profile width="{w}" height="{h}" frame_rate_num="{rate.numerator}" frame_rate_den="{rate.denominator}" '
           f'progressive="1" sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="{w}" '
           f'display_aspect_den="{h}" colorspace="709"/>'
           f'<producer id="black" in="0" out="{total - 1}">{_prop("resource", "black")}'
           f'{_prop("mlt_service", "color")}{_prop("length", total)}{_prop("set.test_audio", 0)}</producer>'
           + "".join(producers) + "".join(track_xml)
           + f'<tractor id="main" in="0" out="{total - 1}"><multitrack>{main_tracks}</multitrack>{comp}{subs}'
           f'</tractor></mlt>\n')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(xml, encoding="utf-8")
    return result
