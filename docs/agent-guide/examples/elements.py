"""The 54 elements of the element coverage table, in its order and groups.

An element with an example file ``NN_<name>.py`` in this folder is covered; one without is missing
(the feature does not exist here, or the element is out of scope).
"""

from __future__ import annotations

GROUPS = {
    1: "Structure and time", 7: "Media", 15: "Motion", 22: "Text", 28: "Overlays", 33: "Transitions",
    37: "Generated graphics, data, 3D", 44: "Sound", 48: "Review", 53: "Render",
}

ELEMENTS = {
    1: "Clip with data-start and data-duration",
    2: "Lanes and drawing order (z-index)",
    3: "Sub-composition mounted in a scene",
    4: "Typed variables with values per use",
    5: "Relative start (intro + 0.5)",
    6: "Source trim (data-media-start)",
    7: "`<video>`, `<img>`, `<audio>`",
    8: "Constant speed",
    9: "Speed change over time",
    10: "Volume and fades at the edges",
    11: "Volume envelope",
    12: "Linked picture and sound",
    13: "Grading, grain, blur, vignette on footage",
    14: "Cutting a person out of the background",
    15: "Property tween with easing",
    16: "Punch-in, pan, Ken Burns",
    17: "Reveal through clip-path or a mask",
    18: "Stagger and overlapping motion",
    19: "Springs",
    20: "Motion blur",
    21: "Beat grid",
    22: "Title entrance word by word and letter by letter",
    23: "Word-by-word captions with a highlight",
    24: "Caption styles",
    25: "Fitting text to a width",
    26: "Text behind a person",
    27: "Typing character by character",
    28: "Lower third, card",
    29: "Picture in picture, split frame",
    30: "Glass card with a blurred background",
    31: "Social cards",
    32: "Counter rising to a value",
    33: "Cut, dissolve, wipe, push, slide",
    34: "Shader transitions",
    35: "Dip before a cut, blur swap, colour flood",
    36: "Fly-through an object, container morph",
    37: "Shader background",
    38: "Grain, light leak, sheen",
    39: "Charts",
    40: "Maps",
    41: "3D scene and glTF models",
    42: "Lottie and shape animation",
    43: "Code animations, HTML screens on 3D models, liquid glass",
    44: "Music and effects on event frames",
    45: "Levels and target loudness",
    46: "Beat detection",
    47: "Transcription with word timings",
    48: "Frame grabs and contact sheet",
    49: "Clip list with times",
    50: "Layout check and errors with a fix hint",
    51: "Motion assertions",
    52: "Keyframe sheet and motion paths",
    53: "Output formats, alpha included",
    54: "Variants through variables",
}

__all__ = ["ELEMENTS", "GROUPS"]
