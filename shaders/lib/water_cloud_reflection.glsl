#ifndef AURORA_WATER_CLOUD_REFLECTION_INCLUDED
#define AURORA_WATER_CLOUD_REFLECTION_INCLUDED
// Read a post-deferred cloud record from the current frame. Source RGB is
// scene-linear and has no camera-path fog. A nonzero later owner rejects it.
// Screen samples cannot resolve subpixel holes in the native cloud geometry.
bool cloudRayRecord(ivec2 pixel, bool needInterior, out vec4 cloud, out float depth) {
    cloud = vec4(0.0);
    depth = 1.0;
    vec4 owner = texelFetch(colortex8, pixel, 0);
    vec4 source = texelFetch(colortex7, pixel, 0);
    if (any(notEqual(owner, vec4(0.0))) || !waterTraceFinite4(source)
        || source.b >= -1.0 || source.a >= 0.0 || source.a <= -1.0) return false;
#ifdef AURORA_NATIVE_CLOUD_QUADS
    bool fullPixel = source.r <= -1.0;
    if (needInterior && !fullPixel) return false;
    if (fullPixel) source.r = -source.r - 1.0;
#endif
    float bits = -source.b - 1.0;
    if (bits > 16777215.0 || bits != floor(bits)) return false;
    float opacityByte = floor(bits / 65536.0);
    float blueCode = bits - opacityByte * 65536.0;
    if (opacityByte < 1.0 || opacityByte > 255.0 || source.r < 0.0 || source.g < 0.0
        || source.r > 65504.0 || source.g > 65504.0) return false;
    cloud = vec4(source.rg, blueCode / 32767.5, opacityByte / 255.0);
    depth = -source.a;
    return true;
}


// The adapter reports the intrinsic unpremultiplied RGB, source opacity and
// recorded window depth of a uniquely visible native cloud face. Reprojection
// with four consistent samples is a screen-space approximation. A strict
// adapter can additionally require complete geometric coverage of each source pixel.
bool cloudRayTaps(ivec2 q, ivec2 containingPixel, ivec2 size, vec3 up, float planeY, out vec4 rgba) {
    vec3 positions[4];
    vec4 colors[4];
    for (int i=0; i<4; ++i) {
        ivec2 px=q+ivec2(i%2,i/2);
        if (any(lessThan(px,ivec2(0))) || any(greaterThanEqual(px,size))) return false;
        float depth;
        if (!cloudRayRecord(px,all(equal(px,containingPixel)),colors[i],depth) || !waterTraceUnproject(px,depth,size,positions[i]))
            return false;
        if (abs(dot(positions[i],up)-planeY)>.08) return false;
    }
    vec3 normal=cross(positions[1]-positions[0],positions[2]-positions[0]);
    float length2=dot(normal,normal);
    if (!(length2>1.e-8) || abs(dot(normal*inversesqrt(length2),up))<.998) return false;
    for (int i=1; i<4; ++i)
        if (any(greaterThan(abs(colors[i]-colors[0]),vec4(.002)))) return false;
    rgba=colors[0];
    return true;
}

// One measured angular seed. No seed means no newly inferred cloud.
bool sampleReflectedCloud(vec3 waterView, vec3 ray, vec3 up, ivec2 size, out vec3 intrinsic,
                          out float alpha, out vec3 cloudView) {
    intrinsic=vec3(0.); alpha=0.; cloudView=vec3(0.);
    float dy=dot(ray,up);
    vec2 screen; vec3 weighted; float k;
    if (dy<.025 || !waterTraceProject(ray,size,screen,weighted,k)
        || any(lessThan(screen,vec2(0.))) || any(greaterThanEqual(screen,vec2(size)))) return false;
    ivec2 seed=ivec2(floor(screen));
    vec4 record; float depth; vec3 seedView;
    if (!cloudRayRecord(seed,false,record,depth) || !waterTraceUnproject(seed,depth,size,seedView)) return false;
    float y=dot(seedView,up);
    float t=(y-dot(waterView,up))/dy;
    if (!(t>.01) || t>1536.) return false;
    cloudView=waterView+t*ray;
    if (!waterTraceProject(cloudView,size,screen,weighted,k)) return false;
    ivec2 origin=ivec2(floor(screen-.5));
    if (!cloudRayTaps(origin,ivec2(floor(screen)),size,up,y,record)) return false;
    intrinsic=record.rgb; alpha=record.a;
    return true;
}
#endif
