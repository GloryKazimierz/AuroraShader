#ifndef AURORA_WATER_SKY_TRANSMISSION_INCLUDED
#define AURORA_WATER_SKY_TRANSMISSION_INCLUDED
#include "/lib/water_sky_witness.glsl"
#if WATER_REFRACTION == 0
uniform sampler2D colortex11;
#endif
uniform vec3 skyColor;

// A geometry miss alone says nothing about the sky. Cover every crossed
// screen cell from the actual exit to the vanishing point of the air ray.
// A complete 8x8 interval skips only cells on the same water level.
bool waterSkyCorridor(ivec2 source, vec2 finish, ivec2 size, vec3 up, float level) {
    ivec2 tiles = textureSize(colortex11,0);
    if (any(lessThan(tiles,size/8)) || any(greaterThan(tiles,(size+7)/8))) return false;
    float h;
    if (!waterSkyWitness(source,size,up,h) || abs(h-level) > .015
        || !waterSkyWitness(ivec2(finish),size,up,h) || abs(h-level) > .015) return false;
    vec2 start = vec2(source)+.5, delta = finish-start;
    ivec2 stepDir = ivec2(sign(delta)), pixel = source;
    float enter = 0.0;
    int singles = 0;
    for (int i=0; i<2*WATER_REFLECTION_STEPS+66; ++i) {
        if (any(lessThan(pixel,ivec2(0))) || any(greaterThanEqual(pixel,size))) return false;
        ivec2 tile = pixel/8;
        bool skip = false;
        if (all(lessThan(tile,tiles)) && all(lessThanEqual(tile*8+8,size))) {
            vec4 bounds = texelFetch(colortex11,tile,0);
            skip = bounds.z == 1.0 && bounds.w == -1.0 && bounds.x > 0.0
                && bounds.x <= bounds.y && bounds.y < 64.0
                && max(abs(bounds.x-level),abs(bounds.y-level)) <= .015;
        }
        if (!skip) {
            ++singles;
            if (singles > 64 || !waterSkyWitness(pixel,size,up,h) || abs(h-level) > .015) return false;
        }
        ivec2 low = skip ? tile*8 : pixel;
        int width = skip ? 8 : 1;
        ivec2 boundary = low + max(stepDir,ivec2(0))*width;
        vec2 crossing = vec2(2.0);
        for (int axis=0; axis<2; ++axis) if (stepDir[axis] != 0)
            crossing[axis] = (float(boundary[axis])-start[axis])/delta[axis];
        float leave = min(crossing.x,crossing.y);
        if (leave <= enter) return false;
        if (leave >= 1.0) return true;
        // Recompute from integer boundaries. At an exact corner both axes
        // advance. Do not move the other coordinate outside this interval.
        pixel = low;
        for (int axis=0; axis<2; ++axis) {
            int stepAxis = stepDir[axis];
            if (crossing[axis] <= leave) {
                pixel[axis] = boundary[axis]+min(stepAxis,0);
            } else if (skip) {
                // At a tile exit the other coordinate can round across a
                // pixel boundary. Compare its crossing time, not rounded
                // screen position. Equality belongs to the entering pixel.
                float offset = start[axis]-float(low[axis]);
                int cell = clamp(int(floor(offset+delta[axis]*leave)),0,7);
                if (stepAxis != 0) {
                    float front = float(cell+max(stepAxis,0))-offset;
                    if (front/delta[axis] <= leave) cell += stepAxis;
                    else if ((front-float(stepAxis))/delta[axis] > leave) cell -= stepAxis;
                }
                pixel[axis] += clamp(cell,0,7);
            }
        }
        enter = leave;
    }
    return false;
}

// Rebuild air-side light only in the validated direction. Underwater fogColor
// already contains a water tint and must not tint the incoming sky a second time.
vec3 waterAirSky(vec3 direction, vec3 up) {
    vec3 light = auroraSkyLinear(direction,skyColor);
    float dry = 1.0-clamp(rainStrength,0.0,1.0);
#ifdef AURORA_WATER_SKY_GLOW_ACTIVE
    float sun = clamp(SUN_GLOW_STRENGTH,0.0,1.0)*glowBodyLobe(direction,up,sunPosition);
    float moon = clamp(MOON_GLOW_STRENGTH,0.0,.5)*glowMoonPhaseBrightness(moonPhase)
               * glowBodyLobe(direction,up,moonPosition);
    light += dry*dry*smoothstep(-.025,.04,dot(direction,up))
           * (sun*vec3(1.0,.62,.28)+moon*vec3(.24,.38,1.0));
#endif
#ifdef AURORA_WATER_RIBBON_REFLECTION_ACTIVE
    float night = 1.0-smoothstep(-.20,-.05,dot(celestialUnit(sunPosition),up));
    vec3 world = celestialUnit(mat3(gbufferModelViewInverse)*direction);
    float visible = smoothstep(.04,.18,world.y)*(1.0-smoothstep(.82,.98,world.y))
                  * smoothstep(0.0,.45,-world.z);
    float weight = visible*night*dry*dry*clamp(AURORA_INTENSITY,0.0,1.0);
    if (weight > 0.0) light += weight*auroraRibbonLight(world);
#endif
    return light;
}

bool waterSkyTransmission(vec3 direction, vec3 surface, vec3 up, ivec2 source, ivec2 size,
                          out vec3 radiance, out float confidence) {
    radiance = vec3(0.0);
    confidence = 0.0;
    if (!(SKY_BLEND > 0.0) || !(dot(direction,up) > .03) || !waterTraceFinite3(skyColor)
        || !waterTraceFinite3(sunPosition) || dot(sunPosition,sunPosition) < 1e-12
        || !waterMediumFinite(rainStrength)) return false;
    vec4 clip = gbufferProjection*vec4(direction,0.0);
    if (!waterTraceFinite4(clip) || clip.w <= 1e-6) return false;
    vec2 finish = (clip.xy/clip.w*.5+.5)*vec2(size);
    vec2 edge = min(finish,vec2(size)-finish);
    vec2 span = abs(finish-(vec2(source)+.5));
    float limit = 8.0*float(WATER_REFLECTION_STEPS);
    float weight = smoothstep(0.0,8.0,min(edge.x,edge.y))
                 * (1.0-smoothstep(.75*limit,limit,max(span.x,span.y)))
                 * smoothstep(.25,.85,texelFetch(colortex8,source,0).b) * clamp(SKY_BLEND,0.0,1.0);
    if (!(weight > 0.0) || !waterSkyCorridor(source,finish,size,up,dot(surface,up))) return false;
    vec3 sky = waterAirSky(direction,up);
    if (!waterTraceFinite3(sky) || any(lessThan(sky,vec3(0.0)))) return false;
    radiance = sky;
    confidence = weight;
    return true;
}
#endif
