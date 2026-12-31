# 月映湾 · Moonlit Inlet

> 本页记录初版月映湾（`40657f2`）。当前版本的折射默认选「台阶水底」。要重现本页对照，可将折射改回「可信水平水池」。见[新版折射与三种视角](WATER_STEPPED.md)。
>
> These results document the original planar preset at `40657f2`. The current version uses [Stepped Bed](WATER_STEPPED.md). Use that earlier revision to rerun the exact historical commands below.

![月下木屋、林岸与水面的极光。A GPU render of the synthetic inlet.](images/water-inlet.png)

在 Iris 的光影包设置首页选择 **水面 / 月映湾**。建议先在晴朗的夜晚站到离水面一两格高的岸边，向北看，让一盏灯或一扇亮窗出现在对岸。沿岸移动时，观察灯光在水里是否会被波纹分开，远处的绿色极光是否和天空来自同一方向。

**Water / Moonlit Inlet** pairs the teal and violet sky with darker water and warm shoreline reflections. The preset is available throughout the day. It inherits the two wave bands, camera-biome color, waterfall ripples and luminous foam from Aurora Coast. The default remains Balanced. Existing presets retain their definitions.

## 同一片水 · One view, two presets

| Aurora Coast · 极光海岸 | Moonlit Inlet · 月映湾 |
| --- | --- |
| ![Baseline with untouched controls](images/water-inlet-coast.png) | ![Inlet with a shallow shelf](images/water-inlet-shelf.png) |

两张图都是第 17 秒。看左边的灯、窗户下方断开的光带和前景水下的浅台。两版使用相同的地形、相机、月光和波谱。对照从原始选项默认值开始，避免前一个预设留下的手动数值干扰结果。

| Control | Aurora Coast from defaults | Moonlit Inlet | Why |
| --- | ---: | ---: | --- |
| 反射追踪 · Base steps | 64 | 128 | Allow longer traces before the step limit |
| 折射 · Refraction | 0 | 1 | Bend the view onto a verified flat bed |
| 反射强度 · Reflection strength | 0.35 | 0.75 | Make visible shoreline lights easier to read |
| 波强 · Wave strength | 0.6 | 1.0 | Break up straight edges in the reflection |
| 清澈度 · Clarity | 1.0 | 0.5 | Attenuate distant bed detail faster |
| 极光过滤 · Ribbon filter | 0 | 1 | Integrate fine reflected bands where the normal varies |

**切换提示。** Iris 只写入目标预设列出的选项。从月映湾切回极光海岸后，步数和折射会复原。反射强度、波强、清澈度和极光过滤会保留月映湾的值。要还原图左从默认值开始的效果，可把这四项依次调回 **0.35、0.6、1.0、关闭**。若之前自定义过这些选项，请使用自己原来的数值。

Iris keeps the last four artistic values when switching away. The table shows the factory values for recreating the comparison. Selecting Moonlit Inlet explicitly sets all six controls. Other profiles still preserve manual artistic choices.

## 怎样知道是水面在起作用？ · Isolating the effects

![Second wave sample over the same shelf](images/water-inlet-later.png)

上图是第 24 秒的同一机位。光影程序先算出两组不同尺度的波浪，用水面法线改变反射方向。屏幕里能找到的木屋和码头有实际深度。光线离开可用场景后，符合天空条件的路径可以取到同一套极光。隐藏在岸后的物体不会凭空出现在倒影中。

### 木屋的灯照进水里了吗？ · Isolate the light

| 正常反射 · With window radiance | 单独移除反射来源 · Window radiance muted |
| --- | --- |
| ![Window light on the water](images/water-inlet.png) | ![Lit cabin, window source muted in the reflection input](images/water-inlet-no-window.png) |

| 只屏蔽码头灯 · Lamp muted | 只缩短追踪距离 · 64 base steps |
| --- | --- |
| ![Pier light stays on while its reflection is muted](images/water-inlet-no-lamp.png) | ![All lights with the shorter trace](images/water-inlet-64.png) |

