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

左、中两列是同一片合成湖水在修改前后的离屏渲染，使用同一个最终色调映射，关闭泛光。右列是独立几何判断与显卡结果的对照。金色表示穿过云缝，青色表示云下高光正确减弱，粉色表示仍漏掉的遮挡。右图的下方仍能看到少量粉色点，它们恰好落在真实云缝的边缘。测试云层是特意挖了两条缝的规则平面。

The first two columns compare the previous shader and the new one through the same display transform. The right column classifies the direct light only. Gold passes through the two open strips, teal hits a cloud and loses its glint, and pink hits a cloud but keeps its glint. The colored panel is a diagnostic, and the lake is an off-screen test scene.

## Reading the reflection test · 怎样读倒影图

![Diagnostic map of the same calm lake. Teal appears on both sides. Grey on the left turns amber on the right where a second projection finds an observed cloud.](validation/WATER_CLOUD_GAPS.png)

倒影测试使用交错的云格。左图清除所有已确认的天空标记，其余输入与右图相同。青色是两边都保留的 4,999 个像素，灰色变成琥珀色的 2,285 个像素是这次找回的倒影。图中颜色用来标记命中情况，游戏里的云色仍来自原始云面。

Both views use the same off-axis crop with 720p pixel spacing. The reference removes only the clear-sky marker. All 4,999 original samples kept exactly the same output. The 2,285 additional samples include 1,149 using a plain sky tag and 1,136 using a sky tag with one textured overlay. In 127 of those cases the center of the projected target pixel saw clear sky. An independent mirror ray intersected the authored cloud grid for each new sample. None fell into a hole.

| Cloud elevation · 云层仰角 | Original hits · 原有命中 | Recovered · 新增 | False clouds among additions · 新增误判 | Rejected after depth change · 最终深度改变后拒绝 |
| --- | ---: | ---: | ---: | ---: |
| [8°](validation/WATER_CLOUD_GAPS_08.json) | 3,129 | 1,064 | 0 | 1,064 |
| [14°](validation/WATER_CLOUD_GAPS.json) | 4,999 | 2,285 | 0 | 2,285 |
| [20°](validation/WATER_CLOUD_GAPS_20.json) | 7,024 | 3,431 | 0 | 3,431 |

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
| Intersects a cloud · 穿过云层 | 14,228 | 0 | 14,088 |
| Passes through a gap · 穿过云缝 | 6,738 | 0 | 0 |

相机方向的天空标记让我们能估计附近云层的高度。用这个高度重新追踪水面到太阳的光路，13,444 个命中点的目标像素中心能看见云。再检查像素内部的位置，又找回 644 个。用前景深度挡住这些晴空像素，同时保持太阳方向通畅，命中数恰好退回 13,444。最终还剩 140 个本应遮挡的点保留了高光。按线性 RGB 求和，云下的直射高光能量剩约 0.93%。真正穿过云缝的直射光全部保留。

Of the 14,088 correctly dimmed points, 13,444 have a cloud at the projected pixel center. Geometric tests at clear pixel centers account for another 644. Early glass, late cover, a late opaque depth on the camera ray and a missing height each restore the original glint. A separate test covers only the other sky pixels and removes those 644 hits.

### A bright line between cells · 解决云格接缝漏光

![The earlier four-candidate result. A thin line appears near the top of the middle column and in pink at right.](validation/WATER_CLOUD_GAP_GLINTS_INITIAL.png)

上图保留了前一版 `ad224d7` 的结果。看中间一列的上方。那条横线的 78 个像素距离真正的云缝超过 60 米。它们恰巧落在两个相接的云格之间。用 8 位数记录 12 米范围内的位置，一次解码最多会有约 2.37 厘米的舍入误差。为了避免把晴空误画成云，程序会在每个格子的边界向内留出 4.5 厘米。两个格子都向里缩，就可能在连续云层里露出一条细亮线。

The earlier four-candidate result left a seam between two occupied cells. A single 12 m cell coordinate can round by 23.7 mm. The 45 mm guard also leaves room for projection and rasterization error. We keep that margin and use one more measurement of the same cell only when the first four fail close to the edge.

1. 只有借用高度、目标像素有真实云格、前四个样本都没有通过，且至少一个交点落在格内的安全余量区时，才检查第五个位置。
2. 沿屏幕竖直方向，从余量最大的样本向四点范围外走一格。新旧样本每个水平方向的原点估计要相差小于 9 厘米，各自相对云底高度的误差不能超过 2 毫米，颜色和透明度差不能超过 0.002。
3. 目标、原样本和补充样本都要通过最终深度和场景遮挡检查。补采样仍需证明交点在边界内超过 4.5 厘米。云层写入非空深度时，这一步自动停用。

