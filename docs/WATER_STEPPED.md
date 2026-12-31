# 水下石阶的折射 · A step beneath the water

以下对照记录了 `97eb49b` 的首次实现。新版的移动镜头测试见[水底折射的稳定性](WATER_BED_MOTION.md)。These first-release measurements are from `97eb49b`. See [Refraction in motion](WATER_BED_MOTION.md) for the current edge treatment.

![Moonlit Inlet with stepped-bed refraction](images/water-stepped-rocks.png)

[拖动分界线对比四组画面 · Interactive comparison](water-stepped-compare.html) · 在本地打开此 HTML，保留同目录下的 `images` 文件夹。Open the HTML locally with its sibling `images` folder.

选 **水面 / 月映湾**，看水面下的石阶如何被波纹压弯。已经保存过上版设置的玩家可以重新选择月映湾，或只把「反射与折射 → 水面折射」改为「台阶水底」。后者保留自定义波强、水色和反射设置。若更看重帧率，可选「可信水平水池」回到之前的折射模式。

**Water / Moonlit Inlet** selects **Water Refraction → Stepped Bed**. The setting is also available under **Reflection and Refraction** with water optics enabled. Balanced remains the default. Caustics (Ultra) still uses the level-bed solver. Reselecting Inlet reapplies its [other artistic values](WATER_INLET.md). Choosing only the refraction setting leaves them alone.

## 看边缘怎么移动 · Follow the edge

| 可信水平水池 · Validated Planar | 台阶水底 · Stepped Bed |
| --- | --- |
| ![Checker scene with planar proof](images/water-stepped-planar.png) | ![Checker scene with a visible step face](images/water-stepped-checker.png) |

绿色是高处的平台，橙色是竖直立面，蓝色是深处的水底。左图需要整条光路都能用同一块水平面解释，台阶附近的水就像没有折射。右图中，橙色立面的位置和宽度都随波面变化。比较这两张图时，追踪的是透过水面看到的水底。水面倒影已关闭。

Both images use the same 320 × 192 synthetic receiver, camera and surface normals with a 42° downward pitch. The production water resolve and final display shader produce the colors. A straight edge near the silhouette can survive where the nearest surface cannot be established. No hidden face is filled in from an unrelated part of the screen.

## 从远岸到脚下 · Three views of the inlet

| 俯角 · Pitch | 平面折射 · Previous | 台阶折射 · Current |
| --- | --- | --- |
| 0° | ![Old level](images/water-inlet-level.png) | ![Level](images/water-stepped-level.png) |
| 2° | ![Old primary](images/water-inlet.png) | ![Main](images/water-stepped-rocks.png) |
| 12° | ![Old downward](images/water-inlet-down.png) | ![Downward](images/water-stepped-down.png) |

每一行固定同一个镜头、同一时刻的两组 FFT 波浪、128 步基础反射、极光过滤和后期处理。注意右岸水下的石块和木屋左侧的浅水。画面是受控 GPU 实验，地形、月光深度、岸灯与水面覆盖由测试场景提供。没有进入 Minecraft 存档。

| Pitch | Visible water pixels | Changed HDR pixels | Changed display pixels |
| ---: | ---: | ---: | ---: |
| 0° | 60,879 | 14,807 | 14,786 |
| 2° | 64,216 | 17,060 | 16,988 |
| 12° | 80,129 | 30,152 | 30,071 |

The [three pairs](validation/WATER_STEPPED_VIEWS.json) use the same depth table within each pair. The planar reader rejects the new mixed record, and all three control PNGs reproduce the archived planar images byte for byte. HDR differences are measured before bloom, with exact alpha and non-water checks. Display differences include any spread from bloom. These counts measure coverage, not visual quality.

## 第一处交点 · The first visible surface

1. **先看整块。** 每个 8 × 8 区块外加一圈像素，检查每个水面的归属、前层深度、不透明快照、法线、直射光比例和水位。平底可用原来的解析解。遇到混合高度时，记录水位范围和最小窗口深度。光线到达区块出口时若仍在最近的物体之前，就可以跳过整块。
2. **再看四个角。** 屏幕上相邻四个像素中心定义一格。沿屏幕线段移动时，窗口深度随线段参数线性变化。透视下的实际距离并不线性，必须用两端的裁剪空间 W 换算。用屏幕比例直接计算米数会算错吸收强度。
3. **只认第一个交点。** 不能证明某一段为空，且不能确认它是什么表面时，就回到原视线。找到交点后，再用 3 × 3 实际深度拟合平面，重新求交。修正后的落点必须留在同一像素内。混合周围颜色时，保留各自的直射与间接光分量。

The [tile producer](../shaders/composite.fsh) reuses `colortex11` at one eighth of each dimension. The [fine traversal](../shaders/lib/water_stepped_bed.glsl) uses the existing depth sampler. There is no extra render target, sampler or frame history. The [planar fast path](../shaders/lib/water_refraction_tiles.glsl) runs first. Its answers are retained without modification. The second search has a maximum of 64 iterations, including at most 24 fine cells. Confidence fades over the last 16 iterations and the last six fine cells. A large or uncertain displacement returns to the original transmitted view.

