# 从空区域的末端继续 · Reusing empty tiles

水下抬头看灯带时，一条光线可能要走过上百个像素。此前[焦距补偿](WATER_FOCAL_REACH.md)解决了距离不足的问题，却让部分光线检查同一片空水两次。沿用已有的 8 × 8 深度图，可以省下其中一部分工作。

## 哪些格子可以跳过？ · When is a jump safe?

1. [deferred1](../shaders/deferred1.fsh) 记录每个分块里最近的不透明深度。只有物体在整段光线之后，并且留出了深度误差余量时，这一段才算空。原始深度也参与，缺少可靠颜色的物体仍会挡住光线。
2. [分块检查](../shaders/lib/water_trace_bounds.glsl)按整数边界重新计算交点，记住已核实的最后一道水平边界。遇到未知分块、深度太近或难以区分的格角就不再向前证明。
3. [细查](../shaders/lib/water_screen_reflection.glsl)先走完真正的第一格，再决定是否从那条边界继续。光线必须在屏幕上主要向下，能省下至少 8 行，落点还要远离格角。跳过的行照样计入距离和边缘淡出。没有足够证据时，继续原来的逐格检查。

The depth map can establish empty space on the way to the opaque receiver. It says nothing about missing water, glass or a second layer on the separate surface path. That second walk still visits each crossed cell. The shortcut requires tiled tracing, the lake guard, shadows and an extended near-surface reflection budget. It adds no sampler or history buffer.

## 为什么保留第一格？ · Why keep the first pixel?

An early prototype moved the starting point before entering the fine walk. On a 64 × 1080 Intel Iris Xe readback it changed 26 floating-point pixels on row 504 by at most 0.00000272 per channel. The same small difference survived a control that prevented the jump at that height. This does not isolate its numerical cause. Moving the decision inside the loop, after the first significant sample, kept the original grid origin and removed all differences on that strip.

[独立几何检查](../tools/validate_water_tile_resume.py)用另一种方法枚举水平和竖直格线的交点。4,432 组输入中有 1,786 组符合简化模型的恢复条件，这些点下一格的坐标与步数全部吻合。其余 2,646 组因角度、距离、边界或起点太靠近格线被排除。这个计算只核对几何，遮挡要看显卡对照。

## 实测范围 · Evidence

[Paired GPU results](validation/WATER_CLEAR_TILES.json) compare `d596df6` with this revision on 64-column strips at 256, 720 and 1080 pixels high. Both base budgets were checked. The floating-point results matched byte for byte. At 1080 the HDR storage checks also matched, as did the untiled control and the invalid-bound control. Adding an opaque blocker beyond the old limit, an extra layer or a mismatched front depth still removes the central reflection.

两次实验都只计时 Intel Iris Xe 上的 `composite1`，画面为 64 × 1080 的合成测试条带，每个版本和档位各采集 64 次。第一轮同时运行了其他图形任务。64 步档中位数从 1.784 升至 1.960 毫秒，128 步档从 1.821 降至 1.604 毫秒。随后停止其他光影实验，用同样的输入重新采集。[独立复测](validation/WATER_CLEAR_TILES_COST.json)的输出与第一轮逐字节相同。

| Steps | Previous median | Current median | Change |
| ---: | ---: | ---: | ---: |
| 64 | 1.680 ms | 1.538 ms | -8.5% |
| 128 | 1.832 ms | 1.612 ms | -12.0% |

Use `--cost-only` on the GPU comparison command to repeat the timing pass. Contention affected the distributions. These small strips do not predict whole-frame performance or guarantee a speedup on other hardware.

[Iris 1.10.5](validation/WATER_CLEAR_TILES_IRIS.json) processed 40 cases per revision. Only the Aurora Coast and Ultra resolves changed in this matrix. Actual world geometry, multiple transparent draws, camera movement and game frame time remain unverified.

## 复现 · Reproduce

Use this revision, a fresh report path and the `shaders` directory from `d596df6` as BASE.

```text
python tools/validate_water_tile_resume.py
python tools/validate_gpu_clear_tiles.py --baseline BASE --report result.json
python tools/validate_iris_water_patch.py --water-clear-tiles --reference d596df6 --iris-jar IRIS_JAR --report iris.json
```
