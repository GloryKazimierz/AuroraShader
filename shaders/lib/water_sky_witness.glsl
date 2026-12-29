#ifndef AURORA_WATER_SKY_WITNESS_INCLUDED
#define AURORA_WATER_SKY_WITNESS_INCLUDED
// Both passes read the same post-transparency records. A clear early sky
// must still be behind one visible top exit, never an overlay or a second
// interface. The caller has checked dimensions and the integer pixel bounds.
bool waterSkyWitness(ivec2 pixel, ivec2 size, vec3 up, out float height) {
    height = 0.0;
    if (texelFetch(colortex9,pixel,0).r != WATER_CLEAR_SKY) return false;
    vec4 owner = texelFetch(colortex8,pixel,0);
    vec4 surface = texelFetch(colortex7,pixel,0);
    float front = texelFetch(depthtex0,pixel,0).r;
    if (any(isnan(owner)) || any(isinf(owner)) || any(isnan(surface)) || any(isinf(surface))
        || abs(owner.r*255.0-1.0) > .002 || abs(owner.a*255.0-1.0) > .002
        || owner.g < 0.0 || owner.g > 1.0 || owner.b < .25 || owner.b > 1.0
        || abs(dot(surface.xyz,surface.xyz)-1.0) > .001 || dot(surface.xyz,up) < .65
        || surface.a < 0.0 || surface.a >= 1.0 || !(front >= 0.0 && front < 1.0)
        || abs(front-surface.a) > 1.0/16777215.0
        || texelFetch(depthtex1,pixel,0).r != 1.0 || texelFetch(colortex6,pixel,0).r != 1.0
        || any(notEqual(texelFetch(colortex5,pixel,0),vec4(0.0)))) return false;
    vec2 ndc = (vec2(pixel)+.5)*(2.0/vec2(size))-1.0;
    vec4 view = gbufferProjectionInverse * vec4(ndc, surface.a*2.0-1.0, 1.0);
    if (any(isnan(view)) || any(isinf(view)) || view.w <= 1e-6 || view.z >= 0.0) return false;
    height = dot(view.xyz, up)/view.w;
    return height > 0.0 && height < 64.0;
}
#endif
