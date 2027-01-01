# 风过水面 · Wind on water

[逐帧对照和八倍慢放 · Step through the frames](water-wind.html) · [GPU](validation/WATER_WIND_GPU.json) · [海湾 · Inlet](validation/WATER_WIND_LAKE.json) · [云影 · Clouds](validation/WATER_WIND_CLOUDS.json) · [Iris](validation/WATER_WIND_IRIS.json) · [计时 · Timings](validation/WATER_WIND_COST.json)

| 25° · 旧版 / Previous | 25° · 风纹 / Ripples |
| --- | --- |
| ![旧版高光 · Previous highlight](images/solar-candidate-25.png) | ![风中的反光 · Wind on water](images/wind-candidate-25.png) |

## 从一条光带到移动的光斑

[上一版](WATER_SUNSET.md)压低了贴近地平线的阳光。太阳升高后，水面上还是容易出现一整块白光。水面上相邻的小斜坡朝向不同，有的刚好把阳光送到眼睛里，有的朝向岸边。把这些坡度全部归入粗糙度，细节就会平均掉。

现在，启用水体光学、天体高光、波纹和水面细节时，近处的太阳反光会显示四组短波。两组波长约 74 厘米，两组约 43 厘米。短波固定在世界坐标里，随原有波速和强度变化。设为静止时，风纹会停在水面上。太阳或视线太贴近水面时，效果逐渐消退。雨越大，风纹越弱。满雨、月光、零波幅和关闭细节保留原有表现。

[高光合成](../shaders/lib/water_glint.glsl)只对直射阳光叠加短波坡度。天空倒影、岸边的窗光、折射、水面几何和阴影偏移仍用原始数据。近处看得清的波从粗糙度里扣除，远处看不清的波仍留在粗糙度里。现有 FFT 和解析水面共用这套处理，没有新增纹理、缓冲区或历史帧。

## What the shader resolves

The four modes in [the ripple helper](../shaders/lib/water_sun_ripples.glsl) use two perpendicular pairs of wave vectors. Integer modes repeat over 128 m. The phase wraps at 200 s at normal speed, including the 3,600 s clock rollover. Position uses the integer camera anchor and a separate fractional position. Filtering uses twice the projected pixel span to give the nonlinear highlight more room to fade near its sampling limit.

A sinusoid of slope amplitude **A** contributes **A² / 2** to mean squared slope. Only the filtered amplitude counts. Four modes at peak amplitude 0.031 remove at most 0.001922 from the original dry roughness squared of 0.0036. At least 0.001678 remains, above the BRDF cutoff of 0.001. The pre-existing FFT or analytic missing slope variance stays in the calculation.

Narrowing the Beckmann distribution increases its peak. To keep the brightest crests legible, this version multiplies the directional light by the new squared roughness divided by the previous value. **This is an artistic trade-off.** It reduces integrated reflected light. The crest motion is procedural, with a fixed directional spectrum. It does not simulate changing wind or displace the water mesh.

## 画面与运动 · Image and motion

两个对照场景各回答一个问题。上方的合成海湾固定相机和时间，使用高画质水面、天空、屏幕倒影、辉光和最终显示，关闭阴影。下方的独立测试使用平坦的水面和纯色背景，关闭屏幕倒影、阴影及辉光，专门观察高光移动。两种测试都在 Intel Iris Xe 上运行。

The motion test samples 12 frames per angle, spaced 1/30 s apart. A 96 × 144 window uses the projection of a 720p view with a 78° vertical field of view and an eye height of 1.8 m. In the central 64 × 120 area, the table counts red values at 255 and measures the mean absolute difference from the average four rows above and below. A uniform brightness ramp gives zero on this detail measure. These short sequences only measure local changes over a fraction of a second.

| 受控画面 · Isolated test | 15° before | 15° after | 25° before | 25° after |
| --- | ---: | ---: | ---: | ---: |
| 红色饱和面积 · Red at 255 | 38.48% | 27.77% | 16.85% | 9.77% |
| 波峰局部明暗差 · Local crest detail | 4.98 | 26.56 | 1.16 | 22.10 |
| 相邻帧红色差值 P99 · Red step, 99th percentile | 3 | 18 | 3 | 20 |
| 相邻帧红色最大差值 · Peak red step | 4 | 30 | 3 | 29 |
| 时间冻结，取样偏移一行 · Peak registered RGB step | 1 | 1 | 1 | 1 |

第一版细波在 25° 下把饱和面积提高到 25.27%，单帧最大变化达到 73。第二版降低波速和波幅，最大变化降至 33，但饱和面积仍为 25.17%。最后保留较慢的运动，并补偿高光变窄带来的峰值变化。**新版在运动时比旧版有更明显的明暗变化**。固定时间并移动一行投影窗口后，两版对齐区域的单通道最大差值都是 1。

