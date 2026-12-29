#ifndef AURORA_WATER_FOAM_SETTINGS_INCLUDED
#define AURORA_WATER_FOAM_SETTINGS_INCLUDED
#include "/lib/water_optics_settings.glsl"
#define WATER_FOAM 0 // [0 1 2] Off, local evidence, persistent high quality.
#define WATER_IMPACT_FOAM 0 // [0 1] Visible falling-sheet contact on receiving water.
#define WATER_IMPACT_RIPPLES 0 // [0 1] Travelling optical ripples at a verified falling-water contact.
#define WATER_BIOLUMINESCENCE 0 // [0 1] Night emission from disturbed open water.
#ifdef AURORA_WATER_OPTICS_ACTIVE
#if WATER_FOAM > 0
#define AURORA_WATER_FOAM_ACTIVE
#if WATER_FOAM == 2
#define AURORA_WATER_FOAM_HISTORY
#endif
#endif
#if WATER_OPTICS == 1 && WATER_STYLE == 1
#if WATER_IMPACT_RIPPLES == 1 && WATER_DIAGNOSTIC == 0
#define AURORA_WATER_IMPACT_RIPPLES_ACTIVE
#define AURORA_WATER_IMPACT_ACTIVE
#else
#if WATER_IMPACT_FOAM == 1 && WATER_FOAM > 0
#if WATER_DIAGNOSTIC == 0 || WATER_DIAGNOSTIC == 3
#define AURORA_WATER_IMPACT_ACTIVE
#endif
#endif
#endif
#if defined(AURORA_WATER_IMPACT_ACTIVE) && WATER_DIAGNOSTIC == 0
#include "/lib/water_temporal_settings.glsl"
#include "/lib/water_wave_settings.glsl"
#if defined(AURORA_WATER_TEMPORAL_ACTIVE) && WATER_WAVE_SPEED != 0
#define AURORA_WATER_IMPACT_TEMPORAL_ACTIVE
#endif
#endif
#endif
#endif
#endif
