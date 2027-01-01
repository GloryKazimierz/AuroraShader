# 水面上的余晖 · Afterglow on flat water

[交替观察两次取样 · Compare aligned samples](water-glint.html) · [GPU](validation/WATER_ANALYTIC_GPU.json) · [Iris](validation/WATER_ANALYTIC_IRIS.json) · [计时 · Timings](validation/WATER_ANALYTIC_COST.json)

![太阳高度 5° 的合成海湾 · Authored inlet at five degrees sun elevation](images/water-sunset-candidate.png)

## 波纹为什么会在静止时跳动

想象一条从近岸延伸到地平线的光带。远处一行像素可能跨过好几道波峰。如果把这些波都画得很清楚，移动一个像素就能改变亮度。更隐蔽的问题来自显卡计算相邻像素差值的方式。即使时间、相机和光线都固定，把同一条视线从相邻像素组的第一行移到第二行，估计的水面覆盖宽度也可能变化。旧版画法线时用相邻像素差，计算反光粗糙度时又用了朝一个方向量出的宽度。

**现在两处都从像素中心向两边量半个像素。** 在平水面上，采集阶段用这个范围过滤六组波，合成阶段把无法分辨的波面坡度方差计入高光粗糙度。远处保留柔和的反光，近岸仍能看见细纹。没有引入历史帧、模糊通道或新贴图。

打开上面的对照页，按左右方向键。海湾使用高画质水面、屏幕空间反射、天空、辉光和最终显示程序。岸边、建筑、湖底和掩码来自合成场景，关闭了不匹配这个日照方向的阴影。两版之间，67,361 个水面像素中有 5,704 个在线性水体合成阶段发生变化。整幅最终画面有 404 个像素变化。另一个关闭高光的对照显示，高光仍影响 2,378 个水面像素。

下方两条光带来自单独的受控测试。太阳高度 3°，视点离水 0.5 米，时钟固定在 17.375 秒，纯色背景，关闭倒影和辉光。只移动投影窗口一行，比较对齐的 256 × 63 像素。这里测的是采样稳定性，实际游动还会改变视角、遮挡和波形。

## Why a frozen wave can shimmer

A screen pixel near the horizon may cover several crests. To decide which crests to keep, the old capture estimated the width of a pixel on the water from adjacent lanes of a fragment quad. Changing which lane contained a ray could change that estimate. The glint used yet another width measured toward the next pixel.

On flat water the capture and glint now share the same centered width. Consider a point **P** relative to the eye and a horizontal or vertical half-pixel offset **s** at that depth, both expressed in world axes. Let **q = s.y / P.y**. Intersect the rays through **P ± s** with the plane at height **P.y**. Subtracting the two intersections gives **2(s − qP) / (1 − q²)**. This avoids subtracting two distant positions on the GPU. The normal filter uses the resulting XZ spans. Unresolved slope variance broadens the specular lobe using those same spans.

The image above is a synthetic 512 × 288 inlet rendered with the High water profile, sky, screen reflections, bloom and display transform. Shadows are off. The directional glint affects 2,378 pixels when isolated by toggling it off. Between builds 5,704 of 67,361 water pixels changed before bloom, and 404 pixels changed in the full displayed image.

The separate strip experiment freezes the camera and time, moves the projection crop by one row and registers the overlapping rays. The light sits 3° above the horizon, the eye 0.5 m above the plane. A plain background, no reflected scene and no bloom isolate the glint. Both builds still produce a bright highlight.

| 同一视线 · Same ray | Previous `2f9371c` | Centered |
| --- | ---: | ---: |
| 8 位单通道最大差值 · Largest 8-bit channel change | 69 | 1 |
| 颜色有变的像素 · Changed pixels | 158 | 4 |
| 差值超过 8 的像素 · Pixels changing by more than 8 | 15 | 0 |
| 深度完全相同的 14,336 对样本，最大法线夹角 · Peak angle at exactly equal depth | 0.88251° | 0.00000133° |
| 全部 16,128 对样本，最大法线夹角 · Peak angle including depth roundoff | 0.88251° | 0.000520° |

## 覆盖范围 · Coverage and trade-offs

