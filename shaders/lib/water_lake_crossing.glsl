#ifndef AURORA_WATER_LAKE_CROSSING_INCLUDED
#define AURORA_WATER_LAKE_CROSSING_INCLUDED
#include "/lib/water_shadow_bindings.glsl"
#include "/lib/camera_anchor.glsl"
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
uniform sampler2D shadowcolor1;
#define waterLakeTopMap shadowcolor1
#else
#define waterLakeTopMap shadowcolor0
#endif

bool waterLakeProject(vec3 player, out vec3 coord) {
    vec4 clip = shadowProjection * (shadowModelView * vec4(player, 1.0));
    if (!waterTraceFinite4(clip) || clip.w <= 0.0) return false;
    coord = clip.xyz / clip.w * 0.5 + 0.5;
    return all(greaterThan(coord, vec3(0.0))) && all(lessThan(coord, vec3(1.0)));
}

// Distances in metres across the orthographic light aperture. Reserve room
// for the four nearest samples and the complementary triangle's cell interior.
// The eye-centred margin is continuous: Iris uses signed remainder followed by
// subtraction of one, giving up to 3 metres per negative world axis. Check the
// observed light translation before applying the eye-centred margin. A crop with
// a different centre keeps its own measured aperture.
float waterLakeApertureMargin(vec3 coord, ivec2 size) {
    vec3 span = 2.0 * vec3(length(shadowProjectionInverse[0].xyz),
                           length(shadowProjectionInverse[1].xyz),
                           length(shadowProjectionInverse[2].xyz));
    vec2 inset = 0.5 / vec2(size);
    vec3 physical = (min(coord, 1.0 - coord) - vec3(inset, 0.0)) * span;
    vec2 projectedOffset = (shadowProjection * vec4(shadowModelView[3].xy, 0.0, 0.0)).xy * 0.5;
    vec2 eyeUV = coord.xy - projectedOffset;
    vec2 eyeMargin = (min(eyeUV, 1.0 - eyeUV) - inset) * span.xy;
    // Match Iris's cast to float before its signed remainder. This world value
    // only identifies the light-grid convention; intersections stay camera-relative.
    vec3 eye = vec3(cameraPositionInt) + cameraPositionFract;
    vec3 offset = sign(eye) * mod(abs(eye), vec3(2.0)) - 1.0;
    vec2 residual = shadowModelView[3].xy - (mat3(shadowModelView) * offset).xy;
    float matched = 1.0 - smoothstep(0.02, 0.50, max(abs(residual.x), abs(residual.y)));
    float actualMargin = min(physical.x, min(physical.y, physical.z));
    // sqrt(3)*3=5.1962 m bounds the translation along any rotated light axis.
    float stableMargin = min(actualMargin, min(eyeMargin.x, eyeMargin.y) - 5.25);
    return mix(actualMargin, stableMargin, matched);
}

// A signed-byte midpoint of 31 can put a real corner up to 1/64 m from
// its nominal cell boundary. Diagonal equations involve BOTH axes. Add room
// for depth reconstruction and only certify the interior of the actual triangle.
bool waterLakeTriangleContains(vec2 witness, vec2 target, uint missing) {
    if (missing >= 4u) return false;
    vec2 w = witness + cameraPositionFract.xz;
    vec2 t = target + cameraPositionFract.xz;
    if (any(notEqual(floor(w), floor(t)))) return false;
    vec2 wf = fract(w), tf = fract(t);
    vec2 edge = min(min(wf, 1.0 - wf), min(tf, 1.0 - tf));
    if (min(edge.x, edge.y) <= 0.020) return false;
    vec2 side = missing == 0u || missing == 3u
              ? vec2(wf.x + wf.y - 1.0, tf.x + tf.y - 1.0)
              : vec2(wf.y - wf.x, tf.y - tf.x);
    if (missing == 2u || missing == 3u) side = -side;
    return min(side.x, side.y) > 0.036;
}

