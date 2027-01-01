# 从主世界走到末地 · Beyond the Overworld

[本地对照页 / Local comparison](scene-coverage.html) · [中文路线](AURORA_ROADMAP.zh-CN.md) · [English roadmap](AURORA_ROADMAP.md)

| 场景 / Scene | [2a26167](https://github.com/GloryKazimierz/AuroraShader/commit/2a261677b516ceffe97ad598e075ecbe7fe7dcd8) | 维度与前景修正 / Updated |
|---|---|---|
| 下界长廊 · Nether vault | ![旧版门框](images/fog-vault-baseline.png) | ![远处的红雾](images/fog-vault-candidate.png) |
| 末地浮岛 · End islands | ![旧版冷光](images/fog-islands-baseline.png) | ![原生光照与紫雾](images/fog-islands-candidate.png) |

两组画面使用相同的测试几何和镜头，分别把合成的场景颜色、法线和深度送进两版光影的延迟着色与最终输出。末地同时改变了日照和雾。下界的近景可以作为观察雾起点的参照。图片来自 Intel Iris Xe 的 OpenGL 测试，未进入 Minecraft。

Each pair holds geometry and camera fixed. The pack's deferred and final programs shade generated color, normal and depth inputs on Intel Iris Xe. The End comparison includes both lighting and fog changes. These are controlled OpenGL renders outside Minecraft.

## 为什么末地不能只检查天光

原版 1.21.11 的末地与主世界都能报告有天光、没有天花板。只检查这两个开关会让末地石跟着主世界的太阳变色。[维度信号](../shaders/shaders.properties)读取相机所在群系的分类。末地群系和无天光世界保留原版光照贴图，跳过额外的方向光、太阳阴影和主世界天色。这个判断独立于水体预设。模组维度如果复用末地群系，也会继承这个选择。

[雾](../shaders/lib/fog.glsl)在默认线性场景里保留近处 24 格。之后每多走一格，透射率乘以一个略小于 1 的常数。走到 100 格时，下界长廊仍透过约 53% 的原始颜色，开阔末地约 74%。剩余部分来自当前维度的雾色。两条路径共享雾密度和起始距离，但这里不套用主世界的海拔或降雨系数。关闭雾、使用旧颜色模式、相机浸入介质或开启调试时，这条新增雾路径停用。

## 为什么手里的东西会吃到墙上的阴影

[延迟着色](../shaders/deferred.fsh)可能读到物品的颜色，却拿到物品后面墙壁的法线。若第一人称不透明物体绘制后的深度比之前更近，就保留新颜色和透明度，不再照第二次光，也不给反射提供错误的水下目标。测试中，同一物品的红色分量之前在 0.308 和 0.157 之间变化，现在两次都保持输入值 0.276。这个判断只能识别深度变化，无法识别物品类型，也不保证透明物品的排序。

## Why two worlds can share skylight

In vanilla 1.21.11 the End and Overworld can both have skylight and no ceiling. A separate camera-biome category signals the End even with water features off. Without skylight or in an End biome, deferred shading preserves the native lightmap and skips the extra directional lighting. The same gate suppresses the Overworld sky treatment. A modded world that reuses End biomes can also match this rule.

For distance `d` in blocks the new fog uses `T = exp(-density × max(d - start, 0) × scale × vision)`. Defaults keep the first 24 blocks clear. The ceiling scale is 1.4 and the open scale is 0.65. With normal vision at 100 blocks, these transmit about 53% and 74% respectively. Native fog color fills the rest. This path ignores Overworld weather and altitude. Fog off, legacy color, immersion and debug views bypass the new path.

## Foreground depth

Opaque first-person geometry can change color and depth while leaving the world normal behind it. When matching depth images show a nearer surface after the hand draw, deferred shading keeps its input RGBA and leaves the auxiliary captures invalid. This is a depth heuristic, so any closer replacement can match. Without a matching pre-hand image, normal world lighting continues and the snapshot is withheld. Translucent hand ordering still needs in-game observation.

## 检查记录 · Evidence

| 记录 / Report | 检查范围 / Scope |
|---|---|
| [维度与光照 / Dimensions](validation/DIMENSION_FOG.json) | 20 opaque cases, 18 late-source cases and three day/night comparisons. End day and night match. Overworld samples retain the previous day and night outputs. |
| [场景对照 / Gallery](validation/DIMENSION_GALLERY.json) | Two 512 × 288 pairs and hashes for the four images above. |
| [前景 / Foreground](validation/FOREGROUND.json) | Nine draws with 144 foreground pixels and 288 other pixels. 88 foreground values changed. All other pixels matched. Includes separate bad-depth controls. |
| [场景快照 / Snapshot](validation/SCENE_SNAPSHOT.json) | 224 helper samples and 105 deferred pixels. GCC and MSVC runs agreed on the measurements. |
| [Iris 程序 / Programs](validation/SCENE_COVERAGE_IRIS.json) | 38 graphics and four compute programs per revision. Representative vertex layouts and two compute readback frames. |

独立 GLSL 编译覆盖 1,596 组配置。本机 Iris 还解析了 812 组片元配置和 906 组设置。这一版历史对照核验了三个文件的精确变更。后续[天气与阴影](WORLD_LIGHT.md)还增加了阴影函数的核验。上表的显卡测试和编译检查使用实际候选版本。

Historical source comparisons use [a checked reference](../tools/validate_scene_history.py) for the reviewed changes. This revision covered three files, with shadow filtering added in [the next revision](WORLD_LIGHT.md). Live compilation and GPU tests use the actual candidate. Reproduce from the repository root with the installed Iris dependencies and fresh report paths.

```powershell
python tools/validate.py --historical
python tools/validate_gpu_foreground.py --report docs/validation/local-foreground.json
python tools/validate_gpu_dimension_fog.py --reference 2a261677b516ceffe97ad598e075ecbe7fe7dcd8 --report docs/validation/local-fog.json
python tools/render_dimension_fog.py --reference 2a261677b516ceffe97ad598e075ecbe7fe7dcd8 --output ../local-gallery
python tools/validate_iris_water_patch.py --scene-coverage --iris-jar $IrisJar --report docs/validation/local-scene.json
python tools/validate_iris_water.py --iris-jar $IrisJar --slf4j-jar $Slf4jJar
python tools/export_water_studies.py ../local-studies.html
```

**游戏内仍待确认**　携带不透明物品走过明暗边界，切换到透明物品，对比穿门前后的雾和末地昼夜，再检查夜视、失明、模组群系和帧耗。以上测试直接提供群系和深度输入，不能确认游戏实际绑定与混合顺序。

**Still unverified in Minecraft**　Walk an opaque item across a shadow boundary, switch to a translucent item, cross portals and check End lighting over a day. Confirm actual biome bindings, blend order, vision effects, modded biomes and frame time.
