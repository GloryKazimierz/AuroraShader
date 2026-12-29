# 溪流的方向与低角度阳光 · Stream direction and low sunlight

**水面 / 极光海岸**、**水面 / 焦散（极致）** 和 **Water / Coastal (Medium)** 都使用这两项改动。找一段斜着流过台阶的浅溪，顺着水看水纹，再把视角贴近水面迎着落日。这里关注的是纹理变淡与亮斑闪断两个不同的问题。

Follow a diagonal stream, then lower the camera and look toward a sunset. The current affects the **captured normal**. Sun and moon glints are evaluated later in **composite1**. These changes share the existing water settings and add no render targets, allocations, passes or shader options.

## 形状保留下来，强度却丢了 · Shape and strength

![原生水流法线对照 · Following a 1 to 3 stream](validation/WATER_SLOPE.png)

相机每秒沿坡面水平移动 1.28 格。上排来自[上一版](WATER_DIAGONAL.md)，下排是新算法。颜色表示开启水流带来的法线变化。旧版半秒后仍有 0.967 的形状相似度，但水纹强度只剩 47.09%。新版分别为 0.99985 和 99.98%。仅凭相似度无法判断水纹有没有变淡。

The X and Z travel components here are in a 1 to 3 ratio. Each panel subtracts the matching current-off normal at the same instant. RMS measures the magnitude of that difference. A cosine similarity of one could still describe a ripple reduced to half strength. The 12 draws use a single color scale. Both revisions have identical current-off output and preserve water depth. [Capture data](validation/WATER_SLOPE_CAPTURE.json)

[水流函数](../shaders/lib/water_flow.glsl)用水平流速小分量与大分量的比值选取相邻方向，在每个八分圆内加入 1∶3、2∶3 和 1∶1 三个方向。最接近正轴的区间平滑接回原轴向水纹。每个方向沿用整数周期，相邻三角形共用相位。方向间的插值在首尾各 10% 用二次曲线，在中间用直线，既限制峰值变化，又避免接点突然变速。

The flow model blends fixed headings derived from the downhill direction. The reference grade is √2/8. Quantizing the temporal harmonics of shared directions preserves the clock loop. Two earlier interpolation trials failed the existing 0.004 angular limit at 0.00676 and 0.00433. The final ramp measured 0.00362 at its steepest sampled step, versus 0.00114 for the previous release. Turning sensitivity has increased. Axial streams, flat water, vertical falls, distant filtering and the hour wrap passed the separate controls.

![水纹与高光曲线 · Worst tracking by heading and the display edge](validation/WATER_SLOPE_CURVES.svg)

左图取每个方向四次跟踪中最低的相似度。右图展示法线刚好转向相机时，高光对最终颜色的影响。The left chart takes the weakest of four tracks at each heading. The right chart samples glint on minus off near the view tangent at a 2.3° downward pitch.

| [方向测试 · 72 headings × 4 starting times](validation/WATER_SLOPE_ANGLES.json) | 旧版 / Before | 新版 / After |
| --- | ---: | ---: |
| 顺流比原地和逆流更接近起始图案 / Downhill wins | 275/288 | 288/288 |
| 最低相似度 / Minimum similarity | −0.033 | 0.783 |
| 相似度第 10 百分位 / Similarity p10 | 0.664 | 0.966 |
| 半秒后强度比中位数 / Half-second RMS ratio, median | 79.02% | 97.40% |
| 半秒后强度比第 10 百分位 / RMS ratio p10 | 53.59% | 81.91% |

每次跟踪以当时的强度为起点。若统一用零秒当基准，最弱的一组只剩 41.4%，出现在 80°、起始时刻 17.375 秒。这个现象仍需观察。The median ratio above uses the start of each interval. Against the time-zero field the weakest endpoint still reached only 41.4% at 80° with a 17.375 s start. All probes use one grade. The water mesh, block simulation and foam transport are unchanged.

## 为什么贴着水面时会闪 · A highlight at the view tangent

水面仍然可见时，小波纹的法线可能转到视线背面。原来的微表面遮蔽函数在这个位置趋近零，但反射公式的分母也趋近零，所以高光可以从很亮直接变成零。[高光合成](../shaders/lib/water_glint.glsl)现在让最后一小段亮度平滑消退，并把过渡宽度限制在水平水面视角余弦的一半以内，尽量保留地平线上的反光。

The [Beckmann model](../shaders/lib/water_glint_model.glsl) retains its reciprocity. A separate view-side visibility factor squares a smooth transition over the final 0.020 of the normal-view dot product, capped for low viewing angles. The square matters because even a tiny fraction of a bright HDR glint can be visible after tone mapping.

