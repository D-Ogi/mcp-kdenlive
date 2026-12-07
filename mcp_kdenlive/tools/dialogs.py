"""Dialog tools: see and answer modal Kdenlive dialogs that block D-Bus calls."""

from __future__ import annotations

from mcp.server.fastmcp import Context

NEWLINE = chr(10)


def register(mcp, helpers):

    @mcp.tool()
    def list_dialogs(ctx: Context) -> str:
        """List modal dialogs open in Kdenlive (title, text, buttons). Presses nothing.

        Use when a call hangs or times out: a modal dialog blocks all D-Bus calls.
        Known dialogs are answered automatically while a call runs (File Recovery -> No,
        Project Already Opened -> Cancel); unknown ones stay open and show up here.
        Never pressed automatically: Reset Configuration, Open Anyway, Discard, Delete, Save,
        Overwrite, Replace (anything that writes or overwrites a file or loses data).
        """
        try:
            from kdenlive_api.dialogs import list_dialogs as _list
            found = _list()
            if not found:
                return "No modal dialog open."
            return NEWLINE.join(f"- {d['title']}: {d['text']} [buttons: {', '.join(d['buttons'])}]" for d in found)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def dismiss_dialogs(ctx: Context) -> str:
        """Answer known modal dialogs now with their safe button (File Recovery -> No,
        Project Already Opened -> Cancel). Unknown dialogs are left open and reported.
        Never presses Reset Configuration, Open Anyway, Discard, Delete, Save, Overwrite or Replace."""
        try:
            from kdenlive_api.dialogs import dismiss_known
            found = dismiss_known()
            if not found:
                return "No modal dialog open."
            return NEWLINE.join(
                f"- {d['title']}: " + (f"pressed {d['pressed']}" if d.get("pressed") else
                                      f"NOT handled (unknown dialog): {d['text']} [buttons: {', '.join(d['buttons'])}]")
                for d in found)
        except Exception as e:
            return f"ERROR: {e}"
