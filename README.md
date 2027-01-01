# AuroraShader

AuroraShader is a fantasy shader pack for Minecraft with Iris. Start with **Balanced** for everyday play. The Overworld moves from azure days through coral sunsets to nights lit by teal and violet auroras. The Nether and End keep their own light and fog.

**全场景抗锯齿 · Scene anti-aliasing**　默认使用均衡档。点选索桥、屋檐或针叶，再切换镜头位置，对比同一个细节。Choose **Fine** for longer stair steps or **Off** to keep sharp pixels. The scene below is a synthetic test of the final pass outside Minecraft.

[![暮色索桥，均衡档 · Dusk crossing in Balanced mode](docs/images/valley-0-1.png)](docs/SCENE_AA.md)

[交互放大 · Local viewer](docs/scene-aa.html) · [原理与性能 · Method and timings](docs/SCENE_AA.md) · [四图对照 · Comparison sheet](docs/images/valley.png)

**整包进展**　下界远景逐渐融入暖雾，末地浮岛保留原生光照。手持物挡住地形时，身后墙壁的阴影不再参与这部分前景的着色。

[晴雨光照与阴影过渡 · Rain and shadow distance](docs/WORLD_LIGHT.md) · [五档雨量对照 · Local viewer](docs/scene-coverage.html). Choose **晴雨光照 / Rain** to compare three surface samples at the same rain level. 阴影在贴图边缘逐渐消退，雨天的直射光也随雨量减弱。

