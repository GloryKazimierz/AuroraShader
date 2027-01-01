# 缓溪为何忽然平静 · When a creek goes still

| 旧版 / Before | 新版 / After | 静水参照 / Still |
| --- | --- | --- |
| ![旧版窗框几乎笔直](images/creek-baseline-500.png) | ![新版窗框随水纹弯折](images/creek-candidate-500.png) | ![水平法线下的倒影](images/creek-flat.png) |

在本地打开[溪流对照页](creek-view.html)，按左右方向键切换三个时刻。看中间的橙色窗框。旧版第 50 秒会短暂变得接近静水。按 2 和 3 可分别对照同一张静水图。图像来自合成的灯廊，单独使用水流法线驱动实际水面合成和最终显示。

Open the [local viewer](creek-view.html) and step through the three times with the arrow keys. Compare the orange window with still water using keys 2 and 3. At 50 seconds the old reflection briefly straightens. The crops use a synthetic scene with the real current function, water resolve and final pass. They isolate one component of the surface normal.

[打包工具 / Offline export](../tools/export_water_studies.py) 可将水流和窗光倒影两组实验合成一个 HTML 文件。三个时刻的读数对应下方 65 个实测样本中的三个点，不需要联网。The portable comparison embeds both bilingual viewers, twelve images and the measured curves. Each chart marker follows the selected time or ray sample.

## 水纹去哪了 · How the waves cancelled

想象两列间距完全相同的波。两列波峰相遇时起伏变大，波峰碰上波谷时起伏变小。如果它们在整片水面上的间距和方向都相同，就可能同时抵消一大片水纹。

旧版在接近 X 或 Z 轴时，沿轴的波和向 1∶3 倾斜的波共用同一组空间频率，却以不同速度传播。在 XZ 流向 (7, −1) 的浅坡上，沿 X 的三个时间频率都是奇数，另一组是偶数。100 秒周期走到一半，两组相位相反。流速没变，法线扰动却接近消失。

[水流计算](../shaders/lib/water_flow.glsl)现在在这两个方向之间加入一组独立的波纹。复用已有的三组交叉波，沿 1∶6 的固定方向传播，初相位错开四分之一周期。随坡向改变的是各组权重。固定方向避免了角度稍变、取整后的速度就跳变。靠近正轴和 1∶3 时交叉波平滑退出，保留原有的 128 格空间周期、时间循环和远景过滤。没有新增纹理、历史帧或玩家设置。

Two waves with equal spacing and direction can cancel across an entire patch. On the (7, −1) slope the axial and oblique clocks advance by odd and even numbers of cycles respectively. Halfway through the loop the two patterns almost cancel.

The first sector now blends in a separate family of waves travelling at a fixed 1∶6 heading. A quarter-cycle offset separates the peaks at the world origin. At either end of the sector the extra weight fades to zero. The rounded peak limits angular changes. The two original weights each give up at most 91% of the smaller weight, so neither becomes negative. Each spatial mode keeps its existing screen-space filter, 128-block wrap and integer travel rate.

## 如何读这些数值 · Reading the measurements

| 观察项目 / Observation | 旧版 / Before | 新版 / After |
| --- | ---: | ---: |
| (7, −1) 在第 50 秒的相对起伏 / Relative ripple RMS at 50 s | 6.40% | 98.26% |
| 所有采样的最低比例 / Smallest sampled ratio | 5.92% | 40.35% |
| 半秒后顺流相似度的最低值 / Worst downstream correlation over 0.5 s | 0.783 | 0.899 |
| 顺流比逆流和静止更吻合 / Downstream tracking wins | 288 / 288 | 288 / 288 |

每版测 40 个流向与 261 个时刻，覆盖整个 100 秒周期，并在第 49 至 51 秒加密采样。以 1 格为 1 米，跟随一块 18×18 像素的斜面移动，像素间距 9 厘米，参考水平速度 1.28 米/秒。每个方向用自己第 0 秒的法线扰动均方根作分母。不同流向的新旧版初始振幅可能不同。最低值发生的位置也变了，旧版在 (50, −7) 的第 49.969 秒，新版在 (1, 12) 的第 68 秒。仍有局部起伏变化。

For each direction the measurement divides the RMS of the moving patch by its own initial RMS. A value of 100% means the patch has its starting strength. It says nothing about how closely the shapes match. A separate compass sweep compares downstream, static and upstream motion. The lowest ratio is a sampled minimum. Other slopes, positions or times may produce weaker waves.

