#ifndef AURORA_WATER_STEPPED_BED_INCLUDED
#define AURORA_WATER_STEPPED_BED_INCLUDED
#if WATER_REFRACTION == 4
// Raster depth is affine in the projected ray parameter. Physical distance
// needs perspective correction. Both clip W values have already been checked.
float waterBedTravel(float t, vec2 clipW) {
    return 64.0 * t * clipW.x / mix(clipW.y, clipW.x, t);
}

// The fine grid joins adjacent texel centres. A cell owns four opaque depths.
// Return 0 for a clear segment, 1 for a crossing, -1 for a possible occluder.
int waterBedCell(ivec2 cell, vec2 offset, vec2 span, vec2 rayDepth,
                 float enter, float leave, out float crossing) {
    vec4 d = vec4(texelFetch(colortex6,cell,0).r,
                  texelFetch(colortex6,cell+ivec2(1,0),0).r,
                  texelFetch(colortex6,cell+ivec2(0,1),0).r,
                  texelFetch(colortex6,cell+ivec2(1),0).r);
    // All four samples have passed the tile's ownership/depth checks.
    const float epsilon = 2.0 / 16777215.0;
    float nearest = min(min(d.x,d.y),min(d.z,d.w));
    if ((rayDepth.x-nearest) + rayDepth.y*leave < -epsilon) return 0;
    // Never construct a ramp from the two sides of a discontinuity.
    if (abs((d.x-d.y)+(d.w-d.z)) > 8.0 / 16777215.0) return -1;
    vec2 slope = d.yz-d.xx;
    float start = (rayDepth.x-d.x) + rayDepth.y*enter - dot(slope,offset+span*enter);
    float rate = rayDepth.y - dot(slope,span);
    float finish = start + rate*(leave-enter);
    if (start > epsilon) return -1;
    if (finish < 0.0) {
        // Two rows on opposite sides of an axis-aligned ledge can have
        // zero mixed difference, just like a continuous tilted plane.
        // Before walking past a possible blocker require both slopes to
        // extend one more texel into the tile's validated lower halo.
        const float tolerance = 8.0 / 16777215.0;
        if (abs(slope.x)>tolerance &&
            abs((d.x-texelFetch(colortex6,cell-ivec2(1,0),0).r)-slope.x)>tolerance) return -1;
        if (abs(slope.y)>tolerance &&
            abs((d.x-texelFetch(colortex6,cell-ivec2(0,1),0).r)-slope.y)>tolerance) return -1;
        return 0;
    }
    if (rate <= 0.0) return -1;
    crossing = clamp(enter-start/rate,enter,leave);
    return 1;
}

// A tile exit can round onto the next pixel on the secondary axis. Recheck
// against the integer crossing times before continuing on the fine grid.
ivec2 waterBedResume(vec2 speed, vec2 stride, float leave) {
    ivec2 n = ivec2(floor(speed*leave));
    for (int axis=0; axis<2; ++axis) {
        if (float(n[axis]+1)*stride[axis] <= leave) n[axis]++;
        else if (float(n[axis])*stride[axis] > leave) n[axis]--;
    }
    return n;
}

// The four colour taps define two possible validation centres per axis.
// A kink in window depth opposite those taps can motivate a second fit.
// No depth-only test here can turn a failed inspection into a hit.
bool waterBedBreak(ivec2 pixel, ivec2 stepPixel, float z, float nextZ) {
    float other = texelFetch(colortex6,pixel-stepPixel,0).r;
    return abs((other-z)-(z-nextZ)) > 8.0/16777215.0;
}

