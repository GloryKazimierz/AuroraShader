#ifndef AURORA_WATER_REFRACTION_SETTINGS_INCLUDED
#define AURORA_WATER_REFRACTION_SETTINGS_INCLUDED
// Same-ray transmission is the base setting. Water Ultra selects planar mode.
// 0: same-ray; 1: proven planar only; 2: planar + experimental cached128;
// 3: RGB planar only; 4: flat proof followed by a bounded stepped-bed ray.
// Modes 1 and 3 retain same-ray transmission on unproven tiles.
// The optional 128-step fallback can be expensive on complex geometry.
#define WATER_REFRACTION 0 // [0 1 2 3 4]
#if WATER_REFRACTION == 1
#define WATER_REFRACTION_STEPS 64
#else
#define WATER_REFRACTION_STEPS 128
#endif
#if WATER_REFRACTION == 3
#define WATER_DISPERSION 1
#else
#define WATER_DISPERSION 0
#endif
#endif
