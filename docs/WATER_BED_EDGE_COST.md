# 哪一步让折射变慢 · Cost of the stepped edge

[返回画面对照 · Motion and images](WATER_BED_MOTION.md) · [原始数据 · Draw timings](validation/WATER_BED_EDGE_COST.json) · [复现工具 · Benchmark](../tools/benchmark_water_bed_edges.py)

## 可以怎样选 · In play

想看波纹滑过石阶，选「水面 / 月映湾」。如果想保留月映湾的波浪、天空和倒影，减少台阶折射的开销，只把「水面折射」改为「可信水平水池」。水底有落差时，这个模式更常回到直视颜色。本次测量没有改动光影文件、默认档和玩家设置。

Use **Water / Moonlit Inlet** for refraction across stepped surfaces. **Validated Planar** keeps waves and reflections but falls back to straight transmission more often at ledges. The timed controls below exist only in the benchmark. They are separate from the planar menu option.

## 逐项测量 · Paired draws

在 Intel Iris Xe 上，四个 320 × 192 的合成场景均使用同一版 `composite1`。每次固定同一组输入纹理，将完整模式与一个对照版本交替绘制。在内存中分别去掉一项功能，其他设置保持不变。

- **仅居中**保留中心 3×3 检查和原有的遮挡拒绝条件。中心不满足条件就放弃折射，不尝试向内移动检查范围。
- **无渐变**保留补充检查，去掉按两个方向的覆盖程度调整折射权重的步骤。距离、步数和屏幕边界的衰减仍然生效。

Each row compares the full shader in `8b6e075` to one temporary control. **Centred** removes only the second fit. **No fade** removes only the local support multiplier. The latter still honours the original distance, traversal and screen limits. Both consume exactly the same recorded inputs as their paired full draw.

| 场景 · Scene | 对照 · Control | 完整 · Full (ms) | 对照 · Test (ms) | 耗时变化 · Δ time | 改变的 HDR 像素 |
| --- | --- | ---: | ---: | ---: | ---: |
| 平底 · Flat | 仅居中 · Centred | 0.856 | 0.564 | -34.0% | 0 |
| 平底 · Flat | 无渐变 · No fade | 0.811 | 0.799 | -1.5% | 0 |
| 石壁 · Wall | 仅居中 · Centred | 0.928 | 0.606 | -34.8% | 441 |
| 石壁 · Wall | 无渐变 · No fade | 0.892 | 0.879 | -1.5% | 1,357 |
| 反向 · Reverse | 仅居中 · Centred | 1.395 | 0.898 | -35.6% | 375 |
| 反向 · Reverse | 无渐变 · No fade | 1.388 | 1.380 | -0.6% | 1,139 |
| 俯视 · Steep | 仅居中 · Centred | 0.921 | 0.593 | -35.7% | 495 |
| 俯视 · Steep | 无渐变 · No fade | 1.377 | 1.273 | -7.5% | 1,451 |

每一对单独计时，不能拿不同行的绝对时间相减。对照与完整版本各有 64 次 GPU 查询，先按 A B B A 排列，再互换两者位置。记录中位数，并检查两次换序的读回值是否与普通绘制逐字节一致。统计改变的像素时使用半精度线性 HDR，透明度必须保持不变。

Each pair uses 64 GPU queries per variant, alternating A B B A and reversing the roles. Readbacks must match the untimed renders in both orders. Percentages compare paired medians within one row. GPU clock and scheduling can move absolute timings between rows. The first scene is a flat 1.8 m pool at 42°. The other three use a stepped bed, wave slope 0.07 and either a visible wall at 42°, the nearer shelf at 42°, or a steeper 62° view.

## 怎样解读 · Interpretation

仅保留居中检查时，四组中位耗时分别降低 34.0% 至 35.7%。去掉渐变只降低了 0.6% 至 7.5%。平底水池中，两个对照都没有改变画面，但只保留居中检查仍明显缩短了时间。不能把这部分时间全部归因于实际执行第二次检查的像素数。编译器生成的程序、寄存器占用或分支执行方式都可能影响整体开销。这里没有驱动级计数器证据，无法区分这些原因。

石阶上的补充检查能挽回有效折射。取消它会改变部分像素，取消渐变还会影响更多像素。因此开发版保留两项功能。[逐帧实验](water-bed-motion.html)可以观察石阶从一行像素移动到下一行时的差异。

Centred-only draws took 34.0–35.7% less time. Removing the fade saved 0.6–7.5%. Both controls preserve the flat image, yet removing the retry path reduces time there too. This experiment measures whole-program cost. It cannot identify register spills, lane divergence or the number of executed retries. A compiler change can affect even pixels that never need another fit. On stepped beds both controls change the image, so neither replaces the production path. This is an isolated OpenGL test. Frame rates in Minecraft, mod interactions and other GPUs remain unmeasured.

```powershell
python -B tools/benchmark_water_bed_edges.py --output D:/MinecraftShaders/edge-cost.json
```

也可在 x64 MSVC 环境中使用下方命令。Choose a new filename for every run. The Windows runner accepts the directory containing the MinGW GL headers.

```powershell
python -B tools/run_water_cache_msvc.py C:/msys64/ucrt64/include bed-cost --output D:/MinecraftShaders/edge-cost-msvc.json
```

[后续优化与五组对照 · Follow-up optimization and five paired scenes](WATER_BED_FAST.md)
