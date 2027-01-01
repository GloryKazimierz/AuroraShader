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