// The R32F identity must match the current light depth before its triangle or
// world position can be trusted. Opaque overwrites and unknown layers reject.
bool waterLakeReadTriangle(ivec2 pixel, ivec2 size, out uint id, out vec3 actual) {
    uint code = floatBitsToUint(texelFetch(waterLakeTopMap, pixel, 0).r);
    if ((code & 0xf0000000u) != 0x20000000u || (code & 7u) > 4u) return false;
    id = (code & 7u) | ((code >> 24u) & 8u);
    float captured = float((code >> 3u) & 0x00ffffffu) / 16777215.0;
    float front = texelFetch(shadowtex0, pixel, 0).r;
    float solid = texelFetch(shadowtex1, pixel, 0).r;
    if (!(front > 0.0 && front < 1.0 && abs(captured - front) <= 1.5 / 16777215.0 &&
          solid > front && solid <= 1.0)) return false;
    vec2 uv = (vec2(pixel) + 0.5) / vec2(size);
    vec4 h = shadowProjectionInverse * vec4(uv * 2.0 - 1.0, front * 2.0 - 1.0, 1.0);
    if (!waterTraceFinite4(h) || abs(h.w) < 1e-6) return false;
    actual = (shadowModelViewInverse * vec4(h.xyz / h.w, 1.0)).xyz;
    return waterTraceFinite3(actual);
}

// Four texel centers near a block corner may all miss the other triangle.
// Query its interior only when that SAME tile already has one precise face.
// Its own class, height, grid coordinates and actual complementary ID must match.
bool waterLakeObservedMate(ivec2 cell, uint bits, float waterY, ivec2 size) {
    uint missing;
    vec2 inside;
    if (bits == 1u) { missing = 3u; inside = vec2(0.22, 0.30); }
    else if (bits == 8u) { missing = 0u; inside = vec2(0.78, 0.70); }
    else if (bits == 2u) { missing = 2u; inside = vec2(0.76, 0.27); }
    else if (bits == 4u) { missing = 1u; inside = vec2(0.24, 0.73); }
    else return false;
    vec2 horizontal = vec2(cell) + inside - cameraPositionFract.xz;
    vec3 point = vec3(horizontal.x, waterY, horizontal.y);
    vec3 coordinate;
    if (!waterLakeProject(point, coordinate)) return false;
    ivec2 pixel = ivec2(floor(coordinate.xy * vec2(size)));
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size))) return false;
    uint id;
    vec3 actual;
    if (!waterLakeReadTriangle(pixel, size, id, actual) || id != (8u | missing) ||
        abs(actual.y - waterY) >= 0.00025 ||
        any(greaterThan(abs(actual.xz - horizontal), vec2(0.35)))) return false;
    // The nearest light texel must really fall in this tile and triangle interior.
    return all(equal(ivec2(floor(actual.xz + cameraPositionFract.xz)), cell)) &&
           waterLakeTriangleContains(actual.xz, horizontal, missing);
}

