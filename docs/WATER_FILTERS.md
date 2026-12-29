# 水底纹理为什么会跳？ · Following a ray between pixels

镜头俯角从 61.21° 变到 61.30°。折射光线在水底移动不到 0.005 个像素，旧画面里一块亮石头忽然变暗。原因是射线虽然有小数坐标，最后取色时却只保留了它所在的那一格。

Tilt the view down by 0.09°. A refracted ray moves less than five thousandths of a pixel across a bright edge. Sampling a single texel turns this small shift into a large brightness jump. The new resolve keeps the fractional coordinates of each hit. It blends four samples when their depth and geometry agree.

![同一组波纹折射水底星形镶嵌。Nearest and filtered views of the same submerged compass.](images/water-inlay.png)

看金色横线和青色圆环。左侧会整格跳动，右侧线条随波纹移动，最细的边缘也会柔和一些。这段回放固定镜头，在同一个两米深水池里改变水面法线。画面经过真实的平面校验、光学合成和最终显示程序，输入是专门绘制的图案和周期波形。下方的转动镜头实验单独测量相机运动。

The [24-frame replay](validation/WATER_INLAY.json) shows a 128 × 72 crop enlarged three times. Each frame uses a fresh draw. Count each 8-bit RGB channel that moves more than 64 levels between successive frames, excluding the loop boundary. The count drops from 27,220 to 11,922. This includes genuine motion as well as sampling artifacts. The counts describe only this pattern.

![11 次相机俯仰采样的线性红通道读数。Linear red channel, before and after.](images/water-subpixel.svg)

**在哪个预设能看见？** 选 **水面 / 焦散（极致）** 可以同时看到平面折射和水底焦散。**水面 / 极光海岸** 和 **水面 / 倒影（高）** 使用了改进后的倒影过滤。极光海岸默认仍沿原视线读取水底。想比较折射，可以保持其它设置不变，在该预设里单独把“水面折射”从“关”切换为“可信水平水池”。

**Which preset?** Ultra already enables planar refraction. On Aurora Coast, use refraction 1 to try it alongside the night sky, or 0 to keep the original straight-through transmission. The reflection fix applies when a surface ray hits visible geometry. No preset or render target was added.

## 颜色和直射光不能分开平均 · Light belongs to a sample

假设两块石头各占一半。第一块亮度是 1，全部来自太阳。第二块亮度是 0.2，全部来自环境光。实际直射光是 0.5。先分别平均亮度和直射比例再相乘，就会算出 0.3。焦散的强度也会跟着算错。

For a sample with linear RGB `L`, directional fraction `q` and bilinear weight `w`, accumulate two colors.

```text
direct   = sum(w * L * q)
indirect = sum(w * L * (1 - q))
```

Only the first color gets the incoming Beer–Lambert attenuation and caustic focusing. Both cross the outgoing water path. The sky contribution enters once. At a fixed endpoint the present scattering model is linear in nonnegative source radiance. The independent CPU reference transports each of the four samples first, then combines them. The two evaluations should agree.

[终点取样 / Endpoint selection](../shaders/lib/water_refraction.glsl) · [平面校验 / Planar proof](../shaders/lib/water_refraction_tiles.glsl) · [水体传输 / Transport](../shaders/lib/water_refraction_transport.glsl)

## 一堵很斜的墙 · A wall seen almost edge-on

对于不透明平面，屏幕上的深度值沿像素坐标线性变化。反过来检查这个关系，可以发现单看法线很难认出的断层。例如相邻三个像素到相机前方的距离是 100、10、9 米。乍看它们的方向接近一致。若属于同一个平面，第三个距离应约为 5.26 米，因为三者的倒数才应等间隔。

In [reflections](../shaders/lib/water_reflection_filter.glsl), the two complete axes and the optional diagonal must agree with the projected depth plane before their colors can contribute. At a silhouette only the supported direction can contribute. A rejected diagonal loses its own weight. A failed axial check keeps the nearest sample.

在折射里，水面和水底已经做了 3×3 几何检查。沿近乎平行的墙看过去，另一面墙可能离拟合平面只有不到 2 毫米，实际却隔了一米。新检查再用同一批深度值验证投影关系。不符合时保留命中点本身的颜色和光照比例。真实遮挡、无效深度和透明层仍按原规则处理。

Both filters allow eight 24-bit depth increments of numerical error. Far from the camera each increment spans more world distance. Very thin distant steps can remain ambiguous. This test cannot recover off-screen geometry or hidden layers.

## 对照试验 · Driver checks

[转动镜头的原始读数 / Camera turns](validation/WATER_SUBPIXEL.json) use a 48 × 32 crop, a two-metre pool and 11 camera pitches from 60.76° to 61.66°. The table gives the largest absolute change in any linear RGB channel between adjacent frames. The graph above plots just the red channel. No history buffer participates.

| 路径 / Path | 原版 / Nearest | 新版 / Filtered |
| --- | ---: | ---: |
| 平面折射，直射比例相同 / Planar, equal shares | 0.54198 | 0.00252 |
| 平面折射，跨明暗边界 / Planar, different shares | 0.47747 | 0.00222 |
| 强制逐步追踪，不同直射比例 / Forced marching, different shares | 0.47744 | 0.00221 |
| RGB 色散，不同直射比例 / Dispersion, different shares | 0.47763 | 0.00222 |

