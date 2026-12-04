# Where a waterfall meets the pool

Choose **Water / Coastal (Medium)** or **Water / Aurora Coast**. Under **Water Surface and Reflections → Wave Motion and Foam**, enable **Waterfall Impact Foam**. The setting starts off and stays as you switch presets. Water Optics and Local or Persistent Water Foam must be enabled. Falling-water streaks, wave normals and currents can be adjusted independently. [中文](WATER_IMPACT_FOAM.zh-CN.md)

The densest bubbles hug the lip of the fall. Small clear pockets open in the whitewater and drift out into the pool. At the standard Wave Speed the pattern moves about 0.30 blocks per second and fades within 0.36 blocks of the edge. Local skylight, torchlight and directional shadows light the foam through the same path as shoreline foam. Wave Speed zero lets you freeze the pattern.

![Waterfall impact with matching cameras and the control scenes](validation/WATER_IMPACT_VIEWS.png)

### Recognizing contact

Two surfaces can touch in a screenshot while sitting metres apart in the world. The geometry pass tags the visible outward side of falling fluid, retaining its cardinal direction, window depth and height above its own block base. A regular pool top can receive foam when its triangle reaches the block corners. A clipped ordinary top and a top made of falling fluid have their own material tags. Both still refract and reflect. These tags reuse the two water attachments. A visible layer of glass that overlaps a side sample invalidates its ownership. [Iris block-centre attribute](https://shaders.properties/current/reference/attributes/at_midblock/) · [Iris depth buffers](https://shaders.properties/current/reference/buffers/depthtex/)

For a nearby receiving pixel, the composite pass projects points on the candidate boundary, then reconstructs the geometry actually visible at each point. It looks twice up the same face, checks the ordinary water at the lip and checks the intervening pool on wider bands. Iris truncates the signed vertex-to-center offset to a byte. A side vertex inset by 1 mm can decode to 1/64 of a block above its base. The geometry stage therefore marks triangles with a bottom vertex within one packed unit of the cell base. With this evidence the lower screen sample can sit about 5 cm up the visible face. A separate sample at the lip checks for intervening solids and translucent layers. The band fades as a pixel's world footprint grows. Only the current observations supply this impact term. Persistent foam retains its existing crest and shore history. [Iris coordinate spaces](https://shaders.properties/current/how-to/coordinate_spaces/)

### Moving the camera

At a fixed animation time the camera orbited the receiving pool in one-degree steps. In an early screen-sample-only version, 14.18–18.52% of 2,397 fixed surface points changed sides of the 1% coverage threshold per step. Adding vertex evidence reduced that to 1.88–2.00%. The mean absolute change in coverage fell from about 0.062 to 0.012. The view is rendered at 480 × 270 so sampling gaps are visible. [Camera sweep](validation/WATER_IMPACT_MOTION.png) · [Measured coverage](validation/WATER_IMPACT_MOTION.json) · [Earlier prototype](validation/WATER_IMPACT_MOTION_BASELINE.json)

### What the geometry tests cover

The two published views show the same authored rock bank through the falling sheet, including a threefold detail crop. At 144 × 112, all four cardinal orientations and a one-in-nine receiving slope produced foam. The suspended sheet, 2 cm cuts at either surface, two glass draw orders, a solid rail, an ordinary pool wall and an unlit cave showed zero changed pixels. Moving only the central line of depth samples 0.25 m toward the camera suppressed all 1,755 previously active test receivers. [27 geometry and lighting scenes](validation/WATER_IMPACT_GEOMETRY.json) · [Scene comparisons](validation/WATER_IMPACT_GEOMETRY.png) · [Coherent foreground control](validation/WATER_IMPACT_LIP.json) · [Rock-bank captures](validation/WATER_IMPACT_BANK.json)

The installed Iris 1.10.5 transformed all 69 program configurations. The 43 shared configurations produced byte-identical transformed sources to the previous release. Native reader comparisons also kept refraction, water history and filtered aurora reflections pixel-identical on the three tagged top types. [Iris and driver checks](validation/WATER_IMPACT_IRIS.json) · [Optical reader comparisons](validation/WATER_IMPACT_READERS.json) · [Installed menu checks](validation/WATER_IMPACT_MENU.json)

### GPU time

At 1280 × 720 on Intel Iris Xe, both scenes had 419,640 visible receiving-water pixels. With no fall, enabling the search cost a paired median of 0.27 ms and changed zero HDR pixels. With the visible fall, the added cost was 0.52 ms and 78,578 pool pixels changed. Each scene had 64 timed draws per option in alternating orders. The measurement covers the existing full-screen water composite with local foam enabled. Geometry capture and the rest of the Minecraft frame are outside this interval. [Raw GPU times and input hashes](validation/WATER_IMPACT_TIMING.json)

### Reading the comparisons

Select **Water Diagnostics → Foam Coverage** to see the combined crest, shoreline and impact coverage. Toggle just **Waterfall Impact Foam** at the same camera to isolate the change. The repository's water lab already has a `waterfall` viewpoint looking across the channel and its receiving pool. The precise geometry after vanilla fluids settle depends on the world. [Water lab viewpoints](../tests/water_lab/README.md)

The feature relies on a resolved lip. A waterfall seen from behind, a hidden contact, a subpixel gap or a partly submerged sheet can supply too little information. It does not infer underground connectivity. The native comparisons use authored geometry and lighting. Minecraft render order, other resource packs and whole-frame performance require an in-game measurement.

Run the three native checks from the pack repository on Windows with Python 3.11 and the existing MinGW C++ compiler. Give each run fresh output names and an existing output directory.

```powershell
python -B tools/validate_gpu_waterfall_impact.py --report D:/MinecraftShaders/artifacts/impact-scene-rerun.json --plate D:/MinecraftShaders/artifacts/impact-scene-rerun.png
python -B tools/validate_gpu_impact_motion.py --report D:/MinecraftShaders/artifacts/impact-camera-rerun.json --plate D:/MinecraftShaders/artifacts/impact-camera-rerun.png
python -B tools/benchmark_waterfall_impact.py --report D:/MinecraftShaders/artifacts/impact-time-rerun.json
```
