#ifndef AURORA_WATER_DIAGNOSTIC_INCLUDED
#define AURORA_WATER_DIAGNOSTIC_INCLUDED
#include "/lib/water_diagnostic_settings.glsl"
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
// Per-fragment observations from the same production solve. No auxiliary rays,
// image allocation or inference that a missed ray sees an open sky.
bool waterDiagnosticSeen=false;
float waterDiagnosticPath=0.0;
int waterDiagnosticPathKind=0; // 0: no solved path, 1: same ray, 2: green Snell ray.
int waterDiagnosticReflection=-2; // -2: unsupported, -1: disabled, otherwise trace outcome.
float waterDiagnosticConfidence=0.0;
float waterDiagnosticFoam=-1.0; // Negative means no valid coverage computation.
#if WATER_DIAGNOSTIC == 5
float waterDiagnosticRoughness = -2.0; // Glint option disabled until its pass runs.
#endif
void beginWaterDiagnostic(ivec2 pixel,ivec2 size) {
    waterDiagnosticSeen=false;waterDiagnosticPathKind=0;waterDiagnosticPath=0.0;
    waterDiagnosticReflection=-2;waterDiagnosticConfidence=0.0;waterDiagnosticFoam=-1.0;
    if(any(lessThanEqual(size,ivec2(0)))||any(lessThan(pixel,ivec2(0)))||any(greaterThanEqual(pixel,size))
       ||any(notEqual(size,textureSize(colortex7,0)))||any(notEqual(size,textureSize(colortex8,0)))
       ||any(notEqual(size,textureSize(depthtex0,0))))return;
    vec4 surface=texelFetch(colortex7,pixel,0),owner=texelFetch(colortex8,pixel,0);
    float depth=texelFetch(depthtex0,pixel,0).r;
    if(!waterTraceFinite4(surface)||!waterTraceFinite4(owner)||isnan(depth)||isinf(depth)
       ||surface.a<=0.0||surface.a>=1.0||depth<=0.0||depth>=1.0
       ||abs(dot(surface.xyz,surface.xyz)-1.0)>.001||owner.r<=0.0
       ||abs(surface.a-depth)>1.0/16777215.0)return;
    waterDiagnosticSeen=true;
#if WATER_SCREEN_REFLECTIONS == 0
    waterDiagnosticReflection=-1;
#else
    if(float(WATER_REFLECTION_STRENGTH)<=0.0)waterDiagnosticReflection=-1;
#endif
}
vec3 waterDiagnosticColor() {
    if(!waterDiagnosticSeen)return vec3(0.0);
#if WATER_DIAGNOSTIC == 1
    if(waterDiagnosticPathKind==0)return vec3(1,0,1);
    float value=clamp(waterDiagnosticPath/16.0,0.0,1.0);
    // Yellow is the matched same-camera-ray segment; cyan the accepted green
    // Snell path. RGB dispersion has three paths: this view shows only its center.
    return waterDiagnosticPathKind==1?vec3(value,value,0):vec3(0,value,value);
#elif WATER_DIAGNOSTIC == 2
    if(waterDiagnosticReflection==-1)return vec3(0,.25,1);
    if(waterDiagnosticReflection==WATER_TRACE_HIT)return vec3(clamp(waterDiagnosticConfidence,0.0,1.0));
    if(waterDiagnosticReflection==WATER_TRACE_OCCLUDED)return vec3(1,.2,0);
    if(waterDiagnosticReflection==WATER_TRACE_UNRESOLVED)return vec3(0,.6,.6);
    return vec3(1,0,1);
#elif WATER_DIAGNOSTIC == 5
    if (waterDiagnosticRoughness == -2.0) return vec3(0.0,0.25,1.0);
    if (waterDiagnosticRoughness < 0.0) return vec3(1.0,0.0,1.0);
    return vec3(clamp(4.0 * waterDiagnosticRoughness,0.0,1.0));
#else
#if WATER_FOAM == 0
    return vec3(0,.25,1);
#else
    if(waterDiagnosticFoam<0.0)return vec3(1,0,1);
    return vec3(clamp(waterDiagnosticFoam,0.0,1.0));
#endif
#endif
}
#endif
#endif
