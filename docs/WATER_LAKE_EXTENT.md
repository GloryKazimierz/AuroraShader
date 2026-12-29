# 倒影应该停在哪里？ · Where should the reflection stop?

![同一段波纹，上方修复前，下方修复后。Paired GPU replay with a moving camera.](images/water-lake-extent.png)

上方为 `5cfd20a`，下方为本次修改。镜头在水下 17 毫米，从 19.5° 抬到 20.5°，水底铺有灯带。看灯带的末端，尤其是接近 20.17° 的一瞬间。原片有 13 次独立取样，动画以 12 帧每秒往返播放，放大了 5 倍。左侧残留的一块倒影来自光照图没有拍到足够宽的地面，下面单独测了这个现象。

This is a synthetic 192 × 128 pool on Intel Iris Xe. Both versions share a shadow pass and a single-layer vertex adapter with the pack’s water fragment shader. Six analytical wave bands change the normals over one second. Each side runs its own `composite1` and `final`. The capture reads raw raster depth separately and compares the stored exit depth to D24 within one unit. No FFT, history, flow or Minecraft session was used.

## 两种容易混淆的错误 · Two opposite errors

1. **倒影越过了岸。** 屏幕上最后一格虽然有水，像素中心看到的水面却可能比真正要检查的位置近几米。对于水平且有掠射标记的水面，先从光源方向确认这个中心确实有水。若还差半米以上，从目标沿反射路径回查，间隔 0.75 米，最多八次。每次都要求相邻四个光图像素无水、前后深度相符、地面比水面低 8 厘米以上，且采样处在有效范围内。满足这些条件才撤回倒影。没有地面记录时保留原判断。
2. **倒影在水中被切断。** 波纹可能让路径在最后一行横跨数格。一个略微朝上的像素中心也可能先看到水下的远墙。现在直接检查墙面相对水面的高度和前后距离。最多接纳最后一行连续四个缺失的格子，每格都必须排除额外图层和深度冲突，再从光源视角逐格确认整条路径上方的水面。

The [exit walk](../shaders/lib/water_underwater_resolve.glsl) checks each crossed screen cell. The [light-space test](../shaders/lib/water_lake_exit.glsl) can refute an overshoot or confirm a gap. The color still comes from an on-screen receiver. The two checks use different evidence because failing to see water from the sun does not prove that a roofed pool is dry. Narrow breaks, low sunlight, shadow-map coverage, non-level tops and hidden cavities can still defeat this approximation. Aurora Coast and Caustics (Ultra) use the existing lake guard. No new render target is allocated.

## 可复核的结果 · What changed

| GPU experiment | Result | 读法 |
| --- | --- | --- |
| Flat midline, six elevations | 76 → 0 disagreements out of 184 | 对照物理解与屏幕深度解。另有 8 点两者不一致，未计入 |
| 20⅙° | +640 flat, +882 moving | 整帧新增倒影像素，不能视为逐点正确率 |
| Moving at 20° | Two probes, two missing cells each | 左右两条斜向路径均恢复。插入遮挡后退回原色 |
| Fixed opaque light depth | Far edge Z = −14, −10, −4 | 两处探针依次为都亮、只亮一处、都不亮 |
| Wider dry floor at 19.5° | 382 fewer reflections, all left | 377 点在水域外，另有 5 点两种判据不同。未发现明确在水内的损失 |

- [GPU geometry and timings](validation/WATER_LAKE_EXTENT.json) cover nine injected conflicts, missing water tags, a disabled guard and alternate caustic routing. [Independent double-precision reference](../tools/water_extent_reference.py) tests the room and the depth sampled at screen pixel centers. [Animation data](validation/WATER_LAKE_EXTENT_PAN.json) records all forward frames.
- 只统计 `composite1`，每版每个计时角度各 64 次。19.5° 的中位耗时从 227.6 增至 291.9 微秒，20° 从 313.8 增至 322.7 微秒。机器同时运行其他任务。这些小画面的耗时不能换算成游戏帧率。
- [Iris 1.10.5 checks](validation/WATER_LAKE_EXTENT_IRIS.json) cover 40 programs per revision. Only the Aurora Coast and Ultra resolve fragments changed in the sampled matrix. In-game silhouettes, wave stability, overlapping glass and performance remain unverified.

## 分辨率会改变追踪距离 · Screen resolution matters

在视野和相机位置不变时，分辨率越高，同一条光线经过的像素越多。这里保持 90° 垂直视野，只画中央 64 像素宽的条带。取最靠近同一方向的像素，用实际 GPU 颜色是否偏离原色来判断倒影是否出现。两条路径分别是寻找水底、核对其上方的水面。

| Height | Trace steps | Surface cells | 64 | 128 |
| ---: | ---: | ---: | --- | --- |
| 128 | 20 | 21 | hit | hit |
| 256 | 40 | 41 | hit | hit |
| 384 | 58 | 60 | hit | hit |
| 512 | 77 | 80 | miss | hit |
| 720 | 109 | 112 | miss | hit |
| 1080 | 163 | 167 | miss | miss |

[Measured baseline and wider-floor control](validation/WATER_LAKE_EXTENT_REACH.json) use a separate [analytical count](../tools/water_horizon_reach.py). A hit can already be faint near the limit. These are individual rays at this revision, not whole-screen quality or performance scores.

## 复现 · Reproduce

Use this revision and the `shaders` directory from `5cfd20a` for BASE. Choose fresh output paths. The animation uses Windows fonts.

```text
python tools/validate_gpu_water_lake_extent.py --baseline BASE --report extent.json
python tools/render_water_lake_extent.py --baseline BASE --report pan.json --plate pan.png
python tools/validate_gpu_water_reach.py --report strip.json
python tools/validate_iris_water_patch.py --water-lake-extent --reference 5cfd20a --iris-jar IRIS_JAR --report iris.json
```
