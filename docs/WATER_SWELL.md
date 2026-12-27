# 低太阳下的远浪 · Distant swell in low sunlight

选 **Water / Aurora Coast** 或 **Water / Caustics (Ultra)**，找一片开阔水面。把视线移到夕阳倒影的最远端。近处的细纹消失后，橙色亮带的两侧仍应随长浪缓慢收放。关掉频谱波，或在缺少计算着色器或自定义图像支持时，仍走原来的回退路径。

Try **Water / Aurora Coast** or **Water / Caustics (Ultra)**. Follow the sun’s reflection toward the horizon. Fine ripples should disappear first, leaving slower bends in the edges of the bright streak. The existing fallback still applies with spectral waves disabled or either required Iris feature unavailable.

![两列相隔四分之一秒，依次为旧版、独立参照、新版 · Old, reference and integrated waves 250 ms apart](validation/WATER_SWELL_MATERIAL.png)

这是 Intel Iris Xe 原生 OpenGL 渲染的合成湖面局部放大图。眼高 12 米，视野 60°，太阳高度 4°。每个像素覆盖至少 4.5 米的区域共有 2,772 个采样点。固定机位过 0.25 秒，8 位 RGB 发生变化的像素从旧版的 **56** 增加到新版的 **267**。这表示保留下来的运动量，无法直接说明画面是否更漂亮。固定时间只移动一行再对齐，两版均为 **0** 个变色像素。

This is a magnified native OpenGL crop of a synthetic lake on Intel Iris Xe. Eye height is 12 m, vertical FOV is 60° and the sun is 4° high. Across 2,772 pixels sampling at least 4.5 m each, **56 → 267** rounded RGB8 values changed after 250 ms. This counts motion. With time frozen and a one-row viewport shift registered back into place, both versions changed **zero** pixels. [Measurements](validation/WATER_SWELL_MATERIAL.json)

## 怎么从一片浪里取出远浪 · Keeping the phase intact

1. [旧版](WATER_FFT_FOOTPRINT.md)按短波的采样要求逐层淡出。64 米波场在每像素 2 至 4 米之间整体退出，连 20 米以上的起伏也一起消失。
2. [独立实验](WATER_FFT_FAR_BANDS.md)找到了 12 对可保留的共轭频率。新版直接从同一帧的波谱取系数，位置、时钟、随机种子都和近处一致。在约 5.06 至 10.12 米每像素之间，最后的长波也平滑退出。
3. 长波已经在完整波场里。若完整场为 F，子集为 L，权重分别为 a、b，坡度取 **aF + (b − a)L**。同一条波始终只有 b 倍强度。高光也要跟着算，保留的平均平方坡度为 **a²R(F) + (b² − a²)R(L)**。这里 R 包含双线性采样损失，结果是限幅前的全局估算。

The 64 m tile used to fade as a unit between 2 and 4 m per pixel. Its shortest waves need that cutoff. Twelve conjugate pairs with `4 < nx² + ny² ≤ 10` have wavelengths of at least 64/√10 m. Their own fade runs from about 5.06 to 10.12 m per pixel. Reusing their coefficients keeps phase, position and time continuous.

Let F denote the full tile and L the long subset. Apply the two weights as **aF + (b − a)L** so the shared modes have amplitude b. For glints retain **a²R(F) + (b² − a²)R(L)**, where R is mean squared slope after bilinear filtering. Squaring the difference alone would omit the cross term. This estimate precedes the artistic slope cap.

| 阶段 / Stage | 变化 / Change |
| --- | --- |
| [begin](../shaders/begin.csh) | 保留中心频率及功率 / Save central coefficients and power in the 3 × 66 moment atlas. |
| [begin1](../shaders/begin1.csh) | 两层原始输出不变 / Write the original tiles in columns 0–127. |
| [begin2](../shaders/begin2.csh) | 3 组归约，64 组逐行重建 / Three reductions and 64 row groups fill the statistics and columns 128–191. |
| [权重 / Weights](../shaders/lib/water_fft_filter.glsl) | [法线 / Normals](../shaders/lib/water_fft_sample.glsl) 与 [高光 / Glints](../shaders/lib/water_fft_dynamics.glsl) 使用同一组阈值 / Shared fade thresholds. |

