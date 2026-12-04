#version 330 compatibility
// Fixed Iris shadow-map configuration, intentionally not user options.
const int shadowMapResolution = 2048;
const float shadowDistance = 64.0;
const bool shadowHardwareFiltering = false;

#include "/lib/water_lake_settings.glsl"
#include "/lib/foliage.glsl"
#include "/lib/water_caustics_settings.glsl"
in vec2 mc_Entity;
in vec4 at_midBlock;
uniform mat4 shadowModelView;
uniform mat4 shadowModelViewInverse;

#ifdef AURORA_WATER_CAUSTICS_ACTIVE
#include "/lib/water_material.glsl"
out vec3 causticPlayerPosition;
out vec3 causticNormalWorld;
flat out int causticWaterMaterial;
#endif
#ifdef AURORA_WATER_LAKE_ACTIVE
#include "/lib/water_material.glsl"
#include "/lib/camera_anchor.glsl"
out vec4 lakeCornerWeights;
out float lakeImpreciseCorner;
out vec3 lakePlayerPosition;
#endif
out vec2 texcoord;
out vec4 glcolor;
void main() {
    // In the shadow pass Iris binds the LIGHT model-view/projection matrices.
    // ftransform transforms model vertices directly to light clip space.
    // No distortion: deferred uses exactly the matching shadow matrices.
    gl_Position = ftransform();
    // Match terrain displacement; caster alpha/UV and shadow-map configuration stay unchanged.
    gl_Position = foliageWindClip(gl_Position, gl_ModelViewMatrix * gl_Vertex,
        shadowModelViewInverse, shadowModelView, gl_ProjectionMatrix, mc_Entity, at_midBlock);
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
    causticPlayerPosition = (shadowModelViewInverse * gl_ModelViewMatrix * gl_Vertex).xyz;
    causticNormalWorld = transpose(mat3(shadowModelView)) * gl_NormalMatrix * gl_Normal;
    causticWaterMaterial = waterMaterialClass(mc_Entity) != 0 ? 1 : 0;
#endif
#ifdef AURORA_WATER_LAKE_ACTIVE
    lakePlayerPosition = (shadowModelViewInverse * gl_ModelViewMatrix * gl_Vertex).xyz;
    vec2 corner = abs(at_midBlock.xz);
    bool ordinary = waterMaterialClass(mc_Entity) == 1 && gl_Normal.y > 0.999;
    bool upper = at_midBlock.y <= -3.0 && at_midBlock.y >= -32.0;
    bool whole = all(greaterThanEqual(corner, vec2(31.0))) && all(lessThanEqual(corner, vec2(32.0)));
    // A nonzero lane names one actual corner of THIS input triangle.
    lakeCornerWeights = vec4(0.0);
    // A midpoint byte of 31 is insufficient to distinguish a millimetre cut.
    // Recover actual near-camera horizontal coordinates before testing the corner.
    vec2 worldXZ = lakePlayerPosition.xz + cameraPositionFract.xz;
    vec2 error = abs(worldXZ - round(worldXZ));
    lakeImpreciseCorner = all(lessThanEqual(error, vec2(0.00003))) ? 0.0 : 1.0;
    if (ordinary && upper && whole) {
        int cornerID = (at_midBlock.x < 0.0 ? 1 : 0) + (at_midBlock.z < 0.0 ? 2 : 0);
        lakeCornerWeights[cornerID] = 1.0;
    }
#endif
    texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;
    glcolor = gl_Color;
}
