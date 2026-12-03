# Reflections of the northern aurora

Select **Water / Aurora Coast** and look north across open water on a clear night. Locate a teal ribbon and its softer violet fringe in the sky, then look for the same colors breaking across the waves. The **Water → Light Below and Above Water → Reflect Night Aurora** setting isolates their reflection. A fresh configuration starts with reflected ribbons off. Aurora Coast turns them on, and the quality presets preserve the artistic choice. Surf emission has a separate control. Its light follows moving foam, while the ribbons follow a direction in the sky. [中文](WATER_AURORA_REFLECTION.zh-CN.md)

![Full Aurora Coast preset on an authored shore. From left to right the ribbon reflection is off, on, and its display difference amplified six times.](validation/WATER_RIBBON_COAST.png)

Replacing the captured wave normals with flat normals at the same instant changed the isolated ribbon contribution in 15,643 water pixels at 17 seconds and 15,310 at 24 seconds. The sky animation and lighting are identical within each comparison. [Two full-profile frames](validation/WATER_RIBBON_COAST.json)

The water resolve mirrors the camera ray about the captured surface normal and evaluates the same world-oriented, animated ribbon function as the sky. Adjacent wave slopes therefore sample different portions of the ribbon. The resulting linear radiance is scaled by Fresnel reflectance, reflection strength and local skylight. The sky function supplies weather, night, sky-blend and vision fades once. Shallow viewing angles generally give the strongest reflection.

A six-degree tilt of a facet rotates the mirror direction by twelve degrees in its plane of incidence. The GPU check tilts two halves of the surface in opposite directions and compares each with a separately rotated real sky camera. That paired test exposes accidental use of a fixed vertical normal.

A screen-space hit takes precedence even at low confidence. A known obstruction or invalid hit record prevents the sky contribution. When the trace leaves the screen, exceeds its range or is disabled, locally available skylight controls the fallback. Unobserved off-screen blockers remain a limitation.

The native test compares the production sky drawn through a mirrored camera with the water's per-pixel change. Rotation, animation and partial visibility test direction alignment and double attenuation. [Mirror comparison](validation/WATER_AURORA_REFLECTION.png) · [Readback data](validation/WATER_AURORA_REFLECTION.json)

The roof fixture now authors sky occlusion, camera rays and depth at the same 128 × 72 resolution. Its earlier viewport cropped a corner of a larger image. [Corrected roof regression](validation/WATER_RIBBON_ROOF_REGRESSION.json) · [Iris program transformations](validation/WATER_RIBBON_IRIS_PATCH.json)

On Intel Iris Xe, an isolated 1280 × 720 resolve with 87.5% water measured 2.24–2.26 ms at night with the ribbons off and 2.37–2.40 ms with them on. The daytime images matched exactly. Samples were taken on a shared GPU. The test disables screen tracing, foam and glints to isolate the open-sky calculation. In-game transparency, device coverage and whole-frame performance still require observation. [GPU timings and all samples](validation/WATER_RIBBON_TIMING.json)
