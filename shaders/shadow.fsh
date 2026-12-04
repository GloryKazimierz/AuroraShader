#version 330 compatibility
#include "/lib/water_caustics_capture.glsl"
#include "/lib/water_lake_settings.glsl"
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
/*
const int shadowcolor0Format = RGBA16;
*/
const bool shadowcolor0Clear = true;
const vec4 shadowcolor0ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
#ifdef AURORA_WATER_LAKE_ACTIVE
/* RENDERTARGETS: 0,1 */
#else
/* RENDERTARGETS: 0 */
#endif
layout(location = 0) out vec4 causticRecord;
in vec3 causticPlayerPosition;
in vec3 causticNormalWorld;
flat in int causticWaterMaterial;
#endif
#ifdef AURORA_WATER_LAKE_ACTIVE
in vec4 lakeCornerWeights;
in float lakeImpreciseCorner;
in vec3 lakePlayerPosition;
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
/*
const int shadowcolor1Format = R32F;
*/
const bool shadowcolor1Clear = true;
const vec4 shadowcolor1ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
layout(location = 1) out float lakeSurfaceDepth;
#else
/*
const int shadowcolor0Format = R32F;
*/
const bool shadowcolor0Clear = true;
const vec4 shadowcolor0ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
/* RENDERTARGETS: 0 */
layout(location = 0) out float lakeSurfaceDepth;
#endif
#endif
uniform sampler2D gtexture;
in vec2 texcoord;
in vec4 glcolor;
void main() {
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
    // Continuous world derivatives precede texture-alpha discard and all gates.
    vec2 dx = dFdx(causticPlayerPosition.xz);
    vec2 dy = dFdy(causticPlayerPosition.xz);
#endif
#ifdef AURORA_WATER_LAKE_ACTIVE
    // Use actual mesh slopes: a smoothed normal alone cannot identify a flat face.
    vec3 lakeFace = cross(dFdx(lakePlayerPosition), dFdy(lakePlayerPosition));
    float vertical = abs(lakeFace.y);
    bool lakeValid = abs(dot(lakeCornerWeights, vec4(1.0)) - 1.0) < 0.00001 &&
        vertical > 1e-8 && max(abs(lakeFace.x), abs(lakeFace.z)) < vertical * 0.0005;
    uint missingCorner = 4u; // A water sample exactly on an edge cannot certify a triangle.
    int activeCorners = 0;
    for (int lane = 0; lane < 4; ++lane) {
        if (lakeCornerWeights[lane] > 0.0001) ++activeCorners;
        else missingCorner = uint(lane);
    }
    if (activeCorners != 3) missingCorner = 4u;
    // Every contributing verified corner has barycentric weight > 1e-4.
    // Any one imprecise corner therefore clears this triangle's certificate.
    uint exactGrid = activeCorners == 3 && lakeImpreciseCorner < 0.00001 ? 0x08000000u : 0u;
#endif
    // Binary cutout only; leaves can cast holes, never translucent/color shadows.
    if (texture(gtexture, texcoord).a * glcolor.a < 0.1) discard;
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
    causticRecord = waterCausticSurface(causticPlayerPosition, causticNormalWorld,
        dx, dy, causticWaterMaterial, gl_FragCoord.z);
#endif
#ifdef AURORA_WATER_LAKE_ACTIVE
    // D24 and the triangle ID fit exactly inside the bits of a normal finite R32F.
    uint depthBits = uint(round(clamp(gl_FragCoord.z, 0.0, 1.0) * 16777215.0));
    lakeSurfaceDepth = lakeValid ? uintBitsToFloat(0x20000000u | exactGrid | (depthBits << 3u) | missingCorner) : 0.0;
#endif
    // Rasterization also writes the matching light depth.
}
