# Falling water in AuroraShader

Select **Water / Coastal (Medium)** or **Water / Aurora Coast** and look across a waterfall toward a textured bank. Under **Water Surface and Reflections → Wave Motion and Foam → Waterfall Streaks**, switch between **Off**, **Soft**, **Standard** and **Strong**. Standard is the default intensity when Water Currents and the detailed optical water path are active. Wave Speed controls the descent. Zero holds the pattern still. [中文](WATER_FALLING_SHEETS.zh-CN.md)

![The exposed rock bank, the water sheet with streaks off, and the standard setting in daylight and torchlight.](validation/WATER_FALLING_BANK.png)

### Why the pool wall stays clear

An exposed side of a still pool can use the same animated atlas sprite as a cascade. The pack separates the two using the fluid state supplied to Iris. In the installed Minecraft 1.21.11, Iris 1.10.5 and Sodium 0.8.4 combination, water levels 0–7 retain their level for rendering. Levels 8–15 all yield falling fluid with render level 8. Sixteen explicit, disjoint selectors map ordinary and falling water to two IDs. The fluid flag also separates the water inside a waterlogged slab from the slab model. [Registry and negative controls](validation/WATER_FALLING_MATERIAL.json) · [Iris block and fluid attribute](https://shaders.properties/current/reference/attributes/mc_entity/)

The vertex stage checks the offset from the vertex to its block center against the cardinal face normal. It marks the outward vertical face of falling fluid. The fragment stage checks that the face points toward the camera. This avoids adding bright strands to a reversed side or the top. Existing water capture and caustics see both IDs as water. [Iris mid-block coordinates](https://shaders.properties/current/reference/attributes/at_midblock/)

### What moves and what lights it

The strands model a small amount of air carried in a thin sheet. Two widths of irregular strands follow the existing world-space current. At normal speed they descend 2.56 blocks per second. Local lightmap color makes them cool in daylight and warm by a torch. At grazing angles, surface reflection progressively hides the scattered light. This draw covers the falling sheet itself. A splash on the receiving pool would require separate evidence of contact.

A pixel looking at a distant waterfall may cover several bright strands and dark gaps. The shader separates the strand profile into its mean and three spatial frequencies. Fading the unresolved frequencies retains the mean illumination. At 32 blocks the mean added linear luminance measured 0.03342, against 0.03351 in a 16 × 16 subpixel reference. The first prototype faded the whole contribution to zero. The standard setting reduced per-pixel RMS error from 0.03770 to 0.01484 in this view. [Material, angle and motion readbacks](validation/WATER_FALLING_SHEET_GPU.json)

In a separate test spanning two sheet orientations and seven pixel widths, the four-frame spatial RMS fell 56% and the frame-to-frame RMS fell 62% compared with point sampling. Some intermediate widths lost detail. At 0.06 blocks per pixel, spatial RMS rose 8–13% across the two orientations. The full sheet also shows the motion direction directly. After 0.0977 seconds, the source signal matched its position eight pixels lower with an RMS error of 0.0000235. Treating it as stationary gave 0.0245. At zero speed the images matched exactly. [Angular and temporal measurements](validation/WATER_FALLING_FOOTPRINT.json) · [Point-for-point comparison with the previous pack](validation/WATER_FALLING_SHEET_BASELINE.json)

### Seeing through the water

The bank comparison uses two production water shader stages, a patterned opaque destination, and native OpenGL source-over blending. With the test material's alpha of 0.625, the destination contributes 37.5% of its linear RGB. Across daylight, torchlight, Off and Standard, the maximum channel error was below 0.00000002 in the high-precision target. Repeating all four draws in the pack’s RGBA16F HDR format gave a maximum error of 0.000274. The image and motion samples are controlled renders on Intel Iris Xe. In-game transparency order, resource-pack appearance and frame time remain unmeasured. [Transparent draw measurements](validation/WATER_FALLING_BANK.json) · [Two seconds of descending strands](validation/WATER_FALLING_MOTION.png)

Iris 1.10.5 transformed all 43 tested program configurations; they linked on the native driver. Of the 37 cases shared with the previous release, 33 produced byte-identical transformed output. Only the water programs and the caustic shadow vertex needed the new classification or sheet lighting. The installed settings parser retained all four manual intensities across 256 preset transitions. [Iris and driver results](validation/WATER_FALLING_IRIS_PATCH.json) · [Preset controls](validation/WATER_FALLING_IRIS_MENU.json)
