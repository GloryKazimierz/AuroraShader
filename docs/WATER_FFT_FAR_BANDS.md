# 远处的水为什么突然变平？ · Where did the swell go?

> 本文记录当时的实现。[远浪更新](WATER_SWELL.md)已把 12 对长波接入正式管线。The [integrated swell](WATER_SWELL.md) now preserves the long subset of the 64 m tile.

**实验记录。** 这份研究使用与游戏包相同的种子和时钟，单独重建了 12 对长波。实验时的游戏包使用已经验证的[中心像素投影](WATER_FFT_FOOTPRINT.md)和原有的两个频段。实验没有改变玩家设置或游戏内计算图。

## 一个像素能看见多长的波？

湖面上，同样一行像素在远处可以覆盖几米。当前算法按每层最短波长统一淡出。长波层波长约 8 到 32 米，在每像素 2 米处开始淡出，达到 4 米时整层为零。沿视线看，一条 8 米波此时只有两个采样点，确实容易闪烁。一条 24 米波却还有六个点。一起淡出也会丢掉这条较长的波。

![16 个朝向下的长波坡度能量。灰色虚线为逐频率参考，橙色为当前算法，青色为实验模型。](validation/WATER_FFT_FAR_BANDS.svg)

| 水面宽度 / Pixel span | 当前层 / Current | 分离长波 / Split | 逐频率参考 / Per-mode reference |
| ---: | ---: | ---: | ---: |
| 3 m/px | 24.24% | 57.13% | 92.70% |
| 4 m/px | 0% | 43.86% | 83.99% |
| 6 m/px | 0% | 36.26% | 64.80% |
| 8 m/px | 0% | 6.31% | 47.75% |

数值是原长波层平均坡度平方的保留比例。模型使用 1.62 米眼高、1080p、60° 垂直视场，覆盖 16 个朝向和 600 秒循环的平均能量。参考曲线先用像素范围内的平均值，去掉任意屏幕方向上超过每像素半个周期的分量，再按每条波单独柔和淡出。曲线描述的量与屏幕亮度不同。

把整层的淡出阈值直接延长，代价是重新引入过细的波。按 16 米最短波长来处理完整长波层时，在每像素 6 米处仍有约 1.73% 的原层功率来自超过采样上限的主频。实验挑出 12 对共轭分量，最短波长约 20.24 米，淡出范围相应变为每像素 5.06 到 10.12 米。按画面行数加权，在每像素 4 至 10 米之间，相对于逐频率柔和参考的坡度均方误差降低约 50%。仍有双线性插值的重建误差，特别是贴近地平线时。

## Preserving phase and glint energy

This is a research fixture. The filter at `983975e` faded the entire long cascade between 2 and 4 metres per pixel. The table measures mean squared slope relative to raw long-band power, before strength scaling and the artistic slope cap. The reference applies pixel-box averaging, a per-axis Nyquist gate and a soft taper for each projected frequency. The CPU calculation uses the deterministic loop mean and 16 headings. It does not measure a change in brightness or FPS.

The experiment selects the 12 conjugate frequency pairs satisfying `4 < nx² + nz² ≤ 10` on the 64 m tile. Their shortest wavelength is `64 / √10` metres. A whole-layer stretch to a 16 m cutoff left 1.73% of raw long-band power above Nyquist at 6 m/px. The split keeps that primary leakage at zero for the sampled cases. Bilinear reconstruction still has residual image energy. Across 4–10 m/px, the row-weighted slope MSE fell 49.99% against the smooth reference, and 44.47% against a hard limit with box averaging.

Let **F** be the full long-wave gradient and **L** its low-frequency subset on the same grid. Both are sampled at the same position and time. If **a** is the original weight and **b** is the low-band weight, then

```text
gradient = a F + (b − a) L
retained power = a² R(F) + (b² − a²) R(L)
```

