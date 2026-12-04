# What makes the reflected bank bend?

Stand at a pool fed by a visible waterfall. Find a vertical line in the reflection of a nearby bank, then look at the water just outside the white foam. As each wave passes, the line moves sideways. Looking down into a shallow pool makes the submerged bed the better reference. At a low sun or moon angle, watch the narrow glint move through the same strip.

**Settings.** Choose **Water / Aurora Coast** for the effect. The other seven presets switch it off. To select it manually, open **Water Surface and Reflections → Wave Motion and Foam → Waterfall Impact Ripples** with Water Optics, the styled water surface and the linear HDR scene enabled. The switch works with Water Foam off. **Waterfall Impact Foam** is a separate manual control. Refraction, screen reflections and sun/moon glints each follow their existing settings.

![The same waterfall with straight and curved crests at two instants](validation/WATER_RIPPLES_CURVED_VIEWS.png)

## From the waterfall to a reflected texel

1. The water geometry pass records the visible falling face and ordinary receiving pool. During shading, the existing world-space contact test checks both sides of the join, the rim and the current front depth. A waterfall hidden behind glass, a separated sheet or a pool too far away to resolve can lose contact evidence. Its local ripple then fades or disappears.
2. One block represents one metre. A wave with a 25 cm wavelength travels away from the landing line at 0.625 m/s at normal wave speed. The height model peaks at about 1.8 mm. A smooth envelope fades the disturbance in and out. Differentiating **both** the sine and its envelope gives the slope near the edges. The combined slope is limited to 0.045. Under-resolved waves fade with their screen footprint.
3. The surface slope rotates the captured normal. The same normal feeds the reflection ray, Fresnel weight, refracted rays and solar/lunar highlight. The screen-space ray can sample a different texel of a visible bank. Offscreen objects still rely on the existing reflection fallback. The optional aurora filter carries its angular sampling footprint onto the perturbed reflected direction, keeping slender ribbons continuous through a zero crossing.
4. The optical band reaches 46 cm from the line. The separate aerated foam fades by 36 cm and drifts at about 0.30 m/s. Between them lies a strip of clear water where a bank can bend without a white overlay. Camera depth, the visible silhouette and shadow geometry continue to come from the mesh. A dark receiving surface can reflect a bright bank.

## Curved crests and moving reflections

A flat, uniformly fed waterfall produced straight, evenly spaced lines across the pool. The current model also varies the arrival phase along the landing line. Two small, world-anchored variations bend each crest without changing its average propagation speed. Differentiating the height in both horizontal directions makes the reflected bank and the highlight follow the bend. The two variations repeat with the 128-block spatial anchor and the 4-second local clock. The phase change only applies inside the existing, visible landing band.

Across 1.65 m of the test waterfall, the crest moved 7.4 cm between its most advanced and least advanced points. That is a **horizontal** variation in the crest line. The vertical height amplitude is still about 1.8 mm. In 100 ms the crest moved outward 6.20 cm on average. All 1,701 sampled rays stayed above the 60% hit-confidence threshold when the fixed camera turned by one degree. Some resampling remained at individual bright edges. [Crest positions](validation/WATER_RIPPLES_CRESTS.png) · [Same-camera comparison](validation/WATER_RIPPLES_CURVED_VIEWS.png) · [Rotation measurements](validation/WATER_RIPPLES_ROTATION.json)

When water temporal filtering is on, a confirmed moving wave crest uses this frame's color. The pass marks the previous color history invalid for that pixel. When the waterfall is covered on the next frame, the old reflection cannot return. The marker follows the entire active wave band, including the instants when its slope crosses zero. A frozen wave and ordinary water retain their usual temporal filtering. The signal reuses the alternate side of the existing full-resolution R16F attachment 9. It adds one 2-byte write per pixel and one 2-byte read per eligible water pixel while the combined option is active. [Iris buffer flips](https://shaders.properties/current/reference/shadersproperties/rendering/#flip) · [Iris render-target allocation](https://github.com/IrisShaders/Iris/blob/1.21.11/common/src/main/java/net/irisshaders/iris/targets/RenderTarget.java#L41-L46)

