# 从水下看地平线 · A missing reflection at the waterline

![同一组地砖与倒影，修复前后 · Underwater lanes before and after](images/water-grazing.png)

从水下 4 厘米处抬头 5°。下方三条金色线是水底的标线，上方对应的三条线来自全反射。两侧使用相同的场景、曝光和直接可见的地砖。这是显卡渲染的合成测试池，放大 6 倍展示，未在 Minecraft 内截图。

The reflected floor needs two kinds of evidence. First the camera must see the water interface where the ray turns. Second the view must show water over the path back to the floor. At a very shallow angle, a pixel can establish the second fact without being reliable enough to start a ray.

## 丢失的位置 · Where the data vanished

[上次的近裁剪测试](WATER_INTERNAL_EDGE.md)给合成阶段直接提供了水面记录，验证的是光线从哪里出发。这次把[实际水面片元程序](../shaders/lib/water_exit_capture.glsl)也放进测试。法线和视线的点积小于等于 0.03 时，旧的采集程序把水面当成遮挡物。这个阈值约等于视线与平面夹角 1.72°。即使出发点正确，远端缺一个样本也会让整条倒影消失。

In a 96 × 64 pool, the 20° camera at 15.94 mm immersion records 890 ordinary exits and 166 grazing samples. Reclassifying the latter restores 782 reflection pixels. Many paths can cross a single sample. All 166 retain their own native color. At 24 central probes the largest channel error against the independent double-precision floor calculation is below 0.000000035.

## 谁能使用这条记录 · Buffer contract

| colortex8 bytes | 含义 | Allowed use |
| --- | --- | --- |
| 1, block, sky, 1 | 正常水面 | Start an exit ray or verify its footprint |
| 1, 0, 0, 4 | 仰视近水平水面的掠射记录 | Verify coverage only |
| Red greater than 1 | 多层或遮挡 | Reject |

新记录沿用 7 号缓冲的几何法线和深度。只有[反射路径覆盖检查](../shaders/lib/water_underwater_resolve.glsl)接受标记 4，还会复核角度、深度、同一水位及独立的层数。它不提供天空光，也不能启动透射、反射或历史复用。标记 2 和 3 仍留给瀑布。诊断视图可能把新记录显示成紫色或蓝色，表示采集到了表面但没有对应的光线路径或未启用该项。

This applies to the reflected component, including mixed Fresnel paths. No extra sampler, history, wave evaluation or player option was added. Sampled coverage does not establish a solid water volume, an entire block face or a watertight shoreline. The top test uses the existing fluid classification. Level parts of a flow can count. Real overlapping geometry still depends on Iris blending and draw order.

## 怎么验证 · Reproduction

Use the shader directory from commit `477d549` as BASE and a fresh output directory for the files below. The plate uses Windows fonts. The [adapter](../tools/validate_gpu_water_horizon_capture.py) supplies a level, single-layer mesh with known window depths and runs the production fragment stage. The generated records go directly into composite1. The native blend is fixed. Wind, waves, FFT and flow are off. The comparison isolates ownership from animation.

```text
python tools/validate_gpu_water_horizon.py --baseline BASE --report result.json --plate plate.png
python tools/benchmark_water_filters.py --horizon --baseline BASE --report time.json
python tools/validate_iris_water_patch.py --water-horizon --reference 477d549 --iris-jar IRIS_JAR --report patch.json
```

[五组角度和 16 个对照](validation/WATER_GRAZING.json)涵盖反向绕序、侧壁、底面、玻璃、空隙、混叠、过期深度和关闭反射等情况。直视水面没有变化。192 × 128、入水 17 毫米时，仰角 19.5° 恢复 2,046 个像素，20° 仍然保留底色。后一种情况下末格中心根本看不到水面，单靠屏幕采样无法判断水面是否延续。

[GPU timing](validation/WATER_GRAZING_COST.json) on Intel Iris Xe, 64 queries per version and view. Median composite1 time for 96 × 64 increased from 119.68 to 162.58 µs in the grazing case and from 281.58 to 284.73 µs looking straight up. Both versions consumed identical textures. The old shader produced identical pixels with either capture. These draws exclude capture and game scheduling. [Iris translation and driver checks](validation/WATER_GRAZING_IRIS.json) are offline. Minecraft appearance, animated waves, frame time and transparent sorting remain unconfirmed.
