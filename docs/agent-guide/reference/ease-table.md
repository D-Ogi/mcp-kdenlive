# Ease table

Every ease name the `animate` compiler accepts, generated from `EASE_MAP` and `parse_ease`.
There are 30 eased MLT types (10 families, 3 directions each), plus linear and discrete.
A bare family name means `.out`. `quad`, `cubic`, `quart` and `quint` are `power1` to `power4`.
The default ease is `power1.out`, as in GSAP.

Kinds:

- native: the keyframe gets the MLT type char, and the motion stays editable as two keyframes in Kdenlive.
- curve differs: MLT's `back` and `elastic` types have a different shape from GSAP's. The compiler keeps the native type and adds a `curve_differs` note. Set `exact: true` on the track to bake GSAP's curve instead.
- baked: one linear key per frame over that segment. It is exact, because MLT samples whole frames, but it is hard to edit by hand. Each baked segment adds a `baked` note.

| Ease name | Same as | MLT type char | Kind |
|---|---|---|---|
| `none` |  | (none) | native (linear) |
| `linear` | `none` | (none) | native (linear) |
| `power0` | `none` | (none) | native (linear) |
| `steps(1)` |  | `\|` | native (discrete hold) |
| `sine.in` |  | `a` | native |
| `sine.out` |  | `b` | native |
| `sine.inOut` |  | `c` | native |
| `sine` | `sine.out` | `b` | native |
| `power1.in` |  | `d` | native |
| `power1.out` |  | `e` | native |
| `power1.inOut` |  | `f` | native |
| `power1` | `power1.out` | `e` | native |
| `power2.in` |  | `g` | native |
| `power2.out` |  | `h` | native |
| `power2.inOut` |  | `i` | native |
| `power2` | `power2.out` | `h` | native |
| `power3.in` |  | `j` | native |
| `power3.out` |  | `k` | native |
| `power3.inOut` |  | `l` | native |
| `power3` | `power3.out` | `k` | native |
| `power4.in` |  | `m` | native |
| `power4.out` |  | `n` | native |
| `power4.inOut` |  | `o` | native |
| `power4` | `power4.out` | `n` | native |
| `expo.in` |  | `p` | native |
| `expo.out` |  | `q` | native |
| `expo.inOut` |  | `r` | native |
| `expo` | `expo.out` | `q` | native |
| `circ.in` |  | `s` | native |
| `circ.out` |  | `t` | native |
| `circ.inOut` |  | `u` | native |
| `circ` | `circ.out` | `t` | native |
| `back.in` |  | `v` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `back.out` |  | `w` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `back.inOut` |  | `x` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `back` | `back.out` | `w` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `elastic.in` |  | `y` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `elastic.out` |  | `z` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `elastic.inOut` |  | `A` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `elastic` | `elastic.out` | `z` | native type, curve differs from GSAP; `exact: true` bakes GSAP's curve |
| `bounce.in` |  | `B` | native |
| `bounce.out` |  | `C` | native |
| `bounce.inOut` |  | `D` | native |
| `bounce` | `bounce.out` | `C` | native |
| `quad.in` | `power1.in` | `d` | native |
| `quad.out` | `power1.out` | `e` | native |
| `quad.inOut` | `power1.inOut` | `f` | native |
| `quad` | `power1.out` | `e` | native |
| `cubic.in` | `power2.in` | `g` | native |
| `cubic.out` | `power2.out` | `h` | native |
| `cubic.inOut` | `power2.inOut` | `i` | native |
| `cubic` | `power2.out` | `h` | native |
| `quart.in` | `power3.in` | `j` | native |
| `quart.out` | `power3.out` | `k` | native |
| `quart.inOut` | `power3.inOut` | `l` | native |
| `quart` | `power3.out` | `k` | native |
| `quint.in` | `power4.in` | `m` | native |
| `quint.out` | `power4.out` | `n` | native |
| `quint.inOut` | `power4.inOut` | `o` | native |
| `quint` | `power4.out` | `n` | native |

## Forms with parameters

| Form | Compiles to | Kind |
|---|---|---|
| `steps(n)`, n > 1 | n discrete keys (`|`) | native keys, one per step |
| `back.<dir>(overshoot)` | one key per frame | baked |
| `elastic.<dir>(amplitude, period)` | one key per frame | baked |
| `spring(damping_ratio, frequency_hz)` | one key per frame | baked |
| `cubic-bezier(x1, y1, x2, y2)` | one key per frame | baked |

`steps(1)` is the native discrete type. `none`, `linear` and `power0` are linear (no type char).
Overshooting eases (`back`, `elastic`, `spring` with damping below 1) on `opacity` add an `overshoot_clipped` note, because MLT limits opacity to 0..1.
