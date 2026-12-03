# 从三个角度看频谱浪花 · Spectral surf from three angles

![三个视角和三个时刻的同池对照](validation/WATER_SPECTRAL_GALLERY.png)

从左到右是六组解析波（W2）、首版双尺度频谱法线（M6）、加入水平压缩泡沫与坡度能量高光的频谱水面（M6B）。每组三行在第 2、17、48 秒取样。70° 俯视时可以追踪浪花相对棋盘水底的位置。35° 斜视时，方块倒影附近的太阳亮带在波峰间移动。10° 贴水视角中，变化集中在窄窄的水面上。三列共用太阳方向、相机、池岸和输入光照。

每格分辨率为 256 × 144。比较中、右两列，九组画面中各有 1,129–5,758 个水面像素的显示 RGB 相差超过 10⁻⁶。量化为 8 位 PNG 后，每组仍有 463–3,131 个像素至少一个通道不同。非水区域和合成阶段的透明度逐像素相同。图像来自实际波谱计算、水面片元采集、合成与最终显示程序。池体和输入光照为受控测试场景，折射关闭。[原始画廊记录](validation/WATER_SPECTRAL_GALLERY.json)

水面材质坐标还有独立的数值检查。显卡计算回到原表面位置的最大残差约为 3.81 × 10⁻⁶ 米，局部面积比的最大误差约为 1.60 × 10⁻⁷。这个面积比决定浪尖是否挤压起泡。[计算与采样证据](validation/WATER_SPECTRAL_FOAM_GPU.json)

**泡沫性能实验。** 提前结束坐标求解，在 24 组小画面、125,322 个像素上给出了逐字节相同的结果。在 1280 × 720 海岸画面中，候选实现改变了 10 个像素的 RGB，最大通道差为 0.000244140625，透明度一致。计时程序在第一对图像核对时停止，保留的是原版本的一批 25 个样本，尚无成对速度结论。发布版本采用原求解方式。[原始失败记录](validation/WATER_FOAM_NEWTON_EXPERIMENT.json)

## Reading and reproducing the gallery

Read across a row to compare the six-wave model, the original spectral normals, and the spectral foam and roughness update. Read down each set of three rows to follow the same pool at 2, 17 and 48 seconds. The overhead view reveals patches of foam against the checkered bed, the oblique view shows the sun highlight and reflected blocks, and the grazing view compresses the visible water into a narrow band. Independent checks matched all 27 panel interiors to the original RGB frames.

The archived capture uses shader revision `cab4f4b15637dbc6cbaab2c482c3098025f03e59`. Its middle column uses the optical composite from revision `5ab6f4c085e6c2e8a50d2a542a5067d8640020ef` with the same captured spectral normals. The hardware was Intel Iris Xe, with OpenGL 4.3 compute and OpenGL 3.3 graphics. The report identifies the source digest, all 151 historical shader files, the harness and the gallery script.

To reproduce the archived frames on Windows, create two fresh worktrees on D: from the release repository. Copy `tools/render_water_fft_gallery.py` from the release to the `tools` folder in the `cab4f4b` worktree. From that worktree run the following command with the absolute path of the older worktree's `shaders` folder. The output directory must be new. Each render writes the 27 PNGs, the contact sheet and one report.

```powershell
python -B tools/render_water_fft_gallery.py --expected-digest 3c4b53fd69f0d12669bf474890a8c0fd834528f4930590b20741c595b69274b5 --baseline "D:\MinecraftShaders\Aurora-M6-reference\shaders" --output docs/validation/REPLAY_surf_gallery
```