// Distance beyond the outer colour tap for which the plane continues,
// capped at two texels. Two samples of the next plane locate its joint
// with the first one. If they cannot show a joint, use the half-texel
// convention for a silhouette. These reads can only lower confidence.
float waterBedReach(ivec2 outer, ivec2 axis, ivec2 size, float z, float slope, inout bool joined) {
    float predicted = z;
    for (int i=0; i<2; ++i) {
        outer += axis;
        if (any(lessThan(outer,ivec2(0))) || any(greaterThanEqual(outer,size))) {
            joined = false;
            return float(i)+.5;
        }
        predicted += slope;
        float a = texelFetch(colortex6,outer,0).r;
        float residual = predicted-a;
        if (abs(residual) <= 12.0/16777215.0) continue;
        ivec2 last = outer+axis;
        if (a>0.0 && a<1.0 && all(greaterThanEqual(last,ivec2(0))) && all(lessThan(last,size))) {
            float b = texelFetch(colortex6,last,0).r;
            float rate = slope-(b-a);
            if (b>0.0 && b<1.0 && abs(rate)>12.0/16777215.0) {
                float t = 1.0-residual/rate;
                if (t>=0.0 && t<=1.0) return float(i)+clamp(t,.01,.99);
            }
        }
        joined = false;
        return float(i)+.5;
    }
    return 2.0;
}

float waterBedSupport(ivec2 pixel, ivec2 axis, ivec2 size, float z, float nextZ, float f) {
    bool joined = true;
    float forward = waterBedReach(pixel+axis,axis,size,nextZ,nextZ-z,joined);
    float back = waterBedReach(pixel,-axis,size,z,z-nextZ,joined);
    // A three-wide witness needs one texel to either side of its centre.
    float first = clamp(min(forward,back-1.0),0.0,1.0);
    float second = clamp(min(forward-1.0,back),0.0,1.0);
    float coverage = mix(first,second,f);
    // At an occluding silhouette the two planes do not meet in the cell.
    // The half-texel estimate advances in discrete jumps. Use a fixed
    // response there to avoid amplifying those jumps as the centre moves.
    if (!joined) return sqrt(coverage);
    // Normalise by the nearer tap. A completely supported centre remains
    // at full strength as its tile changes from planar to mixed. Swapping
    // the two centres at f=.5 gives the same weight on either side.
    return min(1.0, coverage/(1.0-f));
}