In the full inlet, the 63 × 149 window starting at (277, 139) had 532 → 493 saturated red pixels at 15° and 313 → 105 at 25°. Only water pixels changed in the linear resolve. Post-processing can spread the difference to neighboring pixels. The separate motion comparison above deliberately excludes bloom.

[高太阳角度测试 · Higher sun](validation/WATER_WIND_ANGLES.json)

| 太阳高度 · Elevation | 波峰局部明暗差 · Crest detail | 平均红色通道 · Mean red | 单帧最大红色差值 · Peak red step |
| --- | ---: | ---: | ---: |
| 35° | 0.72 → 10.69 | 209.63 → 147.81 | 2 → 23 |
| 55° | 0.37 → 2.62 | 163.48 → 158.30 | 2 → 15 |
| 75° | 0.36 → 0.83 | 140.34 → 113.64 | 2 → 14 |

同一组波纹随观察角度改变而呈现不同的明暗。三个角度中，两个版本都没有红色通道饱和，固定时间对齐后的最大偏差都是 1。35° 的局部红色通道均值下降最明显，观察时要把光带变暗与细节增多分开判断。

At all three higher elevations, neither build clipped red in the test window. The peak aligned difference at fixed time was one code value in every case. The largest drop in mean red occurred at 35°. The crop follows the reflection and covers only a small part of the water. These measurements cannot tell us the total energy reflected by the whole lake.

## 反光变暗了多少？ · Where did the light go?

在[离线对照](water-wind.html)的特写里选择 **35°**，比较 12 帧的光带。再点下方第 4 和第 10 组柱子。两幅水面都能看见碎光，但红通道均值相差 65.73。只凭这一小段慢放，很难分清反光是向外铺开了，还是整体变暗了。

### 看清波纹 · Local contrast

用中央 64 × 120 像素做判断。取显示红通道中相隔四行的上、中、下三个值 *a*、*b*、*c*。每点计算 `abs(2b − a − c) / (2b + a + c)`，全黑时记零。先逐点计算比例，再对所有像素和帧求均值。均匀放大未饱和的数值时，分子和分母同比放大，比例不变。这个指标与上面的绝对级差互补。

| 12 帧局部对比度 · Contrast | 15° | 25° | 35° | 55° | 75° |
| --- | ---: | ---: | ---: | ---: | ---: |
| 调整前 · Before | 2.08% | 0.35% | 0.19% | 0.11% | 0.13% |
| 风纹版 · Ripples | 11.58% | 9.53% | 4.28% | 0.97% | 0.42% |

At each elevation the camera pitches down to center the reflection. Use the five buttons in the motion study independently of the two inlet views. The percentages below each close-up now show normalized local contrast. Red clipping is listed separately. The per-pixel ratio above cancels a common gain on the displayed samples, subject to rounding and clipping. It cannot remove the influence of tone mapping.

### 取样一整轮 · A full cycle

[17 组同相位数据](validation/WATER_WIND_PHASES.json)以 17.375 秒为起点，在 200 秒里等距取样。两版各自的首张图与 35° 慢放的第一帧逐字节相同。17 组里，新版中央红通道均值都更低，绝对级差和局部对比度都更高。旧版红通道未达满值，新版有两次取样出现满值，累计 25 个像素样本，占 130,560 个样本的 0.019%。

The 17 samples are spaced 200/17 seconds apart. Each harmonic visits 17 distinct phases, though these deterministic samples do not exhaust all possible wave combinations. Mean displayed red fell from **210.13 to 156.24**. The mean absolute crest difference rose from 0.51 to 9.09. The plotted bars are independent observations. Use the 30 Hz strip for motion.

### 调色之前 · Before tone mapping

[宽视野测量](validation/WATER_WIND_ENERGY.json)固定 35° 太阳高度和俯角，把视野扩到 50° × 50°。在同一张采集图上开关直射高光，相减取得线性 RGB。每个像素按覆盖的立体角加权，避免把边缘和中央像素视为等大。六组对照的采集图和关闭高光的图像都与旧版完全一致。

| 线性 RGB 三通道之和的角积分 · Angular integral | 调整前 · Before | 风纹版 · Ripples | 保留比例 · Ratio |
| --- | ---: | ---: | ---: |
| 全窗口 · Whole window | 0.13107 | 0.08597 | 65.59% |
| 原中央角域 · Center | 0.09205 | 0.06045 | 65.67% |
| 其余角域 · Outside center | 0.03902 | 0.02553 | 65.41% |

At samples 1, 4, 7, 10, 13 and 16 the integral fell both inside and outside the central angular region. The outer four rows and columns contributed under 0.001% of the full integral in each draw. The lower central signal cannot be explained by spreading alone. Mean peak linear red actually rose from 1.89 to 2.09.

The wide view uses 192 × 192 samples. It integrates center radiance over each perspective pixel's solid angle. Its central region matches the narrow test in angular bounds, with different pixel footprints. The table compares ratios of means. It measures a finite camera view and uses an unweighted sum of linear RGB channels. It gives neither a hemispherical energy measurement nor a perceptual brightness score.

