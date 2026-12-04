# Shallow lakes at grazing angles · 浅湖的贴水倒影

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

Two trial corrections failed the controls. Shortening the ray's normal offset removed legitimate dry-ground reflections near the lip. Restricting removal to the certified interior of a single triangle preserved the bank but left bright lines along triangle and block boundaries in the continuous lake. The released pack retains its previous reflection path while those seams are being addressed.

The in-game laboratory includes two spectator poses, `shallow_grazing` and `shallow_grazing_turn`, at the same eye position with one degree of yaw between them. In its deeper striped pool the center ray reaches the bed in both views at a 5° downward pitch. [Camera functions](../tests/water_lab/README.md)

The table characterizes release `fce9ae6`. A second native run on the lake-halo release `0b34522` reproduced all five classifications, peak mirror differences and coverage alpha values. Use `python -B tools/validate_gpu_lake_mirror.py --report D:/MinecraftShaders/artifacts/local-lake.json` on Windows with a fresh output path. Add `--expect-known-issue` when reproducing the historical defect. The default check permits a later fix to remove wet-bed hits while retaining the dry wall and both open-air pool-edge cases. [Published baseline](validation/WATER_LAKE_MIRROR_BASELINE.json) · [Halo-release rerun](validation/WATER_LAKE_MIRROR.json). To regenerate the figure, run `python -B tools/render_lake_grazing_views.py --report D:/MinecraftShaders/artifacts/local-grazing-views.json --plate D:/MinecraftShaders/artifacts/local-grazing-views.png`.

一项保守的实验只在阴影贴图中能确认同一个水面三角形时剔除反射。这会漏掉紧邻真实格边的水面，在连续湖面印出亮线。缩短射线出发时的法线偏移又会丢失池沿外的合法干地。当前开发包保留原有反射；这五组对照用于判断下一版能否同时通过这两关。

这组数据来自 Intel Iris Xe 绘制的固定场景。距采样点只有五厘米的池沿，足以让看似相同的低目标出现在干地上。统计以光线和有限网格的位置关系为依据。拿相机自己看到的水深，无法替镜像方向回答这个问题。
