# 瀑布脚下的白沫

选择 **水面 / 海岸（中）** 或 **水面 / 极光海岸**，在 **水面与反射 → 波浪、流动与泡沫** 开启 **瀑布落点泡沫**。它默认关闭，切换预设会保留手选值。开启水体光学，并把水面泡沫设为本地或持续，即可单独调整落点。瀑布水丝、水流方向和波纹仍可分别调节。[English](WATER_IMPACT_FOAM.md)

紧贴瀑布脚的泡沫最密。沿池面向外，泡沫之间逐渐露出水色，标准速度下纹理每秒向外漂约 0.30 格，从落边到 0.36 格处渐隐。泡沫使用池面当地的天光、火把光和方向光阴影。「水面波动运动」设为零可定格观察。

![相同机位下的瀑布落点与遮挡对照](validation/WATER_IMPACT_VIEWS.png)

### 怎么分辨真正接到水的池面

屏幕上看似相接的水帘和水池，在世界里可能相隔好几格。绘制水帘时，光影包记下下落流体朝外的一面、它的朝向、深度和离当前方块底面的高度。普通池面的三角形连到方块边角时，可以承接白沫。下落水柱自身的顶面和被裁切的普通池面各自带有标记，两者都照常反射和折射。整个过程复用已有的两张水面缓冲。玻璃和水帘重叠时，该像素会失去用作落点证据的资格。[Iris 方块中心偏移](https://shaders.properties/current/reference/attributes/at_midblock/) · [Iris 深度缓冲](https://shaders.properties/current/reference/buffers/depthtex/)

合成阶段在可能的交界处取样，再用实际深度把每个样点还原到世界空间。它要在同一水帘上看到一高一低两个点，同时看到贴着交界的普通池面。Iris 将顶点位置相对方块中心的偏移存成有符号字节。原版侧壁会向内缩约 1 毫米，因此从字节还原的名义高度可能比实际高出接近 1/64 格。几何阶段因此确认水帘三角形有贴近格底的真实顶点。这样屏幕上的低位样点可以放在格底上方约 5 厘米，同时另取交界本身的深度和遮挡信息。在稍宽的白沫区，还要看见中间那段水。视角过远、一个像素覆盖的水面变大时，落点会渐隐。落水项使用当前帧的证据，原有浪尖和岸边泡沫仍可从上一帧缓慢消散。[Iris 坐标空间](https://shaders.properties/current/how-to/coordinate_spaces/)

### 转动镜头时会不会闪

定格水面动画，让相机绕池面每次转动 1°，再追踪同一片水上的 2,397 个固定点。早期只靠屏幕取样时，每步有 14.18% 至 18.52% 的点跨过 1% 泡沫覆盖度阈值，画面上能看到梳齿状条纹。引入几何顶点证据后，这一比例降至 1.88% 至 2.00%，覆盖度的平均绝对变化从约 0.062 降到 0.012。对照采用 480 × 270，使取样造成的漏缝更容易看清。[镜头扫掠对照](validation/WATER_IMPACT_MOTION.png) · [当前显卡数据](validation/WATER_IMPACT_MOTION.json) · [早期原型数据](validation/WATER_IMPACT_MOTION_BASELINE.json)

### 哪些地方会起泡

图中两组机位使用同一面透得过水帘的岩壁，下方有三倍局部放大。在 144 × 112 的几何测试中，朝向四个方位的瀑布、接水面每格下降 1/9 格的缓坡都出现了白沫。悬空水帘、水帘或池沿裁去 2 厘米、两种绘制顺序的玻璃、实心护栏、普通池壁和无光洞穴均为零像素变化。把交界正中的深度样点向眼前移 0.25 米后，原本活跃的 1,755 个受测池面位置全部停泡。[27 项几何与光照结果](validation/WATER_IMPACT_GEOMETRY.json) · [场景对照图](validation/WATER_IMPACT_GEOMETRY.png) · [前景遮挡反例](validation/WATER_IMPACT_LIP.json) · [岩壁对照记录](validation/WATER_IMPACT_BANK.json)

本机 Iris 1.10.5 成功转换全部 69 组程序，其中与上一版共有的 43 组在转换后逐字节相同。三类顶面混合时，实际显卡上的折射、跨帧水面历史和极光倒影过滤也与原版逐像素一致。[Iris 与驱动检查](validation/WATER_IMPACT_IRIS.json) · [光学结果对照](validation/WATER_IMPACT_READERS.json) · [Iris 菜单切换](validation/WATER_IMPACT_MENU.json)

### 显卡耗时

在 Intel Iris Xe 上以 1280 × 720 渲染，两个场景都能看见 419,640 个接收水面像素。没有瀑布时，打开查找的配对耗时中位数增加 0.27 毫秒，HDR 图像零像素变化。有瀑布时增加 0.52 毫秒，共 78,578 个池面像素变色。每个场景的开、关两档各测 64 次，交错绘制。两档都开启本地泡沫，计时只覆盖水面合成阶段，几何采集和 Minecraft 其余阶段另计。[原始耗时与输入校验值](validation/WATER_IMPACT_TIMING.json)

### 怎么看对照

打开水体诊断的 **泡沫覆盖率**，可以看到浪尖、岸边和落水三者合成后的覆盖度。在相同机位只切换「瀑布落点泡沫」，就能看出落水单独贡献的部分。项目已有水景测试场的 `waterfall` 固定视角，可同时看见水槽、侧壁和接水池。原版流体在存档里稳定后的具体形状会影响结果。[水景测试场与机位](../tests/water_lab/README.zh-CN.md)

从瀑布背面看、交界被挡住、水帘底部没入水中，或细缝小到一个像素分不开时，能用的信息有限。光影包只根据看得见的几何决定落点。本文的显卡画面使用受控几何和光照，存档内的半透明排序、资源包差异和整帧耗时仍需游戏实测。

在 Windows 的仓库目录中，使用 Python 3.11 和项目已有的 MinGW C++ 编译器可以复跑以下三组测试。输出目录须已存在，每次运行给结果取一个新名字。

```powershell
python -B tools/validate_gpu_waterfall_impact.py --report D:/MinecraftShaders/artifacts/impact-scene-rerun.json --plate D:/MinecraftShaders/artifacts/impact-scene-rerun.png
python -B tools/validate_gpu_impact_motion.py --report D:/MinecraftShaders/artifacts/impact-camera-rerun.json --plate D:/MinecraftShaders/artifacts/impact-camera-rerun.png
python -B tools/benchmark_waterfall_impact.py --report D:/MinecraftShaders/artifacts/impact-time-rerun.json
```
