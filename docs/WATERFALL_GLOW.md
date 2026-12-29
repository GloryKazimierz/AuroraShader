# 瀑布入水处的夜光 · Bioluminescent waterfall foam

没有风，池面也会被瀑布搅动。夜里靠近能看见天空的水池，观察水帘脚下的浅蓝色碎光。亮点随泡沫散开，在离落点约三分之一格的范围内消退。波纹还会继续向外弯曲倒影。

Look for blue-green flecks in the foam below a waterfall at night, even when there is no wind. The light fades inside the foam strip. The ripples can bend the reflection farther out.

![夜间水帘与水池的显卡合成慢放 · Native night pool at half speed](images/waterfall-glow-replay.png)

[21 帧读回 · Replay data](validation/WATERFALL_GLOW_REPLAY.json) · [回放程序 · Renderer](../tools/render_waterfall_glow.py)

### 在游戏里看 · In a world

1. 选择 **水面 / 极光海岸**。在 **水面与反射 → 波浪、流动与泡沫** 中开启 **瀑布落点泡沫**，保留 **夜光浪花**，波动运动设为 1。落点泡沫仍然默认关闭。
2. 选一处露天瀑布，贴近水面看池面与水帘的交界。调低风浪强度便于分辨落点自身的光。转到斜侧面，留意白沫和倒影是否一起移动。
3. 把波动运动调为 0，新增发光会关闭。光学涟漪有独立开关。关掉涟漪，发光仍应跟着泡沫走。

Select **Water / Aurora Coast**. Enable **Waterfall Impact Foam** and keep **Bioluminescent Surf** on. The preset already enables surf light and optical ripples. Impact foam remains opt-in. Set **Water Wave Motion** to 1 and lower wave strength to isolate the contact. Try a side view and then toggle **Waterfall Impact Ripples**. Motion 0 disables the new light.

### 让光跟随白沫 · Attaching light to the foam

旧版只用风浪引起的水面运动激发夜光。在风浪强度为零的池面，落水能产生向外漂移的泡沫，发光强度却为零。现在复用已通过几何和光照检查的落点泡沫覆盖度。没有新增纹理、渲染阶段、历史缓冲或玩家选项。

- **亮斑的位置**由落水白沫中正在移动的气泡决定。稀薄的边缘随覆盖度平滑淡出。夜色、天光可见度与火把光继续控制亮度。
- **重叠时的亮度**取决于落点泡沫占总泡沫的比例。最后一次合成还会乘以总覆盖度，这样岸边反复堆起的泡沫就不会把落点的光放大。风浪和落水两种激发取较强者。
- **历史稳定性**沿用[上一版的保护](WATER_FOAM_HISTORY.md)。光只使用当帧接触数据，不把瀑布存进浪尖和岸沫的持久历史。

The previous emitter depended on wind-driven surface velocity. The [water resolve](../shaders/lib/water_foam_resolve.glsl) now also uses the coverage of the moving impact foam. The existing optical ripple branch already computes it. With ripples disabled the foam branch evaluates the same contact once.

The contact term is scaled by its share of total coverage before the final mix. The mix multiplies by total coverage, cancelling the extra weight from overlapping bank foam. Taking the stronger of the wind and impact contributions prevents a double highlight. Darkness and skylight control the result, and local block light reduces it. This is an artistic surface emission. It does not illuminate nearby blocks or simulate individual organisms.

### 固定机位 · Matched views

![日间与两次夜间采样、涟漪对照 · Matched day and night samples](images/waterfall-glow.png)

[原始数据 · GPU measurements](validation/WATERFALL_GLOW_GPU.json) · [12 组对照 · Native test](../tools/validate_gpu_waterfall_glow.py) · [Iris 转换 · Iris program checks](validation/WATERFALL_GLOW_IRIS.json)

| 场景 / Scene | 变化像素 / Changed | 接缝平均线性亮度 / Mean lip luminance |
| --- | ---: | ---: |
| 白天，波纹关或开 / Day, either ripple mode | 0 | 不变 / Unchanged |
| 夜间 17.00 s / Night A | 3,171 | 0.01465 → 0.06240 |
| 夜间 17.25 s / Night B | 3,005 | 0.01531 → 0.07626 |
| 夜间加波纹 / A and B with ripples | 3,170 / 3,010 | 与上两行一致 / Same lip means |
| 暗池、仅火把、撤销水帘标记、冻结和关闭夜光 / Controls | 0 | 不变 / Unchanged |

