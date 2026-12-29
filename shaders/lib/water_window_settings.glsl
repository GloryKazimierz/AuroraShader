#ifndef AURORA_WATER_WINDOW_SETTINGS_INCLUDED
#define AURORA_WATER_WINDOW_SETTINGS_INCLUDED
#include "/lib/water_underwater_settings.glsl"
#ifdef AURORA_WATER_UNDERWATER_ACTIVE
#include "/lib/water_screen_reflection_settings.glsl"
#include "/lib/atmosphere_settings.glsl"
#if WATER_SCREEN_REFLECTIONS == 1 && SKY_STYLE == 1 && WATER_DIAGNOSTIC == 0
#define AURORA_WATER_WINDOW_ACTIVE
// Reserved R16F code. Geometry always has a nonnegative direct-light fraction.
// -1 is unknown. Only an observed sky background may produce -2.
const float WATER_CLEAR_SKY = -2.0;
#endif
#endif
#endif
