# 湖底在水里吗？ · Is the lake bed submerged?

透过水看见石头很正常。贴着湖面看时，屏幕空间反射还可能把同一块石头当成岸边的倒影，给水底叠上一层重复条纹。[浅湖修正](WATER_LAKE_GRAZING.md)需要同时确认光线穿过水面，以及被采样的物体位于水体内。只放宽深度上限，会怎样？

![水面和石床相同，下层分别是水和空气。黄色是反射射线，粉色是实际读取的石床样本。](validation/WATER_LAKE_OBSERVATIONS.svg)

我们给同一个水平水面和石床配置了两种下层。左图是连续水体。右图在上层水底新增了朝下的面和四周内壁，围成一个隐藏的空气腔。两组分别提交了 8,880 和 14,316 个水面顶点。保持光照、相机和材质相同后，19 组输入数组与显卡读回结果共 7,913,472 字节，逐字节一致。因而在这个机位，即使知道水面和石床的深度，也无法从这些数据唯一确定二者之间的介质。

**这是合成几何的反例。** 它只说明这些观测量在指定场景里的局限。没有模拟流体更新、区块建网或游戏照明，不能由此推定原版世界会稳定出现这样的悬空水层。

## 两种命中点 · Two hit positions

合成路径的像素 (89, 48) 实际读取了不透明场景的 (89, 55)。把后者反投影得到石床横坐标 −18.405 米。沿反射射线精确求交得到 −17.370 米，两者相差约一格。只查其中一个格子就可能看错岸边边界。下表的严格计数要求真实采样点和下层整条射线段都在切换介质的范围内。

| 观察项 / Observation | 前向 / Forward | 合成 / Resolve |
| --- | ---: | ---: |
| 符合条件的反射命中 / Eligible mirror hits | 189 | 189 |
| 实际采样点在区域内 / Sampled texel in footprint | 135 | 135 |
| 采样点与整个下层线段在区域内 / Texel and lower segment inside | 134 | 134 |
| 其中置信度大于一半 / Of these, confidence > 0.5 | 109 | 109 |
| 开关 SSR 的线性 RGB 单通道最大差 / Peak channel change | 0.16598 | 0.02217 |

An opaque sample can be visible through water and also be selected as a mirror hit. At a fixed 160 × 96 camera crop and 1024 × 384 light crop, we exchanged the medium below the same upper surface. Adding an underside and four inward-facing walls changed the submitted mesh. The 19 observed arrays still matched byte for byte. A hidden unsupported cavity is an adversarial visibility fixture. The test makes no claim about stable fluid geometry or lighting in a live world.

The pink marker shows where the sampled opaque texel lands. The gold ray hits the floor about one block away. We require the sampled point and both ends of the lower ray segment to lie inside the same convex region. This leaves 134 hits per path. Every one of them changed by more than 0.001 in at least one linear RGB channel when toggling scene reflections. High confidence in an opaque hit does not tell us which medium touches it.

## 为什么保留现有保护 · Why the guard stays conservative

在另一组对照中，水面开了 1 毫米和 6 毫米两种窄缝。两种宽度、两条渲染路径都保留了唯一的中央干样本，各自纠正了 350 个周边命中。两个缝宽之间，只有光照空间的 `shadowcolor0` 发生变化，说明测试能区分部分可见结构。深水例没有这份额外证据。后续需要确认下层流体所占的格子，无法确认时继续保留原行为。

The two open seams give a positive control. The light-space marker distinguishes 1 mm from 6 mm. In each pass and at both widths, one dry sample survived and 350 surrounding hits were protected. The deep fixture provides no equivalent evidence about lower fluid occupancy. A depth threshold alone cannot resolve that ambiguity. The shader keeps its existing one-cell guard.

## 复现 · Reproduce

[Native readback](validation/WATER_LAKE_OBSERVATIONS.json) · [Test source](../tools/validate_gpu_lake_observations.py) · [Lake test cameras](../tests/water_lab/README.md)

The comparison uses the project’s isolated lake test settings and the Intel Iris Xe driver. Repeating the case on `8b5ab3e` and `5c95b51` produced identical observation and seam records. This experiment does not modify any game files.

```powershell
python -B tools/validate_gpu_lake_observations.py --output lake-observations-run.json
```
