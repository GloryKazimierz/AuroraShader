# 贴近水面的全内反射 · Internal reflection at the near plane

![一个像素的实测通道值 / Measured blue at one pixel](images/water-internal-edge.svg)

水下斜看池面，视线超过临界角，会看到水下物体的倒影。镜头离水面只有一两厘米时，水面可能还在画面里，倒影却提前消失了。这里通过改变光线的出发位置，保留已经能看见的倒影。

At a grazing angle the exit can reflect the pool floor back toward the camera. A small offset keeps the trace from starting on its own surface. When that offset crosses the camera’s near plane, the trace rejects the origin even if the actual interface is still visible. The resulting pop happens before the surface itself disappears.

## 用尺子量一下 · Geometry

以水面朝上的单位法线为竖直方向，取反射光线通常使用的 **1 厘米向下偏移**。镜头抬高 20° 时，这 1 厘米会使起点沿视轴向相机靠近约 3.42 毫米。测试相机的近裁剪距离为 50 毫米，另保留 0.1 毫米保护距离。水面的轴向深度低于约 53.52 毫米时，旧的反射起点就不能用了。

For an exit at **52 mm** of axial depth there is only **1.9 mm** of usable axial clearance. Dividing by `sin(20°)` allows roughly **5.55 mm** of downward displacement. The [origin calculation](../shaders/lib/water_underwater_resolve.glsl) reserves one more micrometre of axial clearance for rounding. The shader takes the actual projection and camera rotation each frame. The numerical example is specific to this test.

只在全内反射且常规偏移会越过保护线时缩短偏移。已经进入保护区的水面仍要通过原来那道深度检查。光线不会被推回可见区域。已有的反射方向、菲涅尔系数、吸收、散射和[近裁剪淡出](WATER_EXIT_FADE.md)均保持原样。

The exit must still be present. The ray must reach an unobstructed underwater receiver and the projected footprint must remain inside the measured pool. A hidden receiver, an intervening transparent draw, a gap in the exit or an off-screen path can still leave the original pixel untouched. A missing floor never becomes a sky ray.

## 如何读图 · Reading the plot

每个点是同一像素的 OpenGL 线性蓝通道值。横轴是沿相机视轴到水面的距离，和眼睛在水面下的垂直深度不同。两条折线连接相同的采样位置。旧曲线在 53.52 毫米附近陡降，是因为前一个采样点的起点还在保护区内，后一个采样点已经能找到水底。

The two closest probes differ by **0.03 mm of axial depth**. The change in linear blue fell from **0.010283** to **0.000161** at that pixel. These are paired samples of a synthetic floor with fixed input lighting. They quantify one discontinuity and do not measure temporal stability throughout the game.

- [逐点数据 / Native readback](validation/WATER_INTERNAL_EDGE.json) — 12 positions × 24 floor probes. The double-precision calculation intersects a physical floor three metres below the exit, checks the projected receiver row, then evaluates the two water legs at its sampled depth. The largest absolute channel error was below 0.00000056.
- 斜视测试保留了五组旧场景。其中一组在第 54 行恢复 82 个像素，其余四组逐值一致。每个新命中都要满足旧偏移已被裁剪、原像素保留原色、真实水面可见且入射角超过临界角。另有七组反例和两幅透射对照。
- [Iris 对照 / Offline Iris comparison](validation/WATER_INTERNAL_EDGE_IRIS.json) — High, Ultra, Aurora and High with opaque depth tiles disabled were the four changed fragment programs. All 17 sky marker paths remain present. The ten compute readbacks matched. No game world or Minecraft frame was captured.

## 开销 · Timing

[成对测量 / GPU timing](validation/WATER_INTERNAL_EDGE_COST.json) uses 64 queries per version and scene on Intel Iris Xe. It times only `composite1` in a **96 × 64** fixture at the same camera angle.

| 镜头距水面 / Immersion | 旧版 / Before | 新版 / After | 改变的像素 / Changed pixels |
| --- | ---: | ---: | ---: |
| 1.594 cm | 136.1 µs | 144.2 µs | 76 |
| 1 m | 341.9 µs | 341.1 µs | 0 |

表格使用通过独立池底求交验证的同一分辨率及采样行。两组计时都核对了读回值。驱动编译、上传、其他渲染阶段和游戏负载没有计入。不同帧的计时有波动，这个小视窗不足以推断全屏帧率。[水下天空对照图](WATER_WINDOW.md)在此次修正后重绘，输出文件逐字节相同。

## 半度之差 · A half-degree control

初次计时用的 192 × 128 水池没有恢复倒影，因此把它保留下来做第二组覆盖测试。相机浸深同为 1.7 厘米，仰角 20° 时，出口投影落在第 40 行。该行中心 40.5 低于水面地平线 40.706，缺少连续的水面记录，保留原色。仰角改为 19.5°，第 41 行中心 41.5 高于地平线 41.336，恢复了 96 个像素。两次都没有改变已命中的像素。

A screen-space path still depends on where the pixel centres fall. A half-degree tilt can change whether the last sample records an exit, even if the physical water plane is continuous. The first 192 × 128 trial became a negative control. The timing table uses the 96 × 64 geometry verified against the floor calculation. Off-screen or subpixel reconstruction remains unresolved.

## 复现 · Reproduction

从 Git 版本 `9cb6d45` 单独取出 `shaders` 目录作为旧版输入。在仓库根目录运行下列命令，输出路径需为空。绘图工具使用报告中的读回值。

Extract the previous shader tree from `9cb6d45` into a separate folder. Run from the project root with a MinGW compiler on PATH. Supply the local Iris jar as `$IrisJar`. The MSVC adapter supports `internal-edge`, `filter-cost --internal` and `iris --water-tir`.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_internal_edge.py --baseline ../reference/shaders --report ../edge.json
python -B tools/plot_water_internal_edge.py ../edge.json ../edge.svg
python -B tools/benchmark_water_filters.py --internal --baseline ../reference/shaders --report ../cost.json
python -B tools/validate_iris_water_patch.py --water-tir --reference 9cb6d457361fb417fac1f46325021696f57aa6f4 --iris-jar $IrisJar --report docs/validation/LOCAL_TIR_IRIS.json
```
