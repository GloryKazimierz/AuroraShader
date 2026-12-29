# 急流在半周期时去了哪里？ · Why did the rapids go still?

看正中一列。坡面每水平走一格就下降一格。旧版水流在第 50 秒几乎没有改变法线，半秒前后却有明显波纹。新版在三个时刻都保留了波纹。图中深蓝表示水流开关对法线几乎没有影响，暖色和青色表示不同方向的偏转。

Watch the middle column on the one-to-one slope. The old current almost disappears at 50 seconds. Half a second either side it is clearly visible. Both rows use the same scale for the difference between flow on and off. The colors encode normal deflection.

![同机位的急流水纹 · Captured water normals on synthetic slopes](images/water-rapids.png)

[法线读回 · Capture](validation/WATER_RAPIDS_CAPTURE.json) · [绘制程序 · Renderer](../tools/render_water_rapids.py) · [实际水流代码 · Shader](../shaders/lib/water_flow.glsl)

## 在坡面上移动 · Travel along the surface

[上次改动](WATER_STREAM_CLOCK.md)修复了缓坡上两个水平方向的波纹抵消。这次剩下的问题发生在水平和竖直方向之间。沿 X 轴流动时，旧版三组水平波的周期数都是奇数，竖直方向都是偶数。半周期时两者符号相反。若坡度为 g，在同一点剩下的振幅比例为 `abs(1−g)/(1+g)`。坡度为 1 时整组抵消，0.875 时也只剩 6.7%。风浪仍然存在，所以单看最终画面容易漏掉问题。

The previous fix separated horizontal headings. Here the X harmonics (91, −23, 53) all reverse sign halfway through the 100 s loop. The vertical ones have twice an integer frequency and keep their sign. At equal weights, every wave cancels across the entire slope. Wind waves can hide this failure.

现在把重力投影到坡面上，得到下坡方向。用方向的竖直分量绝对值 s 控制速度，取 `2.56 × sqrt(s / (0.6 + 0.4s))` 格/秒。两个五秒时间窗错开半个窗口，各自携带不同的波纹。每个窗口在权重归零时重置。这样即使相邻三角形的坡度略有区别，误差也不会随游戏运行时间不断放大。

The rapid pattern travels along the projected gravity vector. A shared downward drift of 1.28 blocks/s wraps the 128-block tile exactly in 100 s. Each window corrects that drift to the desired velocity for at most 2.5 s either side of its center. Independent wave vectors and normalized weights limit fading during handoff. The creek and falling-sheet paths stay intact for s ≤ 0.20 and s ≥ 0.995. The ramps end at 0.34 and begin again at 0.91. These are visual speeds. They do not affect block updates or entity movement.

## 怎样判断方向 · Measuring direction

在同一坡面取一块水纹，隔 0.25 秒分别在下游、原地、上游找它。只有振幅足够且下游相关度严格高于另两处才算通过。16 种坡度 × 24 个方向 × 8 个时刻，旧版通过 **2,672 / 3,072**，新版通过 **3,072 / 3,072**。其中 1∶1 坡面从 119 / 192 提升到 192 / 192。所有样本中，水纹相对同坡同方向零秒的最低振幅由约 0.000004 提升到 0.508。

The test requires a nonvanishing signal and a closer match a quarter second downstream than upstream or at rest. A separate search tries 61 speeds from 0 to 3 blocks/s on each of three slopes. It averages over four bearings and four start times, without supplying the target speed to the search.

| 坡度 g / Grade | 目标速度 / Target | 最佳匹配 / Best (blocks/s) | 相关度 / Similarity |
| ---: | ---: | ---: | ---: |
| 0.5 | 1.94 | 1.95 | 0.991 |
| 1 | 2.29 | 2.30 | 0.990 |
| 2 | 2.47 | 2.45 | 0.989 |

[方向和衔接记录 · Motion](validation/WATER_RAPIDS_MOTION.json) · [雨滴、尾迹和时钟 · Interactions](validation/WATER_RAPIDS_INTERACTIONS.json) · [Iris 转换 · Offline links](validation/WATER_RAPIDS_IRIS.json)

