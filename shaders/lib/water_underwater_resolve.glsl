#ifndef AURORA_WATER_UNDERWATER_RESOLVE_INCLUDED
#define AURORA_WATER_UNDERWATER_RESOLVE_INCLUDED
#include "/lib/water_underwater_settings.glsl"
#ifdef AURORA_WATER_UNDERWATER_ACTIVE
#include "/lib/water_interface_scatter.glsl"
#include "/lib/water_exit_tags.glsl"
#include "/lib/water_window_settings.glsl"
#ifdef AURORA_WATER_WINDOW_ACTIVE
#include "/lib/water_sky_transmission.glsl"
#endif
// An observed finite top exit, never a guessed infinite water plane. Byte alpha
// identifies the exit while the independent red counter still rejects overlap.
bool waterFootprintSample(ivec2 pixel,ivec2 size,bool allowGrazing,
                          out vec3 position,out vec3 normal,out vec2 lights) {
    position=vec3(0);normal=vec3(0);lights=vec2(0);
    if(any(lessThan(pixel,ivec2(0)))||any(greaterThanEqual(pixel,size)))return false;
    vec4 owner=texelFetch(colortex8,pixel,0),surface=texelFetch(colortex7,pixel,0);
    float depth=texelFetch(depthtex0,pixel,0).r;
    bool grazing = allowGrazing && abs(owner.a-WATER_GRAZING_EXIT)*255.0 <= .002;
    if(!waterTraceFinite4(owner)||!waterTraceFinite4(surface)||!waterMediumFinite(depth)
       ||abs(owner.r*255.0-1.0)>.002||(!grazing && abs(owner.a*255.0-1.0)>.002)
       ||any(lessThan(owner.gb,vec2(0)))||any(greaterThan(owner.gb,vec2(1)))
       ||abs(dot(surface.xyz,surface.xyz)-1.0)>.001||surface.a<0.0||surface.a>=1.0
       ||depth<0.0||depth>=1.0||abs(depth-surface.a)>1.0/16777215.0)return false;
    if(!waterTraceUnproject(pixel,surface.a,size,position))return false;
    if (grazing) {
        vec3 vertical = celestialUnit(upPosition);
        float facing = dot(surface.xyz,celestialUnit(position));
        if (any(notEqual(owner.gb,vec2(0.0))) || dot(surface.xyz,vertical) <= .99999
            || dot(position,vertical) <= 0.0 || !(facing > 1e-5 && facing <= .03001)) return false;
    }
    normal=surface.xyz;lights=owner.gb;return true;
}
bool waterExitRecord(ivec2 pixel,ivec2 size,out vec3 position,out vec3 normal,out vec2 lights) {
    return waterFootprintSample(pixel,size,false,position,normal,lights);
}
#ifdef AURORA_WATER_LAKE_ACTIVE
#include "/lib/water_lake_exit.glsl"
#endif
// Screen-sample certificate: the vertical projection of a reflected segment must
// stay within the captured finite exit footprint. Check every crossed pixel, not
// just endpoints. This cannot infer off-screen pool walls or unseen water volumes.
#ifdef AURORA_WATER_TIR_REACH
bool waterExitFootprint(vec3 start,vec3 finish,vec3 up,ivec2 size,int cellLimit) {
#else
bool waterExitFootprint(vec3 start,vec3 finish,vec3 up,ivec2 size) {
#endif
    vec3 planeEnd=finish+up*dot(start-finish,up),q;vec2 a,b;float k;
    if(!waterTraceProject(start,size,a,q,k)||!waterTraceProject(planeEnd,size,b,q,k)
       ||any(lessThan(a,vec2(0)))||any(greaterThanEqual(a,vec2(size)))
       ||any(lessThan(b,vec2(0)))||any(greaterThanEqual(b,vec2(size))))return false;
    vec2 delta=b-a;ivec2 cell=ivec2(floor(a)),stepDirection=ivec2(sign(delta));
    for(int axis=0;axis<2;++axis)if(delta[axis]<0.0&&a[axis]==floor(a[axis]))cell[axis]-=1;
    float enter=0.0;
#ifdef AURORA_WATER_LAKE_ACTIVE
    bool level = true, horizon = false;
#endif
#ifdef AURORA_WATER_TIR_REACH
    for(int index=0;index<cellLimit;++index){
#else
    for(int index=0;index<128;++index){
#endif
        vec2 crossing=vec2(1.0);
        for(int axis=0;axis<2;++axis)if(stepDirection[axis]!=0){
            float boundary=float(cell[axis]+(stepDirection[axis]>0?1:0));
            crossing[axis]=(boundary-a[axis])/delta[axis];
        }
        float leave=min(1.0,min(crossing.x,crossing.y));
        if(leave<=enter)return false;
        vec3 recorded,normal;vec2 lights;
#ifdef AURORA_WATER_LAKE_ACTIVE
        if (!waterFootprintSample(cell,size,true,recorded,normal,lights)) {
            // A tilted wave can push the projected ray sideways across
            // several cells of the last row. Check every missing sample,
            // then walk the world grid once for the complete segment.
            ivec2 last = ivec2(floor(b));
            if (!level || index == 0 || cell.y != last.y || abs(cell.x-last.x) > 3 ||
                !waterLakeHorizonCell(cell,size,planeEnd,up)) return false;
            horizon = true;
            if (leave >= 1.0)
                return all(equal(cell,last)) && waterLakeExitHorizon(start,planeEnd);
        } else {
            float difference = abs(dot(recorded-start,up));
            if (horizon || dot(normal,up)<.65 || difference>.015) return false;
            level = level && difference < 0.00025;
            if (leave >= 1.0 && level &&
                abs(texelFetch(colortex8,cell,0).a - WATER_GRAZING_EXIT) * 255.0 <= .002)
                return waterLakeScreenExtent(start,recorded,planeEnd);
        }
#else
        if(!waterFootprintSample(cell,size,true,recorded,normal,lights)||dot(normal,up)<.65
           ||abs(dot(recorded-start,up))>.015)return false;
#endif
        if(leave>=1.0)return true;
        for(int axis=0;axis<2;++axis)if(crossing[axis]<=leave)cell[axis]+=stepDirection[axis];
        enter=leave;
    }
    return false;
}
// W1 predates transparent draws. Recheck who owns the final depth at
// the receiver, independently of the exit under the original camera ray.
bool waterReceiverVisible(ivec2 pixel, ivec2 size, vec3 surface, vec3 up, bool inWater) {
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size))) return false;
    float opaque = texelFetch(depthtex1, pixel, 0).r;
    if (!(opaque >= 0.0 && opaque < 1.0)) return false;
    if (inWater) {
        // A submerged floor is viewed directly, with neither a second
        // interface nor a transparent fragment in the camera's depth record.
        return all(equal(texelFetch(colortex8, pixel, 0), vec4(0.0)))
            && all(equal(texelFetch(colortex7, pixel, 0), vec4(0.0)))
            && texelFetch(depthtex0, pixel, 0).r == opaque;
    }
    vec3 exitView, normal;
    vec2 lights;
    return waterExitRecord(pixel, size, exitView, normal, lights)
        && texelFetch(depthtex0, pixel, 0).r < opaque
        && dot(normal, up) >= 0.65 && abs(dot(exitView - surface, up)) <= 0.015;
}

