# 岸壁的倒影为什么会弯？

找一处水帘能直接落进池面的瀑布，在对岸选一条容易辨认的竖线。贴近水面，观察白沫外侧的倒影。波峰经过时，线条会在清水中摆动。换到浅水上方俯看，可以用水底的纹路作参照。太阳或月亮贴近地平线时，还可以沿同一排波纹追踪高光。

**设置。** 选择 **水面 / 极光海岸** 会自动开启落点波纹，另外七个预设会将其关闭。手动入口为 **水面与反射 → 波浪、流动与泡沫 → 瀑布落点波纹**，需要水体光学、风格化水面和线性 HDR 场景。关闭水面泡沫也能看见波纹。**瀑布落点泡沫** 仍可单独调节。折射、屏幕空间反射、日月高光分别遵循各自的设置。

![同一座瀑布在两个时刻的对照。左侧为早期直波峰，右侧为当前弯曲波峰](validation/WATER_RIPPLES_CURVED_VIEWS.png)

## 从水帘到岸边的一个纹素

1. 水面绘制阶段记录可见水帘和承接它的水面。合成阶段利用三维位置和当前最前方的深度，检查水帘、交界线和池面是否相接。玻璃盖住落点、水帘悬空或远处像素无法分辨交界时，着色器会放弃这处扰动。
2. 以一格等于一米计算，波长为 25 厘米，默认传播速度每秒 0.625 米，波高模型的振幅约 1.8 毫米。波纹强度在靠近落点和离开落点时平滑过渡。计算坡度时，同时对正弦波和控制强度的包络求导，边缘才能自然过渡。两个方向叠加后的坡度上限为 0.045，远处过于细密的波纹逐渐淡出。
3. 波纹改变这一像素的光学法线。反射射线随之偏转，命中岸壁的另一个纹素；菲涅尔混合、折射和日月高光也使用同一法线。屏幕外的景物依赖原有的反射回退。开启极光倒影滤波时，采样范围跟着反射方向平滑转动，能减少细光带经过波峰时的闪跳。
4. 光学波纹覆盖到落点外 46 厘米，白沫在 36 厘米内淡出。白沫的漂移速度约每秒 0.30 米。在外侧 10 厘米的清水带里，可以单独看到岸壁弯曲。水面轮廓、深度和阴影沿用原有网格。在暗处，只要射线命中了明亮岸壁，水面也能反射其纹理。

## 弯曲的波峰与运动中的倒影

水流完全均匀时，落水会在池面形成一列近似平行的直纹。当前版本让水帘不同位置的波峰略早或略晚抵达，以两段固定在世界坐标中的相位变化，模拟沿水帘宽度分布不均的落水。计算水面高度在两个水平方向上的坡度后，岸壁倒影和日月高光都会沿这条弯曲的波峰移动。模型每 128 格空间、每 4 秒本地时间平滑衔接，影响范围仍受可见落点约束。

在宽 1.65 米的测量区间，波峰最靠前和最靠后的位置相差约 7.4 厘米。这是沿池面量到的**水平弯曲**，波高振幅依然约为 1.8 毫米。经过 0.1 秒，波峰平均向池中前进 6.20 厘米。相机固定位置旋转 1° 后，1,701 个采样点的射线命中置信度均保持在 60% 以上，个别明亮边缘仍有重新采样产生的变化。[波峰位置](validation/WATER_RIPPLES_CRESTS.png) · [同机位两版画面](validation/WATER_RIPPLES_CURVED_VIEWS.png) · [旋转时的读数](validation/WATER_RIPPLES_ROTATION.json)

