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
vec3 waterCreekGradient(vec3 position, vec3 velocity, float seconds, vec3 dx, vec3 dy) {
    // Fixed headings give adjacent triangles shared phases. Interpolate
    // weights rather than rounding a new travel speed on each triangle.
    vec3 weight = abs(velocity);
    weight /= max(dot(weight,vec3(1.0)),1e-6);
    float ratio = min(weight.x,weight.z) / max(max(weight.x,weight.z),1e-6);
    float top = length(velocity.xz) / max(length(velocity),1e-6);
    float blend = smoothstep(0.5,0.95,top);
    float sector = clamp(floor(3.0*ratio),0.0,2.0);
    // Use a nearly linear ramp with short quadratic endcaps so the value
    // and first derivative meet at every heading, including the diagonal.
    float u = clamp(3.0*ratio-sector,0.0,1.0);
    // Normalize tan(angle - lower) over this sector. Linear slope ratios
    // otherwise change faster per degree near the 45-degree diagonal.
    float lo = sector/3.0;
    u = clamp(u * (1.0+lo*(lo+1.0/3.0)) / (1.0+lo*ratio),0.0,1.0);
    float edge = min(u,1.0-u);
    // The extra near-axis mode needs a longer linear stretch to limit
    // normal changes per degree. Both ramps have a flat endpoint.
    float ramp = sector == 0.0
        ? (edge < 0.04 ? 12.5*edge*edge : edge-0.02) / 0.96
        : (edge < 0.1 ? 5.0*edge*edge : edge-0.05) / 0.9;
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
    float axialWeight = 1.0-blend;
    vec2 weights = blend*vec2(1.0-crossWeight,crossWeight);
    if (sector == 0.0) {
        // Axis and 1:3 share k. Opposite phases can cancel every ripple
        // at once. Reuse the independent crossing modes at a fixed 1:6
        // heading, fading them out completely at both boundaries.
        float center = 0.5-ramp;
        float pulse = 1.4 * (center < 0.075 ? 0.4625-center*center/0.15 : ramp);
        // A rounded peak keeps the transition smooth. Subtracting 65%
        // from each original weight limits coincident crests. The debit
        // is at most 0.91 * min(fraction,1-fraction).
        float debit = 0.65*pulse;
        axialWeight = 1.0-blend*(fraction+debit);
        weights = blend*vec2(fraction-debit,pulse);
        outer = next;
        inner = sign(velocity.xz)*normalize(major+minor*(1.0/6.0));
    }
    const float a[3] = float[3](0.012,0.009,0.006);
    vec3 gradient = vec3(0.0);
    for (int i=0;i<3;++i) {
        float scale = a[i]*6.2831853/128.0;
        float band = waterCurrentBand(k[i],dx,dy);
        if (band>0.0) {
            float phase = dot(position,k[i])/128.0;
            float axial = 0.0, current = 0.0;
            if (axialWeight > 0.0) {
                vec3 travel = k[i] * sign(velocity) * vec3(1.0,2.0,1.0);
                vec3 angles = 6.2831853 * fract(vec3(phase)-cycle*travel);
                axial = dot(weight,cos(angles));
            }
            if (weights.x > 0.0) {
                float travel = round(dot(k[i].xz,outer)-0.17677670*k[i].y);
                current = cos(6.2831853 * fract(phase-cycle*travel)) * weights.x;
            }
            gradient += scale*k[i]*(axialWeight*axial + current)*band;
        }
        if (weights.y > 0.0) {
            vec3 q = crossing[i];
            float innerBand = waterCurrentBand(q,dx,dy);
            if (innerBand<=0.0) continue;
            float travel = round(dot(q.xz,inner)-0.17677670*q.y);
            // A quarter-cycle offset keeps the crossing away from a
            // shared crest at the world origin on the first frame.
            float phase = dot(position,q)/128.0 + (sector == 0.0 ? 0.25 : 0.0);
            float wave = cos(6.2831853 * fract(phase-cycle*travel));
            gradient += scale*q*wave*weights.y*innerBand;
        }
    }
    return gradient;
}
// A slope between a creek and a vertical fall needs motion along its
// actual tangent. Interpolating independent X, Y and Z waves can make
// opposite phases cancel on a whole plane at once.
vec3 waterRapidGradient(vec3 position, vec3 direction, float cycle, vec3 dx, vec3 dy) {
    float descent = clamp(-direction.y,0.0,1.0);
    // Artistic terminal speed in blocks/s. Approach the falling sheet's
    // 2.56 blocks/s smoothly as the downslope tangent becomes vertical.
    float speed = 2.56 * sqrt(descent / (0.6 + 0.4*descent));
    // Two short windows bound sensitivity to changes of slope. A vertical
    // carrier keeps the pattern evolving across windows on a 100 s loop.
    vec2 age = fract(20.0*cycle + vec2(0.0,0.5)) - 0.5;
    float first = smoothstep(0.0,0.5,abs(age.y));
    vec2 gain = normalize(vec2(first,1.0-first));
    vec3 drift = direction*speed - vec3(0.0,-1.28,0.0);
    vec3 base = position / 128.0 + vec3(0.0,cycle,0.0);
    vec3 a = base - drift * (age.x * (5.0/128.0));
    vec3 b = base - drift * (age.y * (5.0/128.0));
    // Independent integer harmonics preserve the world wrap and cannot
    // globally cancel one another halfway through a crossfade.
    const vec3 modes[6] = vec3[6](
        vec3( 65,-78, 22), vec3(-54,-65, 58), vec3(-17,-70,-68),
        vec3( 40,-73,-57), vec3(-68,-81, -9), vec3( 25,-68, 64));
    vec3 gradient = vec3(0.0);
    for (int i=0;i<6;++i) {
        vec3 k = modes[i];
        float band = waterCurrentBand(k,dx,dy);
        if (band<=0.0) continue;
        float phase = dot(k,i<3 ? a : b);
        float weight = i<3 ? gain.x : gain.y;
        gradient += k * (weight * band * cos(6.2831853 * fract(phase)));
    }
    return gradient * (0.0100*6.2831853/128.0);
}

vec3 waterFlowGradient(vec3 position, vec3 velocity, float seconds, vec3 dx, vec3 dy) {
    vec3 direction = velocity / max(length(velocity),1e-6);
    float descent = abs(direction.y);
    if (descent <= 0.20 || descent >= 0.995)
        return waterCreekGradient(position,velocity,seconds,dx,dy);
    vec3 rapid = waterRapidGradient(position,direction,fract(seconds/100.0),dx,dy);
    float amount = smoothstep(0.20,0.34,descent) * (1.0-smoothstep(0.91,0.995,descent));
    if (amount >= 1.0) return rapid;
    vec3 creek = waterCreekGradient(position,velocity,seconds,dx,dy);
    // Keep the two unrelated ripple fields from fading at equal weights.
    vec2 weight = sin(1.57079633*vec2(1.0-amount,amount));
    return creek*weight.x + rapid*weight.y;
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