// The reflection filter protects opaque silhouettes. Guard its three
// potential color taps against later transparent draws as well. An uncertain
// tap costs interpolation only, never the already verified central ray.
vec3 waterReceiverColor(ivec2 pixel, ivec2 size, vec3 hit, vec3 rgb,
                        vec3 surface, vec3 up, bool inWater) {
    vec2 screen;
    vec3 q;
    float k;
    if (!waterTraceProject(hit, size, screen, q, k)
        || any(notEqual(ivec2(floor(screen)), pixel))) return rgb;
    ivec2 side = ivec2(sign(screen - (vec2(pixel) + 0.5)));
    for (int i = 1; i <= 3; ++i) {
        if ((i != 2 && side.x == 0) || (i != 1 && side.y == 0)) continue;
        ivec2 tap = pixel + side * ivec2(i == 2 ? 0 : 1, i == 1 ? 0 : 1);
        if (!waterReceiverVisible(tap, size, surface, up, inWater)) return rgb;
    }
    return waterFilteredReflectionRadiance(pixel, hit, rgb);
}

// The grid walk skips its origin cell. A nearly vertical transmitted ray
// can reach the opaque depth without ever leaving it. Positive clip W at
// both endpoints makes the projected segment stay inside the same cell.
// Resolve this cell BEFORE walking to distant geometry. Even if its color
// is unavailable, a measured near obstruction still blocks the farther ray.
int waterSameCellExit(vec3 origin, vec3 direction, ivec2 pixel, ivec2 size,
                      out vec3 hit, out vec3 rgb, out float confidence) {
    vec3 receiver, q;
    vec2 start, finish;
    float k;
    if (direction.z >= -1e-6) return WATER_TRACE_UNRESOLVED;
    float opaque = texelFetch(depthtex1, pixel, 0).r;
    if (opaque == 1.0) return WATER_TRACE_UNRESOLVED;
    if (!(opaque >= 0.0 && opaque < 1.0) || !waterTraceUnproject(pixel, opaque, size, receiver))
        return WATER_TRACE_INVALID;
    float t = (receiver.z - origin.z) / direction.z;
    if (t >= 64.0) return WATER_TRACE_UNRESOLVED;
    if (!waterTraceProject(origin, size, start, q, k)) return WATER_TRACE_INVALID;
    if (any(notEqual(ivec2(floor(start)), pixel))) return WATER_TRACE_UNRESOLVED;
    if (!(t > 0.05)) return WATER_TRACE_OCCLUDED;
    hit = origin + t * direction;
    if (!waterTraceProject(hit, size, finish, q, k)) return WATER_TRACE_INVALID;
    if (any(notEqual(ivec2(floor(finish)), pixel))) return WATER_TRACE_UNRESOLVED;
    vec4 nearH = gbufferProjectionInverse * vec4(0.0, 0.0, -1.0, 1.0);
    if (!waterTraceFinite4(nearH) || nearH.w <= 1e-6) return WATER_TRACE_INVALID;
    float nearZ = nearH.z / nearH.w;
    if (!(nearZ < 0.0 && origin.z < nearZ - max(0.0001, abs(nearZ) * 0.0001)))
        return WATER_TRACE_INVALID;
    if (!waterResolveSnapshot(pixel, size, rgb, receiver)) return WATER_TRACE_OCCLUDED;
    vec2 edge = min(finish, vec2(size) - finish);
    confidence = smoothstep(0.0, 8.0, min(edge.x, edge.y)) * (1.0 - smoothstep(48.0, 64.0, t));
    return confidence > 0.0 ? WATER_TRACE_HIT : WATER_TRACE_OCCLUDED;
}

