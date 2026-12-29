# 从水下看天空 · Looking up through water

![日光、暮色和极光在平静水面和波纹中的折射。Sky through flat and rippled water.](images/water-window.png)

同一位置，水下 1.35 米。上排是平面，下排只改水面法线。右侧极光的亮带被波纹折弯，水面边界也会跟着起伏。图中使用 126° 垂直视场角，取画面中间相同区域。用这个超广角是为了在一张图里看见更多接近临界角的方向。周围的蓝绿色是测试场景给定的底色。

These are OpenGL readbacks from controlled inputs. Both rows use the production tile pass, underwater resolve and final display mapping. The lower row uses analytical ripples on the same plane. The crops isolate changes in transmitted light. They do not measure displacement or represent Minecraft screenshots.

**在游戏里观察**　选择 **Water / Aurora Coast**，从开阔水域向北仰望。可以对比晴夜、雨天和桥下，再缓慢浮到水面。High 和 Ultra 也能透出天空。极光跟随已有的水面极光选项。关闭水下光学、屏幕空间反射或自定义天空都会关闭这条路径。水面上方的配色和默认预设保持不变。

**Where to look**　Start in open water with **Water / Aurora Coast**, face north and tilt upward. Compare a dry night with rain, move under a bridge, then approach the surface slowly. High and Ultra also admit sky. Ribbons follow the existing water aurora option. Underwater optics, screen reflections, the Aurora sky and independent buffer blending must be enabled. The preview uses no reflection contribution to isolate transmission.

## 为什么有一扇窗 · Why the sky fits in a window

从水里向上看，空气中的整个半球会被压进一个圆锥。平静水面的半角约为 `asin(1 / 1.333) ≈ 48.6°`。一旦超过这个角度，光线发生全内反射。波纹改变的是每个像素的局部法线，同一方向在相邻两处可能分别看到天空和水下反射。

Snell’s law maps a small underwater angle to a wider angle in air. A real sky has no finite receiver depth. Previously a transmitted ray could see an opaque beam, but a ray through the clear gap beside it kept the input color. The new path projects the refracted **direction** using homogeneous W of zero. This locates the vanishing point without inventing a ceiling or choosing a fake sky distance.

| 阶段 / Stage | 证据与用途 / Evidence and purpose |
| --- | --- |
| [Sky](../shaders/lib/geometry/sky_fragment.glsl) | 一次真实背景绘制在 8 号附件留下字节标记。Only a single background draw with the matching additive bytes qualifies. |
| [Deferred](../shaders/deferred.fsh) | 两份深度都为空且无不透明表面时，9 号附件用 `−2` 表示天空，`−1` 仍是未知。The light fraction remains in [0, 1] for geometry. Attachments 5 and 6 stay empty for clear sky. |
| [Water](../shaders/lib/water_sky_witness.glsl) | 水面写入后重新检查深度、法线、天光与覆盖次数。Each direction needs one visible top exit, enough local skylight and no opaque or overlapping record. |
| [Composite](../shaders/composite.fsh) | 水下复用 11 号附件的 8×8 分块，存高度范围和反向 Z/W。Above water, Ultra keeps its original bed intervals. No frame history. |
| [Resolve](../shaders/lib/water_sky_transmission.glsl) | 只有透射光线没有命中物体且没有判为遮挡或无效时，才尝试天空。Rebuild sky light along the air ray. Apply the existing index ratio, water absorption, scattering, Fresnel and near-plane fade. |

**为什么洞里不会随便冒出天空**　直线的起点、终点和中间经过的像素都要有证据。整块都可信且水位差在 1.5 厘米以内，就跨过该块。混合块按像素检查，避免桥沿旁的空隙一起消失。恰好穿过角点时，两条轴要同时移动。只要有一小段真正进入了被遮挡的像素，即使小到屏幕坐标舍入后看不出来，仍应检查它。修正后用穿越时间确认落在哪一格。

**Coverage limits**　This is a screen-space subset of the physical window. With a narrow field of view, its outline can inherit the shape of the viewport. An off-screen sky direction, unsupported overlay, missing sky draw, uncertain water level or exhausted traversal budget retains the input. The last eight screen pixels fade. The 64/128 step options bound sky span to 512/1024 pixels per axis, fading over its last quarter. At most 64 individual cell tests are allowed in mixed tiles. The independent opaque depth acceleration switch controls attachment 10.

