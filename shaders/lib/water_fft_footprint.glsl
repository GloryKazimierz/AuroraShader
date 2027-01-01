#ifndef AURORA_WATER_FFT_FOOTPRINT_INCLUDED
#define AURORA_WATER_FFT_FOOTPRINT_INCLUDED
// Width of one pixel on a horizontal interface. The projected half-pixel
// vectors at center depth are u and v. For either vector s, intersecting
// the rays P +/- s with the plane through P gives (P +/- s)/(1 +/- s.y/P.y).
// Subtract analytically so two far-away world positions never cancel.
bool waterFftCenteredFootprint(vec3 viewPoint, vec2 size, out vec2 dx, out vec2 dy) {
    dx = vec2(0.0);
    dy = vec2(0.0);
#ifndef AURORA_WATER_FFT_ACTIVE
    // Zero analytic wave height keeps the old interaction footprint
    // and the one-sided horizon rejection in the glint pass.
    if (WATER_WAVE_STRENGTH <= 0.0) return false;
#endif
    mat4 p = gbufferProjectionInverse;
    // Perspective, including jitter and off-axis crops. Orthographic and
    // oblique near planes keep the caller's existing footprint. Matrix
    // inversion can leave roundoff in structurally zero entries.
    const float tolerance = 1e-7;
    if (any(lessThanEqual(size, vec2(0.0))) || !(viewPoint.z < 0.0)
        || any(greaterThan(abs(p[0].zw), vec2(tolerance)))
        || any(greaterThan(abs(p[1].zw), vec2(tolerance)))
        || any(greaterThan(abs(p[2].xyz), vec3(tolerance))) || !(abs(p[2].w) > 1e-6)
        || !(p[3].z < -1e-6)) return false;
    mat3 rotation = mat3(gbufferModelViewInverse);
    vec3 center = rotation * viewPoint;
    if (!(abs(center.y) > 1e-5)) return false;
    vec2 scale = (viewPoint.z / p[3].z) / size;
    vec3 u = rotation * p[0].xyz * scale.x;
    vec3 v = rotation * p[1].xyz * scale.y;
    vec2 q = vec2(u.y, v.y) / center.y;
    if (any(greaterThanEqual(abs(q), vec2(0.99999)))) return false;
    vec2 span = 2.0 / (1.0 - q * q);
    dx = (u.xz - center.xz * q.x) * span.x;
    dy = (v.xz - center.xz * q.y) * span.y;
    return waterWaveFootprintValid(dx, dy);
}
#endif
