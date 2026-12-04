# Reflections of the northern aurora

Select **Water / Aurora Coast** and look north across open water on a clear night. Locate a teal ribbon and its softer violet fringe in the sky, then look for the same colors breaking across the waves. The **Water → Light Below and Above Water → Reflect Night Aurora** setting isolates their reflection. A fresh configuration starts with reflected ribbons off. Aurora Coast turns them on, and the quality presets preserve the artistic choice. Surf emission has a separate control. Its light follows moving foam, while the ribbons follow a direction in the sky. [中文](WATER_AURORA_REFLECTION.zh-CN.md)

![Full Aurora Coast preset on an authored shore. From left to right the ribbon reflection is off, on, and its display difference amplified six times.](validation/WATER_RIBBON_COAST.png)

Replacing the captured wave normals with flat normals at the same instant changed the isolated ribbon contribution in 15,643 water pixels at 17 seconds and 15,310 at 24 seconds. The sky animation and lighting are identical within each comparison. [Two full-profile frames](validation/WATER_RIBBON_COAST.json)

The water resolve mirrors the camera ray about the captured surface normal and evaluates the same world-oriented, animated ribbon function as the sky. Adjacent wave slopes therefore sample different portions of the ribbon. The resulting linear radiance is scaled by Fresnel reflectance, reflection strength and local skylight. The sky function supplies weather, night, sky-blend and vision fades once. Shallow viewing angles generally give the strongest reflection.

A six-degree tilt of a facet rotates the mirror direction by twelve degrees in its plane of incidence. The GPU check tilts two halves of the surface in opposite directions and compares each with a separately rotated real sky camera. That paired test exposes accidental use of a fixed vertical normal.

A screen-space hit takes precedence even at low confidence. A known obstruction or invalid hit record prevents the sky contribution. When the trace leaves the screen, exceeds its range or is disabled, locally available skylight controls the fallback. Unobserved off-screen blockers remain a limitation.

The native test compares the production sky drawn through a mirrored camera with the water's per-pixel change. Rotation, animation and partial visibility test direction alignment and double attenuation. [Mirror comparison](validation/WATER_AURORA_REFLECTION.png) · [Readback data](validation/WATER_AURORA_REFLECTION.json)

### Why a distant ribbon can shimmer

For this comparison use **Water → Light Below and Above Water → Filter Aurora Reflections** with **Reflect Night Aurora** enabled. Filtering starts off and keeps its manual setting when you switch quality presets.

A nearby water facet may reflect nearly one sky direction into a pixel. At a shallow angle, adjacent wave slopes can instead sweep across a narrow bright core and its darker surroundings. A single center sample can then change sharply as the waves move. The angular filter estimates that spread along both screen axes using reflected rays on the same water sheet. It averages four directions inside the pixel before applying Fresnel and the local sky weight. The four directions lie at ±0.289 pixels on each axis. This gives a bright stripe between the center and the edge a chance to participate without sampling the edge itself.

Dry land, a glass overlay or a water-depth discontinuity can look like an enormous change in reflection direction. The filter checks its neighboring records before they can contribute. Along the wider of the two pixel axes, the filter fades in from 0.5° to 1° and fades out between 6° and 8°. A narrow footprint keeps the original center sample. A very wide or poorly observed footprint also returns toward that sample, because four directions give a poor estimate of an arbitrarily large area. Filtering only acts on the aurora contribution of a viable sky fallback. The bed, foam, shoreline, reflected blocks and sun/moon highlights follow their own paths.

Two experiments probe different parts of the result. In a prescribed 3° low northeastern footprint, the four-direction filter reduced linear luminance RMS error from 0.00144 to 0.000353 against a dense reference. The 0.25° control kept every point sample. A separate test captures real FFT water normals, then redraws selected camera regions with 64 subpixel samples per pixel. Its errors include the wave field, view reconstruction and water weighting together. Only the sky light is averaged. Water ownership, Fresnel and the screen-space hit stay with the original pixel. [Directional test and edge controls](validation/WATER_RIBBON_FILTER_GPU.json)

### What changes on moving water

The reference redraws the same patch four times at 30 Hz, integrating an 8 × 8 grid within each pixel. Spatial error measures the deviation in linear ribbon luminance. Temporal error measures how closely the change from one frame to the next matches the reference. A perfectly still but overly blurred reflection could do poorly on either measure.

| View | Change in spatial RMS error | Change in temporal RMS error |
|---|---:|---:|
| 320 × 180, near the center | −0.9% | +0.7% |
| 320 × 180, distant bright band | −11% | −38% |
| 1280 × 720, near the center | Identical | Identical |
| 1280 × 720, left of center | −14% | −15% |
| 1280 × 720, bright patch selected for angular spread | −53% | −49% |

Across 46,255 sampled 720p water pixels in this view, the median angular footprint was 0.136° and 14.1% exceeded 0.5°. The last row deliberately targets the effect on a bright, wide footprint. The low-resolution center illustrates why enabling the filter need not improve every view. In the comparison plate the first three columns share one luminance scale and the last two show magnified absolute errors. [Five views and reference images](validation/WATER_RIBBON_SURF_FILTER.png) · [Per-frame measurements](validation/WATER_RIBBON_SURF_FILTER.json) · [Controlled angular comparison](validation/WATER_RIBBON_FILTER_GPU.png)

On Intel Iris Xe, the 1280 × 720 test with 87.5% water isolated the cost of filtering. On rippled water at night the resolve took 2.53 ms with the center sample and 4.96 ms with filtering. RGB changed in 105,565 pixels. On flat water at night and on rippled water by day the images matched exactly, although the measured pass still cost more. The benefit depends on the view and the 2.43 ms night cost is substantial on this GPU, so every preset leaves the choice to the player. These are per-pass timings on an authored surface. [GPU timer samples and pixel counts](validation/WATER_ANGULAR_TIMING.json)

An alternative postponed material checks until after estimating the angular width. On the same rippled night scene it reproduced every RGBA16F pixel but took 8.37 ms, versus 4.74 ms for the chosen order in that comparison. To repeat the experiment, run `python tools/benchmark_water_aurora_reflection.py --angular-filter --candidate-helper tools/fixtures/ribbon_filter_delayed_checks.glsl --report docs/validation/local-filter-ab.json` with a fresh output path. [Paired timings and image equality](validation/WATER_ANGULAR_FAST_AB.json)

In Iris 1.10.5 for Minecraft 1.21.11, the 35 program cases shared with the previous revision produced identical transformed shaders. Two additional optical resolve cases exercise the manual setting. Two native FFT frames retained exact values in all five measured fields. The installed profile parser preserved the manual choice in all 128 transitions across eight presets. [Iris patch and native-link check](validation/WATER_ANGULAR_IRIS_PATCH.json) · [Preset switching](validation/WATER_ANGULAR_IRIS_MENU.json)

The roof fixture now authors sky occlusion, camera rays and depth at the same 128 × 72 resolution. Its earlier viewport cropped a corner of a larger image. [Corrected roof regression](validation/WATER_RIBBON_ROOF_REGRESSION.json) · [Iris program transformations](validation/WATER_RIBBON_IRIS_PATCH.json)

On Intel Iris Xe, an isolated 1280 × 720 resolve with 87.5% water measured 2.24–2.26 ms at night with the ribbons off and 2.37–2.40 ms with them on. The daytime images matched exactly. Samples were taken on a shared GPU. The test disables screen tracing, foam and glints to isolate the open-sky calculation. In-game transparency, device coverage and whole-frame performance still require observation. [GPU timings and all samples](validation/WATER_RIBBON_TIMING.json)
