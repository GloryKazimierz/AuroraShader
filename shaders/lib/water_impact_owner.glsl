#ifndef AURORA_WATER_IMPACT_OWNER_INCLUDED
#define AURORA_WATER_IMPACT_OWNER_INCLUDED
#include "/lib/water_foam_settings.glsl"
#ifdef AURORA_WATER_IMPACT_ACTIVE
// Single falling tops still transmit, refract and reproject like ordinary water.
// Keep the raw subtype only where a pool must actually receive falling water.
vec4 waterImpactOpticalOwner(vec4 owner) {
    float subtype = owner.a * 255.0;
    if (abs(owner.r * 255.0 - 1.0) <= 0.002
        && (abs(subtype - 2.0) <= 0.002 || abs(subtype - 3.0) <= 0.002))
        owner.a = 0.0;
    return owner;
}
#endif
#endif
