"""MCP tools: add_title, edit_title, import_srt_as_titles."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from mcp.server.fastmcp import Context


# ── XML attribute key mapping (style dict key → XML attribute name) ──────

_STYLE_TO_XML_ATTR = {
    "font": "font",
    "font_size": "font-pixel-size",
    "font_weight": "font-weight",
    "color": "font-color",
    "alignment": "alignment",
    "font_italic": "font-italic",
    "font_underline": "font-underline",
    "font_outline": "font-outline",
    "font_outline_color": "font-outline-color",
    "letter_spacing": "letter-spacing",
    "line_spacing": "line-spacing",
    "shadow": "shadow",
}


def _parse_srt(path: str, fps: float) -> list[tuple[int, int, str]]:
    """Parse an SRT file into a list of (start_frame, end_frame, text).

    SRT timecode format: HH:MM:SS,mmm --> HH:MM:SS,mmm
    """
    def tc_to_frames(tc: str) -> int:
        h, m, rest = tc.strip().split(":")
        s, ms = rest.split(",")
        total_seconds = int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0
        return round(total_seconds * fps)

    with open(path, "r", encoding="utf-8-sig") as f:
        content = f.read()

    entries = []
    # Split on blank lines to get blocks
    blocks = re.split(r"\n\s*\n", content.strip())
    for block in blocks:
        lines = block.strip().splitlines()
        if len(lines) < 3:
            continue
        # Line 0: index (ignored)
        # Line 1: timecodes
        tc_match = re.match(
            r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})",
            lines[1],
        )
        if not tc_match:
            continue
        start = tc_to_frames(tc_match.group(1))
        end = tc_to_frames(tc_match.group(2))
        text = "\n".join(lines[2:])
        entries.append((start, end, text))

    return entries


def _hex_to_rgba(hex_color: str) -> str:
    """Convert hex color to Kdenlive RGBA format (r,g,b,a).

    Accepts: #rgb, #rrggbb, #aarrggbb, or already comma-separated.
    """
    if "," in hex_color:
        return hex_color  # already in r,g,b,a format
    h = hex_color.lstrip("#")
    if len(h) == 3:
        r, g, b = int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16)
        return f"{r},{g},{b},255"
    elif len(h) == 6:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"{r},{g},{b},255"
    elif len(h) == 8:
        # #aarrggbb format
        a = int(h[0:2], 16)
        r, g, b = int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
        return f"{r},{g},{b},{a}"
    return "255,255,255,255"


def _build_title_xml(w: int, h: int, x: int, y: int, text: str, style: dict) -> str:
    """Build kdenlivetitle XML string with conditional attributes."""
    # Convert colors from hex to Kdenlive RGBA format
    color_rgba = _hex_to_rgba(style["color"])

    # Always-present attributes
    attrs = [
        f'font="{style["font"]}"',
        f'font-pixel-size="{style["font_size"]}"',
        f'font-weight="{style["font_weight"]}"',
        f'font-color="{color_rgba}"',
        f'alignment="{style["alignment"]}"',
    ]

    # Optional attributes — only include when non-default
    if style.get("font_italic", "0") != "0":
        attrs.append(f'font-italic="{style["font_italic"]}"')
    if style.get("font_underline", "0") != "0":
        attrs.append(f'font-underline="{style["font_underline"]}"')
    if float(style.get("font_outline", "0")) > 0:
        outline_rgba = _hex_to_rgba(style.get("font_outline_color", "#000000"))
        attrs.append(f'font-outline="{style["font_outline"]}"')
        attrs.append(f'font-outline-color="{outline_rgba}"')
    if style.get("letter_spacing", "0") != "0":
        attrs.append(f'letter-spacing="{style["letter_spacing"]}"')
    if style.get("line_spacing", "0") != "0":
        attrs.append(f'line-spacing="{style["line_spacing"]}"')
    if style.get("shadow", ""):
        attrs.append(f'shadow="{style["shadow"]}"')

    safe_text = html.escape(text)
    attr_str = " ".join(attrs)

    # Single-line XML — dbus-send on Windows truncates multi-line strings
    # Includes <position> with <transform>, viewports, and <background> for full compatibility
    xml = (
        f'<kdenlivetitle width="{w}" height="{h}" LC_NUMERIC="C">'
        f'<item type="QGraphicsTextItem" z-index="0">'
        f'<position x="{x}" y="{y}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform>'
        f'</position>'
        f'<content {attr_str}>{safe_text}</content>'
        f'</item>'
    )

    # Background rect (optional)
    bg_color = style.get("bg_color", "")
    if bg_color:
        bg_rgba = _hex_to_rgba(bg_color)
        bg_x, bg_y, bg_w, bg_h = _compute_bg_rect(w, h, y, style)
        xml += (
            f'<item type="QGraphicsRectItem" z-index="-1">'
            f'<position x="{bg_x}" y="{bg_y}">'
            f'<transform>1,0,0,0,1,0,0,0,1</transform>'
            f'</position>'
            f'<content rect="0,0,{bg_w},{bg_h}" '
            f'brushcolor="{bg_rgba}" pencolor="0,0,0,0" penwidth="0"/>'
            f'</item>'
        )

    xml += (
        f'<startviewport rect="0,0,{w},{h}"/>'
        f'<endviewport rect="0,0,{w},{h}"/>'
        f'<background color="0,0,0,0"/>'
        f'</kdenlivetitle>'
    )
    return xml


def _compute_bg_rect(
    w: int, h: int, text_y: int, style: dict
) -> tuple[int, int, int, int]:
    """Compute background rect position and size.

    Returns (x, y, width, height) for the bg rect.

    Logic:
    - If explicit bg_rect in style → use it directly (format "x,y,w,h")
    - If position_y == "bottom" → bottom strip covering lower quarter
    - Otherwise → full frame (backwards compatible)
    """
    explicit = style.get("bg_rect", "")
    if explicit:
        parts = [int(v) for v in explicit.split(",")]
        return (parts[0], parts[1], parts[2], parts[3])

    pos_y = style.get("position_y", "center")
    padding = int(style.get("bg_padding", "20"))

    if pos_y == "bottom":
        # Bottom strip: starts at 3/4 height minus padding, extends to bottom
        rect_y = (h * 3) // 4 - padding
        rect_h = h - rect_y
        return (0, rect_y, w, rect_h)

    # Default: full frame
    return (0, 0, w, h)


def _make_rect_item(x: int, y: int, w: int, h: int, color_hex: str, z_index: int) -> str:
    """Generate a QGraphicsRectItem XML fragment."""
    rgba = _hex_to_rgba(color_hex)
    return (
        f'<item type="QGraphicsRectItem" z-index="{z_index}">'
        f'<position x="{x}" y="{y}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform>'
        f'</position>'
        f'<content rect="0,0,{w},{h}" brushcolor="{rgba}" pencolor="0,0,0,0" penwidth="0"/>'
        f'</item>'
    )


def _make_text_item(
    x: int,
    y: int,
    text: str,
    font: str,
    size: int,
    weight: int,
    color_hex: str,
    z_index: int,
    alignment: int = 0,
    letter_spacing: int = 0,
) -> str:
    """Generate a QGraphicsTextItem XML fragment."""
    rgba = _hex_to_rgba(color_hex)
    safe = html.escape(text)
    attrs = [
        f'font="{font}"',
        f'font-pixel-size="{size}"',
        f'font-weight="{weight}"',
        f'font-color="{rgba}"',
        f'alignment="{alignment}"',
    ]
    if letter_spacing:
        attrs.append(f'letter-spacing="{letter_spacing}"')
    return (
        f'<item type="QGraphicsTextItem" z-index="{z_index}">'
        f'<position x="{x}" y="{y}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform>'
        f'</position>'
        f'<content {" ".join(attrs)}>{safe}</content>'
        f'</item>'
    )


# ── CNN overlay color variants ───────────────────────────────────────────

_CNN_VARIANTS = {
    "breaking": {
        "flag_bg": "#CC0000", "flag_fg": "#FFFFFF",
        "accent": "#CC0000",
        "nameplate_bg": "#FFFFFF", "nameplate_fg": "#1A1A1A",
        "title_fg": "#666666",
        "headline_bg": "#1A1A1A", "headline_fg": "#FFFFFF",
        "ticker_bg": "#222222", "ticker_fg": "#FFFFFF",
        "logo_bg": "#CC0000", "logo_fg": "#FFFFFF",
        "location_fg": "#CCCCCC",
    },
    "developing": {
        "flag_bg": "#E07000", "flag_fg": "#FFFFFF",
        "accent": "#E07000",
        "nameplate_bg": "#FFFFFF", "nameplate_fg": "#1A1A1A",
        "title_fg": "#666666",
        "headline_bg": "#1A1A1A", "headline_fg": "#FFFFFF",
        "ticker_bg": "#222222", "ticker_fg": "#FFFFFF",
        "logo_bg": "#E07000", "logo_fg": "#FFFFFF",
        "location_fg": "#CCCCCC",
    },
    "live": {
        "flag_bg": "#008800", "flag_fg": "#FFFFFF",
        "accent": "#008800",
        "nameplate_bg": "#FFFFFF", "nameplate_fg": "#1A1A1A",
        "title_fg": "#666666",
        "headline_bg": "#1A1A1A", "headline_fg": "#FFFFFF",
        "ticker_bg": "#222222", "ticker_fg": "#FFFFFF",
        "logo_bg": "#008800", "logo_fg": "#FFFFFF",
        "location_fg": "#CCCCCC",
    },
    "alert": {
        "flag_bg": "#CC0000", "flag_fg": "#FFFFFF",
        "accent": "#CC0000",
        "nameplate_bg": "#FFFFFF", "nameplate_fg": "#1A1A1A",
        "title_fg": "#666666",
        "headline_bg": "#CC0000", "headline_fg": "#FFFFFF",
        "ticker_bg": "#222222", "ticker_fg": "#FFFFFF",
        "logo_bg": "#CC0000", "logo_fg": "#FFFFFF",
        "location_fg": "#CCCCCC",
    },
    "neutral": {
        "flag_bg": "#003366", "flag_fg": "#FFFFFF",
        "accent": "#003366",
        "nameplate_bg": "#FFFFFF", "nameplate_fg": "#1A1A1A",
        "title_fg": "#666666",
        "headline_bg": "#0A1929", "headline_fg": "#FFFFFF",
        "ticker_bg": "#0A1929", "ticker_fg": "#FFFFFF",
        "logo_bg": "#003366", "logo_fg": "#FFFFFF",
        "location_fg": "#CCCCCC",
    },
}


def _build_cnn_overlay_xml(
    w: int, h: int, params: dict, colors: dict
) -> str:
    """Build kdenlivetitle XML for a multi-element CNN-style overlay."""
    items: list[str] = []
    font = params["font"]

    # Proportional font sizes
    sz_flag = max(int(h * 0.030), 16)       # ~32 @ 1080
    sz_name = max(int(h * 0.033), 18)       # ~36 @ 1080
    sz_title = max(int(h * 0.023), 14)      # ~25 @ 1080
    sz_headline = max(int(h * 0.030), 16)   # ~32 @ 1080
    sz_ticker = max(int(h * 0.022), 14)     # ~24 @ 1080
    sz_logo = max(int(h * 0.019), 12)       # ~20 @ 1080
    sz_location = max(int(h * 0.019), 12)   # ~20 @ 1080

    # Responsive positions (fractions of w/h)
    left_margin = int(w * 0.042)        # ~80 @ 1920
    accent_w = int(w * 0.004)           # ~8 @ 1920

    # --- Flag ("BREAKING NEWS") ---
    flag_y = int(h * 0.667)             # ~720 @ 1080
    flag_h = int(h * 0.042)            # ~45 @ 1080
    flag_w = int(w * 0.200)            # ~384 @ 1920
    if params["show_flag"]:
        items.append(_make_rect_item(left_margin, flag_y, flag_w, flag_h, colors["flag_bg"], -10))
        items.append(_make_text_item(
            left_margin + int(w * 0.010), flag_y + int(h * 0.005),
            params["flag_text"], font, sz_flag, 700, colors["flag_fg"], 1,
            letter_spacing=int(w * 0.002),
        ))

    # --- Nameplate (white bg, name + title) ---
    np_y = flag_y + flag_h              # directly below flag
    np_h = int(h * 0.074)              # ~80 @ 1080
    np_w = int(w * 0.300)              # ~576 @ 1920
    if params["show_nameplate"]:
        # White background
        items.append(_make_rect_item(left_margin, np_y, np_w, np_h, colors["nameplate_bg"], -9))
        # Red accent bar
        items.append(_make_rect_item(left_margin, np_y, accent_w, np_h, colors["accent"], -8))
        # Person name
        items.append(_make_text_item(
            left_margin + accent_w + int(w * 0.010), np_y + int(h * 0.006),
            params["person_name"], font, sz_name, 700, colors["nameplate_fg"], 2,
        ))
        # Person title
        items.append(_make_text_item(
            left_margin + accent_w + int(w * 0.010), np_y + int(h * 0.037),
            params["person_title"], font, sz_title, 400, colors["title_fg"], 3,
        ))

    # --- Headline (dark bg) ---
    hl_y = np_y + np_h                  # below nameplate
    hl_h = int(h * 0.056)              # ~60 @ 1080
    hl_w = int(w * 0.470)              # ~900 @ 1920
    if params["show_headline"]:
        items.append(_make_rect_item(left_margin, hl_y, hl_w, hl_h, colors["headline_bg"], -7))
        items.append(_make_text_item(
            left_margin + int(w * 0.010), hl_y + int(h * 0.010),
            params["headline"], font, sz_headline, 400, colors["headline_fg"], 4,
        ))

    # --- Ticker (full-width bottom strip) ---
    tk_h = int(h * 0.046)              # ~50 @ 1080
    tk_y = h - tk_h                     # bottom-aligned
    if params["show_ticker"]:
        items.append(_make_rect_item(0, tk_y, w, tk_h, colors["ticker_bg"], -6))
        items.append(_make_text_item(
            int(w * 0.020), tk_y + int(h * 0.010),
            params["ticker_text"], font, sz_ticker, 400, colors["ticker_fg"], 5,
        ))

    # --- Logo bug (top-right) ---
    logo_w = int(w * 0.080)            # ~154 @ 1920
    logo_h = int(h * 0.042)            # ~45 @ 1080
    logo_x = w - logo_w - int(w * 0.020)
    logo_y = int(h * 0.028)            # ~30 @ 1080
    if params["show_logo"]:
        items.append(_make_rect_item(logo_x, logo_y, logo_w, logo_h, colors["logo_bg"], -5))
        items.append(_make_text_item(
            logo_x + int(w * 0.008), logo_y + int(h * 0.008),
            params["logo_text"], font, sz_logo, 700, colors["logo_fg"], 6,
            alignment=1,
        ))

    # --- Location tag (below nameplate, small) ---
    if params["show_location"] and params.get("location"):
        loc_y = hl_y + hl_h + int(h * 0.005) if params["show_headline"] else np_y + np_h + int(h * 0.005)
        items.append(_make_text_item(
            left_margin + accent_w + int(w * 0.010), loc_y,
            params["location"], font, sz_location, 400, colors["location_fg"], 7,
        ))

    # --- Timestamp (top-left of nameplate area, small) ---
    if params.get("timestamp"):
        ts_y = flag_y - int(h * 0.025) if params["show_flag"] else np_y - int(h * 0.025)
        items.append(_make_text_item(
            left_margin, ts_y,
            params["timestamp"], font, sz_location, 400, colors["location_fg"], 8,
        ))

    # Assemble full XML
    xml = f'<kdenlivetitle width="{w}" height="{h}" LC_NUMERIC="C">'
    xml += "".join(items)
    xml += f'<startviewport rect="0,0,{w},{h}"/>'
    xml += f'<endviewport rect="0,0,{w},{h}"/>'
    xml += '<background color="0,0,0,0"/>'
    xml += '</kdenlivetitle>'
    return xml


def register(mcp, helpers):
    @mcp.tool()
    def add_title(
        ctx: Context,
        text: str,
        track_id: int,
        position: int,
        duration: int,
        style: dict | None = None,
    ) -> str:
        """Create a title card and place it on the timeline.

        Generates a kdenlivetitle clip (text overlay), adds it to the
        media pool, and inserts it on the specified track.

        Args:
            text: Title text (supports newlines via \\n).
            track_id: Target video track ID.
            position: Start position in frames.
            duration: Duration in frames.
            style: Optional dict with keys:
                font          — font family (default "Sans Serif")
                font_size     — pixel size (default "80")
                font_weight   — CSS weight (default "700")
                color         — text color hex (default "#ffffff")
                alignment     — 0=left, 1=center, 2=right (default "1")
                position_y    — "top", "center", or "bottom" (default "center")
                font_italic   — "0" or "1"
                font_underline — "0" or "1"
                font_outline  — outline width in pixels, e.g. "3" (default "0")
                font_outline_color — outline color hex (default "#000000")
                letter_spacing — extra spacing in pixels (default "0")
                line_spacing  — extra line spacing in pixels (default "0")
                shadow        — "r;g;b;a;xoff;yoff;blur" e.g. "0;0;0;255;2;2;3"
                bg_color      — background color hex, supports alpha "#aarrggbb"
                bg_rect       — explicit bg rect "x,y,w,h" (overrides auto)
                bg_padding    — padding for auto bg rect in pixels (default "20")

        Lower-third example:
            style={"position_y": "bottom", "bg_color": "#80000000",
                   "font_size": "48", "alignment": "0",
                   "font_outline": "2", "font_outline_color": "#000000"}
        """
        try:
            resolve = helpers.get_resolve(ctx)
            project = helpers.get_project(ctx)
            pool = helpers.get_media_pool(ctx)
            tl = helpers.get_timeline(ctx)
            fps = helpers.get_fps(ctx)
            dbus = resolve._dbus

            # Project resolution
            w = int(dbus.get_project_resolution_width())
            h = int(dbus.get_project_resolution_height())

            # Style defaults
            s = {
                "font": "Sans Serif",
                "font_size": "80",
                "font_weight": "700",
                "color": "#ffffff",
                "bg_color": "",
                "alignment": "1",
                "position_y": "center",
                "font_italic": "0",
                "font_underline": "0",
                "font_outline": "0",
                "font_outline_color": "#000000",
                "letter_spacing": "0",
                "line_spacing": "0",
                "shadow": "",
                "bg_rect": "",
                "bg_padding": "20",
            }
            if style:
                s.update({k: str(v) for k, v in style.items()})

            # Vertical position
            y_map = {
                "top": h // 6,
                "center": h // 2 - 40,
                "bottom": h * 3 // 4,
            }
            y = y_map.get(s["position_y"], y_map["center"])
            x = 0  # alignment handles horizontal

            title_xml = _build_title_xml(w, h, x, y, text, s)

            # Create title clip in bin
            clip_name = text[:30].replace("\n", " ")
            bin_id = dbus.create_title_clip(title_xml, duration, clip_name)
            if not bin_id or bin_id == "-1":
                return "ERROR: Failed to create title clip in bin"

            import time
            time.sleep(0.3)  # D-Bus async settle

            # Insert on timeline
            clip_id = dbus.insert_clip(bin_id, track_id, position)
            if clip_id < 0:
                return f"ERROR: Title created (bin {bin_id}) but insert failed"

            tc_start = helpers.format_tc(position, fps)
            tc_end = helpers.format_tc(position + duration, fps)
            return (
                f"Title '{clip_name}' created.\n"
                f"- Bin ID: {bin_id}\n"
                f"- Timeline clip ID: {clip_id}\n"
                f"- Position: {tc_start} → {tc_end} ({duration} frames)\n"
                f"- Track: {track_id}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def edit_title(
        ctx: Context,
        clip_id: int,
        new_text: str | None = None,
        style: dict | None = None,
    ) -> str:
        """Edit the text and/or style of an existing title clip on the timeline.

        Args:
            clip_id: Timeline clip ID of the title to edit.
            new_text: New text (None to keep current text).
            style: Dict of style keys to update (same keys as add_title).
        """
        if new_text is None and not style:
            return "ERROR: Provide new_text and/or style to update."
        try:
            resolve = helpers.get_resolve(ctx)
            dbus = resolve._dbus

            # Get bin_id from timeline clip info
            info = dbus.get_timeline_clip_info(clip_id)
            if not info:
                return f"ERROR: Clip {clip_id} not found on timeline."
            bin_id = str(info.get("binId", info.get("bin_id", "")))
            if not bin_id:
                return f"ERROR: Could not determine bin ID for clip {clip_id}."

            # Get current XML
            current_xml = dbus.get_title_xml(bin_id)
            if not current_xml:
                return f"ERROR: Clip {bin_id} has no title XML (not a title clip?)."

            # Parse XML
            root = ET.fromstring(current_xml)
            content_el = root.find(".//content")
            if content_el is None:
                return "ERROR: No <content> element found in title XML."

            # Update text
            if new_text is not None:
                content_el.set("text", html.escape(new_text))

            # Update style attributes
            if style:
                for key, value in style.items():
                    xml_attr = _STYLE_TO_XML_ATTR.get(key)
                    if xml_attr:
                        content_el.set(xml_attr, str(value))

            # Serialize back
            updated_xml = ET.tostring(root, encoding="unicode")

            # Apply
            ok = dbus.set_title_xml(bin_id, updated_xml)
            if not ok:
                return f"ERROR: set_title_xml failed for bin {bin_id}."

            parts = [f"Title clip {clip_id} (bin {bin_id}) updated."]
            if new_text is not None:
                parts.append(f"- Text: \"{new_text[:50]}\"")
            if style:
                parts.append(f"- Style keys: {', '.join(style.keys())}")
            return "\n".join(parts)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def import_srt_as_titles(
        ctx: Context,
        srt_path: str,
        track_id: int,
        style: dict | None = None,
        offset_frames: int = 0,
    ) -> str:
        """Import an SRT subtitle file as title clips on the timeline.

        Each SRT entry becomes a separate title clip. Useful for
        speech-to-text (Whisper) output or manual subtitle files.

        Args:
            srt_path: Absolute path to .srt file.
            track_id: Video track to place titles on.
            style: Style dict applied to all titles (same keys as add_title).
            offset_frames: Shift all timecodes by this many frames.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            project = helpers.get_project(ctx)
            fps = helpers.get_fps(ctx)
            dbus = resolve._dbus

            entries = _parse_srt(srt_path, fps)
            if not entries:
                return "ERROR: No subtitle entries found in SRT file."

            # Project resolution
            w = int(dbus.get_project_resolution_width())
            h = int(dbus.get_project_resolution_height())

            # Style defaults (subtitle-friendly: bottom position, semi-transparent bg)
            s = {
                "font": "Sans Serif",
                "font_size": "48",
                "font_weight": "400",
                "color": "#ffffff",
                "bg_color": "",
                "alignment": "1",
                "position_y": "bottom",
                "font_italic": "0",
                "font_underline": "0",
                "font_outline": "2",
                "font_outline_color": "#000000",
                "letter_spacing": "0",
                "line_spacing": "0",
                "shadow": "",
                "bg_rect": "",
                "bg_padding": "20",
            }
            if style:
                s.update({k: str(v) for k, v in style.items()})

            y_map = {
                "top": h // 6,
                "center": h // 2 - 40,
                "bottom": h * 3 // 4,
            }
            y = y_map.get(s["position_y"], y_map["center"])

            import time

            created = 0
            errors = 0
            for start, end, text in entries:
                start += offset_frames
                end += offset_frames
                duration = max(end - start, 1)

                title_xml = _build_title_xml(w, h, 0, y, text, s)
                clip_name = text[:30].replace("\n", " ")
                bin_id = dbus.create_title_clip(title_xml, duration, clip_name)
                if not bin_id or bin_id == "-1":
                    errors += 1
                    continue

                time.sleep(0.15)  # D-Bus settle

                cid = dbus.insert_clip(bin_id, track_id, start)
                if cid < 0:
                    errors += 1
                    continue
                created += 1

            lines = [f"Imported {created}/{len(entries)} subtitle entries."]
            if errors:
                lines.append(f"- {errors} entries failed.")
            lines.append(f"- Track: {track_id}")
            lines.append(f"- Offset: {offset_frames} frames")
            return "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_cnn_overlay(
        ctx: Context,
        track_id: int,
        position: int,
        duration: int,
        person_name: str = "JOHN DOE",
        person_title: str = "Senior Correspondent",
        headline: str = "Breaking news headline goes here",
        ticker_text: str = "BREAKING NEWS | Latest updates from around the world",
        flag_text: str = "BREAKING NEWS",
        logo_text: str = "NEWS",
        location: str = "",
        timestamp: str = "",
        variant: str = "breaking",
        show_flag: bool = True,
        show_nameplate: bool = True,
        show_headline: bool = True,
        show_ticker: bool = True,
        show_logo: bool = True,
        show_location: bool = False,
        font: str = "Bahnschrift",
        accent_color: str = "",
    ) -> str:
        """Create a CNN-style news overlay as a title clip.

        Generates a multi-element kdenlivetitle clip with flag banner,
        nameplate (name + title), headline bar, bottom ticker, and logo
        bug. Each element can be toggled on/off independently.

        Args:
            track_id: Target video track ID.
            position: Start position in frames.
            duration: Duration in frames.
            person_name: Name shown on nameplate (uppercase recommended).
            person_title: Role/title below the name.
            headline: Main headline text in the dark bar.
            ticker_text: Text in the bottom ticker strip.
            flag_text: Text in the top flag banner (e.g. "BREAKING NEWS").
            logo_text: Text in the top-right logo bug.
            location: Location tag below headline (shown if show_location=True).
            timestamp: Small timestamp text above the flag.
            variant: Color scheme — "breaking", "developing", "live",
                     "alert", or "neutral".
            show_flag: Show the flag banner (default True).
            show_nameplate: Show name + title plate (default True).
            show_headline: Show headline bar (default True).
            show_ticker: Show bottom ticker (default True).
            show_logo: Show top-right logo bug (default True).
            show_location: Show location tag (default False).
            font: Font family (default "Bahnschrift").
            accent_color: Override accent/flag color (hex, e.g. "#CC0000").
        """
        try:
            resolve = helpers.get_resolve(ctx)
            fps = helpers.get_fps(ctx)
            dbus = resolve._dbus

            w = int(dbus.get_project_resolution_width())
            h = int(dbus.get_project_resolution_height())

            colors = dict(_CNN_VARIANTS.get(variant, _CNN_VARIANTS["breaking"]))
            if accent_color:
                colors["accent"] = accent_color
                colors["flag_bg"] = accent_color
                colors["logo_bg"] = accent_color

            params = {
                "font": font,
                "person_name": person_name,
                "person_title": person_title,
                "headline": headline,
                "ticker_text": ticker_text,
                "flag_text": flag_text,
                "logo_text": logo_text,
                "location": location,
                "timestamp": timestamp,
                "show_flag": show_flag,
                "show_nameplate": show_nameplate,
                "show_headline": show_headline,
                "show_ticker": show_ticker,
                "show_logo": show_logo,
                "show_location": show_location,
            }

            title_xml = _build_cnn_overlay_xml(w, h, params, colors)

            clip_name = f"CNN {variant}: {person_name[:20]}"
            bin_id = dbus.create_title_clip(title_xml, duration, clip_name)
            if not bin_id or bin_id == "-1":
                return "ERROR: Failed to create CNN overlay clip in bin"

            import time
            time.sleep(0.3)

            clip_id = dbus.insert_clip(bin_id, track_id, position)
            if clip_id < 0:
                return f"ERROR: CNN overlay created (bin {bin_id}) but insert failed"

            tc_start = helpers.format_tc(position, fps)
            tc_end = helpers.format_tc(position + duration, fps)
            elements = []
            if show_flag:
                elements.append("flag")
            if show_nameplate:
                elements.append("nameplate")
            if show_headline:
                elements.append("headline")
            if show_ticker:
                elements.append("ticker")
            if show_logo:
                elements.append("logo")
            if show_location:
                elements.append("location")
            return (
                f"CNN overlay '{clip_name}' created.\n"
                f"- Bin ID: {bin_id}\n"
                f"- Timeline clip ID: {clip_id}\n"
                f"- Position: {tc_start} → {tc_end} ({duration} frames)\n"
                f"- Track: {track_id}\n"
                f"- Variant: {variant}\n"
                f"- Elements: {', '.join(elements)}"
            )
        except Exception as e:
            return f"ERROR: {e}"
