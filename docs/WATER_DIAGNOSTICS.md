# Reading the water diagnostic views

Open **Water → Water Diagnostics** and select a water data view. Compare a downward view into a pool, a grazing view across a bank, and a camera close to the waterline. Keep the sun at the same position. Water view 0 restores normal rendering. The global **Advanced → Debug View** takes priority whenever it is nonzero.

| Water view | What the colors mean |
|---|---|
| **1 Water path** | Yellow measures the interface-to-receiver distance on the camera ray. Cyan measures a successful center (green) Snell path. Intensity increases linearly to 16 metres and saturates. Magenta identifies a captured front surface with insufficient path evidence. |
| **2 Screen reflection** | Gray is the weight of a confirmed hit. Orange marks observed occlusion. Teal covers unresolved rays, including screen exits and distance or step limits. Magenta marks unsupported data and blue shows disabled reflections. |
| **3 Foam coverage** | Gray is the actual coverage after local crest/shore evidence and the selected history step, before foam lighting. Blue indicates disabled foam and magenta marks missing data on a captured surface. Compare black pixels with the global water mask in **Advanced → Debug View 7** to distinguish zero coverage from missing surfaces. |
| **4 Near-plane medium** | Blue means the pixel's near point is reliably submerged, amber means air, and gray marks unknown coverage. At the waterline, a single frame can contain both verified media. |

The first three views can request water capture and optical resolve even when the regular water style is off. They require HDR and independent buffer blending. An orange full screen identifies unavailable capability or configuration. Black can indicate absent front-surface data. The selected reflection, foam and refraction options still determine which effects produce observations. The displayed values bypass grading, bloom and temporal color filtering.

View 4 reads existing shadow-space caustic records. Select the **Water / Caustics (Ultra)** profile to try it. Transparent ownership, matched depth and a bounded shadow patch establish the medium at each near point. A missing patch, overlay or disabled caustic data leaves that pixel gray. An observed medium does not determine the length of the eye's path through water. The shallow-bed color correction checks that extra geometric condition independently. [Shallow-bed transport](WATER_NEAR_BED.zh-CN.md)

## Reproducing the observations

The native driver captured 13,408 front-water pixels and checked optical path lengths against independent geometry. Three roof fixtures produced 561 reflected hits, and the shore fixture produced 404 pixels with nonzero foam coverage. Across 15 camera and sun combinations, 26,640 of 34,560 near-plane samples had sufficient evidence and agreed with independent geometry. Eleven missing-evidence controls returned gray. The two plates were rendered by the production shaders with authored geometry. [Optical diagnostic plate](validation/WATER_DIAGNOSTIC_CUMULATIVE.png) · [Near-plane plate](validation/WATER_DIAGNOSTIC_CUMULATIVE_nearclip.png) · [Native results](validation/WATER_DIAGNOSTIC_CUMULATIVE_native.json)

Views 5–8 expose the roughness used for glints, the surface slopes captured for caustics, and both wave bands. [Color keys, captures and sample counts](WATER_MATERIAL_VIEWS.zh-CN.md#english)

Run `python -B tools/validate.py` for source and scheduling checks, and `python -B tools/compile_glsl.py --water-diagnostic-only` for offline linking. Run `python -B tools/validate_gpu.py --suite water-diagnostic --report docs/validation/NEW.json --debug-plate docs/validation/NEW.png` with the native Windows validation toolchain for new observations. The installed Iris checks target shader and settings parsing. In-game appearance, frame timing and actual translucent draw ordering require separate observation. [Iris parsing results](validation/WATER_DIAGNOSTIC_CUMULATIVE_Iris.txt)
