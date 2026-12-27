# Sunlight through cloud gaps · 云缝下面的水光

**站在湖边看得见太阳，为什么水面上的金色光带还会断开？**

相机和水面从不同位置看向太阳。想象平静的湖面，眼睛离水 4 米，太阳仰角 14°。在最亮的镜面反光处，可以把相机沿水面翻到水下 4 米，把折返的光路拉直。两条平行线与同一个水平云底的交点在水平方向相距

```text
2 × eye height / tan(sun elevation) = 8 m / tan(14°) ≈ 32.1 m
```

这个距离超过两个 12 米云格。眼睛能看穿的一条缝，可能正好让水面反光落进隔壁的云里。水面起波后，倒影沿每个波面的反射方向查询，直射高光仍沿太阳方向查询。

At the peak of a flat lake’s specular streak, the mirrored eye is twice the eye height below the real eye. Project both toward the sun. The two intersections with the cloud deck can be several cells apart. A clear line of sight to the sun tells us very little about the light reaching the lake. With waves, we trace the reflected sky and the direct light separately.

## Sunlight on the lake · 遮挡效果

![Old and new calm-lake crops and a map of which rays reach the sun](validation/WATER_CLOUD_GAP_GLINTS.png)

左、中两列是同一片合成湖水在修改前后的离屏渲染，使用同一个最终色调映射，关闭泛光。右列是独立几何判断与显卡结果的对照。金色表示穿过云缝，青色表示云下高光正确减弱，粉色表示仍漏掉的遮挡。中间图上方那条细亮线对应右图上方的一行漏判。测试云层是特意挖了两条缝的规则平面。

The first two columns compare the previous shader and the new one through the same display transform. The right column classifies the direct light only. Gold passes through the two open strips, teal hits a cloud and loses its glint, and pink hits a cloud but keeps its glint. The colored panel is a diagnostic, and the lake is an off-screen test scene.

## Reading the reflection test · 怎样读倒影图

![Diagnostic map of the same calm lake. Teal appears on both sides. Grey on the left turns amber on the right where a second projection finds an observed cloud.](validation/WATER_CLOUD_GAPS.png)

倒影测试使用交错的云格。左图清除所有已确认的天空标记，其余输入与右图相同。青色是两边都保留的 4,999 个像素，灰色变成琥珀色的 2,284 个像素是这次找回的倒影。图中颜色用来标记命中情况，游戏里的云色仍来自原始云面。

Both views use the same off-axis crop with 720p pixel spacing. The reference removes only the clear-sky marker. All 4,999 original samples kept exactly the same output. The 2,284 additional samples include 1,148 using a plain sky tag and 1,136 using a sky tag with one textured overlay. In 127 of those cases the center of the projected target pixel saw clear sky. An independent mirror ray intersected the authored cloud grid for each new sample. None fell into a hole.

| Cloud elevation · 云层仰角 | Original hits · 原有命中 | Recovered · 新增 | False clouds among additions · 新增误判 | Rejected after depth change · 最终深度改变后拒绝 |
| --- | ---: | ---: | ---: | ---: |
| [8°](validation/WATER_CLOUD_GAPS_08.json) | 3,129 | 1,064 | 0 | 1,064 |
| [14°](validation/WATER_CLOUD_GAPS.json) | 4,999 | 2,284 | 0 | 2,284 |
| [20°](validation/WATER_CLOUD_GAPS_20.json) | 7,024 | 3,428 | 0 | 3,428 |

Each angle places the test grid around a different viewing direction. Counts depend on the visible area and the grid pattern. Compare the two treatments within a row. [8° image](validation/WATER_CLOUD_GAPS_08.png) · [20° image](validation/WATER_CLOUD_GAPS_20.png)

## The two checks · 两次检查

1. **Can we measure a height?** The native path distinguishes one sky draw from missing data. A single textured sky overlay is allowed. Both opaque depths must be clear, the surface mask empty and the later ownership buffer untouched. The final depth must still be clear. A later opaque draw can otherwise overwrite the ownership tag with zero. Two vertical probes at 0.8% of the focal length in pixels, rounded and clamped to 1–32 px, look for measured native cells. One valid height suffices. Two must agree within 2 mm.
2. **Is there a cloud at the water ray’s intersection?** The height locates a point on a plane. Reproject the point and require a surviving cloud record or a still-open sky marker at the projected pixel center. In either case the exact point must lie at least 4.5 cm inside a measured cell at the matching height. Only this cell supplies radiance and opacity. A borrowed height never enables the four-sample fallback.

在原生云格模式中，天空和天体贴图向缓冲 8 分别写入字节值 `(64,1,0,0)` 和 `(16,0,1,0)`。只有单层天空或天空叠一次天体、两张深度纹理都为 1、表面标记为空，`deferred` 才在缓冲 7 留下 `(0,0,0,-4096)`。全零仍表示没有证据。后续透明层会让这条记录失效。后绘制的不透明物体可能把缓冲 8 写回零，所以使用天空标记前还要再检查最终深度 `depthtex0`，只接受深度仍为 1 的像素。