A 35-frame check started with a populated stationary history. Of 3,084 marked sample points in the active landing band, 3,041 had sufficient signal for the phase measurement. Across the four contrast and distance groups, enabling temporal filtering preserved the full ripple signal and added **0 ms** of measured phase lag. The first frame after blocking the contact matched the current optical color and restored valid stationary history. All 8,243 distant control points continued to smooth noise. Both passes preserved the test's two non-unit scene alpha values. [35-frame feedback](validation/WATER_RIPPLES_CURVED_HISTORY.json) · [Fractional alpha](validation/WATER_RIPPLES_HISTORY_ALPHA.json)

The current build passed 612 water-optics configurations, 420 preset links and the historical pack checks. Installed Iris 1.10.5 transformed 120 configurations. Of the 100 shared with the straight-wave build, 87 yielded identical programs and 13 changed only the expected fragment stage. The other 20 checks covered the actual attachment mapping with foam and temporal filtering on, off and frozen. In an independent optical test the curved version changed the sampled bed texel for 657 of 2,395 paired refraction hits. The railing, glass and ordinary-pool controls showed zero false activations. [Iris attachment routing](validation/WATER_RIPPLES_CURVED_IRIS.json) · [Menu verification](validation/WATER_RIPPLES_CURVED_MENU.json) · [Native optical scenes](validation/WATER_RIPPLES_CURVED_OPTICS.json)

On Intel Iris Xe at 720p, the default temporal-off water composite cost a median **0.67 ms extra** in a plain pool and **1.55 ms extra** with the waterfall filling much of the screen. The waterfall scene changed 110,642 water pixels. The plain-pool output was identical. Individual GPU timer differences were noisy even in the separate timing run (fall p10–p90 −3.06 to +6.58 ms). Each paired sample measures one water-composite draw. [64 paired samples per scene](validation/WATER_RIPPLES_CURVED_TIMING.json)

The history guard has a separate 320 × 192 measurement. The optical pass's paired median changed by +0.014 ms, well inside its sampling spread (p10–p90 −0.510 to +0.390 ms). The temporal pass saved 0.072 ms in this crop (p10–p90 savings 0.042–0.110 ms), where 7,219 moving pixels could skip the usual history processing. The preserved optical color and alpha were identical across the complete frame. [Isolated two-pass timings](validation/WATER_RIPPLES_HISTORY_COST.json)

## Straight-wave reference measurements

![Straight-wave reference for the shallow bed, bank, sunlight, moonlight and dark pool](validation/WATER_RIPPLES_OPTICS.png)

The straight-wave build at `ebdd1e0` passed 606 standalone water-optics links and 420 preset links, plus the pack and historical checks. The installed Iris 1.10.5 for Minecraft 1.21.11 transformed 100 candidate configurations. The Intel driver linked the resulting graphics programs and ran the spectral compute sequence. All 69 previous configurations were reproduced byte for byte when the new preset effect was off. [Iris program checks](validation/WATER_RIPPLES_IRIS.json) · [Preset changes](validation/WATER_RIPPLES_MENU.json)

On Intel Iris Xe at 1280 × 720, enabling ripples added a median **0.70 ms** to the water composite in the plain-pool scene and **1.44 ms** with a visible fall. Local foam, screen reflections and celestial glints were enabled in both halves of this timing comparison. The plain pool had zero changed HDR pixels. These paired timings cover one draw, with both programs and all inputs already resident. [Paired GPU timings](validation/WATER_RIPPLES_TIMING.json)

One camera sees the bank through the reflection at a 25° downward pitch. A sample in the centre hit row 117 without ripples and rows 115 and 120 half a wave period apart with ripples. In the clear outer band, 599 of 844 paired accepted rays changed texel. The same test checked 28,160 non-receiving pixels for changes and found none. A bright ore seam and dark rock remained distinguishable in the reflection. [Bank contrast and coverage](validation/WATER_RIPPLES_BANK_CONTRAST.json)

