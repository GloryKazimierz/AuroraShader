# 岸沫随波聚散 · Broken bands of foam

打开 **Water / Aurora Coast**，看同一条岸线上的几处空隙。波浪向岸边挤压时，白沫有时会连成一片，随后又能看见下面的水色。想单独观察这一变化，选择 **Water / Coastal (Medium)** 可使用六组解析波，**Water / Caustics (Ultra)** 会保留上一帧的泡沫，让它慢慢消退。

Choose **Water / Aurora Coast** and follow the gaps between patches of white along the bank. They fill in and reopen as the waves move. **Water / Coastal (Medium)** uses six analytic wave modes. **Water / Caustics (Ultra)** also carries foam forward to let old patches decay.

![同机位的 25 帧 FFT 岸沫对照 · Fixed camera and identical waves](validation/WATER_BREAKUP_MOTION.png)

上排是 [f58b8b1](WATER_SHORE_SCALE.md)，下排是新版。25 帧覆盖第 17 到 19 秒，循环回到开头时会跳回起始波形。每帧独立计算频谱波、采集水面、合成两版颜色并通过相同的最终显示程序。播放速度为每秒 12 张。图像来自合成场景。若预览只显示第一帧，可看[两个时刻的静态对照](validation/WATER_BREAKUP_FFT.png)。

The top panel uses the previous [bank distance fix](WATER_SHORE_SCALE.md). Both panels share a plane viewed 57° down from 4 m above the water. Each instant runs native FFT, water capture, two resolves and a common final transform. The [25-frame replay](validation/WATER_BREAKUP_MOTION.json) samples 17–19 s at 12 fps and jumps back to the start. Including the last sample, the replay lasts 25/12 s. Its rate describes this synthetic animation only.

## 为什么能看到缺口 · Where the gaps come from

之前，紧贴岸边的覆盖率约为 `0.60 × (0.55 + 0.45 × grain)`。就算颗粒项降为零，仍有 33% 的覆盖。只调低整条岸线的亮度，会连最亮的沫尖也一起压暗。

现在先沿现有水平位移反算出水面材料坐标。粗颗粒决定大块泡沫聚在哪里，两组约 0.80 米和 0.57 米的细纹让边缘断开。像素看不清这些细纹时，先滤掉它们。局部压缩会适当增加覆盖，拉伸会降低覆盖。取值有上限，以免频谱网格上的导数变化主导外观。

The old near-bank coverage had a floor of about 33%. The new [water resolve](../shaders/lib/water_foam_resolve.glsl) evaluates small-scale variation at the material point obtained by inverting horizontal wave displacement. Two additional periods, about 0.80 and 0.57 m, use the existing pixel filters. Integer frequencies keep their phase consistent across the 128 m tile. A bounded Jacobian term favours compressed patches. No extra image, sampler, pass or player setting is needed.

设岸沫为 B、浪尖为 C、聚散权重为 f，且 0 ≤ f ≤ 1。最终局部覆盖取 **max(C, f × max(C, B))**，等价于 **max(C, f × B)**。这样即使岸边露出一片清水，浪尖仍可以穿过。瀑布落点继续在历史更新后单独合成。

With bank coverage B, crest coverage C and a fraction f in [0, 1], **max(C, f × max(C, B))** equals **max(C, f × B)**. Crests keep their own strength. Waterfall impacts are still combined after the history update. The moving pattern follows the wave displacement model. It has no independent river-current transport or full fluid simulation.

## 同一条岸，三种读法 · Reading the results

| 测量 / Measurement | 上一版 / Before | 新版 / After |
| --- | ---: | ---: |
| 首排平均覆盖率 / First-row mean coverage | 46.52% | 24.25% |
| 覆盖率低于 10% 的比例 / Samples below 10% coverage | 0% | 36.04% |
| 覆盖率第 90 百分位 / 90th percentile | 55.90% | 54.89% |
| 频谱波的岸沫亮度贡献 / FFT edge luminance contribution | 0.3658 | 0.1923 |
| 解析波的岸沫亮度贡献 / Analytic edge luminance contribution | 0.3663 | 0.1964 |

