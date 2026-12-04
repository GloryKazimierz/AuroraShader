#ifndef AURORA_WATER_SCREEN_REFLECTION_SETTINGS_INCLUDED
#define AURORA_WATER_SCREEN_REFLECTION_SETTINGS_INCLUDED
// Visible scene only; a miss retains the existing water/sky result.
#define WATER_SCREEN_REFLECTIONS 1 // [0 1]
#define WATER_LAKE_GUARD 0 // [0 1] Reject reflection rays that enter a measured lake top.
#define WATER_REFLECTION_STEPS 64 // [64 128]
#endif
