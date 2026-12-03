#ifndef AURORA_WATER_NEARCLIP_DIAGNOSTIC_INCLUDED
#define AURORA_WATER_NEARCLIP_DIAGNOSTIC_INCLUDED
#include "/lib/water_nearclip.glsl"
// Return display RGB. This diagnostic bypasses grading, bloom and water color.
// The caller supplies actual same-pixel buffers, never an invented terrain mask.
bool waterNearClipDiagnostic(ivec2 pixel,ivec2 size,sampler2D ownershipTexture,
    sampler2D currentDepthTexture,sampler2D opaqueDepthTexture,sampler2D directShareTexture,
    vec3 rawLightView,out vec3 displayColor) {
    displayColor=vec3(.35);
#if DEBUG_VIEW == 0
#if WATER_DIAGNOSTIC == 4
#ifdef AURORA_WATER_NEARCLIP_EVIDENCE
    if(any(lessThanEqual(size,ivec2(0)))||any(lessThan(pixel,ivec2(0)))||any(greaterThanEqual(pixel,size))
       ||any(notEqual(size,textureSize(ownershipTexture,0)))||any(notEqual(size,textureSize(currentDepthTexture,0)))
       ||any(notEqual(size,textureSize(opaqueDepthTexture,0)))||any(notEqual(size,textureSize(directShareTexture,0)))
       ||!causticFinite3(rawLightView)||dot(rawLightView,rawLightView)<=1e-12)return true;
    vec4 nearView=gbufferProjectionInverse*vec4((vec2(pixel)+.5)/vec2(size)*2.0-1.0,-1.0,1.0);
    if(any(isnan(nearView))||any(isinf(nearView))||nearView.w<=0.0)return true;
    vec3 nearPoint=viewToPlayerPosition(nearView.xyz/nearView.w);
    vec3 eye=viewToPlayerPosition(vec3(0));
    vec3 light=mat3(gbufferModelViewInverse)*normalize(rawLightView);
    WaterNearResult result=classifyWaterNearClip(eye,nearPoint,light,texelFetch(ownershipTexture,pixel,0),
      texelFetch(currentDepthTexture,pixel,0).r,texelFetch(opaqueDepthTexture,pixel,0).r,
      texelFetch(directShareTexture,pixel,0).r);
    // A reliable near-medium class does not certify its crossing optical path.
    if(result.medium==1)displayColor=vec3(.88,.65,.24);
    if(result.medium==2)displayColor=vec3(.05,.16,.30);
#endif
    return true;
#endif
#endif
    return false;
}
#endif