- **适用范围**　中、高画质的解析波和缺少计算能力时的同类回退。原有 FFT 路径已经使用居中宽度。平衡、低画质和关闭水体光学的路径维持原状。零波幅和关闭波纹各保留 1,984 个基础粗糙度像素和 64 个地平线拒绝像素。
- **斜坡与出水**　采集保留原始导数给水流和瀑布。坡面测试的 5,184 个像素法线和深度完全一致。水下正反两种顶面各保留 66 个掠射标记和 3,006 个光学出口。合成阶段看不到独立的几何法线，对低于眼睛的倾斜顶面仍用水平近似。
- **Profiles**　Medium and High use the new analytic filter, as do matching fallbacks without the FFT path. Active FFT already used centered spans. Zero strength and disabled waves preserve the previous horizon rejection. Nonstandard projections and rays crossing the horizon retain the fallback. Tilted capture keeps raw derivatives. Below-eye slopes in the glint pass still use a horizontal approximation.
- **Cross-checks**　At 0.25, 0.5, 1.62 and 3.25 m camera heights, for distances up to 128 m, the largest new normal change including depth roundoff was 0.00338° or less. Across 4,096 samples per build the peak roughness error against independent double-precision ray intersections fell from 9.46 × 10⁻⁴ to 6.77 × 10⁻⁹. The tests also cover underwater exits, glass, flow, foam, rain, wake and waterfall controls.

| Intel Iris Xe · 256 × 64 · GPU 中位数 / median µs | Old | Centered |
| --- | ---: | ---: |
| 水面采集 · Capture A | 52.078 | 58.552 |
| 水面采集 · Capture B | 42.692 | 47.450 |
| 高光合成 · Resolve A | 55.640 | 56.524 |
| 高光合成 · Resolve B | 43.888 | 45.422 |

每个位置和阶段每版取 64 次计时，共 512 次。两版合成都输入同一份新版法线，隔离合成代码的开销。计时包含单次绘制，显卡频率和负载会波动。Iris 1.10.5 / Minecraft 1.21.11 的转换测试两版各通过 76 个程序，只有预期的 19 个片段程序发生改变，10 份计算结果一致。另有 1,596 组独立 GLSL 链接和历史检查通过。**尚未在 Minecraft 中实测这一版的观感或帧率。**

Each of the four cases used 64 draw queries per build, interleaved in both orders. Both resolves consumed the same candidate normals. GPU load and clocks vary. These tiny isolated draws cannot predict frame rate. The local Iris 1.10.5 patcher for MC 1.21.11 processed 76 programs per build, with 19 expected fragment changes and 10 matching compute readbacks. The standalone matrix linked 1,596 combinations. Minecraft play, other GPUs and in-game performance remain unverified.

## 复现 · Reproduction

在仓库根目录运行。使用新的输出路径，测试程序从 Git 读取旧版。性能对照需要另行指定同一旧版的着色器目录。Run from the repository root with a fresh output path. The comparison reads the previous revision from Git. Timing requires its extracted shaders directory.

```powershell
python -B tools/validate_gpu_water_analytic.py --output ..\afterglow-draws --sunset
python -B tools/validate_iris_water_patch.py --water-analytic --iris-jar $IrisJar --report docs/validation/local-iris.json
python -B tools/benchmark_water_analytic.py --baseline $PreviousShaders --report ..\afterglow-cost.json
python -B tools/export_water_studies.py ..\water-studies.html
```

MSVC x64 的替代入口 · Alternative with a configured x64 MSVC shell and OpenGL extension headers

```powershell
python -B tools/run_water_cache_msvc.py $GLHeaders analytic --output ..\afterglow-msvc --sunset
python -B tools/run_water_cache_msvc.py $GLHeaders analytic-cost --baseline $PreviousShaders --report ..\afterglow-cost-msvc.json
```

[采集 · Capture](../shaders/lib/geometry/lit_fragment.glsl) · [覆盖宽度 · Pixel span](../shaders/lib/water_fft_footprint.glsl) · [高光 · Glint](../shaders/lib/water_glint.glsl) · [双精度参照 · Independent reference](../tools/analytic_roughness.py)
