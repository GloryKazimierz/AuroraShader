#ifndef AURORA_WATER_DIAGNOSTIC_ATLAS_INCLUDED
#define AURORA_WATER_DIAGNOSTIC_ATLAS_INCLUDED

#if WATER_DIAGNOSTIC == 6
#include "/lib/water_caustics_packing.glsl"
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
uniform sampler2D shadowcolor0;
uniform sampler2D shadowtex0;
#endif
#else
#include "/lib/water_fft_settings.glsl"
#ifdef AURORA_WATER_FFT_ACTIVE
uniform sampler2D waterFftOutputSampler;
uniform sampler2D waterFftMomentSampler;
uniform float frameTimeCounter;
#endif
#endif

vec3 waterDiagnosticAtlas(vec2 uv) {
    const vec3 disabled = vec3(0.0, 0.25, 1.0);
    const vec3 unsupported = vec3(1.0, 0.25, 0.0);
    const vec3 missing = vec3(1.0, 0.0, 1.0);
    if (any(isnan(uv)) || any(isinf(uv)) || any(lessThan(uv,vec2(0))) || any(greaterThanEqual(uv,vec2(1)))) return missing;

#if WATER_DIAGNOSTIC == 6
#if WATER_CAUSTICS == 0 || WATER_OPTICS == 0 || WATER_STYLE == 0 || !defined(SHADOWS_ENABLED)
    return disabled;
#elif defined(AURORA_WATER_CAUSTICS_ACTIVE)
    ivec2 size = textureSize(shadowcolor0, 0);
    if (any(lessThanEqual(size,ivec2(0))) || any(notEqual(size,textureSize(shadowtex0,0)))) return missing;
    ivec2 point = min(ivec2(uv * vec2(size)),size-1);
    vec3 normal;
    if (!decodeWaterCaustic(texelFetch(shadowcolor0,point,0),texelFetch(shadowtex0,point,0).r,normal)) return missing;
    vec2 slope = normal.xz / normal.y;
    return vec3(0.5 + slope.x, 1.0, 0.5 + slope.y);
#else
    return unsupported;
#endif
#else
#if WATER_FFT == 0 || WATER_WAVES == 0 || WATER_SURFACE_DETAIL == 0
    return disabled;
#elif defined(AURORA_WATER_FFT_ACTIVE)
    if (any(notEqual(textureSize(waterFftOutputSampler,0),ivec2(128,64))) ||
        any(notEqual(textureSize(waterFftMomentSampler,0),ivec2(2,66)))) return missing;
    vec4 stamp = texelFetch(waterFftMomentSampler,ivec2(0,65),0);
    if (stamp.z != 1.0 || stamp.x != frameTimeCounter || isnan(stamp.x) || isinf(stamp.x) || stamp.x < 0.0) return missing;
    ivec2 point = min(ivec2(uv * 64.0),ivec2(63));
#if WATER_DIAGNOSTIC == 8
    point.x += 64;
#endif
    vec4 field = texelFetch(waterFftOutputSampler,point,0);
    if (field.w != 1.0 || any(isnan(field)) || any(isinf(field))) return missing;
    // R = height in metres, G/B = world-X/Z slopes. Middle gray is zero.
    return clamp(vec3(0.5) + field.xyz * vec3(2.0, 4.0, 4.0), 0.0, 1.0);
#else
    return unsupported;
#endif
#endif
}
#endif
