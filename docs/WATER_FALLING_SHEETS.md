# Falling water in AuroraShader

Select **Water / Coastal (Medium)** or **Water / Aurora Coast** and look across a waterfall toward a textured bank. Under **Water Surface and Reflections → Wave Motion and Foam → Waterfall Streaks**, switch between **Off**, **Soft**, **Standard** and **Strong**. Standard is the default intensity when Water Currents and the detailed optical water path are active. Wave Speed controls the descent. Zero holds the pattern still. [中文](WATER_FALLING_SHEETS.zh-CN.md)

![The exposed rock bank, the water sheet with streaks off, and the standard setting in daylight and torchlight.](validation/WATER_FALLING_BANK.png)

### Why the pool wall stays clear

An exposed side of a still pool can use the same animated atlas sprite as a cascade. The pack separates the two using the fluid state supplied to Iris. In the installed Minecraft 1.21.11, Iris 1.10.5 and Sodium 0.8.4 combination, water levels 0–7 retain their level for rendering. Levels 8–15 all yield falling fluid with render level 8. Sixteen explicit, disjoint selectors map ordinary and falling water to two IDs. The fluid flag also separates the water inside a waterlogged slab from the slab model. [Registry and negative controls](validation/WATER_FALLING_MATERIAL.json) · [Iris block and fluid attribute](https://shaders.properties/current/reference/attributes/mc_entity/)

The vertex stage checks the offset from the vertex to its block center against the cardinal face normal. It marks the outward vertical face of falling fluid. The fragment stage checks that the face points toward the camera. This avoids adding bright strands to a reversed side or the top. Existing water capture and caustics see both IDs as water. [Iris mid-block coordinates](https://shaders.properties/current/reference/attributes/at_midblock/)

### What moves and what lights it

The strands model a small amount of air carried in a thin sheet. Two widths of irregular strands follow the existing world-space current. At normal speed they descend 2.56 blocks per second. Local lightmap color makes them cool in daylight and warm by a torch. At grazing angles, surface reflection progressively hides the scattered light. This draw covers the falling sheet itself. The optional impact effect reads the visible sheet and receiving pool together. [Waterfall impact foam](WATER_IMPACT_FOAM.md)

A pixel looking at a distant waterfall may cover several bright strands and dark gaps. The shader separates the strand profile into its mean and three spatial frequencies. Fading the unresolved frequencies retains the mean illumination. At 32 blocks the mean added linear luminance measured 0.03347, against 0.03351 in a 16 × 16 subpixel reference. The first prototype faded the whole contribution to zero. In this view, per-pixel RMS error fell from 0.03770 to 0.01484 with the first release and to 0.01405 with the current filter. [Material, angle and motion readbacks](validation/WATER_FALLING_PASSBAND_GEOMETRY.json)

For the first waterfall release, a separate test covered two sheet orientations and seven pixel widths. Its four-frame spatial RMS fell 56% and the frame-to-frame RMS fell 62% compared with point sampling. Some intermediate widths lost detail. At 0.06 blocks per pixel, spatial RMS rose 8–13% across the two orientations. The full sheet also shows the motion direction directly. After 0.0977 seconds, the source signal matched its position eight pixels lower with an RMS error of 0.0000235. Treating it as stationary gave 0.0245. At zero speed the images matched exactly. [Angular and temporal measurements](validation/WATER_FALLING_FOOTPRINT.json) · [Disabled output versus the first waterfall release](validation/WATER_FALLING_PASSBAND_RELEASE.json) · [Original material split comparison](validation/WATER_FALLING_SHEET_BASELINE.json)

### Turning the camera across the sheet

At 28 and 55 blocks, the camera test slides sideways and turns simultaneously. The pixel footprint can change even if the waterfall itself keeps exactly the same speed. The first release started damping a strand at 0.32 cycles per pixel. The current setting preserves it through 0.42, then fades it to its average by 0.50. Only the cutoff constant in the existing filter changed.

Over eight moving views, sample-to-reference spatial RMS fell from 0.003843 to 0.003662 (4.7%) and frame-change RMS from 0.006006 to 0.005899 (1.8%). The benefit ranged from 0.76% to 12.32% in frame-change error. With a fixed exposure, errors exceeding one equivalent 8-bit sRGB luminance step declined from 10,687 to 10,202 across 21,504 measured transitions. The worst step stayed the same. A fixed-camera counterexample remains. At 0.06 blocks per pixel along the Z axis, the new filter has 13% more frame-change error than a single center sample. [Moving-camera data](validation/WATER_FALLING_MOVING_CAMERA.json) · [Pixel-width comparison](validation/WATER_FALLING_PASSBAND.json)

### Cost on Intel Iris Xe

A resident mesh of 64 triangles covered 819,200 of 921,600 pixels at 1280 × 720. On the lit waterfall, the median GPU time for the water geometry pass was 1.88 ms with streaks off and 2.22 ms at Standard. The difference between the means of the interleaved run medians was +0.29 ms. Each setting had 50 measured draws. On an ordinary side wall and on an unlit waterfall the colors matched exactly; corresponding timing differences were −0.11 and +0.10 ms on this shared device. These figures exclude blending, screen-space reflections and other frame stages. [Current timing samples](validation/WATER_FALLING_TIMING.json) · [First-release samples](validation/WATER_FALLING_TIMING_FIRST.json)

### Seeing through the water

The bank comparison uses two production water shader stages, a patterned opaque destination, and native OpenGL source-over blending. With the test material's alpha of 0.625, the destination contributes 37.5% of its linear RGB. Across daylight, torchlight, Off and Standard, the maximum channel error was below 0.00000002 in the high-precision target. Repeating all four draws in the pack’s RGBA16F HDR format gave a maximum error of 0.000274. At the four-block camera position the displayed comparison and all 24 animation frames matched the first waterfall release byte for byte. The image and motion samples are controlled renders on Intel Iris Xe. In-game transparency order, resource-pack appearance and frame time remain unmeasured. [Transparent draw measurements](validation/WATER_FALLING_BANK.json) · [Two seconds of descending strands](validation/WATER_FALLING_MOTION.png)

Iris 1.10.5 transformed 43 configurations in each waterfall release. Six active water fragment programs changed only at the filter cutoff. Every vertex program and compute program matched its predecessor. The installed settings parser retained all four manual intensities across 256 preset transitions. [Current Iris and driver results](validation/WATER_FALLING_PASSBAND_IRIS.json) · [Preset controls](validation/WATER_FALLING_PASSBAND_MENU.json) · [Original classification checks](validation/WATER_FALLING_IRIS_PATCH.json)

To repeat the motion comparison on Windows, use the repository's existing MinGW C++ compiler and native OpenGL test environment. Each command takes a fresh output name.

```powershell
python -B tools/validate_gpu_waterfall_camera.py --previous-ref 80cd7a344f8598ff3922180c00e3b5792474f9fb --report docs/validation/local-moving-waterfall.json
python -B tools/benchmark_waterfall.py --report docs/validation/local-waterfall-time.json
```
