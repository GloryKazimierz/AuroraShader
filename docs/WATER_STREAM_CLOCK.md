# 溪流为什么突然变成镜子？ · When a stream turns into a mirror

看进度条经过 **50 s** 时的中间几扇窗。左边的倒影突然变直，随后又开始晃动。右边的暖色和蓝色窗光一直随着水纹弯曲。画面使用 **水面波动强度 0.6** 和 **水面波动运动 1**，只保留顺流水纹，便于看清它对倒影的影响。

Watch the center windows as the clock crosses **50 s**. On the left their reflection straightens, then breaks up again. On the right the current keeps bending the light. The replay uses **Water Wave Strength 0.6** and **Water Wave Motion 1**. It isolates the current from wind waves.

![默认强度、半速回放 · Native stream reflections at half speed](images/water-stream-replay.png)

[33 帧原始数据 · Replay measurements](validation/WATER_HARMONICS_REPLAY.json) · [绘制程序 · Renderer](../tools/render_water_harmonics.py)

这是本机显卡上的合成窗灯场景。程序在斜坡坐标系里调用 `waterFlowFrame`，把扰动后的法线转回[固定窗灯场景](WATER_SSR_REACH.md)，保留原有深度，再运行光影包的 `composite1` 和 `final`。两秒的运动取 33 个时刻，按半速回放。最后一帧停留一秒后重新开始。没有插帧。若阅读器不播放动画，下面有三帧对照。

默认强度下，第 50 秒的水纹斜率均方根从 0.00000094 增至 0.02181。新版 33 个时刻的范围是 0.02099 至 0.02235。关闭水流时，两版的画面与[上次反射计时](WATER_SSR_CACHE.md)中法线倾角为零的原始画面完全一致。

At the default strength, ripple slope RMS stayed between 0.02099 and 0.02235 across all 33 new frames. The old midpoint fell below 0.000001. With the ripple removed, both level-water frames matched the neutral-angle reference from the preceding benchmark byte for byte.

The synthetic fixture samples the native current on a sloped plane, rotates the normals back into the level window test and preserves depth. It runs the production resolve and display shaders. Each sample is rendered independently, with 16 samples per simulated second, eight frames per playback second and a one-second hold at the end. The water mesh, wind and in-game renderer are outside this test.

## 反相的两组波 · How the cancellation happened

假设水平流向 X、Z 分量为 `(-2, -1)`。旧版在两个方向之间各取一半。它们使用相同的三组空间波，每 100 秒的有符号周期数却不同。

| 空间波 / Spatial mode | 方向一 / Heading A | 方向二 / Heading B | 周期差 / A − B |
| --- | ---: | ---: | ---: |
| 1 | −86 | −79 | −7 |
| 2 | −17 | −44 | 27 |
| 3 | −36 | −13 | −23 |

三个差值全是奇数。走到第 50 秒，三对波的相位都相差奇数个半周。对任意位置的相位 φ，都有 `cos(φ + π) = −cos(φ)`。同一坡向上的顺流水纹会一起消失，其他风浪仍然可以存在。简单地放大振幅也无法找回已经抵消的波。

For a stream flowing toward `(-2, -1)`, the two old directions shared their spatial phases and had equal weights. All three differences in temporal cycle counts are odd. Halfway through the clock, every pair sums to zero at every point on that slope. The effect is confined to the current contribution.

[新水流函数](../shaders/lib/water_flow.glsl)保留 1∶3 和 1∶1 方向的原始空间波，给中间的 2∶3 方向另一组波向量。相邻区间在交界处共享这组波。每一组单独按像素覆盖范围滤掉看不清的高频细节。两组仍用整数周期，世界坐标每 128 格衔接，默认速度每 100 秒衔接。用夹角正切的相对值算混合权重，使方向接近 45° 时过渡更均匀。

The 2∶3 anchor now uses distinct spatial harmonics. Both neighboring sectors share that anchor. Each basis evaluates its own phase, spatial gradient and footprint filter. Integer harmonics keep the world and time wraps intact. A normalized tangent of the angle from the lower heading controls the blend, followed by the existing short easing regions. No new option, texture, history or pass was added.

## 怎样发现这种问题 · What to measure

![增强到 1.0 的三帧静态对照 · Flow-only diagnostic at strength 1.0](images/water-stream-clock.png)

[三帧数据 · Still measurements](validation/WATER_HARMONICS_FRAMES.json) · [全周期数据 · Clock sweep](validation/WATER_HARMONICS_MOTION.json) · [跟踪程序 · Native tests](../tools/validate_gpu_water_harmonics.py)

静态图把强度调到 1.0，突出水纹。中间一列的水纹斜率均方根从约 0.00000156 变为 0.03635。这里的数值取自倒影区 152 × 20 个采样点。下表来自另一项实验，比较移动的小块坡面在第 50 秒和本身第 0 秒的水纹强度。

The stills amplify the current to 1.0. Their RMS is the root mean square ripple slope over a fixed 152 × 20 band. The following table uses a separate 18 × 18 patch moving downhill at 1.28 blocks per second. Each value is relative to the same patch's initial RMS in that revision.

| 流向 / X, Z | 旧版第 50 秒 / Before | 新版第 50 秒 / After |
| --- | ---: | ---: |
| −2, −1 | < 0.001% | 65.90% |
| −1, 2 | < 0.001% | 88.94% |
| −1, −2 | < 0.001% | 75.84% |
| 6, 5 | < 0.001% | 82.42% |
| −5, 6 | < 0.001% | 109.33% |

