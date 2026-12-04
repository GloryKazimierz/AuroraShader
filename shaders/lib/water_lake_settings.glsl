#ifndef AURORA_WATER_LAKE_SETTINGS_INCLUDED
#define AURORA_WATER_LAKE_SETTINGS_INCLUDED
#include "/lib/water_screen_reflection_settings.glsl"
#if WATER_LAKE_GUARD == 1 && WATER_SCREEN_REFLECTIONS == 1
#include "/lib/water_caustics_settings.glsl"
#if defined(AURORA_WATER_OPTICS_ACTIVE) && defined(SHADOWS_ENABLED)
#define AURORA_WATER_LAKE_ACTIVE
#endif
#endif
#endif
