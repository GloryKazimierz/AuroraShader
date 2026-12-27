# Clouds in lake reflections · 湖面的云影

在「水面与反射 → 反射与折射 → 可见云层倒影」里选「原生云格」。在湖边面向低处的太阳，比较云盖住日晕和云缝露出天空时的水面。需要水体光学、屏幕空间反射、极光天空风格与独立混合支持。这个功能默认关闭，可以在同一机位切回「关闭」对照。

![The same analytic lake with reflection off and on. The upper cloud is opaque and the lower one has 65% opacity.](validation/WATER_CLOUD_CAPTURE.png)

| Setting | How it finds the cloud |
| --- | --- |
| Off | Keeps the analytic sky, halo and aurora on a scene-trace miss. |
| Screen samples | Intersects the reflected ray with an observed cloud plane and checks four source pixels. Narrow holes visible only from a reflected viewpoint can disappear. |
| Native cloud cells | On Minecraft 1.21.11 with Iris 1.10.5, looks for the intersection inside an observed 12 m cell. If that cannot be established, the four-sample path needs full face coverage at the projected pixel. Unknown versions keep the sky fallback with this setting. |

## Why the reflection moves · 倒影为什么会移动

The camera sees the cloud from the eye. Each wave sees it from its own position, along its own reflected direction. We estimate the cloud height from an observed underside, intersect the water ray with that plane and project the intersection back into the scene. A confirmed opaque scene hit keeps priority. A visible cloud transmits the sky behind it in proportion to its transparency. Air between water and cloud contributes fog once, then the path from water to the eye contributes its own fog.

低角度看湖面时，一个屏幕像素可能跨过好几块云的边界。只检查像素中心容易填平云缝，要求整个像素都落在一块云面内又容易漏掉远处的云。原生模式沿着反射方向求出具体交点，再判断交点有没有落在实测的云格里。水波改变的是这条反射线。

1. `gbuffers_clouds` 读取云面的真实顶点，沿水平轴检查两条边是否长 12 米，把格内 X、Z 位置编码到缓冲 8 的绿、蓝通道。每轴用 1 至 254，0 表示无法识别。红通道标记云，透明度通道累计绘制次数。
2. `deferred` 只保留没有不透明背景且只绘制过一次的早期云。缓冲 7 的红绿通道各存 `2 × 坐标码 + 线性色值`，完整像素把红通道写成 `−1 − 编码值`。蓝通道同时保存蓝色和不透明度，透明度通道用负的相机相对高度标记原生云底。缓冲 5 和 6 仍表示空场景，水底折射不会从这里读到云色。
3. `composite1` 用实测高度重建云底交点。12 米分为 253 段，四舍五入误差最多约 2.37 厘米。每条边再向内收至 4.5 厘米，给变换误差留空间。如果交点所在的像素已经被玻璃或其他材质遮住，就不能用旁边的云格把它补回来。

The packing uses the existing RGBA32F surface buffer. Native red and green radiance at or above 1.9999 is rejected to prevent rounding into another cell. Unrecognized dimensions use the whole-pixel check. Offscreen clouds, occlusion visible only to the mirror, cloud sides and ambiguous overlapping layers remain limitations.

## Mirror comparison · 独立镜像相机对照

A separately rasterized camera below the calm surface supplies the reference. The mirror's far clip is extended to avoid classifying a distant cloud as empty sky. The display sizes below specify pixel spacing. Each optical test draws a 136-pixel-wide crop, with an analytic water surface and real indexed cloud geometry. Counts are correct reflected pixels, followed by false clouds over clear sky. The middle column keeps the native producer and height measurement and disables only the cell intersection.

| Display spacing and cloud | Screen samples | Whole pixel | Native cells |
| --- | ---: | ---: | ---: |
| 720p, 8.0°, 100% opacity | 2,506 / 26 | 610 / 0 | 3,146 / 0 |
| 1080p, 14.0°, 65% opacity | 6,163 / 0 | 4,647 / 0 | 6,499 / 0 |

青色表示独立镜像相机也看到了云，红色表示把晴空错画成云，灰色表示镜像中确实有云但着色器没有采纳。三列依次是屏幕采样、要求整个像素在云内、按原生云格交点判断。

![Low elevation cloud test at 720p pixel spacing.](validation/WATER_CLOUD_CELLS_720.png)

![Translucent cloud at 1080p pixel spacing.](validation/WATER_CLOUD_CELLS_1080.png)

The separate slit test below uses nonstandard faces. Both the filled and open cloud produced identical color and depth in the main camera. The mirror saw the change. The whole-pixel fallback preserves this thin gap.

