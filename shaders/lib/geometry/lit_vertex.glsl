// Shared Base-330 vertex stage. Geometry writes scene color before final.

// Model-space normal -> view space using the inverse-transpose normal matrix.
out vec3 normalView;
out vec2 lmcoord;
out vec2 texcoord;
out vec4 glcolor;
#if defined(APPLY_WATER_STYLE) || defined(APPLY_FOLIAGE_WIND)
in vec2 mc_Entity;
#endif
#ifdef APPLY_WATER_STYLE
#include "/lib/water_material.glsl"
flat out int waterSurface;
#include "/lib/water_underwater_settings.glsl"
#include "/lib/water_falling_settings.glsl"
#include "/lib/water_foam_settings.glsl"
#if defined(AURORA_WATER_UNDERWATER_ACTIVE) || defined(AURORA_WATER_FALLING_STREAKS_ACTIVE) || defined(AURORA_WATER_IMPACT_ACTIVE)
in vec4 at_midBlock;
#endif
#if defined(AURORA_WATER_UNDERWATER_ACTIVE) || defined(AURORA_WATER_IMPACT_ACTIVE)
out float waterInterfaceHeight;
#endif
#ifdef AURORA_WATER_IMPACT_ACTIVE
out vec2 waterImpactEvidence;
#endif
#endif
#ifdef APPLY_FOLIAGE_WIND
#include "/lib/foliage.glsl"
in vec4 at_midBlock;
uniform mat4 gbufferModelView;
uniform mat4 gbufferModelViewInverse;
#endif

void main() {
	gl_Position = ftransform();
#ifdef APPLY_FOLIAGE_WIND
    // The shadow vertex stage applies this same world-space wind before projection.
    gl_Position = foliageWindClip(gl_Position, gl_ModelViewMatrix * gl_Vertex,
        gbufferModelViewInverse, gbufferModelView, gl_ProjectionMatrix, mc_Entity, at_midBlock);
#endif
    normalView = gl_NormalMatrix * gl_Normal;
	texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;
	lmcoord = (gl_TextureMatrix[1] * gl_MultiTexCoord1).xy;
	glcolor = gl_Color;
#ifdef APPLY_WATER_STYLE
    int material = waterMaterialClass(mc_Entity);
    waterSurface = material != 0 ? 1 : 0;
#ifdef AURORA_WATER_IMPACT_ACTIVE
    // X marks clipped pool corners. Y weights vertices lying on the cell bottom.
    // The packed midpoint can truncate a 1 mm fluid inset to 31 instead of 32.
    vec2 cornerOffset = abs(at_midBlock.xz);
    bool wholeCorner = all(greaterThanEqual(cornerOffset, vec2(31.0)))
        && all(lessThanEqual(cornerOffset, vec2(32.0)));
    waterImpactEvidence.x = material == 1 && wholeCorner ? 0.0 : 1.0;
    waterImpactEvidence.y = at_midBlock.y >= 31.0 && at_midBlock.y <= 32.0 ? 1.0 : 0.0;
    // Keep ordinary receiving pools distinct from the top of the falling column.
    if (material == 2) waterSurface = 3;
#endif
#if defined(AURORA_WATER_FALLING_STREAKS_ACTIVE) || defined(AURORA_WATER_IMPACT_ACTIVE)
    // Sodium can emit the reverse side of a fluid quad with a flipped normal.
    // Only a cardinal normal pointing away from its own block center is exterior.
    vec2 n = gl_Normal.xz;
    float centerOffset = abs(n.x) > abs(n.y) ? -at_midBlock.x * n.x : -at_midBlock.z * n.y;
    if (material == 2 && abs(gl_Normal.y) < 0.06 && max(abs(n.x), abs(n.y)) > 0.98
        && centerOffset >= 30.0 && centerOffset <= 33.0) waterSurface = 2;
#endif
#if defined(AURORA_WATER_UNDERWATER_ACTIVE) || defined(AURORA_WATER_IMPACT_ACTIVE)
    // Signed 1/64-block vertex->center offset: a real bottom is near height0.
    // This distinguishes Sodium's reversed top quad from a downward bottom face.
    waterInterfaceHeight = 0.5 - at_midBlock.y / 64.0;
#endif
#endif
}