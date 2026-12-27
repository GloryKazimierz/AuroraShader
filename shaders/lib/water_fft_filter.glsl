#ifndef AURORA_WATER_FFT_FILTER_INCLUDED
#define AURORA_WATER_FFT_FILTER_INCLUDED
// Weights for the two complete cascades and the subset of the 64 m grid.
// The subset has shortest wavelength 64/sqrt(10). It already occurs once
// in the full grid, so only the difference in weights can be added.
vec3 waterFftBandWeights(float span) {
    return vec3(1.0) - smoothstep(vec3(0.25), vec3(0.5),
        vec3(span / 1.5, span / 8.0, span * sqrt(10.0) / 64.0));
}
#endif