#ifdef AURORA_WATER_TIR_REACH
// Focal length in pixels scales with both display height and zoom. Only
// total internal reflection close to the surface gets extra reach. Keep
// the physical ray length, edge fade, depth tests and grid spacing fixed.
int waterInternalReach(vec3 surface, vec3 up, ivec2 size, bool internal) {
    int base = clamp(int(WATER_REFLECTION_STEPS), 1, 128);
    if (!internal) return base;
    float depth = abs(dot(surface, up));
    float focal = 0.5 * float(size.y) * abs(gbufferProjection[1][1]);
    if (!(depth < 0.12) || !waterMediumFinite(focal)) return base;
    float target = base > 64 ? min(320.0, 0.48 * focal) : min(256.0, 0.42 * focal);
    float nearWeight = 1.0 - smoothstep(0.03, 0.12, depth);
    return base + int(ceil(max(0.0, target - float(base)) * nearWeight));
}

bool waterUnderwaterTrace(vec3 origin,vec3 direction,vec3 surface,vec3 up,bool inWater,bool internal,
                          ivec2 sourcePixel,ivec2 size,out vec3 radiance,out float path,
                          out float share,out float confidence) {
#else
bool waterUnderwaterTrace(vec3 origin,vec3 direction,vec3 surface,vec3 up,bool inWater,
                          ivec2 sourcePixel,ivec2 size,out vec3 radiance,out float path,
                          out float share,out float confidence) {
#endif
    radiance=vec3(0);path=0.0;share=0.0;confidence=0.0;
#if WATER_SCREEN_REFLECTIONS == 0
    return false;
#endif
    ivec2 hitPixel = sourcePixel;
    vec3 hitView, hitRGB;
    float hitDistance, hitConfidence;
    int steps, outcome = WATER_TRACE_UNRESOLVED;
    if (!inWater)
        outcome = waterSameCellExit(origin, direction, sourcePixel, size, hitView, hitRGB, hitConfidence);
#ifdef AURORA_WATER_TIR_REACH
    int reach = waterInternalReach(surface, up, size, internal);
    if (outcome == WATER_TRACE_UNRESOLVED)
        traceWaterSceneBudget(reach, origin, direction, hitPixel, hitView, hitRGB,
                              hitDistance, hitConfidence, steps, outcome);
#else
    if (outcome == WATER_TRACE_UNRESOLVED)
        traceWaterSceneClassified(origin, direction, hitPixel, hitView, hitRGB,
                                  hitDistance, hitConfidence, steps, outcome);
#endif
#ifdef AURORA_WATER_WINDOW_ACTIVE
    if (outcome == WATER_TRACE_UNRESOLVED && !inWater)
        return waterSkyTransmission(direction,surface,up,sourcePixel,size,radiance,confidence);
#endif
    bool hit = outcome == WATER_TRACE_HIT;
    if (!hit || !waterReceiverVisible(hitPixel, size, surface, up, inWater)) return false;
    share=texelFetch(colortex9,hitPixel,0).r;
    if(!waterMediumFinite(share)||share<0.0||share>1.0)return false;
    float height=dot(hitView-surface,up);
    if(inWater ? height>=-.01 : height<=.01)return false;
#ifdef AURORA_WATER_TIR_REACH
    // A diagonal may cross two more surface cells per added trace step.
    int cells = 128 + 2 * (reach - clamp(int(WATER_REFLECTION_STEPS), 1, 128));
    if (inWater && !waterExitFootprint(surface,hitView,up,size,cells)) return false;
#else
    if(inWater&&!waterExitFootprint(surface,hitView,up,size))return false;
#endif
    path=length(hitView-surface)*waterParams().worldBlockMeters;
    if(!waterMediumFinite(path)||path<=.01||path>=64.0)return false;
    radiance=waterReceiverColor(hitPixel,size,hitView,hitRGB,surface,up,inWater);
    confidence=hitConfidence;return true;
}
// Bias only as far into the water as the clipped view allows. A visible
// exit can sit less than one centimetre from the near plane. Moving it
// behind the trace guard would silently erase a valid internal reflection.
vec3 waterReflectionOrigin(vec3 surface, vec3 up, float nearDepth, bool internal) {
    vec3 origin = surface - up * .01;
    float nearZ = -nearDepth - max(.0001, nearDepth * .0001);
    if (!internal || up.z >= 0.0 || origin.z < nearZ) return origin;
    // Preserve the trace's own test, including for a surface already inside
    // its guard band. One extra micrometre keeps rounding off the boundary.
    float room = max(0.0, nearZ - surface.z - .000001);
    return surface - up * min(.01, room / -up.z);
}
vec3 resolveWaterUnderwater(vec3 nativeScene,ivec2 pixel,ivec2 size) {
    if(!waterMediumFinite(blindness)||!waterMediumFinite(darknessFactor)
       ||blindness>0.0||darknessFactor>0.0)return nativeScene;
    if(isEyeInWater!=1||!hasSkylight||hasCeiling||any(lessThanEqual(size,ivec2(0)))
       ||any(notEqual(size,textureSize(colortex5,0)))||any(notEqual(size,textureSize(colortex6,0)))
       ||any(notEqual(size,textureSize(colortex7,0)))||any(notEqual(size,textureSize(colortex8,0)))
       ||any(notEqual(size,textureSize(colortex9,0)))||any(notEqual(size,textureSize(depthtex0,0)))
       ||any(notEqual(size,textureSize(depthtex1,0)))||!waterTraceFinite3(upPosition)
       ||max(max(abs(upPosition.x),abs(upPosition.y)),abs(upPosition.z))<=1e-6)return nativeScene;
    vec3 surface,normal;vec2 lights;
    if(!waterExitRecord(pixel,size,surface,normal,lights))return nativeScene;
    vec3 up=celestialUnit(upPosition),incident=celestialUnit(surface);
    float cameraMeters=length(surface)*waterParams().worldBlockMeters;
    if(dot(normal,up)<.65||dot(incident,up)<=.03||cameraMeters<=.01||cameraMeters>=64.0)return nativeScene;
    // Only the visible part of the exit can supply a new optical path.
    // Match clipping in view Z, not Euclidean distance along an oblique ray.
    vec4 clipNear = gbufferProjectionInverse * vec4(0.0, 0.0, -1.0, 1.0);
    if (!waterTraceFinite4(clipNear) || clipNear.w <= 1e-6) return nativeScene;
    float nearDepth = -clipNear.z / clipNear.w;
    if (!(nearDepth > 0.0) || !waterMediumFinite(nearDepth)) return nativeScene;
    float exitWeight = smoothstep(0.0, 0.35 * nearDepth, -surface.z - nearDepth);
    if (exitWeight <= 0.0) return nativeScene;
    WaterParams params=waterParams();
    WaterInterfaceScatter scatter=scatterWaterInterface(incident,-normal,params.refractiveIndex,1.0);
    if(!scatter.valid)return nativeScene;
    float strength=clamp(WATER_REFLECTION_STRENGTH,0.0,1.0);
    // TIR has no permitted air ray, even when the artistic reflection slider is zero.
    if(scatter.totalInternalReflection&&strength==0.0)return nativeScene;
    vec3 transmitted=nativeScene,reflected=nativeScene,source;float path,share,confidence;
    bool transmittedHit=false,reflectedHit=false;float transmissionConfidence=0.0,reflectionConfidence=0.0;
    if(!scatter.totalInternalReflection){
#ifdef AURORA_WATER_TIR_REACH
        transmittedHit=waterUnderwaterTrace(surface+up*.01,scatter.transmitted,surface,up,false,false,pixel,size,
#else
        transmittedHit=waterUnderwaterTrace(surface+up*.01,scatter.transmitted,surface,up,false,pixel,size,
#endif
                                            source,path,share,confidence);
        if(transmittedHit){
            // Air is not tinted with the underwater camera's fogColor. Unmodeled
            // air-path atmosphere is left absent; the proven water camera leg is fresh.
            transmitted=waterTransportRadiance(source*scatter.radianceScale,0.0,cameraMeters,0.0,
                                                lights.x,lights.y,vec3(0));
            transmissionConfidence=confidence;
        }
    }
    if(strength>0.0){
        vec3 origin = waterReflectionOrigin(surface,up,nearDepth,scatter.totalInternalReflection);
#ifdef AURORA_WATER_TIR_REACH
        reflectedHit=waterUnderwaterTrace(origin,scatter.reflected,surface,up,true,scatter.totalInternalReflection,pixel,size,
#else
        reflectedHit=waterUnderwaterTrace(origin,scatter.reflected,surface,up,true,pixel,size,
#endif
                                          source,path,share,confidence);
        if(reflectedHit){
            // No unknown light-entry leg is invented for a below-water receiver.
            reflected=waterTransportRadiance(source,0.0,cameraMeters+path,0.0,lights.x,lights.y,vec3(0));
            reflectionConfidence=confidence;
        }
    }
    if(scatter.totalInternalReflection){
        if(!reflectedHit)return nativeScene;
        // A proven TIR ray has F=1. Nonzero artistic strength cannot create
        // a forbidden air-transmission term; only missing data blends fallback.
        return mix(nativeScene,reflected,reflectionConfidence * exitWeight);
    }
    if(!transmittedHit)return nativeScene;
    float weight=scatter.fresnel*strength;
    vec3 result=mix(transmitted,mix(nativeScene,reflected,reflectionConfidence),weight);
    if(!waterTraceFinite3(result)||any(lessThan(result,vec3(0)))||any(greaterThan(result,vec3(65504))))return nativeScene;
    return mix(nativeScene,result,transmissionConfidence * exitWeight);
}
#endif
#endif
