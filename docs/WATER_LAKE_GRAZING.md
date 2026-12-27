# Shallow lakes at grazing angles · 浅湖的贴水倒影

[能否判断第二格水？查看隐藏空气腔实验 · Evidence for deeper beds](WATER_LAKE_OBSERVATIONS.md)

## 为什么看得见水底，还会有错？

透过水看到湖底是正确的。问题出在第二条光线：它本该寻找水面在空气中反射到的物体，却可能再次命中同一片湖底，把底纹叠成岸壁的倒影。相反，低于水面的干岸有时确实能映在有坡度的水面上。只检查光线朝下，或者物体比水面低，都不足以判错。

这里用实际水面三角形、生产用的波纹与屏幕反射程序复现问题。每条光线有两个独立的几何问题：到达不透明物体前，它是否穿过实际水面？物体本身是否位于这片有限的水体内？边界附近证据不足的样本单独记录。这样，去除假倒影时仍可检查池底透射、低岸倒影和池沿外的干地。

![左列为正常画面，中列关闭镜面倒影保留透射，右列标出被反射的物点。橙色是误采到的湖底，青色是正确的低干岸。](validation/WATER_LAKE_GRAZING_VIEWS.png)

两排图都经过实际水面、合成和最终显示程序。泳姿画面中有 777 个最终显示像素受湖底误反射影响；在低岸场景中，800 个像素反射到合法的干岸。图上红色墙面是用来识别命中来源的测试材质。[最终显示对照与射线坐标](validation/WATER_LAKE_GRAZING_VIEWS.json)

在游戏测试场里，`shallow_grazing` 和 `shallow_grazing_turn` 让眼睛保持在同一位置，仅向右转动一度。这个池子深约 1.89 格，因此使用 5° 俯角，使中央视线在两个镜头中都落在条纹池底。[测试场镜头](../tests/water_lab/README.zh-CN.md)

## What the fixed cameras establish

The test renders the pack's forward water program at 8 seconds. A 160 × 96 crop preserves the pixel spacing of a 1280 × 720 camera with a 70° vertical field of view. Two diagnostic attachments record the real ray and the opaque texel it hit. A separate render with screen tracing disabled isolates the reflected color. The authored water mesh has finite bounds, so the reference can distinguish an underwater bed from dry ground at the same elevation.

| Camera or boundary | Water-bed hits reached through water | Dry reflections to preserve |
| --- | ---: | ---: |
| Eye 0.25 m above water, 3° down | 782 | 0 |
| Eye 1.60 m above water, 2° down | 102 | 0 |
| 3.5% sloping water surface facing a low dry wall | 0 | 800 wall hits |
| Exactly at the pool lip | 0 | 96 open-air ground hits |
| Water extending 5 cm beyond the reference point | 0 | 228 open-air ground hits |

The swimming camera's central ray reaches the bed after 13.66 m and the trace reports full confidence. That confidence describes the screen-space hit. It does not measure whether the intervening path stayed in air. Three boundary samples in this fixture have uncertain coverage. Counts are specific to the recorded driver, mesh, wave phase and viewport.

In the top row, 777 final 8-bit pixels visibly acquire a second contribution from the submerged bed. The middle column retains the transmitted bed without that reflection. In the lower row, all 800 marked reflections reach a genuine dry wall. The orange and cyan overlays identify measured light paths. The bright wall is an authored marker material.

Two trial corrections failed the controls. Shortening the ray's normal offset removed legitimate dry-ground reflections near the lip. Restricting removal to the certified interior of a single triangle preserved the bank but left bright lines along triangle and block boundaries in the continuous lake. The original camera baseline below predates the optional lake correction.

The in-game laboratory includes two spectator poses, `shallow_grazing` and `shallow_grazing_turn`, at the same eye position with one degree of yaw between them. In its deeper striped pool the center ray reaches the bed in both views at a 5° downward pitch. [Camera functions](../tests/water_lab/README.md)

The table characterizes release `fce9ae6`. A second native run on the lake-halo release `0b34522` reproduced all five classifications, peak mirror differences and coverage alpha values. Use `python -B tools/validate_gpu_lake_mirror.py --report D:/MinecraftShaders/artifacts/local-lake.json` on Windows with a fresh output path. Add `--expect-known-issue` when reproducing the historical defect. The default check permits a later fix to remove wet-bed hits while retaining the dry wall and both open-air pool-edge cases. [Published baseline](validation/WATER_LAKE_MIRROR_BASELINE.json) · [Halo-release rerun](validation/WATER_LAKE_MIRROR.json). To regenerate the figure, run `python -B tools/render_lake_grazing_views.py --report D:/MinecraftShaders/artifacts/local-grazing-views.json --plate D:/MinecraftShaders/artifacts/local-grazing-views.png`.

一项保守的实验只在阴影贴图中能确认同一个水面三角形时剔除反射。这会漏掉紧邻真实格边的水面，在连续湖面印出亮线。缩短射线出发时的法线偏移又会丢失池沿外的合法干地。这五组对照成为下方修正的回归场景。

