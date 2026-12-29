# 岸边的白线为什么会突然跳出来 · Shore foam across scales

本页记录 f58b8b1 的岸距修正。[后续的岸沫聚散](WATER_SHORE_BREAKUP.md)保留了这里的关波对照。See the [animated comparison](WATER_SHORE_BREAKUP.md) for the follow-up with waves enabled.

**从水边慢慢升高。** 盯住岸边第一排水像素。理想情况下，白沫在近处有宽度，拉远后平滑变细。选择 **Water / Coastal (Medium)** 或 **Water / Aurora Coast** 可观察当前帧的泡沫。**Water / Caustics (Ultra)** 会保留泡沫历史，适合看浪过后的衰减。

**Rise slowly above the bank.** Watch the first wet pixel. A band of foam should narrow smoothly as you pull away. For instantaneous foam choose **Water / Coastal (Medium)** or **Water / Aurora Coast**. **Water / Caustics (Ultra)** adds persistent foam to show the decay after a wave passes.

![岸线和泡沫亮度差的同尺度对比 · Matching scale and exposure, with differences isolated below each image](validation/WATER_SHORE_VIEW.png)

## 只差一毫米 · A millimetre per pixel

看前两列。每个像素在水面上覆盖的宽度只相差 1 毫米。旧版向岸边探测 0.45 米，取命中像素中心作为岸的位置。当探测位置从第二个像素跳到第一个，估计的岸距突然从 0.599 米缩到 0.301 米。泡沫带总共只有 0.55 米宽，一整排白沫就跳出来了。

Compare the first two columns. The old probe looked 0.45 m away. A 1 mm change in the width covered by a pixel moved the probe from one land texel to its neighbour. Measuring to that texel’s centre sent the estimated bank distance from 0.599 m to 0.301 m. The entire foam band is only 0.55 m wide.

| 俯视测量 / Top-down measurement | 旧版 / Before | 新版 / After |
| --- | ---: | ---: |
| 首排岸距 / First wet row, distance in m | 0.5990 → 0.3005 | 0.1497 → 0.1503 |
| 去除颗粒调制的覆盖率 / Coverage before grain | 0 → 0.273704 | 0.509730 → 0.509097 |
| 泡沫亮度贡献的跳变 / Change in mean foam luminance contribution | 0.202878 | 0.000476 |

前两项来自竖直岸线的[旧版](validation/WATER_SHORE_BEFORE.json)和[新版](validation/WATER_SHORE_AFTER.json)材质读回。第三项来自另一个[横向岸线场景](validation/WATER_SHORE_VIEW.json)，分别计算开关泡沫的线性亮度差，再比较两个尺度下第一排 56 个水像素的平均值。颗粒位置、照明与色调映射都会影响最终颜色。

The first two measurements use a vertical bank with an instrumented output for distance and coverage. The last uses a separate horizontal bank. For each scale it measures the mean absolute difference in linear luminance between foam on and off over 56 edge pixels, then compares those means. The display panels include the final transform. Grain and lighting still vary.

## 从水找到岸 · Finding the boundary

1. 沿世界水平面四个方向，把 0.55 米宽的范围投影到屏幕，截到可见区域。若远点被水覆盖也检查紧邻的像素，尽量保留细岸。
2. 用像素归属标记最多二分五次。找到水与干地之间的区间，取中点估算边界。紧挨岸边的水像素到岸的距离约为半个像素。
3. 仍检查不透明场景快照、最终深度、透明归属、光照份额和 0.12 米高度容差。只有水底深度差无法生成岸沫。
4. 当像素宽度从 0.35 增到 0.55 米时，平滑减小岸边贡献。浪尖压缩、瀑布落点、历史衰减、颜色和阴影的计算方式保持不变。

[The resolve](../shaders/lib/water_foam_resolve.glsl) projects four horizontal directions, clips to the viewport and checks the nearest neighbour when the far probe misses. Up to five bisections of the ownership mask narrow a water-to-land interval. Its midpoint estimates the edge. The dry sample still needs valid opaque color and depth, matching front depth, no transparent owner, a valid lighting share and a height within 0.12 m of the water.