仍是两层波谱，额外保存其中一段。七张计算图像共 592,992 字节，比原来多 66,592 字节。没有新增计算阶段、采样器、历史缓冲或用户开关。水面几何、漂移和泡沫的位移场保持原样。

The two spectra now share an extra filtered tile. Seven compute images occupy 592,992 bytes in total, an increase of 66,592 bytes. Pass count, sampler count, history, settings, geometry and the displacement fields for transport and foam are unchanged.

## 对照与限制 · Evidence and limits

- [独立频谱 / Spectral oracle](validation/WATER_SWELL_BAND.json) · 0、17、113 秒的最大坡度向量误差为 2.32 × 10⁻⁷ 以内。The largest slope difference from a separate masked inverse FFT was below 2.77 × 10⁻⁸. The integrated and two-run reference images matched after RGB8 rounding on all three views.
- [八帧原生计算 / Eight native frames](validation/WATER_SWELL_GPU.json) · [斜面高光 / Inclined glint guard](validation/WATER_SWELL_GATE.json) · [1.62 m](validation/WATER_SWELL_LOW.json) · [64 m](validation/WATER_SWELL_HIGH.json). 两机位各 22,932 个对齐像素保持 RGB8 不变。The low and high checks retain the earlier pre-centering comparison against `8b5ab3e`. The three-row plate above compares directly to `983975e`.
- [计算 / Compute](validation/WATER_SWELL_COMPUTE_TIME.json) · 交替测两版各 100 帧，三次计算调度合计中位数 0.08154 → 0.08544 ms，P95 为 0.09225 → 0.09927 ms。[256 × 96 局部计时 / Crop timing](validation/WATER_SWELL_DRAW_TIME.json) · Capture 105.01 → 105.09 µs, resolve 89.83 → 92.66 µs. Shared GPU, SSR, foam and bloom off for this crop. Treat small differences as indicative.
- [GLSL](validation/WATER_SWELL_GLSL.json) · 91 次编译与 54 项关闭路径比对。 [Iris 1.10.5](validation/WATER_SWELL_IRIS.json) · 每版 120 个程序，另有 [13 个预设专项对照 / focused profiles](validation/WATER_SWELL_IRIS_PROFILES.json). Local transformation and driver linking cover real pack sources with a test host.

Minecraft 内的图像绑定、实际帧率、其他显卡与真实海岸观感仍待确认。实机回归时，在同一地点冻结游戏时间，缓慢抬头、横移，再切到夜间检查月光和极光。游戏时间暂停时动画计时器可能仍在运行，应以离线固定时钟对照判断细小闪动。

In-game scheduling, bindings, FPS, other GPUs and the appearance of real coastlines remain unverified. At a fixed sun angle, tilt up slowly and strafe, then check the moon and ribbons at night. Freezing daylight can leave the wave clock running. Use the fixed-clock captures to isolate small sampling changes.

![夜景回归 · Ribbons off, on and sixfold display difference](validation/WATER_SWELL_COAST.png)

[极光海岸夜景回归](validation/WATER_SWELL_COAST.json)用一个带障碍物的测试水池。左列关闭极光倒影，中列开启，右列放大差异六倍。两帧各有 40,609 个非水像素在光学合成中原样保留。This separate compatibility fixture uses a plane vertex and authored opaque shadow map. The two frames recorded 1,716 and 1,739 screen-space reflection hits. It tests the night preset as a whole. Use the daylight comparison to isolate distant swell.

## 复现 · Reproduce

在项目根目录运行，输出路径须为空。需要完整 Git 历史、Python、g++、glslangValidator 和支持计算着色器的 Windows OpenGL 驱动。将 IRIS_JAR 指向本机安装的 Iris。Run from a full checkout with fresh output paths, Python, g++, glslangValidator, a compute-capable Windows OpenGL driver and IRIS_JAR pointing to the installed mod.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu.py --suite water-fft --report fft-check.json
python -B tools/validate_gpu_fft_far_bands.py --report band-check.json
python -B tools/render_fft_far_trial.py --report swell-check.json --plate swell-check.png
python -B tools/render_water_ribbon_coast.py --cxx g++ --report coast-check.json --plate coast-check.png
python -B tools/validate_iris_water_patch.py --reference 983975e659b16c7329af5b982f3a496951ca3349 --iris-jar $env:IRIS_JAR --report iris-check.json
```