[功能总览 · Features](#current-features) · [设置 · Settings](#settings-and-quality-profiles) · [中文路线](docs/AURORA_ROADMAP.zh-CN.md) · [English roadmap](docs/AURORA_ROADMAP.md)

[![末地浮岛，显卡合成测试 · End islands, synthetic GPU scene](docs/images/fog-islands-candidate.png)](docs/SCENE_COVERAGE.md)

[维度与手持物 · Dimensions and held items](docs/SCENE_COVERAGE.md) · [离线滑动对照 · Local comparison](docs/scene-coverage.html). The image above is a controlled GPU render outside Minecraft. Open the local HTML page to compare both worlds from the same viewpoints.

<details>
<summary>水体预设与实验 · Water presets and studies</summary>

Select **Shader Pack Settings → Water / Aurora Coast** for the signature look. Two wave scales break up reflections of visible banks, the camera biome sets the water color, and moving foam glows blue-green on open water at night. On clear nights, the same teal and violet ribbons visible in the northern sky break into reflections across the waves. Enable **Filter Aurora Reflections** in the water lighting settings to soften thin bands on steeply changing wave slopes. Vertical waterfalls carry thin, locally lit strands downward while the bank stays visible through the sheet. Where the waterfall meets a pool, short ripples bend as they travel out into the pool, warping bank reflections and breaking up the sun or moon glint.

**Water / Moonlit Inlet** brings out warm cabin lights against dark northern water. It uses stronger waves, a longer reflection search, filtered aurora reflections and [refraction over submerged steps](docs/WATER_STEPPED.md). Follow a stone edge as a ripple passes over it. The light bends toward the first visible face, including the vertical side of a step. The image below uses the shader on a synthetic scene. Balanced remains the default.

[![Moonlit Inlet at the rocky shore, rendered on the GPU](docs/images/water-reflection-edge-cove.png)](docs/WATER_REFLECTION_EDGE.md)

[日光与波峰 · Daylight on the inlet](docs/WATER_BALANCE.md) · [逐度对照 · Angle viewer](docs/water-balance.html). Step from 21° to 45° and compare the light along the sides of each crest. 在 35° 下观察光斑两侧的亮度变化。

[风过水面 · Wind on water](docs/WATER_WIND.md) · [同步慢放 · Slow motion](docs/water-wind.html). 在特写中切换五种角度，点选下方柱子查看 35° 的 17 组实测画面。Select **25°** in the motion study and play at one eighth speed to see the reflection break into moving highlights. The 35° chart compares 17 separate moments across one wave cycle.

[落日碎金 · Flecks of gold](docs/WATER_SUNSET.md) · [五个太阳高度 · Five sun angles](docs/water-sunset.html). Choose **5°** and **3× detail** in the local comparison. The low sun leaves a broken copper reflection on the water, while the cabin light and the moon keep their previous brightness.

[夕阳水面 · Sunset glints](docs/WATER_ANALYTIC.md) · [逐像素对照 · Local comparison](docs/water-glint.html). Watch the edges of the orange reflection with a one-row shift at a fixed time. The new filter keeps the light steady on flat water.

[浅溪水纹对照 · Shallow stream comparison](docs/creek-view.html) · [水纹为什么会抵消 · How waves cancel](docs/WATER_CREEK.md). Compare the orange window at 49.5, 50 and 50.5 seconds. The near-axis current keeps moving through the middle of its cycle. Switch to the still-water reference to see how much the ripples bend the light.

[窗光倒影 · Window reflections](docs/WATER_REFLECTION_EDGE.md) · [离线灯廊对照 · Local gallery](docs/water-reflection-edge.html). Follow the edge of a lit pane beside a post. Open the gallery locally to zoom in and step through the measured reflection curve.

[镜头移动时的折射 · Refraction in motion](docs/WATER_BED_MOTION.md) · [折射性能对照 · Refraction timings](docs/WATER_BED_FAST.md) · [33 帧对照 · Frame viewer](docs/water-bed-motion.html). Open the viewer locally to step through a 64 cm camera move. Watch how the upper and lower edges of a submerged step change as the camera approaches.

[水底边缘渐变 · Smoother refraction at tile boundaries](docs/WATER_BED_RIM.md) — In the local frame viewer, choose **Checker** and step from frame 30 to 32. The ring shows how much refracted light reaches the same pixel as the camera moves.

Switching back to Aurora Coast keeps four artistic choices from Moonlit Inlet. To reproduce the original Coast from factory settings, use reflection strength **0.35**, wave strength **0.6**, clarity **1.0** and aurora reflection filtering **off**.

**Water / Coastal (Medium)** keeps currents, wakes, local foam and sun/moon glints at a lower rendering cost. **Water → Water Body** offers freshwater, glacial turquoise, amber woodland streams, blue open sea and a smooth automatic camera-biome selection. Use **Water / Caustics (Ultra)** for illuminated beds, planar refraction, persistent foam and dual-cascade spectral normals on supported hardware.

Look up from open water on a clear night. [Sky through ripples · 从水下看天空](docs/WATER_WINDOW.md) shows how the same waves bend sunlight, dusk colors and the northern lights. The shader checks the path past the water surface so a gap beside a beam can admit sky while the beam stays visible.

[![Underwater sky, from flat water to ripples · 水下日光、暮色与极光的显卡对照](docs/images/water-window.png)](docs/WATER_WINDOW.md)

A reflection near the waterline could disappear before the water itself. [Why a centimetre can hide the floor · 一厘米为什么会让倒影消失](docs/WATER_INTERNAL_EDGE.md) follows a single ray across the camera’s clipping boundary. See [the reflected pool lanes · 水底标线的倒影](docs/WATER_GRAZING.md) for a capture-to-display comparison at the horizon.

[Half a pixel at the waterline · 半个像素为什么会让灯带消失](docs/WATER_LAKE_HORIZON.md) shows the same submerged lights at five camera angles. Aurora Coast and Ultra use the shadow map to check the last gap in the surface when the camera can’t see it.

[Where should a reflection stop? · 倒影应该停在哪里？](docs/WATER_LAKE_EXTENT.md) follows submerged lights through moving ripples and shows how the shore limits their reflections.

A higher resolution can put the same pool floor beyond a fixed pixel budget. [Why reflections vanish · 水下倒影与分辨率](docs/WATER_FOCAL_REACH.md) shows how Aurora Coast and Ultra adapt both ray length in pixels and surface coverage when the camera is just below the water.

The same trace can reuse the [empty depth tiles · 已核实的空区域](docs/WATER_CLEAR_TILES.md) it crossed on the way to the floor. Water coverage is checked separately.

[Approaching the surface · 上浮时水色为什么会突然切换？](docs/WATER_EXIT_FADE.md) shows how a small fade near the camera keeps the underwater view from switching abruptly as the water mesh leaves the frame.

Look straight up from underwater, then down at a pool with a step. [How the nearest surface wins · 为什么水下能看到横梁，池底台阶却不会划破水面](docs/WATER_POOL.md) compares the old and new view from each side of the surface.

Watch the gold lines on the pool floor as the waves pass overhead. [Filtering reflected and refracted light · 倒影边缘与折射取色](docs/WATER_FILTERS.md) compares identical waves and a slow camera turn.

[![Animated refraction test · 同一水底图案的折射对照](docs/images/water-inlay.png)](docs/WATER_FILTERS.md)

[Looking across the shallows · 贴着水面看浅滩](docs/WATER_LEVEL_BED.md) shows why a strip of reflected windows used to disappear at lower resolutions.

At night, the foam below a waterfall can glow even when the pool is calm. Enable **Waterfall Impact Foam** in **Water / Aurora Coast**. [How the light follows the foam · 瀑布入水处的夜光](docs/WATERFALL_GLOW.md) includes daylight and cave controls.

[![Bioluminescent foam in a synthetic pool · 夜光泡沫半速回放](docs/images/waterfall-glow-replay.png)](docs/WATERFALL_GLOW.md)

See [Why moving foam left a trail · 瀑布白沫为什么会拖尾？](docs/WATER_FOAM_HISTORY.md) for a frame-by-frame look at the contact between a waterfall and a pool.

Follow the current down a one-to-one slope in [Why did the rapids go still? · 急流在半周期时去了哪里？](docs/WATER_RAPIDS.md) with matched captures and a search for the speed of the ripples.

Watch a stream carry window reflections through the halfway point of its wave cycle. [Why a stream turned into a mirror · 溪流为什么突然变成镜子](docs/WATER_STREAM_CLOCK.md) includes a half-speed replay and measurements across 32 headings.

[![Before and after at default wave strength · 默认强度的斜流水纹，显卡合成慢放](docs/images/water-stream-replay.png)](docs/WATER_STREAM_CLOCK.md)

Keep an eye on the windows reflected across a river as the waves turn. [Three angles, one lit bank · 同一排窗灯，三个水面角度](docs/WATER_SSR_REACH.md) shows what changed and what longer diagonal traces cost. [Sharing a ray endpoint · 为什么窗灯会漏掉一个像素](docs/WATER_SSR_CACHE.md) follows a missed reflection at a pixel boundary and measures the cost of tracing and compositing separately.

[![Water reflections at three wave angles · 三个角度的窗灯倒影，合成测试](docs/images/water-ssr-windows.png)](docs/WATER_SSR_REACH.md)

In **Water / Aurora Coast**, oblique streams carry more of their ripple detail downhill, and sunlight fades more gently at the edge of a wave. [Directional tests and glint curves · 溪流方向与低角度阳光](docs/WATER_SLOPE.md)

Follow the ripples down a sloping stream with **Water Currents**. [Moving camera comparison · 跟着溪流看水纹](docs/WATER_DIAGONAL.md)

On Caustics (Ultra), old foam patches fade after the wave passes. [Tracking 14 frames · 岸沫为什么只活了两帧](docs/WATER_FOAM_CLOCK.md)

Shore foam gathers in moving patches and opens up to reveal the water underneath. [Two-second replay and close-ups · 岸沫随波聚散](docs/WATER_SHORE_BREAKUP.md) · [Shoreline close-ups and measurements · 岸边的白线为什么会突然跳出来](docs/WATER_SHORE_SCALE.md)

On long views across water, the edges of the sunset reflection now keep moving after fine ripples fade. [Distant swell · 夕阳下的远浪](docs/WATER_SWELL.md)

On Aurora Coast and Caustics (Ultra), horizontal spectral waves and sun or moon glints share the same estimate of how much water one pixel covers. This reduces shimmer as the view moves. [Low and high camera comparisons · 水面随镜头闪动的原因与修复](docs/WATER_FFT_FOOTPRINT.md)

Aurora Coast and Caustics (Ultra) enable **Shallow Lake Reflection Correction**. It checks the water crossing and the submerged surface separately to reduce doubled patterns over slabs and flat full blocks. [Camera comparisons and limits · 浅湖倒影修正](docs/WATER_LAKE_GRAZING.md)

A cloud crossing the sun can shade the bright streak on a lake as well as its reflected halo. In **Water Surface and Reflections → Reflection and Refraction**, switch **Observed Cloud Reflections** to **Native cloud cells** on Minecraft 1.21.11 with Iris 1.10.5. Use **Screen samples** for a portable approximation. The option starts off. A low sun can shine through a gap while a neighboring cloud shades the lake. Cloud cover fades near the edge of the view. [Sunlight through cloud gaps · 云缝下面的水光](docs/WATER_CLOUD_GAPS.md) · [Measured glint transition](docs/validation/WATER_CLOUD_EDGE.svg) · [How to read the mirror tests · 湖面的云影](docs/WATER_CLOUD_REFLECTIONS.md)

A lake facing a low sun now picks up the same broad warm halo as the sky. A full moon casts a softer blue patch between the narrow glints. Both follow the slope of the waves. [Lake sky comparison](docs/WATER_LAKE_SKY.md) · [湖面上的日晕与月晕](docs/WATER_LAKE_SKY.zh-CN.md)

[Waterfall impact ripples](docs/WATER_IMPACT_RIPPLES.md) · [为什么岸壁倒影会弯](docs/WATER_IMPACT_RIPPLES.zh-CN.md) · [Waterfall impact foam](docs/WATER_IMPACT_FOAM.md) · [落点白沫图解](docs/WATER_IMPACT_FOAM.zh-CN.md) · [Waterfall light and motion](docs/WATER_FALLING_SHEETS.md) · [瀑布水帘图解](docs/WATER_FALLING_SHEETS.zh-CN.md) · [How the northern lights reflect in water](docs/WATER_AURORA_REFLECTION.md) · [极光倒影图解](docs/WATER_AURORA_REFLECTION.zh-CN.md) · [Two seconds of water motion and reflections](docs/WATER_SHORE_MOTION.zh-CN.md) · [Aurora Coast day/night comparison](docs/validation/WATER_AURORA_COAST_DAY_NIGHT.png) · [Four water bodies at three depths](docs/validation/WATER_MATERIALS_views.png) · [中文画质与水色指南](docs/WATER_MATERIALS_AND_PRESETS.zh-CN.md) · [水管线、缓冲与观察视角](docs/WATER_PIPELINE.zh-CN.md) · [浅滩贴水镜头](docs/WATER_NEAR_BED.zh-CN.md) · [夜光浪花](docs/WATER_NIGHT_SURF.zh-CN.md) · [双尺度频谱波](docs/WATER_M6_SPECTRAL_NORMALS.zh-CN.md) · [水面时域稳定](docs/WATER_K_TEMPORAL.zh-CN.md) · [Optical transport](docs/WATER_M1_OPTICS.md) · [Reflections](docs/WATER_M2_REFLECTION_STABILITY.md)

Choose **Water → Water Diagnostics** to inspect optical travel distance, screen-ray confidence, foam coverage and the observed medium at the near plane. Views 5–8 show glint roughness, captured slopes for caustics and each spectral band. [Views 5–8](docs/WATER_MATERIAL_VIEWS.zh-CN.md#english) · [Views 1–4](docs/WATER_DIAGNOSTICS.md) · [中文读图方法](docs/WATER_DIAGNOSTICS.zh-CN.md) · [27-frame wave and foam comparison](docs/WATER_SPECTRAL_GALLERY.md)

Open **Shader Pack Settings → Advanced → Debug View** for the water mask (7),
filtered view-space normal (8), and distance to the recorded background (9).
The depth display maps 0–16 modeled metres to black–white. Magenta marks a
water sample with no usable background. A metre corresponds to one world block.
In a pool with one visible bottom this view helps diagnose water path estimates.
[Three debug views on a synthetic pool](docs/validation/WATER_M0_views.png) ·
[Native GPU results, including window scaling](docs/validation/WATER_M0_GPU_final.json).

For repeated in-game comparisons, the [water test lab](tests/water_lab/README.md)
provides a separate dimension and fixed camera positions for Java 1.21.11.
Use its [中文场景说明](tests/water_lab/README.zh-CN.md) to compare the same pool,
waterfall and translucent edges at different depths, times and weather conditions.

[水体架构与实现顺序](docs/WATER_ARCHITECTURE.zh-CN.md) ·
[Water architecture and milestones](docs/WATER_ARCHITECTURE.md) ·
[中文路线图](docs/AURORA_ROADMAP.zh-CN.md) ·
[中文水体专项路线](docs/WATER_ROADMAP.zh-CN.md) ·
[波纹过滤原理](docs/WATER_02_FILTERED_WAVES.zh-CN.md) ·
[场景反射原理](docs/WATER_03_SCREEN_REFLECTIONS.zh-CN.md) ·
[English roadmap](docs/AURORA_ROADMAP.md)

</details>

## Current features

| System | Implemented scope |
|---|---|
| Lighting and shadows | Rain-aware directional light and fading shadow borders, ambient/block-light protection; hard, 3x3, 5x5 or eight-tap Poisson shadows; constant or angle-aware bias |
| Sky and light color | Continuous azure/coral/indigo palette; warm angular sun glow and cool phase-aware moon glow in the background |
| Scene anti-aliasing | Spatial edge smoothing before exposure. Balanced by default, Fine for longer steps, Off for the original display. All debugging and legacy views bypass it. |
| Scene color | Linear HDR scene storage, exposure once, highlight shoulder, sRGB display conversion and configurable grading |
| Dimensions and held items | Native light and distance fog in End biomes and unskylit worlds. Depth-aware protection for closer opaque foreground draws |
| Fog and clouds | Height/distance atmosphere, compatible late-source fog and native-cloud color; original cloud geometry retained |
| Bloom | Four-pass half-resolution bright-pixel extraction, separable blur and recombination |
| Aurora | Bounded procedural teal/violet sky ribbons at night, with weather/vision fallbacks |
| Surface motion | World-anchored filtered waves, slope-driven flow and waterfall normals. Rain and recent player/vehicle contacts disturb the water. Optional compute simulates two spectral bands. Horizontal compression seeds crest foam, and unresolved slope energy widens distant glints. [Spectral foam details](docs/WATER_SPECTRAL_FOAM.zh-CN.md) |
| Optical transport | Per-metre absorption and scattering, optional camera-biome blending, planar and stepped-bed refraction and visible underwater exit surfaces with Snell transmission or total internal reflection |
| Reflections and lighting | Sky fallback, bounded screen-space ray traversal, roughness-aware sun/moon glints and optional shadow-space focusing on directly lit beds |
| Foam and temporal stability | Shore and wave evidence, optional foam history, blue-green night surf and optional water-only history rejection before bloom |
| Foliage | Eleven vanilla leaf types, short grass and joined tall grass; shared terrain/shadow wind with fixed grass roots |
| Settings | English/Simplified Chinese, grouped pages, seven quality presets, Aurora Coast and Moonlit Inlet, and eight water diagnostics |

Use the Coastal preset for everyday water and the High preset for reflected visible banks. Confirmed screen hits can contribute in caves. A known roof blocks the sky fallback. Occluded and off-screen geometry limit what a screen ray can recover. The optical surface uses the Minecraft mesh as its geometric boundary, so the water depth and shoreline keep their block geometry.

Refraction checks the water layer and the opaque receiver along the displaced ray. Flat, continuously observed beds can use an analytic Snell intersection. Ambiguous edges use a conservative fallback. The spectral update, reflection, refraction and temporal passes have separate measurements on Intel Iris Xe. [Water pass layout and costs](docs/WATER_PIPELINE.zh-CN.md) · [Three-angle wave comparison](docs/validation/WATER_FFT_views.png) · [Off-screen visibility test](docs/validation/offscreen/OFFSCREEN_COVERAGE.md)

## Settings and quality profiles

Use Iris's Shader Pack Settings. Minecraft's Simplified Chinese language selects
`zh_cn.lang`; English remains available. Pages group sky/light, shadows, water,
clouds, aurora, bloom, fog, foliage, grading and advanced/debug controls.

**Advanced and Debug → Scene Color and Highlights → Scene Anti-Aliasing** keeps your selection when you switch profiles. 中文路径为 **高级与调试 → 场景颜色与高光 → 全场景抗锯齿**。

In Shader Pack Settings, choose **Water / Coastal (Medium)** for moving water, rain and contact ripples, local foam and sun/moon glints. The first three profiles retain the historical rendering choices.

| Profile | Water appearance |
|---|---|
| Balanced / Light / Soft Shadows | Original balanced, lighter or softer-shadow rendering |
| Water / Low | Simpler world-anchored waves and sky reflections |
| Water / Coastal (Medium) | Absorption, scattering, currents, rain and wake normals, local foam and glints |
| Water / Reflections (High) | Coastal plus screen-space scene reflections and underwater Snell windows at observed exit surfaces |
| Water / Caustics (Ultra) | High plus shadow-space caustics, persistent foam, planar refraction and spectral waves on supported hardware |
| Water / Aurora Coast | Spectral ripples, biome color, luminous night foam and reflected aurora |
| Water / Moonlit Inlet | Aurora Coast with larger waves, brighter reflected lights, filtered aurora and stepped-bed refraction |

The quality presets preserve manual color, clarity and wave strength. Moonlit Inlet sets clarity, wave strength, reflection strength and aurora filtering. Its four artistic choices persist when switching away. Refraction can be selected separately under Water → Reflection and Refraction. Presets set the main optical features. The temporal filter is optional. Both artistic presets enable night surf. Optical profiles select the HDR beauty view. The default shader settings match Balanced.

The filters use 1/9/25 logical shadow comparisons respectively. The existing
2048 shadow map and 64-block shadow distance remain fixed. Bloom-off retains four
passes and half-resolution buffers. No FPS improvement or universal quality ranking
has been measured.

Advanced debug: 0 scene, 1 view normals, 2 block/sky levels, 3 directional term,
4 shadow depth, 5 filtered visibility, 6 receiver bias, 7 water mask, 8 water normal,
9 water-to-background distance. Debug bypasses artistic
post-processing; black can indicate an unrecorded surface.

## Color flow and buffers

The water features enter the frame in this order.

```mermaid
flowchart LR
    W["Optional spectral setup and per-frame update"] --> S["Shadow and caustic capture"]
    W --> T["Water and other translucents"]
    G["Opaque geometry"] --> D["Deferred lighting and opaque snapshot"]
    S --> D
    D --> T
    T --> P["Optional bed and sky checks"]
    P --> O["Water optics, glints and foam"]
    O --> B["Bloom extraction and blur"]
    O --> K["Optional temporal filtering of water"]
    K --> C["Add this frame's bloom"]
    B --> C
    C --> A["Optional scene anti-aliasing"]
    A --> F["Final exposure, tone map and grading"]
```

Sky, clouds and water retain their category-specific paths. Some geometry arrives
outside the main opaque/deferred sequence; stage notes record those limits.
Original baked face shading and lightmap influence remain in the source.

| Buffer | Format and purpose |
|---|---|
| `colortex0` | RGBA16F linear scene; RGBA8 in the explicit legacy pipeline |
| `colortex1` | Normalized RGBA16: encoded view normal and validity |
| `colortex2` | Normalized RG16: independent block/sky light levels |
| `colortex3`, `colortex4` | Half-resolution RGBA16F bloom intermediates |
| `colortex5` | Full-resolution RGBA16F: pre-camera-fog lit linear RGB, alpha as snapshot validity |
| `colortex6` | Full-resolution R32F: matching `depthtex1` value; invalid samples use 1 |
| `colortex7`, `colortex8` | Full-resolution water surface normal and raw depth, layer ownership, lighting and observed exit marker |
| `colortex9` | R16F direct-light share through the water optics pass. With moving impact ripples and temporal filtering, the alternate side then flags the landing band for the temporal pass. |
| `colortex10`, `colortex11` | Optional conservative reflection depths and water/bed intervals or underwater sky bounds, each at one eighth width and height |
| `colortex12` | Optional full-resolution temporal RGB and signed raw depth, RGBA32F |
| `colortex13`, `colortex14` | Optional persistent foam and reprojection metadata |
| `colortex15` | Optional 16 × 2 contact history |
| `shadowcolor0` | Packed water-surface normal and source depth for shadow-space caustics |
| Iris depth snapshots | Existing reconstruction inputs; snapshot checks pre-hand `depthtex2` to reject nearer hand depth |

Opaque snapshots contain pre-fog radiance, matched depth and a direct-light share. Layer ownership keeps the optical solve from replacing ambiguous transparent mixtures. Current water effects operate in linear HDR. The final pass applies exposure and display encoding once. [Water data, dimensions and lifetime](docs/WATER_PIPELINE.zh-CN.md)

## Project location and Iris testing

Active worktree: **`D:/MinecraftShaders/MyShader-pcf-kernels`**.
Shared Git repository: `D:/MinecraftShaders/MyShader`. Historical projects and
branches are retained; automated development does not merge into main.

The existing `C:/Users/Wang/AppData/Roaming.minecraft/shaderpacks/MyShader` junction
still points to the separate original `D:/MinecraftShaders/MyShader` worktree.
It does not load this checkout. These milestones change no junction or Minecraft
profile. The proposed separate D: test instance has not been created.

An Iris pack exposes `shaders` at its root. Use this actual development pack in a
separate D: test profile for integration checks;
[test-profile notes](docs/MILESTONE_6_BENCHMARK.md) describe the setup.
Selecting the old `MyShader` entry does not test this branch.

The graphics programs use GLSL 3.30 compatibility. Optional spectral compute uses GLSL 4.30 with Iris custom images. Recent contracts were
inspected at Iris commit `99d855970316329f2e0e42ac2b79ef763cb77cc3`
(Iris 1.10.5 / Minecraft 1.21.11 source). Local vanilla 1.21.11 assets were read
to check leaf IDs and grass model roots. The earlier Iris 1.10.5 check transformed 28 graphics program pairs and four compute programs for tests on Intel Iris Xe. Two frames of the spectral fields matched the untransformed compute output component by component. In-world appearance, FPS and translucent draw order still need observation in the game. [Iris transformation and driver results](docs/validation/WATER_IRIS_PATCH.json) · [Eight selectable presets on Intel Iris Xe](docs/validation/WATER_AURORA_PROFILES_GPU.json) · [Menu selection in Iris](docs/validation/WATER_IRIS_PROFILE_MENU.json)

The [stepped-bed checks](docs/WATER_STEPPED.md) compare first hits with independent solid geometry, test thin occluders and include paired driver timings. The original [Moonlit Inlet checks](docs/WATER_INLET.md) cover [81 menu transitions](docs/validation/WATER_INLET_MENU.json), [Iris program comparisons](docs/validation/WATER_INLET_IRIS.json), [active texture samplers](docs/validation/WATER_INLET_SAMPLERS.json) and [nine cove renders](docs/validation/WATER_INLET.json).

## Validation and limits

Run from this D: checkout:

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --compiler C:/VulkanSDK/1.4.363.0/Bin/glslangValidator.exe
python -B tools/compile_glsl.py --profiles-only --compiler C:/VulkanSDK/1.4.363.0/Bin/glslangValidator.exe
python -B tools/validate_gpu.py --cxx C:/msys64/ucrt64/bin/g++.exe --suite screen-reflections
python -B tools/validate_gpu.py --cxx C:/msys64/ucrt64/bin/g++.exe --suite water-debug
python -B tools/validate_gpu.py --cxx C:/msys64/ucrt64/bin/g++.exe --suite water-transport
python -B tools/benchmark_water.py --cxx C:/msys64/ucrt64/bin/g++.exe
git diff --check
```

The first command compares the live rendering paths with the previous water release
and checks the current pass routing, menus and test world. Its optional historical
replay runs the original numerical suite on its pinned Git tree. The second
command compiles the actual checkout with an installed offline compiler. The optional Windows native tool
builds a hidden OpenGL harness with installed MinGW. It never downloads dependencies
or launches Minecraft. Generated inputs, binaries and compiler temporary files
stay on the project drive and are removed after the run.

To exercise the installed Iris GLSL and properties preprocessors without opening a
world, run `python -B tools/validate_iris_water.py --iris-jar PATH --slf4j-jar PATH`
with the local Iris 1.10.5 mod and SLF4J API jars and JDK 21 on PATH.

Run `python -B tools/validate_gpu.py --help` for the current suite list. Focused checks include `water-refraction`, `water-caustics`, `water-temporal`, `water-underwater`, `water-materials`, `water-surf-glow` and the capability-specific `water-fft`.
Use `--report docs/validation/NEW_NAME.json` to retain a new result; existing
reports are never overwritten. Synthetic rendering covers bloom, water normals,
final color, water-depth color, foliage math and celestial glow. Foliage wrappers exercise the
shared displacement and clip functions, without native chunk attributes or
geometry/shadow rasterization. Celestial checks also execute the actual sky pair
with synthetic stage identifiers; this checks source branching without Iris's
actual enum injection or sky meshes. Snapshot checks use simultaneous mixed-format
render targets and compare the actual deferred output against pinned M19 source.
They do not execute Iris's buffer flipping. Filtered-wave checks execute actual
screen derivatives across synthetic fields and compare original/off/zero actual
water-fragment output with W1. The tool does not run Iris's patcher or reproduce
Minecraft's resource binding, draw scheduling or world rendering.

User-confirmed Minecraft evidence is retained in [M3A](docs/MILESTONE_3A.md) and
[M3B](docs/MILESTONE_3B.md). Newer CPU/offline and native Intel Iris Xe results are
recorded in [M15](docs/MILESTONE_15.md) and [M16](docs/MILESTONE_16.md).
[M17](docs/MILESTONE_17.md) records settings checks;
[M18](docs/MILESTONE_18.md) records foliage evidence;
[M19](docs/MILESTONE_19.md) records celestial-glow evidence;
[W1](docs/WATER_01_SNAPSHOT.md) records water-snapshot evidence and limits. Synthetic GPU success
does not establish that the latest branch passed Minecraft testing. Tool duration
is not a GPU-performance benchmark.

## Learning notes and source map

| Topic | Notes |
|---|---|
| Historical deferred lighting | [M2 preserved README](docs/MILESTONE_2.md) |
| Shadow mapping and filtering | [M3A](docs/MILESTONE_3A.md), [M3B](docs/MILESTONE_3B.md), [M4](docs/MILESTONE_4.md), [M5](docs/MILESTONE_5.md) |
| Receiver bias | [M6](docs/MILESTONE_6.md) / [中文](docs/MILESTONE_6.zh-CN.md) |
| Fantasy palette | [M7](docs/MILESTONE_7.md) / [中文](docs/MILESTONE_7.zh-CN.md) |
| Linear light and HDR | [M8](docs/MILESTONE_8.md) / [中文](docs/MILESTONE_8.zh-CN.md) |
| Atmosphere | [M9](docs/MILESTONE_9.md) / [中文](docs/MILESTONE_9.zh-CN.md) |
| Bloom | [M10](docs/MILESTONE_10.md) / [中文](docs/MILESTONE_10.zh-CN.md) |
| Aurora | [M11](docs/MILESTONE_11.md) / [中文](docs/MILESTONE_11.zh-CN.md) |
| Native clouds | [M12](docs/MILESTONE_12.md) / [中文](docs/MILESTONE_12.zh-CN.md) |
| Water color and reflection | [M13](docs/MILESTONE_13.md) / [中文](docs/MILESTONE_13.zh-CN.md) |
| Wave normals | [M14](docs/MILESTONE_14.md) / [中文](docs/MILESTONE_14.zh-CN.md) |
| Native GPU checks | [M15](docs/MILESTONE_15.md) / [中文](docs/MILESTONE_15.zh-CN.md) |
| Water depth color | [M16](docs/MILESTONE_16.md) / [中文](docs/MILESTONE_16.zh-CN.md) |
| Settings and profiles | [M17](docs/MILESTONE_17.md) / [中文](docs/MILESTONE_17.zh-CN.md) |
| Foliage and shared shadow motion | [M18](docs/MILESTONE_18.md) / [中文](docs/MILESTONE_18.zh-CN.md) |
| Angular sun/moon glow | [M19](docs/MILESTONE_19.md) / [中文](docs/MILESTONE_19.zh-CN.md) |
| Water specialization and all-view criteria | [Water roadmap](docs/WATER_ROADMAP.md) / [中文](docs/WATER_ROADMAP.zh-CN.md) |
| Optical water transport | [M1 optics](docs/WATER_M1_OPTICS.md) / [中文](docs/WATER_M1_OPTICS.zh-CN.md) |
| Matched scene/depth capture | [W1](docs/WATER_01_SNAPSHOT.md) / [中文](docs/WATER_01_SNAPSHOT.zh-CN.md) |

`shaders/` contains 28 graphics program pairs, four optional compute programs and the pack configuration. Shared code/settings live
in `shaders/lib/`, native geometry helpers in `shaders/lib/geometry/`, translations
in `shaders/lang/`, optional validation tools in `tools/`, and learning notes and
retained evidence in `docs/`.

Base-330 by Balint supplied the original geometry foundation:
[upstream Base-330](https://github.com/shaderLABS/Base-330).
Its [Unlicense](LICENSE) is retained. Iris references accompany the relevant
equations and interface contracts in the learning notes.

[Validated planar refraction](docs/WATER_M3_PLANAR.md) · [水面折射与三视角对照](docs/WATER_M3_PLANAR.zh-CN.md)

[Animated currents and water contact](docs/WATER_CURRENTS.md) · [河流、瀑布和涉水涟漪](docs/WATER_CURRENTS.zh-CN.md)

[Foam, sun and moon glints](docs/WATER_M5_FOAM.md) · [岸边泡沫与日月高光](docs/WATER_M5_FOAM.zh-CN.md)

[Water-bed caustics, settings and optical model](docs/WATER_M4_CAUSTICS.md) · [中文水底焦散图解](docs/WATER_M4_CAUSTICS.zh-CN.md) · [Driver comparison](docs/validation/WATER_CAUSTIC_WAVES_views.png)

[Underwater transmission and total internal reflection](docs/WATER_M3B_UNDERWATER.md) · [水下斯涅尔视窗与出水边界](docs/WATER_M3B_UNDERWATER.zh-CN.md)
