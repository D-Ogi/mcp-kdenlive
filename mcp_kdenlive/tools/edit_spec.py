"""MCP tools for the edit spec, motion checks, audio grid, shaders, text fitting and render checks.

Each tool takes text arguments (JSON as text where a structure is needed) and returns short
plain text: one summary line, then each problem as ``[code] where: message`` and a
``Fix:`` line. The ``run_*`` functions hold the work and take a ``KdenliveBackend`` (or any
``TimelineBackend``) directly, so tests call them without a running Kdenlive.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import Context

from mcp_kdenlive.edit import Problem, apply_edit as _apply_edit, describe, format_problems, validate
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend

_BACKENDS: dict[tuple, KdenliveBackend] = {}


def backend_for(client: Any) -> KdenliveBackend:
    """One ``KdenliveBackend`` per client and project file, so ``undo_last_apply`` knows the last apply."""
    getter = getattr(client, "get_project_path", None)
    key = (id(client), getter() if callable(getter) else "")
    if key not in _BACKENDS:
        _BACKENDS[key] = KdenliveBackend.connect(client)  # answers known modal dialogs first
    return _BACKENDS[key]


class _BadInput(ValueError):
    def __init__(self, problem: Problem):
        super().__init__(problem.message)
        self.problem = problem


def _json(text: str, name: str, default: Any = None) -> Any:
    if text is None or str(text).strip() == "":
        if default is not None:
            return default
        raise _BadInput(Problem("bad_json", name, f"{name} is empty", f"Pass {name} as JSON text."))
    try:
        return json.loads(text)
    except ValueError as exc:
        raise _BadInput(Problem("bad_json", name, f"{name} is not valid JSON: {exc}",
                                f"Correct the JSON in {name} at the position the message names.")) from exc


def _text(summary: str, problems: list[Problem], body: str = "") -> str:
    parts = [summary]
    if problems:
        parts.append(format_problems(problems))
    if body:
        parts.append(body)
    return "\n\n".join(parts)


def _guard(fn):
    def run(*args, **kwargs) -> str:
        try:
            return fn(*args, **kwargs)
        except _BadInput as exc:
            return _text("Not run: 1 problem in the input.", [exc.problem])
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


# -- work functions ------------------------------------------------------------------------

@_guard
def run_apply_edit(backend, spec_json: str, fps: float, dry_run: bool = False, context_json: str = "",
                   label: str = "apply_edit") -> str:
    spec = _json(spec_json, "spec_json")
    context = _json(context_json, "context_json", {})
    result = _apply_edit(backend, spec, fps, context or None, label=label, dry_run=dry_run)
    summary = result.summary
    if result.ok and not dry_run and isinstance(backend, KdenliveBackend):
        report = backend.identity_report()
        extra = [f"identity: {report['identity']}"]
        partners = {k: v for k, v in backend.partners.items() if v}
        if partners:
            extra.append("audio parts grouped with: " + ", ".join(sorted(partners)))
        summary += " (" + "; ".join(extra) + ")"
    return _text(summary, list(result.problems) + list(result.notes))


@_guard
def run_describe_timeline(backend) -> str:
    snap = describe(backend)
    problems = []
    if isinstance(backend, KdenliveBackend):
        for lost in backend.identity_report()["lost"]:
            problems.append(Problem("clip_lost", f"clip '{lost['id']}'",
                                    f"clip '{lost['id']}' was on {lost['track']} at frame {lost['start']} and is "
                                    f"not on the timeline any more",
                                    f"Leave '{lost['id']}' out of the spec, or keep it in and apply to insert it again."))
    managed = sum(1 for c in snap["clips"] if c["managed"])
    summary = (f"{len(snap['tracks'])} track(s), {len(snap['clips'])} clip(s) ({managed} managed), "
               f"{len(snap['markers'])} marker(s), {snap['fps']} fps, {snap['frame_size'][0]}x{snap['frame_size'][1]}.")
    return _text(summary, problems, json.dumps(snap, indent=1))


@_guard
def run_validate_edit(spec_json: str, fps: float, context_json: str = "") -> str:
    problems = validate(_json(spec_json, "spec_json"), fps, _json(context_json, "context_json", {}) or None)
    return _text("Valid." if not problems else f"{len(problems)} problem(s).", problems)


@_guard
def run_check_motion(spec_json: str, assertions_json: str, fps: float, context_json: str = "") -> str:
    from mcp_kdenlive.checks import check_motion
    assertions = _json(assertions_json, "assertions_json")
    problems = check_motion(_json(spec_json, "spec_json"), assertions, fps,
                            context=_json(context_json, "context_json", {}) or None)
    return _text(f"All {len(assertions)} assertion(s) hold." if not problems else
                 f"{len(problems)} problem(s) in {len(assertions)} assertion(s).", problems)


@_guard
def run_analyze_audio(path: str, fps: float, levels: bool = True) -> str:
    from mcp_kdenlive.audio_analysis import check_levels, spec_context, tempo_map
    tm = tempo_map(path)
    context = spec_context(path, fps, tempo_map=tm)
    m = tm.meter
    weak = [w for w in tm.windows if not w.reliable]
    problems = check_levels(path) if levels else []
    summary = (f"{m.bpm:.3f} bpm, {m.beats_per_bar} beats per bar, bar {m.bar_period:.4f} s, first downbeat "
               f"{m.downbeat_offset:.4f} s; {len(weak)} of {len(tm.windows)} window(s) not reliable.")
    body = "context: " + json.dumps(context)
    if weak:
        body += "\ngrid not reliable at: " + ", ".join(f"{w.start:g}s" for w in weak)
    return _text(summary, problems, body)


@_guard
def run_convert_shader(source: str, name: str, out_dir: str = "", compile_check: bool = False) -> str:
    from mcp_kdenlive import shaders
    effect = shaders.convert_shadertoy(source, name)
    problems = list(effect.problems)
    written = ""
    if effect.ok and out_dir:
        hook, xml = effect.write(out_dir)
        written = f"hook: {hook}\neffect: {xml}"
    if effect.ok and compile_check:
        problems += shaders.compile_check(effect)
    summary = (f"Converted '{name}': {len(effect.params)} parameter(s), "
               f"{'uses' if effect.uses_time else 'no'} iTime." if not problems else
               f"'{name}': {len(problems)} problem(s).")
    return _text(summary, problems, written)


@_guard
def run_fit_text(text: str, family: str, max_width_px: float, max_height_px: float = 0, weight: int = 400) -> str:
    from mcp_kdenlive.text import fit_size
    result = fit_size(text, family, float(max_width_px), float(max_height_px) or None, weight=int(weight))
    if result.problems and not result.size_px:
        return _text(f"No size for '{family}'.", result.problems)
    return _text(f"size_px {result.size_px:g}: {result.width:.1f} x {result.height:.1f} px.", result.problems)


@_guard
def run_check_render(path: str, expect_json: str = "", spec_json: str = "", fps: float = 0) -> str:
    from mcp_kdenlive.checks import check_against_spec, check_render
    expect = _json(expect_json, "expect_json", {})
    problems = check_render(path, expect) if expect else []
    if spec_json:
        problems += check_against_spec(path, _json(spec_json, "spec_json"), fps)
    return _text("The render matches." if not problems else f"{len(problems)} problem(s) in the render.", problems)


@_guard
def run_contact_sheet(path: str, frames_json: str = "", count: int = 12, columns: int = 4, out_dir: str = "") -> str:
    from mcp_kdenlive.checks import SheetError, contact_sheet
    frames = _json(frames_json, "frames_json", []) or None
    if frames is not None and not (isinstance(frames, list) and all(isinstance(f, int) for f in frames)):
        raise _BadInput(Problem("bad_frames", "frames_json", "frames_json is not a list of frame numbers",
                                "Pass frames_json as a JSON list of integers, for example [0, 50, 100]."))
    try:
        sheet = contact_sheet(path, frames, count=count, columns=columns, out_dir=out_dir or None)
    except SheetError as exc:
        return _text("No sheet: 1 problem.", [exc.problem])
    return f"{sheet.path}\n{sheet.summary}"


@_guard
def run_preview_edit(spec_json: str, fps: float, context_json: str = "", out_dir: str = "", scale: float = 0.5,
                     beats_json: str = "", subtitles_json: str = "", frame_size: tuple[int, int] | None = None,
                     at_json: str = "") -> str:
    from mcp_kdenlive.preview import PreviewError, spec_sheet
    spec = _json(spec_json, "spec_json")
    context = _json(context_json, "context_json", {}) or None
    beats = _json(beats_json, "beats_json", []) or None
    subs = _json(subtitles_json, "subtitles_json", []) or None
    at = _json(at_json, "at_json", []) or None
    try:
        sheet = spec_sheet(spec, out_dir or None, fps, context, frame_size, scale, beats=beats, subtitles=subs, at=at)
    except PreviewError as exc:
        return _text(f"No preview: {len(exc.problems)} problem(s) in the spec.", exc.problems)
    lines = [sheet.summary, f"video: {sheet.video}", f"contact sheet: {sheet.contact}"]
    lines += [f"cut sheet: {sheet.cuts}"] if sheet.cuts else []
    lines += [f"beat sheet: {sheet.beats}"] if sheet.beats else []
    lines.append(f"frames on the contact sheet: {', '.join(str(f) for f in sheet.frames)}")
    if sheet.problems:
        return _text("\n".join(lines), sheet.problems)
    return "\n".join(lines)


@_guard
def run_preview_frame(spec_json: str, frame: int, fps: float, context_json: str = "", out_dir: str = "",
                      subtitles_json: str = "", frame_size: tuple[int, int] | None = None) -> str:
    from mcp_kdenlive.preview import PreviewError, render_frames
    spec = _json(spec_json, "spec_json")
    context = _json(context_json, "context_json", {}) or None
    subs = _json(subtitles_json, "subtitles_json", []) or None
    try:
        out = render_frames(spec, [int(frame)], out_dir or None, fps, context, frame_size, subtitles=subs)
    except PreviewError as exc:
        return _text(f"No preview: {len(exc.problems)} problem(s) in the spec.", exc.problems)
    if int(frame) not in out.paths:
        return _text("No frame.", [Problem("bad_frame", "frame", f"frame {frame} is outside the edit "
                                           f"(0 to {out.preview.frames - 1})", "Pass a frame inside the edit.")])
    cards = f"; {len(out.preview.cards)} clip(s) shown as cards (source missing)" if out.preview.cards else ""
    return f"{out.paths[int(frame)]}\nFrame {frame} of {out.preview.frames} through melt in {out.seconds:.2f} s{cards}; " \
           "an estimate, Kdenlive's render is the film."


@_guard
def run_preflight(spec_json: str, fps: float, context_json: str = "", render_path: str = "", captions_path: str = "",
                  target_lufs: float = -14.0, out_dir: str = "", backend: Any = None) -> str:
    from mcp_kdenlive.checks.preflight import preflight, preflight_text
    spec = _json(spec_json, "spec_json")
    context = _json(context_json, "context_json", {}) or None
    r = preflight(spec, fps, context, render_path or None, backend, captions_path or None, target_lufs=target_lufs,
                  out_dir=out_dir or None)
    return preflight_text(r)


@_guard
def run_index_sources(paths_json: str, fps: float | None = None) -> str:
    """``sources.index`` of the paths (a JSON list of files or folders, or one path) as text."""
    from mcp_kdenlive.sources import index, index_text
    text = paths_json.strip()
    paths = _json(text, "paths_json") if text.startswith(("[", "{", '"')) else text
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p for p in paths):
        return ("[bad_type] paths_json: not a list of paths\n"
                'Fix: Pass a JSON list of file or folder paths, such as \'["C:/media/a.mp4", "C:/media/b.mov"]\'.')
    return index_text(index(paths, fps or None))


def run_review(spec_json: str, fps: float, context_json: str = "", variants_json: str = "", out_dir: str = "",
               subtitles_json: str = "", beats_json: str = "", backend: Any = None) -> str:
    import time

    from mcp_kdenlive.checks.review import review, review_text
    from mcp_kdenlive.melt_paths import work_dir
    spec = _json(spec_json, "spec_json")
    context = _json(context_json, "context_json", {}) or None
    variants = _json(variants_json, "variants_json", {}) or None
    subs = _json(subtitles_json, "subtitles_json", []) or None
    beats = _json(beats_json, "beats_json", []) or None
    folder = out_dir or work_dir() / "review" / time.strftime("%Y%m%d_%H%M%S")
    return review_text(review(spec, fps, folder, context, variants, backend, subs, beats))


def run_capabilities(backend: Any = None) -> str:
    from mcp_kdenlive.checks.capabilities import capabilities
    return capabilities(backend).text()


def _connected_backend(get_client) -> Any:
    """The live backend when Kdenlive answers, else None (the checks then work without it)."""
    try:
        backend = backend_for(get_client())
        backend.snapshot()
        return backend
    except Exception:  # noqa: BLE001 - not connected
        return None


def _project_size(client) -> tuple[int, int] | None:
    try:
        w, h = int(client.get_project_resolution_width()), int(client.get_project_resolution_height())
        return (w, h) if w > 0 and h > 0 else None
    except Exception:  # noqa: BLE001 - no project open: the spec's or the default size
        return None


# -- registration ----------------------------------------------------------------------------

def register(mcp, helpers):

    def client(ctx: Context):
        return helpers.get_resolve(ctx)._dbus

    @mcp.tool()
    def apply_edit(ctx: Context, spec_json: str, dry_run: bool = False, context_json: str = "") -> str:
        """Make the Kdenlive timeline match an edit spec (JSON text) as one unit that undo_last_apply undoes, running only the difference.
        Use it after validate_edit, first with dry_run=true to read which clips would be deleted.
        Example: apply_edit(spec_json='{"tracks":[{"id":"V1","kind":"video"}],"clips":[{"id":"a","source":"C:/m/a.mp4","track":"V1","start":0,"duration":"2s"}]}', dry_run=true)."""
        try:
            return run_apply_edit(backend_for(client(ctx)), spec_json, helpers.get_fps(ctx), dry_run, context_json)
        except Exception as e:  # noqa: BLE001 - tools return text
            return f"ERROR: {e}"

    @mcp.tool()
    def describe_timeline(ctx: Context) -> str:
        """Return the current timeline as an edit spec in JSON, with hand-made clips marked managed false.
        Use it before you write a spec for a project that already has clips, and edit its output.
        Example: describe_timeline()."""
        try:
            return run_describe_timeline(backend_for(client(ctx)))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def validate_edit(ctx: Context, spec_json: str, context_json: str = "") -> str:
        """Check an edit spec (JSON text) without touching the timeline and list each problem with a fix line.
        Use it after every change to the spec, before apply_edit.
        Example: validate_edit(spec_json='{"clips":[...]}', context_json='{"bpm":120,"beat_offset":"0s"}')."""
        try:
            return run_validate_edit(spec_json, helpers.get_fps(ctx), context_json)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def check_motion(ctx: Context, spec_json: str, assertions_json: str, context_json: str = "") -> str:
        """Evaluate motion assertions (appearsBy, holdsFor, onBeat, staysInFrame and others) against an edit spec.
        Use it after you write animate blocks, because you cannot watch the result.
        Example: check_motion(spec_json='{...}', assertions_json='[{"kind":"appearsBy","clip":"title","by":"1.5s"}]')."""
        try:
            return run_check_motion(spec_json, assertions_json, helpers.get_fps(ctx), context_json)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def analyze_audio(ctx: Context, path: str, levels: bool = True) -> str:
        """Measure tempo, bars, downbeat and the local beat grid of a sound file, and its loudness problems.
        Use it before you place clips on beats; pass the printed context as context_json to the other tools.
        Example: analyze_audio(path='C:/media/song.wav')."""
        try:
            return run_analyze_audio(path, helpers.get_fps(ctx), levels)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def convert_shader(ctx: Context, source: str, name: str, out_dir: str = "", compile_check: bool = False) -> str:
        """Convert Shadertoy GLSL to a hook file and a Kdenlive effect for the placebo.shader filter.
        Use it for a fragment shader effect; set compile_check=true to compile it with melt.
        Example: convert_shader(source='void mainImage(out vec4 c, in vec2 p){c=vec4(1.0);}', name='white', out_dir='P:/shaders')."""
        try:
            return run_convert_shader(source, name, out_dir, compile_check)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def preview_edit(ctx: Context, spec_json: str, context_json: str = "", out_dir: str = "", scale: float = 0.5,
                     beats_json: str = "", subtitles_json: str = "", at_json: str = "") -> str:
        """Render an edit spec through melt, without changing Kdenlive, to a half-size video with a contact sheet and a cut sheet (and a beat sheet with beats_json).
        Use it between the dry run and apply_edit to watch the whole edit; it is an estimate and missing sources show as labelled cards. The contact sheet shows evenly spaced frames plus the frame where each entrance lands; at_json (e.g. '["beat:4", "beat:5", 120]') shows exactly those frames or positions instead.
        Example: preview_edit(spec_json='{"tracks":[{"id":"V1","kind":"video"}],"clips":[{"id":"a","source":"C:/m/a.mp4","track":"V1","start":0,"duration":"2s"}]}')."""
        try:
            return run_preview_edit(spec_json, helpers.get_fps(ctx), context_json, out_dir, scale, beats_json,
                                    subtitles_json, _project_size(client(ctx)), at_json)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def preview_frame(ctx: Context, spec_json: str, frame: int, context_json: str = "", out_dir: str = "",
                      subtitles_json: str = "") -> str:
        """Render one frame of an edit spec through melt, without changing Kdenlive, and return the PNG path.
        Use it to look at one moment (a cut, a landed title) in about half a second.
        Example: preview_frame(spec_json='{"tracks":[{"id":"V1","kind":"video"}],"clips":[{"id":"a","source":"C:/m/a.mp4","track":"V1","start":0,"duration":"2s"}]}', frame=25)."""
        try:
            return run_preview_frame(spec_json, frame, helpers.get_fps(ctx), context_json, out_dir, subtitles_json,
                                     _project_size(client(ctx)))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def fit_text(ctx: Context, text: str, family: str, max_width_px: float, max_height_px: float = 0,
                 weight: int = 400) -> str:
        """Find the largest font size in pixels at which the text fits a box, measured with the installed font.
        Use it before you write a title, instead of guessing a size.
        Example: fit_text(text='Sample Name', family='Arial', max_width_px=1200)."""
        try:
            return run_fit_text(text, family, max_width_px, max_height_px, weight)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def contact_sheet(ctx: Context, path: str, frames_json: str = "", count: int = 12, columns: int = 4,
                      out_dir: str = "") -> str:
        """Write one PNG of frames from a rendered file, each labelled with frame number and timecode, to look at.
        Without frames_json the frames are evenly spaced; returns the PNG path and a one-line summary.
        Example: contact_sheet(path='P:/out/film.mp4', frames_json='[0, 100, 250]')."""
        try:
            return run_contact_sheet(path, frames_json, count, columns, out_dir)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def check_render(ctx: Context, path: str, expect_json: str = "", spec_json: str = "") -> str:
        """Measure a rendered file (size, fps, duration, black and frozen stretches, loudness) against expectations.
        Use it after every render; pass spec_json to compare the frame count and black stretches with the spec.
        Example: check_render(path='P:/out/film.mp4', expect_json='{"width":1920,"height":1080,"fps":25}')."""
        try:
            return run_check_render(path, expect_json, spec_json, helpers.get_fps(ctx))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def preflight(ctx: Context, spec_json: str, context_json: str = "", render_path: str = "", captions_path: str = "",
                  target_lufs: float = -14.0, out_dir: str = "") -> str:
        """Run every check on an edit spec (and its render, when render_path is given) and list errors and warnings, each with a fix line.
        Use it before you hand a film over; the last line is "ready" or "not ready: N errors". It checks text (frame, title-safe, hold, contrast), captions, the spec's "assertions", the mix peak and loudness, and the render's frames, rate, black and frozen stretches.
        Example: preflight(spec_json='{"tracks":[...],"clips":[...],"assertions":[{"kind":"holdsFor","clip":"title","min":"2s"}]}', render_path='P:/out/film.mp4')."""
        try:
            return run_preflight(spec_json, helpers.get_fps(ctx), context_json, render_path, captions_path,
                                 target_lufs, out_dir, _connected_backend(lambda: client(ctx)))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def review_edit(ctx: Context, spec_json: str, context_json: str = "", variants_json: str = "", out_dir: str = "",
                    subtitles_json: str = "", beats_json: str = "") -> str:
        """Review an edit spec and its variants in one call: validate, dry run, preview frames at the key moments, preflight and the phone sheet, with one list of problems.
        Use it before apply_edit instead of the five separate calls; it changes nothing in Kdenlive, and variants_json names a target size per variant (e.g. '{"tall": [1080, 1920]}') or a spec of its own.
        Example: review_edit(spec_json='{"tracks":[{"id":"V1","kind":"video"}],"clips":[{"id":"a","source":"C:/m/a.mp4","track":"V1","start":0,"duration":"2s"}]}', variants_json='{"tall": [1080, 1920]}')."""
        try:
            return run_review(spec_json, helpers.get_fps(ctx), context_json, variants_json, out_dir, subtitles_json,
                              beats_json, _connected_backend(lambda: client(ctx)))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def index_sources(ctx: Context, paths_json: str, fps: float = 0) -> str:
        """Index media files: streams, length in frames, the shots (cuts found by decoding) and one contact sheet per file with each shot's first frame and timecode; cached per file.
        Use it before you write an edit spec from footage: "in": "shot:3" in a clip starts it on the first frame of shot 3 (shots count from 0). fps 0 takes the project's rate when Kdenlive is open, else each file's own.
        Example: index_sources(paths_json='["C:/media/interview.mp4", "C:/media/broll"]')."""
        try:
            rate = fps
            if not rate:
                try:
                    rate = helpers.get_fps(ctx)
                except Exception:  # noqa: BLE001 - no Kdenlive: each file's own rate
                    rate = 0
            return run_index_sources(paths_json, rate or None)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def capabilities(ctx: Context) -> str:
        """List what this machine and this Kdenlive can do: MLT version, effects, shaders, fonts, wipe lumas, and client methods that are missing with what each gap disables.
        Use it first in a session, before you plan an edit; it works when Kdenlive is not running.
        Example: capabilities()."""
        try:
            return run_capabilities(_connected_backend(lambda: client(ctx)))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"
