#ifndef AURORA_WATER_CLOUD_REFLECTION_INCLUDED
#define AURORA_WATER_CLOUD_REFLECTION_INCLUDED
// Read a post-deferred cloud record from the current frame. Source RGB is
// scene-linear and has no camera-path fog. A nonzero later owner rejects it.
// Native cells carry their local X/Z codes in the same record. Zero means unknown.
bool cloudDecodeRecord(vec4 owner, vec4 source, bool needInterior, out vec4 cloud, out float depth, out vec2 cell) {
    cell = vec2(0.0);
    cloud = vec4(0.0);
    depth = 1.0;
    if (any(notEqual(owner, vec4(0.0))) || !waterTraceFinite4(source)
        || source.b >= -1.0 || source.a >= 0.0) return false;
#ifdef AURORA_NATIVE_CLOUD_CELLS
    if (source.a <= -2048.0) return false;
#else
    if (source.a <= -1.0) return false;
#endif
#ifdef AURORA_NATIVE_CLOUD_QUADS
    bool fullPixel = source.r <= -1.0;
    if (needInterior && !fullPixel) return false;
    if (fullPixel) source.r = -source.r - 1.0;
#endif
#ifdef AURORA_NATIVE_CLOUD_CELLS
    cell = floor(source.rg * 0.5);
    if (any(lessThan(cell, vec2(0.0))) || any(greaterThan(cell, vec2(254.0)))) return false;
    source.rg -= 2.0 * cell;
#endif
    float bits = -source.b - 1.0;
    if (bits > 16777215.0 || bits != floor(bits)) return false;
    float opacityByte = floor(bits / 65536.0);
    float blueCode = bits - opacityByte * 65536.0;
    if (opacityByte < 1.0 || opacityByte > 255.0 || source.r < 0.0 || source.g < 0.0
        || source.r > 65504.0 || source.g > 65504.0) return false;
    cloud = vec4(source.rg, blueCode / 32767.5, opacityByte / 255.0);
    depth = -source.a;
    return true;
}

bool cloudRayRecord(ivec2 pixel, bool needInterior, out vec4 cloud, out float depth, out vec2 cell) {
    return cloudDecodeRecord(texelFetch(colortex8, pixel, 0), texelFetch(colortex7, pixel, 0),
                             needInterior, cloud, depth, cell);
}

bool cloudRayRecord(ivec2 pixel, bool needInterior, out vec4 cloud, out float depth) {
    vec2 unusedCell;
    return cloudRayRecord(pixel, needInterior, cloud, depth, unusedCell);
}

// Native records measure camera-relative height. Portable records use window depth.
bool cloudObservedPosition(ivec2 pixel, float measured, ivec2 size, vec3 up, out vec3 view) {
#ifdef AURORA_NATIVE_CLOUD_CELLS
    // Intersect a camera ray with the measured plane. Depth24 near the far plane
    // is too coarse to recover centimetre-scale cloud boundaries.
    if (!waterTraceUnproject(pixel, 0.5, size, view)) return false;
    float dy = dot(view, up);
    if (!(dy > 1.e-6)) return false;
    view *= measured / dy;
    return waterTraceFinite3(view);
#else
    return waterTraceUnproject(pixel, measured, size, view);
#endif
}

#ifdef AURORA_NATIVE_CLOUD_CELLS
// A late opaque draw can reset ownership to zero over an empty scene.
// Check the final depth too, both at the direction and at the projected hit.
bool cloudOpenSky(ivec2 pixel, vec4 owner, vec4 data) {
    return all(equal(data, vec4(0.0, 0.0, 0.0, -4096.0)))
        && all(equal(owner, vec4(0.0))) && texelFetch(depthtex0, pixel, 0).r == 1.0;
}

// Late opaque geometry may clear ownership. Be conservative if the extra
// evidence would come from behind a real depth or an occupied W1 sample.
bool cloudRetryUncovered(ivec2 pixel) {
    return texelFetch(depthtex0, pixel, 0).r == 1.0 && texelFetch(colortex5, pixel, 0).a == 0.0;
}

