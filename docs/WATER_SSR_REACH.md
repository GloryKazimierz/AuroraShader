# 岸边倒影为什么会闪断 · Why reflections blink at pixel corners

在 **水面 / 极光海岸**、**水面 / 倒影（高）** 或 **水面 / 焦散（极致）** 下，找一排亮着灯的临水房屋，沿着对岸慢慢走。看倒影里的窗框是否随着波纹弯曲，以及整排窗灯是否在某个角度突然消失。**水面 / 海岸（中）** 默认关闭屏幕空间反射，可以用来区分水面的基础颜色与倒影。

In **Water / Aurora Coast**, **Water / Reflections (High)** or **Water / Caustics (Ultra)**, walk along a shore facing lit windows across the water. Watch the frames bend with the waves and check for an entire band of light switching off. Coastal (Medium) has screen-space reflections disabled by default.

![旧版和新版在三个法线方向的窗灯倒影。A 64-step window reflection at three normal tilts.](images/water-ssr-windows.png)

[图片数据 · Image data](validation/WATER_SSR_WINDOWS.json) · [绘制工具 · Renderer](../tools/render_water_ray_budget.py)

白线之间只统计 150 × 6 个采样点。相机绕视线旋转 45°，让射线容易擦过像素角点。它是用来放大问题的测试条件。显示时按原像素取样转回水平。上排从左到右的命中数是 0、900、0，下排都是 900。水面法线只转动了 ±0.10°。这一结果只描述白线内的区域。

The test rolls the camera 45° to expose corner crossings and levels the crop using exact pixel picks. Each white-marked band contains 900 samples. The earlier revision hits 0, 900 and 0 as the normal tilts by ±0.10°. The new one hits all 900 at each angle. The image uses the production `composite1` and `final` passes on a synthetic 320 × 320 HDR wall and water surface. A separate instrumented draw records hits. Reflection strength is 0.75 with a 64-step setting. Tile skipping, foam, glints, refraction and lake guard are off for this isolation test.

## 1 · 沿屏幕走多远 · Screen reach

![左图展示斜射线经过的额外像素，右图为最终画面红通道实测。Grid reach and measured red response.](images/water-ssr-reach.svg)

左图的橙色格子需要检查遮挡。右图是第三节的独立角度扫描，橙线为上一版，青线为修正版。The orange cells still need an occlusion test. The separate measurement on the right shows the cutoff from section 3.

画一条直线穿过方格纸上的交叉点。正好经过交叉点时，下一格在斜对面。稍微偏一点，直线会先穿过旁边的一个小角。旧算法每进入一个有效格子就扣一步，轻微的偏转就可能让可追踪距离接近减半。如果直接跳过旁格，又有可能漏掉很细的遮挡物。

Draw a ray through successive corners on graph paper. An exact tie advances both coordinates. A tiny offset can add an intervening cell at almost every corner. The old counter charged both visits, nearly halving the distance in the worst case. Skipping those cells could leak a bright reflection through an occluder.

[追踪代码 · Trace](../shaders/lib/water_screen_reflection.glsl) · [深度分块 · Tile bounds](../shaders/lib/water_trace_bounds.glsl) · [角点查询 · Ray tests](validation/WATER_SSR_RAYS.json)

```glsl
ivec2 travelCells = abs(cell - firstCell);
int reach = 1 + max(travelCells.x, travelCells.y);
```

开启水体光学后，64 和 128 步表示从第一个有效起始格算起，横向与纵向两者中较远的格数，起始格计为 1。每次跨格仍会检查侧边遮挡，只有数值精度以下的极窄接触会被忽略。末尾四分之一逐渐降低置信度。射线单调前进，每个方向最多跨过 N−1 条网格线，所以最多访问 2N−1 格，即 127 或 255 格。起点贴着交点时，前两段都可能短于精度阈值。计步从第一个真正检查的格子开始，光学路径因此预留 257 次循环，世界空间最远 64 格。斜向与轴向的欧氏距离仍有差别。

