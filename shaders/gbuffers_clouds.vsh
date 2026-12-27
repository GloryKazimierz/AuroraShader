#version 330 compatibility
// Category entry point; shared implementation preserves the Base-330 baseline.
#include "/lib/water_optics_settings.glsl"
#ifdef AURORA_NATIVE_CLOUD_QUADS
#define AURORA_CLOUD_QUAD_VERTEX
out vec2 cloudQuadUV;
#ifdef AURORA_NATIVE_CLOUD_CELLS
out vec3 cloudActualView;
#endif
#endif
#include "/lib/geometry/textured_vertex.glsl"
