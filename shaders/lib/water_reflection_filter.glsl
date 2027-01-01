#ifndef AURORA_WATER_REFLECTION_FILTER_INCLUDED
#define AURORA_WATER_REFLECTION_FILTER_INCLUDED
#include "/lib/water_screen_reflection.glsl"
uniform sampler2D colortex9;

// 1 = paired scene, 0 = outside the screen or a fully cleared sky
// record, -1 = untrusted. A missing color with opaque depth stays unsafe.
int waterReflectionSample(ivec2 pixel, ivec2 size, out vec3 point, out vec3 radiance, out float sampleDepth) {
    sampleDepth = 1.0;
    point = vec3(0.0);
    radiance = vec3(0.0);
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size))) return 0;
    vec4 sampleColor = texelFetch(colortex5, pixel, 0);
    sampleDepth = texelFetch(colortex6, pixel, 0).r;
    float share = texelFetch(colortex9, pixel, 0).r;
    float rawDepth = texelFetch(depthtex1, pixel, 0).r;
    if (all(equal(sampleColor, vec4(0.0))) && sampleDepth == 1.0
        && rawDepth == 1.0 && share == -1.0) return 0;
    if (!waterTraceFinite4(sampleColor) || sampleColor.a != 1.0
        || any(lessThan(sampleColor.rgb, vec3(0.0))) || any(greaterThan(sampleColor.rgb, vec3(65504.0)))
        || isnan(sampleDepth) || isinf(sampleDepth) || sampleDepth < 0.0 || sampleDepth >= 1.0
        || sampleDepth != rawDepth
        || isnan(share) || isinf(share) || share < 0.0 || share > 1.0) return -1;
    if (!waterTraceUnproject(pixel, sampleDepth, size, point)) return -1;
    radiance = sampleColor.rgb;
    return 1;
}
bool waterReflectionGeometricNormal(vec3 point, vec3 left, vec3 right,
                                    vec3 down, vec3 up, ivec4 support, out vec3 normal) {
    normal = vec3(0.0);
    // All available tangent pairs must agree. At a single open edge the
    // intact axis still supplies two tangents for detecting a crease.
    vec3 tangentsX[2] = vec3[2](point - left, right - point);
    vec3 tangentsY[2] = vec3[2](point - down, up - point);
    // A long depth jump along the lone inward tangent can hide a
    // second jump from the normal test. On a plane, a pixel row still
    // lifts to a straight line in view space, even under perspective.
    if (support.x * support.y == 0) {
        if (!(dot(normalize(tangentsY[0]), normalize(tangentsY[1])) >= 0.99)) return false;
    }
    if (support.z * support.w == 0) {
        if (!(dot(normalize(tangentsX[0]), normalize(tangentsX[1])) >= 0.99)) return false;
    }
    if (support.x == 0) tangentsX[0] = tangentsX[1];
    if (support.y == 0) tangentsX[1] = tangentsX[0];
    if (support.z == 0) tangentsY[0] = tangentsY[1];
    if (support.w == 0) tangentsY[1] = tangentsY[0];
    for (int y = 0; y < 2; ++y) {
        for (int x = 0; x < 2; ++x) {
            vec3 crossNormal = cross(tangentsX[x], tangentsY[y]);
            float scale = max(max(abs(crossNormal.x), abs(crossNormal.y)), abs(crossNormal.z));
            if (!waterTraceFinite3(crossNormal) || scale <= 1e-12) return false;
            vec3 candidate = normalize(crossNormal / scale);
            if (!waterTraceFinite3(candidate)) return false;
            if (x == 0 && y == 0) normal = candidate;
            else if (dot(normal, candidate) < 0.99) return false;
        }
    }
    return true;
}
void waterReflectionAccumulate(vec3 point, vec3 radiance, vec3 center, vec3 normal,
                               float tolerance, float weight, inout vec3 sum,
                               inout float totalWeight) {
    float planeDistance = abs(dot(point - center, normal));
    if (weight <= 0.0 || planeDistance >= tolerance) return;
    weight *= 1.0 - smoothstep(tolerance * 0.5, tolerance, planeDistance);
    sum += radiance * weight;
    totalWeight += weight;
}
vec3 waterFilteredReflectionRadiance(ivec2 hitPixel, vec3 hitView, vec3 nearestRadiance) {
    ivec2 size = textureSize(colortex6, 0);
    if (any(lessThan(size, ivec2(3))) || any(notEqual(size, textureSize(colortex5, 0)))
        || any(notEqual(size, textureSize(colortex9, 0)))
        || any(notEqual(size, textureSize(depthtex1, 0)))) return nearestRadiance;
    vec2 screen;
    vec3 q;
    float reciprocalW;
    if (!waterTraceProject(hitView, size, screen, q, reciprocalW)
        || any(notEqual(ivec2(floor(screen)), hitPixel))) return nearestRadiance;
    // Cache the center and four axial controls. The optional diagonal below is
    // the only extra read: at most SIX records /24 explicit texture fetches.
    // No mip chain, temporal history, large arrays or per-tap normal re-fetches.
    vec3 center, centerRGB, left, leftRGB, right, rightRGB, down, downRGB, up, upRGB;
    float zCenter, zLeft, zRight, zDown, zUp;
    if (waterReflectionSample(hitPixel, size, center, centerRGB, zCenter) != 1) return nearestRadiance;
    ivec4 support;
    support.x = waterReflectionSample(hitPixel + ivec2(-1,0), size, left, leftRGB, zLeft);
    support.y = waterReflectionSample(hitPixel + ivec2(1,0), size, right, rightRGB, zRight);
    support.z = waterReflectionSample(hitPixel + ivec2(0,-1), size, down, downRGB, zDown);
    support.w = waterReflectionSample(hitPixel + ivec2(0,1), size, up, upRGB, zUp);
    if (support.x + support.y + support.z + support.w < 3) return nearestRadiance;
    // At grazing angles distant, unrelated surfaces can have nearly
    // parallel tangents. On a true plane, window depth is affine in
    // pixel coordinates. Allow eight D24 quanta for rounding and setup.
    const float depthTolerance = 8.0 / 16777215.0;
    bool edgeX = support.x * support.y == 1 && abs((zLeft - zCenter) + (zRight - zCenter)) > depthTolerance;
    bool edgeY = support.z * support.w == 1 && abs((zDown - zCenter) + (zUp - zCenter)) > depthTolerance;
    if (edgeX || edgeY) {
        // A post beside a window breaks depth across the frame, not along it.
        // Require five trusted records and a single clear depth outlier.
        // A corner, two-sided step or ambiguous crease keeps the nearest hit.
        if (edgeX == edgeY || support.x * support.y * support.z * support.w != 1)
            return nearestRadiance;
        vec2 jump = abs((edgeX ? vec2(zLeft,zRight) : vec2(zDown,zUp)) - zCenter);
        if (max(jump.x,jump.y) <= 4.0 * min(jump.x,jump.y)) return nearestRadiance;
        // Reuse the silhouette test, including its intact tangent check.
        // Excluding the outlier disables both cross-edge and diagonal colour.
        ivec2 keep = jump.x > jump.y ? ivec2(0,1) : ivec2(1,0);
        if (edgeX) support.xy = keep;
        else support.zw = keep;
    }
    vec3 normal;
    if (!waterReflectionGeometricNormal(center, left, right, down, up, support, normal)) return nearestRadiance;
    // Unit-pixel radiance footprint. This is not a solved roughness/highlight lobe.
    vec2 offset = screen - (vec2(hitPixel) + 0.5);
    ivec2 side = ivec2(offset.x < 0.0 ? -1 : 1, offset.y < 0.0 ? -1 : 1);
    // Filter parallel to a silhouette, never toward or across its gap.
    // The missing axis contributes no color and disables the diagonal tap.
    vec2 fraction = abs(offset) * vec2(support.x * support.y, support.z * support.w);
    float tolerance = clamp(-center.z * 0.0005, 0.025, 0.15);
    vec3 sum = vec3(0.0);
    float totalWeight = 0.0;
    waterReflectionAccumulate(center, centerRGB, center, normal, tolerance,
        (1.0 - fraction.x) * (1.0 - fraction.y), sum, totalWeight);
    waterReflectionAccumulate(side.x < 0 ? left : right, side.x < 0 ? leftRGB : rightRGB,
        center, normal, tolerance, fraction.x * (1.0 - fraction.y), sum, totalWeight);
    waterReflectionAccumulate(side.y < 0 ? down : up, side.y < 0 ? downRGB : upRGB,
        center, normal, tolerance, (1.0 - fraction.x) * fraction.y, sum, totalWeight);
    if (fraction.x * fraction.y > 0.0) {
        vec3 diagonal, diagonalRGB;
        float zDiagonal;
        float zX = side.x < 0 ? zLeft : zRight;
        float zY = side.y < 0 ? zDown : zUp;
        if (waterReflectionSample(hitPixel + side, size, diagonal, diagonalRGB, zDiagonal) == 1
            && abs((zDiagonal - zX) - (zY - zCenter)) <= depthTolerance)
            waterReflectionAccumulate(diagonal, diagonalRGB, center, normal, tolerance,
                fraction.x * fraction.y, sum, totalWeight);
    }
    if (totalWeight <= 1e-6) return nearestRadiance;
    vec3 filtered = sum / totalWeight;
    if (!waterTraceFinite3(filtered)) return nearestRadiance;
    return clamp(filtered, vec3(0.0), vec3(65504.0));
}
#endif
