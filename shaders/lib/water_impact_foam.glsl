#ifndef AURORA_WATER_IMPACT_FOAM_INCLUDED
#define AURORA_WATER_IMPACT_FOAM_INCLUDED

#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
#include "/lib/water_impact_ripple.glsl"
#endif
#ifdef AURORA_WATER_IMPACT_TEMPORAL_ACTIVE
// Use geometric evidence across all phases of the ripples and the aerated seam.
bool waterHasMovingImpact = false;
#endif

// Each query is a candidate WORLD point. Project it, then unproject the actual
// visible texel. Agreement in screen XY alone cannot show a physical join.
bool waterImpactSample(vec3 expectedView, ivec2 size, vec2 outward, bool sheet,
                       out vec3 error, out float height) {
    vec2 screen;
    vec3 weighted;
    float reciprocal;
    if (!waterTraceProject(expectedView, size, screen, weighted, reciprocal)
        || any(lessThan(screen, vec2(0.0))) || any(greaterThanEqual(screen, vec2(size)))) return false;
    ivec2 pixel = ivec2(floor(screen));
    vec4 tag = texelFetch(colortex8, pixel, 0);
    float wantedByte = sheet ? 254.0 : 1.0;
    if (abs(tag.r * 255.0 - wantedByte) > 0.002 || tag.a != 0.0) return false;
    vec4 data = texelFetch(colortex7, pixel, 0);
    float front = texelFetch(depthtex0, pixel, 0).r;
    if (!waterTraceFinite4(data) || !(front >= 0.0 && front < 1.0)
        || data.a < 0.0 || data.a >= 1.0 || abs(front - data.a) > 1.0 / 16777215.0) return false;
    height = data.y;
    if (sheet) {
        // 254 regular top layers can also sum to byte 254. Only the sheet has
        // the doubled cardinal normal payload and a height within its own block.
        if (data.xz != 2.0 * outward || height < 0.0 || height > 1.0) return false;
    } else if (abs(dot(data.xyz, data.xyz) - 1.0) > 0.001
               || dot(data.xyz, celestialUnit(upPosition)) <= 0.65) return false;
    vec3 actual;
    if (!waterTraceUnproject(pixel, data.a, size, actual)) return false;
    error = mat3(gbufferModelViewInverse) * (actual - expectedView);
    return dot(error, error) <= 0.038 * 0.038;
}

// A solid strip or translucent overlay can occupy the gap between the two
// flanking samples. Test the screen texel at the join itself as well.
bool waterImpactLipVisible(vec3 edge, ivec2 size) {
    vec4 clip = gbufferProjection * vec4(edge, 1.0);
    if (!waterTraceFinite4(clip) || clip.w <= 1e-6) return false;
    vec2 uv = clip.xy / clip.w * 0.5 + 0.5;
    if (any(lessThan(uv, vec2(0))) || any(greaterThanEqual(uv, vec2(1)))) return false;
    ivec2 pixel = ivec2(uv * vec2(size));
    vec4 tag = texelFetch(colortex8, pixel, 0);
    if (tag.a != 0.0) return false;
    int layers = int(round(tag.r * 255.0));
    if (layers != 1 && layers != 254 && layers != 0) return false;
    float depth = texelFetch(depthtex0, pixel, 0).r;
    if (layers == 0) {
        // A subpixel vanilla mesh inset can expose the bed through the lip.
        // Only a background behind the projected edge can satisfy this case.
        return depth > clip.z / clip.w * 0.5 + 0.5;
    }
    vec4 data = texelFetch(colortex7, pixel, 0);
    if (!waterTraceFinite4(data) || !(depth >= 0.0 && depth < 1.0)
        || abs(depth - data.a) > 1.0 / 16777215.0) return false;
    // A foreground water strip can have valid ownership and agree with its
    // own depth while hiding the join. Locate this sample on the join in 3D.
    vec3 actual;
    if (!waterTraceUnproject(pixel, depth, size, actual)) return false;
    vec3 offset = mat3(gbufferModelViewInverse) * (actual - edge);
    return dot(offset, offset) <= 0.060 * 0.060;
}

