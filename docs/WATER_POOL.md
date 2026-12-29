# 同一片水面，两个深度层 · Looking through a stepped pool

![水下仰视与水上俯视的前后对照 / Matched overhead and underwater crops](images/water-pool.png)

上排从水下看一块发光的天花板。旧版把花心的 4 × 4 像素留给了原生水色。下排从水上看，左右池底相差一米，水面等高。旧版中央有两列异常颜色。两组都是 `composite1` 和 `final` 的显卡读回，截取中心 40 × 20 像素后放大十倍，输入完全相同。[画面记录](validation/WATER_POOL_CROPS.json)

The top row looks straight up at an opaque, backlit rosette through a finite water surface. The lower row looks down at a tiled bed. Each revision rendered the same synthetic inputs through both passes. The zoom uses nearest pixels. These are controlled experiments, not Minecraft captures.

## 出发像素也能挡住光线 · The first cell can hide the second

屏幕射线通常会跳过起始像素，以免撞到自身。水面和不透明场景分别保存在不同缓冲里，因此起始像素的水面后方仍然可能有东西。将空气中的折射线写为 `P(t) = O + tD`，用不透明采样的观察空间深度求出 `t = (Z - O.z) / D.z`。若起点和交点投影都在同一个像素，且投影的 W 为正，这一段投影就没有离开像素。先处理这个交点，才能正确决定是否继续走向其他像素。

In the 96 × 64 pool, a ray from pixel (50, 32) reaches a beam at view depth 1.5 m while its projected x is still 50.758. At the more distant ceiling, x would be 51.166. Testing the local hit only after a failed grid walk would show the ceiling through the beam. The near hit wins first. Missing color at an observed occluder keeps the native result. The 5 cm minimum travel, 64 m range and edge fade still apply.

## 为什么检查邻点 · Why check the filter too?

不透明场景快照早于玻璃、冰和其他半透明几何。仅凭快照中的颜色和深度互相匹配，不能断定它现在仍然可见。

| 路径 / Path | 所需证据 / Evidence | 不满足时 / Fallback |
| --- | --- | --- |
| 出水折射 / Transmission | 单一向上出口、最终深度匹配、与出发面高差 ≤ 1.5 cm / One matching, level exit above the camera | 保留原色 / Native |
| 水内反射 / Internal reflection | 目标无其他水面记录，最终深度等于不透明深度，反射段上方的水面连续 / Clear records, unchanged depth and a continuous exit footprint | 全反射保留原色，普通反射只回退反射项 / Native TIR or native reflected term |
| 过滤 / Interpolation | 横向、纵向与对角候选点也要通过各自的可见性检查 / Candidate color taps pass the same receiver ownership rules | 保留中心颜色 / Verified center |

The shader can check up to three adjacent pixels at a successful endpoint. These checks are outside the grid walk. The existing depth and plane tests still run before mixing colors. The interface transport, Fresnel equation, index of refraction, wave simulation and attachments are unchanged.

## 池底台阶 · A discontinuity below the surface

如果水面和池底一起中断，原有的深度保护很有用。问题出现在水面连续、只有池底变化的地方。现在只在较陡的俯视角检查半格或一格的台阶。中心与三个相邻点需支持同一侧，跨过台阶的两个点需支持另一侧，六点都要有可信的同层水面。台阶和等高误差在 2 到 8 毫米间平滑降低置信度。玻璃、多层水、极细的突起、远处稀疏采样、斜坡和屏幕边缘仍按保守规则处理。

The crossing ray is intersected with the current pixel’s own horizontal bed plane. This predicts the change in view Z from perspective alone. Only that part of the confidence calculation uses the predicted depth. The real local bed still sets attenuation, color and direct-light fraction. No color crosses the stair in this correction. The [grazing-angle check](WATER_LEVEL_BED.md) and [refraction footprint](WATER_FILTERS.md) retain their separate rules.

## 验证 · Evidence

[OpenGL 回归 / GPU regressions](validation/WATER_POOL_GPU.json) · [Iris 离线转换 / Offline links](validation/WATER_POOL_IRIS.json) · [GPU 配对计时 / Timing](validation/WATER_POOL_COST.json)

