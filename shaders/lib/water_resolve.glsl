#ifndef AURORA_WATER_RESOLVE_INCLUDED
#define AURORA_WATER_RESOLVE_INCLUDED
#include "/lib/water_optics_settings.glsl"
#include "/lib/water_impact_owner.glsl"
#ifdef AURORA_WATER_OPTICS_ACTIVE
#include "/lib/water_settings.glsl"
#include "/lib/lighting_settings.glsl"
#include "/lib/fog.glsl"
#include "/lib/celestial_glow_settings.glsl"
#if CELESTIAL_GLOW == 1 && SKY_STYLE == 1 && WATER_DIAGNOSTIC == 0
#define AURORA_WATER_SKY_GLOW_ACTIVE
#include "/lib/celestial_glow.glsl"
#endif
#include "/lib/water_transport.glsl"
#include "/lib/water_reflection_filter.glsl"
#include "/lib/water_caustics.glsl"
#if WATER_AURORA_REFLECTION == 1 && WATER_DIAGNOSTIC == 0 && SKY_STYLE == 1
#include "/lib/aurora_settings.glsl"
#if AURORA_ENABLED == 1
#define AURORA_WATER_RIBBON_REFLECTION_ACTIVE
#include "/lib/aurora.glsl"
#endif
#endif
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
uniform sampler2D colortex1;
#endif
uniform sampler2D colortex7;
uniform sampler2D colortex8;
uniform sampler2D depthtex0;
#ifdef AURORA_WATER_CLOUD_CAPTURE
#include "/lib/water_cloud_reflection.glsl"
#endif
uniform vec3 shadowLightPosition;
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
#include "/lib/water_foam_settings.glsl"
#include "/lib/water_diagnostic.glsl"
#endif
#include "/lib/water_refraction_settings.glsl"
#include "/lib/water_refraction.glsl"
#include "/lib/water_refraction_transport.glsl"
#if defined(AURORA_WATER_RIBBON_REFLECTION_ACTIVE) && WATER_AURORA_FILTER == 1
#include "/lib/water_ribbon_filter.glsl"
#endif

bool waterResolveScalar(float value) {
    return !isnan(value) && !isinf(value);
}
bool waterResolveSnapshot(ivec2 pixel, ivec2 size, out vec3 radiance, out vec3 position) {
    radiance = vec3(0.0);
    position = vec3(0.0);
    vec4 sampleColor = texelFetch(colortex5, pixel, 0);
    float sampleDepth = texelFetch(colortex6, pixel, 0).r;
    float opaqueDepth = texelFetch(depthtex1, pixel, 0).r;
    if (!waterTraceFinite4(sampleColor) || sampleColor.a != 1.0
        || any(lessThan(sampleColor.rgb, vec3(0.0)))
        || any(greaterThan(sampleColor.rgb, vec3(65504.0)))
        || !waterResolveScalar(sampleDepth) || sampleDepth < 0.0 || sampleDepth >= 1.0
        || sampleDepth != opaqueDepth) return false;
    if (!waterTraceUnproject(pixel, sampleDepth, size, position)) return false;
    radiance = sampleColor.rgb;
    return true;
}
// A terrace is evidence about the bed only. Each witness must independently
// see the same horizontal, single-layer pool, including the final depth owner.
// Never substitute a neighbour's colour, normal or direct-light fraction.
bool waterTerraceWitness(ivec2 pixel, ivec2 size, vec3 surfaceView, vec3 up,
                         vec3 normal, inout float errorMeters) {
    vec4 record = texelFetch(colortex7, pixel, 0);
    vec4 owner = texelFetch(colortex8, pixel, 0);
    float front = texelFetch(depthtex0, pixel, 0).r;
    float share = texelFetch(colortex9, pixel, 0).r;
    if (!waterTraceFinite4(record) || !waterTraceFinite4(owner)
        || abs(owner.r * 255.0 - 1.0) > 0.002 || owner.a != 0.0
        || any(lessThan(owner.gb, vec2(0.0))) || any(greaterThan(owner.gb, vec2(1.0)))
        || abs(dot(record.xyz, record.xyz) - 1.0) > 0.001
        || dot(record.xyz, up) < 0.90 || dot(record.xyz, normal) < 0.98
        || record.a < 0.0 || record.a >= 1.0 || !waterResolveScalar(front)
        || front < 0.0 || front >= 1.0 || abs(record.a - front) > 1.0 / 16777215.0
        || !waterResolveScalar(share) || share < 0.0 || share > 1.0) return false;
    vec3 point;
    if (!waterTraceUnproject(pixel, record.a, size, point)) return false;
    errorMeters = max(errorMeters, abs(dot(point - surfaceView, up)));
    return errorMeters < 0.008;
}

