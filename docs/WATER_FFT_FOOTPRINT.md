# 水面为何会随镜头闪动 · Why a still lake can flicker

> 本文记录当时的实现。[远浪更新](WATER_SWELL.md)已把 12 对长波接入正式管线。The [integrated swell](WATER_SWELL.md) now preserves the long subset of the 64 m tile.

[中文](#水面上的一行像素) · [English](#one-row-of-water) · [Reproduce / 复现](#reproduce)

## 水面上的一行像素

**先把时间停在第 17 秒。** 只把画面取样窗口往上移一行，再把两张图的水面位置对齐。检验的关键是，同一片水反射同一轮太阳时，亮度应当保持稳定。然后把窗口放回原位，让时间前进 0.25 秒。此时波浪应该真的在动。

下图每组上排为 [8b5ab3e](https://github.com/GloryKazimierz/AuroraShader/commit/8b5ab3e4f2f496ab680a0c50dd3f6e73b3480496)，下排为改进版。前三列依次是起始画面、平移对齐后、时间推进后。右侧两列分别显示平移造成的法线角度和显示颜色误差。越暗，误差越小。只比较同一列，两个误差图的标尺不同。

![贴水视角的固定时间与运动对照 · Low camera, still time and moving waves](validation/WATER_FFT_PLANE_LOW.png)

![俯看远处湖面的裁片 · High camera, distant water crop](validation/WATER_FFT_PLANE_HIGH.png)

| 眼高 / Eye height | 平移后变色像素 / Pan Δ RGB8 | 平移法线角均方根 / Normal RMS (mrad) | 显示误差 / Display RMS (0–255) | 时间推进后变色像素 / Motion Δ RGB8 |
| --- | ---: | ---: | ---: | ---: |
| [1.62 m](validation/WATER_FFT_PLANE_LOW.json) | 572 → 0 | 1.600161 → 0.00000468 | 0.776305 → 0.000103 | 3,134 → 3,130 |
| [64 m](validation/WATER_FFT_PLANE_HIGH.json) | 1,987 → 0 | 0.339138 → 0.00000410 | 0.179286 → 0.000165 | 8,380 → 8,364 |

每个机位有 22,932 对重叠像素，深度逐位一致。RGB8 计数先将最终颜色截到 0–1，再逐通道四舍五入到 0–255，任一通道不同就计为一个像素。较小的浮点差异仍可在均方根误差里看到。测试在 Intel Iris Xe 上离屏执行，使用单层水平网格、均匀底色、4° 的太阳和固定曝光，关闭泡沫、屏幕空间反射、云倒影与后期泛光，以便分辨问题来源。图中的橙色光带只用来检查高光。

### 原因与修复

显卡通常在 2 × 2 的像素组里估计屏幕导数。看向地平线时，离眼睛越远，一行像素对应的水面距离越长。同一水点如果从一组的上行换到下一组的下行，估算时就会换一个相邻点。两层频谱波分别在每像素 0.375–0.75 米和 2–4 米时逐渐淡出。这几段距离对误差特别敏感。高光还要估计未显示出来的波纹能量，旧算法另取单侧邻点，可能和可见波纹使用不同的宽度。

现在，水平面按像素两端的半像素射线求宽度。水面采集用这个宽度决定保留多少波纹，高光用同一公式把滤掉的坡度能量转成粗糙度。水平判断使用光栅器提供的倒数裁剪坐标 `gl_FragCoord.w`，减轻远处深度量化造成的假斜坡。流水和瀑布方向仍取原始导数。水平面上的交互涟漪也能读到新的宽度。合成阶段只知道扰动后的法线，无法还原每个斜面的原始坡度。对高于视点的倾斜水面，保留旧的水平高光拒绝条件。

在 **Water / Aurora Coast** 或 **Water / Caustics (Ultra)** 上使用。需要启用波纹、表面细节与双尺度频谱波，且显卡和 Iris 支持计算着色器及自定义图像。没有增加开关、缓冲区、历史帧或纹理读取。多出的工作是每像素的几何运算。下文给出了分阶段的显卡计时。

## One row of water

Freeze the waves at 17 seconds, shift the crop up by one row and realign the overlapping rays. Now hold the camera still and advance time to 17.25 seconds. The first comparison isolates sampling error. The second checks that waves still move. In each plate the top row shows the baseline and the bottom row shows the new code. Read across for start, registered pan, later frame, normal error and display error. The two heat maps use separate scales. Darker means less change.

Both cameras use a level, off-axis 256 × 96 crop of a 1920 × 1080 projection. The vertical fields of view are 60° and 70°. Each pair has 22,932 bit-identical depth matches after trimming the border. RGB8 counts pixels with any changed channel after clamping and rounding. Small floating-point differences remain. The test uses native OpenGL on Intel Iris Xe, a uniform background, a planar mesh, one CPU alpha blend, a 4° sun and a fixed display transform. It runs the pack’s compute chain, water capture, optical resolve and final shader. Foam, screen-space reflections, reflected clouds and bloom are disabled for isolation.

### Geometry shared by capture and glints

Screen derivatives depend on the neighboring lane in a 2 × 2 pixel group. A row near the horizon covers more world space than the row below it. Moving a fixed point between lanes therefore changes its estimated footprint. This affects both spectral fades, particularly between 0.375 and 0.75 metres per pixel for the short band and between 2 and 4 for the long band. The old glint estimate used a separate forward difference.

Let **P** be the camera-relative point rotated into world axes. Let **s** be a half-pixel step at the same view depth along either screen axis. A horizontal plane through **P** intersects the two rays at

```text
q = s.y / P.y
A = (P + s) / (1 + q)
B = (P − s) / (1 − q)
(A − B).xz = 2 (s.xz − q P.xz) / (1 − q²)
```

The [shared function](../shaders/lib/water_fft_footprint.glsl) evaluates the last expression directly to avoid subtracting two large positions. It accepts small matrix inversion residuals. A real inverse in the low-camera test contains a residual of about 1.11 × 10⁻¹⁶. An exact-zero check silently switched the fix off. Unsupported projections, near-horizon intersections and invalid spans retain the caller’s fallback.

[Capture](../shaders/lib/geometry/lit_fragment.glsl) uses reciprocal clip W to classify horizontal sheets without differencing quantized depth. It keeps the original derivatives for currents and waterfall directions. The centered width also reaches interactive ripples on flat sheets. [Glints](../shaders/lib/water_glint.glsl) use the same horizontal model for unresolved slope power. The resolve lacks an unperturbed slope for tilted sheets. A point above eye level cannot acquire a horizontal glint. The change adds geometry arithmetic without additional texture reads, history or buffers. It leaves the spectrum, two fade intervals, wave speed and strength controls intact.

### 离屏计时 · GPU cost of the low camera crop

| 阶段 / Pass | 基准 / Baseline, μs | 改进版 / Centered, μs | 中位差 / Difference, μs |
| --- | ---: | ---: | ---: |
| 水面采集 / `gbuffers_water` | 77.272 | 104.416 | +27.144 |
| 合成 / `composite1` | 96.486 | 89.544 | −6.942 |

[原始读数 / Raw queries](validation/WATER_FFT_PLANE_TIMER.json) · [计时程序 / Timer](../tools/benchmark_fft_lake_pan.py)

在同一块 256 × 96 的低空水面上按旧、新、新、旧的顺序分别绘制。每批预热 6 次、计时 25 次，每个版本每阶段各取 50 次的中位数。计时绘制的输出与普通绘制逐字节一致。水面采集的额外成本在两批都能观察到，合成阶段的耗时下降只抵消了其中一部分。显卡与其他进程共享，且两个阶段分别计时，不能把这组结果乘以分辨率推算游戏帧率。

These are separate OpenGL elapsed-time queries on a shared Intel Iris Xe. Each pass used four batches in old, new, new, old order. Each batch used six warm-ups and 25 measurements. The table shows medians across 50 queries per version per pass. Timed and ordinary output bytes matched. Both capture batches cost more. Each resolve consumed its own capture. The test excludes compute, post-processing, transfers and host time. A whole frame with varying water coverage still needs a game measurement.

### Checks and limits · 证据与边界

- [Four independent ray hits / 四射线求交](validation/WATER_FFT_PLANE_RAYS.json) — 412 valid pixels across five cameras, including underwater, roll, off-axis and ultrawide views. Maximum relative span error below 0.000001. Ten invalid cases take the fallback.
- [Inclined surface / 倾斜水面](validation/WATER_FFT_PLANE_GATE.json) — 165 above-eye samples had zero glint response on a 9.7° slope. Removing the guard in memory reproduced the leak. All 924 below-eye samples matched the unguarded result.
- [Compile and bypass / 编译与旁路](validation/WATER_FFT_PLANE_GLSL.json) — 91 checks, 54 exact preprocessed comparisons with the spectral path disabled. The historical validator also checks two current fragment signatures before replaying the 187 archived comparisons.
- [Iris 1.10.5 profiles / Iris 档位](validation/WATER_FFT_PLANE_IRIS_PROFILES.json) — 13 programs per revision. Only the Aurora Coast and Ultra capture and resolve fragments changed. Coastal, the missing-image fallback, shadow and compute outputs matched. Two frames of compute readback matched before and after Iris transformation. 这项测试使用本机 Iris 的代码转换器与驱动链接，未运行游戏。
- [Full Iris matrix / 全量检查](validation/WATER_FFT_PLANE_IRIS_ALL.json) — 120 programs per revision, including 116 native graphics links and four compute programs. Across the full settings matrix, 43 variants changed and all changes were confined to the water capture or resolve fragment. 每版分批链接，保留整套配置。变动只涉及水面采集与合成的片元阶段。
- [Native water / 原生波场](validation/WATER_FFT_PLANE_GPU.json) — Eight frames compared with an independent discrete Fourier transform. Maximum full-field error was 0.0000131. The camera anchor and disabled-feature fallbacks matched exactly.

**游戏内尚待验证。** 在浅滩看低角度的日光，先冻结浪速，缓慢上下转动镜头，再恢复浪速。飞高后重复，最后从低处仰看流水坡面。留意降雨、方块交界、玻璃和水叠加的情况。这里仅隔离了像素分组误差。相机真的移动时，视线、深度、反射方向和遮挡也会改变。两个频段仍按各自最短波长整层淡出，远处较长的波纹仍有保留空间。

**Minecraft runtime and frame cost remain unverified.** Try a low sun with wave speed at zero, gently tilt the camera, restore wave motion and repeat from altitude. Check an uphill flow from below and look for changes at rain ripples, block edges and overlapping glass. A real camera move changes visibility and reflection angles. The controlled crop measures row dependence only. Whole-band fades still discard longer waves that might be resolvable in the distance.

[后续离屏实验，保留 12 对远景长波 · Offscreen experiment with 12 pairs of longer waves](WATER_FFT_FAR_BANDS.md)

## Reproduce

Use a fresh output folder under this checkout. Export the baseline from Git onto the same drive. The commands below use PowerShell with Python, Git, a C++ compiler, Java, glslangValidator and the project’s Windows OpenGL harness. Set `$iris` to your installed Iris jar. Run from the repository root.

```powershell
$ref = '8b5ab3e4f2f496ab680a0c50dd3f6e73b3480496'
$out = 'fft-check-' + [guid]::NewGuid().ToString('N')
New-Item -ItemType Directory -Path $out | Out-Null
git archive --format=zip --output="$out/base.zip" $ref shaders
Expand-Archive -LiteralPath "$out/base.zip" -DestinationPath "$out/base"
$base = "$out/base/shaders"
python -B tools/validate_gpu_fft_footprint.py --report "$out/rays.json"
python -B tools/validate_gpu_fft_glint_gate.py --report "$out/gate.json"
python -B tools/validate_gpu_fft_lake_pan.py --baseline $base --report "$out/low.json" --plate "$out/low.png"
python -B tools/validate_gpu_fft_lake_pan.py --high-altitude --baseline $base --report "$out/high.json" --plate "$out/high.png"
python -B tools/validate_water_fft_integration.py --compiler glslangValidator --baseline $base --report "$out/glsl.json"
python -B tools/benchmark_fft_lake_pan.py --baseline $base --report "$out/timer.json"
python -B tools/validate_gpu.py --suite water-fft --report "$out/gpu.json"
python -B tools/validate_iris_water_patch.py --fft-footprint --iris-jar $iris --reference $ref --report "$out/iris.json"
python -B tools/validate_iris_water_patch.py --link-workers 3 --iris-jar $iris --reference $ref --report "$out/all.json"
python -B tools/validate.py --historical
```
