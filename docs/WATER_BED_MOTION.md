# 镜头移动时的水底折射 · Refraction in motion

![月映湾的岩岸与水面倒影 · Moonlit Inlet](images/water-bed-motion-cove.png)

选择 **水面 / 月映湾**，或在水体光学里选择 **水面折射 → 台阶水底**。保留现有设置即可。默认档仍为 Balanced。

Select **Water / Moonlit Inlet** or **Water Refraction → Stepped Bed** with water optics enabled. The other presets and the existing strength controls are unchanged.

**[逐帧对照 · Frame comparison](water-bed-motion.html)** · 下载后在本地打开，保留相邻的 `images` 目录。先放大，再用方向键跟踪橙色石壁的上下边。左图是 `97eb49b`，右图是这一版。两边用同一台相机、静水、固定光照和每个面各自的纯色。相邻画面移动 2 厘米。播放速度只为看清细节。

Open the HTML locally with its sibling `images` directory. Zoom in and use ← or → to follow the orange wall between the two levels. The camera travels 64 cm in 33 views. The three solid colours remove moving texture patterns from the test. Playback speed is independent of game performance.

## 为什么原来会跳 · Why the edge popped

俯角固定在 42°，镜头到石阶的水平距离从 5.71 米变成 5.73 米。像素 (80, 55) 折射后仍落在 (80.48, 50.97)。颜色只来自第 50、51 行，原先居中的 3×3 检查还读了第 49 行。当第 49 行变成石壁，原版完全放弃了这条折射，画面突然切回直视颜色。

| 距离 · Range | 旧权重 · Before | 新权重 · After | 看到的内容 · Evidence |
| --- | ---: | ---: | --- |
| 5.71 m | 1.000 | 0.969 | 第 49 至 51 行同面 · Centred fit |
| 5.73 m | 0.000 | 0.802 | 第 50 至 52 行同面 · Shifted fit |
| 5.85 m | 0.000 | 0.000 | 颜色采样跨面 · Taps cross the ledge |

At 42° the refracted point stays at (80.48, 50.97) in the first two views. Only rows 50 and 51 contribute colour. The old check also required row 49 to be part of the same surface. When that row showed the wall, the water switched abruptly to the unbent view.

1. **先挡住近处物体。** [沿射线检查](../shaders/lib/water_stepped_bed.glsl)仍在第一次可能相交时停下。前景、水面归属、深度配对或屏幕范围有问题时仍直接回退。
2. **移动检查范围。** 只有平面拟合失败或不能过滤，且四个采样点外侧确实有深度断层时，才向内重试一次完整 3×3 检查。修正交点后，必须仍在原像素里，四个颜色采样也必须留在通过检查的范围内。
3. **按覆盖程度混合。** 连接的石阶可用两边的投影深度斜率估算棱线在像素中的位置。前后遮挡时两平面往往不在这里相交，因此按半个像素估计边界，采用平方根曲线保留部分折射。两个方向取较弱的权重。额外读到的深度只影响混合，不能提供颜色或放行遮挡。

The first possible crossing still stops the search. Only a failed plane or filtering check with an observed depth break can trigger one more nine-sample fit. After refinement the hit must stay in its original pixel and all four colour taps must stay in the proven footprint. Each tap keeps its own sunlight fraction. Bounds, ownership, foreground and paired depth failures remain terminal.

For a shared edge, estimate the joint from the two local window-depth slopes. Blend the support of the two possible centres on each axis, normalising by the nearer tap. If the planes do not meet inside the cell, use a midpoint estimate and a square-root response for the silhouette. The smaller axis weight modulates the existing range and step limits. No new texture, frame history, pass or menu setting is needed.

## 移动对照 · Motion checks

| 统计项 · Measure | 旧版 · Before | 新版 · After |
| --- | ---: | ---: |
| 正面 · Visible wall · \|Δw\| > 0.9 | 4,054 | 108 |
| 正面 · Visible wall · \|Δw\| > 0.5 | 4,054 | 206 |
| 正面 · Visible wall · Mean Δw² | 0.018126 | 0.005018 |
| 正面 · Visible wall · Cross-face weight | 41,088 | 39,142 |
| 正面 · Mean ΔRGB² | 0.0009589 | 0.0002356 |
| 反向 · Occluded · \|Δw\| > 0.9 | 2,188 | 82 |
| 反向 · Occluded · \|Δw\| > 0.5 | 2,188 | 1,478 |
| 反向 · Occluded · Mean Δw² | 0.009904 | 0.004633 |
| 反向 · Occluded · Cross-face weight | 12,946 | 12,289 |