- **覆盖率**取自垂直俯视、解析波、浪高系数 0.6 的[前](validation/WATER_BREAKUP_BEFORE.json)与[后](validation/WATER_BREAKUP_AFTER.json)两次材料读回。只看第 17 秒紧贴水岸的 480 个点。最亮的区域保留了大部分覆盖，原先连成线的地方露出水色。Coverage comes from the first wet row at 17 s. The 90th percentile stays close to its original value as the average falls.
- **亮度贡献**来自独立的 [FFT](validation/WATER_BREAKUP_FFT.json) 和 [解析波](validation/WATER_BREAKUP_ANALYTIC.json)斜视场景。每帧取两岸首排共 896 个水像素，求开关泡沫时线性亮度差的绝对值，再对两个时刻取均值。The two static comparisons isolate foam by switching it off at each timestamp. The replay records total edge luminance. [Analytic close-ups](validation/WATER_BREAKUP_ANALYTIC.png)
- **稳定性**采用固定时钟，沿岸平移 13 个像素并跨越世界坐标零点。3,360 个对齐样本的最大覆盖率差为 0.000016 以内，离岸 2,400 个样本与无岸对照完全一致。冻结波浪、时钟从 3,600 秒回到零、零浪高与关波的对照均为零差异。The fixed-time translation stays registered to the bank. The [37-scale fade](validation/WATER_BREAKUP_FADE.json) with waves disabled matches the [earlier sweep](validation/WATER_SHORE_FADE.json).

![昼夜生物光对照 · Daylight and two night samples](validation/WATER_BREAKUP_GLOW.png)

[夜间生物光](validation/WATER_BREAKUP_GLOW.json)只在这组有天光、波浪运动且开启泡沫的夜景中产生增量。白天、无天光、冻结和关闭泡沫时均为零。[历史与光照](validation/WATER_BREAKUP_GPU.json)包含 11 项重置、平移、转向和透明度检查。The [Iris 1.10.5 comparison](validation/WATER_BREAKUP_IRIS.json) transformed and linked 18 programs per version. Only the five expected resolve fragments changed. Compute readbacks matched.

**开销 / Cost.** [双岸与开阔水面计时](validation/WATER_BREAKUP_COST.json)在 Intel Iris Xe 上开启解析波，256 × 144 的合成中位耗时为双岸 426.27 → 424.87 µs，开阔水面 495.72 → 496.60 µs。两组差异都很小。The shared GPU recorded 50 queries per version per case. These cropped timings do not establish a frame-rate change.

**局限 / Limits.** 双岸图用固定平面、局部泡沫和日光隔离效果，未开启反射追踪和泡沫历史。真实世界的岩岸、流动河道、雨夜、视角穿过水面时的排序和帧率还没有实机确认。岸线判定仍然只看屏幕内可见的陆地。The fixed-plane comparison isolates local foam with screen-space reflections and history off. Real Minecraft scheduling, sorting, motion at stepped or occluded shores, and game FPS remain unverified. Check the same bank at low and high angles and compare still water to a waterfall outlet.

**持续泡沫的另一个问题。** 本页的运动对照只测局部泡沫。另一次测试在频谱波和持久泡沫同时启用时发现，旧的时钟计算会让历史提前失效。此页的 11 个重置检查并不覆盖该情况。The motion panels use local foam. A separate spectral history sequence exposed premature resets in the persistent setting. The local results here do not verify that path.

## 复现 · Reproduce

在完整 Windows 检出中，按[岸线检查说明](WATER_SHORE_SCALE.md)准备工具。OLD_SHADERS 指向 `f58b8b1` 的 shaders 目录，使用空闲输出名。Follow the Windows requirements in the [bank distance notes](WATER_SHORE_SCALE.md). Supply the previous commit’s archived shaders directory and the installed Iris jar.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_shore_breakup.py --baseline --shaders $env:OLD_SHADERS --report earlier.json
python -B tools/validate_gpu_water_shore_breakup.py --report moving.json
python -B tools/validate_gpu_water_shore_scale.py --fade --report fade.json
python -B tools/render_water_shore_breakup.py --baseline $env:OLD_SHADERS --report fft.json --plate fft.png
python -B tools/render_water_shore_breakup.py --analytic --baseline $env:OLD_SHADERS --report analytic.json --plate analytic.png
python -B tools/render_water_shore_sequence.py --baseline $env:OLD_SHADERS --output sequence.png --report sequence.json
python -B tools/benchmark_water_shore.py --waves --baseline $env:OLD_SHADERS --report timing.json
python -B tools/validate_gpu.py --suite water-foam --report foam.json --debug-plate local.png
python -B tools/validate_gpu.py --suite water-surf-glow --report glow.json --debug-plate glow.png
python -B tools/validate_iris_water_patch.py --shore-breakup --reference f58b8b12189a004778a12990f8236c9934c0fd38 --iris-jar $env:IRIS_JAR --report iris.json
```