开启水面时域滤波时，有活动波纹的落水带直接使用本帧颜色，同时把这个像素的历史深度标记为失效。下一帧水帘如果被挡住，旧倒影就无法重新混进水面。这个标记依据整个活动波带的几何证据，波浪瞬间变平时也不会反复开关。冻结波浪和普通水面仍可使用原有时域滤波。标记复用已有的全分辨率 R16F 纹理 9 的另一面。双开且波速非零时，每像素多写 2 字节，每个合格水面像素再读 2 字节。[Iris 的缓冲交换](https://shaders.properties/current/reference/shadersproperties/rendering/#flip) · [Iris 纹理分配源码](https://github.com/IrisShaders/Iris/blob/1.21.11/common/src/main/java/net/irisshaders/iris/targets/RenderTarget.java#L41-L46)

35 帧闭环测试从已有的静水历史开始。活动波带有 3,084 个已标记采样点，其中 3,041 个具有足够的信号可测相位。按反差与距离分成的四组中，开启时域后波动振幅都完整保留，测得相位延迟为 **0 毫秒**。挡住水帘后的首帧就回到当帧光学颜色，同时恢复有效的静水历史。远处 8,243 个静水点仍能平滑噪声，两道合成也都保留了原始半透明度。[35 帧连续测量](validation/WATER_RIPPLES_CURVED_HISTORY.json) · [半透明度对照](validation/WATER_RIPPLES_HISTORY_ALPHA.json)

当前版本通过 612 组水体光学编译、420 组画质预设编译，以及项目当前和历史检查。已安装的 Iris 1.10.5 转换了 120 组配置。与直波峰版共用的 100 组中，87 组程序逐字节相同，另外 13 组仅预期的片元阶段发生变化。新增 20 组核对了泡沫、时域与冻结波速组合下实际读写的纹理。在独立的浅池测试里，2,395 对有效折射采样有 657 对改读了其他底纹。栏杆、玻璃和普通池对照均未误触发。[Iris 读写验证](validation/WATER_RIPPLES_CURVED_IRIS.json) · [菜单验证](validation/WATER_RIPPLES_CURVED_MENU.json) · [六个光学场景](validation/WATER_RIPPLES_CURVED_OPTICS.json)

Intel Iris Xe 在 720p、默认关闭水面时域时，开启波纹使单次水面合成的配对中位耗时在普通池增加 **0.67 毫秒**，在瀑布占据大部分画面时增加 **1.55 毫秒**。瀑布镜头有 110,642 个水面像素改变，普通池输出完全一致。即使单独运行计时，瀑布样本差额的第 10 至第 90 百分位仍为 −3.06 到 +6.58 毫秒。这个中位数适合估算该显卡上这一道合成的量级，游戏整帧仍需另测。[每个场景的 64 对原始样本](validation/WATER_RIPPLES_CURVED_TIMING.json)

时域保护另外用了 320 × 192 的固定裁片计时。光学合成的配对中位差为 +0.014 毫秒，落在样本波动内（第 10–90 百分位为 −0.510 到 +0.390 毫秒）。时域合成在该裁片中节省 0.072 毫秒（第 10–90 百分位节省 0.042–0.110 毫秒），当时有 7,219 个活动像素可以跳过原有的历史处理。光学合成输出的颜色和透明度在全图逐像素一致。[两道合成的独立计时](validation/WATER_RIPPLES_HISTORY_COST.json)

## 直波峰参考版的测量

![参考版同机位对照。由上到下依次为浅池底、岸壁倒影、日光、月光、暗池与矿纹](validation/WATER_RIPPLES_OPTICS.png)

直波峰参考版 `ebdd1e0` 通过了 606 组水体光学编译链接、420 组画质预设编译链接，以及项目当前和历史检查。本机 Minecraft 1.21.11 配套的 Iris 1.10.5 转换了 100 组配置，Intel 驱动链接了图形程序并执行了频谱波计算。关闭新增的预设效果后，69 组历史程序都能逐字节还原。[Iris 程序验证](validation/WATER_RIPPLES_IRIS.json) · [预设切换](validation/WATER_RIPPLES_MENU.json)

Intel Iris Xe 在 1280 × 720 下开启波纹，单次水面合成的配对中位耗时在普通池增加 **0.70 毫秒**，在可见瀑布场景增加 **1.44 毫秒**。计时两侧均开启局部泡沫、屏幕空间反射和日月高光。普通池的 HDR 像素变化数为零。计时只覆盖输入已就绪的一次显卡绘制，游戏整帧还包括地形、阴影及后处理等开销。[显卡配对计时](validation/WATER_RIPPLES_TIMING.json)

镜头向下倾斜 25° 时，跟踪水面中心一点：关闭波纹时，它采到岸壁的第 117 行；开启后，相隔半个周期的两次采样分别命中第 115 行和第 120 行。白沫以外的清水带中，844 对两次都有效的反射射线有 599 对改读了其他纹素。另有 28,160 个不属于承接水面的像素逐一核对，变化数为零。亮矿脉与暗岩在倒影里仍可辨认。[岸壁反差与覆盖数据](validation/WATER_RIPPLES_BANK_CONTRAST.json)

在 20 厘米深的棋盘格浅池里，关闭反射和高光后，2,395 对有效折射采样中仍有 461 对改读了其他底纹纹素。太阳和满月的高光分别在 1,348 和 1,184 个水面像素上变化，朔月未出现额外亮斑。在落点前放置厚 12.5 厘米的遮挡物后，波纹扰动消失，水面本身仍能反射可见岸壁和遮挡物。[显卡原始读数](validation/WATER_RIPPLES_OPTICS.json) · [遮挡对照](validation/WATER_RIPPLES_OCCLUSION.json)

另一个测试在两个夜间方位下让反射方向仅转动 0.00001 弧度。若突变为单点天空采样，线性 RGB 最大跳变可达 0.0063–0.0082；保留滤波采样范围后降到约 0.0000013。这项试验检验的是坡度经过零点时的连续性。移动镜头的整段时域稳定性需要另行验证。[同尺度误差图](validation/WATER_RIPPLES_RIBBON.png) · [像素读数](validation/WATER_RIPPLES_RIBBON.json)

**改进前的时域响应。** 加入活动波带标记之前，用每秒 60 帧的采样节奏，低反差倒影开启水面时域后保留了 74%–82% 的波动振幅，比当前帧慢 24–27 毫秒；中等反差倒影保留 80%–95%，延迟 2–3 毫秒。这个选项默认关闭。测试使用真实反射程序的 24 个相位，并执行了 82 次时域合成，镜头保持固定。[连续帧测量](validation/WATER_RIPPLES_TEMPORAL.json)

**待修正的浅湖倒影。** 在水深 50 厘米的浅湖里，眼睛高出水面 25 厘米、视线向下 3° 时，当前屏幕空间反射有时会把水底纹素当成镜像来源。显卡已在远离瀑布的机位复现。修正时还需保留透过水面看到的水底，以及真实低岸的倒影。

以上数据来自本机 Intel 显卡的受控 OpenGL 场景。这次没有运行 Minecraft。存档内的美术效果、资源包网格及玩家移动时的整帧耗时仍待游戏内采集。

## 如何观察差异

固定机位和波浪相位，仅切换落点波纹。低角度看岸壁倒影，俯视看折射的水底，太阳或月亮低垂时看亮斑。选一个没有水帘的池子作对照。若运动中的细亮纹路带有拖尾，可以单独切换水面时域滤波进行比较。

在 Windows 项目目录运行下面三项可复现显卡场景和计时。结果写入 D 盘已有目录。复跑时请使用新的输出文件名。

```powershell
python -B tools/validate_gpu_impact_bank_rays.py --wide --only snell contact glass pool dark-bank clarity near-occluder --report D:/MinecraftShaders/artifacts/local-ripples.json --plate D:/MinecraftShaders/artifacts/local-ripples.png
python -B tools/validate_gpu_impact_temporal.py --contact-mask --report D:/MinecraftShaders/artifacts/local-ripple-history.json
python -B tools/benchmark_waterfall_impact.py --effect ripples --report D:/MinecraftShaders/artifacts/local-ripple-cost.json
```

复现两道合成的独立计时时，在上面的时域测试命令中追加 `--keep-inputs D:/MinecraftShaders/artifacts/local-water-inputs`，保留真实输入。然后运行 `python -B tools/benchmark_impact_temporal.py --inputs D:/MinecraftShaders/artifacts/local-water-inputs --report D:/MinecraftShaders/artifacts/local-mask-cost.json`。

复现波峰图时，向 `tools/validate_gpu_curved_impact_fronts.py` 的 `--straight` 传入提交 `ebdd1e0` 中的 `shaders` 目录，向 `--curved` 传入当前 `shaders` 目录。脚本会比较两处机位、两个时刻。`tools/validate_gpu_impact_front_rotation.py` 在固定相机位置转动一度后，对照同一批世界坐标点。输出文件可直接指定到 D 盘。

[English guide](WATER_IMPACT_RIPPLES.md) · [落点的几何验证](WATER_IMPACT_FOAM.zh-CN.md)
