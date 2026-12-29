# 跟着溪流看水纹 · Following a ripple downhill

在 **水面 / 极光海岸** 中打开 **水流方向**，找一段水从方块角落斜着流下的浅溪。看着同一块水纹顺坡移动时，亮暗纹理应该跟着它走。平坦湖面的波浪和垂直瀑布仍使用原来的算法。

Choose **Water / Aurora Coast** with **Water Currents** on. Look for water flowing diagonally off a corner. This change helps a ripple remain recognizable while it travels downstream. The horizontal speed of 1.28 blocks per second is a visual design choice. It does not drive Minecraft's fluid simulation.

![沿坡移动的相机 · A camera tracking downhill](validation/WATER_DIAGONAL.png)

上图的相机沿对角线跟随水流，所以位置相近的纹理表示水纹移动正确。每张图都在相同时间分别开启和关闭流向，相减得到法线变化，再以统一色标显示倾斜方向。深色区域表示该方向上的变化小。上下两行使用相同的色标。图中没有水的最终颜色。

These are native OpenGL captures of the production water fragment shader with a synthetic sloped plane. A moving camera follows the target velocity. The colors encode a signed projection of the difference between flow-on and flow-off normals. Similar patterns across the **bottom row** mean the ripples traveled with the camera.

## 为什么斜流会变淡 · Why the old ripples faded

[流向函数](../shaders/lib/water_flow.glsl)把重力投影到水面，沿坡最陡的方向得到切向速度。原版让同一组水纹分别沿 X、Y、Z 轴移动，再按权重叠加。即使相机跟对了水流，三个波的相位也会互相抵消。水纹会变淡，随后又在别处出现。

现在每个象限有一组固定的对角相位。沿 X、Z 各走一格时，参考坡面下落四分之一格。越接近对角方向，越多使用该象限的相位。接近正轴或瀑布时，权重平滑回落。固定方向让相邻三角形共享相位，避免把每个三角形的坡度直接取整而产生接缝。

The old axis components could cancel each other. Each quadrant now has one additional downhill direction. For each of the existing three modes, the integer harmonic is the nearest integer to the dot product between its wave vector and that fixed direction. A smooth weight from the horizontal velocity components blends the diagonal phase into the original pattern on sloped tops. Integer harmonics preserve the 100 s loop at unit speed and the hour wrap. The shared frequency filter still attenuates subpixel waves. No new textures, passes, buffers or settings are needed.

## 量化对照 · Measurements

| 跟随相机 / Moving camera | 起始 / Start | 0.25 s | 0.50 s |
| --- | ---: | ---: | ---: |
| 原版水纹相似度 / Old similarity | 1.00000 | 0.89967 | −0.11180 |
| 新版水纹相似度 / New similarity | 1.00000 | 0.99985 | 0.99973 |
| 原版强度 / Old RMS | 100% | 70.300% | 42.209% |
| 新版强度 / New RMS | 100% | 100.001% | 99.993% |

**采集层。** 对 320 × 180 个像素逐点取三分量法线的差，比较其相对起始时刻的余弦相似度和均方根强度。两版关闭水流时的原始读数完全一致。开关水流没有改变深度。[采集数据](validation/WATER_DIAGONAL_CAPTURE.json)

**Capture.** Twelve draws cover two revisions, three times and both states of Water Currents. The table measures the complete normal difference across 57,600 pixels. Both versions preserved depth and matched byte for byte with currents off.

**方向与边界。** 另一组测试直接检查四个对角坡向，每个方向 4,096 个点。在顺流、逆流和相机静止三种对照中，只有顺流跟踪在四个方向上都超过 0.9999。正轴溪流、静水、瀑布三个对照组逐点无差异。这个测试隔离了水流本身，所以数值与上图不同。[四方向数据](validation/WATER_DIAGONAL_FIELD.json)

**Trade-off.** A 1,440-step sweep rotates the slope by 0.25° at each step. The largest change in one component increased from 0.000445 to 0.001138. Fine variations in slope can have more influence now. Actual transitions between adjacent Minecraft triangles still need visual inspection. The four reference slopes are deliberately symmetric. They cannot establish exact speed on every slope.

斜率变化的影响有所增加，每转 0.25°，最大分量变化从 0.000445 增至 0.001138。实机应特别观察两个不同坡度的方块相接处、流入静水的位置和瀑布顶部。这里未测试游戏内接缝、反射连续性或帧率。另一次 CPU 估算提示，流向为 1∶3 的斜坡可能出现方向更准、振幅反而更低的情况。泡沫历史依旧随波面位移，尚未接入河道输运。A separate CPU estimate also suggested that some 1∶3 slopes lose amplitude despite tracking the right direction. Foam history still follows wave displacement. This change only advects the current contribution to the water normal.

[溪流与交互涟漪 / Current and interaction checks](validation/WATER_DIAGONAL_GPU.json) · [Iris 变换与显卡链接 / Iris patch and link](validation/WATER_DIAGONAL_IRIS.json)

后续的[全方向测量与掠角高光](WATER_SLOPE.md)验证了 1∶3 的问题，并改进了非对称溪流。The [next revision](WATER_SLOPE.md) measures the weaker off-axis streams and compares three interpolation curves.

## 复现 · Reproduce

本页对应提交 `727a98a`。Use that revision to replay the exact 1∶1 comparison.

沿用[岸线测试环境](WATER_SHORE_SCALE.md)。OLD_SHADERS 指向 `fff41ab830a07f13d8971d82444709cc512db305` 导出的 shaders 目录。Use the previous shaders directory, a full Windows checkout and fresh output names.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_diagonal.py --baseline $env:OLD_SHADERS --report field.json
python -B tools/render_water_diagonal.py --baseline $env:OLD_SHADERS --shaders shaders --report capture.json --plate slope.png
python -B tools/validate_gpu.py --suite water-motion --report motion.json
python -B tools/validate_iris_water_patch.py --water-current --reference fff41ab830a07f13d8971d82444709cc512db305 --iris-jar $env:IRIS_JAR --report iris.json
```