![Cloud center sampling and the conservative fallback on nonstandard cloud faces.](validation/WATER_CLOUD_FACES.png)

The early-glass fixture blocked all 189 selected reflected rays. Later glass or water also restored the control image in both optical crops. [Early glass](validation/WATER_CLOUD_CELLS_GLASS.json)

## Sun and moon glints · 云层与日月高光

A cloud in the mirror covers the reflected sky. A cloud between the water and the sun dims the direct glint. These rays can pass through different cells. With **Observed Cloud Reflections** and the **Sun and Moon Glints** enabled, the shader checks the active light direction separately, after the ordinary shadow and glint calculation. It multiplies only the direct term by `1 − opacity`. The cloud's alpha approximates light extinction. Cloud color does not tint the bed or add another layer of fog.

14° 太阳、平静水面和不透明云的离屏测试里，20,966 个有效高光像素中，有 18,570 个找到了光源方向的云。这里面有 4,650 个像素的镜面反射恰好指向云缝。沿镜面方向判断太阳遮挡会漏掉这些位置。

| Cloud opacity | Remaining glint energy over the tested crop |
| --- | ---: |
| 30% | 72.24% |
| 60% | 44.85% |
| 100% | 8.08% |

![Sun and full moon glints before and after attenuation.](validation/WATER_CLOUD_GLINTS.png)

左列保留高光的原始强度，右列应用云层遮光。两列使用相同的水底、天空倒影和显示变换。平静水面与规则的测试云格会让遮挡边界很明显。右列仍有亮斑，部分来自屏幕信息不足的区域。这是验证用的裁片，不能代表完整游戏画面。

Only the supported portion of the crop is attenuated. The samples use the opacity byte actually stored by the cloud pass. A completely opaque cloud can still leave glints where the light ray has no usable observation. The test also checks the phase-dependent moon, full terrain shadow, early and late glass, a light outside the screen and disabled cloud sampling. Loss of the light-direction sample at the edge of the screen can still cause a brightness change. This is a screen-space approximation. [Direct glint checks](validation/WATER_CLOUD_GLINTS.json)

## A shallow viewing angle · 低角度的精度

在极低的 192 × 112 测试分辨率下，向上看 8° 时，一个像素覆盖很长一段云底。光栅化会把三角形顶点稍微挪到更细的像素网格上。直接使用插值出来的格内坐标，最大误差约 9.3 厘米。现在先让像素中心的射线与同一云底平面相交，再用交点和实际插值点之间的差值修正格内坐标。这一组的最大误差降到约 2.36 厘米，保留 4.5 厘米的内缩量。

For the native path, orientation comes from derivatives of interpolated view-space positions. At high display resolutions, differentiating inverse-projected depth can turn a horizontal surface into an apparent slope or do the reverse. A separate yawed camera at 27° tests both windings and a deliberately tilted deck at 720p, 1080p and 2160p spacing. The whole-pixel check includes an extra 1/256 pixel around each corner for rasterization. All 123,347 certified pixels kept all four corners within their face. The tilted deck produced zero eligible samples. [Yawed geometry](validation/WATER_CLOUD_CELLS_ANGLES.json) · [Earlier measurement and correction](validation/WATER_CLOUD_CALIBRATION.json)

本机 Intel Iris Xe 离屏绘制使用了合成场景。Iris 专用转换与驱动链接覆盖关闭、屏幕采样、原生和未知版本回退。游戏内实际的云层绘制顺序、资源包、帧时间和其他显卡仍待确认。以上图片均为验证图。

[Cloud sampling](validation/WATER_CLOUD_CAPTURE.json) · [Slit](validation/WATER_CLOUD_FACES.json) · [720p](validation/WATER_CLOUD_CELLS_720.json) · [1080p](validation/WATER_CLOUD_CELLS_1080.json) · [Glass](validation/WATER_CLOUD_CELLS_GLASS.json) · [Geometry](validation/WATER_CLOUD_CELLS_GEOMETRY.json) · [Iris](validation/WATER_CLOUD_CELLS_IRIS.json)

To reproduce on Windows, use fresh output paths, the repository's native OpenGL toolchain and the matching local Iris jar.

```powershell
python -B tools/validate_gpu_cloud_suite.py --out ../cloud-results
python -B tools/validate_gpu_cloud_glints.py --report ../glints.json --plate ../glints.png
python -B tools/validate_iris_cloud_routes.py --iris-jar $irisJar --report ../iris-clouds.json
```
