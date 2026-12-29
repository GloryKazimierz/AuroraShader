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

// At the horizon a projected endpoint can be above water while the
// centre of its last screen pixel looks below it. There is no exit at
// that centre. Only the independent light view can fill this exact gap.
bool waterLakeExitHorizon(ivec2 pixel, ivec2 size, vec3 start, vec3 planeEnd, vec3 up) {
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size)) ||
        any(notEqual(texelFetch(colortex7, pixel, 0), vec4(0.0))) ||
        any(notEqual(texelFetch(colortex8, pixel, 0), vec4(0.0)))) return false;
    float depth = texelFetch(depthtex1, pixel, 0).r;
    vec3 center, obstacle;
    // Deferred clears early layer counts but keeps their negative
    // reliability code. Require a clean opaque snapshot behind the gap.
    float share = texelFetch(colortex9, pixel, 0).r;
    if (!(depth > 0.0 && depth < 1.0 && share >= 0.0 && share <= 1.0) ||
        texelFetch(depthtex0, pixel, 0).r != depth ||
        texelFetch(colortex6, pixel, 0).r != depth ||
        texelFetch(colortex5, pixel, 0).a != 1.0 ||
        !waterTraceUnproject(pixel, 0.5, size, center) || dot(center, up) >= 0.0 ||
        !waterTraceUnproject(pixel, depth, size, obstacle) || obstacle.z >= planeEnd.z - 0.01)
        return false;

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