Intel Iris Xe，320 × 192，固定机位，风浪强度 0。昼夜对照使用光影包实际水面采集和合成程序，岩壁与光照为合成输入。夜间翻转太阳方向，压暗输入颜色并调整雾色。223 个接缝采样点以线性 RGB 加权计算亮度。所有新增亮度都落在原有动态接触标记内。外圈和远水不变，透明度与运动标记不变。

The still comparison maps each linear channel through `x / (1 + x)` and then sRGB, using the same scale for all three columns. The right column displays positive channel differences. The replay uses the pack's own final display shader on 21 real GPU samples, without interpolation. Each sample advances the simulation by 0.05 s and displays for 0.10 s, with a one-second hold at the end. Both tests omit bloom and temporal filtering.

### 视角与遮挡 · Viewing angles

保持相机到落点附近目标的距离不变，重新绘制水帘、池面和深度。角度以水平线为基准，向下为正。左右机位在同一俯角下各偏转 32°。每个视角都比较两版同一个镜头，变化像素数受投影面积影响。

| 视角 / View | 变化像素 / Changed pixels | 最大亮度增量 / Peak ΔY |
| --- | ---: | ---: |
| 14° 贴水 / Low | 1,642 | 0.01762 |
| 27° 左侧 / Left | 3,642 | 0.15546 |
| 27° 右侧 / Right | 3,546 | 0.15760 |
| 58° 俯看 / High | 6,552 | 0.15792 |
| 两种玻璃顺序、水帘底部悬空 0.30 格 / Both glass orders and a gap | 0 | 0 |

[七个镜头 · Camera and occlusion records](validation/WATERFALL_GLOW_ANGLES.json)

The camera orbits a fixed target. Every pose uses fresh geometry and depth. Both glass draw orders and a sheet ending 0.30 blocks above the pool produced zero contact markers. The low view shows a weaker peak as more surface area fits inside each pixel. These discrete views cannot establish stability throughout a moving camera path.

额外展开 144 种泡沫档位、夜光、落点、波纹、波速和时域组合。128 种的有效着色代码保持一致，16 种进入新增发光分支。全部组合的着色目标、落点计算调用次数和运动标记写入次数都不变。

A separate source comparison across 144 option combinations found 128 identical bypass paths and 16 active light paths. Render targets, calls to the contact calculation and motion flag writes were unchanged throughout.

这轮通过 762 组水体光学、153 组时域和 122 组诊断编译链接。Iris 离线对照覆盖两版各 23 个程序，仅 5 组预期的片元程序改变。游戏内的视角切换、真实遮挡、泛光叠加、Iris 调度和实际帧率尚未验证。

The offline link matrix includes 19 graphics programs and four compute programs per version. Only five intended fragments changed. Live Iris scheduling, moving cameras, real occlusion, bloom interaction and gameplay performance remain unverified.

### 复现 · Reproduce

按[工具说明](WATER_SSR_CACHE.md)准备完整 Git 检出和独立的输出路径。Export the shaders from `ecde0c3c9cb7bdfc68c0bc42e77bb6cc52e33d1f` to `OLD_SHADERS`. For MSVC use the `glow`, `glow`, `glow-replay` and `iris` suites with the same arguments.

```powershell
python -B tools/validate.py --historical
python -B tools/compile_glsl.py --water-optics-only
python -B tools/compile_glsl.py --water-temporal-only
python -B tools/compile_glsl.py --water-diagnostic-only
python -B tools/validate_gpu_waterfall_glow.py --baseline $env:OLD_SHADERS --report comparison.json --plate comparison.png
python -B tools/validate_gpu_waterfall_glow.py --baseline $env:OLD_SHADERS --angles --report angles.json
python -B tools/render_waterfall_glow.py --report replay.json --plate replay.png
python -B tools/validate_iris_water_patch.py --waterfall-glow --reference ecde0c3c9cb7bdfc68c0bc42e77bb6cc52e33d1f --iris-jar $env:IRIS_JAR --link-workers 1 --report iris.json
```
