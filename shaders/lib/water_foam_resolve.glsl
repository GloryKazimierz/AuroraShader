#ifndef AURORA_WATER_FOAM_RESOLVE_INCLUDED
#define AURORA_WATER_FOAM_RESOLVE_INCLUDED
#include "/lib/water_foam_settings.glsl"
#if defined(AURORA_WATER_FOAM_ACTIVE) || defined(AURORA_WATER_IMPACT_RIPPLES_ACTIVE)
#include "/lib/water_foam_model.glsl"
#include "/lib/water_foam_history.glsl"
#include "/lib/water_interface_lighting.glsl"
#ifdef AURORA_WATER_IMPACT_ACTIVE
#include "/lib/water_impact_foam.glsl"
#if WATER_BIOLUMINESCENCE == 1 && WATER_IMPACT_FOAM == 1 && WATER_WAVE_SPEED != 0 && WATER_DIAGNOSTIC == 0
#define AURORA_WATER_IMPACT_GLOW
#endif
#endif

#ifdef AURORA_WATER_FOAM_ACTIVE
#if WATER_WAVES != 0
// Erode the bank contribution in material coordinates. The bubbles move with the existing horizontal wave map.
// Integer wave vectors make each phase repeat cleanly over 128 m.
float waterBankFoamFraction(vec2 material, vec2 dx, vec2 dy, float grain,
                            float areaRatio, float strength) {
    const vec2 k0 = vec2(127.0, 97.0);
    const vec2 k1 = vec2(-191.0, 117.0);
    vec2 phase = fract(vec2(dot(k0,material), dot(k1,material)) / 128.0);
    vec2 detail = sin(6.28318530718 * phase);
    vec2 filterWeight = vec2(waterWavePixelFilter(k0,dx,dy), waterWavePixelFilter(k1,dx,dy));
    // Keep compression secondary. The FFT cell derivative is piecewise
    // continuous, and velocity can be unavailable on the first frame.
    float compression = clamp(1.0 - areaRatio, -0.085, 0.085);
    float density = grain + 0.12 * dot(detail,filterWeight) + 1.65 * compression;
    float fraction = smoothstep(0.22, 0.86, density);
    return mix(1.0, fraction, smoothstep(0.0, 0.3, strength));
}
#endif
// Refine a projected water-to-land bracket. Only use the owner for the
// search. The winning dry texel must still pass every snapshot/depth test.
bool waterFoamBankDistance(ivec2 pixel, ivec2 size, vec3 waterView,
                           vec2 ray, out float distanceXZ) {
    distanceXZ = 0.0;
    float span = max(abs(ray.x),abs(ray.y));
    if (!waterFoamFinite(span) || span < 0.5) return false;
    vec2 stepUV = ray / span;
    // Limit the search to visible texel centres even at the viewport edge.
    vec2 room = mix(vec2(pixel),vec2(size-1-pixel),greaterThan(stepUV,vec2(0.0)));
    vec2 limits = (room+0.499) / max(abs(stepUV),vec2(1e-6));
    int dry = int(min(floor(span+0.5),min(limits.x,limits.y)));
    if (dry < 1) return false;
    int wet = 0;
    ivec2 p = pixel + ivec2(round(stepUV*float(dry)));
    if (any(lessThan(p,ivec2(0))) || any(greaterThanEqual(p,size))) return false;
    vec4 owner = texelFetch(colortex8,p,0);
    if (!waterTraceFinite4(owner)) return false;
    if (owner != vec4(0.0)) {
        // A thin strip can lie between the water pixel and the end probe.
        if (dry == 1) return false;
        dry = 1;
        p = pixel + ivec2(round(stepUV));
        owner = texelFetch(colortex8,p,0);
        if (!waterTraceFinite4(owner) || owner != vec4(0.0)) return false;
    }
    for (int i=0; i<5 && dry-wet>1; ++i) {
        int mid = (wet+dry)/2;
        ivec2 q = pixel + ivec2(round(stepUV*float(mid)));
        vec4 tag = texelFetch(colortex8,q,0);
        if (!waterTraceFinite4(tag)) return false;
        if (tag == vec4(0.0)) {
            dry = mid;
            p = q;
        } else {
            if (abs(tag.r*255.0-1.0)>.002 || tag.a!=0.0) return false;
            wet = mid;
        }
    }
    float raw = texelFetch(depthtex0,p,0).r;
    if (!waterFoamFinite(raw) || raw!=texelFetch(depthtex1,p,0).r) return false;
    float share = texelFetch(colortex9,p,0).r;
    if (!waterFoamFinite(share) || share<0.0 || share>1.0) return false;
    vec3 radiance, landView;
    if (!waterResolveSnapshot(p,size,radiance,landView)) return false;
    vec3 delta = mat3(gbufferModelViewInverse)*(landView-waterView);
    if (!waterFoamFinite3(delta) || abs(delta.y)>0.12) return false;
    // The bank lies between the two centres. Use their midpoint, including
    // the half-pixel correction when the very first neighbour is land.
    distanceXZ = length(delta.xz) * (0.5+0.5*float(wet)/float(dry));
    return waterFoamFinite(distanceXZ);
}