// Test the entire box joining the estimated and measured intersection. Grid
// triangles have one internal diagonal. Both complementary triangles cover the
// whole tile; otherwise a single observed triangle must contain its box slice.
bool waterLakePreciseUnion(vec2 estimate, vec2 solved, vec2 witnesses[4], uint ids[4],
                           float waterY, ivec2 size) {
    vec2 a = min(estimate, solved) + cameraPositionFract.xz - 0.0002;
    vec2 b = max(estimate, solved) + cameraPositionFract.xz + 0.0002;
    ivec2 first = ivec2(floor(a)), last = ivec2(floor(b));
    if (any(greaterThan(last - first, ivec2(1)))) return false;
    for (int z = 0; z < 2; ++z) for (int x = 0; x < 2; ++x) {
        ivec2 cell = first + ivec2(x, z);
        if (any(greaterThan(cell, last))) continue;
        uint bits = 0u;
        for (int i = 0; i < 4; ++i) {
            if ((ids[i] & 8u) == 0u || (ids[i] & 7u) >= 4u) continue;
            vec2 grid = witnesses[i] + cameraPositionFract.xz;
            vec2 f = fract(grid);
            // A D24 reconstruction almost exactly on a border cannot name its cell.
            if (any(lessThan(min(f, 1.0 - f), vec2(0.0001)))) continue;
            if (all(equal(ivec2(floor(grid)), cell))) bits |= 1u << (ids[i] & 7u);
        }
        if ((bits & 9u) == 9u || (bits & 6u) == 6u) continue;
        vec2 low = max(vec2(0.0), a - vec2(cell));
        vec2 high = min(vec2(1.0), b - vec2(cell));
        if ((bits & 1u) != 0u && low.x + low.y > 1.0001) continue;
        if ((bits & 2u) != 0u && low.y - high.x > 0.0001) continue;
        if ((bits & 4u) != 0u && low.x - high.y > 0.0001) continue;
        if ((bits & 8u) != 0u && high.x + high.y < 0.9999) continue;
        if (!waterLakeObservedMate(cell, bits, waterY, size)) return false;
    }
    return true;
}

// Record four adjacent observations, including any certificates proven by
// the original primitive's vertex lanes. A finite ray crossing and the bed
// cap each require a witness that actually covers the queried position.
bool waterLakeCap(vec3 cap, ivec2 size, vec2 lateralPerY, out float markedY, out float margin) {
    markedY = 0.0;
    vec3 coord;
    if (!waterLakeProject(cap, coord)) return false;
    margin = waterLakeApertureMargin(coord, size);
    ivec2 first = ivec2(floor(coord.xy * vec2(size) - 0.5));
    if (any(lessThan(first, ivec2(0))) || any(greaterThanEqual(first + 1, size))) return false;
    vec2 positions[4];
    uint cornerIDs[4];
    float minY = 1e30, maxY = -1e30;
    for (int i = 0; i < 4; ++i) {
        ivec2 pixel = first + ivec2(i % 2, i / 2);
        vec3 actual;
        if (!waterLakeReadTriangle(pixel, size, cornerIDs[i], actual)) return false;
        if (abs(actual.y - cap.y) > 0.004) return false;
        // Very low sun can make one texel span several fluid blocks.
        if (any(greaterThan(abs(actual.xz - cap.xz), vec2(0.35)))) return false;
        markedY += 0.25 * actual.y;
        minY = min(minY, actual.y); maxY = max(maxY, actual.y);
        positions[i] = actual.xz;
    }
    // The verified height may shift the crossing on a nearly tangent ray.
    // Prove the actual corrected point, not just the initial horizontal guess.
    vec2 corrected = cap.xz + (markedY - cap.y) * lateralPerY;
    for (int i = 0; i < 4; ++i) {
        if (waterLakeTriangleContains(positions[i], cap.xz, cornerIDs[i] & 7u) &&
            waterLakeTriangleContains(positions[i], corrected, cornerIDs[i] & 7u)) return true;
    }
    // Only coplanar neighbors with unit-grid vertices may close an internal seam.
    return maxY - minY < 0.00025 && waterLakePreciseUnion(cap.xz, corrected, positions, cornerIDs, markedY, size);
}

