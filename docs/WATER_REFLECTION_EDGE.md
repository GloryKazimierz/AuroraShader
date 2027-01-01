# 屋檐与窗光的倒影 · Window light beside a post

![月映湾夜景 · Moonlit Inlet with the updated reflection filter](images/water-reflection-edge-cove.png)

**试一试。** 在本地打开[灯廊对照页](water-reflection-edge.html)，点“局部放大 ×4”。再按一次 → 比较下面曲线的第 15、16 个采样。上方是完整水面合成，下方用单独的光线测试隔离取色误差。游戏内选择 **水面 / 月映湾** 即可。不需要新开关，默认 Balanced 保持原状。

Open the [local gallery](water-reflection-edge.html) and choose **Detail ×4**. Step from sample 15 to 16. The pictures show the actual water resolve. The graph uses a separate controlled ray sweep. In game, choose **Water / Moonlit Inlet**. This targets the shared optical reflection filter. No settings, targets, trace budgets or profiles changed.

## 同一扇窗为何突然变暗 · Why a window blinked

一条反射光线落在窗框边。横向隔壁是天空时，旧版沿窗框纵向混合亮窗和暗窗框。把天空换成一根更近的立柱，即使这根柱子没有挡住光线，横向的深度突变也会让旧版停止两个方向的插值。光线稍微挪过一个像素边界，反射亮度就会跳变。

现在仍然先确定光线撞到什么物体，再决定如何取色。[滤波器](../shaders/lib/water_reflection_filter.glsl)检查中心及四邻的颜色、深度和光照记录。只有这些记录全部可信、恰好一个轴的深度变化不连续，且该轴较大的深度差超过较小值的四倍时，才把突变侧排除。沿剩下的轴检查两段切线是否一致，只用中心和同方向的相邻像素。横跨立柱和对角线的颜色都不会进入这次插值。

The old filter could interpolate along a window beside open sky, then switch to the nearest pixel when a post occupied the gap. The ray still hit the same wall. A small move across the bright edge could turn a smooth change into a full-brightness jump.

The tracer still decides visibility first. The new branch requires five trustworthy samples. Exactly one axis must fail the existing eight-step D24 depth-linearity check, and its larger depth difference must exceed four times its smaller one. The outlying neighbour is excluded. The filter then reuses the single-edge tangent and plane checks. Only the intact direction contributes colour. Ambiguous depth changes, corners and malformed pairs retain the existing fallback.

四倍阈值是判断轮廓的经验值。它不能证明两个采样一定属于同一物体。缺少屏幕外信息、远处深度精度不足、细杆与多重透明层仍可能造成不连续。没有引入跨帧历史，也无法恢复被遮住的几何。

The ratio estimates edge separation and cannot identify objects. Off-screen geometry, depth quantization, very thin details and overlapping transparent layers remain limitations. There is no new temporal history or hidden-scene reconstruction.

## 三个层次的检验 · Three checks

1. **取色 / Reconstruction** · 四边、三个横向偏移、近柱、远墙、斜面共 3,072 个有效查询。沿窗框移动时，线性红色通道的最大相邻变化从 8.00 降到 0.705。9,216 个无效记录和歧义边界保持最近点。The analytic reference integrates a unit pixel over a moving light boundary. Switching the adjacent surface to clear sky now leaves all 3,072 accepted samples identical. The 9,216 rejection controls remain exact.
2. **可见性 / Visibility** · 每种配置追踪 960 条光线，其中 384 条被前景挡住。64 与 128 步、开关分块加速的四种配置中，新旧命中坐标、距离及置信度均逐字节相同。Opaque foreground samples return their own colour. An unpaired depth blocks the window. A ray beside the post still reaches the wall. At sample 15 → 16, the red channel goes from 4.493 to 3.788 instead of 8 to 0.
3. **完整水面 / Production resolve** · 保持水面法线只在竖直平面内倾斜，使光线不穿过相邻柱子。将柱子换成天空，查看每个倾角下紧挨柱子的 2,160 个水面像素。这项对照只统计同一画面里相邻物体造成的误差。The test changes the neighbouring post to a clear slot without changing the ray's horizontal coordinate. Counts below are HDR pixels that respond to this neighbouring post.

