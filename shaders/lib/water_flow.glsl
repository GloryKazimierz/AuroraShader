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
    // Fixed headings give adjacent triangles shared phases. Bracket the
    // projected slope with two directions in this octant, so a shallow
    // diagonal no longer mixes waves travelling ninety degrees apart.
    vec3 weight = abs(velocity);
    weight /= max(dot(weight,vec3(1.0)),1e-6);
    float ratio = min(weight.x,weight.z) / max(max(weight.x,weight.z),1e-6);
    float top = length(velocity.xz) / max(length(velocity),1e-6);
    float blend = smoothstep(0.0,1.0/3.0,ratio) * smoothstep(0.5,0.95,top);
    float sector = clamp(floor(3.0*ratio),1.0,2.0);
    // Use a nearly linear ramp with short quadratic endcaps so the value
    // and first derivative meet at every heading, including the diagonal.
    float u = clamp(3.0*ratio-sector,0.0,1.0);
    // Normalize tan(angle - lower) over this sector. Linear slope ratios
    // otherwise change faster per degree near the 45-degree diagonal.
    float lo = sector/3.0;
    u = clamp(u * (1.0+lo*(lo+1.0/3.0)) / (1.0+lo*ratio),0.0,1.0);
    float edge = min(u,1.0-u);
    float ramp = (edge < 0.1 ? 5.0*edge*edge : edge-0.05) / 0.9;
    float fraction = u < 0.5 ? ramp : 1.0-ramp;
    vec2 major = weight.x >= weight.z ? vec2(1,0) : vec2(0,1);
    vec2 minor = major.yx;
    vec2 first = sign(velocity.xz)*normalize(major+minor*(sector/3.0));
    vec2 next = sign(velocity.xz)*normalize(major+minor*((sector+1.0)/3.0));
    // The reference slope drops 1/4 block per horizontal diagonal step.
    // Integer cycles repeat every 100 seconds at unit speed.
    float cycle = fract(seconds/100.0);
    const vec3 k[3] = vec3[3](vec3(91,-21,12),vec3(-23,34,103),vec3(53,47,-71));
    // Neighboring headings must not use identical spatial waves. Opposite
    // travel phases could otherwise erase the whole slope. Spread the
    // XZ headings and keep integer harmonics for the 128-block wrap.
    const vec3 crossing[3] = vec3[3](vec3(70,-21,59),vec3(-99,34,36),vec3(24,47,85));
    // Keep the 1:3 and 1:1 bases intact. Both sectors meet on the same
    // 2:3 basis, including its spatial filter and integer clock frequency.
    float crossWeight = sector < 1.5 ? fraction : 1.0-fraction;
    vec2 outer = sector < 1.5 ? first : next;
    vec2 inner = sector < 1.5 ? next : first;
    vec2 weights = vec2(1.0-crossWeight,crossWeight);
    const float a[3] = float[3](0.012,0.009,0.006);
    vec3 gradient = vec3(0.0);
    for (int i=0;i<3;++i) {
        float scale = a[i]*6.2831853/128.0;
        float band = waterCurrentBand(k[i],dx,dy);
        if (band>0.0) {
            float phase = dot(position,k[i])/128.0;
            float axial = 0.0, current = 0.0;
            if (blend < 1.0) {
                vec3 travel = k[i] * sign(velocity) * vec3(1.0,2.0,1.0);
                vec3 angles = 6.2831853 * fract(vec3(phase)-cycle*travel);
                axial = dot(weight,cos(angles));
            }
            if (blend > 0.0) {
                float travel = round(dot(k[i].xz,outer)-0.17677670*k[i].y);
                current = cos(6.2831853 * fract(phase-cycle*travel)) * weights.x;
            }
            gradient += scale*k[i]*mix(axial,current,blend)*band;
        }
        if (blend * crossWeight > 0.0) {
            vec3 q = crossing[i];
            float innerBand = waterCurrentBand(q,dx,dy);
            if (innerBand<=0.0) continue;
            float travel = round(dot(q.xz,inner)-0.17677670*q.y);
            float phase = dot(position,q)/128.0;
            float wave = cos(6.2831853 * fract(phase-cycle*travel));
            gradient += scale*q*wave*(blend*weights.y)*innerBand;
        }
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