`composite1` 最多向上、向下各找一个实测云格，这两次查找最多读四次纹理，**只借高度**。两边高度差超过 2 毫米就放弃。接着从水面重新发射光线，在真正的落点确认云格并取色。像素中心即使看见晴空，像素内另一个位置也可能落进旁边的云格。这时同样要核对最终深度，确认真实交点落在可见云格里。云格边缘留出 4.5 厘米以抵消编码和变换误差。没有增加纹理或历史帧。

## What the light test measured · 光照对照

The sun test uses two open rows in an otherwise opaque cloud deck and a fixed calm lake. The camera looks through a gap. A separate CPU ray starts at each lit water point and intersects the known cloud geometry toward the sun. These counts describe one synthetic view.

| Light path · 光路 | Bright points · 高光点 | Dimmed before · 旧版遮挡 | Dimmed now · 新版遮挡 |
| --- | ---: | ---: | ---: |
| Intersects a cloud · 穿过云层 | 14,228 | 0 | 14,010 |
| Passes through a gap · 穿过云缝 | 6,738 | 0 | 0 |

只确认相机方向的天空能找回 13,366 个遮挡点。继续检查云边像素内部的位置，又能找回 644 个。把这些落点的晴空区域写入前景深度，同时保持太阳方向通畅，命中数恰好退回 13,366。仍有 218 个本应遮挡的点保留了高光。按线性 RGB 求和，位于云下的直射高光剩约 1.27%。真正穿过云缝的直射光全部保留。

With a known sky direction, 13,366 rays already have measured cloud centers at the target. Geometric tests at clear pixel centers add 644 hits. The direct glint retains 1.27% of its original energy on the cloud-bound paths. The 218 missed rays can still produce a thin bright line near a cloud edge. Early glass, a late cover, a late opaque depth at the camera direction and a missing height each restore the original glint.

### Where the bright lines come from · 为什么还有亮线

上方的细亮线包括 78 个像素。它们位于两块连续云格的接缝附近，离最近的真实开口超过 60 米。下方一行有 130 个像素，交点刚刚越过真实云缝约 6.6 毫米。另有 10 个点分布在其余五行。这两种情况需要分开看。前者还有机会从相邻样本找到同一块云，后者的距离已经小于单次格内坐标量化的误差上限。

Read `residual_rows` in the [light report](validation/WATER_CLOUD_GAP_GLINTS.json) from the bottom of the crop. Row 166 sits on an internal seam. Row 46 lies just 6.6 mm inside a real opening’s boundary. Across the entire cell a single coordinate can round by up to 23.7 mm. Shrinking the 45 mm guard to catch that line could also darken a genuine gap.

In a second set of reflection controls, all ten invalid inputs fell back to the original RGBA. Raising one of two observed heights by 25 mm rejected all 1,256 tested directions at 14° while leaving the other height and target intact. Large gaps with no nearby height, off-screen geometry and uncertain cell edges can still lose cloud cover. These are screen-space queries.

## Reproduce · 复现

Run from a full clone with the Windows OpenGL toolchain. Choose fresh paths on the project drive. The light test reads the shaders from `e027ba3` via local Git. With a shallow clone, supply `--baseline` pointing to that revision’s extracted `shaders` folder.

```powershell
python -B tools/validate_gpu_cloud_suite.py --out ../cloud-results --extended
python -B tools/validate_gpu_cloud_clear.py --angle 8 --report ../gap8.json --plate ../gap8.png
python -B tools/validate_gpu_cloud_clear.py --angle 20 --report ../gap20.json --plate ../gap20.png
```

已在 Intel Iris Xe 上运行离屏 OpenGL 绘制，天空、天体和云层的标记按配置在 CPU 上组合。单独用 Iris 1.10.5 的着色器转换器和显卡驱动完成 44 组链接检查。早期的 720p 和 1080p 镜像用例没有提供天空标记，仍用于检查缺少依据时的回退。Minecraft 实机绘制顺序、动态云层、帧时间和其他显卡待验证。

The GPU draws use controlled water and depth inputs. The standard mirror fixtures keep their sky tags empty to check the original fallback. The fixture combines sky tags on the CPU using the declared blend factors. The separate Iris transformation and driver link checks do not run the game. To inspect this in Minecraft, use **Native cloud cells** with a low sun over a lake. Keep the camera still as a cloud edge crosses the sun, then move behind glass and compare with the option off.

[Reflection and controls](validation/WATER_CLOUD_GAPS.json) · [Sunlight and baseline](validation/WATER_CLOUD_GAP_GLINTS.json) · [Iris routes](validation/WATER_CLOUD_CELLS_IRIS.json) · [Setup and mirror tests · 开启方式与镜像对照](WATER_CLOUD_REFLECTIONS.md)