| 水面倾角偏移 / Tilt offset | 旧版受影响 / Before | 新版受影响 / After | 旧版 / Before µs | 新版 / After µs |
|---:|---:|---:|---:|---:|
| −0.1° | 511 | 0 | 562.094 | 555.620 |
| 0° | 497 | 0 | 608.400 | 593.164 |
| +0.1° | 501 | 0 | 587.158 | 573.274 |

Intel Iris Xe 31.0.101.3962，256×160 的合成灯廊，每个倾角、每版 64 次计时，只测 `composite1`。各组时间分布重叠，不能据此推断帧率提升。The timing ranges overlap. These medians exclude scene capture, uploads, compilation, bloom and readback. They do not establish a performance gain.

[完整夜景](images/water-reflection-edge-cove.png)与[原图](images/water-bed-motion-cove.png)相比，147,456 个像素中 77 个 HDR 像素、37 个显示像素变化，最大 8 位通道差为 5。屏蔽窗户对反射的贡献，两版各有 261 个 HDR 像素响应。In the 512×288 inlet with two FFT bands, the remaining scene and alpha checks pass. The change is localized. The synthetic gallery exaggerates the edge contrast to expose it.

**窗光开关 / Isolate the window.** 在[对照页](water-reflection-edge.html)选择“窗光开关”，比较[关闭](images/water-reflection-edge-muted.png)与[开启](images/water-reflection-edge-cove.png)。这两张图都用新版。房子仍亮着，水面形状和深度保持不变。只有用于反射的窗光输入发生变化。以左上角为原点，像素 (118, 180) 从深蓝 (7, 18, 32) 变成琥珀色 (219, 146, 72)。

Both images use the same build. Muting the panes in the reflection source leaves the cabin lit. The two images differ at 315 display pixels. This isolates reflected light in the new build. The 37 pixels above measure the impact of changing the filter.

## 验证与复现 · Reproduce

[光线与取色 / GPU probes](validation/WATER_REFLECTION_EDGE_GPU.json) · [完整回归 / Reflection matrix](validation/WATER_REFLECTION_EDGE_MATRIX.json) · [Iris 转换与链接 / Iris links](validation/WATER_REFLECTION_EDGE_IRIS.json)

五组测试分别在同一对着色器版本上执行，报告汇总了各组结果。下面的入口可连续运行。基线为 `3dbc280`。使用新的输出路径。The five test groups ran separately on the same two trees. The combined command also accepts the MSVC adapter. The optional inlet pass needs g++ for its FFT harness. Use fresh output paths at this revision.

```text
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include reflection-edge --cove --output D:/MinecraftShaders/window-check
python -B tools/validate_gpu_water_reflection_matrix.py --report docs/validation/local-window-matrix.json
python -B tools/validate_iris_water_patch.py --water-reflection-edge --iris-jar IRIS_JAR --report docs/validation/local-window-iris.json
python -B tools/validate.py --historical
```

**水下回归 / Underwater regression.** 旧测试假定视线与向上法线的点积不超过 0.03 时，水面一定不写出有效记录。基线与新版都能复现这项失败。近乎水平的出水视线会保留覆盖标记。测试现在逐像素核对 RGBA8 字节 (1, 0, 0, 4)、几何法线和光栅深度。正反两个朝向各有 70 个像素落在这个范围内。玻璃、岩浆、真实底面等七组无效输入仍按遮挡物处理。采集着色器没有改动。

The previous assertion failed on the baseline too. For these horizontal surfaces a small positive facing value up to 0.03 can carry the grazing tag. The updated test checks coverage, zero light, geometric normal and depth for these pixels. It requires the same blocker values as before for all seven invalid cases. Both windings give identical counts on the two revisions.

本轮包含 1,596 项独立 GLSL 检查和 187 项历史阶段对照。本机 OpenGL 完成 586 次回归绘制，覆盖反射、雾、水下出水和八个水线高度。两版分别链接 64 组 Iris 转换后的程序，其中 14 组片元代码发生变化。10 组计算结果读回一致。All 586 native regression draws passed, including reflected fog and eight waterline heights. The 14 changed fragment stages share the reflection filter. The ten compute readbacks match between revisions.

本机使用 Iris 1.10.5 / MC 1.21.11 的转换器和 OpenGL 驱动验证。未在 Minecraft 内启动存档验收。The native checks do not establish Minecraft draw order, other driver compatibility or gameplay FPS.