float waterImpactCoverage(vec3 viewPoint, vec3 playerPoint, ivec2 size,
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
                          vec2 dx, vec2 dy, vec2 worldPhase, bool foamLit, out vec2 opticalSlope) {
#else
                          vec2 dx, vec2 dy, vec2 worldPhase) {
#endif
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    opticalSlope = vec2(0.0);
#endif
    float footprint = max(length(dx), length(dy));
    if (isEyeInWater != 0 || footprint >= 0.045 || !waterFoamFinite3(cameraPositionFract))
        return 0.0;
    // Relative to the integer camera anchor, so block boundaries remain precise
    // on either side of zero and near the Minecraft world border.
    vec3 grid = cameraPositionFract + playerPoint;
    float rise = floor(grid.y + 0.5) - grid.y;
    if (abs(rise) > 0.15) return 0.0;
    vec2 distanceToPlane = fract(grid.xz + 0.5) - 0.5;
    mat3 worldToView = transpose(mat3(gbufferModelViewInverse));
    float coverage = 0.0;
    for (int axis = 0; axis < 2; ++axis) {
        float across = abs(distanceToPlane[axis]);
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
        if (across >= 0.46 || abs(rise) > 0.015 + 0.33 * across) continue;
#else
        if (across >= 0.36 || abs(rise) > 0.015 + 0.33 * across) continue;
#endif
        vec2 outward = vec2(0.0);
        outward[axis] = distanceToPlane[axis] >= 0.0 ? 1.0 : -1.0;
        vec2 offset = -across * outward;
        vec3 edge = viewPoint + worldToView * vec3(offset.x, rise, offset.y);
        vec3 up = worldToView[1];
        vec3 error;
        float height;
        // Iris truncates the signed midpoint to a byte. A Sodium bottom
        // inset by 1 mm decodes to 1/64 m; this tolerance only applies
        // to the nominal base. The observed physical edge is tested below.
        const float baseTolerance = 1.0 / 64.0 + 0.001;
        // Most pool pixels exit on the first owner fetch. Two independent
        // samples must agree on the nominal bottom and exterior face.
        // The captured side triangle must include a bottom vertex within one
        // packed midpoint unit of the cell base. Its first visible witness can
        // then sit far enough from the lip for different camera angles to resolve.
        if (!waterImpactSample(edge + up * 0.052, size, outward, true, error, height)
            || abs(dot(error.xz, outward)) > 0.008 || abs(0.052 + error.y - height) > baseTolerance) continue;
        if (!waterImpactSample(edge + up * 0.21, size, outward, true, error, height)
            || abs(dot(error.xz, outward)) > 0.008 || abs(0.21 + error.y - height) > baseTolerance) continue;

        vec3 away = worldToView * vec3(outward.x, 0.0, outward.y);
        // At the very lip the pool can slope down from the shared corner.
        if (!waterImpactSample(edge + away * 0.032, size, outward, false, error, height)
            || abs(error.y) > 0.015 || abs(dot(error.xz, outward)) > 0.030) continue;
        if (!waterImpactLipVisible(edge, size)) continue;
        // Reject a visible break between this receiver and the lip.
        if (across > 0.09 && !waterImpactSample(mix(edge, viewPoint, 0.5), size,
                                                outward, false, error, height)) continue;

#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
#ifdef AURORA_WATER_IMPACT_TEMPORAL_ACTIVE
        if (across > 0.025 && across < 0.46) waterHasMovingImpact = true;
#endif
        opticalSlope += waterImpactRippleGradient(across, outward, worldPhase, dx, dy,
            frameTimeCounter * float(WATER_WAVE_SPEED));
#endif
#if WATER_FOAM > 0 && WATER_IMPACT_FOAM == 1
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
        // The geometric disturbance reaches farther than the illuminated, aerated strip.
        if (!foamLit || across >= 0.36) continue;
#endif
#ifdef AURORA_WATER_IMPACT_TEMPORAL_ACTIVE
        // Foam moves even in the calm first 2.5 cm and with optical ripples off.
        waterHasMovingImpact = true;
#endif
        // A dense aerated seam opens into travelling, broken bands. Integer
        // cycles per 128-block tile keep the variation continuous at wrap.
        vec2 tangent = outward.yx;
        float along = dot(tangent, worldPhase);
        float time = frameTimeCounter * float(WATER_WAVE_SPEED);
        float bend = sin(6.2831853 * (along * (191.0 / 128.0) - time * 0.5));
        float band = 0.5 + 0.5 * cos(6.2831853 * (across * 5.0 - time * 1.5) + 1.4 * bend);
        // Clear pockets open between clusters of entrained air. Carry them
        // away from the lip at the same 0.3 m/s as the broader wave bands.
        float travel = across - 0.30 * time;
        float u = 6.2831853 * (along * (825.0 / 128.0) + 2.0 * travel) + 1.25 * bend;
        float v = 6.2831853 * (9.0 * travel - along * (221.0 / 128.0)) + 0.8 * sin(u);
        float pocket = smoothstep(0.48, 1.34, cos(u) + cos(v));
        float filigree = 1.0 - mix(0.22, pocket, 1.0 - smoothstep(0.015, 0.040, footprint));
        float envelope = 1.0 - smoothstep(0.035, 0.36, across);
        float seam = 0.22 * (1.0 - smoothstep(0.01, 0.065, across));
        float amount = envelope * (seam + (0.14 + 0.35 * band) * filigree);
        coverage = max(coverage, amount);
#endif
    }
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    opticalSlope *= 1.0 - smoothstep(0.020, 0.045, footprint);
    opticalSlope *= 0.045 / max(0.045, length(opticalSlope));
#endif
    return coverage * (1.0 - smoothstep(0.020, 0.045, footprint));
}
#endif
