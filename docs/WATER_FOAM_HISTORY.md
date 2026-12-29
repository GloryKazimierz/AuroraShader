# 瀑布白沫为什么会拖尾？ · Why moving foam left a trail

在 **水面 / 极光海岸** 下，开启 **瀑布落点泡沫** 和 **水面时域稳定**，让水面泡沫保持本地或持续，水面波动运动设为 1。关闭 **瀑布落点波纹** 可以单独观察白沫。此次更新不改变这两个可选功能的默认开关。

Choose **Water / Aurora Coast**. Enable **Waterfall Impact Foam** and **Water Temporal Stability**. Use local or persistent foam and wave motion 1. Turn **Waterfall Impact Ripples** off to isolate the foam. Both impact foam and temporal filtering still default to off.

![逐帧水帘接缝 · Waterfall contact over time](images/water-foam-history.png)

[逐帧曲线 · Trace](validation/WATER_FOAM_HISTORY_TRACE.json) · [四组回归 · Feedback](validation/WATER_FOAM_HISTORY_GPU.json) · [绘图程序 · Renderer](../tools/render_water_foam_history.py)

上图把池面上同一排 223 个像素连续取样 24 次，从上往下按时间排列。前两栏用同一个亮度色标（线性 0.10–0.38），后两栏用同一个误差色标（0–0.04）。右侧纯深蓝表示这组像素与输入一致。第 25 帧只撤销水帘识别标记，保留颜色和深度输入，方便分离历史滤波的影响。

Each row follows the same 223 pixels. The first two strips map luminance to a common scale, the last two map the maximum absolute RGB channel difference from the current frame. The chart averages that difference over each region. Values at the ends of the color ramps are clamped for display. Only the falling-sheet tags change in the last test step. A physical occluder could also change depth, color and visibility.

## 两份历史数据 · Two kinds of history

- **泡沫覆盖率**记录浪尖和岸边还有多少白沫，用于逐渐消散。落水泡沫始终使用当前帧的几何证据，位于这一步之后。保留这套历史，就能保留原来的岸边消散速度。
- **水面颜色**把上一帧的结果投回当前画面，减轻细节闪烁。旧版只保护距落点 0.025–0.46 格的光学波纹。当波纹关闭，或像素落在水帘脚下最靠近交界的 2.5 厘米，运动中的白沫仍会混入旧色。

Persistent foam stores crest and bank coverage separately from filtered water color. The original ripple guard started 0.025 blocks from the sheet, just beyond the dense moving foam at its base. With ripples off it never ran. Both gaps could produce temporal lag even though the foam history itself excluded the waterfall.

[落水接触判定](WATER_IMPACT_FOAM.zh-CN.md)通过时，受光池面上距水帘不足 0.36 格的动态泡沫也会标记为运动区域。标记来自可见接触和光照条件，泡沫在某个时刻恰好被岸沫盖住也不会反复切换滤波。仅开波纹时仍保留原来的范围。波速为零、关闭时域稳定或进入诊断模式时，不启用这条动态标记路径。

The [contact test](WATER_IMPACT_FOAM.md) requires a lit receiver and a verified visible join before marking the moving foam strip. This conservative mask stays stable even if shore foam temporarily covers an individual fleck. With only ripples enabled the original range is preserved. Frozen motion, diagnostic views and disabled temporal filtering bypass this guard.

| 阶段 / Stage | 读写约定 / Data flow |
| --- | --- |
| [composite1](../shaders/composite1.fsh) | 先读当前的光照数据，再向 colortex9 的另一侧写入动态标记。Read the light share first, write the contact mask after both foam paths. |
| [水面颜色滤波 / composite5](../shaders/lib/water_temporal.glsl) | 标记点保留当帧颜色，colortex12 深度写 2，下一帧不可重用。Use current color and invalidate the stored depth for one frame. |
| [持续泡沫 / Persistent foam](../shaders/lib/water_foam_resolve.glsl) | colortex13 和 14 只保存原有的浪尖与岸边状态。Crest and shoreline state remains independent. |

## 实际读回 · Native readback

