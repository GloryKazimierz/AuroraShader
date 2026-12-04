# Sun and moon halos on water

Choose **Water / Aurora Coast** or **Water / Coastal (Medium)** and look across an open lake toward a low sun. The water picks up a broad patch of warm sky around the sun. A full moon gives a weaker blue reflection. The reflected light moves with each wave's slope. **Aurora Sky and Light → Sun and Moon Glow** controls the sky and its reflection together. **Sun and Moon Glints** in the water settings controls the narrow surface highlight independently. [中文](WATER_LAKE_SKY.zh-CN.md)

![Low sun and full moon. Each row shows the real sky shader, previous water, current water, and an amplified difference.](validation/WATER_LAKE_SKY.png)

### How much sky reaches the eye?

For each water pixel, the renderer mirrors the sightline about the captured wave normal and evaluates the sun and moon halo already used by the sky. At a shallow angle, water reflects a larger fraction of that light. The reflection strength slider, local skylight, and confidence in the visible water surface determine how much reaches the image. The sky supplies its own moon phase, weather and visibility fades. Multiplying those fades again would make a half-visible sky too dark in the lake.

A screen ray that hits a bank or identifies an obstruction takes priority, even when the resulting reflection color has low confidence. An unresolved ray can use the sky if the surface receives skylight. This also allows the Coastal preset to reflect the halo with screen tracing switched off. Water behind uncertain translucent layers keeps its native composition. The model has no off-screen cloud or terrain map.

### Fixed-camera comparison

The comparison uses the actual sky, water and final shaders with two matched cameras. The sky camera looks up at the same angle as the water camera looks down at a flat lake. Flipping the sky image vertically gives each water pixel its own mirror-direction reference. The rightmost column multiplies the final 8-bit RGB difference by 16. The middle two columns show the actual brightness. A second fixture tilts opposite halves of the surface by 5° in opposite directions. The expected reflected sky rotates by 10° on each half. Tests with the sun and with a full moon at a different camera yaw matched the independently rendered sky within 0.000006 in scene-linear RGB.

With the sun 10° above the horizon, 6,323 of 11,424 fixture pixels changed by at least one display level, with a maximum change of 10 levels. For the full moon, 3,544 pixels changed, by up to three levels. Full rain, the new moon and a dark cave produced zero added light. On Intel Iris Xe at 1280 × 720 with 87.5% water coverage, enabling the halo added about 0.21 ms on both the clear sun and full moon fixtures. These timings cover the water resolve alone on a shared GPU.

The lake and controls are authored GPU fixtures. The installed Iris 1.10.5 patcher processed 120 configurations. Against the previous release, 82 produced identical transformed sources. In the other 38, only the active water fragment stage changed. All 116 graphics pairs linked on the Intel driver, and the ocean compute readbacks matched for both frames. In-world transparency and whole-game frame time still need a Minecraft session. [GPU readings](validation/WATER_LAKE_SKY.json) · [720p GPU timings](validation/WATER_LAKE_SKY_TIMING.json) · [Installed Iris checks](validation/WATER_LAKE_SKY_IRIS.json)