这组数据来自 Intel Iris Xe 绘制的固定场景。距采样点只有五厘米的池沿，足以让看似相同的低目标出现在干地上。统计以光线和有限网格的位置关系为依据。拿相机自己看到的水深，无法替镜像方向回答这个问题。

## Shallow lake reflection correction · 浅湖倒影修正

在「水面与反射 → 反射与折射」打开「浅湖倒影修正」。它需要水体光学、屏幕空间反射和阴影。贴近湖面看明暗相间的池底时，底纹应该透过水面出现一次。面对同样低的干岸，岸壁依然可以出现在波纹的倒影里。

阴影绘制时，程序记下第一层普通平坦水面的深度，以及真正覆盖该处的三角形。镜面射线需要先穿过这个水面，再到达水下同一层方块内可见的实体。如果穿点恰好落在方块的对角线上，程序会到同一格的另一半取样，确认那里也有一块拼得上的水面。缺证据的岸边、干沟、桥下及贴图范围外沿用原采样。快速转头时不会累积上一帧的错误判断。

The Balanced preset leaves the option off. Both the forward water pass and the optical composite check the measured water crossing and the actual opaque receiver. Proving the second triangle exists in the same block closes an internal grid seam without filling a real gap between neighboring water tiles. Ordinary terrain shadows keep their opaque-depth input. [Native crossing checks](validation/WATER_LAKE_GEOMETRY.json) · [Real shadow capture and terrain filters](validation/WATER_LAKE_CAPTURE.json)

| Camera and check | Verified observation |
| --- | --- |
| Eye 0.25 m, shadow map 2048², light 42° from vertical | Removed all 782 known double reflections in the forward pass and 750 in the composite. |
| Same eye, light directly overhead | Removed 725 of 782 forward hits and 709 of 750 composite hits. The remaining wet receivers were outside the measured light window. |
| Eye 1.60 m, light 42° | Removed 86 of 102 forward wet hits. All 86 were in the sampled region. |
| Dry controls, 42°, cropped light map | Preserved 800 forward bank reflections, 96 at the pool lip, 228 on open ground beyond the five-centimetre lip, and the central reflection along a six-millimetre dry channel. |

![Same finite lake from swimming, standing and ledge cameras. At right, teal marks measured wet-bed reflections removed and orange marks ones retained.](validation/WATER_LAKE_SHADOW_RANGE.png)

The large-map test uses the pack's texel density and 64-block half-width with a camera-centred orthographic light. The finite-geometry regression uses a smaller light window at the same texel density to stress its boundary. These are native Intel Iris Xe renders with fixed geometry. In-game cloud, water, shadow-camera and frame-time behavior still require a Minecraft session. [Large-map measurements](validation/WATER_LAKE_SHADOW_RANGE.json) · [Repeatable finite geometry and camera turns](validation/WATER_LAKE_GUARD.json)

在同一片水上，较低的太阳可能让阴影贴图覆盖到天顶光照时看不到的物点。这解释了上表中两个光照角度的差异。贴图外仍可能出现重复的底纹。在 Intel Iris Xe 的独立计时中，2048² 的阴影绘制中位增量约为 0.59 毫秒，已有焦散时约为 0.63 毫秒。320 × 192 的泳姿复合通道约增加 0.05 毫秒。这些数值来自固定场景的单个通道，游戏帧耗时还包括其余绘制和深度复制。[泳姿和干岸的配对计时](validation/WATER_LAKE_RESOLVE_COST.json) / [2048 x 2048 shadow draw pairs](validation/WATER_LAKE_SHADOW_COST.json)

The first correction used a hard transition at the measured map boundary. In a separate 2048² test with Iris's two-block shadow-camera interval, a 0.2 mm eye movement crossed a snap point. The two standing views changed by up to 0.132 and 0.162 in linear composite RGB. This was the reference for the edge-fade comparison below. [Shadow-camera motion measurements](validation/WATER_LAKE_SHADOW_SNAP.json)

在阴影贴图边缘，上一帧能确认的湖底可能在下一帧超出范围。最初两次站姿测试都测到了因此产生的亮度跳变。下方记录了渐变处理前后的同像素差异。

At 2048², one R32F texture is 16 MiB. Iris 1.10.5 allocates two textures per shadow color target. With caustics off, the guard uses target 0 at the same bytes per pixel as the original RGBA8. With caustics on, the original RGBA16 target and the additional R32F pair use a nominal 96 MiB of shadow color storage. In this Iris build the unspecified shadow route can allocate two RGBA8 targets even with both features off. Enabling the guard alone can therefore reduce nominal color storage from 64 to 32 MiB. Driver residency and the two depth buffers are separate. [Installed Iris routing evidence](validation/WATER_LAKE_SHADOW_STORAGE.json)

### Iris loading and reproduction

Iris 1.10.5 reads clear colors and compute group counts itself. A scalar constructor that GLSL can expand caused Iris to throw while reading missing components. Explicit four-component clear colors and three-component work-group counts preserve the intended values. The installed parser read all 70 checked values across 160 configured stages. 使用真实 Iris 读取器可以发现这种加载错误，单独编译 GLSL 无法覆盖它。[Dispatch results](validation/WATER_LAKE_IRIS_DIRECTIVES.json) · [Transformed program links and active target formats](validation/WATER_LAKE_IRIS_ROUTES.json)

