#ifndef AURORA_WATER_FALLING_STREAKS_INCLUDED
#define AURORA_WATER_FALLING_STREAKS_INCLUDED

// Cycles along each screen axis, computed from the continuous world position.
vec2 fallingFrequency(vec3 k, vec3 dx, vec3 dy) {
    return vec2(dot(k, dx), dot(k, dy)) / 128.0;
}

float fallingBand(vec2 cycles) {
    float frequency = max(abs(cycles.x), abs(cycles.y));
    if (frequency >= 0.50) return 0.0;
    // Separable pixel-box average. The fourth-order sinc expansion stays
    // within .003 where it is used; the taper suppresses unresolved detail.
    vec2 a = 3.14159265 * cycles;
    vec2 square = a * a;
    vec2 sinc = 1.0 - square * (1.0 / 6.0 - square / 120.0);
    return sinc.x * sinc.y * (1.0 - smoothstep(0.42, 0.50, frequency));
}

float fallingStrand(vec3 tile, vec3 k, vec2 cycles, float phaseOffset) {
    // (0.5 + 0.5 cos(t))^3 has three harmonics and a mean of 5/16.
    // Filter the harmonics separately. At a distance the water therefore
    // retains the mean scattered light of its unresolved strands.
    float first = fallingBand(cycles);
    if (first == 0.0) return 5.0 / 16.0;
    float c = cos(6.2831853 * fract(dot(k, tile)) + phaseOffset);
    float second = 2.0 * c * c - 1.0;
    float third = c * (4.0 * c * c - 3.0);
    return max(0.0, 5.0 / 16.0 + (15.0 / 32.0) * c * first
                  + (3.0 / 16.0) * second * fallingBand(2.0 * cycles)
                  + (1.0 / 32.0) * third * fallingBand(3.0 * cycles));
}

vec3 waterFallingStreaks(vec3 scene, vec3 position, vec3 dx, vec3 dy, vec2 lightUV,
                         vec3 lampColor, float normalDotView) {
    vec2 levels = clamp((16.0 * lightUV - 0.5) / 15.0, 0.0, 1.0);
    float light = max(levels.x, levels.y) * celestialEnvironmentWeight();
    if (light <= 0.0 || normalDotView <= 0.0) return scene;

    // Following a parcel down by 2.56 blocks per second leaves these phases
    // fixed. The pattern and the current's ripple normals share that speed.
    vec3 tile = position / 128.0;
    tile.y += fract(frameTimeCounter * (float(WATER_WAVE_SPEED) / 50.0));
    const vec3 warp = vec3(43.0, 17.0, -31.0);
    const vec3 packets = vec3(29.0, 71.0, 37.0);
    const vec3 broadK = vec3(301.0, 31.0, 267.0);
    const vec3 fineK = vec3(523.0, -37.0, 541.0);
    float warpPhase = 6.2831853 * fract(dot(warp, tile));
    float bend = sin(warpPhase);
    vec2 bendRate = cos(warpPhase) * fallingFrequency(warp, dx, dy);
    float packet = 0.5 + 0.5 * cos(6.2831853 * fract(dot(packets, tile)))
                             * fallingBand(fallingFrequency(packets, dx, dy));
    float broad = fallingStrand(tile, broadK, fallingFrequency(broadK, dx, dy) + 1.45 * bendRate,
                                1.45 * bend + 0.2);
    float fine = fallingStrand(tile, fineK, fallingFrequency(fineK, dx, dy) - 1.2 * bendRate,
                               -1.2 * bend + 1.84);
    float air = 0.68 * broad * packet + 0.32 * fine * (1.0 - packet);

    // The lightmap carries local torch color, time, and weather. Small pockets
    // of air scatter some of this light inside the sheet. Surface reflection
    // progressively hides them at grazing angles. Native alpha still sets coverage.
    float amount = 0.29 * float(WATER_FALLING_STREAKS) * float(WATER_WAVE_STRENGTH)
                 * air * light * (1.0 - waterFresnel(normalDotView));
    vec3 scatter = sceneFromDisplay(lampColor) * vec3(0.80, 0.91, 0.94);
    return mix(scene, scatter, amount);
}
#endif