bool cloudObservedCell(ivec2 q, ivec2 containing, ivec2 size, vec3 up, vec3 target,
                       float planeY, bool borrowed, out vec4 rgba) {
    if (any(lessThan(containing, ivec2(0))) || any(greaterThanEqual(containing, size))) return false;
    vec4 owner = texelFetch(colortex8, containing, 0);
    if (any(notEqual(owner, vec4(0.0))) || texelFetch(colortex5, containing, 0).a != 0.0) return false;
    // A projected pixel can straddle a cloud edge. A clear pixel center
    // permits a geometric test against an adjacent measured cell. Missing
    // data or a covered pixel cannot give this permission.
    vec4 data = texelFetch(colortex7, containing, 0);
    bool allowRetry = false;
    if (!cloudOpenSky(containing, owner, data)) {
        vec4 targetSource;
        float targetPlane;
        vec2 targetCell;
        if (!cloudDecodeRecord(owner, data, false, targetSource, targetPlane, targetCell)
            || abs(targetPlane - planeY) > 0.002) return false;
        allowRetry = borrowed && all(greaterThanEqual(targetCell, vec2(1.0)));
    }

    // A measured origin has sub-texel rounding error. Only an interior hit
    // rejected by the inset can request another measurement of the same cell.
    float bestInset = 0.0;
    ivec2 bestPixel = ivec2(0);
    vec2 bestPosition = vec2(0.0);
    vec4 bestSource = vec4(0.0);
    for (int i = 0; i < 5; ++i) {
        ivec2 pixel = q + ivec2(i % 2, i / 2);
        if (i == 4) {
            if (!allowRetry || bestInset <= 0.0) break;
            if (!cloudRetryUncovered(containing) || !cloudRetryUncovered(bestPixel)) return false;
            // The vertical neighbor samples a different distance along the
            // plane at grazing angles. Continue outward from the best tap.
            pixel = bestPixel + ivec2(0, bestPixel.y == q.y ? -1 : 1);
        }
        if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, size))) continue;
        vec2 cell;
        float measured;
        vec3 source;
        if (!cloudRayRecord(pixel, false, rgba, measured, cell) ||
            any(lessThan(cell, vec2(1.0))) || abs(measured - planeY) > 0.002 ||
            !cloudObservedPosition(pixel, measured, size, up, source)) continue;
        vec2 delta = (mat3(gbufferModelViewInverse) * (target - source)).xz;
        vec2 position = (cell - 1.0) * (12.0 / 253.0) + delta;
        if (i == 4) {
            // Two origin estimates must agree within their combined insets.
            if (!cloudRetryUncovered(pixel) || any(greaterThanEqual(abs(position - bestPosition), vec2(0.09))) ||
                any(greaterThan(abs(rgba - bestSource), vec4(0.002)))) return false;
        }
        // Round the decoded rectangle inward by half one byte step and by the
        // allowed face-size and transform errors. Never bridge an unseen cell.
        if (all(greaterThan(position, vec2(0.045))) && all(lessThan(position, vec2(11.955)))) return true;
        if (allowRetry && i < 4) {
            vec2 room = min(position, vec2(12.0) - position);
            float inset = min(room.x, room.y);
            if (inset > bestInset) {
                bestInset = inset;
                bestPixel = pixel;
                bestPosition = position;
                bestSource = rgba;
            }
        }
    }
    return false;
}
#endif

bool cloudRayTaps(ivec2 q, ivec2 containingPixel, ivec2 size, vec3 up, float planeY, out vec4 rgba) {
    vec3 positions[4];
    vec4 colors[4];
    for (int i=0; i<4; ++i) {
        ivec2 px=q+ivec2(i%2,i/2);
        if (any(lessThan(px,ivec2(0))) || any(greaterThanEqual(px,size))) return false;
        float depth;
        if (!cloudRayRecord(px,all(equal(px,containingPixel)),colors[i],depth) || !cloudObservedPosition(px,depth,size,up,positions[i]))
            return false;
        if (abs(dot(positions[i],up)-planeY)>.08) return false;
    }
    vec3 normal=cross(positions[1]-positions[0],positions[2]-positions[0]);
    float length2=dot(normal,normal);
    if (!(length2>1.e-8) || abs(dot(normal*inversesqrt(length2),up))<.998) return false;
    for (int i=1; i<4; ++i)
        if (any(greaterThan(abs(colors[i]-colors[0]),vec4(.002)))) return false;
    rgba=colors[0];
    return true;
}

// Both projections must survive. Keep the first half texel free for the
// portable 2x2 footprint, then regain full confidence over ~2 degrees near
// the optical axis. Use the smaller distance so a corner is not faded twice.
float cloudScreenMargin(vec2 screen, ivec2 size) {
    vec2 room = min(screen, vec2(size) - screen);
    return min(room.x, room.y);
}

