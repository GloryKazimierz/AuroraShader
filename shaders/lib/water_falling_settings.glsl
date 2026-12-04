#ifndef AURORA_WATER_FALLING_SETTINGS_INCLUDED
#define AURORA_WATER_FALLING_SETTINGS_INCLUDED
#include "/lib/water_optics_settings.glsl"
#include "/lib/water_wave_settings.glsl"
#include "/lib/water_surface_settings.glsl"

#define WATER_FALLING_STREAKS 2 // [0 1 2 3]
#ifdef AURORA_WATER_OPTICS_ACTIVE
#if WATER_FALLING_STREAKS > 0 && WATER_FLOW == 1 && WATER_WAVES == 1 && WATER_SURFACE_DETAIL == 1 && WATER_DIAGNOSTIC == 0
#define AURORA_WATER_FALLING_STREAKS_ACTIVE
#endif
#endif
#endif