这组镜头共检查 352 个颜色结果。关闭折射时，新旧两版 16,896 个像素的四个通道精确一致。测试只检查了指定水底图案和小幅转动，游戏里的植物、玻璃和动态光照还需要实测。

- [反射轮廓 / Reflected edges](validation/WATER_SSR_STENCIL.json) checks color reconstruction after a ray has hit. Of 720 deliberately mismatched bright samples, 600 leaked color before and none leaked after. The 720 sloping-plane controls retained interpolation. The viewing angles correspond to six combinations of viewport height and field of view.
- [严格步进与薄墙 / Strict rays and thin walls](validation/WATER_REFRACTION_WALL.json) compares an intermediate four-tap build without the depth check against the guarded version. All 120 depth steps leaked in the intermediate build. All 120 now keep the center color, and all 120 planar controls still filter. The original nearest-only implementation could not mix a neighbor here. This experiment caught a problem introduced during development.
- 严格步进实验保留偏移 0.05 至 0.40 像素的已命中射线。偏移 0.48 时，粗步进有时先跨进相邻格，导致求交流程主动拒绝。该情况不在表内。命中后的过滤无法恢复未命中的射线。

[联合回归 / Optical regressions](validation/WATER_FILTERS_GPU.json) also exercises foam, invalid endpoints and mixed lighting. On 25 displaced receivers the peak linear error was below 0.000022 with ordinary refraction and with RGB dispersion. Setting the center's direct share to zero left a 0.00776 contribution from its lit neighbors. Setting all four to zero preserved the HDR output exactly.

关闭折射的逐值对照固定在浅滩修复后的 `e90be88`，因为更早的实现使用了不同的水底连续性判断。0.002 米极浅水会直接回退。单独编译“关”和“RGB 水平水池”时，32 位浮点通道相差最多 1.19 × 10⁻⁷。验证同时要求真实 RGBA16F 输出完全一致，并在同一 RGB 程序内强制让区块校验失败，确认回退前后 32 位输出完全一致。跨程序的浮点误差另设 2 × 10⁻⁷ 的上限。

The off-path reference is the previous level-bed revision. An exact cross-program FP32 assertion at sub-bias depth is now split into exact HDR storage, an exact forced miss within the same shader variant and a recorded FP32 cross-variant difference. This distinguishes rounding from an accidental ray hit.

## 成本 · Cost

复用已经读取的窗口深度。只有通过检查的折射终点才补取三个邻点的颜色和直射比例，一条射线最多额外读取六次。RGB 色散需要三条射线。不增加贴图或缓冲区。

[配对 GPU 计时 / Paired measurements](validation/WATER_FILTERS_COST.json) use 64 queries per revision per case, alternating the order and verifying timed readbacks against regular draws. Values below are median microseconds for `composite1` on Intel Iris Xe 31.0.101.3962.

| 测试 / Scene | 分辨率 / Crop | 旧版 / Before | 新版 / After |
| --- | --- | ---: | ---: |
| 窗灯倒影 / Bank | 320 × 144 | 428.77 | 430.48 |
| 平面折射 / Planar | 192 × 108 | 246.66 | 254.36 |
| RGB 色散 / Dispersion | 192 × 108 | 611.00 | 655.33 |

两版的第 10 至第 90 百分位区间都有重叠。其它验证也在运行。这里没有测试整帧、游戏帧率或实验性严格步进的最坏开销。折射开启时，建议先用“可信水平水池”。

The timing ranges overlap and other validation was running. The measurements exclude tile generation, uploads, the final pass and readback. The bank control has identical linear pixels. The transmission tests change 16,342 pixels each. Neither these timings nor [offline Iris links](validation/WATER_FILTERS_IRIS.json) establish Minecraft performance or scheduling.

## 如何复现 · Reproduction

From an x64 Visual Studio developer shell, supply the directory containing the Khronos headers, a fresh results folder and an exported copy of the `shaders` directory from [e90be88](https://github.com/GloryKazimierz/AuroraShader/commit/e90be88ca1f3a8d026bbe523195ec351df08e1b0). Use the full Git checkout for the historical checks.

```powershell
python -B tools/run_water_cache_msvc.py $headers stencil --baseline $previous --report "$results/stencil.json"
python -B tools/run_water_cache_msvc.py $headers subpixel --baseline $previous --report "$results/subpixel.json"
python -B tools/run_water_cache_msvc.py $headers wall --report "$results/wall.json"
python -B tools/run_water_cache_msvc.py $headers filters --report "$results/regression.json"
python -B tools/run_water_cache_msvc.py $headers filter-cost --baseline $previous --report "$results/timing.json"
python -B tools/run_water_cache_msvc.py $headers inlay --baseline $previous --report "$results/inlay.json" --animation "$results/inlay.png"
```

`wall` 单独运行即可验证最终结果。报告中的对照版是开发中尚未加深度保护的四点过滤，早于最终提交。不要把旧版单点着色器传给这个测试作为对照。测试中的严格步进很慢，完整回归可能需要数分钟。

For an in-game comparison, pan slowly across a shallow tiled pool, then view its edges through glass. Repeat in shadow and sunlight. Look for a moving seam where the bed changes level. Check a steep submerged wall separately with Strict128. Minecraft, other drivers and frame pacing remain unverified.