float cloudScreenConfidence(float margin, ivec2 size) {
    float focalPixels = 0.5 * abs(gbufferProjection[1][1]) * float(size.y);
    float upper = clamp(0.125 * float(min(size.x, size.y)), 4.0, 96.0);
    float width = clamp(0.035 * focalPixels, 4.0, upper);
    return smoothstep(0.5, 0.5 + width, margin);
}

#ifdef AURORA_NATIVE_CLOUD_CELLS
// At most two neighboring observations (four texture fetches). Borrow
// only a plane height, never a color or an assumption of cloud coverage.
bool cloudNearbyPlane(ivec2 seed, ivec2 size, out float plane) {
    plane = 0.0;
    int radius = int(clamp(round(0.004 * abs(gbufferProjection[1][1]) * float(size.y)), 1.0, 32.0));
    for (int i = 0; i < 2; ++i) {
        ivec2 p = seed + ivec2(0, i == 0 ? radius : -radius);
        if (p.y < 0 || p.y >= size.y) continue;
        vec4 unused;
        float height;
        vec2 cell;
        if (!cloudRayRecord(p, false, unused, height, cell) || any(lessThan(cell, vec2(1.0)))) continue;
        if (plane > 0.0 && abs(height - plane) > 0.002) return false;
        plane = height;
    }
    return plane > 0.0;
}
#endif

// Alpha is the observed opacity times screen confidence, shared by the
// reflected sky and the independent ray toward the active sun or moon.
bool sampleReflectedCloud(vec3 waterView, vec3 ray, vec3 up, ivec2 size, out vec3 intrinsic,
                          out float alpha, out vec3 cloudView) {
    intrinsic=vec3(0.); alpha=0.; cloudView=vec3(0.);
    float dy=dot(ray,up);
    vec2 screen; vec3 weighted; float k;
    if (dy<.025 || !waterTraceProject(ray,size,screen,weighted,k)
        || cloudScreenMargin(screen, size) <= 0.5) return false;
#ifdef AURORA_NATIVE_CLOUD_CELLS
    if (any(notEqual(textureSize(colortex5, 0), size)) || any(notEqual(textureSize(depthtex0, 0), size))) return false;
#endif
    float seedMargin = cloudScreenMargin(screen, size);
    ivec2 seed=ivec2(floor(screen));
    vec4 record; float depth; vec3 seedView;
#ifdef AURORA_NATIVE_CLOUD_CELLS
    vec4 seedOwner = texelFetch(colortex8, seed, 0);
    vec4 seedData = texelFetch(colortex7, seed, 0);
    bool borrowed = cloudOpenSky(seed, seedOwner, seedData);
    float y;
    if (borrowed) {
        if (!cloudNearbyPlane(seed, size, y)) return false;
    } else {
        vec2 unusedCell;
        if (!cloudDecodeRecord(seedOwner, seedData, false, record, depth, unusedCell) ||
            !cloudObservedPosition(seed, depth, size, up, seedView)) return false;
        y = dot(seedView, up);
    }
#else
    if (!cloudRayRecord(seed,false,record,depth) || !cloudObservedPosition(seed,depth,size,up,seedView)) return false;
    float y=dot(seedView,up);
#endif
    float t=(y-dot(waterView,up))/dy;
    if (!(t>.01) || t>1536.) return false;
    cloudView=waterView+t*ray;
    if (!waterTraceProject(cloudView,size,screen,weighted,k)) return false;
    float margin = min(seedMargin, cloudScreenMargin(screen, size));
    if (margin <= 0.5) return false;
    float confidence = cloudScreenConfidence(margin, size);
    ivec2 origin=ivec2(floor(screen-.5));
    ivec2 containing = ivec2(floor(screen));
#ifdef AURORA_NATIVE_CLOUD_CELLS
    if (cloudObservedCell(origin, containing, size, up, cloudView, y, borrowed, record)) {
        intrinsic = record.rgb;
        alpha = record.a * confidence;
        return true;
    }
    if (borrowed) return false;
#endif
    if (!cloudRayTaps(origin,containing,size,up,y,record)) return false;
    intrinsic=record.rgb; alpha=record.a * confidence;
    return true;
}
#endif
