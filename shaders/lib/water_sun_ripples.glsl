#ifndef AURORA_WATER_SUN_RIPPLES_INCLUDED
#define AURORA_WATER_SUN_RIPPLES_INCLUDED
// Resolve part of the dry Beckmann slope distribution into small wind
// waves. A cosine A*cos(phase) contributes A^2/2 to mean squared slope.
// The two orthogonal pairs span XZ. Only their visible power is removed.
void waterSunRipples(vec3 player, vec2 dx, vec2 dy, float support, inout vec3 n, inout float alpha2) {
    if (!(support > 0.0) || !waterWaveFootprintValid(dx,dy)
        || any(isnan(player.xz)) || any(isinf(player.xz))
        || any(isnan(cameraPositionFract.xz)) || any(isinf(cameraPositionFract.xz))) return;
    vec2 anchor = vec2(uvec2(cameraPositionInt.xz) & uvec2(127u));
    vec2 tile = fract((anchor + cameraPositionFract.xz + player.xz) / 128.0);
    // Reduce time before multiplying by the faster short-wave harmonics.
    float seconds = frameTimeCounter;
    if (isnan(seconds) || isinf(seconds)) seconds = 0.0;
    float cycle = fract(mod(max(seconds,0.0),200.0)*(float(WATER_WAVE_SPEED)/200.0));
    const vec2 modes[4] = vec2[4](vec2(53,165), vec2(-165,53), vec2(271,129), vec2(-129,271));
    const float turns[4] = float[4](67.,-73.,89.,97.);
    vec2 slope = vec2(0.0);
    // Four unit cosines at amplitude .031 remove at most .001922.
    // The dry residual is >= .001678, above the BRDF floor of .001.
    // Filter at twice the pixel width for the nonlinear highlight.
    float power = 0.0;
    for(int i=0;i<4;i++) {
        float weight = waterWavePixelFilter(modes[i], 2.0*dx, 2.0*dy);
        if (weight<=0.0) continue;
        float amp = .031*support*weight;
        float angle = 6.2831853*fract(dot(modes[i],tile)+turns[i]*cycle);
        slope += normalize(modes[i])*(amp*cos(angle));
        power += .5*amp*amp;
    }
    if (power<=0.0) return;
    mat3 worldToView = transpose(mat3(gbufferModelViewInverse));
    vec3 offset = worldToView * vec3(slope.x,0.0,slope.y);
    n = celestialUnit(n-dot(n,worldToView[1])*offset);
    alpha2 -= power;
}
#endif