固定机位，320 × 192，Intel Iris Xe，步长 1/60 秒。启用屏幕空间反射，关闭泛光，风浪强度设为零。先建立静水历史，再让水帘标记生效 24 帧，撤销标记一帧，最后给远处静水注入微小的明暗交错信号。旧版参考提交为 `3ebc040`。

Synthetic packed water geometry, an analytical rock wall and a fixed camera isolate the contact. The 60 Hz interval is the simulation step. The test feeds the actual composite1 outputs to composite5. It checks the input color sequence, alpha, mask stability, previous depth and a separate frozen control.

| 仅本地落点泡沫 / Local foam only | 动态点数 / Moving | 旧版峰值 / Old peak | 新版峰值 / New peak | 撤销标记首帧 / First untagged frame |
| --- | ---: | ---: | ---: | ---: |
| 0.005–0.025 格 / Lip | 223 | 0.036377 | 0 | 0.005920 → 0 |
| 0.10–0.23 格 / Inner pool | 1,856 | 0.026123 | 0 | 0.008789 → 0 |

表格统计亮度跨度超过 0.0001 的采样点，取所有受测帧中最大的通道误差。只开波纹时接缝的 223 个点仍保持静止。两者同时开启时，旧版漏掉的接缝也被保护。持续泡沫模式同样通过。8,243 个远处静水采样点保留了对注入信号的滤波响应。

Only pixels with a luminance range above 0.0001 count as moving in this table. The combined case protects the lip missed by the old ripple mask. Ripple-only and persistent foam controls also passed. The distant test detects a filter response to a small checkerboard signal. It does not measure image quality.

[全图和计时 · Full-frame controls and timings](validation/WATER_FOAM_HISTORY_COST.json) · [Iris 转换和链接 · Iris links](validation/WATER_FOAM_HISTORY_IRIS.json)

- 同一份有效历史输入下，61,440 个像素中有 5,748 个被标记，4,881 个颜色不同。标记外没有颜色差异，所有像素的透明度一致。清零局部光照或撤销水帘标记后，全图标记数都为零。
- With identical prior history, all 4,881 changed pixels were within the 5,748 marked contacts. Alpha matched across the crop. Removing light evidence or sheet tags produced zero markers.
- 计时期间另有离线绘制在运行。每道合成各取 64 对样本。composite1 配对差中位数为 −12 µs（第 10–90 百分位 −900 至 +1,329），composite5 为 −67 µs（−123 至 −18）。第一道波动很大，无法据此判断是否提速。
- The GPU queries ran alongside other validation work. The timing spread, especially in composite1, limits interpretation. These measurements cannot predict in-game FPS.
- 历史验证和 893 组 GLSL 编译链接通过。Iris 1.10.5（MC 1.21.11）分别转换 28 组程序。8 个片元程序有预期差异，其中 2 个波纹对照仅改变写入位置。FFT 两帧读回一致。
- Both revisions passed 24 graphics links and four compute programs after offline Iris transformation. The 12 paired writer/reader configurations cover both independent controls. Live Iris buffer flips, partial occlusion by real geometry, moving cameras and other GPUs still need in-world observation.

## 复现 · Reproduce

按[环境说明](WATER_SSR_CACHE.md)使用完整历史和新的输出路径。Set `OLD_SHADERS` to the shaders directory exported from `3ebc0405f0c367f4e60b88e2f0fdf51fa91f5d6b`. The MSVC adapter accepts `foam`, `foam-strip`, `foam-cost` and `iris`, in that order.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --water-optics-only
python -B tools/compile_glsl.py --water-diagnostic-only
python -B tools/compile_glsl.py --water-temporal-only
python -B tools/validate_gpu_impact_foam_temporal.py --baseline $env:OLD_SHADERS --frames 24 --report feedback.json
python -B tools/render_water_foam_history.py --baseline $env:OLD_SHADERS --plate strip.png --report trace.json
python -B tools/benchmark_water_foam_history.py --baseline $env:OLD_SHADERS --report cost.json
python -B tools/validate_iris_water_patch.py --foam-history --reference 3ebc0405f0c367f4e60b88e2f0fdf51fa91f5d6b --iris-jar $env:IRIS_JAR --link-workers 1 --report iris.json
```
