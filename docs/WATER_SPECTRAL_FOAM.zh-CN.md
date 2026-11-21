# 沿着一列海浪看泡沫和高光

在「水面 / 焦散（极致）」档靠近开阔水面。看白色浪尖是否沿波前移动，再把镜头放低看夕阳。靠近时可以看到水纹各自折转亮带，拉远后细小波纹会合成较宽的反光。打开「夜光浪花」后，同一份活跃泡沫还会在夜间贡献蓝绿色微光。

## 为什么一列上升的浪可有不同的泡沫

相同高度的两个水面点，一个可以正在挤向邻点，另一个可以正在展开。光影从两层波谱计算水平位移，分别记录这一帧和上一帧。对每个像素，四点插值既给出位移，也给出同一插值曲面的局部导数。导数矩阵加单位阵后的行列式衡量一小块水面在水平方向上的面积比。面积缩小时，浪尖获得起泡的依据；已有泡沫可沿水面轨迹回溯，并随时间衰减。岸边泡沫在水面周围四个方向寻找可见、与水面高度接近的陆地采样。浅水底本身不会把整池水变成白色泡沫。

位移只用在泡沫和运动计算。水面深度仍取自 Minecraft 提交的网格，岸边、半砖和含水方块因此沿原几何轮廓绘制。速度使用前后两帧位移除以真实时间间隔，旧时间戳、无效位移和过长间隔会舍弃这次运动估计。

## 远处的亮带为什么变宽

`begin2.csh` 汇总每层波谱的斜率能量。屏幕上一像素覆盖很大一片水时，部分小波无法分辨，光影将相应的能量加入日月高光的粗糙度。这里使用每层的整体统计；局部风阵和美术坡度上限造成的差别仍有近似。水面侧面和瀑布继续使用各自的流向规则。

## 实现与复验

- `setup` 初始化；`begin` 和 `begin1` 执行行、列逆变换；`begin2` 汇总能量并记录时间。两层各 64 × 64 点，七张图像共 526,400 字节。每个计算阶段最多同时绑定五张图像。
- Intel Iris Xe 共测 25 帧，三个每帧计算阶段含同步的中位数为 0.081 ms，第 95 百分位为 0.086 ms。GPU 同时承担其他验证任务。这组数据衡量频谱更新；泡沫回溯、屏幕倒影和最终合成有各自的绘制成本。[原始时间戳](validation/WATER_SPECTRAL_FOAM_TIMING_SHARED.json)
- 独立离散傅里叶变换核对高度、两个斜率与两个水平位移。显卡测试还运行材料位移的反求、前帧取样、局部面积比、坡度统计和水面及阴影的实际绘制。[整条频谱路径](validation/WATER_SPECTRAL_FOAM_GPU.json) · [固定角度对照图](validation/WATER_SPECTRAL_FOAM_views.png)
- 关闭频谱波或缺少计算或自定义图像能力时，画质档位使用原有解析浪。[各档位的显卡验证](validation/WATER_SPECTRAL_FOAM_PROFILES.json) · [关闭及缺少能力的逐阶段对照](validation/WATER_SPECTRAL_FOAM_OFFLINE.json)

## Implementation notes

Two 64² spectra provide a horizontal map in addition to height and slopes. Foam uses the determinant of the derivative of the same bilinear displacement sampled by the material flow. A shrinking patch produces crest evidence. Shore foam checks four visible nearby land samples at the water surface's height. Two timestamped fields give velocity over the actual frame interval. The Minecraft mesh still determines all depth and silhouettes.

A third frame dispatch reduces slope statistics. The sun and moon highlights use unresolved spectral power as a roughness contribution when a pixel covers several wavelets. This is a band-wide estimate before artistic slope limiting. The seven images take 526,400 bytes independent of display size. The [native reference](validation/WATER_SPECTRAL_FOAM_GPU.json) checks the field, its consumers and its behavior when capability or time data is missing.