Only the shoreline term fades over 0.35–0.55 m per pixel. The [foam model](../shaders/lib/water_foam_model.glsl), impact, history decay, illumination and alpha rules remain unchanged. No new textures, passes or settings.

## 证据和边界 · Checks and limits

- **12 + 37 个尺度。** [远景淡出检查](validation/WATER_SHORE_FADE.json)保留每厘米的测点，并在曲线较陡处加测半厘米。首排覆盖率单调下降，最大解析误差小于 0.00011。Across both sweeps, 1,372 negative probes remained clear, including glass, two water layers, mismatched depths, invalid snapshots, submerged surfaces and open water.
- [原生泡沫测试](validation/WATER_SHORE_GPU.json) · [阴影对照 / Local lighting](validation/WATER_SHORE_LOCAL.png) · [Iris 对照 / Iris comparison](validation/WATER_SHORE_IRIS.json). 本机 Iris 1.10.5 各转换、编译并链接 18 个新旧程序。只有六个开启岸沫的合成片段程序变化。All 18 pairs passed. The other 12 programs and spectral compute readbacks matched, including the disabled and unsupported paths.
- [GPU 局部计时 / GPU draw timing](validation/WATER_SHORE_COST.json). Intel Iris Xe 上，256 × 144 的水体合成中位耗时，开阔水面 248 → 271 µs，双岸 224 → 168 µs。共享显卡负载波动较大。Each version used 50 timed draws per scene and setting. Opposite shifts and large batch variation prevent a reliable speed claim. The foam-off images matched between versions.

**实机重点观察近岸亮度。** 新版恢复了贴岸处较高的覆盖率。平直双岸测试里，受泡沫影响的水像素从 4,100 增至 5,005。观察太阳直射下是否有连续过亮白边，尤其要对比风平浪静的小水池和瀑布下方。

**Check brightness at the bank in game.** Higher coverage near the edge affected 5,005 water pixels in the twin-bank test, up from 4,100. Compare a still pool with a waterfall outlet in direct sunlight and look for an overly bright continuous rim.

四向搜索仍可能漏掉斜向细岸、离屏或被遮挡的岸线。实际的高度台阶、贴图包、视角切换、透明排序和整帧开销需要游戏内验证。这里的图片均为原生 OpenGL 合成场景。

Four directions can miss narrow diagonal strips. Hidden or off-screen banks remain unknown. These are synthetic native OpenGL tests. Stepped terrain, resource packs, camera transitions, transparent ordering and frame time in Minecraft remain unverified.

## 复现 · Reproduce

完整检出仓库，在 Windows 上使用 Python、g++、glslangValidator、JDK 21 和本机 Iris。保留 mods 中带 mc1.21.11 版本号的 jar 文件名，以及同一游戏目录内的 versions 和 libraries。将旧版着色器归档解到 D 盘空目录，OLD_SHADERS 指向其中的 shaders 文件夹。Use a full checkout, fresh output paths and an archived `814b42e` shaders directory for OLD_SHADERS. Set IRIS_JAR to the installed mod under mods, with mc1.21.11 in its filename. The checker uses JDK 21 (java and javac), versions and libraries from that game installation.

```powershell
python -B tools/validate.py --historical
python -B tools/validate_gpu_water_shore_scale.py --baseline --shaders $env:OLD_SHADERS --report before.json
python -B tools/validate_gpu_water_shore_scale.py --report after.json
python -B tools/validate_gpu_water_shore_scale.py --fade --report fade.json
python -B tools/render_water_shore_scale.py --baseline $env:OLD_SHADERS --report view.json --plate view.png
python -B tools/benchmark_water_shore.py --baseline $env:OLD_SHADERS --report cost.json
python -B tools/validate_gpu.py --suite water-foam --report foam.json --debug-plate foam.png
python -B tools/validate_iris_water_patch.py --shore --reference 814b42e636b20e6f9c34fd4732efd237b0baabb7 --iris-jar $env:IRIS_JAR --report iris.json
```
