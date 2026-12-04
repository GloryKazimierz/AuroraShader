#ifndef AURORA_WATER_RIBBON_FILTER_INCLUDED
#define AURORA_WATER_RIBBON_FILTER_INCLUDED

// Reconstruct the reflected incident ray at another pixel of the same visible
// sheet. The depth stored with the normal must still be the frontmost depth.
bool waterRibbonNeighbor(ivec2 pixel, ivec2 size, vec4 owner, vec3 centerView,
                         vec3 up, out vec3 ray, out float depth) {
    vec4 surface = texelFetch(colortex7, pixel, 0);
    vec4 otherOwner = texelFetch(colortex8, pixel, 0);
#ifdef AURORA_WATER_IMPACT_ACTIVE
    otherOwner = waterImpactOpticalOwner(otherOwner);
#endif
    depth = surface.a;
    float front = texelFetch(depthtex0, pixel, 0).r;
    if (any(notEqual(otherOwner, owner)) || !waterTraceFinite4(surface)
        || abs(dot(surface.xyz, surface.xyz) - 1.0) > 0.001
        || depth < 0.0 || depth >= 1.0 || isnan(front) || isinf(front)
        || front < 0.0 || front >= 1.0 || abs(front - depth) > 1.0 / 16777215.0) return false;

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

bool waterRibbonAxis(ivec2 pixel, ivec2 axis, ivec2 size, vec4 owner, vec3 centerView,
                     float depth, vec3 up, vec3 centerRay, out vec3 tangent) {
    vec3 minusRay, plusRay;
    float minusDepth, plusDepth;
    if (!waterRibbonNeighbor(pixel - axis, size, owner, centerView, up, minusRay, minusDepth)
        || !waterRibbonNeighbor(pixel + axis, size, owner, centerView, up, plusRay, plusDepth)) return false;
    // Window depth is affine across a projected plane, including a sloping
    // river. Do not extrapolate a footprint across a crease or layer jump.
    if (abs((plusDepth - depth) + (minusDepth - depth)) > 4.0 / 16777215.0) return false;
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

vec3 waterFilteredRibbon(vec3 ray, ivec2 pixel, ivec2 size, vec4 owner,
                         vec3 surfaceView, float depth, vec3 up
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
                         , vec3 opticalRay
#endif
) {
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    vec3 point = applyNightAurora(opticalRay, vec3(0.0));
#else
    vec3 point = applyNightAurora(ray, vec3(0.0));
#endif
    // Preserve the visible sky's support, including full daylight and rain.
    // No material/depth reads are needed where its emission is zero.
    if (all(equal(point, vec3(0.0))) || any(lessThan(pixel, ivec2(1)))
        || any(greaterThanEqual(pixel, size - ivec2(1)))) return point;
    vec3 dx, dy;
    if (!waterRibbonAxis(pixel, ivec2(1,0), size, owner, surfaceView, depth, up, ray, dx)
        || !waterRibbonAxis(pixel, ivec2(0,1), size, owner, surfaceView, depth, up, ray, dy)) return point;

#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    // Neighbor normals belong to the captured surface. Rotate its measured footprint
    // along the shortest arc to the optical reflection. The slope cap keeps the two
    // unit rays within six degrees. Subtracting the rays makes zero tilt exactly neutral.
    vec3 rotation = (ray + opticalRay) / (1.0 + dot(ray, opticalRay));
    vec3 shift = opticalRay - ray;
    dx -= rotation * dot(dx, shift);
    dy -= rotation * dot(dy, shift);
    ray = opticalRay;
#endif
    // Tangent lengths approximate radians for these small angular footprints.
    // Blend in from 0.5 to 1 degree. Fade out beyond 6 degrees, where four
    // samples no longer resolve a large spread, and fully bypass at 8 degrees.
    float width = max(length(dx), length(dy));
    float amount = smoothstep(0.0087265, 0.017452, width) * (1.0 - smoothstep(0.10453, 0.13917, width));
    if (amount <= 0.0) return point;
    // Two Gauss-Legendre nodes per axis over the pixel's [-0.5,0.5] support.
    vec3 a = (dx + dy) * 0.288675135;
    vec3 b = (dx - dy) * 0.288675135;
    vec3 mean = 0.25 * (applyNightAurora(ray + a, vec3(0.0)) + applyNightAurora(ray - a, vec3(0.0))
                       + applyNightAurora(ray + b, vec3(0.0)) + applyNightAurora(ray - b, vec3(0.0)));
    return mix(point, mean, amount);
}
#endif