With water optics active, the setting counts the larger of the two pixel displacements plus the starting cell. The last quarter of that reach tapers confidence. A monotone traversal crosses at most N−1 boundaries per axis, so the two settings allow up to 127 or 255 cell visits. Two sub-precision intervals can precede the first real sample. The optics loop allows 257 iterations to accommodate both and the 255-cell worst case. Physical reach stays at 64 blocks. This square footprint still permits a greater Euclidean distance along the diagonal. The legacy path retains its previous counter.

两档各有 216 个墙面测试，其中每档 24 个零偏移对照含两次轴向排列，另有 192 个偏移样本。旧版每档只有 24 个对照命中，新版每档全中。预算外的 18 个查询仍全部未命中。旁格有已记录的墙面时返回近墙颜色，只有不透明深度时阻挡远墙。分块开关两种状态的命中与置信度一致。

Each budget has 216 wall queries. Its 24 tie controls include both axis orderings. All 192 nudged cases per budget recover, giving 384 recovered hits in total. All 18 beyond-range controls still miss. A recorded side cell returns its own color. Unpaired opaque depth blocks the farther wall. Tile bounds on and off agree on results and confidence.

## 2 · 窗框贴着天空时 · Silhouette reconstruction

[过滤代码 · Filter](../shaders/lib/water_reflection_filter.glsl) · [轮廓测量 · Silhouette measurements](validation/WATER_SSR_SILHOUETTE.json)

以前只要四邻中的一个是天空，整次滤波就会退回最近像素，导致窗框沿着屋顶移动时一格一格地跳。现在只有一个方向缺失且能确认是屏幕外或清空的天空时，可以沿另一条完整的轴做插值。跨缺口的权重和斜对角的权重都为零。天空记录必须同时满足颜色全零、两份深度都为 1、光照份额为 −1。深度不匹配、缺少颜色的不透明遮挡和不一致的几何切线仍会触发保护。假如缺口另一边恰好是远墙，只看相邻面的法线可能分辨不出拐角。所以完整轴两条切线还必须近似同向。

A single verified gap used to disable the whole footprint. Now a gap outside the screen or a cleared sky record permits filtering along the intact axis only. No sample crosses the gap. Sky requires zero RGBA, both depths at 1 and light share −1. An untrusted neighbor vetoes the filter. The center must be paired and available tangents must agree. On a silhouette we also compare both tangents along the intact row directly. An inward tangent pointing almost down the sight line can otherwise hide a depth break from the normal test. The maximum stays at six records and 24 explicit texture reads.

48 组轨迹共 3,072 个采样点中，线性 HDR 红通道的最大相邻跳变由 8 降至 0.70522 以下。与沿边缘的一像素解析积分比较，红通道均方根误差从 2.03225 降至 0.000035 以下。另有 9,984 个拒绝样本全部精确保留最近值。这里测的是已命中位置的颜色重建。

Across 48 sweeps and 3,072 accepted samples, peak linear red step falls from 8 to below 0.70522. RMS red error against the one-pixel integral falls from 2.03225 to below 0.000035. All 9,984 rejection controls retain the exact nearest color. These tests start from accepted hits.

## 3 · 低角度的最后一段 · Grazing cutoff

[混合代码 · Resolve](../shaders/lib/water_resolve.glsl) · [角度扫描 · Angle sweep](validation/WATER_SSR_FADE.json)

令 q 为反射方向与世界上方向的点积。q 在 −0.10 到 −0.08 之间时，已命中场景的反射权重乘以 `smoothstep(-0.10, -0.08, q)²`。这段窄区间让倒影平滑淡回透射光。它不会改变水面诊断里的追踪置信度。在光学结果权重为 1 时，已知遮挡后不会重新点亮天空。水下全反射保留独立分支。

For q = dot(reflected direction, up), the squared smoothstep fades the scene weight to transmission over the last sliver before the downward cutoff. Trace confidence is still available to diagnostics. An opaque hit still excludes sky in the fully resolved optical result. The underwater branch shares the traversal and reconstruction, with its own total-internal-reflection rules.

在 87 个方向的合成扫描中，最终输出相邻两点最大的 RGB 单通道变化从 0.29229 降至 0.00660。关闭 SSR、反射强度为零和诊断输出的对照均通过。

Across 87 directions the largest adjacent single-channel change in the final image falls from 0.29229 to 0.00660. The SSR-off, zero-strength and diagnostic controls match the previous revision.

