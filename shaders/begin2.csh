#version 430
#include "/lib/water_fft_settings.glsl"
#ifdef AURORA_WATER_FFT_ACTIVE
layout(local_size_x=64,local_size_y=1,local_size_z=1) in;
// Three moment reductions, then one group per row of the long-wave subset.
// All groups read only coefficients or row sums from begin, never each other.
const ivec3 workGroups=ivec3(67,1,1);
layout(rgba32f) uniform image2D waterFftMomentAtlas;
layout(rgba32f) writeonly uniform image2D waterFftOutput;
uniform float frameTimeCounter;
shared vec4 rowMoments[64];
shared vec2 rotations[64];
const float modeStep = 6.283185307179586 / 64.0;

// One representative of every conjugate pair with 4 < dot(n,n) <= 10.
const ivec2 swellModes[12] = ivec2[12](
    ivec2(3,0),
    ivec2(-3,1), ivec2(-2,1), ivec2(2,1), ivec2(3,1),
    ivec2(-2,2), ivec2(-1,2), ivec2(1,2), ivec2(2,2),
    ivec2(-1,3), ivec2(0,3), ivec2(1,3));

vec4 swellCoefficient(ivec2 n) {
    return imageLoad(waterFftMomentAtlas, ivec2(2, 7 * n.y + n.x + 3));
}

void buildSwellRow(int x, int y) {
    // Share all rotations and coefficients across 64 output points. On the
    // 64 m tile the phase is an integer number of 1/64 turns at every texel.
    float angle = modeStep * float(x);
    rotations[x] = vec2(cos(angle), sin(angle));
    if (x < 12) rowMoments[x] = swellCoefficient(swellModes[x]);
    barrier();

    vec3 field = vec3(0.0);
    for (int i = 0; i < 12; ++i) {
        ivec2 n = swellModes[i];
        vec2 w = rotations[(n.x * x + n.y * y) & 63];
        vec2 h = rowMoments[i].xy;
        // Adding the conjugate gives twice the real part of H exp(i k.x).
        field.x += h.x*w.x - h.y*w.y;
        field.yz -= vec2(n) * (h.x*w.y + h.y*w.x);
    }
    field.yz *= modeStep;
    imageStore(waterFftOutput, ivec2(128+x,y), vec4(field * (2.0/4096.0), 1.0));
}

void main(){
    if(any(notEqual(imageSize(waterFftMomentAtlas),ivec2(3,66))) ||
       any(notEqual(imageSize(waterFftOutput),ivec2(192,64))))return;
    int lane=int(gl_LocalInvocationID.x),cascade=int(gl_WorkGroupID.x);
    if (cascade >= 3) {
        buildSwellRow(lane, cascade - 3);
        return;
    }
    if (cascade == 2) {
        vec4 sum = vec4(0.0);
        if (lane < 12) {
            ivec2 n = swellModes[lane];
            vec2 a = vec2(1.0) - cos(modeStep * vec2(n));
            sum = swellCoefficient(n).z * vec4(1.0, a, a.x*a.y);
        }
        rowMoments[lane] = sum;
    } else {
        rowMoments[lane] = imageLoad(waterFftMomentAtlas,ivec2(cascade,lane));
    }
    barrier();
    for(int offset=32;offset>0;offset/=2){if(lane<offset)rowMoments[lane]+=rowMoments[lane+offset];barrier();}
    if(lane==0){
        imageStore(waterFftMomentAtlas,ivec2(cascade,64),rowMoments[0]);
        if(cascade==0){
            vec4 old=imageLoad(waterFftMomentAtlas,ivec2(0,65));
            bool valid=!isnan(frameTimeCounter)&&!isinf(frameTimeCounter)&&frameTimeCounter>=0.0;
            imageStore(waterFftMomentAtlas,ivec2(0,65),vec4(valid?frameTimeCounter:0.0,old.x,valid?1.0:0.0,old.z));
        }
    }
}
#else
layout(local_size_x=1) in;
const ivec3 workGroups=ivec3(1,1,1);
void main(){}
#endif
