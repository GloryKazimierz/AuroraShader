#ifndef AURORA_WATER_IMPACT_RIPPLE_INCLUDED
#define AURORA_WATER_IMPACT_RIPPLE_INCLUDED

// Height in metres, distance in blocks (one block = one metre). The wave travels
// away from the visible landing line. The first 2.5 cm remain calm under the foam.
vec2 waterImpactRippleGradient(float across, vec2 outward, vec2 worldPhase, vec2 dx, vec2 dy, float seconds) {
    const float k = 25.13274123; // 2 pi / wavelength (0.25 m).
    float enter = clamp((across - 0.025) / 0.075, 0.0, 1.0);
    float leave = clamp((across - 0.31) / 0.15, 0.0, 1.0);
    float nearWeight = smoothstep(0.025, 0.10, across);
    float farWeight = 1.0 - smoothstep(0.31, 0.46, across);
    // The derivative of an envelope times a travelling sine includes the envelope derivative.
    float envelopeDerivative = 6.0 * enter * (1.0 - enter) / 0.075 * farWeight
                             - 6.0 * leave * (1.0 - leave) / 0.15 * nearWeight;
    // Weak tangential variation follows a world-anchored, slightly uneven landing line.
    const float tau = 6.28318530718;
    const vec2 spatialCycles = vec2(93.0, 211.0) / 128.0;
    vec2 tangent = outward.yx;
    float along = dot(tangent, worldPhase);
    float timer = mod(seconds, 4.0);
    vec2 winding = tau * fract(spatialCycles * along + vec2(0.25, -0.5) * timer);
    vec2 bendMagnitude = vec2(0.72, 0.28);
    float bend = dot(bendMagnitude, sin(winding));
    float bendDerivative = tau * dot(bendMagnitude * spatialCycles, cos(winding));
    float phase = tau * fract(4.0 * across - 2.5 * timer) + bend;
    vec2 phaseGradient = k * outward + bendDerivative * tangent;
    vec2 gradient = (0.045 / k) * (nearWeight * farWeight * cos(phase) * phaseGradient
                    + envelopeDerivative * sin(phase) * outward);
    return gradient * waterWavePixelFilter(128.0 * phaseGradient / tau, dx, dy);
}
#endif