每条轨迹取画面中央 128 × 60 个像素，合计 506,880 条光线。统计帧间跳变时，只比较两帧里真实折射面和直视面都没有切换、交点都可见且远离屏幕边缘的样本。正面共 223,652 对，反向共 220,918 对。权重范围为 0 至 1。跨面权重是折射与直视看见不同表面的样本所保留的权重总和。权重差超过 0.9 记作一次大跳变。正面的线性 HDR 指标来自真实 `composite1` 输出的 RGB 逐通道帧间均方差，位于最终调色之前。

The two 160 × 96 sweeps cover 506,880 source rays inside the fixed crop. Pair selection uses analytic visibility, a ten-pixel inset and unchanged hit faces for both the straight and refracted rays. A miss carries zero weight. No pair is selected by GPU success. Cross-face weight is the sum of accepted weights where bent and straight rays see different surfaces. The visible-wall sweep also measures mean squared RGB change before tone mapping. The sheet shows the final display pass. The reverse sweep checks geometry and confidence only.

- 旧命中全部保留。新增 11,953 次命中，反向 19,064 条遮挡光线全部拒绝。两条轨迹中没有跨面混色或选错交点像素。These tests preserve every previously accepted hit. The new hits keep all four analytic taps on one face. All 19,064 hidden rays still miss.
- 另外复测 46,080 条固定视角光线，23,402 个原平面命中的像素、光程和权重完全一致。旋转 90° 后，水平与垂直补充检查都得到 0.802 的权重。只破坏新增区域的一个样本时，两者均拒绝，邻近对照不受影响。
- The fixed-pose checks preserve 23,402 planar answers exactly across 46,080 rays. The quarter-turn test corrupts one sample unique to the shifted fit while holding the tile record fixed. Both orientations reject it. For a downward path starting on row 24, the first fine cell belongs to row 23. The forged tile tests now target that cell's tile and also cover rows 25 and 26.
- [月映湾](validation/WATER_BED_MOTION_COVE.json)使用相同的 FFT 波场、天空、反射与后处理。旧图逐字节匹配[原始参考图](images/water-stepped-rocks.png)。The cove render changed 6,409 display pixels at 512 × 288. It checks integration with waves, reflections and bloom.

[运动与计时 · Motion](validation/WATER_BED_MOTION_GPU.json) · [遮挡回归 · Geometry](validation/WATER_BED_MOTION_STATIC.json) · [Iris](validation/WATER_BED_EDGE_IRIS.json) · [台阶算法基础 · First crossing](WATER_STEPPED.md)

## 代价与边界 · Cost and limits

[四种场景的分项计时 · Four-scene cost comparison](WATER_BED_EDGE_COST.md)

Intel Iris Xe · `composite1` GPU **0.728 ms → 1.156 ms** (median, +58.8%). Independent repeat **0.862 ms → 1.364 ms** (median, +58.2%).

在 320 × 192 固定场景，两轮分别给每版计时 64 次，只测水体合成。两轮都慢了约 58%，仅代表这个水体合成步骤。若更看重性能，可选「可信水平水池」。接下来要分别测量相邻深度读取和重复平面检查的开销。Iris 离线转换与链接覆盖新旧各 60 个图形和 4 个计算程序，只有两条启用台阶折射的水体合成路径发生变化。四组 GLSL 编译链接共 1,596 次。

The timing isolates `composite1` on the same 320 × 192 checker terrace with 64 GPU queries per version in each of two runs. Iris transformed and linked 60 graphics and four compute programs per build. Only the two active stepped water resolves changed. Both runs took about 58% longer for this pass. Use the planar option for a lower cost. Extra depth taps and a possible second fit need separate profiling.

**尚未在 Minecraft 内确认。** 仍可能在整块失效、特别细的边缘、玻璃叠层或屏幕边缘看到折射减弱或跳变。请在浅滩沿石阶缓慢前进，再从反面观察近处遮挡，最后转向斜坡和玻璃。游戏帧率、其他显卡和模组组合尚未测量。

All images use synthetic scenes. Minecraft appearance, real frame times and other GPU or mod combinations remain unverified. Tile invalidation, thin occluders, transparent layers and screen boundaries can still cause abrupt transitions. Screen-space rays cannot recover hidden scenery.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_stepped.py --output D:/MinecraftShaders/check-steps
python -B tools/validate_gpu_water_bed_motion.py --output D:/MinecraftShaders/check-motion
python -B tools/validate_iris_water_patch.py --water-bed-motion --iris-jar IRIS_JAR --report docs/validation/new-motion-iris.json
```

换用尚不存在的输出路径，并替换 Iris 文件路径。Choose unused output paths and substitute the installed jar. The native Windows runner provides the same motion check under `bed-motion`.
