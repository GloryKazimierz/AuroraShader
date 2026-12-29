#ifndef AURORA_WATER_LAKE_EXIT_INCLUDED
#define AURORA_WATER_LAKE_EXIT_INCLUDED

// The two light samples straddle either diagonal of a unit square.
// Demand complementary IDs from exact-grid triangles. Never extend
// a single interior point to a whole tile.
bool waterLakeWholeTop(ivec2 cell, float height, ivec2 size) {
    uint first = 0u;
    float level = height;
    for (int side = 0; side < 2; ++side) {
        vec2 xz = vec2(cell) + vec2(side == 0 ? 0.25 : 0.75, 0.5) - cameraPositionFract.xz;
        vec3 coord, actual;
        if (!waterLakeProject(vec3(xz.x, height, xz.y), coord)) return false;
        ivec2 pixel = ivec2(floor(coord.xy * vec2(size)));
        uint id;
        if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size)) ||
            !waterLakeReadTriangle(pixel, size, id, actual) || id < 8u || id > 11u ||
            abs(actual.y - height) >= 0.00025 || abs(actual.y - level) >= 0.00025 ||
            any(greaterThan(abs(actual.xz - xz), vec2(0.35))) ||
            !waterLakeTriangleContains(actual.xz, xz, id & 7u)) return false;
        if (side == 1) return (first ^ id) == 3u;
        first = id;
        level = actual.y;
    }
    return false;
}

// A single centre sample near the horizon may be several blocks nearer
// than the cap over the receiver. Use only measured contradictions here.
// Missing light data, roofs and unlit caves retain the screen result.
bool waterLakeScreenExtent(vec3 start, vec3 observed, vec3 planeEnd) {
    vec3 p = viewToPlayerPosition(start);
    vec3 q = viewToPlayerPosition(planeEnd);
    vec3 witness = viewToPlayerPosition(observed);
    vec2 path = q.xz - p.xz;
    float span = length(path);
    if (!(span > 0.5)) return true;
    float gap = dot(q.xz - witness.xz, path) / span;
    if (!(gap > 0.5) || abs(q.y - p.y) >= 0.00025) return true;

    ivec2 size = textureSize(waterLakeTopMap, 0);
    if (any(lessThan(size, ivec2(2))) || any(notEqual(size,textureSize(shadowtex0,0))) ||
        any(notEqual(size,textureSize(shadowtex1,0)))) return true;
    vec3 anchor;
    if (!waterLakeProject(witness, anchor) || !(waterLakeApertureMargin(anchor,size) > 1.5)) return true;
    ivec2 nearest = ivec2(floor(anchor.xy * vec2(size)));
    uint id;
    vec3 actual;
    if (any(lessThan(nearest,ivec2(0))) || any(greaterThanEqual(nearest,size)) ||
        !waterLakeReadTriangle(nearest,size,id,actual) || id < 8u || id > 11u ||
        abs(actual.y - p.y) >= 0.00025 ||
        any(greaterThan(abs(actual.xz - witness.xz), vec2(0.35)))) return true;

    // A far endpoint can fall outside the crop while a closer dry
    // stretch is visible. Check each probe against the light aperture.
    if (abs(shadowProjection[2][3]) > 1e-6 ||
        abs(shadowProjection[3][3] - 1.0) > 1e-6) return true;
    vec4 clip = shadowProjection * (shadowModelView * vec4(q,1.0));
    if (!waterTraceFinite4(clip) || abs(clip.w - 1.0) > 1e-5) return true;
    vec3 cap = clip.xyz * 0.5 + 0.5;
    // The light projection is orthographic. Walk back along the actual
    // reflected path, not from the off-axis pixel centre. Stop at the
    // first confirmed break. Unknown texels cannot establish a break.
    mat4 inverseLight = shadowModelViewInverse * shadowProjectionInverse;
    float vertical = -2.0 * inverseLight[2].y;
    if (!(vertical > 0.2 * length(2.0 * inverseLight[2].xyz))) return true;
    vec3 coordStart;
    if (!waterLakeProject(p,coordStart)) return true;
    vec3 stepUV = (coordStart - cap) / span;
    for (int i = 0; i < 8; ++i) {
        float back = float(i) * 0.75;
        if (back >= min(span,gap)) break;
        vec3 at = cap + back * stepUV;
        if (any(lessThanEqual(at, vec3(0.0))) || any(greaterThanEqual(at, vec3(1.0)))) continue;
        vec2 screen = at.xy * vec2(size) - 0.5;
        ivec2 first = ivec2(floor(screen));
        if (any(lessThan(first,ivec2(0))) || any(greaterThanEqual(first+1,size))) continue;
        bool open = true;
        for (int k = 0; k < 4; ++k) {
            ivec2 pixel = first + ivec2(k%2,k/2);
            if (texelFetch(waterLakeTopMap,pixel,0).r != 0.0) {
                open = false;
                break;
            }
            float front = texelFetch(shadowtex0,pixel,0).r;
            vec2 offset = (vec2(pixel) - screen) * 2.0 / vec2(size);
            float drop = (front - at.z) * vertical
                       - dot(offset,vec2(inverseLight[0].y,inverseLight[1].y));
            if (!(front > 0.0 && front < 1.0 && drop > 0.08) ||
                front != texelFetch(shadowtex1,pixel,0).r) {
                open = false;
                break;
            }
        }
        // Apply the stable light aperture to the measured break, which
        // can be several metres closer than an unsupported far endpoint.
        if (open && waterLakeApertureMargin(at,size) > 1.5) return false;
    }
    return true;
}