盯住木屋下方的水面。四张图中窗户本身都亮着，水面法线、深度、曝光也相同。右上图只把反射用的不透明场景快照里 594 个窗户像素的颜色清零。单独测试码头灯时，恢复窗户，只屏蔽 48 个灯具像素。右下图恢复两组光源，只把基础反射步数从 128 步降回 64 步。看码头右侧和右岸下方，较短的光线更容易在找到岸边前就耗尽步数。

The [source controls](validation/WATER_INLET_LIGHTS.json) change only the RGB values of an above-water source in `colortex5`. We keep its depth so the ray still meets the same object. The unmodified result repeats the rocky inlet render byte for byte. Muting the windows changes 261 HDR pixels and 325 display pixels. Muting only the lamp changes 61 HDR pixels and 102 display pixels. With both sources restored, reducing only the base reflection budget from 128 to 64 changes 8,043 HDR pixels and 7,789 display pixels. The result is specific to this camera and resolution.

### 换个角度看 · Same scene, different angles

| 水平视线 · Level | 向下 12° · Looking down |
| --- | --- |
| ![Moonlit Inlet at a level pitch](images/water-inlet-level.png) | ![Moonlit Inlet looking down twelve degrees](images/water-inlet-down.png) |

这两张图固定了相机位置和第 17 秒的波面。每个角度都重新计算地形遮挡、水面覆盖和入射方向，再重复一次只屏蔽窗光的对照。[不同角度的完整记录](validation/WATER_INLET_ANGLES.json)包含各自的水面像素数、窗户像素数和成像差异。

| 俯角 · Pitch | 可见水面像素 · Water | 屏蔽反射窗光后变化的线性像素 · HDR | 显示像素 · Display |
| ---: | ---: | ---: | ---: |
| 0° | 60,879 | 271 | 321 |
| 2° | 64,216 | 261 | 325 |
| 12° | 80,129 | 247 | 305 |

Changing pitch moves the same water across the pixel grid and changes how far a reflected ray can travel on screen. These are independent spatial checks. A smooth pan and a run through a real Minecraft save are still needed for a temporal stability test.

## 为什么不让整片石床都弯曲？ · Which paths can bend?

平坦浅台上的水面和水底可以各用一个高度表示。程序按水面法线和折射率算出入水方向，投到水底。沿途每个 8 × 8 分块都要能证明这条路径成立，落点还要通过邻域深度、表面归属和水位检查。水底有台阶时，一个分块中可能同时出现台阶顶和侧面。继续套用同一个高度会把石阶后面的颜色拉到前面。

**Validated Planar** keeps the original transmitted view wherever it cannot verify a path. The waves, absorption and reflections still operate. **Planar + Strict128 (Experimental)** can also follow a bent ray in screen space, rechecking local geometry until a hit, a rejection or the step limit. It costs more, particularly when the bed is irregular. It remains a manual option. Neither path can recover hidden scenery.

| 同机位对照 · Compared with Moonlit Inlet | 线性输出变化像素 · HDR | 最终输出变化像素 · Display |
| --- | ---: | ---: |
| 极光海岸 · Coast | 64,216 | 62,933 |
| 关闭折射 · Refraction off | 4,448 | 4,448 |
| 逐步追踪 · Strict128 | 2,376 | 2,363 |
| 关闭极光倒影 · No reflected ribbons | 46,088 | 45,299 |
| 第 24 秒 · Later | 98,372 | 92,628 |
| 石床关闭折射 · Rocks, refraction off | 0 | 0 |
| 石床逐步追踪 · Rocks, Strict128 | 193 | 180 |

前四个对照和第 24 秒的画面都带浅台。最后两行移除浅台，使用页首的起伏石床。HDR 统计整帧中水体合成后的差异，合成时逐像素检查了非水区域与透明度。最终画面包含辉光扩散，时间对照也包含天空变化。数字反映变化的范围，不能衡量画质或稳定性。