这条路径没有补画屏幕外的几何、云层、星点或日月纹理。薄遮挡物、低视场角、透明物排序和模组改变天空绘制顺序时，仍可能看到边界或回退。若游戏没有在水下绘制可识别的天空背景，这项效果会保持原色。实际存档中的显示和帧率尚未确认。

## 验证记录 · Evidence

- [显卡读回 / Native readback](validation/WATER_WINDOW.json) covers 393,329 pixels across five projections and depths. The independent double-precision model classified 140,271 as sky, 78,902 as total internal reflection and 174,156 as outside the viewport. Maximum absolute linear RGB error was below 0.000066. Every forbidden or off-screen air ray preserved the input in this transmission-only test.
- 另有 18 次采集绘制、20 组开关与遮挡对照和 8 组角点微测。旧版与新版对没有标记的天空、实体横梁和贴近水面的斜视场景逐像素一致。混合分块逐像素走查与整块跳过在同一片净空中给出相同结果。
- [Iris 1.10.5 / Minecraft 1.21.11](validation/WATER_WINDOW_IRIS.json) compares 35 programs per revision, including both basic sky vertex layouts. Only 17 selected fragment stages changed. Linking and FFT readbacks are offline checks. Minecraft world rendering and real frame order remain unobserved.
- [采样器 / Samplers](validation/WATER_WINDOW_SAMPLERS.json) records driver-active names. The resolve uses 9 on Medium, 11 on High, 16 on Aurora Coast and 20 on Ultra. The test GPU exposes 32 units. Hardware limits and units reserved by Iris can reduce the usable budget.
- [海岸与极致档 / Full profile draws](validation/WATER_WINDOW_PROFILES.json) use the complete sampler sets. Dry land and water without skylight stay protected in the surf test. Two above-water snapshots show moving reflected ribbons and actual SSR hits. The second Ultra frame reused 28 foam samples. Both Ultra frames preserved all 576 foreground overlay pixels.

## 时间花在哪里 · GPU cost

在 Intel Iris Xe 上轮换绘制新旧版本。640×360 的合成测试水池，水深 1 米，垂直视场角 70°，关闭反射贡献以单测透射。两阶段中位数之和增加约 **0.794 毫秒**。这组实验中，新增分块的开销略高于着色阶段的增量。

| Pass | Before | With sky | Difference |
| --- | ---: | ---: | ---: |
| `composite` | skipped | 0.419 ms | +0.419 ms |
| `composite1` | 5.026 ms | 5.401 ms | +0.375 ms |

[GPU timer queries](validation/WATER_WINDOW_COST.json) cover 64 resolve samples per revision and 50 tile samples. Timed readbacks matched untimed results. These medians exclude the early sky and deferred work, driver compilation, uploads and all other frame passes. The difference is specific to this fixture and device. Individual timing distributions overlap. It cannot predict game FPS.

本页的数据对应 `9cb6d45`。后续的[近水面全内反射修正](WATER_INTERNAL_EDGE.md)单独验证了同一斜视场景中恢复的 82 个像素。天空透射图保持一致。

The figures on this page were recorded at `9cb6d45`. Use that revision for the original sky comparison. The later [internal reflection fix](WATER_INTERNAL_EDGE.md) checks the recovered grazing rays separately and retains the same sky gallery.

## 复现方法 · Reproduction

Use a fresh output location. Extract the `shaders` directory from Git revision `0689ff4` into a separate reference folder. The Windows examples assume a MinGW compiler on PATH and Python with native Windows support. The MSVC adapter also supports `window` and `window-cost`.

```powershell
python -B tools/validate.py
python -B tools/validate_gpu_water_window.py --baseline ../reference/shaders --plate ../window.png --report ../window.json
python -B tools/benchmark_water_window.py --baseline ../reference/shaders --report ../timing.json
python -B tools/validate_iris_water_patch.py --water-window --reference 0689ff45a68f0494b7b55c932245457500971203 --iris-jar $IrisJar --report docs/validation/LOCAL_WINDOW_IRIS.json
```

普通校验会对照 187 组已固定的历史签名并检查 64 种共享分块调度。额外运行 `tools/validate_iris_water.py` 时，将本机 Iris 和 SLF4J 文件分别传给 `--iris-jar` 与 `--slf4j-jar`。此版本通过了 764 组片元配置和 874 组设置解析，其中包含 128 种新的分块组合。示例中的 `$IrisJar` 是本机 Iris 文件路径。
