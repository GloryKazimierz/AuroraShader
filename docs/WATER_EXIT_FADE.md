# 从水下靠近水面 · Approaching the surface

![近裁剪距离与光学贡献 / Measured optical weight near the camera](images/water-exit-fade.svg)

上浮时，眼睛还在水里，水面却可能先被相机的近裁剪面切掉。上一版在最后一个可见像素仍计算完整的折射，下一刻直接回到原生水色。仰看一块明亮的天花板时，极小的位移就能引起明显跳色。

A camera can lose the visible exit before the eye reaches the waterline. The last visible fragment used to carry the entire optical correction. The next one had no recorded surface and kept the native background. The chart shows how much of that correction survives. The points are OpenGL measurements. The curves show the expected response.

## 距离怎么量 · Choosing the distance

近裁剪面垂直于相机前向。斜视光线更长，但同一平面上的像素仍会一起被裁剪。比如正上方 5 厘米的一片平面，在画面角落沿视线量可能已超过 6 厘米。用视线长度会让中心先恢复原色，四周还残留折射。因此近裁剪过渡用观察空间的 `-surface.z`，吸收和散射仍用水中实际路径长度。

The shader unprojects the near plane with the inverse projection matrix. Given near distance `n` and axial depth `z`, the coverage is

```glsl
float coverage = smoothstep(0.0, 0.35 * n, z - n);
```

The interval from `n` to `1.35 n` is a tuning choice. For a 5 cm near plane it occupies 1.75 cm. For a 7 cm near plane it occupies 2.45 cm. At 5.875 cm with the first projection the shader retains half of its correction. Both ends have zero slope. A change of projection therefore moves the band automatically.

只调节最后一次与原生颜色混合的权重。Snell 方向、菲涅尔系数、全内反射的物理权重和透明度均不变。全内反射时不会引入禁止的空气透射光线。像素完全被裁掉时没有可观测水面，继续保留原色。

## 对照实验 · Paired measurements

[原始读回 / Native readbacks](validation/WATER_EXIT_FADE.json) 来自真实 `composite1`，用固定输入排除游戏自己切换水色的影响。两次相机位置都在水下，前后相差 0.2 毫米。数值是线性 RGB 三个通道中最大的绝对变化，可以超过 1。

| 近裁面 / Near plane | 相机水深 / Immersion | 旧版 / Before | 新版 / After |
| --- | --- | ---: | ---: |
| 5 cm | 49.9 → 50.1 mm | 1.037590 | 0.0001013 |
| 7 cm | 69.9 → 70.1 mm | 1.033441 | 0.0000515 |

The transmission test uses 16 camera positions, the center ray and four oblique rays, plus three bypasses. An independent calculation applies Snell's law and absorption to a uniformly lit opaque ceiling. The largest channel error is below 4 × 10⁻⁷. Disabling underwater rendering, disabling screen tracing and adding a transparent blocker each preserve the original image exactly.

另测五组斜视池面。对照版有 5,240 个全内反射有效样本，其中 944 个处在 1% 至 99% 的过渡区，4,070 个已经完全可见，后者与旧版逐位相同。其余样本靠近过渡带两端。一组视角没有有效命中，按零命中记录。最大加权误差低于 6 × 10⁻⁸。

[合成耗时 / Paired GPU timings](validation/WATER_EXIT_FADE_COST.json) on Intel Iris Xe 31.0.101.3962. Each version used 64 interleaved queries per scene. Values are median microseconds of `composite1`. The 10th–90th percentile ranges overlap. Other validation was running. The numbers do not predict frame rate.

| 水面状态 / Exit | 尺寸 / Pixels | 旧版 / Before | 新版 / After | 变化像素 / Changed |
| --- | --- | ---: | ---: | ---: |
| 已裁剪 / Clipped | 65 × 49 | 19.21 | 19.14 | 0 |
| 过渡中点 / Midpoint | 65 × 49 | 187.28 | 189.88 | 1019 |
| 完全可见 / Fully visible | 65 × 49 | 177.61 | 180.70 | 0 |
| 水内反射 / Reflection view | 96 × 64 | 190.76 | 192.40 | 508 |

两端的完整图像都与上一版一致。过渡中点只影响实际求得光路的部分，保留透明度。全反射对照是相同机位的新旧比较，五组里有三组实际覆盖过渡带。反射起点偏移、遮挡或缺失的屏幕信息仍可能让斜视光线突然失去目标。

[离线 Iris 检查 / Offline Iris check](validation/WATER_EXIT_FADE_IRIS.json) covers 14 programs per revision. Only the Ultra and Aurora Coast resolve fragments in this matrix changed. The same path is enabled in High. No new texture, frame history or setting is needed. The ten FFT readbacks match. The four standalone GLSL matrices cover 1,457 configurations.

## 边界与复现 · Limits and reproduction

本次只处理已记录的可见出口。水面和前景几何缺失、屏幕外反射以及游戏本身切换水下状态带来的变化仍有局限。没有启用独立的实验性浅水底修正 `WATER_NEARCLIP`。游戏内应在桥下仰视并缓慢浮出水面，再斜看柱子和倒影，分别观察画面中央与四角。尚未在 Minecraft 实机验收。

To reproduce the comparisons on Windows, use an x64 Visual Studio developer shell. Point `$previous` at the exported `shaders` folder from [402408f](https://github.com/GloryKazimierz/AuroraShader/commit/402408f5c3ab56cbbc189d76a8f988d074e47c6a), `$headers` at the Khronos headers and `$results` at a results directory with unused filenames. The last check requires the matching local Iris installation.

```powershell
python -B tools/validate.py
python -B tools/run_water_cache_msvc.py $headers clip-edge --baseline $previous --report "$results/exit.json"
python -B tools/run_water_cache_msvc.py $headers filter-cost --clip --baseline $previous --report "$results/cost.json"
python -B tools/run_water_cache_msvc.py $headers iris --water-clip --reference 402408f5c3ab56cbbc189d76a8f988d074e47c6a --iris-jar $iris --report "$results/iris.json"
```