| [视角与模型 / View and model](validation/WATER_SLOPE_EDGE.json) | 最大显示差值变化 / Peak display step | 原 HDR 峰值保留 / Peak retained |
| --- | ---: | ---: |
| 1.5° 解析波 / Analytic | 0.421 → 0.092 | 88.0% |
| 2.3° 解析波 / Analytic | 0.430 → 0.066 | 96.4% |
| 3.0° 解析波 / Analytic | 0.460 → 0.061 | 94.1% |
| 2.3° 频谱波 / Spectral | 0.430 → 0.066 | 96.4% |

每组扫描 309 个法线值，计算开关高光的最大 RGB 通道差，再比较相邻采样之间的变化。它衡量视线边界的突变，不能直接作为游戏闪烁帧数。使用同色水底并额外绘制四列边界像素，排除了棋盘底色和屏幕边缘混合的影响。四组关闭高光的背景变化均为零。

Each sweep compares neighboring samples in a narrow crop, including extra samples near the cutoff. These are spatial steps, not frame-to-frame statistics. The synthetic spectral case supplies moment data. It does not execute a live ocean in Minecraft. Flat-water, disabled and front-facing controls matched byte for byte. [FFT height guard](validation/WATER_SLOPE_FFT_GATE.json) · [Sun, rain, moon and foam](validation/WATER_SLOPE_GLINTS.json) · [Wakes and rain](validation/WATER_SLOPE_MOTION.json) · [Iris patch and link](validation/WATER_SLOPE_IRIS.json)

## 成本与边界 · Cost and limits

在 320 × 180 的合成斜坡上对比水面采集。每个坡向、每个版本各测 64 次，交错顺序为 ABBA 和 BAAB，计时后的法线读回必须与普通绘制一致。下表单位为微秒，依次给出中位数和第 10 至 90 百分位范围。

[GPU timing](validation/WATER_SLOPE_TIMING.json) covers a single 320 × 180 water capture on the Intel Iris Xe with the production fragment shader and a synthetic plane vertex shader. The timer excludes compilation, transfers, glint resolution and all other passes. Each cell shows the median and the p10–p90 range in microseconds. These samples do not predict game FPS.

| X ∶ Z | 旧版 / Before (µs) | 新版 / After (µs) |
| --- | ---: | ---: |
| 1:3 | 388.39 (243.36–414.70) | 401.91 (251.94–426.40) |
| 1:6 | 348.71 (265.41–452.45) | 395.02 (274.40–464.72) |

两组采集耗时的中位数分别增加了 13.52 和 46.31 微秒。各组分位区间相交，这次测试无法确定其他场景下的开销。The medians increased by 13.52 and 46.31 µs. The ranges overlap. These results cover two planes on one machine.

仍需在游戏中核对不同坡度交界、瀑布顶部、洞穴水池、雨中斜流和贴近水面时的黄昏反光。此处的图为本机 Intel Iris Xe 原生 OpenGL 合成测试。Minecraft、Iris 的实际调度、世界中透明物体排序、真实帧率和其他显卡尚未确认。Real Iris scheduling, mixed transparent surfaces, other GPUs and world performance remain unverified.

## 复现 · Reproduce

沿用[岸线测试环境](WATER_SHORE_SCALE.md)。OLD_SHADERS 指向 `727a98a056f19b5111f7eafff55c8d36e1570dba` 导出的 shaders 目录。Use the archived shader directory from the preceding revision, a full Git checkout and fresh output paths on the project drive.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_angles.py --baseline $env:OLD_SHADERS --report angles.json
python -B tools/render_water_diagonal.py --asymmetric --baseline $env:OLD_SHADERS --report capture.json --plate stream.png
python -B tools/validate_gpu_water_glint_edge.py --baseline $env:OLD_SHADERS --report glint.json
python -B tools/plot_water_slope.py angles.json glint.json curves.svg
python -B tools/validate_gpu_fft_glint_gate.py --report gate.json
python -B tools/validate_gpu.py --suite water-motion --report motion.json
python -B tools/validate_gpu.py --suite water-glints --report sky.json
python -B tools/validate_iris_water_patch.py --water-slope --reference 727a98a056f19b5111f7eafff55c8d36e1570dba --iris-jar $env:IRIS_JAR --report iris.json
python -B tools/benchmark_water_current.py --baseline $env:OLD_SHADERS --report timing.json
```