- **强度 / Amplitude**　旧等权比值是 1∶2 和 5∶6。新公式求解权重为一半的位置，得到 31∶63 和 23∶28。交换坐标并覆盖所有正负方向，共 32 个坡向。每个方向取 261 个时刻，整个周期每半秒采样，第 49 至 51 秒加密到每秒 32 次。两个方向组的最低相对强度分别为 50.38% 和 49.92%。The 8,352 samples per revision cover both sets of equal-weight directions. Their minima describe those patches and times only. The new minimum occurred at 40 s in direction (−31, 63).
- **方向 / Direction**　独立测试从 72 个角度和 4 个时刻出发，顺流、原地和逆流各跟踪半秒。两版均为 288 次顺流最相似。新版形状相似度中位数从 0.9983 降至 0.9864，水纹会在移动中改变形状。Both versions favored downstream motion on all 288 tracks. Median shape correlation fell slightly while median final strength relative to time zero rose from 0.9284 to 0.9589.
- **转弯 / Turns**　九个时刻分别绕一圈，每 0.25° 比较相邻水纹分量。测得最大变化 0.003978，接近 0.004 的测试上限。Nine sweeps of 1,440 directions include the wrap from 359.75° to 0°. The largest observed step is close to the threshold. This warrants checking transitions between real triangles.
- **旁路 / Controls**　正轴流、平面和垂直瀑布的对照值与上一版相同。[交互与速度测试](validation/WATER_HARMONICS_INTERACTIONS.json)覆盖玻璃、暗处瀑布、雨滴、载具尾迹和镜头跳变。The 3,456 speed observations covered six grades, six times, 32 headings and three speeds. Static, double-speed and hour-reset errors were zero in these samples.
- **程序 / Programs**　[离线 Iris 对照](validation/WATER_HARMONICS_IRIS.json)使用 Iris 1.10.5 与 Minecraft 1.21.11 的本地库。每版 20 组程序，变化只出现在 9 个启用水流的片元程序。The other 11 cases and the FFT readbacks were unchanged. The separate GLSL matrix covered 749 combinations.

## 代价 · Capture cost

[原始计时 · Timings](validation/WATER_HARMONICS_COST.json) 使用 Intel Iris Xe、320 × 180 合成坡面和正式的 `gbuffers_water.fsh`。每组每版 64 次计时，交替顺序为 ABBA 与 BAAB。表中给出微秒中位数和第 10 至 90 百分位范围。The clock is fixed at 0.5 s. GPU queries cover the water capture draw, excluding uploads, program linking, readback and downstream effects.

| 流向 / X, Z | 旧版 / Before (µs) | 新版 / After (µs) | 中位差 / Δ (µs) |
| --- | ---: | ---: | ---: |
| −2, −1 | 395.15 (248.77–536.33) | 419.43 (263.33–483.81) | +24.28 |
| 6, 5 | 275.76 (258.02–332.54) | 288.86 (273.99–348.24) | +13.10 |
| 1, 6 | 284.44 (252.10–402.12) | 287.07 (252.93–404.30) | +2.63 |

近轴向的 1∶6 法线读回完全相同。三组的时间分布都重叠。The near-axis control matched byte for byte. The timing ranges overlap. These measurements and the separate [reflection traversal timings](WATER_SSR_CACHE.md) use different workloads. They cannot be added to predict FPS.

## 游戏内观察 · In a world

在 **水面 / 极光海岸** 下沿有台阶的溪流看向对岸窗户，切换 **水流方向**，观察转弯、入池和瀑布顶端。**水面波动运动** 设为 0 会冻结水纹相位，仍保留起伏。还需要实测低视角、不同坡面接缝、透明物体排序和实际帧率。

With **Water / Aurora Coast**, compare **Water Currents** on and off along a stepped stream. Look across the flow toward bright windows and check the bend into a pool. **Water Wave Motion** at zero freezes the pattern. In-world Iris scheduling, seams, mixed translucent surfaces, other GPUs and game FPS remain unverified.

## 复现 · Reproduce

按[上版说明](WATER_SSR_CACHE.md)准备环境。`OLD_SHADERS` 改为从 `6187571404c318108096eedc35e2136a754f36ca` 导出的 shaders 目录。Use a full checkout, fresh paths and the installed Iris jar. For the optional MSVC runner, use suite names `currents`, `stream`, `capture` and `iris` with the corresponding arguments below.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --water-optics-only
python -B tools/compile_glsl.py --water-diagnostic-only
python -B tools/compile_glsl.py --water-temporal-only
python -B tools/validate_gpu_water_harmonics.py --baseline $env:OLD_SHADERS --report motion.json
python -B tools/validate_gpu_water_harmonics.py --interactions --report interactions.json
python -B tools/render_water_harmonics.py --baseline $env:OLD_SHADERS --report stills.json --plate stills.png
python -B tools/render_water_harmonics.py --baseline $env:OLD_SHADERS --replay --report replay.json --plate replay.png
python -B tools/benchmark_water_current.py --harmonics --baseline $env:OLD_SHADERS --report cost.json
python -B tools/validate_iris_water_patch.py --water-current --reference 6187571404c318108096eedc35e2136a754f36ca --iris-jar $env:IRIS_JAR --report iris.json
```