- 六种视角与方向共 60 个接缝像素，另测 60 个同侧像素。相对独立平面计算，接缝平均线性 RGB 误差从 **0.2193** 降到 **0.000000809**。每个像素取三个通道中的最大绝对误差。29 个拒绝用例和 9 个低角度对照保留原色。
- Four independently projected rays test stale depth, missing surface data, missing ownership and an explicit blocker. Six contaminated neighbor tests check the center fallback. An untouched fourth ray keeps its four-color interpolation. A reflected ray at (49, 34) separately tests the floor at (49, 11) and all three color taps during total internal reflection.
- 对照与候选各通过 14 个 Iris 离线程序，只有五个目标片元程序发生变化。FFT 的十个读回结果完全一致。1457 组独立 GLSL 编译与链接也通过了。

### 代价与精度 · Cost and precision

在 Intel Iris Xe 31.0.101.3962 上交错运行两版 `composite1`，每版每个场景 64 次查询。下表单位为微秒，列出中位数。计时读回和普通绘制结果逐位相同。台阶场景增加了约 24 微秒，不能据此外推整帧耗时。

| 合成场景 / Fixture | 尺寸 / Pixels | 旧版 / Before | 新版 / After |
| --- | --- | ---: | ---: |
| 平底俯视 / Level | 192 × 108 | 75.22 | 81.64 |
| 台阶俯视 / Step | 192 × 108 | 69.45 | 93.86 |
| 水下斜视 / Tilted | 192 × 128 | 1163.21 | 1168.60 |
| 水下仰视 / Vertical | 192 × 128 | 1111.37 | 1119.64 |

The 10th–90th percentile intervals overlap. Other validation ran concurrently. The timer uses FP32 output and excludes scene production, uploads, readback and the rest of the frame. Its level control differs by at most 8.95 × 10⁻⁸ per channel.

[折射与精度回归 / Refraction and precision](validation/WATER_POOL_FILTERS.json) preserves the exact historical comparison between e90be88 and 33c98ff. A new optical resolve changed low bits in diagnostic FP32 even when refraction was disabled. The test now additionally requires exact writes to the pack's RGBA16F attachment for the current revision against 33c98ff, identical alpha, and absolute error ≤ 2⁻²³ in diagnostic FP32. In these six separate flat-bed cases all 9,216 stored pixels matched. The peak FP32 difference was below 6 × 10⁻⁸.

此前离线检查把最后一个展开程序的类型带到了下一轮循环。如果末尾是计算程序，就会跳过部分图形程序的功能检查。现在逐个判断类型，核对变换后代码里的函数，并在报告中单独列出激活的档位。链接与签名检查仍然独立执行。用修正后的检查器重放[上一版过滤实验](validation/WATER_POOL_REPLAY_IRIS.json)，五个深度保护路径和三个折射路径均与预期一致。

The offline checker now derives program type separately for each transformed item. Previously a compute program at the end of the expansion list could suppress graphics-specific assertions. Replaying the prior release with the corrected checker confirms all five depth checks and the three refraction programs.

**限制 / Limits**　这里只处理实际可见的有限水面。无法根据屏幕快照还原屏幕外几何、未写入记录的半透明物体或被近裁面裁掉的水线。没有改动游戏设置、预设开关或存档。The tests do not establish in-game transparency order, full-frame cost, off-screen reflections or hardware ray tracing. A useful live check is to swim beneath a low bridge, look past glass and then look down across a half-block and a full-block step. Compare **Water / Aurora Coast** and **Water / Caustics (Ultra)**.

## 复现 · Reproduction

Use an x64 Visual Studio developer shell. Set `$headers` to the Khronos include directory, `$previous` to the exported `shaders` directory of [33c98ff](https://github.com/GloryKazimierz/AuroraShader/commit/33c98ff1cfcb4eb4755ed29824d8636bee9b1043), and `$results` to an existing folder with fresh output names. The offline link check needs the matching local Iris installation and Git history.

```powershell
python -B tools/validate.py
python -B tools/run_water_cache_msvc.py $headers pool --baseline $previous --report "$results/pool.json"
python -B tools/run_water_cache_msvc.py $headers pool-crops --baseline $previous --plate "$results/pool.png" --report "$results/crops.json"
python -B tools/run_water_cache_msvc.py $headers filters --report "$results/filters.json"
python -B tools/run_water_cache_msvc.py $headers filter-cost --pool --baseline $previous --report "$results/cost.json"
python -B tools/run_water_cache_msvc.py $headers iris --water-pool --reference 33c98ff1cfcb4eb4755ed29824d8636bee9b1043 --iris-jar $iris --report "$results/iris.json"
```