Here **R** is the spatial mean squared slope at the chosen bilinear sampling phase. The full field already contains the low waves. Adding another copy would amplify nearby water. Treating the two samples as independent would give the glint the wrong roughness. At close range the two weights are equal, so the extra term vanishes.

低频项已经包含在整层波谱里。近处两个权重相同，新增项为零。远处只补回两者之间的差值。高光也要扣除重复计算的能量，否则即使波纹方向对了，太阳亮带的宽度仍会变错。

## 独立验证 · Independent checks

The native test first runs the ordinary seven-image graph. A second run masks only the long cascade in a temporary copy of `begin`. It uses the same seeds and phases. At 0, 17 and 113 seconds the short cascade matched exactly. Maximum isolated slope error against a direct Fourier transform was 2.28 × 10⁻⁷ on Intel Iris Xe. CPU mixing of the GPU fields at three bilinear phases and seven footprints agreed with the retained-power expression within 1.15 × 10⁻¹⁰. Dropping the cross term raised the maximum error to 5.24 × 10⁻⁴.

[CPU study](validation/WATER_FFT_FAR_BANDS.json) · [Native field readback](validation/WATER_FFT_FAR_GPU.json)

## 离屏湖面对照实验 · Offscreen material trial

![同一片湖面的两种频谱过滤方法，左为第 17 秒，右为第 17.25 秒。](validation/WATER_FFT_FAR_TRIAL.png)

上排是目前的游戏着色器，下排是离屏实验。眼睛离水 12 米，太阳仰角 4°。两排都把相同的水平水面网格送入原生 OpenGL。画面顶部是最远的水域。实验工具在临时程序里修改法线采样和高光能量两处计算，复用同一套场景、透视投影与最终颜色变换。

观察亮带顶端的边缘。统计只取每像素覆盖至少 4.5 米的远处水面，共 2,772 个像素。时间推进 0.25 秒，当前版的远景法线保持平直，高光粗糙度仍可随时间变化，56 个像素的显示颜色发生变化。实验版的波纹使法线角均方根变化达到 4.68 毫弧度，变色像素增至 267 个。两版固定时间、平移并对齐一行后，RGB8 变色像素均为零。两版的水面深度相同。

The top row uses the current filter. The lower row uses temporary capture and resolve variants. Compare the two columns, a quarter second apart. The far region starts at 4.5 metres per pixel. It contains 2,772 samples inside the crop. The current far normals did not move, although glint roughness can vary with time. The experiment produced 4.68 mrad RMS normal motion. After rounding the display to RGB8, 56 pixels changed over time in the current version and 267 in the experiment. A registered one-row pan at fixed time changed zero RGB8 pixels in either version. This single camera cannot establish temporal stability across a whole world.

[Material readback](validation/WATER_FFT_FAR_TRIAL.json) · [Native trial](../tools/render_fft_far_trial.py)

这个版本仍需把两次显卡计算的结果在 CPU 端拼到同一张图。进入游戏管线前，必须解决单帧资源分配和同步，还要检查焦散、泡沫、雨滴、不同视角和不同显卡的效果。离屏试验没有跑 Minecraft，没有测长波扩展的实际帧时间。

The experiment runs the compute graph twice, assembles an enlarged atlas on the CPU and draws modified test shaders. Production integration still needs a single-frame resource plan, agreement with caustic and foam consumers, checks during real motion and a time budget. The prototype has no Iris runtime or gameplay performance result.

## 复现 · Reproduce

Use fresh file names in an existing folder on the project drive. The optional `--full` CPU report includes every tested cutoff and grid size. The native checks use the project’s Windows OpenGL test harness and a C++ compiler.

```powershell
python -B tools/evaluate_fft_far_bands.py --report far-summary.json
python -B tools/evaluate_fft_far_bands.py --full --report far-all.json
python -B tools/validate_gpu_fft_far_bands.py --report far-gpu.json
python -B tools/render_fft_far_trial.py --report far-trial.json --plate far-trial.png
```