// Near the horizon the last screen cell can contain the projected
// endpoint even though the centre ray reaches a farther submerged
// obstacle before the water plane. This includes shallow rising rays.
bool waterLakeHorizonCell(ivec2 pixel, ivec2 size, vec3 planeEnd, vec3 up) {
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size)) ||
        any(notEqual(texelFetch(colortex7, pixel, 0), vec4(0.0))) ||
        any(notEqual(texelFetch(colortex8, pixel, 0), vec4(0.0)))) return false;
    float depth = texelFetch(depthtex1, pixel, 0).r;
    vec3 obstacle;
    // Deferred clears early layer counts but keeps their negative
    // reliability code. Require a clean opaque snapshot behind the gap.
    float share = texelFetch(colortex9, pixel, 0).r;
    if (!(depth > 0.0 && depth < 1.0 && share >= 0.0 && share <= 1.0) ||
        texelFetch(depthtex0, pixel, 0).r != depth ||
        texelFetch(colortex6, pixel, 0).r != depth ||
        texelFetch(colortex5, pixel, 0).a != 1.0 ||
        !waterTraceUnproject(pixel, depth, size, obstacle) || obstacle.z >= planeEnd.z - 0.01 ||
        !(dot(planeEnd - obstacle, up) > 0.00025))
        return false;

    return true;
}

bool waterLakeExitHorizon(vec3 start, vec3 planeEnd) {
    ivec2 mapSize = textureSize(waterLakeTopMap, 0);
    if (any(lessThan(mapSize, ivec2(2))) || any(notEqual(mapSize, textureSize(shadowtex0, 0))) ||
        any(notEqual(mapSize, textureSize(shadowtex1, 0)))) return false;
    vec3 p = viewToPlayerPosition(start), q = viewToPlayerPosition(planeEnd);
    vec3 coord;
    if (!(abs(p.y - q.y) < 0.00025) ||
        !waterLakeProject(p, coord) || !(waterLakeApertureMargin(coord, mapSize) > 1.5) ||
        !waterLakeProject(q, coord) || !(waterLakeApertureMargin(coord, mapSize) > 1.5)) return false;

    // One missing pixel can span many metres. Walk the whole projected
    // segment in the block grid. Reject ambiguous corners, partial tops,
    // mismatched depths and out-of-budget walks. Keep coordinates local.
    vec2 a = p.xz + cameraPositionFract.xz, b = q.xz + cameraPositionFract.xz;
    vec2 edge = min(min(fract(a), 1.0-fract(a)), min(fract(b), 1.0-fract(b)));
    if (!(min(edge.x, edge.y) > 0.0002)) return false;
    ivec2 cell = ivec2(floor(a)), last = ivec2(floor(b));
    ivec2 span = abs(last - cell);
    if (span.x + span.y >= 24) return false;
    vec2 delta = b - a;
    ivec2 stepDir = ivec2(sign(delta));
    for (int i = 0; i < 24; ++i) {
        if (!waterLakeWholeTop(cell, p.y, mapSize)) return false;
        if (all(equal(cell, last))) return true;
        vec2 next = vec2(2.0);
        for (int axis = 0; axis < 2; ++axis) {
            if (cell[axis] == last[axis]) continue;
            float boundary = float(cell[axis] + (stepDir[axis] > 0 ? 1 : 0));
            next[axis] = (boundary - a[axis]) / delta[axis];
        }
        if (max(next.x, next.y) < 2.0 &&
            abs(next.x - next.y) * min(abs(delta.x), abs(delta.y)) <= 0.0002) return false;
        int axis = next.x < next.y ? 0 : 1;
        cell[axis] += stepDir[axis];
    }
    return false;
}
#endif
