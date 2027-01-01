# 暮色索桥 · Full-scene anti-aliasing

[打开本地交互对照 / Local viewer](scene-aa.html) · [关闭 / Off](images/valley-0-0.png) · [均衡 / Balanced](images/valley-0-1.png) · [精细 / Fine](images/valley-0-2.png) · [离线参考 / Reference](images/valley-0-ref.png)

![暮色索桥。合成场景和四倍局部放大。Dusk crossing, a synthetic scene with 4× crops.](images/valley.png)

## 从哪里开始看

进入 **光影包设置 → 高级与调试 → 场景颜色与高光 → 全场景抗锯齿**。默认使用**均衡**。想减轻细斜线上的锯齿可以换成**精细**。如果希望保留原有锐利像素，或显卡余量有限，可以选**关闭**。切换九个画质预设都会保留这一选择。旧版颜色管线和所有调试画面直接绕过它。

在本地对照页选“桥索”，看橙色细线拐弯时留下的台阶。再选“树梢”，观察左侧针叶的倾斜边缘。点“镜头微移”切换两个采样位置。参考图用每像素 25 个样本离线计算，游戏里只有三个档位。

## 为什么不会整屏一起变软

[最终输出](../shaders/final.fsh)读取已经合成透明物体、水和辉光的线性画面。[边缘处理](../shaders/lib/scene_aa.glsl)先比较中心及上下左右的亮度，跳过平坦区域、缓慢渐变和两侧同时突变的细线中心。遇到台阶拐角，再用斜向邻居估计相邻颜色应该占多少面积。精细档会沿轮廓多看一个像素，处理更长的台阶。

相邻颜色在线性空间混合，只改 RGB。原有曝光、色调映射、显示转换和调色各执行一次。整屏抗锯齿不需要新缓冲区或历史帧。已有的水体历史滤波仍在较早的环节独立运行。

一个容易漏掉的问题是高亮拐角。早期实现用硬阈值保护星芒。三个亮像素从 1.0 升到相邻半精度值 1.0009765625 时，旁边的暗像素反而明显变暗。现在亮侧峰值从 1.0 升至 1.35 的过程中逐步增加保护权重。[385 个亮度档位](validation/SCENE_AA_TRANSITION.json)里，暗像素最大相邻变化从 0.37170 降到 0.00198。

## A closer look

In **Shader Pack Settings → Advanced and Debug → Scene Color and Highlights → Scene Anti-Aliasing**, start with **Balanced**. Choose **Fine** for shallow slopes, or **Off** for the previous unfiltered display. The setting survives preset changes. Select **Cables** in the local viewer and toggle the 0.8-pixel offset. Click anywhere to move the crop, or focus the picture and use the arrow keys.

The final pass compares the center and its four neighbors. Adjacent contrast edges can indicate a corner. Opposing jumps can indicate a narrow line whose center should stay intact. Diagonal samples estimate how far a step continues. Fine checks longer runs as well. Support for bright edges fades in smoothly across linear peaks of 1.0 to 1.35, limiting the spread of small HDR highlights. The [385-level highlight test](validation/SCENE_AA_TRANSITION.json) compares the earlier threshold with that smooth transition.

The blend affects linear RGB after bloom and before exposure. Alpha, the legacy pipeline, all debug views and earlier water history remain independent. This spatial pass needs no extra history texture or full-screen pass. A subpixel feature that misses every source sample cannot be recovered from this frame alone.

## 实测 · Measurements

Intel Iris Xe，合成输入，经实际 OpenGL 着色器处理。下表误差越小越好。斜边和手持物对比显示 RGB，山谷项目对比显示亮度。不同测试行的误差不可直接横比。

Synthetic inputs through the real OpenGL programs on Intel Iris Xe. Lower error is better. The first two rows use display RGB. The valley rows measure display luma at five positions against a 5 × 5 linear-light reference processed by the same display transform.

| 场景 / RMSE | 关闭 Off | 均衡 Balanced | 精细 Fine |
|---|---:|---:|---:|
| 12 angles × 4 offsets · 斜边 | 0.081899 | 0.041378 | 0.030494 |
| Hand silhouette · 手持轮廓 | 0.013077 | 0.006002 | 0.005982 |
| Entire valley · 全图 | 0.044476 | 0.040256 | 0.039391 |
| Cables · 桥索 | 0.063667 | 0.052720 | 0.050038 |
| Pines · 针叶 | 0.030180 | 0.023628 | 0.022174 |
| Gables · 屋檐 | 0.074568 | 0.070919 | 0.070401 |
| Stars · 星光 | 0.019988 | 0.019791 | 0.019744 |
| Frame difference, full · 全图帧间变化 | 0.053484 | 0.048409 | 0.047412 |
| Frame difference, stars · 星光帧间变化 | 0.024631 | 0.024851 | 0.024905 |

**剩余问题**　星光区域静态误差略降，但移动时的误差比关闭时高约 0.9% 和 1.1%。单个亮点和五像素星芒的独立测试都保持原值。单帧处理无法保证复杂星空在移动中完全稳定。

**Trade-off**　Motion error measures how much the change between consecutive frames differs from the reference change. Across the frame this dropped by 9.5% and 11.4%. The star region regressed by 0.9% and 1.1% despite a small improvement in static error.

| 768 × 384 synthetic final draw | 旧版 Previous | 新版 Current | 增量 Added |
|---|---:|---:|---:|
| Balanced · 均衡 | 73.632 µs | 97.942 µs | 24.310 µs |
| Fine · 精细 | 73.684 µs | 124.956 µs | 51.272 µs |

以上为交替测试的显卡中位耗时，只覆盖最终绘制。游戏帧率、真实存档的树叶与栅栏、移动时的天空和发光附魔物品仍待确认。

GPU timer medians cover one synthetic final draw. The test excludes upload and readback. Minecraft frame times, real foliage, fences, enchanted items and moving skies remain unverified.

## 验证记录 · Reproduction

- [GPU](validation/SCENE_AA_GPU.json) covers analytic edge coverage, hand shading, highlight sweeps, alpha, boundaries, scaled nearest-neighbor viewports, diagnostic controls and timing.
- [Gallery](validation/SCENE_AA_GALLERY.json) contains all five offsets and hashes of the two exported positions. The geometry and lighting in these images are synthetic. They demonstrate the final filter outside Minecraft.
- [Iris program checks](validation/SCENE_AA_IRIS.json) compare the previous build with every pack entry and additional final variants. Only the six intended normal-display fragments change.
- [Iris settings](validation/SCENE_AA_MENU.json) cover 81 preset transitions × three choices. Historical display comparisons select Off explicitly. Their old reference images are unchanged.

Run from the repository root with a fresh output path for each report. Use a checkout of [390ac16](https://github.com/GloryKazimierz/AuroraShader/commit/390ac16246ed9569a96b555ba6e064a8fe93f8bf) for the optional menu comparison. The labeled gallery uses Windows fonts.

```powershell
python tools/validate.py --historical
python tools/compile_glsl.py --scene-aa-only
python tools/validate_gpu_scene_aa.py --timing --report docs/validation/local-aa.json
python tools/render_scene_aa.py --output ../local-valley
python tools/validate_iris_water.py --iris-jar $IrisJar --slf4j-jar $Slf4jJar
python tools/validate_iris_water_patch.py --scene-aa --iris-jar $IrisJar --report docs/validation/local-aa-link.json
python tools/validate_iris_water_menu.py --iris-jar $IrisJar --reference-shaders $PreviousShaders --report docs/validation/local-aa-menu.json
python tools/export_water_studies.py ../local-preview.html
```
