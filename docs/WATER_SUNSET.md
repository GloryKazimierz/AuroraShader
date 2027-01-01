# 落日碎金 · Flecks of gold

[五个角度的离线对照 · Interactive comparison](water-sunset.html) · [GPU](validation/WATER_SUNSET_GPU.json) · [Clouds](validation/WATER_SUNSET_CLOUDS.json) · [Iris](validation/WATER_SUNSET_IRIS.json)

| 5° · 调整前 / Before | 5° · 调整后 / After |
| --- | --- |
| ![先前的反光 · Previous glint](images/water-sunset-candidate.png) | ![铜色的水纹 · Copper ripples](images/solar-candidate-5.png) |

## 为什么水纹会被一条亮带盖住

[上一版](WATER_ANALYTIC.md)已经稳定了靠近地平线的法线。把相机和时间固定下来，仍能看到小屋右侧的光带连成一片。很多不同亮度的波峰经过色调映射和辉光后，都接近屏幕能显示的上限。这时增加波纹未必能让人看清它们。

我先分别调整了粗糙度和太阳强度。把粗糙度从 0.060 降到 0.032，光带变窄，中心依然很亮。降到 0.018 或 0.012，许多像素的粗糙度平方落到反射函数允许的最小值 0.001 以下，高光直接消失。这两种方案都没有采用。

现在只在 [water_glint.glsl](../shaders/lib/water_glint.glsl) 中按太阳高度调节直射高光。保留原有粗糙度、未解析波纹的坡度方差、菲涅尔项、云影和雨天权重。反射的天空、岸边木屋、透过水面看到的湖底都没有单独调暗。新曲线用于启用天体高光的水面，包括解析波和 FFT。没有新增开关、缓冲区或纹理采样。

在上图 512 × 288 的画面中，从左上角按零开始计数，取横坐标 282 至 329、纵坐标 140 至 287。每行只要有一个像素的红色通道达到 255 就计一次。5° 的计数从 **45 行降到 11 行**，3° 从 30 行降到 0 行。亮点仍然存在，3° 的峰值为 254。15° 和 25° 仍能看到较宽的亮区。这个检查只描述合成海湾里选定的区域。

## How light reaches the water

At a shallow angle many different linear intensities can land near the same display value. The earlier centered normal filter addressed flicker. Here the goal is to leave enough room for the display to show the small differences between neighboring waves.

The adjustment multiplies only the solar light color in the existing directional highlight. It leaves the moon, wave spectrum and reflection model alone. The normal and half-vector still decide where the glints appear. The shader uses **h**, the dot product of the world up direction and the unit light direction. The multiplier is **0.025 + 0.975 × smoothstep(0.08, 0.62, h)**. This artistic curve represents extra attenuation near the horizon. It does not simulate atmospheric scattering. The existing horizon fade still applies. Direct sunlight returns to its previous strength at about 38.3°.

| 太阳高度 · Elevation | 线性直射高光保留量 · Direct light retained | 8 位画面变化像素 · Changed display pixels |
| ---: | ---: | ---: |
| 3° | 2.50% | 1,674 |
| 5° | 2.55% | 2,211 |
| 8° | 5.76% | 2,808 |
| 15° | 27.49% | 4,365 |
| 25° | 70.44% | 6,766 |
| 40°, 65° | 100% | 仅高光测量 · Isolated test only |

Two experiments feed the table. **Light retained** comes from 32 OpenGL draws. For each build, subtract a render with the highlight disabled from the matching enabled render. Compare the resulting linear RGB sums and peaks. At 40°, 65° and under a 5° full moon the isolated responses were bit-identical. Disabled highlights, invalid surfaces, cave water, stale depth and alpha passed their controls. **Changed pixels** counts any RGB difference after bloom and the display transform in five pairs of full scenes. At 5° the red channel reached 255 on 45 rows before and 11 after in the fixed window x = 282…329, y = 140…287, origin at top left. The retained-light percentages do not describe overall picture brightness.

## 验证范围 · What was tested

- 十张图使用同一合成海湾、固定相机和波相位。水体、天空、倒影、辉光和显示转换来自光影程序。场景没有对应角度的阴影贴图，所以这里关闭阴影。另用独立场景检查遮挡。
- 云层测试原本依赖已经变化的高光公式。现在它在新旧两版都定位到唯一的直射光计算位置，再通过额外输出读取云影前的亮度。每版 12 组测试覆盖玻璃、云缝、月相、阴影、关闭云层和视野外光源。14° 厚云测试影响了新版的 17,605 个有效高光像素，云缝误遮挡为 0。5° 满月及白天高光不变。
- The cloud fixture checks the ray from the water to the active light, separately from the reflected view. At 14° a full cloud grid left 8.08% of the integrated direct contribution. The two partially transparent cases retained 44.85% and 72.24%. The full, quarter and new moon controls and the opaque shadow control passed.
- The local Iris 1.10.5 patcher for Minecraft 1.21.11 covered 76 programs per revision. Only 19 enabled fragment resolves changed. All 10 compute readbacks matched. The standalone GLSL matrix covered 1,596 configurations and the historical validator replayed M0.
- **限制**　这是一条艺术调色曲线。开阔海面、暴雨、移动镜头、不同显卡以及 Minecraft 实际帧率仍待游戏内验证。**Limits**　These are controlled GPU measurements. Live gameplay, motion, weather, other devices and FPS remain unverified.

[GPU 计时 · Draw timings](validation/WATER_SUNSET_COST.json)　Intel Iris Xe，3° 太阳，256 × 64，两处取样共 256 次查询。水面法线和深度完全相同。高光合成的中位数分别为 49.244 → 48.698 µs 和 64.688 → 64.610 µs，两版波动范围重叠。该数据不足以判断游戏帧率变化。

The paired draw test verified identical surface records and timed only the resolve. The two builds had overlapping 10th to 90th percentile ranges at both crop positions. Clock rates and concurrent GPU work can change the measurements.

## 复现 · Reproduction

在已配置工具链的项目根目录运行，使用新的输出路径。Run from the repository root with the local tools configured. Use fresh output paths. The paired test reads `1b500b1` from Git. For timings set `$PreviousShaders` to the extracted shaders directory of that revision.

```powershell
python -B tools/validate_gpu_water_sunset.py --output ..\solar-frames
python -B tools/validate_gpu_cloud_glints.py --report ..\solar-clouds.json
python -B tools/validate_iris_water_patch.py --water-sunset --iris-jar $IrisJar --report docs/validation/local-sunset.json
python -B tools/benchmark_water_analytic.py --sunset --baseline $PreviousShaders --report ..\solar-cost.json
python -B tools/validate.py --historical
python -B tools/export_water_studies.py ..\solar-studies.html
```

MSVC x64 可替换第一行 · Alternative first command with x64 MSVC and OpenGL extension headers

```powershell
python -B tools/run_water_cache_msvc.py $GLHeaders sunset --output ..\solar-frames-msvc
```

[阳光测量 · Isolated response](../tools/solar_elevation.py) · [场景绘制 · Lake study](../tools/validate_gpu_water_sunset.py) · [云影测量 · Cloud observations](../tools/validate_gpu_cloud_glints.py)
