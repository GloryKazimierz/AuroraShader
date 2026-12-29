# 水面倒影的最后半个像素 · The last fraction of a pixel

[窗灯倒影的三个角度](WATER_SSR_REACH.md)暴露了长斜线的成本。斜着走时，射线有时会穿过近两倍的格子。这次保留每次遮挡检查，在相邻像素间共享计算结果。另一个小修复让落在边缘的极短交段有机会命中正确的像素。

A long diagonal trace can touch almost twice as many cells as an axial trace with the same reach. This revision shares a calculation between neighbors and recovers a short intersection at a pixel boundary. It keeps the existing reach, depth tolerance, visibility rules and settings.

## 一条射线，两个问题 · Two different fixes

### 1. 交点属于哪个像素？ · Which pixel owns the hit?

像素 238 覆盖横坐标 `[238,239)`。从右向左走，进入它的那一刻恰好在 239。机器用有限位数表示小数。假设深度允许的区间很短，向里挪 0.1% 后仍可能得到 239。于是明明有一小段射线在目标格子内，旧算法却放弃了这个交点。

[边界试验](validation/WATER_SSR_CACHE_EDGES.json)在 8 米的测试平面上找到了这样的例子。取像素 `(238,114)`、方向符号 `dx = dz = -1`，深度记录比临界值低 32 个单精度浮点间隔。原版在 64 和 128 两种距离预算、分块开和关四种组合下都漏掉它。四次漏判来自同一个几何样本。

When moving left, the first point of contact can project to 239, just outside pixel 238. Even a 0.1% inset may round back to the same value. After both attempts fail, the [tracer](../shaders/lib/water_screen_reflection.glsl) tries the midpoint of the remaining overlap, only if it has positive length. The sample must still project into the exact tested pixel. This never widens the depth slab or fetches a neighbor's color. The four missed controls came from one geometric example with two reach budgets and two tile settings.

### 2. 为什么能少算一次？ · Reusing an endpoint

```text
pixel             i              i + 1           i + 2
ray         A ──────────── B ──────────── C ──────────── D
before         A, B           B, C           C, D
shared         A, B              C              D
```

B 既是上一格的出口，也是下一格的入口。把 B 保存在这条射线的局部变量里。若跳过精度不足的极短格段，就立刻清空复用标记。若深度显示可能命中，就在当前格子里重新算一次入口，避免跨循环的舍入差异影响交点。这里没有跨帧历史，也没增加纹理、缓冲区或渲染阶段。

For N evaluated cells in R continuous runs with H candidate slabs, endpoint reconstruction calls change from `2N` to `N + R + H`. The first cell in a run needs both ends. Each successive one normally needs only its exit. A skipped sliver breaks the run. Recomputing the entry for a potential hit protects the final 3D intersection from differences in rounding. The count refers to calls in the source, not instructions issued by a GPU.

## 如何分开验证 · Isolating the changes

| 对照 / Comparison | 结果 / Results on Intel Iris Xe |
| --- | --- |
| [原版 → 只补交点 · Retry only](validation/WATER_SSR_CACHE_EDGES.json) | 9,360 条边界射线中 444 条从无结果变为命中。232 front, 212 back. Unpaired blockers unchanged. |
| [原版 → 只补交点 · Broader rays](validation/WATER_SSR_CACHE_RAYS.json) | 3,136 条无变化。No changes for walls, slopes, corner crossings, near clipping or invalid inputs. |
| 只补交点 → 同时复用端点 / Retry only → retry + reuse | 12,496 × 12 个浮点值，共 599,808 字节全部相同。Every byte matched. |
| [周边回归 · Integration](validation/WATER_SSR_CACHE_MATRIX.json) | 586 draws covering screen rays, water style, stability, bounds, radiance, reflected fog and underwater branches. |
| [Iris 离线验证 · Offline Iris](validation/WATER_SSR_CACHE_IRIS.json) | 27 cases per revision. Only 3 capture and 9 resolve fragments changed. FFT readbacks matched. |

边界组故意密集采样临界值。先用双精度几何运算确定 720 个远离平局的对照，再组合四种设置。新版通过全部这些对照。其余临界值附近的差异不能都认作旧版错误，444 也不能推算真实游戏的命中率。

The edge suite samples the classification threshold deliberately. It gives 720 bracket controls a geometric expectation before repeating them with four settings. The new shader passed all of them. Near numerical ties the suite checks consistency without assigning a ground truth. The 444 changes are neither 444 independently proven defects nor a gameplay hit rate.

## 哪一段变快了？ · Where time went

GPU 时间单位为微秒，表内是中位数与第 10 至 90 百分位区间。每组每版 64 次计时，先后顺序为 ABBA 和 BAAB。GPU timing uses `GL_TIME_ELAPSED` with 64 samples per revision per row across both orders. Uploads, linking and readback are excluded.

