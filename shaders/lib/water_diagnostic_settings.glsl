#ifndef AURORA_WATER_DIAGNOSTIC_SETTINGS_INCLUDED
#define AURORA_WATER_DIAGNOSTIC_SETTINGS_INCLUDED
#include "/lib/pipeline_settings.glsl"
#include "/lib/lighting_settings.glsl"
#define WATER_DIAGNOSTIC 0 // [0 1 2 3 4 5 6 7 8] Off, path, SSR, foam, near medium, glint roughness, caustic capture, short/long spectral fields.
#if WATER_DIAGNOSTIC > 0 && DEBUG_VIEW == 0
#define AURORA_WATER_DIAGNOSTIC_REQUESTED
#ifdef IRIS_FEATURE_PER_BUFFER_BLENDING
#if SCENE_COLOR_MODE == 1
#if WATER_DIAGNOSTIC == 1 || WATER_DIAGNOSTIC == 2 || WATER_DIAGNOSTIC == 3 || WATER_DIAGNOSTIC == 5
#define AURORA_WATER_DIAGNOSTIC_ACTIVE
#endif
#endif
#endif
#endif
#endif
