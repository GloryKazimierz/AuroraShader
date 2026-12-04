#ifndef AURORA_WATER_OPTICS_SETTINGS_INCLUDED
#define AURORA_WATER_OPTICS_SETTINGS_INCLUDED
#include "/lib/water_settings.glsl"
#include "/lib/pipeline_settings.glsl"
#include "/lib/water_diagnostic_settings.glsl"
#ifndef DEBUG_VIEW
#include "/lib/lighting_settings.glsl"
#endif
#define WATER_OPTICS 0 // [0 1]
#define WATER_TRACE_TILES 1 // [0 1]
#define WATER_FLOW 0 // [0 1]
#define WATER_AURORA_REFLECTION 0 // [0 1] Reflect the night sky ribbons in open water.
#define WATER_AURORA_FILTER 0 // [0 1] Integrate reflected ribbons over a verified angular footprint.
#define WATER_BODY 0 // [0 1 2 3 4] Freshwater, glacial, woodland, sea or camera biome.
#define WATER_CLARITY 1.0 // [0.5 1.0 2.0]
// Iris defines the feature macro only on drivers with independent blending.
#ifdef IRIS_FEATURE_PER_BUFFER_BLENDING
#if WATER_OPTICS == 1 || defined(AURORA_WATER_DIAGNOSTIC_ACTIVE)
#if WATER_STYLE == 1 || defined(AURORA_WATER_DIAGNOSTIC_ACTIVE)
#if SCENE_COLOR_MODE == 1
#if DEBUG_VIEW == 0
#define AURORA_WATER_OPTICS_ACTIVE
#endif
#endif
#endif
#endif
#endif
#endif
