#ifndef AURORA_WATER_FLOW_INCLUDED
#define AURORA_WATER_FLOW_INCLUDED

// The rendered triangle supplies its slope. Gravity projected onto the face
// points downhill on river steps and vertically down a waterfall. A flat
// triangle has no measured current. Speed is an artistic approximation.
vec3 waterFlowVelocity(vec3 geometricNormal) {
    vec3 down = vec3(0.0,-1.0,0.0);
    vec3 tangent = down - geometricNormal * dot(geometricNormal,down);
    float slope = length(tangent);
    if (slope <= 0.015) return vec3(0.0);
    return tangent * (2.4 * smoothstep(0.015,0.10,slope) / sqrt(slope));
}
float waterCurrentBand(vec3 k, vec3 dx, vec3 dy) {
    vec2 cycles = abs(vec2(dot(k,dx),dot(k,dy))) / 128.0;
    float frequency = max(cycles.x,cycles.y);
    if (frequency >= 0.5) return 0.0;
    return waterWaveSinc(3.14159265*cycles.x) * waterWaveSinc(3.14159265*cycles.y)
         * (1.0-smoothstep(0.25,0.5,frequency));
}
vec3 waterFlowGradient(vec3 position, vec3 velocity, float seconds, vec3 dx, vec3 dy) {
    // Keep a common phase for adjacent facets. Cross-fading X and Z alone
    // makes diagonal water beat in place. Fade toward one downhill carrier
    // per quadrant on sloping tops, leaving axial streams and falls alone.
    // The reference diagonal drops a quarter block per (1,1) step. Integer
    // harmonics travel about 1.28 horizontal blocks/s and close after 100 s.
    vec3 weight = abs(velocity);
    weight /= max(dot(weight,vec3(1.0)),1e-6);
    float diagonal = min(weight.x,weight.z) / max(max(weight.x,weight.z),1e-6);
    float top = length(velocity.xz) / max(length(velocity),1e-6);
    float blend = smoothstep(0.0,1.0,diagonal) * smoothstep(0.5,0.95,top);
    vec3 direction = vec3(sign(velocity.x),-0.25,sign(velocity.z)) * 0.70710678;
    float cycle = fract(seconds/100.0);
    const vec3 k[3] = vec3[3](vec3(91,-21,12),vec3(-23,34,103),vec3(53,47,-71));
    const float a[3] = float[3](0.012,0.009,0.006);
    vec3 gradient = vec3(0.0);
    for (int i=0;i<3;++i) {
        float band = waterCurrentBand(k[i],dx,dy);
        if (band<=0.0) continue;
        float phase = dot(position,k[i])/128.0;
        vec3 travel = k[i] * sign(velocity) * vec3(1.0,2.0,1.0);
        vec3 angles = 6.2831853 * fract(vec3(phase)-cycle*travel);
        float axial = dot(weight,cos(angles));
        float harmonic = round(dot(k[i],direction));
        float aligned = cos(6.2831853 * fract(phase-cycle*harmonic));
        gradient += (a[i]*6.2831853/128.0)*k[i]*mix(axial,aligned,blend)*band;
    }
    return gradient;
}
vec3 waterFlowPosition(vec3 playerPosition) {
    vec3 anchor = vec3(uvec3(cameraPositionInt) & uvec3(127u));
    return mod(anchor + cameraPositionFract + playerPosition, 128.0);
}

bool waterFlowFrame(vec3 dx, vec3 dy, vec3 faceView, vec3 playerPosition,
                    out vec3 rippleView, out float sideWeight) {
    rippleView=vec3(0.0);
    sideWeight=0.0;
    if (any(isnan(dx)) || any(isinf(dx)) || any(isnan(dy)) || any(isinf(dy))
        || any(isnan(playerPosition)) || any(isinf(playerPosition))
        || any(isnan(cameraPositionFract)) || any(isinf(cameraPositionFract))
        || isnan(frameTimeCounter) || isinf(frameTimeCounter)) return false;
    vec3 n=cross(dx,dy);
    float n2=dot(n,n);
    if (!(n2>1e-14) || isinf(n2)) return false;
    n*=inversesqrt(n2);
    mat3 normalToView=transpose(mat3(gbufferModelViewInverse));
    if (dot(normalToView*n,faceView)<0.0) n=-n;
    if (n.y< -0.10) return false;
    vec3 velocity=waterFlowVelocity(n);
    float speed=length(velocity);
    if (speed<=0.0) return false;
    vec3 position=waterFlowPosition(playerPosition);
    vec3 g=waterFlowGradient(position,velocity,frameTimeCounter*float(WATER_WAVE_SPEED),dx,dy);
    vec3 tangentSlope=g-dot(g,n)*n;
    float scale=length(normalToView*n);
    if (!(scale>1e-6)) return false;
    rippleView=normalToView*tangentSlope/scale*float(WATER_WAVE_STRENGTH)*min(speed,1.0);
    sideWeight=1.0-smoothstep(0.5,0.95,n.y);
    return !any(isnan(rippleView)) && !any(isinf(rippleView));
}
#endif