float waterFoamShoreDistance(ivec2 pixel, vec3 waterView, ivec2 size, vec2 worldDx, vec2 worldDy) {
    float footprint = max(length(worldDx),length(worldDy));
    if (footprint>=0.55) return -1.0;
    float nearest = 0.55;
    mat3 worldToView = inverse(mat3(gbufferModelViewInverse));
    const vec2 offsets[4] = vec2[4](vec2(-.55,0),vec2(.55,0),vec2(0,-.55),vec2(0,.55));
    for (int tap=0; tap<4; ++tap) {
        vec3 probe = waterView+worldToView*vec3(offsets[tap].x,0,offsets[tap].y);
        vec2 screen; vec3 q; float reciprocal;
        if (!waterTraceProject(probe,size,screen,q,reciprocal)) continue;
        float distanceXZ;
        if (waterFoamBankDistance(pixel,size,waterView,screen-vec2(pixel)-0.5,distanceXZ))
            nearest = min(nearest,distanceXZ);
    }
    if (nearest>=0.55) return -1.0;
    // Fade only the shore term as the whole foam band becomes subpixel.
    return mix(nearest,0.55,smoothstep(0.35,0.55,footprint));
}
#endif
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
vec3 resolveWaterFoam(vec3 resolvedScene, ivec2 pixel, ivec2 size, out vec4 historyState, out vec2 historyMetadata,
    out vec3 impactNormal, out float foamWeight) {
#else
vec3 resolveWaterFoam(vec3 resolvedScene, ivec2 pixel, ivec2 size, out vec4 historyState, out vec2 historyMetadata) {
#endif
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    impactNormal=vec3(0.0); foamWeight=0.0;
#endif
    historyState=vec4(0.0);historyMetadata=vec2(0.0);
    if(any(lessThanEqual(size,ivec2(0)))||any(lessThan(pixel,ivec2(0)))||any(greaterThanEqual(pixel,size))
       ||any(notEqual(size,textureSize(colortex5,0)))||any(notEqual(size,textureSize(colortex6,0)))
       ||any(notEqual(size,textureSize(colortex7,0)))||any(notEqual(size,textureSize(colortex8,0)))
       ||any(notEqual(size,textureSize(colortex9,0)))||any(notEqual(size,textureSize(depthtex0,0)))
       ||any(notEqual(size,textureSize(depthtex1,0))))return resolvedScene;
    float environment=celestialEnvironmentWeight();
    if(!waterFoamFinite(environment)||environment<=0.0||!waterFoamFinite3(upPosition)
       ||!waterFoamFinite3(shadowLightPosition)||!waterFoamFinite3(fogColor)
       ||max(max(abs(upPosition.x),abs(upPosition.y)),abs(upPosition.z))<=1e-6
       ||max(max(abs(shadowLightPosition.x),abs(shadowLightPosition.y)),abs(shadowLightPosition.z))<=1e-6)return resolvedScene;
    vec4 surface=texelFetch(colortex7,pixel,0),owner=texelFetch(colortex8,pixel,0);
#ifdef AURORA_WATER_IMPACT_ACTIVE
    bool ordinaryReceiver = owner.a == 0.0;
    owner = waterImpactOpticalOwner(owner);
#endif
    float depth=texelFetch(depthtex0,pixel,0).r;
    if(!waterTraceFinite4(surface)||!waterTraceFinite4(owner)||!waterFoamFinite(depth)
       ||abs(owner.r*255.0-1.0)>.002||owner.a!=0.0
       ||any(lessThan(owner.gb,vec2(0)))||any(greaterThan(owner.gb,vec2(1)))
       ||abs(dot(surface.xyz,surface.xyz)-1.0)>.001||surface.a<0.0||surface.a>=1.0
       ||depth<0.0||depth>=1.0||abs(depth-surface.a)>1.0/16777215.0)return resolvedScene;
    vec3 point;
    if(!waterTraceUnproject(pixel,depth,size,point))return resolvedScene;
    vec3 up=celestialUnit(upPosition),normal=normalize(surface.xyz);
    if(dot(normal,up)<=.65||dot(celestialUnit(-point),up)<=.03)return resolvedScene;
    vec3 playerPoint=viewToPlayerPosition(point);
    vec2 dx,dy;
    if(!waterFoamFinite3(playerPoint)||!waterInterfaceFootprint(pixel,size,playerPoint,dx,dy)
       ||!waterFoamFinite2(cameraPositionFract.xz))return resolvedScene;
    vec2 anchor=vec2(uvec2(cameraPositionInt.xz)&uvec2(127u));
    vec2 position=mod(anchor+cameraPositionFract.xz+playerPoint.xz,128.0);
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    float impactCoverage = 0.0;
    if (ordinaryReceiver && waterFoamFinite(frameTimeCounter)) {
        vec2 slope;
        impactCoverage = waterImpactCoverage(point, playerPoint, size, dx, dy, position, max(owner.g, owner.b) > 0.0, slope);
        if (waterFoamFinite2(slope) && any(notEqual(slope, vec2(0.0)))) {
            // A slope dh/dxz adds to the slope already present in the stored normal.
            // Iris supplies a rigid view transform. Keep the original normal for geometry tests.
            mat3 viewToWorld = mat3(gbufferModelViewInverse);
            vec3 worldNormal = viewToWorld * normal;
            worldNormal.xz -= worldNormal.y * slope;
            vec3 candidate = normalize(transpose(viewToWorld) * worldNormal);
            if (waterFoamFinite3(candidate) && dot(candidate,up) > 0.65
                && dot(candidate,celestialUnit(-point)) > 0.0) impactNormal = candidate;
        }
    }
#endif
#ifndef AURORA_WATER_FOAM_ACTIVE
    return resolvedScene;
#else
    float strength=0.0;
#if WATER_WAVES != 0
    strength=clamp(WATER_WAVE_STRENGTH,0.0,1.0);
#endif
    vec2 material;WaterFoamFlow flow;
    if(!waterFoamMaterialPoint(position,frameTimeCounter,strength,float(WATER_WAVE_SPEED),dx,dy,material,flow))return resolvedScene;
    float shore=waterFoamShoreDistance(pixel,point,size,dx,dy);
    float grain=.5+.25*sin(6.28318530718*fract(dot(material,vec2(37,17))/128.0))*waterWavePixelFilter(vec2(37,17),dx,dy)
                  +.25*sin(6.28318530718*fract(dot(material,vec2(23,-41))/128.0))*waterWavePixelFilter(vec2(23,-41),dx,dy);
    float coverage=waterFoamEvidence(flow.areaRatio,shore,grain,float(WATER_WAVE_SPEED));
#if WATER_WAVES != 0
    if (shore >= 0.0 && strength > 0.0) {
        float fraction = waterBankFoamFraction(material,dx,dy,grain,flow.areaRatio,strength);
        // A negative distance isolates the crest. With fraction in [0,1],
        // max(crest, fraction*max(crest,bank)) preserves the entire crest.
        float crest = waterFoamEvidence(flow.areaRatio,-1.0,grain,float(WATER_WAVE_SPEED));
        coverage = max(crest, coverage * fraction);
    }
#endif
#ifdef AURORA_WATER_FOAM_HISTORY
    vec3 worldNormal=normalize(transpose(inverse(mat3(gbufferModelViewInverse)))*normal);
    vec2 previous=vec2(0.0);
    bool accepted=waterFoamFinite3(worldNormal)&&waterFoamPrevious(playerPoint,worldNormal,material,flow,strength,dx,dy,size,previous);
    float age;
    coverage=waterFoamEvolve(previous.x,previous.y,coverage,frameTime,accepted,age);
    if(frameCounter>=0&&frameCounter<=720719&&waterFoamFinite3(worldNormal)){
        historyState=vec4(coverage,age,waterFoamOctEncode(worldNormal));
        historyMetadata=vec2(depth,float(frameCounter+1));
    }
#endif
#ifdef AURORA_WATER_IMPACT_ACTIVE
    // Only the current frame proves the falling sheet still meets this pool.
    // Keep transient impact out of the persistent crest/shore history.
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
#if WATER_IMPACT_FOAM == 1
    coverage = max(coverage, impactCoverage);
#endif
#elif defined(AURORA_WATER_IMPACT_GLOW)
    // Keep the transient fraction separate from the bank and crest foam.
    // With optical ripples on the same value is already available above.
    float impactCoverage = 0.0;
    if (ordinaryReceiver && max(owner.g, owner.b) > 0.0)
        impactCoverage = waterImpactCoverage(point, playerPoint, size, dx, dy, position);
    coverage = max(coverage, impactCoverage);
#else
    if (ordinaryReceiver && max(owner.g, owner.b) > 0.0)
        coverage = max(coverage, waterImpactCoverage(point, playerPoint, size, dx, dy, position));
#endif
#endif
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
    waterDiagnosticFoam=coverage;
#endif
    if(coverage<=0.0)return resolvedScene;
    vec3 light=celestialUnit(shadowLightPosition);
    float visibility=waterInterfaceVisibility(point,normal,light);
    vec3 sky=max(fogColor,vec3(0))*.35*3.14159265359;
#if SKY_STYLE != 0
    sky=auroraSkyLinear(up,fogColor)*3.14159265359*.6;
#endif
    vec3 direct=mix(vec3(.08,.11,.2),vec3(3.5,3.2,2.7),celestialPhases().x);
    vec3 radiance=waterFoamDiffuse(sky,direct,vec3(3.2,1.7,.65),owner.b,owner.g,
                                  max(dot(normal,light),0.0),visibility);
#if WATER_BIOLUMINESCENCE == 1
    // A creative surface emission from disturbed plankton. The existing foam
    // footprint and material velocity confine the light to active, resolved surf.
    float sunHeight=dot(celestialUnit(sunPosition),up);
    float darkness=1.0-smoothstep(-.22,-.04,sunHeight);
    float agitation=smoothstep(.003,.030,length(flow.velocity));
    float flecks=smoothstep(.36,.88,grain);
    float openWater=smoothstep(.15,.75,owner.b)*(1.0-.75*smoothstep(.22,.84,owner.g));
#ifdef AURORA_WATER_IMPACT_GLOW
    // Falling water stirs a calm pool even with no wind. Follow the moving
    // air pockets. Divide out the final foam mix so overlapping bank foam
    // cannot amplify this contribution. Keep the stronger of the two lights.
    float contact = impactCoverage / max(coverage, 0.0001);
    float churn = smoothstep(0.065,0.55,impactCoverage);
    float stirred = contact * churn * mix(0.16,0.54,flecks);
    radiance+=vec3(.006,.58,1.18)*(darkness*max(agitation*flecks,stirred)*openWater);
#else
    radiance+=vec3(.006,.58,1.18)*(darkness*agitation*flecks*openWater);
#endif
#endif
    radiance=applyAtmosphericFog(radiance,point);
    if(!waterFoamFinite3(radiance))return resolvedScene;
    // Both colors already have the identical surface-to-camera fog operation.
    // Mixing them preserves one camera segment and preserves native alpha.
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    foamWeight=coverage*environment;
    return radiance;
#else
    return mix(resolvedScene,radiance,coverage*environment);
#endif
#endif
}
#endif
#endif