## 4 · 边界回归 · Edge controls

[极限读数 · Limits](validation/WATER_SSR_LIMITS.json) · [联合回归 · GPU matrix](validation/WATER_SSR_REACH_MATRIX.json) · [Iris 转换 · Iris patch and link](validation/WATER_SSR_REACH_IRIS.json)

第一版修复通过了窗灯测试，但在专门构造的两组场景里出现了新问题。起点贴近像素边线时，一个未读取的极小片段提前花掉了最后一格的预算。另一组测试中，近墙 10 米、亮块 11 米、侧墙 100 米，单凭法线判断会让亮块贡献 40% 颜色。修正后，末端仍能检测遮挡，八个方向的墙角漏色均为零，同一平面上的八个对照仍保留 40% 亮色。极限报告里的 `candidate` 记录中间实验，`after` 记录交付版。

The first prototype passed the window test but lost the terminal blocker after a tiny leading interval. It also mixed in 40% of a bright patch at 11 m beside a 10 m wall with a 100 m inward neighbor. The revision preserves the last blocker, rejects the leak in all eight orientations and retains the expected 40% on the planar controls. In the limits report, `candidate` denotes the intermediate experiment and `after` the delivered tree.

修正版集成测试共绘制 586 次。29 个深度分块场景覆盖 272 条对照射线，其中 18 次能够提前返回。水下测试同时触发全反射与透射。相机从水面下 20 厘米到水面上 20 厘米取八个高度，贴近水面时出水界面可能被近裁剪面切掉。这个测试里水面下 1 毫米已没有可见出水像素，保留原生画面。

The integrated run made 586 draws. Tile bounds matched across 272 ray comparisons in 29 scenes, with 18 verified early exits. The underwater scene exercised both total internal reflection and transmission. Eight eye positions span 20 cm below to 20 cm above the surface. At 1 mm below the surface in this fixture, near clipping leaves no visible exit pixels and the native image is retained.

最终版与上一版各经过 Iris 1.10.5 的 23 组图形程序和 4 个计算程序。对比第 0、17 帧的波谱、位移、历史与统计场，10 份读回摘要相同。独立 GLSL 编译器另通过 618 组水体光学、122 组调试和 9 组跨帧配置。关闭 SSR 时有的程序仍包含滤波辅助函数，不能单凭源码变化推断画面变化。关闭反射的对照画面另做了逐值检查。

The offline Iris 1.10.5 harness transformed 23 graphics pairs and four compute programs per revision. All ten FFT readback digests matched on frames 0 and 17. Standalone GLSL checks covered 618 optical, 122 diagnostic and nine temporal configurations. Some SSR-off programs still include the unused filter definition. Separate image checks verify the disabled path in the sweep.

## 5 · 性能代价 · Cost of keeping the extra cells

[原始计时记录 · Timings](validation/WATER_SSR_COST.json) · [测试脚本 · Benchmark](../tools/benchmark_water_ray_budget.py)

每次绘制发出 24,576 条射线，三等份分别指向近墙、中程墙和预算外墙面。测试使用同一组输入，关闭分块早退，专门观察逐格追踪的代价。近对角的中程组在旧版提前耗尽预算，新版继续检查遮挡并命中。下面给出每次绘制的 GPU 时间中位数，单位为微秒。

Each draw traces 24,576 rays in three equal bands for near hits, mid-range targets and budget exhaustion. Tile skipping is disabled. In the near-diagonal middle band the old walk gives up early and the new one reaches the wall. Times cover the trace draw and its two output attachments, excluding uploads, compilation and readback.

| 步数 · Budget | 方向 · Ray | 旧版 · Before (µs) | 新版 · After (µs) | 变化 · Change |
| ---: | --- | ---: | ---: | ---: |
| 64 | 轴向 · Axis | 442.13 | 505.31 | +14.3% |
| 64 | 近对角 · Near diagonal | 710.94 | 1192.67 | +67.8% |
| 128 | 轴向 · Axis | 798.17 | 885.53 | +10.9% |
| 128 | 近对角 · Near diagonal | 1039.32 | 1683.19 | +62.0% |

