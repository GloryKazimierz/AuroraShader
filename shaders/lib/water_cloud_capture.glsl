#ifdef AURORA_NATIVE_CLOUD_QUADS
in vec2 cloudQuadUV;

bool waterCloudFullPixel() {
    // Multiplication by reciprocal clip W makes each edge function affine in screen XY.
    // The minimum over the entire unit pixel occurs at one of its four corners.
    vec4 edge = vec4(cloudQuadUV, 1.0 - cloudQuadUV) * gl_FragCoord.w;
    vec4 halfSpan = 0.5 * (abs(dFdx(edge)) + abs(dFdy(edge)));
    return all(greaterThan(edge, halfSpan + 1.e-4 * gl_FragCoord.w));
}
#endif

// The native cloud draw supplies its real fragment depth and effective source opacity.
bool waterCloudUnderside() {
    vec2 screen = gl_FragCoord.xy / vec2(viewWidth, viewHeight);
    vec3 view = reconstructViewPosition(screen, gl_FragCoord.z);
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
    return vec4(intrinsic.rg, code, -gl_FragCoord.z);
}