- 跨坡度阈值的 144 对样本最大差值小于 0.00040，跨时间窗的 90 对小于 0.00017。平面、缓溪、近垂直面和瀑布对照点与旧版相同。3,456 组静止、倍速和循环测试通过。
- Across the tested slope and clock boundaries, peak component differences were below 0.00040 and 0.00017. Flat, shallow, near-vertical and waterfall controls matched. The clock sweep covered 3,456 observations.
- 749 组 GLSL 编译链接、历史检查和离线 Iris 1.10.5（MC 1.21.11）转换通过。两个版本各 20 个程序，9 个水面片元程序按预期改变，其他程序和 FFT 两帧读回保持一致。
- Both revisions passed offline Iris transformation and linking for 16 graphics and 4 compute programs each. Only the 9 expected water fragments changed. The FFT readbacks matched across both frames.

## 采集成本 · Draw cost

Intel Iris Xe，固定俯视 192 × 192，运动和强度均为 1。每版每个坡度取 64 个显卡计时样本，交替顺序，列出中位数和第 10–90 百分位。只计水面采集绘制。过渡带需要计算两套波纹，实测中位数差距也最大。各组分布都有重叠。

| 坡度 g / Grade | 旧版 / Before (µs) | 新版 / After (µs) | 中位差 / Δ (µs) |
| ---: | ---: | ---: | ---: |
| 0.125 | 264.97 (182.05–292.03) | 268.09 (183.61–295.41) | +3.12 |
| 0.3125 | 189.64 (173.00–281.22) | 218.27 (204.20–313.35) | +28.63 |
| 0.5 | 221.05 (211.64–297.13) | 234.78 (224.28–316.47) | +13.73 |
| 1 | 222.27 (211.74–333.48) | 235.98 (224.80–353.18) | +13.70 |

[计时原始记录 · GPU samples](validation/WATER_RAPIDS_COST.json)

The transition at grade 0.3125 evaluates both fields. It had the largest median increase. Ranges overlap. These queries cover one synthetic water capture draw, excluding uploads, linking, readback and downstream passes. They cannot predict game FPS.

## 适用范围 · What the camera sees

对照图用实际 `gbuffers_water` 片元程序绘制合成斜面。坡度 0.3125 的顶点法线跟随几何，图中更陡的测试面使用朝上的顶点法线，几何坡度从真实投影深度重建。原有水面识别规则仍然生效，顶点法线随坡面倾斜 45° 的面不会因此获得朝上水面的光学记录。关闭水流后读回完全一致，开关水流的深度一致。

The synthetic vertex stage supplies an upward normal on the steeper planes to isolate current motion under the existing top-surface gate. A true 45° tilted vertex normal still fails that gate. Check mesh seams, oblique views, steps into waterfalls and adjacent glass in **Water / Aurora Coast**. Minecraft rendering, actual mesh normals, FPS and other drivers remain unverified.

## 复现 · Reproduce

按[环境说明](WATER_SSR_CACHE.md)准备完整仓库和新输出路径。Set `OLD_SHADERS` to the shaders directory exported from `dd7be5713019713cf9244fe7367acad1ce2edf24`. The optional MSVC runner takes suite names `rapids`, `currents`, `chute`, `chute` and `iris` for the five native commands below.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --water-optics-only
python -B tools/compile_glsl.py --water-diagnostic-only
python -B tools/compile_glsl.py --water-temporal-only
python -B tools/validate_gpu_water_rapids.py --baseline $env:OLD_SHADERS --report motion.json
python -B tools/validate_gpu_water_harmonics.py --interactions --report interactions.json
python -B tools/render_water_rapids.py --baseline $env:OLD_SHADERS --plate rapids.png --report capture.json
python -B tools/render_water_rapids.py --baseline $env:OLD_SHADERS --timed --report cost.json
python -B tools/validate_iris_water_patch.py --water-current --reference dd7be5713019713cf9244fe7367acad1ce2edf24 --iris-jar $env:IRIS_JAR --link-workers 1 --report iris.json
```