Run the following with a fresh report path on a Windows machine with a compatibility-profile OpenGL driver and MinGW g++. Supply the installed Iris JAR for the last check.

```powershell
python -B tools/validate_gpu_lake_guard.py --output lake-guard.json
python -B tools/validate_lake_shadow_capture.py --report lake-shadow.json
python -B tools/validate_iris_pack_vectors.py --iris-jar $irisJar --report iris-vectors.json
```

## Stability at the edge of the shadow map · 阴影范围边缘的稳定性

“极光海岸”和“焦散（极致）”预设自动开启浅湖倒影修正，其他预设保留手动开关。靠近阴影贴图边缘时，同一个湖底点可能随相机迈过投影网格边界而突然进出采样范围。可见的症状是湖面跳出亮线，尤其在水面齐眼的视角。

The correction now fades with the least available room around three observed points: the water crossing, the surface above the bed and the visible solid bed. It reserves space for a two-block shadow-camera step. The shader checks the transform before applying the camera-centred margin so a custom off-centre light crop uses its actual bounds. Confirmed interior points keep full correction. Unknown points retain their previous reflection.

![Comparison of the same 34 by 11 native pixels as the eye crosses an Iris shadow grid boundary. On the right the upper row has a bright discontinuity which disappears in the lower row.](validation/WATER_LAKE_EDGE_SNAP.png)

| 2048² shadow map, fixed light and wave phase | Hard boundary | Faded boundary |
| --- | ---: | ---: |
| Eye height 1.60 m, positive world coordinates, 0.2 mm camera movement | 0.16151 | 0.00000076 |
| Eye height 1.65 m, positive world coordinates, same movement | 0.13157 | 0.00003307 |
| Eye height 1.60 m, negative world coordinates, same movement | 0.00000110 | 0.00000048 |
| Eye height 1.65 m, negative world coordinates, same movement | 0.16757 | 0.00003050 |

The peaks measure the change in linear RGB after subtracting camera motion alone. The figure shows the 1.60 m positive-coordinate case. The negative-coordinate view at 1.60 m was already stable with the hard boundary. In the tilted-light test, all 782 forward and 750 composite wet-bed hits within the verified 50 m interior received full weight. [Four-camera readings](validation/WATER_LAKE_EDGE_COMPARISON.json) · [GPU fade samples](validation/WATER_LAKE_EDGE_MARGIN.json) · [Iris preset links](validation/WATER_LAKE_EDGE_IRIS.json) / [Finite lake and dry bank tests](validation/WATER_LAKE_EDGE_GPU.json) / [Geometry checks](validation/WATER_LAKE_EDGE_GEOMETRY.json)

## Source water over a full block · 一格源水下的整石床

透过水仍应看见石头。这里去除的只是反射再次取到同一片水底的那一份颜色。原有检查适合方块内部的浸水下半砖。普通石头顶面正落在方块的底边，直接扩大容差容易把紧贴湖岸的台阶一起抹掉。

A full block now has a separate check. First intersect the reflected ray with the exact voxel floor. That point must project to the same opaque texel that the screen trace hit. Reconstruct the center and its four axial neighbors from opaque depth. Require a flat surface, matching paired depths, and a tightly bounded depth-quantization error. The shadow map must independently show the same elevation in all four samples under the receiver. All the original water-crossing, open-bed and edge-fade checks still apply. Inconclusive rays keep their original reflection.

水面设在 8/9 格高，湖底设在 0。把整片床面单独降低 1 或 6 毫米作为反例，水面保持完整。这组对照检查判定有没有跨过方块边界。床面降低的距离和水面开缝的宽度是两种不同的量。

| Receiver | Forward guarded / returns | Composite guarded / returns |
| --- | ---: | ---: |
| Full block | 419 / 576 | 419 / 570 |
| Lowered 1 mm | 0 / 576 | 0 / 570 |
| Lowered 6 mm | 0 / 574 | 0 / 569 |

在裁剪的光照窗口内，保护权重会向边缘渐变。有效整石床上，前向和合成分别有 361 和 297 个像素的线性 RGB 改变量超过 0.001。低床对照没有触发保护。透明度保持不变。未触发保护的区域最大 RGB 差异为 8.94e-08。

This correction targets the floor immediately below the top water voxel. A deeper bed, a step edge or a distant surface whose depth cannot be checked may still be reflected twice. The results use synthetic geometry, a D24 camera depth attachment and a cropped light map on Intel Iris Xe. The four game presets were checked through Iris transformation and driver linking. In-game movement and frame cost are unmeasured.

[Floor checks](validation/WATER_LAKE_FLOOR_GPU.json) · [Iris presets](validation/WATER_LAKE_FLOOR_IRIS.json) · [Earlier source-water baseline](validation/WATER_LAKE_SOURCE_BEDS.json)

```powershell
python -B tools/validate_gpu_lake_floor.py --output ../floor.json
python -B tools/validate_iris_lake_routes.py --iris-jar $irisJar --report ../floor-iris.json
```