Only 88 of 20,966 lit receiver rays attempted another measurement in this crop. Nine distinct extra source pixels restored all 78 points along the upper line. One candidate involves multiple texture reads. Moving the sampled cell, changing its height or color, covering it or removing its record each canceled the extra hits. When all 11,968 observed cloud pixels wrote nonempty depth, the original four-candidate decisions stayed intact. See `cases[1].retry` in the [light report](validation/WATER_CLOUD_GAP_GLINTS.json).

剩下的 140 个点中，有 130 个离真实云缝只有 6.6 毫米，另外 10 个散落在五行。实测中，云下漏出的高光能量从 1.27% 降至 0.93%。这项修正针对连续云格的接缝。真正的云边仍可能出现一条细线。

Of the 140 remaining misses, 130 are only 6.6 mm inside a true cloud edge. The other ten occupy five rows. The RGB energy left under the opaque cloud fell from 1.27% to 0.93%. The early depth and ownership checks remain necessary whenever the camera or the cloud layer moves.

In a second set of reflection controls, all ten invalid inputs fell back to the original RGBA. Raising one of two observed heights by 25 mm rejected all 1,256 tested directions at 14° while leaving the other height and target intact. Large gaps with no nearby height, off-screen geometry and uncertain cell edges can still lose cloud cover. These are screen-space queries.

## Cost of checking a cell seam · 接缝检查的代价

在 Intel Iris Xe 上，使用同一张 136 × 405 像素的湖面裁片，对比修正接缝前的 `ad224d7` 与当前版本。计时覆盖 `composite1` 在整个裁片上的合成过程，像素间距与 720p 画面一致。没有测量整帧或 Minecraft 帧率。

| GPU query · 显卡计时 | Median · 中位数 (µs) | P10–P90 (µs) |
| --- | ---: | ---: |
| Original four samples · 原四点 | 1236.87 | 1173.90 to 2404.12 |
| With retry · 允许补采样 | 1282.48 | 1209.31 to 2483.42 |
| Paired change · 每组差值 | 57.58 | -635.62 to 850.20 |

Each of four batches starts with 16 warm-up draws. The timer alternates the two production programs in four-draw blocks, with the first implementation reversed in batches two and three. There are 128 queries per version. Each paired change subtracts the earlier two-draw mean from the new two-draw mean in the same block. The median paired change can differ from the difference of the two medians. The middle 80% spans both signs on this shared GPU. [Raw GL timer data](validation/WATER_CLOUD_SEAM_TIMING.json)

同一显卡上每轮预热 16 次，再用两版程序交替绘制。每个四次绘制的小组中，两版各画两次，先分别求均值再相减。表中最后一行是这 64 个差值的分布。中间 80% 的差值跨过零点，同一组测试里有快有慢。

## Reproduce · 复现

Run from a full clone with the Windows OpenGL toolchain. Choose fresh paths on the project drive. The light test uses `e027ba3` as its baseline. The timer compares with `ad224d7`, which already includes the clear-sky correction. With a shallow clone, supply `--baseline` pointing to the corresponding revision’s extracted `shaders` folder. Run the timer after all other GPU tests finish.

```powershell
python -B tools/validate_gpu_cloud_suite.py --out ../cloud-results --extended
python -B tools/validate_gpu_cloud_clear.py --angle 8 --report ../gap8.json --plate ../gap8.png
python -B tools/validate_gpu_cloud_clear.py --angle 20 --report ../gap20.json --plate ../gap20.png
python -B tools/validate_gpu_cloud_glint_clear.py --seam-check --report ../seam.json --plate ../seam.png
python -B tools/benchmark_water_cloud_seam.py --report ../time.json
```

已在 Intel Iris Xe 上运行离屏 OpenGL 绘制，天空、天体和云层的标记按配置在 CPU 上组合。单独用 Iris 1.10.5 的着色器转换器和显卡驱动完成 44 组链接检查。早期的 720p 和 1080p 镜像用例没有提供天空标记，仍用于检查缺少依据时的回退。Minecraft 实机绘制顺序、动态云层、帧时间和其他显卡待验证。

The GPU draws use controlled water and depth inputs. The standard mirror fixtures keep their sky tags empty to check the original fallback. The fixture combines sky tags on the CPU using the declared blend factors. The separate Iris transformation and driver link checks do not run the game. To inspect this in Minecraft, use **Native cloud cells** with a low sun over a lake. Keep the camera still as a cloud edge crosses the sun, then move behind glass and compare with the option off.

[Reflection and controls](validation/WATER_CLOUD_GAPS.json) · [Sunlight and baseline](validation/WATER_CLOUD_GAP_GLINTS.json) · [Iris routes](validation/WATER_CLOUD_CELLS_IRIS.json) · [Setup and mirror tests · 开启方式与镜像对照](WATER_CLOUD_REFLECTIONS.md)
