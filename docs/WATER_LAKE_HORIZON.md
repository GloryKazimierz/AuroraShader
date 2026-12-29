# 地平线和最后一个像素 · The last pixel at the waterline

![同一组水底灯带在三个仰角下的倒影 · Reflection of a fixed floor at three elevations](images/water-lake-horizon.png)

镜头在水下 17 毫米，只有仰角在变化。灯带固定在世界坐标上。观察 20° 时中间那条倒影。图中只有合成测试池，最终颜色由光影包的 `final` 程序输出。相机采样分辨率为 192 × 128，裁切后放大 5 倍。

At 20° the previous shader lost a reflection even though the floor remained visible. The [grazing-angle change](WATER_GRAZING.md) retained water that reached the camera samples. Here, there is no water at the last sample centre. The renderer needs another view of that part of the lake.

## 半个像素的距离 · Subpixel geometry

以左下角为原点，用像素为单位测量高度。仰角 20°、垂直视野 90°、画面高度 128 时，地平线位于 `64 × (1 − tan(20°)) ≈ 40.706`。观察像素 (96,60) 时，反射光线在第 16 行碰到水底。把命中点沿竖直方向投回水面，再投到屏幕上，高度约为 40.829。

| Screen Y | What the camera sees | 含义 |
| --- | --- | --- |
| 41.500 | A measured top | 上一行有水面记录 |
| 40.829 | Projected endpoint | 实际需要确认的位置 |
| 40.706 | Horizon | 视线与水平面平行 |
| 40.500 | Centre of row 40 | 最后一行的像素中心朝向水下 |

The endpoint and the sample centre occupy the same pixel on opposite sides of the horizon. Extending the previous pixel could span several blocks and bridge a gap at the bank. The [light-space check](../shaders/lib/water_lake_exit.glsl) instead uses the existing top-face observations from the shadow pass.

## 用第二个视角核对 · A second view

1. 屏幕路径上已经看到的水面必须在同一高度，允许误差 0.25 毫米。只有最后一个像素完全没有水面或遮挡记录、中心视线朝下且后方有匹配的不透明场景快照时才继续。其他情况下保留原来的判断。
2. 把整条反射路径沿竖直方向投到水面，按世界坐标逐格检查，最多 24 格。使用相机相对坐标和相机坐标的小数部分，避免远离原点时丢失小数精度。
3. 每格取 (¼, ½) 和 (¾, ½) 两个位置。无论方格用哪条对角线拆分，这两个点都在不同的三角形内。两者的实际采样位置、三角形编号、格线、水位和阴影深度必须吻合。落在格角附近、超过检查范围或光图被遮挡时，保留原画面。

This path is available with **Aurora Coast** and **Caustics (Ultra)** under their existing underwater, reflection, shadow and lake guard settings. The lake record uses `shadowcolor0` on its own or `shadowcolor1` alongside caustics. The screen trace still supplies the receiver and radiance. The light map only confirms the projected surface. It cannot reveal enclosed air pockets below that surface or supply off-screen colors.

## 实测与边界 · Results and limits

取像素 (96,60)，用 `Y = 0.2126 R + 0.7152 G + 0.0722 B` 计算色调映射前的相对亮度。下表由五次 GPU 读回得到。旧版在 20° 突然暗下去，新版的变化方向保持一致。相邻角度最大跳变从 0.5114 降到 0.0808。这只描述该像素，图中倒影的边缘仍会随可见范围改变。

| Elevation | 19.50° | 19.75° | 20.00° | 20.25° | 20.50° |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previous Y | 0.706 | 0.625 | 0.114 | 0.506 | 0.448 |
| Current Y | 0.706 | 0.625 | 0.566 | 0.506 | 0.448 |

- 在固定底色测试中，20° 恢复 618 个像素。19.5° 原本有效的画面保持逐像素一致。右侧一格依次移除、切开 6 毫米、抬高 6.25 厘米、加上遮阳板，四次各有 109 个像素撤回，左侧保持不变。
- Eight central probes use an [independent double-precision calculation](../tools/validate_gpu_water_horizon_shadow.py) of the reflected direction, first floor hit, projected endpoint, two water legs and near-plane fade. The largest channel difference was below 0.00000025.
- 使用 Intel Iris Xe，192 × 128，两个版本每个角度各计时 64 次，仅统计 `composite1`。20° 中位耗时从 263.82 增至 360.39 微秒，19.5° 从 220.12 增至 228.98 微秒。测量时机器还有其他任务。这些数据不能直接换算成游戏帧率。
- [GPU results](validation/WATER_LAKE_HORIZON.json) include an extra layer, stale depth, a 1 mm camera-side step, disabled paths and the alternate sampler with an empty caustic map. [Iris checks](validation/WATER_LAKE_HORIZON_IRIS.json) cover 40 programs on each revision. [Five measured angles](validation/WATER_LAKE_HORIZON_PAN.json) use the illuminated floor shown above.
- 实测使用静水、单层水面顶点适配器、实际水面片元程序、实际阴影程序和额外深度读回。Minecraft 内的动态波浪、真实透明层排序、帧间稳定性及游戏用时仍需实测。水面处在光图范围外、被遮蔽或过于倾斜时仍可能缺少倒影。

## 复现 · Reproduce

Use the `shaders` directory from `c8540f8` for BASE and fresh output paths. The comparison plate uses Windows fonts.

```text
python tools/validate_gpu_water_lake_horizon.py --baseline BASE --report result.json
python tools/render_water_lake_horizon.py --baseline BASE --report pan.json --plate pan.png
python tools/validate_iris_water_patch.py --water-lake-horizon --reference c8540f8 --iris-jar IRIS_JAR --report iris.json
```