两版沿用相同水面采集。风纹版用峰值补偿控制碎光过曝，代价在这六个时刻都能量到。此处记录该取舍，未再次调整着色器。

## 验证边界 · Validation

- [独立计算](../tools/wind_oracle.py)覆盖 53,816 个显卡样本，包括旋转视角、跨越大坐标接缝、不同像素宽度、静止波形和时钟回绕。最大坡度误差低于 0.00001。
- [对照测试](../tools/validate_gpu_water_wind.py)分别验证解析波和带 FFT 统计量的合成路径，检查洞穴、无效水层、过期深度、透明度、满雨、月光及关闭选项。FFT 合成测试使用人工提供的有效统计量。另一次 Iris 测试核对实际计算输出。
- The 14° indexed cloud test ran with the original flat control and with detailed waves enabled on both revisions. With wind, the opaque case attenuated 16,329 lit pixels with zero false hits over open cells. Full moon, quarter moon, new moon and shadow controls matched exactly at the same wave settings. 在相同波纹设置下，两版的满月、弦月、新月及完全遮光测试记录完全一致。云层测试分开记录关波纹、旧版开波纹、新版开波纹三组数据。
- The local Iris 1.10.5 patcher for Minecraft 1.21.11 covered 76 programs per build. Only 17 detailed glint fragment programs changed. All 10 compute readbacks matched. The standalone GLSL matrix covered 1,596 combinations. The original M0 replay and earlier water regression checks passed.
- Intel Iris Xe，96 × 144 高光特写，三种角度共 384 次配对绘制计时。15° 和 25° 合成中位数分别为 79.456 → 99.892 µs 和 79.638 → 99.684 µs。5° 关闭风纹时为 69.784 → 72.826 µs，波动范围重叠。低太阳对照使用 15° 俯角，避免天空进入测量区域。These are isolated draw timings on a highlight-heavy crop. The active path added about 20 µs per draw here. The 5° control has overlapping timing ranges. Other GPU work can affect timings. No full-frame estimate is implied.
- **尚未实测**　Minecraft 中的连续游动、真实天气切换、其他显卡和游戏帧率。**Unverified**　Live Minecraft movement, weather transitions, other devices and FPS.

## 复现 · Reproduction

从仓库根目录运行，使用新的输出路径。云影对照中的 `$PreviousShaders` 指向从 `d5bf78e` 解出的 `shaders` 目录。Run from the repository root with the local test toolchain. The comparisons extract the previous shaders from Git commit `d5bf78e`. For the third cloud command set `$PreviousShaders` to that revision’s extracted shaders directory.

```powershell
python -B tools/validate_gpu_water_wind.py --output ..\wind-motion
python -B tools/validate_gpu_water_wind.py --gallery --output ..\wind-lake
python -B tools/validate_gpu_water_wind.py --high-sun --output ..\wind-angles
python -B tools/benchmark_water_wind.py --report ..\wind-draws.json
python -B tools/validate_gpu_cloud_glints.py --report ..\wind-control.json
python -B tools/validate_gpu_cloud_glints.py --wind --report ..\wind-clouds.json
python -B tools/validate_gpu_cloud_glints.py --wind --shaders $PreviousShaders --report ..\wind-reference.json
python -B tools/validate_iris_water_patch.py --water-wind --iris-jar $IrisJar --report docs/validation/local-wind.json
python -B tools/validate.py --historical
python -B tools/export_water_studies.py ..\water-studies.html
```

已配置 x64 MSVC 时，前四条命令也可以写成以下形式。Alternative for the first four commands with x64 MSVC and OpenGL extension headers

```powershell
python -B tools/run_water_cache_msvc.py $GLHeaders wind --output ..\wind-motion-msvc
python -B tools/run_water_cache_msvc.py $GLHeaders wind --gallery --output ..\wind-lake-msvc
python -B tools/run_water_cache_msvc.py $GLHeaders wind --high-sun --output ..\wind-angles-msvc
python -B tools/run_water_cache_msvc.py $GLHeaders wind-cost --report ..\wind-draws-msvc.json
```

分时和宽视野测试各自从 Git 提取 `d5bf78e` 与 `1f8360e`。先创建两个空目录。The paired studies pin both shader trees. Use fresh output directories. The gallery check reads the committed PNG strips and verifies them against the reports and the displayed values.

```powershell
New-Item -ItemType Directory ..\wind-phases, ..\wind-energy
python -B tools/solar_phases.py --report ..\wind-phases\report.json
python -B tools/solar_energy.py --report ..\wind-energy\report.json
python -B tools/validate_wind_gallery.py
```

MSVC 可通过 `tools/run_water_cache_msvc.py $GLHeaders` 后接 `wind-phases` 或 `wind-energy` 调用，报告路径参数相同。For MSVC use the same two suite names and separate output paths.
