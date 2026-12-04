#ifndef AURORA_WATER_RIBBON_FILTER_INCLUDED
#define AURORA_WATER_RIBBON_FILTER_INCLUDED

// Reconstruct the reflected incident ray at another pixel of the same visible
// sheet. The depth stored with the normal must still be the frontmost depth.
bool waterRibbonNeighbor(ivec2 pixel, ivec2 size, vec4 surface, vec3 centerView,
                         vec3 up, out vec3 ray) {
    float depth = surface.a;
    if (!waterTraceFinite4(surface) || abs(dot(surface.xyz, surface.xyz) - 1.0) > 0.001
        || depth < 0.0 || depth >= 1.0) return false;

    vec3 view;
    if (!waterTraceUnproject(pixel, depth, size, view)) return false;
    vec3 offset = view - centerView;
    float rise = dot(offset, up);
    // Captured top faces have geometric N.up >= .95 before wave perturbation.
    // Reject a vertical step, allowing the slope of an actual flowing top.
    if (abs(rise) > 0.025 + 0.33 * length(offset - rise * up)) return false;
    vec3 normal = normalize(surface.xyz);
    vec3 incident = celestialUnit(view);
    if (dot(normal, up) <= 0.65 || dot(incident, normal) >= 0.0) return false;
    ray = reflect(incident, normal);
    return true;
}

bool waterRibbonAxis(ivec2 pixel, ivec2 axis, ivec2 size, vec4 minusSurface, vec4 plusSurface,
                     vec3 centerView, float depth, vec3 up, vec3 centerRay, out vec3 tangent) {
    vec3 minusRay, plusRay;
    if (!waterRibbonNeighbor(pixel - axis, size, minusSurface, centerView, up, minusRay)
        || !waterRibbonNeighbor(pixel + axis, size, plusSurface, centerView, up, plusRay)) return false;
    // Window depth is affine across a projected plane, including a sloping
    // river. Do not extrapolate a footprint across a crease or layer jump.
    if (abs((plusSurface.a - depth) + (minusSurface.a - depth)) > 4.0 / 16777215.0) return false;
    vec3 forward = plusRay - centerRay;
    vec3 backward = centerRay - minusRay;
    vec3 curvature = forward - backward;
    // A one-sided change in normal is not a continuous within-pixel slope.
    // .00873 is about half a degree on the unit sphere.
    if (dot(curvature, curvature) > max(0.00007616, 0.64 * max(dot(forward, forward),
                                                               dot(backward, backward)))) return false;
    tangent = 0.5 * (forward + backward);
    tangent -= dot(tangent, centerRay) * centerRay;
    return true;
}

bool waterRibbonOwned(ivec2 pixel, vec4 owner, float depth) {
    float front = texelFetch(depthtex0, pixel, 0).r;
    return all(equal(texelFetch(colortex8, pixel, 0), owner)) && front >= 0.0 && front < 1.0
           && abs(front - depth) <= 1.0 / 16777215.0;
}

// For standard perspective, unprojected XYZ is independent of window depth
// before dividing by W. Its Z is constant across the image. This bounds the
// central difference of the incident unit rays by one image-plane pixel / |Z|.
// Reflection adds at most |Nplus - Nminus| to that bound after dividing by two.
// Thus a sufficiently small bound can only select the original point sample.
bool waterRibbonDefinitelyNarrow(ivec2 size, vec3 normalDifferenceX, vec3 normalDifferenceY) {
    mat4 inverseProjection = gbufferProjectionInverse;
    if (any(notEqual(inverseProjection[2].xyz, vec3(0.0))) || inverseProjection[0].z != 0.0
        || inverseProjection[1].z != 0.0 || abs(inverseProjection[3].z) <= 1e-6) return false;
    float incidentBound = 2.0 * max(length(inverseProjection[0].xy) / float(size.x),
                                    length(inverseProjection[1].xy) / float(size.y)) / abs(inverseProjection[3].z);
    float remaining = 0.0085 - incidentBound; // Margin below the 0.0087265 blend threshold.
    float rawNormalChord2 = max(dot(normalDifferenceX, normalDifferenceX),
                                dot(normalDifferenceY, normalDifferenceY));
    // Accepted capture normals have squared length >= .999 before normalization.
    return remaining > 0.0 && rawNormalChord2 < 0.999 * remaining * remaining;
}

vec3 waterFilteredRibbon(vec3 ray, ivec2 pixel, ivec2 size, vec4 owner,
                         vec3 surfaceView, float depth, vec3 up) {
    vec3 point = applyNightAurora(ray, vec3(0.0));
    // Preserve the visible sky's support, including full daylight and rain.
    // No material/depth reads are needed where its emission is zero.
    if (all(equal(point, vec3(0.0))) || any(lessThan(pixel, ivec2(1)))
        || any(greaterThanEqual(pixel, size - ivec2(1)))) return point;
    const ivec2 x = ivec2(1,0), y = ivec2(0,1);
    vec4 left = texelFetch(colortex7, pixel - x, 0), right = texelFetch(colortex7, pixel + x, 0);
    vec4 bottom = texelFetch(colortex7, pixel - y, 0), top = texelFetch(colortex7, pixel + y, 0);
    if (waterRibbonDefinitelyNarrow(size, right.xyz - left.xyz, top.xyz - bottom.xyz)) return point;
    vec3 dx, dy;
    if (!waterRibbonAxis(pixel, x, size, left, right, surfaceView, depth, up, ray, dx)
        || !waterRibbonAxis(pixel, y, size, bottom, top, surfaceView, depth, up, ray, dy)) return point;

    // Tangent lengths approximate radians for these small angular footprints.
    // Blend in from 0.5 to 1 degree. Fade out beyond 6 degrees, where four
    // samples no longer resolve a large spread, and fully bypass at 8 degrees.
    float width = max(length(dx), length(dy));
    float amount = smoothstep(0.0087265, 0.017452, width) * (1.0 - smoothstep(0.10453, 0.13917, width));
    if (amount <= 0.0) return point;
    // Ownership is required only when a pixel will actually use its footprint.
    if (!waterRibbonOwned(pixel - x, owner, left.a) || !waterRibbonOwned(pixel + x, owner, right.a)
        || !waterRibbonOwned(pixel - y, owner, bottom.a) || !waterRibbonOwned(pixel + y, owner, top.a)) return point;
    // Two Gauss-Legendre nodes per axis over the pixel's [-0.5,0.5] support.
    vec3 a = (dx + dy) * 0.288675135;
    vec3 b = (dx - dy) * 0.288675135;
    vec3 mean = 0.25 * (applyNightAurora(ray + a, vec3(0.0)) + applyNightAurora(ray - a, vec3(0.0))
                       + applyNightAurora(ray + b, vec3(0.0)) + applyNightAurora(ray - b, vec3(0.0)));
    return mix(point, mean, amount);
}
#endif
