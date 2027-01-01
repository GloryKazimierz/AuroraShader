# 雨天光照和远处的阴影 · Rain and shadow distance

[五档雨量对照 / Open the local viewer](scene-coverage.html) → **晴雨光照 / Rain** · [维度与手持物 / Dimensions and foreground](SCENE_COVERAGE.md)

## 下雨之后为什么还像晴天

以前天色、云和雾都跟着天气变化，地形上额外加的方向光却一直很强。现在露天的受光面随雨势减弱，阴影面仍保留原有环境光。这样比较容易看清火把周围的路，也不会把游戏已经算过的光照再整体压暗一遍。

[延迟着色](../shaders/deferred.fsh)把雨量平滑映射到直射光强度。通常晴天保留 100%，半雨保留 60%，满雨保留 20%。这里的 20% 是本光影附加的直射部分，与整个画面的亮度不同。日月调色和传给水体光学的直射占比也用同一权重。雨量是游戏提供的全局信号，不能判断某一块地面上方是否有屋檐。旧颜色模式和调试视图不施加这层天气调节。

| 雨量 / Rain | 额外直射 / Direct scale | 之前 ΔR | 现在 ΔR |
|---|---|---|---|
| 0% | 100% | 0.137500 | 0.137500 |
| 25% | 87.5% | 0.136572 | 0.119500 |
| 50% | 60% | 0.135644 | 0.081386 |
| 75% | 32.5% | 0.134716 | 0.043783 |
| 100% | 20% | 0.133788 | 0.026758 |

ΔR 来自同一块测试平面，取亮面和完全遮挡面的线性红色通道之差。预览里的第三块颜色是完全遮挡，中间一块有三分之一的光路畅通。比较的是同一雨量下两个版本的差异。

## 为什么远处的阴影会突然消失

[阴影贴图](../shaders/lib/shadow.glsl)只记录光源视野之内的东西。迈过贴图边界时，旧版从完全遮挡直接跳到全亮。现在先按原有硬阴影、PCF 或 Poisson 算出可见度，再在贴图每侧最外面的 1/16 范围内平滑减弱遮挡，深度方向的两端各用 1/64。以 2048 贴图为例，左右各有 128 个像素用来过渡。这个距离随光源投影变化，不能当作固定的玩家视距。没有增加阴影采样。

**调试视图 5** 包含贴图边界的渐隐，但不随降雨变化。站在同一个位置切换晴雨，几何遮挡应保持不变。调试 4 的原始贴图和调试 6 的偏移量也不改。旧颜色模式保留原来的边界处理。

## How weather and visibility interact

The existing sky, cloud and fog palette already responded to rain. Extra daylight on terrain still gave sharp light–dark contrast. In the normal linear path, the new direct scale is `1 - 0.8 × smoothstep(0, 1, rain) × environment`. The environment gate excludes immersion, ceilings, End biomes and worlds without skylight, and fades with vision impairment. Shadow visibility, ambient light, block-light protection and the game's own lightmap remain separate. A global rain signal cannot detect a local roof. The table shows the measured difference in linear red between a lit and fully occluded sample on one synthetic plane.

Shadow coverage now fades toward the fully lit fallback at the edge of the light projection. Each XY border uses 1/16 of its axis, each depth plane 1/64. We apply the fade **after filtering** and keep the original tap count. This trades some outer shadow coverage for a smoother exit. Map coordinates vary with the light projection, so the transition has no fixed camera-space distance. Debug 5 shows the filtered geometric result before weather. Legacy mode keeps its original comparison behavior.

## 显卡测试 · GPU measurements

| Report | Coverage |
|---|---|
| [天气 / Weather](validation/WORLD_WEATHER.json) | Five rain levels, moonlight, vision, palette and map controls. Ten bypass checks include the End, no skylight, immersion, legacy and debug. |
| [边界 / Edges](validation/WORLD_SHADOW_EDGE.json) | 26 sweeps of 1,153 × 4 pixels, four filters, XY, corners, Z, clear and striped maps. On a fully occluded 256² map the maximum adjacent X step at 1/1024 spacing fell from 1.000 to 0.02343 for hard shadows. |
| [联合 / Combined](validation/WORLD_SHADOW_RAIN.json) | 55,344 pixels across four filter/axis pairs and three rain levels. Geometric visibility stayed identical across those weather changes. The directional fraction stayed within one half-float step. |
| [直射占比 / Capture](validation/WORLD_DIRECT_CAPTURE.json) | 72 producer samples, 47 valid fractions. Test inputs explicitly supply clear Overworld conditions and project inside the shadow map. |
| [Iris](validation/WORLD_LIGHT_IRIS.json) | All pack entries plus alternative profiles, debug 5, no shadow map and legacy color. |

以上来自 Intel Iris Xe 的合成输入。游戏内仍需观察晴雨切换、屋檐与洞口、长距离横移和低太阳高度下的阴影范围。尚无游戏帧耗数据。

These are synthetic Intel Iris Xe tests. Actual weather transitions, eaves, cave mouths, moving shadow limits at low sun and frame times remain unverified in Minecraft.

```powershell
$Previous = "89d87d1941701e0880a0b5be126cbf1b99837962"
python tools/validate_gpu_weather_light.py --reference $Previous --report docs/validation/local-weather.json
python tools/validate_gpu_shadow_edge.py --reference $Previous --report docs/validation/local-edge.json
python tools/validate_gpu_shadow_rain.py --report docs/validation/local-combined.json
python tools/validate_iris_water_patch.py --world-light --iris-jar $IrisJar --report docs/validation/local-light.json
```
