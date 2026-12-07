# GLSL transitions: what MLT needs before an adapter can work

A GLSL transition (the gl-transitions convention) is a function of two pictures and a
progress value:

```glsl
vec4 transition(vec2 uv) {
    return mix(getFromColor(uv), getToColor(uv), progress);
}
```

The `placebo.shader` filter cannot run this, because it is a filter: it has one input
texture (`HOOKED`, bound by `//!BIND HOOKED`). The texture is set up in
`filter_placebo_shader.c` as the single plane of `pl_src`, and the shader is applied with
one `pl_render_image(renderer, &pl_src, &pl_dst, &params)` call. There is no second
picture to bind and no transition-level `progress`.

## What a `placebo.transition` (or similar) MLT transition must provide

1. **Two textures in one hook.** The A clip (outgoing) and the B clip (incoming) bound
   under fixed names, for example `HOOKED` for A and a second named texture for B, so the
   adapter can define
   `vec4 getFromColor(vec2 uv) { return HOOKED_tex(vec2(uv.x, 1.0 - uv.y)); }` and
   `vec4 getToColor(vec2 uv) { return <B>_tex(vec2(uv.x, 1.0 - uv.y)); }`.
   libplacebo hooks can bind extra textures with `//!BIND <name>`, but only textures the
   renderer knows. The transition must therefore pass B as a texture libplacebo can bind
   under a stable name (for example through `pl_hook` custom textures or a
   `pl_shader_custom` call instead of `pl_render_image`).
2. **`progress` per frame.** A float from 0 at the first frame of the transition to 1 at
   the last, computed by the transition from its own position and length (as MLT's
   `mlt_transition_get_progress` does), and written into a `//!PARAM progress` dynamic
   param before each render, the same way `apply_shader_params` writes `shader_param.*`.
   The value must depend only on the frame position, so renders are repeatable.
3. **The same `shader_param.<name>` mechanism** for user parameters, with MLT animation
   strings, so transition parameters get keyframes and UI controls exactly like the
   filter.
4. **The same alpha contract as the filter, stated in the module docs.** Today libplacebo
   premultiplies the input and un-premultiplies the output. The adapter needs to know
   whether both inputs are premultiplied the same way, to un-premultiply them before
   `getFromColor`/`getToColor` and premultiply the result.
5. **Matching sizes.** A and B at the profile size (or a documented scaling rule), and
   `ratio` (output aspect) available, which some gl-transitions read.
6. **A Kdenlive descriptor path.** The loader in `effectsrepository.cpp` registers only
   effects (`ae_*.json` -> `placebo.shader`). Transitions need their own loader entry
   (for example `gen_transition_*.json` -> the new MLT transition id) so a converted
   transition appears in Kdenlive's transition list with its controls.

## Naming

- MLT service: `placebo.transition` (mirrors `placebo.shader`).
- Properties: `shader_path` / `shader_text` as in the filter; `shader_param.<name>` for
  user values; `progress` reserved.
- Descriptor `effectId`: `gen.transition.<name>`.

With these in place the adapter is a small extension of `shadertoy.py`: map
`getFromColor`, `getToColor`, `progress` and `ratio`, emit the hook, and reuse the
param and descriptor code.
