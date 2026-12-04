# What makes the reflected bank bend?

Stand at a pool fed by a visible waterfall. Find a vertical line in the reflection of a nearby bank, then look at the water just outside the white foam. As each wave passes, the line moves sideways. Looking down into a shallow pool makes the submerged bed the better reference. At a low sun or moon angle, watch the narrow glint move through the same strip.

**Settings.** Choose **Water / Aurora Coast** for the effect. The other seven presets switch it off. To select it manually, open **Water Surface and Reflections → Wave Motion and Foam → Waterfall Impact Ripples** with Water Optics, the styled water surface and the linear HDR scene enabled. The switch works with Water Foam off. **Waterfall Impact Foam** is a separate manual control. Refraction, screen reflections and sun/moon glints each follow their existing settings.

![Same-camera native driver comparisons of the shallow bed, bank, sunlight, moonlight and dark pool](validation/WATER_RIPPLES_OPTICS.png)

## From the waterfall to a reflected texel

1. The water geometry pass records the visible falling face and ordinary receiving pool. During shading, the existing world-space contact test checks both sides of the join, the rim and the current front depth. A waterfall hidden behind glass, a separated sheet or a pool too far away to resolve can lose contact evidence. Its local ripple then fades or disappears.
2. One block represents one metre. A wave with a 25 cm wavelength travels away from the landing line at 0.625 m/s at normal wave speed. The height model peaks at about 1.8 mm. A smooth envelope fades the disturbance in and out. Differentiating **both** the sine and its envelope gives the slope near the edges. The combined slope is limited to 0.045. Under-resolved waves fade with their screen footprint.
3. The surface slope rotates the captured normal. The same normal feeds the reflection ray, Fresnel weight, refracted rays and solar/lunar highlight. The screen-space ray can sample a different texel of a visible bank. Offscreen objects still rely on the existing reflection fallback. The optional aurora filter carries its angular sampling footprint onto the perturbed reflected direction, keeping slender ribbons continuous through a zero crossing.
4. The optical band reaches 46 cm from the line. The separate aerated foam fades by 36 cm and drifts at about 0.30 m/s. Between them lies a strip of clear water where a bank can bend without a white overlay. Camera depth, the visible silhouette and shadow geometry continue to come from the mesh. A dark receiving surface can reflect a bright bank.

## What the driver measured

The integrated shader passed 606 standalone water-optics links and 420 preset links, plus the pack and historical checks. The installed Iris 1.10.5 for Minecraft 1.21.11 transformed 100 candidate configurations. The Intel driver linked the resulting graphics programs and ran the spectral compute sequence. All 69 previous configurations were reproduced byte for byte when the new preset effect was off. [Iris program checks](validation/WATER_RIPPLES_IRIS.json) · [Preset changes](validation/WATER_RIPPLES_MENU.json)

On Intel Iris Xe at 1280 × 720, enabling ripples added a median **0.70 ms** to the water composite in the plain-pool scene and **1.44 ms** with a visible fall. Local foam, screen reflections and celestial glints were enabled in both halves of this timing comparison. The plain pool had zero changed HDR pixels. These paired timings cover one draw, with both programs and all inputs already resident. [Paired GPU timings](validation/WATER_RIPPLES_TIMING.json)

One camera sees the bank through the reflection at a 25° downward pitch. A sample in the centre hit row 117 without ripples and rows 115 and 120 half a wave period apart with ripples. In the clear outer band, 599 of 844 paired accepted rays changed texel. The same test checked 28,160 non-receiving pixels for changes and found none. A bright ore seam and dark rock remained distinguishable in the reflection. [Bank contrast and coverage](validation/WATER_RIPPLES_BANK_CONTRAST.json)

With SSR and highlights off, 461 of 2,395 paired accepted refraction samples moved to a different texel in a 20 cm deep checker bed. The production sun and full-moon highlight changed at 1,348 and 1,184 water pixels, respectively. The new-moon case added no highlight. A 12.5 cm thick foreground barrier hid the lip and stopped the optical disturbance, while ordinary water rays still hit the visible bank or barrier. [GPU scene measurements](validation/WATER_RIPPLES_OPTICS.json) · [Occlusion controls](validation/WATER_RIPPLES_OCCLUSION.json)

A separate angular test rotated the reflected ray by just 0.00001 radians at two night-sky bearings. Switching abruptly to one sky sample produced a peak linear RGB jump of 0.0063–0.0082. Preserving the sample footprint reduced it to about 0.0000013. This checks continuity across a zero slope. It does not measure the complete history of a moving camera. [Angular comparison](validation/WATER_RIPPLES_RIBBON.png) · [Pixel readings](validation/WATER_RIPPLES_RIBBON.json)

**Temporal filtering.** At a 60 Hz sample rate, the optional water history reduced the amplitude of low-contrast reflected ripples to 74–82% and delayed them by 24–27 ms. Medium-contrast details retained 80–95% with a 2–3 ms delay. Temporal filtering starts off. The figures come from 24 phases of the real reflection pass followed by 82 draws of the real history pass at a fixed camera; the look of a moving player is unmeasured. [Frame sequence measurements](validation/WATER_RIPPLES_TEMPORAL.json)

These are native OpenGL fixtures on the installed Intel driver. Minecraft gameplay, resource-pack geometry and full-frame performance still require an in-game capture.

## Reproduce the comparison

Keep the camera still and toggle only Waterfall Impact Ripples with the same wave phase. Compare the bank at a shallow angle, a textured bed through clear water, and low sun or moon highlights. A plain pool without a falling face is a control scene. Turn water temporal filtering on as a separate comparison if thin, bright details trail during motion.

To reproduce the native scenes and timings, choose fresh output names in an existing directory on D:.

```powershell
python -B tools/validate_gpu_impact_bank_rays.py --wide --only snell contact glass pool dark-bank clarity near-occluder --report D:/MinecraftShaders/artifacts/local-ripples.json --plate D:/MinecraftShaders/artifacts/local-ripples.png
python -B tools/benchmark_waterfall_impact.py --effect ripples --report D:/MinecraftShaders/artifacts/local-ripple-cost.json
```

[落点波纹中文版](WATER_IMPACT_RIPPLES.zh-CN.md) · [How visible contacts are verified](WATER_IMPACT_FOAM.md)
