# 岸沫为什么只活了两帧？ · Why shore foam vanished after two frames

在 **Water / Caustics (Ultra)** 中，浪头过后留下的泡沫应该逐渐消散。最初的岸边动画使用局部泡沫，画面正常，却没覆盖持久模式。把岸线移开、只观察已经生成的泡沫后，第二次更新就暴露了问题。

**Water / Caustics (Ultra)** enables persistent foam. The [shore animation](WATER_SHORE_BREAKUP.md) uses fresh local foam on every frame. Removing the bank after one draw separates the survival of old patches from the supply of new ones.

![初始样本存续率与覆盖率中位数 · Sample survival and median remaining coverage](validation/WATER_CLOCK_DECAY.svg)

## 一小时如何影响第 17 秒 · How an hour affected second 17

[旧公式](https://github.com/GloryKazimierz/AuroraShader/blob/5425d4fc558e79a98df87243913b9b48501ee85d/shaders/lib/water_foam_history.glsl)每帧都先加 3600 秒再取模。单精度浮点数越大，相邻两个数之间的间距越大。用这组时间戳逐步模拟 32 位运算，旧算法的最大误差为 97.27 微秒。17 秒附近的频谱检查只容许约 4 微秒。第二次更新时，旧误差已经达到 49.59 微秒，有效的历史被当成了过期数据。

[修复后的查找](../shaders/lib/water_foam_history.glsl)直接减去帧间隔，只在结果为负时补回一小时。同一组输入的最大误差降到了 1.91 微秒。[频谱贴图的时间容差](../shaders/lib/water_fft_dynamics.glsl)、材质位移、深度校验、缓冲格式和[衰减公式](../shaders/lib/water_foam_model.glsl)都保持原样。

Adding 3600 seconds before taking a remainder threw away low bits. A CPU replay of the 32-bit operations on the measured timestamps produced a peak error of 97.27 µs against a tolerance of about 4 µs at 17 s. Subtraction first reduced the peak to 1.91 µs. The tolerance and the half-life stayed fixed.

本机 Iris 1.10.5 的 `SystemTimeUniforms$Timer` 到一小时直接归零。例如从 3599.98 秒经过 50 毫秒后，计时器读数为 0。此时倒推 50 毫秒会猜错上一帧。只有频谱记录有效、确实是上一帧且该间隔足以跨过整点时，才使用记录中的原时间。非频谱模式沿用周期近似。

The installed Iris 1.10.5 timer drops the overshoot on reset. At zero the spectral path uses its saved previous timestamp only if the field is valid and that interval could have crossed the hour. A premature reset fails closed, even inside normal sampling tolerance. The analytic path has no spectral timestamp and retains the periodic approximation.

## 显卡实测 · Native OpenGL measurements

在 224 × 48 的固定俯视平面上，第一帧有岸，随后只留水。每隔 50 毫秒读回实际的 RGBA16F 泡沫和 RG32F 元数据并送入下一帧。在岸边一行的 208 个点中跟踪初始覆盖率超过 30% 的点。左图统计年龄连续增长的样本，右图取存续样本相对初始覆盖率的中位数。样本还在和覆盖率保持不变是两件事。

The fixed plane loses its dry bank after frame one. Each of the 13 updates reads the previous half-float coverage and age plus full-float depth and frame stamp. We track samples initially above 30% coverage on the interior bank row. Only uninterrupted histories enter the median. A fresh crest can take over elsewhere.

| 场景 / Sequence | 第 14 帧仍连续 / Retained | 0.65 s 后覆盖率 / Median remaining |
| --- | ---: | ---: |
| 旧频谱 / Prior spectral | 0 / 77 | — |
| 新频谱 / Spectral | 77 / 77 | 49.77% |
| 跨整点 / Hour reset with overshoot | 77 / 77 | 49.77% |
| 解析波 / Analytic | 74 / 74 | 49.78% |

实际间隔 50 毫秒却传入 60 毫秒的反例被拒绝。另一个反例从 3599.98046875 秒开始，只走 19 毫秒就归零，距离整点还差约 0.53 毫秒。78 个强样本均未继承旧记录。A mismatched interval and a reset 0.53 ms too early both discarded stale history. Camera cuts, resize and occlusion remain separate [rejection tests](validation/WATER_CLOCK_GPU.json).

[14 帧读数 / Raw measurements](validation/WATER_CLOCK_DECAY.json) · [Iris 转换和链接 / Patch and link checks](validation/WATER_CLOCK_IRIS.json)

## 复现 · Reproduce

沿用[岸线测试环境](WATER_SHORE_SCALE.md)，OLD_SHADERS 指向提交 `5425d4f` 导出的 shaders 文件夹。Run these checks at commit `fff41ab830a07f13d8971d82444709cc512db305` to match the original capture and resolve pair. Use Python 3.10+, a full checkout, the previous shaders directory, the installed Iris jar and new output filenames.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_shore_decay.py --baseline $env:OLD_SHADERS --report clock.json
python -B tools/plot_water_foam_decay.py clock.json decay.svg
python -B tools/validate_gpu.py --suite water-foam --report foam.json
python -B tools/validate_iris_water_patch.py --shore-clock --reference 5425d4fc558e79a98df87243913b9b48501ee85d --iris-jar $env:IRIS_JAR --report iris.json
```

合成测试固定了视角和更新间隔。游戏内的实际缓冲交换、变化帧率、向水下穿越、长时间游玩和性能仍待实机验证。These controlled tests leave real Iris buffer swaps, variable cadence, camera crossings, long sessions and in-game performance unverified.
