# 水面调试视图 5–8

从光影设置进入「水面 → 水体诊断」。将「高级 → 调试视图」设为 0，即可查看选中的水面数据。以下颜色直接送到最终显示。调曝光、泛光或饱和度时，这些数值保持可比。

| 视图 | 读到的量 | 怎样解读 |
|---|---|---|
| 5　高光粗糙度 | 日月高光分布函数实际收到的斜率尺度 α，含未分辨波纹的斜率能量 | 灰度 = clamp(4α, 0, 1)。平静晴空的基础 α 为 0.060，完全降雨时为 0.135。仅已运行到高光计算的水像素有数值；其他已采集水像素在无有效计算时显示洋红。 |
| 6　焦散采集 | 阳光视角下顶层水面的 X、Z 坡度 | 红色 = 0.5 + Nx/Ny，蓝色 = 0.5 + Nz/Ny。绿色为 1 表示水面记录与实际阴影深度配对成功。水底聚焦亮度还要经过后续光路、面积比及衰减运算。 |
| 7　16 米频谱场 | 每 16 米重复的一层 64×64 波谱输出 | RGB 依次显示 0.5 + 2×高度（米）、0.5 + 4×X 坡度、0.5 + 4×Z 坡度，显示范围各自限制在 0–1。RGB 都为 0.5 表示该采样点高度和坡度均为零。 |
| 8　64 米频谱场 | 同一时刻另一层 64×64 波谱输出，周期为 64 米 | 与视图 7 共用坐标方向和色标，便于比较短浪和长浪。只接受本帧的计算结果。 |

蓝色表示功能已关闭，橙色表示需要的运行能力或画面模式不可用，洋红色表示该位置缺数据。视图 5 对未采集的表面显示黑色。6–8 会把整张源图展开到屏幕上；缩放只改变一格在屏幕上的大小。开启「焦散（极致）」预设可同时提供阴影空间水面记录与受支持显卡上的频谱结果。雨天粗糙度可以在「海岸（中）」档观察。

[生产着色器绘制的四项对照](validation/WATER_MATERIAL_VIEWS.png) · [显卡逐像素验证](validation/WATER_MATERIAL_VIEWS_GPU.json)

## English

In Water Diagnostics, view 5 shows the roughness entering the sun/moon BRDF. It maps α = 0–0.25 to grayscale and includes the active slope-variance filter. A captured surface that never reaches the BRDF appears magenta. View 6 visualizes the **caustic source** in light space. Red and blue encode the decoded X/Z water slopes, biased by 0.5. Green marks a record paired to its captured light-space depth. Focusing and attenuation at the bed take place later.

Views 7 and 8 inspect the short and long spectral fields independently. They sample the actual frame-stamped 128×64 compute atlas, with each 64×64 band spanning the screen. Red maps height in metres with scale 2, while green/blue map X/Z slopes with scale 4. Zero is midgray. Blue means the producer is disabled, orange means an unsupported capability or display mode and magenta means missing data. Legacy nonzero Debug View selections take priority.

To reproduce the readback and preview, run `python -B tools/validate_gpu_water_material_views.py --report docs/validation/NEW_material.json --plate docs/validation/NEW_material.png` on a supported Windows system with the native compiler. The fixtures combine a controlled optical surface, production shadow fragments, production wave dispatches and actual final-stage readback. Live game scheduling and the appearance in a Minecraft world require an in-game observation.
