# Clouds in lake reflections · 湖面的云影

在「水面与反射 → 反射与折射 → 可见云层倒影」选择「原生云面覆盖」。站在开阔水面旁，面向低处的太阳，让一片云经过太阳。水中的宽日晕应随云的遮挡变弱，云缝里仍能透出亮光。需要水体光学、屏幕空间反射和极光天空风格。选「关闭」可在同一机位对照。

![Native cloud geometry above a calm synthetic lake. Left is off, right is on. The upper pair uses opaque clouds and the lower pair uses 65% opacity.](validation/WATER_CLOUD_CAPTURE.png)

| Player setting | How it finds a reflection |
| --- | --- |
| Off | Retains the existing analytic sky, halo and aurora on a scene-trace miss. |
| Screen samples | Starts the reflected ray at the water, measures a visible cloud plane, then verifies four source pixels. Small holes visible only from the reflected viewpoint can disappear. |
| Native face coverage | On Minecraft 1.21.11 with Iris 1.10.5, also uses the boundaries of the actual cloud quad. The source pixel containing the reflected point must lie entirely inside that face. Other versions keep the existing sky fallback for this selection. |

**Why this changes the lighting.** A cloud's on-screen position belongs to the camera. A lake sees it from a second position. The pack recovers the observed height, intersects the wave's reflected direction with that plane, and projects the intersection into the scene. Along an unresolved sky ray, opaque clouds cover the halo and sky ribbons. A translucent cloud transmits the remaining fraction. An opaque scene hit keeps priority.

**数据从哪里来。** 云程序在颜色缓冲 7 留下云本身的线性颜色、有效透明度和深度，缓冲 8 记录材质标志与绘制次数。延迟阶段只传递可确认的一层早期云。后来绘制的玻璃、水或其他遮挡物会使记录失效。水面重新计算从水到云的空气雾，然后计算从水到相机的一段；这样看不到重复叠加的相机雾。这个选项复用已有缓冲，无需新增整屏纹理。

**Why a thin gap matters.** From the main camera, the test cloud with a narrow opening and the filled cloud produced identical sampled colors and depths. A separately rendered mirror camera saw sky through the opening. The left panel below shows where ordinary sampling filled it. The right panel tests the native face extent. Teal means the independent mirror saw a cloud there. Red means it saw sky. Requiring a whole pixel also loses some genuine reflections along adjoining faces. This is most visible on distant, small clouds.

![A native GPU diagnostic comparing screen samples with native face coverage. The second row contains the opening.](validation/WATER_CLOUD_FACES.png)

**验证范围。** 对照使用本机 Intel Iris Xe 和人为布置的云片、平静水面、独立镜像相机。Iris 的原生云专用转换器和驱动还链接了十二个程序组合。没有启动 Minecraft 实机游玩。屏外云、侧面、未能辨认的多层云与仅在镜像中可见的遮挡物仍受到屏幕信息限制。这个效果影响水中天空的可见度；地面的云影与水面太阳直射高光另有各自的光照路径。[采集与透明度](validation/WATER_CLOUD_CAPTURE.json) · [云缝与双面几何](validation/WATER_CLOUD_FACES.json) · [本机 Iris 链接](validation/WATER_CLOUD_IRIS.json)

To reproduce on Windows, use a fresh report and image path for each run.

```powershell
python -B tools/validate_gpu_cloud_reflection.py --report cloud-capture.json --plate cloud-capture.png
python -B tools/validate_gpu_cloud_quad.py --report cloud-faces.json --plate cloud-faces.png
python -B tools/validate_iris_cloud_routes.py --iris-jar $irisJar --report iris-clouds.json
```
