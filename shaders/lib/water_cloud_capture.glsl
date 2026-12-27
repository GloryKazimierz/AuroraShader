#ifdef AURORA_NATIVE_CLOUD_QUADS
in vec2 cloudQuadUV;

#ifdef AURORA_NATIVE_CLOUD_CELLS
in vec3 cloudActualView;

// Recover which native face axis points toward +world X and +world Z.
// The relationship between position and local UV is affine on the actual face.
vec2 waterCloudCellBytes() {
    vec2 dx = dFdx(cloudQuadUV), dy = dFdy(cloudQuadUV);
    vec2 xzDx = (mat3(gbufferModelViewInverse) * dFdx(cloudActualView)).xz;
    vec2 xzDy = (mat3(gbufferModelViewInverse) * dFdy(cloudActualView)).xz;
    float det = dx.x * dy.y - dx.y * dy.x;
    if (abs(det) < 1.e-12) return vec2(0.0);
    vec2 u = (xzDx * dy.y - xzDy * dx.y) / det;
    vec2 v = (xzDy * dx.x - xzDx * dy.x) / det;
    bool alongX = abs(u.x) > abs(u.y);
    vec2 aligned = alongX ? vec2(u.x, v.y) : vec2(v.x, u.y);
    vec2 residual = alongX ? vec2(v.x, u.y) : vec2(u.x, v.y);
    if (any(greaterThan(abs(residual), vec2(0.008))) ||
        any(greaterThan(abs(abs(aligned) - vec2(12.0)), vec2(0.008)))) return vec2(0.0);
    vec2 local = alongX ? cloudQuadUV : cloudQuadUV.yx;
    local = mix(1.0 - local, local, greaterThan(aligned, vec2(0.0)));
    // Interpolated UV and view XYZ share the rasterizer's snapped vertices.
    // The water pass unprojects the exact pixel center. Align both origins on
    // the measured plane before quantizing, especially for subpixel clouds.
    vec2 screen = gl_FragCoord.xy / vec2(viewWidth, viewHeight);
    vec3 center = reconstructViewPosition(screen, 0.5);
    float rise = dot(center, upPosition);
    if (!(rise > 1.e-6)) return vec2(0.0);
    center *= dot(cloudActualView, upPosition) / rise;
    local += (mat3(gbufferModelViewInverse) * (center - cloudActualView)).xz / 12.0;
    if (!all(greaterThanEqual(local, vec2(0.0))) || !all(lessThanEqual(local, vec2(1.0)))) return vec2(0.0);
    return (1.0 + floor(local * 253.0 + 0.5)) / 255.0;
}
#endif

bool waterCloudFullPixel() {
    // Multiplication by reciprocal clip W makes each edge function affine in screen XY.
    // The minimum over the entire unit pixel occurs at one of its four corners.
    vec4 edge = vec4(cloudQuadUV, 1.0 - cloudQuadUV) * gl_FragCoord.w;
    // Rasterized vertices may shift by a fraction of a pixel. Leave an
    // additional 1/256 pixel at each edge before certifying the whole texel.
    const float rasterMargin = 1.0 / 256.0;
    vec4 halfSpan = (0.5 + rasterMargin) * (abs(dFdx(edge)) + abs(dFdy(edge)));
    return all(greaterThan(edge, halfSpan + 1.e-4 * gl_FragCoord.w));
}
#endif

// The native cloud draw supplies its real fragment depth and effective source opacity.
bool waterCloudUnderside() {
#ifdef AURORA_NATIVE_CLOUD_CELLS
    // Differentiate the actual plane. Distant window depth loses orientation detail.
    vec3 view = cloudActualView;
#else
    vec2 screen = gl_FragCoord.xy / vec2(viewWidth, viewHeight);
    vec3 view = reconstructViewPosition(screen, gl_FragCoord.z);
#endif
    vec3 dx = dFdx(view), dy = dFdy(view);
    vec3 face = cross(dx, dy);
    float n2 = dot(face, face), u2 = dot(upPosition, upPosition);
    if (!(n2 > 1e-12 && u2 > 1e-12)) return false;
    vec3 up = upPosition * inversesqrt(u2);
    return dot(view, up) > 0.0 && abs(dot(face * inversesqrt(n2), up)) > 0.998;
}

vec4 waterEncodeCloud(vec3 intrinsic, float alpha, bool usableFace) {
    if (!usableFace || !waterOpticsSurfaceBlend(blendFunc)
        || any(isnan(intrinsic)) || any(isinf(intrinsic))
        || any(lessThan(intrinsic, vec3(0.0))) || any(greaterThan(intrinsic, vec3(65504.0, 65504.0, 2.0)))
        || !(alpha > 0.0 && alpha <= 1.0 && gl_FragCoord.z > 0.0 && gl_FragCoord.z < 1.0)) return vec4(0.0);
    float opacity = waterOpticsOpaqueBlend(blendFunc) ? 255.0 : floor(alpha * 255.0 + 0.5);
    if (opacity < 1.0) return vec4(0.0);
    // All 24-bit unsigned integers are exactly representable in RGBA32F.
    float code = opacity * 65536.0 + floor(intrinsic.b * 32767.5 + 0.5);
#ifdef AURORA_NATIVE_CLOUD_CELLS
    // Leave a rounding margin at the next two-unit boundary after deferred packing.
    if (any(greaterThanEqual(intrinsic.rg, vec2(1.9999)))) return vec4(0.0);
    float plane = dot(cloudActualView, normalize(upPosition));
    if (!(plane > 0.0 && plane < 2048.0)) return vec4(0.0);
    return vec4(intrinsic.rg, code, -plane);
#else
    return vec4(intrinsic.rg, code, -gl_FragCoord.z);
#endif
}
