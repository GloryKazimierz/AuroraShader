#version 330 compatibility
#include "/lib/water_optics_settings.glsl"
#include "/lib/water_underwater_settings.glsl"
#include "/lib/water_lake_settings.glsl"
#if defined(AURORA_WATER_LAKE_ACTIVE) && defined(AURORA_WATER_UNDERWATER_ACTIVE)
#define AURORA_WATER_TIR_REACH
#endif
#include "/lib/water_resolve.glsl"
#include "/lib/water_underwater_resolve.glsl"
#include "/lib/water_nearclip_color.glsl"
#include "/lib/water_glint.glsl"
#include "/lib/water_foam_resolve.glsl"
uniform sampler2D colortex0;
in vec2 texcoord;
#ifdef AURORA_WATER_FOAM_HISTORY
#ifdef AURORA_WATER_IMPACT_TEMPORAL_ACTIVE
/* RENDERTARGETS: 0,13,14,9 */
layout(location = 3) out float impactHistoryMask;
#else
/* RENDERTARGETS: 0,13,14 */
#endif
layout(location = 1) out vec4 foamState;
layout(location = 2) out vec2 foamMetadata;
#elif defined(AURORA_WATER_IMPACT_TEMPORAL_ACTIVE)
/* RENDERTARGETS: 0,9 */
layout(location = 1) out float impactHistoryMask;
#else
/* RENDERTARGETS: 0 */
#endif
layout(location = 0) out vec4 color;
void main() {
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    vec4 scene = texelFetch(colortex0, pixel, 0);
    color = scene;
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
    beginWaterDiagnostic(pixel,textureSize(colortex0,0));
#endif
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    // Foam lighting and contact depend on the captured geometry. Apply their color after all water optics.
    vec3 impactNormal;
    float foamWeight;
    vec4 nextFoamState;
    vec2 nextFoamMetadata;
    vec3 foamRadiance=resolveWaterFoam(vec3(0.0),pixel,textureSize(colortex0,0),nextFoamState,nextFoamMetadata,
        impactNormal,foamWeight);
    color.rgb = resolveWaterOptics(scene.rgb,pixel,textureSize(colortex0,0),impactNormal);
#elif defined(AURORA_WATER_OPTICS_ACTIVE)
    color.rgb = resolveWaterOptics(scene.rgb, pixel, textureSize(colortex0, 0));
#endif
#ifdef AURORA_WATER_UNDERWATER_ACTIVE
    color.rgb = resolveWaterUnderwater(color.rgb,pixel,textureSize(colortex0,0));
#endif
#ifdef AURORA_WATER_NEARCLIP_ACTIVE
    color.rgb=resolveWaterNearClipColor(color.rgb,pixel,textureSize(colortex0,0));
#endif
#ifdef AURORA_WATER_GLINT_ACTIVE
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    color.rgb=applyWaterGlint(color.rgb,pixel,textureSize(colortex0,0),impactNormal);
#else
    color.rgb=applyWaterGlint(color.rgb,pixel,textureSize(colortex0,0));
#endif
#endif
#ifdef AURORA_WATER_FOAM_ACTIVE
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    if (foamWeight > 0.0) color.rgb=mix(color.rgb,foamRadiance,foamWeight);
#else
    vec4 nextFoamState;vec2 nextFoamMetadata;
    color.rgb = resolveWaterFoam(color.rgb, pixel, textureSize(colortex0, 0), nextFoamState, nextFoamMetadata);
#endif
#ifdef AURORA_WATER_FOAM_HISTORY
    foamState=nextFoamState;foamMetadata=nextFoamMetadata;
#endif
#endif
#ifdef AURORA_WATER_IMPACT_TEMPORAL_ACTIVE
    // This pass samples the opaque lighting share from #9's current side.
    // Its alternate side now carries the moving contact mask to composite5.
    impactHistoryMask = waterHasMovingImpact ? 1.0 : 0.0;
#endif
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
    color.rgb=waterDiagnosticColor();
#endif
    // Full-resolution water optics precedes bloom; alpha is always copied exactly.
}
