#ifndef AURORA_WATER_IMPACT_RIPPLE_INCLUDED
#define AURORA_WATER_IMPACT_RIPPLE_INCLUDED

// Height in metres, distance in blocks (one block = one metre). The wave travels
// away from the visible landing line. The first 2.5 cm remain calm under the foam.
float waterImpactRippleGradient(float across, vec2 outward, vec2 dx, vec2 dy, float seconds) {
    const float k = 25.13274123; // 2 pi / wavelength (0.25 m).
    float enter = clamp((across - 0.025) / 0.075, 0.0, 1.0);
    float leave = clamp((across - 0.31) / 0.15, 0.0, 1.0);
    float nearWeight = smoothstep(0.025, 0.10, across);
    float farWeight = 1.0 - smoothstep(0.31, 0.46, across);
    // The derivative of an envelope times a travelling sine includes the envelope derivative.
    float envelopeDerivative = 6.0 * enter * (1.0 - enter) / 0.075 * farWeight
                             - 6.0 * leave * (1.0 - leave) / 0.15 * nearWeight;
    float phase = 6.28318530718 * fract(4.0 * across - 2.5 * mod(seconds, 2.0));
    float gradient = (0.045 / k) * (k * nearWeight * farWeight * cos(phase)
                                    + envelopeDerivative * sin(phase));
    // This wave has 512 cycles per 128-block phase tile.
    return gradient * waterWavePixelFilter(512.0 * outward, dx, dy);
}
#endif