| [单独追踪 · Trace only](validation/WATER_SSR_CACHE_COST.json) | 旧版 / Before (µs) | 新版 / After (µs) | 中位耗时变化 / Change |
| --- | ---: | ---: | ---: |
| 64 · 轴向 / Axis | 474.86 (469.46-490.00) | 416.39 (410.90-441.48) | -12.31% |
| 64 · 近对角 / Near diagonal | 901.94 (894.24-1058.30) | 797.63 (785.10-939.85) | -11.57% |
| 128 · 轴向 / Axis | 886.16 (880.10-1034.33) | 760.55 (754.94-862.32) | -14.17% |
| 128 · 近对角 / Near diagonal | 1685.19 (1680.02-2326.74) | 1472.59 (1465.67-2113.12) | -12.62% |

每次绘制有 24,576 条射线，均分为近处命中、中距离命中和超出预算三组。关闭分块快速跳过。Each draw uses 24,576 coherent rays equally divided between near, middle and exhausted ranges. Tile early-outs are disabled. The two output attachments match byte for byte.

| [水面合成 · Production composite1](validation/WATER_SSR_CACHE_SCENE.json) | 旧版 / Before (µs) | 新版 / After (µs) | 中位耗时变化 / Change |
| --- | ---: | ---: | ---: |
| -0.10° | 2118.43 (2046.67-11179.58) | 1967.58 (1915.52-5335.46) | -7.12% |
| 0.00° | 2032.50 (1945.84-8964.02) | 2027.30 (1977.46-8756.59) | -0.26% |
| +0.10° | 2065.41 (2020.72-3034.82) | 1948.08 (1902.37-3184.43) | -5.68% |

用合成的 320 × 320 窗灯场景，将相机绕视线转 45°，只轻微转动水面法线。三组线性输出和最终画面均逐字节相同，显示结果也与[上版测试图](WATER_SSR_REACH.md)下排所用的三张原始图一致。正中角度的中位耗时几乎不变，部分计时波动很大。仅计时 `composite1`，`final` 用于画面对照。

The synthetic 320 × 320 window scene uses 45° camera roll, 64-step reach and 0.75 reflection strength. Foam, glints, refraction, lake guard and tile skipping are disabled. Both linear and final images matched at all three tilts. Only `composite1` was timed. The central case is effectively flat and timing distributions overlap. Device clocks and other GPU work are uncontrolled. These measurements cannot predict game FPS.

## 复现 · Reproduce

使用完整 Git 历史和[岸线测试环境](WATER_SHORE_SCALE.md)。`OLD_SHADERS` 指向从 `d8a9aebcc944621c4ddfaf8cbcd0e0a02d7b735b` 导出的 shaders 目录，`IRIS_JAR` 指向本机安装的 Iris 1.10.5（Minecraft 1.21.11）。Use new report paths on the project drive in a full checkout. The isolation flag builds a temporary retry-only control from the previous revision.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --water-optics-only
python -B tools/compile_glsl.py --water-diagnostic-only
python -B tools/compile_glsl.py --water-temporal-only
python -B tools/validate_gpu_water_trace_cache.py --baseline $env:OLD_SHADERS --isolate-retry --report rays.json
python -B tools/validate_gpu_water_trace_edges.py --baseline $env:OLD_SHADERS --isolate-retry --report edges.json
python -B tools/benchmark_water_ray_budget.py --baseline $env:OLD_SHADERS --equivalent --report cost.json
python -B tools/benchmark_water_reflection_resolve.py --baseline $env:OLD_SHADERS --report scene.json
python -B tools/validate_gpu_water_reflection_matrix.py --report matrix.json
python -B tools/validate_iris_water_patch.py --water-cache --reference d8a9aebcc944621c4ddfaf8cbcd0e0a02d7b735b --iris-jar $env:IRIS_JAR --report iris.json
```

本机用 MSVC 在进程内执行同一份 C++ 绘制和计算工具。可在 x64 Developer PowerShell 中使用[备用入口](../tools/run_water_cache_msvc.py)，传入包含 GL 和 KHR 的头文件目录。Use an x64 Visual Studio developer shell and a Khronos header root. The six native suites above map to `rays`, `edges`, `cost`, `resolve`, `matrix` and `iris`, in order. Append the same arguments after the suite name. Use one link worker for Iris.

```powershell
python -B tools/run_water_cache_msvc.py $env:GL_HEADERS probe
python -B tools/run_water_cache_msvc.py $env:GL_HEADERS resolve --baseline $env:OLD_SHADERS --report scene.json
```

**游戏内仍需验证**。沿河岸缓慢转身，对比细窗框、岸边栅栏、玻璃以及刚离开画面的物体。屏幕空间追踪只能使用当前可见的单层深度。Minecraft scheduling, translucent ordering, camera motion and other GPUs remain unverified. Screen rays still cannot recover hidden or off-screen geometry.
