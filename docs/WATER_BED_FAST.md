# 台阶折射的等效优化 · Faster stepped refraction

选择 **水面 / 月映湾** 或 **水面折射 → 台阶水底**。本轮只改 `WATER_REFRACTION=4` 的水底采样检查。设置、采样位置、阴影、光程、画质档位和默认 Balanced 都保持原状。

Choose **Water / Moonlit Inlet** or the stepped bed option. Only the receiver checks in mode 4 change. The preset, default Balanced profile, sample locations, shadows and ray math stay the same.

## 每像素省在哪里 · What changed per pixel

每次拟合都要检查 3×3 像素，石阶旁还可能换一个中心再检查一次。现在将同一像素的七次纹理读取放在一起，再按有效范围成组比较。所有越界、遮挡、透明层归属、法线和水面高度检查仍在。某些无效像素会更早读到后几张纹理，收益取决于硬件与画面。

同一个数值 1 在不同字段意义不同。深度 1 表示天空，阳光占比 1 表示全直射，背景颜色的 alpha 则必须等于 1。把它们都写成小于 1 会误伤正常水底。另一个实验尝试合并反投影，速度更快，却在石阶上多命中一条光线，另一条落在错误像素，因此保留原有反投影顺序。

A receiver fit checks a 3×3 neighbourhood, sometimes twice at a ledge. Grouping seven fetches per tap before ordered range tests keeps all of the bounds, occlusion, ownership, normal and surface checks. This can issue extra reads on rejected taps. Depth excludes 1, direct share includes it, and opaque scene alpha requires it. A faster inverse projection experiment changed two rays, so the original arithmetic stays in place.

## 同机对照 · Paired measurements

Intel Iris Xe 31.0.101.3962 · `composite1` · 64 次 GPU 查询/版本/场景 · Median GPU time in µs against `06b22fe`

| 场景 / Scene | 分辨率 / Size | 原版 / Before | 本版 / After | 降幅 / Reduction |
|---|---|---:|---:|---:|
| 平底 / Flat | 320×192 | 814.866 | 723.606 | 11.2% |
| 石阶正面 / Wall | 320×192 | 917.150 | 822.900 | 10.3% |
| 前景遮挡 / Near shelf | 320×192 | 922.090 | 829.322 | 10.1% |
| 陡角俯视 / Steep | 320×192 | 925.834 | 820.742 | 11.4% |
| 月映湾 / Moonlit Inlet | 512×288 | 5894.252 | 5626.296 | 4.5% |

只比较同行。月映湾使用两层 FFT、反射、天空和后处理，计时只包住水体合成。以更早的 `97eb49b` 为基线，运动测试中的石阶合成仍从 587 增至 807 µs，保留平滑边缘仍需成本。各次查询耗时有波动，不能用表中的中位数推算游戏帧率。

Compare within rows. The inlet uses two FFT bands, reflections, sky and post-processing. Only the water resolve is timed, excluding the tile pass, FFT, bloom, transfer and readback. The separate motion test against pre-smoothing `97eb49b` still costs 807 vs 587 µs. Timings vary. Minecraft FPS and other GPUs remain untested.

## 怎样确认画面没变 · Checking equivalence

- [GPU 原始记录 / Raw queries](validation/WATER_BED_FAST_GPU.json) · 8 组共 297,234 条光线，239,613 次命中。逐字节比较落点、光程、权重、直射光及其占比、间接光和 HDR。另有 43 个边界输入、5 处故意损坏的采样和独立对照点。四边测试手工注入分块记录，只检查读取器。All eight fixtures match bit for bit, including pre-composite radiance. The outer-edge fixture injects synthetic tiles and tests only the reader.
- [运动 / Motion](validation/WATER_BED_FAST_MOTION.json) · 两条各 33 帧的轨迹复现了[原运动测试](WATER_BED_MOTION.md)的全部指标和图集。Both sequences reproduce the previous motion metrics. The visible sequence also reproduces its image sheet. Tile changes can still cause abrupt confidence changes.
- [Iris 1.10.5 / MC 1.21.11](validation/WATER_BED_FAST_IRIS.json) · 两版各链接 64 个程序，仅月映湾的两种水体合成片元有变化。10 份计算读回相同。另通过 1,596 组独立 GLSL 编译链接与历史回归。Only the two Inlet fragment variants changed after Iris transformation. This exercises the installed patcher and local driver outside Minecraft.

早期两次夜景测试分别出现截图和计时读回不符，原因尚未确定。保留原判定，再次从正式入口运行，HDR、计时读回和[存档画面](images/water-bed-motion-cove.png)全部通过。固定输入额外回放六次，HDR 摘要一致。此结论仅限已测试的场景与驱动。

Two exploratory runs flagged a PNG mismatch and a timed readback mismatch respectively. The cause remains unknown. The complete CLI run passed the unchanged checks against the archived image and both untimed HDR outputs. Six additional draws with fixed inputs reproduced the same HDR bytes.

## 复现 · Reproduce

在本次提交的项目根目录运行，输出使用未占用的路径。Use fresh output paths at this revision. The optional cove replay uses g++ for its compute harness.

```text
python -B tools/validate_gpu_water_bed_fast.py --cove --output D:/MinecraftShaders/fast-check.json
python -B tools/validate_gpu_water_bed_motion.py --output D:/MinecraftShaders/fast-motion
python -B tools/validate.py --historical
```

本机使用 MSVC 开发环境执行同一测试。The recorded graphics run used the MSVC adapter.

```text
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include bed-fast --cove --output D:/MinecraftShaders/fast-msvc.json
```

[早期分项计时 · Earlier cost breakdown](WATER_BED_EDGE_COST.md) · [33 帧对照 · Frame viewer](water-bed-motion.html)