// The opaque boundary of a full water voxel needs a different certificate
// from a submerged slab. Bound camera D24 uncertainty before accepting a
// millimetre-sensitive receiver. Four surrounding W1 samples must reconstruct
// the same flat bed, including both axes of the depth-derived geometric normal.
bool waterLakeFloorReceiver(ivec2 hit, ivec2 size, float floorY, vec3 originView, vec3 rayView,
                            float planeTravel) {
    if (planeTravel <= 0.0 || planeTravel > 64.0 ||
        any(lessThan(hit, ivec2(1))) || any(greaterThanEqual(hit + 1, size))) return false;
    vec2 pixel;
    vec3 weighted;
    float invW;
    if (!waterTraceProject(originView + planeTravel * rayView, size, pixel, weighted, invW) ||
        any(notEqual(ivec2(floor(pixel)), hit))) return false;
    const ivec2 offsets[5] = ivec2[5](ivec2(0), ivec2(-1,0), ivec2(1,0), ivec2(0,-1), ivec2(0,1));
    vec3 samples[5];
    for (int i = 0; i < 5; ++i) {
        ivec2 screen = hit + offsets[i];
        float depth = texelFetch(colortex6, screen, 0).r;
        if (!(depth > 0.0 && depth < 1.0) || texelFetch(depthtex1, screen, 0).r != depth) return false;
        vec3 view;
        if (!waterTraceUnproject(screen, depth, size, view)) return false;
        samples[i] = viewToPlayerPosition(view);
        if (abs(samples[i].y - floorY) > 0.00025) return false;
        if (i == 0) {
            vec3 nearView, farView;
            const float error = 1.5 / 16777215.0;
            if (!waterTraceUnproject(screen, depth-error, size, nearView) ||
                !waterTraceUnproject(screen, depth+error, size, farView) ||
                max(abs(viewToPlayerPosition(nearView).y-floorY),
                    abs(viewToPlayerPosition(farView).y-floorY)) > 0.00035) return false;
        }
    }
    vec3 geometric = cross(samples[2] - samples[1], samples[4] - samples[3]);
    return waterTraceFinite3(geometric) && abs(geometric.y) > 1e-8 &&
           max(abs(geometric.x), abs(geometric.z)) < abs(geometric.y) * 0.002;
}

// All four actual light-depth samples must land on this integer bed. An
// interpolated depth alone cannot distinguish a millimetre gap or stair edge.
bool waterLakeExactFloor(ivec2 first, ivec2 size, vec4 depths, float floorY) {
    mat4 toPlayer = shadowModelViewInverse * shadowProjectionInverse;
    for (int i = 0; i < 4; ++i) {
        vec2 uv = (vec2(first + ivec2(i % 2, i / 2)) + 0.5) / vec2(size);
        vec4 world = toPlayer * vec4(2.0*uv-1.0, 2.0*depths[i]-1.0, 1.0);
        if (!waterTraceFinite4(world) || abs(world.w) < 1e-6 ||
            abs(world.y / world.w - floorY) > 0.00025) return false;
    }
    return true;
}

// Locate the real opaque W1 point, not just a position inside its SSR tolerance.
// A directly observed intervening roof/deck makes endpoint occupancy unknown.
bool waterLakeOpenBed(vec3 point, ivec2 size, out float margin, bool exactFloor, float floorY) {
    vec3 coord;
    if (!waterLakeProject(point, coord)) return false;
    margin = waterLakeApertureMargin(coord, size);
    // Shadow depth is affine across a planar receiver in the pack's orthographic map.
    if (abs(shadowProjection[2][3]) > 1e-6 || abs(shadowProjection[3][3] - 1.0) > 1e-6) return false;
    vec2 screen = coord.xy * vec2(size) - 0.5;
    ivec2 first = ivec2(floor(screen));
    if (any(lessThan(first, ivec2(0))) || any(greaterThanEqual(first + 1, size))) return false;
    vec4 depths = vec4(texelFetch(shadowtex1, first, 0).r,
                       texelFetch(shadowtex1, first + ivec2(1, 0), 0).r,
                       texelFetch(shadowtex1, first + ivec2(0, 1), 0).r,
                       texelFetch(shadowtex1, first + 1, 0).r);
    if (!waterTraceFinite4(depths) || any(lessThanEqual(depths, vec4(0.0))) ||
        any(greaterThanEqual(depths, vec4(1.0)))) return false;
    if (exactFloor && !waterLakeExactFloor(first, size, depths, floorY)) return false;
    float depthMeters = 2.0 * length((shadowModelViewInverse * shadowProjectionInverse[2]).xyz);
    vec2 f = fract(screen);
    float expected = mix(mix(depths.x, depths.y, f.x), mix(depths.z, depths.w, f.x), f.y);
    if (!(depthMeters > 0.0 && abs(expected - coord.z) * depthMeters < 0.012 &&
          abs(depths.x + depths.w - depths.y - depths.z) * depthMeters < 0.012 &&
          (max(max(depths.x, depths.y), max(depths.z, depths.w)) -
           min(min(depths.x, depths.y), min(depths.z, depths.w))) * depthMeters < 0.35)) return false;
    return true;
}