| `colortex11` contents | X, Y | Z, W |
| --- | --- | --- |
| Level bed | Water height range | Bed height range |
| Mixed bed | Water height range | Minimum window depth, −2 |
| Underwater sky | Verified exit height range | 1, −1 |
| Unknown | Reversed range | Reversed range |

### 为什么四角有时不够？ · A false ramp

两排深度值各自相等时，四个点可以恰好落在同一个斜面上。但它们也可能来自不相连的两个台阶。如果用这张假斜面判定前方为空，就可能看到薄板后面的石头。现在，只要光线已经接近最近的深度，又准备按坡度继续前进，就会沿变化的轴再多看一格。坡度不能延续时，程序放弃这条路径。

In the [thin-board test](../tools/validate_gpu_water_stepped.py) the ray from (80, 68) moves from depth 0.9942498 at the centre of row 66 to 0.9943437 at the edge. A board at 0.9942967 blocks it partway across the pixel. Moving the board to 0.9948 admits the original receiver at (80, 63). A second test uses a very shallow lip. Before the extra check, 145 paths crossed the lip. The corrected solver accepts none there. Six previously accepted paths in the larger comparison now fall back conservatively.

## 数值核查 · Independent geometry

| Camera and receiver | Planar hits | Stepped hits | Vertical face | Hidden paths accepted |
| --- | ---: | ---: | ---: | ---: |
| 42° · still | 6,518 | 10,255 | 1,296 | 0 |
| 62° · waves | 8,310 | 10,921 | 1,245 | 0 |
| 42° · near shelf | 8,574 | 10,324 | 0 | 0 |

The [geometry reference](../tools/bed_fixture.py) compares Snell's law and analytical plane hits against solid boxes. In [46,080 GPU ray tests](validation/WATER_STEPPED_GPU.json), each accepted hit matched the first visible receiver pixel. The maximum measured path error was below 0.19 mm. All 23,402 existing planar hits were identical. The near shelf concealed 734 projected endpoints. All were rejected. Seven corrupted inputs and seven wrong or malformed interval records also fell back.

## 成本 · GPU time

| 320 × 192 · Median per draw | Planar | Stepped Bed |
| --- | ---: | ---: |
| Tile bounds · `composite` | 0.427 ms | 0.424 ms |
| Water resolve · `composite1` | 0.681 ms | 0.629 ms |

Each pass used two alternating runs, giving 64 timed draws of each program on Intel Iris Xe. Timed readbacks matched ordinary draws. The two resolves received the same tile table. Mixed records fail the planar test. Reflections, FFT, uploads, compilation, post-processing and game scheduling are outside these timings. The distribution was uneven. For example, the planar resolve's 90th percentile reached 2.520 ms. These measurements describe one small scene and do not establish a speedup or predict frame times in a world.

此处比较的是同一块棋盘水底上的两道 GPU 绘制。真实海岸的遮挡、分辨率和有效水面比例都会改变开销。不能把表里的单次绘制时间当成整帧性能。

## 复现和边界 · Reproduce and check in game

四组编译链接合计 1,596 组，含 504 组预设、814 组光学组合、125 组调试和 153 组时序组合。Iris 1.10.5 解析了 812 组片元配置和 906 组设置选择。[菜单验证](validation/WATER_STEPPED_MENU.json)覆盖 81 种切换。[驱动对照](validation/WATER_STEPPED_GUARD_IRIS.json)对新旧各 60 个图形程序和 4 个计算程序做了转换和链接。只有月映湾的分块计算、正常水体合成和无自定义图像时的水体合成这三个片元程序改变。旧模式 0 至 3 的分块和合成程序保持一致，10 份计算读回也相同。

```powershell
python -B tools/validate.py --historical
python -B tools/bed_fixture.py
python -B tools/validate_gpu_water_stepped.py --output D:/MinecraftShaders/bed-test
python -B tools/render_water_inlet.py --beds --output D:/MinecraftShaders/bed-views
python -B tools/validate_iris_water_patch.py --water-stepped --reference 40657f2 --iris-jar IRIS_JAR --report docs/validation/new-bed-iris.json
```

Choose fresh output paths and supply the installed Iris jar. The recorded native tests use the repository's MSVC runner. Its `stepped` test runs the same checks as the standalone C++ harness. Scene draws need working OpenGL and compute support.

**实机仍需验证。** 过水线、玻璃叠层、斜着流动的水、被遮住的石阶背面、亚像素薄边和屏幕外物体都有可见性限制。像素覆盖不足、深度不匹配或步数用尽时可能看到折射局部减弱。沿石阶横移、面对日光低头再抬头、隔着玻璃观察浅滩，并分别记录帧时间。这里没有测游戏帧率、模组兼容性或连续运动时的闪烁。