四组场景各用两种顺序交错绘制，旧版和新版每组各计时 64 次，总计 512 次。显卡时钟、系统负载和缓存命中率会影响时间。频繁对着远处建筑的大面积水面可能更昂贵。如果目标是流畅，建议先用默认 64 步，成本仍高时切到海岸（中）。

The four cases alternate draw order in two runs with 64 timings per revision per case, 512 draws in total. GPU clocks, background load and cache locality can move the numbers. A broad oblique reflection can cost more. Start at 64 and try Coastal (Medium) for a lower-cost fallback. These times cannot predict game FPS.

64 步轴向组的两轮旧版中位数分别为 656.55 和 435.42 微秒，波动较大。表中的百分比按合并后的中位数计算，请同时参考原始记录。

For the 64-step axis case the baseline medians differ markedly between runs (656.55 and 435.42 µs). The table uses pooled medians. Treat this row as a noisy estimate.

## 游戏里关注什么 · World checks

- 傍晚沿亮窗对岸慢走，再轻微转身。先用 64 步，再试 128 步。注意斜向窗灯、细桥柱和屋顶轮廓。At sunset, strafe past a lit bank and turn gently. Compare 64 and 128 on windows, thin posts and roof lines.
- 从亮水面进入石桥下，再潜入水中抬头。留意遮挡边缘、半入水时的切换、低角度反光。Move under a bridge, then dive and look up. Check occlusion, the waterline and grazing reflections.
- 对照浅湖、玻璃、冰和夜间极光。打开「水体数据视图 → 屏幕反射状态/置信度」查看水面命中。注意低置信度像素仍会混合原生颜色，水下的追踪结果也不由水面反射诊断完整展示。Compare shallow lakes, glass, ice and aurora at night. **Water Data View → SSR Status / Confidence** shows the surface trace. Low-confidence pixels retain a share of the native path. The surface diagnostic does not describe every underwater ray.

屏幕空间光线只看得到当前视野记录的表面。屏幕外的房屋、被遮住的背面和多层玻璃后的物体仍可能缺失。这里没有硬件光追或世界体素回退。所有图和读数来自 Intel Iris Xe 的合成输入。游戏中的 Iris 阶段调度、透明排序、真实水体运动、帧率和其他显卡仍待验证。

Screen-space rays only see recorded surfaces. Off-screen buildings, hidden faces and layers behind glass may still disappear. There is no hardware ray tracing or world voxel fallback here. The images and measurements use synthetic inputs on Intel Iris Xe. In-game scheduling, transparency order, moving water in a real world, frame rate and other GPUs remain unverified.

## 复现 · Reproduce

沿用[岸线测试环境](WATER_SHORE_SCALE.md)。`OLD_SHADERS` 指向 `465a4b10d5df85c6cebb7d164705ee33b9b52035` 导出的 shaders 目录。`IRIS_JAR` 指向 Iris 1.10.5。使用完整 Git 历史和全新输出路径。Use a full checkout, a shader directory exported from the preceding commit and fresh paths. The limits test can reproduce the released versions without the intermediate experiment.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --water-optics-only
python -B tools/compile_glsl.py --water-diagnostic-only
python -B tools/compile_glsl.py --water-temporal-only
python -B tools/validate_gpu_water_ray_budget.py --baseline $env:OLD_SHADERS --report rays.json
python -B tools/render_water_ray_budget.py --baseline $env:OLD_SHADERS --report windows.json --plate windows.png
python -B tools/validate_gpu_water_silhouette.py --baseline $env:OLD_SHADERS --report edges.json
python -B tools/validate_gpu_water_ssr_fade.py --baseline $env:OLD_SHADERS --report fade.json
python -B tools/plot_water_ssr.py fade.json reach.svg
python -B tools/validate_gpu_water_ssr_limits.py --baseline $env:OLD_SHADERS --report limits.json
python -B tools/validate_gpu_water_reflection_matrix.py --report matrix.json
python -B tools/validate_iris_water_patch.py --water-ssr --reference 465a4b10d5df85c6cebb7d164705ee33b9b52035 --iris-jar $env:IRIS_JAR --report iris.json
python -B tools/benchmark_water_ray_budget.py --baseline $env:OLD_SHADERS --report timing.json
```