bool waterLakeSubmergedHit(vec3 surfaceView, vec3 biasedView, vec3 rayView,
                           ivec2 hitPixel, vec3 hitView, out float lakeWeight) {
    lakeWeight = 0.0;
    vec3 surface = viewToPlayerPosition(surfaceView);
    vec3 origin = viewToPlayerPosition(biasedView);
    vec3 ray = mat3(gbufferModelViewInverse) * rayView;
    vec3 candidate = viewToPlayerPosition(hitView);
    float startHeight = origin.y - surface.y;
    if (!(startHeight > 0.004 && ray.y < -0.0005 && candidate.y < surface.y - 0.025)) return false;
    vec3 actualView;
    ivec2 viewSize = textureSize(colortex6, 0);
    if (!waterTraceUnproject(hitPixel, texelFetch(colortex6, hitPixel, 0).r, viewSize, actualView)) return false;
    vec3 bed = viewToPlayerPosition(actualView);
    // Only a visible receiver immediately inside THIS top fluid voxel qualifies.
    // The writer checks that the true top lies above its own cell's midpoint.
    float floorY = floor(surface.y + cameraPositionFract.y - 0.01) - cameraPositionFract.y;
    if (!(bed.y < surface.y - 0.025)) return false;
    bool exactFloor = !(bed.y > floorY + 0.02 && candidate.y > floorY + 0.02);
    if (exactFloor) {
        if (abs(bed.y - floorY) > 0.00025 || abs(candidate.y - floorY) > 0.06) return false;
        float planeTravel = (floorY - origin.y) / ray.y;
        if (!waterLakeFloorReceiver(hitPixel, viewSize, floorY, biasedView, rayView, planeTravel)) return false;
    }
    float crossT = -startHeight / ray.y;
    float endT = dot(candidate - origin, ray);
    if (!(crossT > 0.0 && crossT + 0.02 < endT)) return false;
    ivec2 size = textureSize(waterLakeTopMap, 0);
    if (any(lessThan(size, ivec2(2))) || any(notEqual(size, textureSize(shadowtex0, 0))) ||
        any(notEqual(size, textureSize(shadowtex1, 0)))) return false;
    vec3 atCrossing = origin + crossT * ray;
    float top, endTop, crossingMargin, capMargin, bedMargin;
    if (!waterLakeCap(atCrossing, size, ray.xz / ray.y, top, crossingMargin)) return false;
    // Intersect the measured face before the real hit with a positive air-side start.
    float verifiedT = (top - origin.y) / ray.y;
    if (!(origin.y - top > 0.004 && verifiedT > 0.0 && verifiedT + 0.02 < endT &&
          abs(verifiedT - crossT) < 0.02)) return false;
    if (!waterLakeCap(vec3(bed.x, surface.y, bed.z), size, vec2(0.0), endTop, capMargin) ||
        abs(endTop - top) > 0.004 || !waterLakeOpenBed(bed, size, bedMargin, exactFloor, floorY)) return false;
    lakeWeight = smoothstep(1.5, 8.5, min(crossingMargin, min(capMargin, bedMargin)));
    return true;
}
#endif
