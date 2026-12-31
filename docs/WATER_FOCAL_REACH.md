# 水下倒影为什么会随分辨率消失？ · How resolution changes underwater reflections

![两条追踪路径和水下灯带。Two measured GPU crops and an analytical diagram.](images/water-focal-reach.png)

水下 17 毫米，抬头 20°，在 90° 垂直视野下看一条固定的水底灯带。图左是 `04dd41b`，右边是本次修正。只渲染中央 64 × 1080 的窄条，放大了第 400 至 555 行。蓝绿色短线标出读数的位置。图像来自实际显卡，场景是合成测试池。示意图中的行号从画面底部开始计算。

When a submerged viewer looks along the surface, light from the pool floor can reach the eye by total internal reflection. This example needs two independent screen-space checks. Both have to finish before the floor can contribute any color.

| Path at (32, 510) | First row | Last row with the old 128 limit | Required row | Cells required |
| --- | ---: | ---: | ---: | ---: |
| 沿反射方向寻找池底 · Find the receiver | 298 | 171 | 136 | 163 |
| 核对反射路径上方的水面 · Check continuous coverage | 510 | 383 | 344 | 167 |

为什么寻找池底从第 298 行开始？光线从水面向下偏移少量距离，避开自身，再从沿反射方向前进 5 厘米的位置开始采样。镜头离水面很近，这段距离投影到屏幕上非常长。另一路从实际看到水面的像素出发，检查反射路径上方有无断开的水面、玻璃遮挡或深度冲突。

## 焦距和开销 · Focal length and cost

The [underwater resolve](../shaders/lib/water_underwater_resolve.glsl) measures focal length in pixels as half the render height times the absolute vertical projection scale. This lets the [screen trace](../shaders/lib/water_screen_reflection.glsl) cover a similar angle at different resolutions. The physical 64 m limit, grid spacing, near-plane protection and edge fade stay in place. Both checks still stop on conflicting evidence.

- 在极光海岸和极致档中，水下渲染、屏幕反射、阴影和浅湖修正同时开启时，只有全内反射使用额外步数。镜头离水面 3 厘米以内用完整增量，3 到 12 厘米逐渐收回，12 厘米以外恢复原预算。
- For a base of 64 or 128 steps, the respective target is 0.42 or 0.48 times focal length, capped at 256 or 320. These are tuning choices. At 1080 pixels and 90° vertical FOV the resulting limits are 227 and 260. A diagonal ray may visit two cells per extra step, so the separate surface check starts at 128 cells and adds twice the step increase.
- 只追踪屏幕上实际可见的颜色。高倍变焦、复杂的多层透明物、光图缺失和离开屏幕的物体仍会限制倒影。材料本身的折射率和水色没有改变。

## 实验 · Measurements

The table uses a flat pool with a solid-colored bed. Each entry describes one central ray, selected as close as possible to the same viewing direction. The illuminated bed in the figure is a separate run. The two lower resolutions also matched pixel for pixel across the whole strip.

| Height | Original 64 | Original 128 | Adjusted 64 | Adjusted 128 |
| ---: | --- | --- | --- | --- |
| 128, 256, 384 | Hit | Hit | Hit | Hit |
| 512, 720 | Miss | Hit | Hit | Hit |
| 1080 | Miss | Miss | Hit | Hit |

- [显卡结果](validation/WATER_FOCAL_REACH.json)中，1080 高度下打开和关闭 8 × 8 深度分块，两个版本各自的画面完全相同。在第 155 行添加不透明遮挡，在第 360 行分别添加额外图层、错误前景深度，三次都恢复原色。这些干扰都在原来的 128 格以外。关闭阴影、关闭浅湖修正或下潜到 15 厘米时，前后版本逐像素相同。
- The [lamp run](validation/WATER_FOCAL_REACH_PLATE.json) uses the actual tiled depth pass, resolve and final display. The single-layer water capture uses a vertex adapter. No FFT or temporal accumulation is involved. [Iris 1.10.5](validation/WATER_FOCAL_REACH_IRIS.json) processed 40 programs per revision. Only the two intended resolve fragments changed in this matrix.
- Intel Iris Xe，128 步档，64 × 1080 条带，每版各 64 次显卡计时。单独测量 `composite1`，中位数从 **0.986 增至 1.870 毫秒**。测量期间还有其他任务。这是靠近水面的密集反射场景，不能推算全屏游戏帧率。Minecraft 中的视角切换、实际开销和动态波纹仍需验证。

## 复现 · Reproduce

Use this revision and the `shaders` folder from `04dd41b` as BASE. Use fresh output paths. The figure uses Windows fonts.

```text
python tools/validate_gpu_water_focal.py --baseline BASE --report result.json
python tools/render_water_focal.py --baseline BASE --plate comparison.png --report lamp.json
python tools/validate_iris_water_patch.py --water-focal-reach --reference 04dd41b --iris-jar IRIS_JAR --report iris.json
```
