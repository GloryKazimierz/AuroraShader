# 日光与波峰 · Daylight on the inlet

[逐度对照 · Angle viewer](water-balance.html) · [上一轮 · Earlier study](WATER_WIND.md)

| 原风纹版 · Ripples | 补亮波峰两侧 · Balanced highlights |
| --- | --- |
| ![调整前](images/balance-baseline-35.png) | ![调整后](images/balance-candidate-35.png) |

35° 太阳高度下，水面亮点的中心已经够亮，周围却偏暗。把全部反光乘上更大的系数，最亮的地方容易变成一团白色。现在，补偿主要落在亮点两侧。保留低太阳角度的处理，月光、阴影偏移、折射和水面采集不动。使用 **Water / Coastal (Medium)** 或更高的水体预设即可观察。

The two images use the same synthetic inlet, 12° camera pitch and 16° solar bearing. The pack renders water, sky, screen reflections, bloom and final display. Shadows are off in this fixture. In the linear scene only 9,959 water pixels changed. Bloom can spread the difference into neighboring display pixels. [Inlet report](validation/WATER_BALANCE_INLET.json)

## 原理 · Model

[高光合成](../shaders/lib/water_glint.glsl)先取风纹分走一部分坡度后剩余的粗糙度平方占比 `r`。用扰动后的法线计算半角偏差，令 `u = tan²(θh) / α²`。极亮点中心的偏差为零，向外逐渐增加。

```text
w = (1 − r) × smoothstep(0.43, 0.60, sin(sun elevation))
scale = r + w × u × (0.8 + 0.1 × u)
```

The radial Beckmann slope density in this coordinate is exp(−u). Its first two moments are 1 and 2. The added polynomial averages to 1 under this density and vanishes at u = 0. At full strength the scaled density integrates to r + (1 − r) = 1 before visibility, Fresnel, masking and the far-tail cutoff. The derivative of the scaled exponential has the sign of `w(0.8 − 0.6u − 0.1u²) − r`. The four short waves leave at least 0.001678 / 0.0036 of the original width squared, which keeps this expression negative.

该公式只约束坡度分布的指数部分。补偿会增加有效宽度，实际反光还受观察方向、菲涅尔、遮蔽和光源影响。宽视野内的积分只能描述这个机位看到的光，无法证明整个水面能量守恒。

## 实测 · Measurements

| 同一测试条件 · Paired observations | 原风纹版 · Before | 补偿版 · After |
| --- | ---: | ---: |
| 35° 六个时刻，50° × 50° 窗口线性 RGB 角积分均值 | 0.08597 | 0.13274 |
| 各时刻线性红通道峰值的均值 | 2.09 | 2.19 |
| 35° 分散采样 17 次，中央显示红通道均值 | 156.24 | 188.38 |
| 同组波峰明暗差 · Absolute crest detail | 9.09 | 7.25 |
| 30° 连续 12 帧的红通道满值面积均值 | 3.55% | 4.54% |
| 35° 连续 12 帧相邻红通道最大变化 | 23 | 20 |

[角积分](validation/WATER_BALANCE_ENERGY.json)与[早期无风纹版](validation/WATER_WIND_ENERGY.json)的六个时刻对齐。相对于无风纹版，原风纹版保留 65.6%，本轮达到 101.3%。[17 次取样](validation/WATER_BALANCE_PHASES.json)中每次的光带中心都更亮。代价是明暗差变小，过渡角度的满值面积略增。

[One-degree sweep](validation/WATER_BALANCE_SWEEP.json) · The camera follows the sun from 21° to 45° at fixed time. It sees different points of the wave field. The 21–25° images are byte-identical between versions. The largest increase in clipped area at a single angle was 1.08 percentage points at 30°. In the [motion sequences](validation/WATER_BALANCE_MOTION.json), each angle uses twelve samples at 30 Hz. The peak registered shift at fixed time was 1/255. [Controls](validation/WATER_BALANCE_CONTROLS.json) include invalid receivers, caves, rain, moonlight, switches and synthetic FFT moments at two wave strengths.

[Iris 1.10.5](validation/WATER_BALANCE_IRIS.json) · Each revision passed 76 program links. Only the 17 detailed glint fragment programs changed. The 10 compute readbacks match. Local Intel Iris Xe tests use constructed inputs. Live Minecraft movement, performance and appearance on other hardware remain unverified. 尚未进行游戏内实测。

## 复现 · Reproduction

Run from the repository root using fresh output directories. The comparison uses `158be03` as its reference. 每项测试单独输出报告。MSVC 环境也可使用 `python -B tools/run_water_cache_msvc.py $GLHeaders balance` 加相同参数。

```powershell
foreach ($study in 'sweep','motion','phases','energy','inlet','controls') {
    python -B tools/validate_gpu_water_balance.py --study $study --output "../balance-$study"
}
python -B tools/validate_iris_water_patch.py --water-balance --iris-jar $IrisJar --report docs/validation/local-balance.json
python -B tools/export_water_studies.py ../water-studies.html
```