最终候选通过九个时刻的四分之一度方向扫描，最大法线分量变化 0.003979。共 4,320 组速度、坡度和时间对照，静止、双速和回绕误差为零。第一个候选虽然恢复了水纹，但角度跳变达到 0.00705，超过 0.004 上限，已弃用。

The first smooth handoff exceeded the existing 0.004 angular limit. The selected curve stays below it at nine test times. Flat water, the four axis anchors and the falling-sheet controls match the reference. All 56 adjacent interaction draws pass, including rain, wakes and waterfall motion.

| 灯廊局部 / Gallery band | 49.5 s | 50 s | 50.5 s |
| --- | ---: | ---: | ---: |
| 旧版起伏 / Before RMS | 0.01055 | 0.00228 | 0.01125 |
| 新版起伏 / After RMS | 0.01986 | 0.01941 | 0.01975 |

灯廊使用强度 0.6，统计固定的 3,040 个像素。上面的顺流测试使用强度 1 和移动采样区，两组数字只适合各自在同一行或同一场景内比较。The gallery measures absolute RMS in a fixed screen region at strength 0.6. The moving test above uses unit strength. The two tests measure different quantities.

为排除只在调参位置有效的情况，另选了 48 个流向、三种坡度和四个起点，包括负坐标和接近 128 格回绕的位置。每版各做 4,032 次比较。旧版有 62 次低于初始起伏的四分之一，新版为零。该组只采了七个非零时刻，主要集中在半周期附近。

The independent check uses four starting positions, 48 new headings, three grades and seven nonzero sample times. It includes negative coordinates and a world-wrap boundary. The number of samples below a quarter of their initial RMS fell from 62 to zero in 4,032 comparisons per revision. This is a targeted check around the weakest times.

## 代价与复现 · Cost and replay

Intel Iris Xe 上，320×180 满屏水面只测 `gbuffers_water`。每个方向、每版各 64 次计时。流向 (7, −1) 的中位数从 269.1 到 282.1 微秒，(1, 6) 从 268.6 到 281.7 微秒。各方向的水深和关闭水流的输出逐字节相同。正轴对照完全一致，斜向 (−2, −1) 的法线最大分量差约 3.5×10⁻⁷，低于 10⁻⁶ 的数值误差上限。

The two near-axis captures cost about 13 µs more each in this run. Timing distributions overlap. These queries exclude scene setup and all later passes. Depth and disabled-flow outputs agree exactly. The oblique control shows a small FP32 rounding difference after reordering the wave weights.

[波纹和灯廊 / Motion and gallery](validation/WATER_CREEK_GPU.json) · [交互 / Interactions](validation/WATER_CREEK_INTERACTIONS.json) · [耗时 / Timings](validation/WATER_CREEK_COST.json) · [Iris](validation/WATER_CREEK_IRIS.json)

本机使用 Iris 1.10.5（MC 1.21.11）转换，新旧版各链接 64 组程序。只有 8 个启用水流的采集程序的片元代码不同。10 组计算着色器读回一致。另完成 1,596 组独立 GLSL 编译链接、187 项历史阶段对照和原始 M0 回归。

The Iris comparison links 64 programs on each side. Only eight capture fragments with flow enabled differ. All ten compute readbacks match. Independent validation covers 1,596 GLSL links, 187 pinned stage comparisons and the original M0 checks.

基线为 `10bc486`。请使用新的输出路径。Use a fresh output directory on D and a full repository with the reference commit. The following commands use a configured Windows toolchain.

```text
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include creek --gallery --output D:/MinecraftShaders/creek-replay
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include currents --interactions --report docs/validation/local-creek-interactions.json
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include capture --creek --baseline PREVIOUS_SHADERS --report docs/validation/local-creek-cost.json
python -B tools/validate_iris_water_patch.py --water-creek --iris-jar IRIS_JAR --report docs/validation/local-creek-iris.json
python -B tools/validate.py --historical
python -B tools/export_water_studies.py D:/MinecraftShaders/creek-study.html
```

用上一版的 `shaders` 目录替换 `PREVIOUS_SHADERS`。这里测试的是斜面上的光学水纹。游戏中的水流规则、水位和碰撞盒没有变化。尚未在 Minecraft 存档中确认流动水几何、观感或帧率。

Set `PREVIOUS_SHADERS` to the reference shader directory. This changes rendered normals on slopes. It leaves game fluid simulation, water levels and collision unchanged. In-game appearance, geometry and FPS still need Minecraft runtime testing.
