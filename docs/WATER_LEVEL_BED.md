# 为什么调高分辨率，湖里的灯又亮了？ · The missing strip of reflected light

![左图浅滩的灯影断开，右图灯影连上了。Synthetic window wall reflected in a shallow pool.](images/water-level-bed.png)

左图中，屋顶还在水里，窗户却少了一截。右图用相同的水深、法线、视角和 64 步反射预算。两幅图都经过 `composite1` 和 `final`。场景由程序构造，墙面距镜头 30 米，水深 10 厘米，眼高 2 米。这是显卡实验图。

In the left panel a horizontal band cuts through the reflected windows. The wall, water geometry and samples stay fixed on the right. The correction happens before tracing any reflection. The original shader had already abandoned its optical solution for those pixels.

## 相邻像素，两个距离 · What counts as an edge?

把一把尺子平放在桌上，从桌沿看过去。远端的一小段画面能覆盖很长一截尺子。湖底也一样。视线向下 5°，70° 垂直视角，720 行，眼高 2 米，水深 0.1 米。中心视线约在 24 米处遇到湖底。和上下邻居相比，沿视线前方的深度差分别约为 0.53 和 0.55 米。旧算法把超过半米的跳变当作几何边界。这三个点的实际海拔却一样。

For a horizontal bed, the center ray reaches it at `(eye height + depth) / sin(pitch)`. The neighbors have a different pitch. Near the horizon the depth difference grows rapidly even when the bottom is perfectly flat. More pixels reduce that difference, which explains why changing resolution used to change the water color.

[水体合成代码 · Water resolve](../shaders/lib/water_resolve.glsl) reuses the four reconstructed neighbors. The dot product of each offset with the world up direction measures its vertical component. The largest absolute height difference in the cross governs how much of the old depth penalty can be removed.

| 条件 / Condition | 充分支持 / Full support | 保留旧判断 / Original test |
| --- | --- | --- |
| 四邻域最大高差 / Maximum height difference | ≤ 2 mm | ≥ 8 mm |
| 最大邻点间距 / Farthest neighbor from center | ≤ 1.5 m | ≥ 3 m |
| 视线向下分量 / Downward eye-ray component | ≤ 0.12 | ≥ 0.18 |

中间区间平滑过渡，距离用平方值计算。即使三项都满足，修复也只撤销邻点深度惩罚。水面角度、水深、光程、屏幕边界、透明层计数和深度匹配仍按原规则处理。没有增加采样器、纹理读取或历史缓存。水面很远时，几块同高的石头之间也可能存在未采到的空隙，因此给邻点间距设了上限。

All three factors fade smoothly. The distance test works on squared length. A single off-plane neighbor cancels this extra support. The surface angle, path length, water depth, ownership, depth pairing and border fades still apply. The test has no knowledge of gaps between samples. It deliberately stops helping when the samples spread too far apart.

## 同一机位 · Fixed camera

[GPU 逐项读回 / Raw results](validation/WATER_LEVEL_BED.json) · [测试代码 / Fixture](../tools/validate_gpu_water_level_bed.py)

| 眼高 / 水深 (m) | 720 旧版 | 1080 旧版 | 2160 旧版 | 新版，三种间距 / All three |
| --- | ---: | ---: | ---: | ---: |
| 2 / 0.10 | 0.000 | 0.255 | 0.698 | 0.698 |
| 4 / 0.89 | 0.024 | 0.407 | 0.698 | 0.698 |

这里测的是光学结果和原生透明颜色的混合权重。黑色水底配红色原生底图，关闭天空与反射，读回 1 减红通道即可求得权重。理论值由保留下来的掠角渐变给出，约为 0.697668。这些数字不代表倒影的亮度或命中率。

The black-bed test isolates optical coverage at 5° using small crops with the pixel spacing of each listed height. In the separate window test, toggling screen reflections changed the linear red channel by more than 0.00001 at **0 of 1,520** samples before and **1,520 of 1,520** after. This counts visible contributions in a five-row strip. It does not count ray hits. The rest of the window image is displayed for context.

九项反例包括四个方向单独出现的 6.25 厘米台阶、覆盖标记、多层水、较近的透明深度、邻点颜色失效和深度不匹配。两版都保留原生颜色。稀疏采样、1.5° 和 15° 三个对照的中心值也一致。

For a game check, select **Water / Aurora Coast**, then look across a shallow pool at a lit facade. Lower the camera slowly, repeat at two render scales, and check a one-block step and a glass pane separately. The [offline Iris comparison](validation/WATER_LEVEL_BED_IRIS.json) checks transformed programs and compute readbacks. It cannot establish in-game appearance, fluid geometry, other drivers or FPS.