vec3 waterReflectedAtmosphere(vec3 radiance, vec3 startView, vec3 endView) {
#if FOG_ENABLED == 0
    return radiance;
#else
    // Integrate the reflected air segment in its own world-height interval.
    // FOG_START is a camera-path artistic exemption, not a second exemption here.
    float distance = length(endView - startView);
    float startY = float(cameraPositionInt.y) + cameraPositionFract.y + viewToPlayerPosition(startView).y;
    float endY = float(cameraPositionInt.y) + cameraPositionFract.y + viewToPlayerPosition(endView).y;
    if (!waterResolveScalar(distance) || !waterResolveScalar(startY) || !waterResolveScalar(endY)) return radiance;
    float density = (fogHeightDensity(startY) + 4.0 * fogHeightDensity((startY + endY) * 0.5)
                   + fogHeightDensity(endY)) / 6.0;
    float eyeSky = smoothstep(0.0, 0.5, clamp(float(eyeBrightnessSmooth.y) / 240.0, 0.0, 1.0));
    float weather = 1.0 + max(FOG_RAIN_BOOST, 0.0) * clamp(rainStrength, 0.0, 1.0);
    float opticalDepth = max(FOG_DENSITY, 0.0) * distance * density * weather
                       * celestialEnvironmentWeight() * eyeSky;
    float transmission = exp(-clamp(opticalDepth, 0.0, 80.0));
    vec3 atmosphere = applyAuroraSky(celestialUnit(endView - startView), fogColor, fogColor);
    return mix(atmosphere, radiance, transmission);
#endif
}
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
vec3 resolveWaterOptics(vec3 nativeScene, ivec2 pixel, ivec2 size, vec3 impactNormal) {
#else
vec3 resolveWaterOptics(vec3 nativeScene, ivec2 pixel, ivec2 size) {
#endif
    // Every unsupported case keeps native transparent blending, including overlays,
    // multiple water layers, underwater views and non-water translucent materials.
    if (any(lessThanEqual(size, ivec2(0))) || any(lessThan(pixel, ivec2(0)))
        || any(greaterThanEqual(pixel, size))
        || any(notEqual(size, textureSize(colortex5, 0)))
        || any(notEqual(size, textureSize(colortex6, 0)))
        || any(notEqual(size, textureSize(colortex7, 0)))
        || any(notEqual(size, textureSize(colortex8, 0)))
        || any(notEqual(size, textureSize(colortex9, 0)))
        || any(notEqual(size, textureSize(depthtex0, 0)))
        || any(notEqual(size, textureSize(depthtex1, 0)))) return nativeScene;
    float environment = celestialEnvironmentWeight();
    if (!waterResolveScalar(environment) || environment <= 0.0
        || !waterResolveScalar(rainStrength) || !waterTraceFinite3(upPosition)
        || !waterTraceFinite3(shadowLightPosition) || !waterTraceFinite3(fogColor)) return nativeScene;
    if (max(max(abs(upPosition.x), abs(upPosition.y)), abs(upPosition.z)) <= 1e-6
        || max(max(abs(shadowLightPosition.x), abs(shadowLightPosition.y)), abs(shadowLightPosition.z)) <= 1e-6) return nativeScene;
    vec4 surface = texelFetch(colortex7, pixel, 0);
    vec4 ownership = texelFetch(colortex8, pixel, 0);
#ifdef AURORA_WATER_IMPACT_ACTIVE
    ownership = waterImpactOpticalOwner(ownership);
#endif
    float finalDepth = texelFetch(depthtex0, pixel, 0).r;
    float directShare = texelFetch(colortex9, pixel, 0).r;
    if (!waterTraceFinite4(surface) || !waterTraceFinite4(ownership)
        || abs(ownership.r * 255.0 - 1.0) > 0.002
        || any(lessThan(ownership.gb, vec2(0.0))) || any(greaterThan(ownership.gb, vec2(1.0)))
        || ownership.a != 0.0 || abs(dot(surface.xyz, surface.xyz) - 1.0) > 0.001
        || surface.a < 0.0 || surface.a >= 1.0 || !waterResolveScalar(finalDepth)
        || finalDepth < 0.0 || finalDepth >= 1.0
        || abs(surface.a - finalDepth) > 1.0 / 16777215.0
        || !waterResolveScalar(directShare) || directShare < 0.0 || directShare > 1.0) return nativeScene;
    vec3 surfaceView, bottomView, source;
    if (!waterTraceUnproject(pixel, surface.a, size, surfaceView)
        || !waterResolveSnapshot(pixel, size, source, bottomView)
        || texelFetch(colortex6, pixel, 0).r <= surface.a) return nativeScene;
    WaterParams params = waterParams();
    vec3 up = celestialUnit(upPosition);
    vec3 normal = normalize(surface.xyz);
    vec3 towardEye = celestialUnit(-surfaceView);
    float normalUp = dot(normal, up);
    float eyeUp = dot(towardEye, up);
    // The first owned transport path assumes a locally horizontal top interface.
    // Vertical waterfalls and near-tangent/underside rays remain native rendering.
    if (normalUp <= 0.65 || eyeUp <= 0.03) return nativeScene;
    vec3 worldDelta = mat3(gbufferModelViewInverse) * (surfaceView - bottomView);
    float drop = worldDelta.y * params.worldBlockMeters;
    float viewMeters = length(bottomView - surfaceView) * params.worldBlockMeters;
    if (!waterTraceFinite3(worldDelta) || !waterResolveScalar(viewMeters)
        || drop <= 0.001 || viewMeters <= 0.001 || viewMeters >= 64.0) return nativeScene;
    // Screen-border/depth-discontinuity confidence avoids replacing edge mixtures
    // by a full water solution. This is the same-ray fallback for refraction.
    vec2 edge = min(vec2(pixel) + 0.5, vec2(size - pixel) - 0.5);
    float confidence = smoothstep(0.0, 2.0, min(edge.x, edge.y))
                     * smoothstep(0.65, 0.90, normalUp) * smoothstep(0.03, 0.12, eyeUp)
                     * smoothstep(0.001, 0.03, drop) * (1.0 - smoothstep(48.0, 64.0, viewMeters));
    const ivec2 neighbors[4] = ivec2[4](ivec2(-1,0), ivec2(1,0), ivec2(0,-1), ivec2(0,1));
    // At grazing incidence a level bed can move a metre in view Z per pixel.
    // Keep the ordinary discontinuity test, but also measure world height over
    // the entire cross. One real step vetoes the alternate interpretation.
    float pathConfidence = confidence;
    float heightSpread = 0.0;
    float maxSpanSquared = 0.0;
    ivec2 stepAxis = ivec2(0);
    vec3 stepBed = bottomView;
    float stepError = 0.0;
    float stepConfidence = pathConfidence;
    for (int index = 0; index < 4; ++index) {
        ivec2 neighbor = pixel + neighbors[index];
        if (any(lessThan(neighbor, ivec2(0))) || any(greaterThanEqual(neighbor, size))) return nativeScene;
        vec3 neighborSource, neighborView;
        if (!waterResolveSnapshot(neighbor, size, neighborSource, neighborView)) return nativeScene;
        vec3 offset = neighborView - bottomView;
        float height = abs(dot(offset, up));
        heightSpread = max(heightSpread, height);
        maxSpanSquared = max(maxSpanSquared, dot(offset, offset));
        float difference = abs(neighborView.z - bottomView.z);
        float lower = max(0.25, viewMeters * 0.05);
        float upper = max(0.5, viewMeters * 0.15);
        float weight = 1.0 - smoothstep(lower, upper, difference);
        confidence *= weight;
        // Allow exactly one half/full-block jump. The other three bed taps
        // must support this side. Intersect the crossing ray with our own
        // horizontal bed plane to retain its ordinary perspective Z penalty.
        if (height > 0.49 && all(equal(stepAxis, ivec2(0)))) {
            stepAxis = neighbors[index];
            stepBed = neighborView;
            stepError = max(stepError, min(abs(height - 0.5), abs(height - 1.0)));
            float projectedZ = neighborView.z * dot(bottomView, up) / min(dot(neighborView, up), -0.001);
            stepConfidence *= 1.0 - smoothstep(lower, upper, abs(projectedZ - bottomView.z));
        } else {
            stepError = max(stepError, height);
            stepConfidence *= weight;
        }
    }
    // Fade out past the low-angle band, across sparse samples or when the
    // reconstructed heights disagree by millimetres. Never override path,
    // ownership, depth pairing or screen-edge restrictions.
    float levelBed = (1.0 - smoothstep(0.12, 0.18, eyeUp))
                   * (1.0 - smoothstep(0.002, 0.008, heightSpread))
                   * (1.0 - smoothstep(2.25, 9.0, maxSpanSquared));
    confidence = mix(confidence, pathConfidence, levelBed);
    // Separate, steep-view-only exception for submerged stairs. Both banks
    // need a second level sample and the whole cross must agree on the water.
    // Leave silhouette, sparse, grazing and multi-layer paths untouched.
    if (stepConfidence > confidence && stepError < 0.008 && any(notEqual(stepAxis, ivec2(0)))
        && min(edge.x, edge.y) >= 2.5 && normalUp >= 0.90 && eyeUp >= 0.50
        && drop >= 0.125 && viewMeters <= 48.0 && maxSpanSquared <= 3.25
        && dot(surfaceView - stepBed, up) >= 0.125
        && texelFetch(colortex8, pixel, 0).a == 0.0) {
        ivec2 farPixel = pixel + 2 * stepAxis;
        vec3 farSource, farBed;
        bool supported = waterResolveSnapshot(farPixel, size, farSource, farBed);
        vec3 span = farBed - stepBed;
        stepError = max(stepError, abs(dot(span, up)));
        if (supported && stepError < 0.008 && dot(span, span) <= 0.5625) {
            for (int i = 0; i < 5; ++i) {
                ivec2 tap = farPixel;
                if (i < 4) tap = pixel + neighbors[i];
                if (!waterTerraceWitness(tap, size, surfaceView, up, normal, stepError)) {
                    supported = false;
                    break;
                }
            }
            if (supported) confidence = mix(confidence, stepConfidence, 1.0 - smoothstep(0.002, 0.008, stepError));
        }
    }
    if (confidence <= 0.0) return nativeScene;
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
    waterDiagnosticPath=viewMeters;waterDiagnosticPathKind=1;
#endif
    float lightCosine = clamp(dot(celestialUnit(shadowLightPosition), up), 0.0, 1.0);
    float underwaterCosine = sqrt(max(1.0 - (1.0 - lightCosine * lightCosine)
                                      / (params.refractiveIndex * params.refractiveIndex), 0.0));
    float lightMeters = drop / max(underwaterCosine, 0.001);
    // The palette supplies a bounded sky source only where local skylight exists.
    vec3 skySource = vec3(0.0);
#if SKY_STYLE != 0
    skySource = auroraSkyLinear(up, fogColor) * clamp(SKY_BLEND, 0.0, 1.0) * environment;
#endif
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
    vec3 transmitted;
    if (float(WATER_CAUSTICS_STRENGTH)>0.0 && WATER_WAVES==1 && float(WATER_WAVE_STRENGTH)>0.0) {
        float causticGain = 1.0;
        if (directShare>0.0 && all(equal(textureSize(colortex1,0),size))) {
            vec4 receiver = texelFetch(colortex1,pixel,0);
            vec3 n = receiver.xyz*2.0-1.0;
            if (waterTraceFinite4(receiver) && receiver.a==1.0 && dot(n,n)>1e-12) {
                // Iris view transforms are rigid; normalize after world conversion.
                vec3 bedNormal = normalize(mat3(gbufferModelViewInverse)*normalize(n));
                vec3 lightWorld = mat3(gbufferModelViewInverse)*celestialUnit(shadowLightPosition);
                vec2 footprintX,footprintY;
                if(waterCausticPixelFootprint(bottomView,size,gbufferProjection,gbufferProjectionInverse,
                    gbufferModelViewInverse,footprintX,footprintY)) {
                    causticGain = waterShadowCausticGain(viewToPlayerPosition(surfaceView),
                        viewToPlayerPosition(bottomView),bedNormal,lightWorld,directShare,footprintX,footprintY);
                }
            }
        }
        transmitted = waterTransportRadiance(source, directShare, viewMeters, lightMeters,
                                                 ownership.g, ownership.b, skySource, causticGain);
    } else {
        transmitted = waterTransportRadiance(source, directShare, viewMeters, lightMeters,
                                             ownership.g, ownership.b, skySource);
    }
#else
    vec3 transmitted = waterTransportRadiance(source, directShare, viewMeters, lightMeters,
                                             ownership.g, ownership.b, skySource);
#endif
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    if (any(notEqual(impactNormal, vec3(0.0)))) normal = impactNormal;
#endif
#if WATER_REFRACTION > 0
    transmitted = applyWaterRefractionTransport(transmitted,surfaceView,up,normal,
                                                lightCosine,ownership.gb,skySource);
#endif
    vec3 reflectedDirection = reflect(-towardEye, normal);
    float reflectedAbove = smoothstep(-0.10, 0.0, dot(reflectedDirection, up));
#if defined(AURORA_WATER_RIBBON_REFLECTION_ACTIVE) || defined(AURORA_WATER_SKY_GLOW_ACTIVE)
    // The sky renderer already fades its emission with visibility and SKY_BLEND.
    // Keep the interface reflectance separate so each fade is applied once.
    float interfaceReflectance = clamp(WATER_REFLECTION_STRENGTH, 0.0, 1.0)
                               * waterTransportFresnel(dot(normal, towardEye));
    float reflectionWeight = interfaceReflectance * environment;
#else
    float reflectionWeight = clamp(WATER_REFLECTION_STRENGTH, 0.0, 1.0)
                           * waterTransportFresnel(dot(normal, towardEye)) * environment;
#endif
    vec3 resolved = transmitted;
#if SKY_STYLE != 0
    float skyWeight = reflectionWeight * ownership.b * reflectedAbove * clamp(SKY_BLEND, 0.0, 1.0);
    if (skyWeight > 0.0) resolved = mix(transmitted, auroraSkyLinear(reflectedDirection, fogColor), skyWeight);
#endif
    // A missing sky/scene source releases its energy to transmission. A scene hit
    // needs no skylight, and attenuates its own air path before the camera path.
    if (reflectionWeight > 0.0 && reflectedAbove > 0.0) {
        ivec2 hitPixel;
        vec3 hitView, hitRGB;
        float hitDistance, hitConfidence;
        int steps, outcome;
        bool hit = traceWaterSceneClassified(surfaceView + up * 0.01, reflectedDirection,
                            hitPixel, hitView, hitRGB, hitDistance, hitConfidence, steps, outcome);
#ifdef AURORA_WATER_LAKE_ACTIVE
        float lakeWeight;
        if (hit && waterLakeSubmergedHit(surfaceView, surfaceView + up * 0.01,
                                         reflectedDirection, hitPixel, hitView, lakeWeight)) {
            if (lakeWeight >= 1.0) {
                hit = false;
                outcome = WATER_TRACE_OCCLUDED;
            } else if (lakeWeight > 0.0) {
                hitConfidence *= 1.0 - lakeWeight;
            }
        }
#endif
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
#if WATER_SCREEN_REFLECTIONS != 0
        waterDiagnosticReflection=outcome;
        if(hit)waterDiagnosticReflection=WATER_TRACE_INVALID; // q must also be usable below.
#endif
#endif
#if defined(AURORA_WATER_RIBBON_REFLECTION_ACTIVE) || defined(AURORA_WATER_SKY_GLOW_ACTIVE) || defined(AURORA_WATER_CLOUD_CAPTURE)
        // Even a low-confidence scene hit takes priority over the analytic sky.
        if (outcome == WATER_TRACE_UNRESOLVED && skyWeight > 0.0) {
#if defined(AURORA_WATER_RIBBON_REFLECTION_ACTIVE) || defined(AURORA_WATER_SKY_GLOW_ACTIVE)
            float reflectedSkyShare = interfaceReflectance * ownership.b * reflectedAbove;
#endif
#ifdef AURORA_WATER_SKY_GLOW_ACTIVE
            // Broad atmospheric light from the same mirror direction as the sky.
            // The surface glint has its own roughness, shadow and light direction.
            resolved += applyCelestialGlow(reflectedDirection, vec3(0.0)) * reflectedSkyShare;
#endif
#ifdef AURORA_WATER_RIBBON_REFLECTION_ACTIVE
#if WATER_AURORA_FILTER == 1
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
            vec3 capturedRay = reflect(-towardEye, normalize(surface.xyz));
            vec3 ribbons = waterFilteredRibbon(capturedRay, pixel, size, ownership, surfaceView,
                                               surface.a, up, reflectedDirection);
#else
            vec3 ribbons = waterFilteredRibbon(reflectedDirection, pixel, size, ownership, surfaceView, surface.a, up);
#endif
#else
            vec3 ribbons = applyNightAurora(reflectedDirection, vec3(0.0));
#endif
            resolved += ribbons * reflectedSkyShare;
#endif
#ifdef AURORA_WATER_CLOUD_CAPTURE
            vec3 cloudSource, cloudView;
            float opacity;
            if (sampleReflectedCloud(surfaceView, reflectedDirection, up, size, cloudSource, opacity, cloudView)) {
                vec3 cloudLight = waterReflectedAtmosphere(cloudSource, surfaceView, cloudView);
                resolved = mix(resolved, mix(transmitted, cloudLight, skyWeight), opacity);
            }
#endif
        }
#endif
        // A known opaque intersection or malformed source cannot reveal sky.
        // Missing off-screen/range information remains an explicitly approximate fallback.
        if (outcome == WATER_TRACE_HIT || outcome == WATER_TRACE_OCCLUDED || outcome == WATER_TRACE_INVALID)
            resolved = transmitted;
        if (hit) {
            // A valid W1 pair can still contain unresolved early transparent color.
            // M1's negative share sentinel rejects that source for reflections too.
            float reflectedShare = texelFetch(colortex9, hitPixel, 0).r;
            if (waterResolveScalar(reflectedShare) && reflectedShare >= 0.0 && reflectedShare <= 1.0) {
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
                waterDiagnosticReflection=WATER_TRACE_HIT;waterDiagnosticConfidence=hitConfidence;
#endif
                vec3 filteredRadiance = waterFilteredReflectionRadiance(hitPixel, hitView, hitRGB);
                vec3 segmentRadiance = waterReflectedAtmosphere(filteredRadiance, surfaceView, hitView);
#if WATER_SCREEN_REFLECTIONS != 0
                // Fade only the final sliver before the downward trace cutoff.
                // Keep genuine low-bank hits and never reopen sky behind a hit.
                float sceneFacing = smoothstep(-0.10, -0.08, dot(reflectedDirection, up));
                float sceneWeight = reflectionWeight * sceneFacing * sceneFacing;
                resolved = mix(resolved, mix(transmitted, segmentRadiance, sceneWeight), hitConfidence);
#else
                resolved = mix(resolved, mix(transmitted, segmentRadiance, reflectionWeight), hitConfidence);
#endif
            }
        }
    }
    // W1 is pre-atmosphere: replace with one fresh surface-to-camera fog evaluation.
    // Native fallback already has its own fog, so only then mix complete solutions.
    resolved = applyAtmosphericFog(resolved, surfaceView);
    if (!waterTraceFinite3(resolved) || any(lessThan(resolved, vec3(0.0)))
        || any(greaterThan(resolved, vec3(65504.0)))) return nativeScene;
    return mix(nativeScene, resolved, clamp(confidence, 0.0, 1.0));
}
#endif
#endif
