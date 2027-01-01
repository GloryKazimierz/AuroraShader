// Spatial edge coverage in linear scene light. The cross test skips flat
// terrain, continuous gradients, narrow ridges and isolated bright pixels.
// Use the source grid even when the window and scene have different sizes.
float edgeLuma(vec3 rgb) {
    return sqrt(clamp(dot(rgb, vec3(0.2126, 0.7152, 0.0722)), 0.0, 2.0));
}

vec3 edgeSample(ivec2 pixel, ivec2 extent) {
    return texelFetch(colortex0, clamp(pixel, ivec2(0), extent - 1), 0).rgb;
}

// 0 = the original side, 1 = the opposite side of this edge.
float edgeSide(ivec2 p, ivec2 extent, float center, float inverseStep) {
    float delta = edgeLuma(edgeSample(p, extent)) - center;
    return smoothstep(0.2, 0.8, delta * inverseStep);
}

vec3 smoothSceneEdges(vec2 uv, vec3 source) {
    ivec2 size = textureSize(colortex0, 0);
    ivec2 p = ivec2(uv * vec2(size));
    if (any(lessThan(p, ivec2(1))) || any(greaterThanEqual(p, size - 1))) return source;
    vec3 left = texelFetch(colortex0, p - ivec2(1,0), 0).rgb;
    vec3 right = texelFetch(colortex0, p + ivec2(1,0), 0).rgb;
    vec3 down = texelFetch(colortex0, p - ivec2(0,1), 0).rgb;
    vec3 up = texelFetch(colortex0, p + ivec2(0,1), 0).rgb;
    float c = edgeLuma(source);
    vec4 gap = vec4(edgeLuma(left), edgeLuma(right), edgeLuma(down), edgeLuma(up)) - c;
    vec4 d = abs(gap);
    float span = max(max(d.x, d.y), max(d.z, d.w));
    float base = max(0.035, c * 0.095);
    if (span <= base) return source;

    // A one-pixel line has two opposite jumps. Do not flatten its center.
    float opposite = max(min(d.x, d.y), min(d.z, d.w));
    float strength = smoothstep(base, base * 2.0, span)
                   * (1.0 - smoothstep(0.18, 0.52, opposite / span));
    if (strength <= 0.0) return source;
    bool east = d.y > d.x;
    bool north = d.w > d.z;
    ivec2 x = ivec2(east ? 1 : -1, 0);
    ivec2 y = ivec2(0, north ? 1 : -1);
    float gx = east ? gap.y : gap.x;
    float gy = north ? gap.w : gap.z;
    bool acrossX = abs(gx) > abs(gy);
    float inv = 1.0 / (acrossX ? gx : gy);
    vec3 a = east ? right : left;
    vec3 b = north ? up : down;
    float turn = (acrossX ? gy : gx) * inv;
    float coverage = 0.0;
    vec3 target = acrossX ? a : b;

    if (turn > 0.32) {
        // Two adjacent jumps into the same surface identify a stair corner.
        // A diagonal covers less area than the end of a shallow stair.
        float corner = edgeSide(p+x+y, size, c, inv);
        float alongX = edgeSide(p-x+y, size, c, inv);
        float alongY = edgeSide(p+x-y, size, c, inv);
        float run = abs(alongX - alongY);
        coverage = mix(0.145, 0.245, run) * corner * (1.0 - alongX * alongY)
                 * smoothstep(0.32, 0.82, turn);
        // A one-texel sparkle or cross can also form an inside corner.
        // Avoid expanding its bright tips beyond the actual silhouette.
        vec3 bright = max(a, b);
        // Fade in protection as light crosses the display-white threshold.
        float protect = smoothstep(1.0, 1.35, max(max(bright.r, bright.g), bright.b));
        if (inv > 0.0 && protect > 0.0) {
            float supportX = edgeSide(p + 2*x, size, c, inv);
            float supportY = edgeSide(p + 2*y, size, c, inv);
            coverage *= mix(1.0, 0.5 * (supportX + supportY), protect);
        }
        target = mix(0.5 * (a + b), alongX > alongY ? b : a, run);
#if SCENE_AA == 2
        // If the stair continues for another pixel, the edge runs closer
        // to this sample. Extend only along that tangent.
        ivec2 continuation = alongX > alongY ? y - 2*x : x - 2*y;
        float longer = edgeSide(p + continuation, size, c, inv);
        coverage *= 1.0 + 0.34 * run * longer;
#endif
    }
#if SCENE_AA == 2
    else if (abs(turn) < 0.2) {
        // A shallow stair may end two samples away. Both immediate side
        // samples must still belong to the same uninterrupted edge.
        ivec2 n = acrossX ? x : y;
        ivec2 t = acrossX ? y : x;
        float l = edgeSide(p - 2*t, size, c, inv);
        float r = edgeSide(p + 2*t, size, c, inv);
        if (abs(l-r) > 0.5) {
            float support = min(edgeSide(p+n-t, size, c, inv), edgeSide(p+n+t, size, c, inv));
            float farSide = min(edgeSide(p+n-2*t, size, c, inv), edgeSide(p+n+2*t, size, c, inv));
            coverage = 0.105 * abs(l-r) * support * farSide;
        }
    }
#endif
    if (coverage <= 0.0 || any(isnan(target)) || any(isinf(target))) return source;
    // Limit energy imported from an HDR neighbor, keeping its hue. Bright
    // sources themselves retain their full range until the tone mapper.
    float peak = max(max(target.r, target.g), target.b);
    float limit = max(1.5, max(max(source.r, source.g), source.b));
    return mix(source, target * (limit / max(peak, limit)), coverage * strength);
}
