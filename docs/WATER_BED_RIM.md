# 石阶边缘的折射渐变 · Water over a tile boundary

**看第 30 到 32 帧。** 在本地打开[逐帧对照](water-bed-motion.html)，选“格纹水底”，按两次 →。圆圈标出固定屏幕像素 (50, 36)，坐标从左下角起算。左图是 `e2b47a9`，右图是本次修正。两边使用同一组水波、光照与相机参数。游戏内仍选择 **水面 / 月映湾** 或 **水面折射 → 台阶水底**。

Open the [local viewer](water-bed-motion.html), select **Checker** and press → twice. The ring tracks screen pixel (50, 36) from the lower left. The left image uses `e2b47a9`. Both sides use the same camera and lighting. This change only affects stepped beds, including **Water / Moonlit Inlet**.

| 帧 / Frame | 前移 / Travel | 原权重 / Before | 新权重 / After | 格纹像素绿色通道 / Green before → after |
|---:|---:|---:|---:|---:|
| 29 | 58 cm | 3.30% | 3.30% | 130 → 130 |
| 30 | 60 cm | 4.57% | 4.57% | 130 → 130 |
| 31 | 62 cm | 100% | 22.30% | 140 → 132 |
| 32 | 64 cm | 100% | 48.03% | 140 → 135 |

## 为何会跳变 · Why the edge snaps

水底以 8×8 像素为一块，周围额外检查一圈。镜头向前移动两厘米，边上的一个深度样本从立面变成台面，整块就能走平面路径。尽管折射光线仍落在同一像素，原先只有台阶路径计算边缘覆盖，平面路径会立即恢复全部折射颜色。

现在平面命中通过路径、遮挡和 3×3 拟合后，才检查颜色采样方向。向前最远 3 像素、向后最远 2 像素的深度检查可能越过那一圈时，对该轴复用台阶路径的覆盖估计。两轴取较低值。它只削弱折射与原视线颜色的混合权重，不能把被挡住的水底变成有效命中。没有增加跨帧缓存。

A single depth sample can switch an 8×8 tile from mixed to planar while the ray still lands on the same shelf. The old planar path skipped the edge coverage calculation. After path and 3×3 validation, each axis now checks whether a search three pixels forward or two back can extend outside the one-pixel halo. Only those axes reuse the stepped coverage estimate. The smaller weight wins. This cannot select another receiver or reveal a hidden surface. It needs no history buffer.

The tile's height tolerance does not guarantee perfectly affine screen depth. The extra test targets transitions at tile boundaries. It does not evaluate every interior pixel or reconstruct missing off-screen geometry.

## 同机回放 · Measured motion

| 33 帧轨迹 / Sequence | 同面帧对 / Pairs | 权重跳变 > 0.9 / Large jumps | 跳变 > 0.5 | 权重均方变化降幅 / Mean squared change reduction |
|---|---:|---:|---:|---:|
| 直视立面 / Visible wall | 223,652 | 108 → 28 | 206 → 78 | 8.18% |
| 前景遮挡 / Near shelf | 220,918 | 82 → 12 | 1,478 → 1,444 | 5.44% |

这里统计的是相邻帧在同一真实表面上的折射权重。两条轨迹共检查 506,880 条光线，没有新增或丢失命中，19,064 条遮挡光线全部被拒绝。跨面样本的总权重不变。两段总权重分别只降 0.081% 和 0.079%。在均匀浅色材料上，正面轨迹的 HDR 颜色均方变化仅降低约 0.043%。近处遮挡轨迹只读回光线数据。中等幅度跳变仍存在。

The counts measure adjacent confidence changes on a consistent physical surface. Across 506,880 rays, no hits were added or lost and all 19,064 hidden rays were rejected. Total weight fell by less than 0.1% on either route. Cross-face weight stayed the same. Visible-wall HDR variation fell by only 0.043% on the solid-colour fixture. The near-shelf sequence tests rays only. Moderate changes remain, especially near silhouettes.

[固定场景 / Fixed views](validation/WATER_BED_RIM_STATIC.json) · 三个机位共 46,080 条光线。23,402 个既有平面命中的落点和光程全部相同。仅 144 个边缘权重变化，用已知世界坐标投影独立核对。横向和纵向各九个探针验证了渐变和遮挡。The three fixed views preserve all 23,402 planar pixel coordinates and path lengths. The 144 attenuated weights agree with independently projected geometry. Nine more poses repeat after a 90° camera roll.

## 成本与复现 · Cost and replay

[GPU 实测 / GPU results](validation/WATER_BED_RIM_GPU.json) · Intel Iris Xe 31.0.101.3962 · 320×192 · `composite1` · 64 queries per version and view

| 场景 / Scene | 原中位数 / Before µs | 新中位数 / After µs | HDR 变化像素 / Changed pixels |
|---|---:|---:|---:|
| 平底 / Flat | 718.328 | 741.026 | 0 |
| 直视 / Wall | 829.400 | 841.334 | 0 |
| 近遮挡 / Near shelf | 853.970 | 844.844 | 144 |
| 俯视 / Steep | 836.082 | 868.842 | 0 |

旧计时脚本要求正面石阶必须出现色差，本轮这张图恰好不变，因此旧脚本在保存两段运动数据后停止。保留原检查，新增四场景配对计时，分别记录每一场的色差与耗时。完整月映湾的固定夜景也逐字节匹配，未改陆地与透明度。对照图是合成场景，尚未在 Minecraft 或其他显卡上验收。

The original timing helper required a colour difference on its wall fixture. That image stayed identical, so the exploratory run stopped after saving both motion sequences. The historical assertion remains. A separate four-view paired measurement records both changed and unchanged cases. The full Inlet replay matches the previous night view. These measurements cover synthetic inputs on one driver, outside Minecraft.

本次报告汇集分开执行的运动、旋转、格纹、夜景和计时测试。下面的入口可以组合运行。Run on this revision with fresh paths. The recorded checks ran separately with the MSVC adapter. The optional inlet pass uses g++ for FFT inputs.

```text
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include bed-rim --cove --output D:/MinecraftShaders/check-rim
python -B tools/validate_gpu_water_stepped.py --output D:/MinecraftShaders/check-rim-static
python -B tools/validate.py --historical
```

[Iris 1.10.5 / MC 1.21.11](validation/WATER_BED_RIM_IRIS.json) · 新旧各 64 个程序，只有两种月映湾合成片元发生变化。10 份计算读回一致。Only two Inlet fragment variants changed across 64 paired Iris programs. All ten compute readbacks match. Another 1,596 standalone GLSL configurations linked successfully.

[上轮性能对照 · Previous performance pass](WATER_BED_FAST.md) · [最初的运动对照 · Earlier motion study](WATER_BED_MOTION.md)