With SSR and highlights off, 461 of 2,395 paired accepted refraction samples moved to a different texel in a 20 cm deep checker bed. The production sun and full-moon highlight changed at 1,348 and 1,184 water pixels, respectively. The new-moon case added no highlight. A 12.5 cm thick foreground barrier hid the lip and stopped the optical disturbance, while ordinary water rays still hit the visible bank or barrier. [GPU scene measurements](validation/WATER_RIPPLES_OPTICS.json) · [Occlusion controls](validation/WATER_RIPPLES_OCCLUSION.json)

A separate angular test rotated the reflected ray by just 0.00001 radians at two night-sky bearings. Switching abruptly to one sky sample produced a peak linear RGB jump of 0.0063–0.0082. Preserving the sample footprint reduced it to about 0.0000013. The fixed camera isolates continuity across a zero slope. [Angular comparison](validation/WATER_RIPPLES_RIBBON.png) · [Pixel readings](validation/WATER_RIPPLES_RIBBON.json)

**Earlier temporal response.** Before adding the moving-contact marker, at a 60 Hz sample rate, the optional water history reduced the amplitude of low-contrast reflected ripples to 74–82% and delayed them by 24–27 ms. Medium-contrast details retained 80–95% with a 2–3 ms delay. Temporal filtering starts off. The figures come from 24 phases of the real reflection pass followed by 82 draws of the real history pass at a fixed camera. In-game camera motion remains unmeasured. [Frame sequence measurements](validation/WATER_RIPPLES_TEMPORAL.json)

**Open reflection case.** With the eye 25 cm above a 50 cm deep lake and a 3° downward pitch, the current screen-space reflector can accept an opaque bed texel as a mirror hit. A native driver test reproduced this outside the waterfall. Transmitted bed color and legitimate low-bank reflections need separate treatment.

These are native OpenGL fixtures on the installed Intel driver. Minecraft gameplay, resource-pack geometry and full-frame performance still require an in-game capture.

## Reproduce the comparison

Keep the camera still and toggle only Waterfall Impact Ripples with the same wave phase. Compare the bank at a shallow angle, a textured bed through clear water, and low sun or moon highlights. A plain pool without a falling face is a control scene. Turn water temporal filtering on as a separate comparison if thin, bright details trail during motion.

To reproduce the native scenes and timings, choose fresh output names in an existing directory on D:.

```powershell
python -B tools/validate_gpu_impact_bank_rays.py --wide --only snell contact glass pool dark-bank clarity near-occluder --report D:/MinecraftShaders/artifacts/local-ripples.json --plate D:/MinecraftShaders/artifacts/local-ripples.png
python -B tools/validate_gpu_impact_temporal.py --contact-mask --report D:/MinecraftShaders/artifacts/local-ripple-history.json
python -B tools/benchmark_waterfall_impact.py --effect ripples --report D:/MinecraftShaders/artifacts/local-ripple-cost.json
```

To repeat the two-pass cost comparison, add `--keep-inputs D:/MinecraftShaders/artifacts/local-water-inputs` to the temporal check above. Then run `python -B tools/benchmark_impact_temporal.py --inputs D:/MinecraftShaders/artifacts/local-water-inputs --report D:/MinecraftShaders/artifacts/local-mask-cost.json`.

For the crest plots, pass the `shaders` directory from commit `ebdd1e0` as `--straight` and the current `shaders` directory as `--curved` to `tools/validate_gpu_curved_impact_fronts.py`. The comparison uses two matching camera poses and two times. `tools/validate_gpu_impact_front_rotation.py` compares the same world positions with a one-degree camera rotation. Both tools write their measurements to the requested output on D:.

[落点波纹中文版](WATER_IMPACT_RIPPLES.zh-CN.md) · [How visible contacts are verified](WATER_IMPACT_FOAM.md)