在该机位的石床上，实验性步进改变了 180 个最终像素。逐像素取红、绿、蓝三个通道中最大的绝对差值，只有 3 个像素超过 3 个八位色阶。保留平面验证作为月映湾的默认方案，可以避免让整片水为极少的可见差异支付额外的步进开销。这里没有测两种方案的耗时差。

The [render records](validation/WATER_INLET.json) include hashes for all nine outputs. [Without reflected aurora](images/water-inlet-no-ribbons.png) isolates the sky contribution at 17 seconds. The cabin still has a reflection because it is visible to the screen-space ray.

## 验证范围 · What was exercised

- The 512 × 288 scene uses a 78° vertical field of view and an eye 1.8 metres above water. The primary comparison uses a 2° downward pitch. The terrain, cabin lights, overhead opaque depth, material coverage and plane vertex adapter are authored. The pack supplies the sky, two FFT wave bands, water fragment capture, reflection and refraction bounds, water shading, bloom and final display. The input front depth comes from the water record. These are single-layer GPU fixtures.
- The [Iris menu check](validation/WATER_INLET_MENU.json) covers all 81 pairs, including all 64 original transitions, and checks the four retained values. The [Iris 1.10.5 transformation run](validation/WATER_INLET_IRIS.json) compares 52 graphics and four compute links per tree. The reference uses the six choices by hand. All 56 transformed sources match their paired versions, including the 16 Inlet checks. The comparison also covers paths with custom images and compute unavailable and with per-buffer blending disabled.
- The [Intel Iris Xe sampler run](validation/WATER_INLET_SAMPLERS.json) found 12 active samplers in water capture for both presets. The tile pass uses eight in Inlet and seven in Coast. Both water resolves use 16. Iris can reserve additional units. A separate standalone matrix compiled and linked 504 combinations across nine presets.

**实机边界。** 此处没有在 Minecraft 存档中测试透明物体排序、相机过水线、水下全反射或帧率。合成场景把水面记录直接用作前层深度，无法复现不同绘制顺序产生的深度冲突。长距离反射和极光过滤也会增加计算量。建议在相同视角对比白天、晴夜、暴雨、近水面和洞穴，观察明暗交界与岸边是否闪烁，单独记录整帧时间。

## 复现 · Reproduce

Use fresh output paths in the D-drive checkout. The render needs the native C++ harness and a GPU with compute support. The Iris programs here were checked with the in-process MSVC runner. The standalone entry point below can also use the MinGW harness. Replace `IRIS_JAR` with the local Iris 1.10.5 jar for Minecraft 1.21.11 and `BASE_SHADERS` with the `shaders` directory at `39b7b43`. The comparison tools need the repository's Java, native compiler and shader validation toolchain.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --profiles-only
python -B tools/water_inlet_scene.py
python -B tools/render_water_inlet.py --output D:/MinecraftShaders/inlet-check
python -B tools/render_water_inlet.py --lights --output D:/MinecraftShaders/inlet-lights
python -B tools/render_water_inlet.py --angles --output D:/MinecraftShaders/inlet-angles
python -B tools/validate_water_sampler_budget.py --artistic-pair --report docs/validation/new-samplers.json
python -B tools/validate_iris_water_menu.py --reference-shaders BASE_SHADERS --iris-jar IRIS_JAR --report docs/validation/new-menu.json
python -B tools/validate_iris_water_patch.py --water-inlet --reference 39b7b43 --iris-jar IRIS_JAR --report docs/validation/new-iris.json
```

[Scene geometry](../tools/water_inlet_scene.py) · [Render and comparisons](../tools/render_water_inlet.py) · [折射实现](../shaders/lib/water_refraction_tiles.glsl) · [水管线](WATER_PIPELINE.zh-CN.md)