bool traceWaterSteppedBed(vec3 surface,vec3 geometricNormal,vec3 shadingNormal,
                          float incidentIOR,float transmittedIOR,out WaterRefractionHit hit) {
    hit = WaterRefractionHit(ivec2(0),vec3(0),vec3(0),vec3(0),0.0,0.0,0.0,vec3(0),0,8);
    ivec2 size = textureSize(colortex6,0), tiles = textureSize(colortex11,0);
    if (any(lessThan(size,ivec2(10))) || any(lessThan(tiles,size/8))
        || any(greaterThan(tiles,(size+7)/8))) return false;
    vec3 up = normalize(geometricNormal), n = normalize(shadingNormal), ray = normalize(surface);
    if (!waterRefractFinite3(up) || !waterRefractFinite3(n) || !waterRefractFinite3(ray)
        || !(incidentIOR>0.0 && transmittedIOR>0.0) || dot(ray,up)>=0.0
        || dot(n,up)<.65 || dot(ray,n)>=0.0) return false;
    vec3 dir = refract(ray,n,incidentIOR/transmittedIOR);
    if (!waterRefractFinite3(dir) || dir.z>=-1e-6 || dot(up,dir)>=-1e-6) return false;
    dir = normalize(dir);

    vec4 a = gbufferProjection*vec4(surface,1.0);
    vec4 b = gbufferProjection*vec4(surface+64.0*dir,1.0);
    if (!(a.w>1e-6 && b.w>1e-6)) return false;
    vec3 first = .5 + .5*a.xyz/a.w, last = .5 + .5*b.xyz/b.w;
    if (!waterRefractFinite3(first) || !waterRefractFinite3(last)
        || first.z<0.0 || first.z>=1.0 || last.z<=first.z) return false;
    vec2 screen = first.xy*vec2(size);
    ivec2 source = ivec2(floor(screen));
    if (any(greaterThan(abs(screen-vec2(source)-.5),vec2(.005)))) return false;
    vec2 span = last.xy*vec2(size)-(vec2(source)+.5);
    vec2 speed = abs(span), stride = 1.0/max(speed,vec2(1e-8));
    vec2 rayDepth = vec2(first.z,last.z-first.z), clipW = vec2(a.w,b.w);
    ivec2 side = ivec2(sign(span)), steps = ivec2(0);
    float level = dot(surface,up), descent = -dot(dir,up), enter = 0.0;
    float crossing = -1.0;
    int cost = 0, fine = 0;
    for (int index=0; index<64; ++index) {
        ivec2 cell = source + min(side,ivec2(0)) + side*steps;
        if (any(lessThan(cell,ivec2(1))) || any(greaterThanEqual(cell+1,size))) return false;
        ivec2 tile = cell/8;
        if (any(greaterThanEqual(tile,tiles))) return false;
        vec4 interval = texelFetch(colortex11,tile,0);
        if (any(isnan(interval)) || any(isinf(interval)) || interval.x>interval.y
            || interval.y-interval.x>.00401 || abs(.5*(interval.x+interval.y)-level)>.006) return false;
        // The producer proves water continuity over the entire tile plus halo.
        // Mixed beds carry a nearest window depth. Level beds use world height.
        bool mixed = interval.w==-2.0 && interval.z>=0.0 && interval.z<1.0;
        if (!mixed && !(interval.z<=interval.w && interval.w-interval.z<=.00401
                        && interval.w<interval.x-.001)) return false;
        ivec2 edge = tile*8 + max(side,ivec2(0))*8;
        vec2 tileExit = vec2(max(abs(edge-source),ivec2(1)))*stride;
        float leave = min(1.0,min(tileExit.x,tileExit.y));
        if (leave<=enter) return false;
        cost = index+1;
        bool clearTile = mixed
            ? (first.z-interval.z)+rayDepth.y*leave < -2.0/16777215.0
            : level - descent*waterBedTravel(leave,clipW) > interval.w+.008;
        if (clearTile) {
            if (leave>=1.0) return false;
            steps = waterBedResume(speed,stride,leave);
        } else {
            if (++fine>24) return false;
            vec2 end = vec2(steps+1)*stride;
            leave = min(1.0,min(end.x,end.y));
            if (leave<=enter) return false;
            int result = waterBedCell(cell,vec2(source-cell),span,rayDepth,enter,leave,crossing);
            if (result<0) return false;
            if (result>0) break;
            if (leave>=1.0) return false;
            steps += ivec2(lessThanEqual(end,vec2(leave)));
            crossing = -1.0;
        }
        enter = leave;
    }
    if (crossing<0.0 || cost>=64) return false;
    float distance = waterBedTravel(crossing,clipW);
    if (!(distance>.005 && distance<64.0)) return false;
    // Only the first crossing can be shaded. Refit all nine paired receiver
    // samples and intersect their plane without depth interpolation error.
    ivec2 pixel;
    vec3 rgb,receiverNormal;
    float gap;
    WaterRefractionFootprint fit = WaterRefractionFootprint(ivec2(-1),vec3(0),vec3(0),0.0,false,false);
    vec3 provisional = surface+dir*distance;
    int reason = waterRefractInspect(provisional,surface,up,size,pixel,rgb,receiverNormal,gap,fit);
    // Do not retry missing water, broken pairs, foreground or screen bounds.
    if (reason!=0 && reason!=5) return false;
    vec2 projected;
    if (!waterRefractProject(provisional,size,projected)) return false;
    vec2 delta = projected-(vec2(pixel)+.5);
    ivec2 dx = ivec2(delta.x<0.0?-1:1,0), dy = ivec2(0,delta.y<0.0?-1:1);
    float z = texelFetch(colortex6,pixel,0).r;
    float zx = texelFetch(colortex6,pixel+dx,0).r, zy = texelFetch(colortex6,pixel+dy,0).r;
    ivec2 move = ivec2(0);
    if (reason==5 || !fit.filterable) {
        // Retry only across an observed depth break opposite the actual
        // filter taps. Shift by at most one centre per axis, never the ray.
        if (waterBedBreak(pixel,dx,z,zx)) move += dx;
        if (waterBedBreak(pixel,dy,z,zy)) move += dy;
        if (all(equal(move,ivec2(0)))) return false;
        ivec2 witness = pixel+move, verified;
        vec2 ndc = 2.0*(vec2(witness)+.5)/vec2(size)-1.0;
        vec4 centreView = gbufferProjectionInverse*vec4(ndc,0.,1.);
        if (!(centreView.w>1e-6)) return false;
        fit.valid = false;
        if (waterRefractInspect(centreView.xyz/centreView.w,surface,up,size,verified,rgb,receiverNormal,gap,fit)!=0
            || !fit.filterable || any(notEqual(verified,witness))) return false;
        // Restoring the actual centre is safe only if all four taps stay
        // in the new footprint, checked again after plane refinement.
        fit.pixel = pixel;
        fit.radiance = texelFetch(colortex5,pixel,0).rgb;
    }
    vec3 normal = dot(fit.normal,surface+dir*distance)<0.0 ? fit.normal : -fit.normal;
    if (dot(normal,dir)>=-1e-5) return false;
    float corrected = (fit.offset-dot(fit.normal,surface))/dot(fit.normal,dir);
    if (!(corrected>.005 && corrected<64.0) || abs(corrected-distance)>.02) return false;
    vec3 point = surface+dir*corrected;
    vec2 finalScreen;
    if (!waterRefractProject(point,size,finalScreen)
        || any(notEqual(ivec2(floor(finalScreen)),pixel))
        || any(greaterThan(abs(finalScreen-(vec2(source)+.5+span*crossing)),vec2(.125)))) return false;
    if (waterRefractInspect(point,surface,up,size,pixel,rgb,receiverNormal,gap,fit)!=0
        || abs(gap)>max(.002,abs(point.z)*2e-5)) return false;
    vec2 edgeDistance = min(finalScreen,vec2(size)-finalScreen);
    float confidence = smoothstep(0.0,8.0,min(edgeDistance.x,edgeDistance.y))
        * (1.0-smoothstep(48.0,64.0,corrected)) * (1.0-smoothstep(48.0,64.0,float(cost)));
    confidence *= 1.0-smoothstep(18.0,24.0,float(fine));
    vec2 offset = finalScreen-(vec2(pixel)+.5);
    ivec2 sideX = ivec2(offset.x<0.0?-1:1,0), sideY = ivec2(0,offset.y<0.0?-1:1);
    if (any(notEqual(sideX,dx)) || any(notEqual(sideY,dy))) {
        // Only a shifted axis would lose one of its proven taps.
        if ((move.x!=0 && sideX.x!=dx.x) || (move.y!=0 && sideY.y!=dy.y)) return false;
        zx = texelFetch(colortex6,pixel+sideX,0).r;
        zy = texelFetch(colortex6,pixel+sideY,0).r;
    }
    float supportX = waterBedSupport(pixel,sideX,size,z,zx,abs(offset.x));
    float supportY = waterBedSupport(pixel,sideY,size,z,zy,abs(offset.y));
    confidence *= min(supportX,supportY);
    if (confidence<=0.0) return false;
    hit.pixel=pixel; hit.position=point; hit.pathLength=corrected; hit.confidence=confidence;
    waterFilterRefraction(finalScreen,rgb,hit,true);
    hit.receiverNormal=normal; hit.steps=cost; hit.reason=0;
    return true;
}
#endif
#endif
