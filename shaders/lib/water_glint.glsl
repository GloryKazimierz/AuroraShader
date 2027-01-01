#ifndef AURORA_WATER_GLINT_INCLUDED
#define AURORA_WATER_GLINT_INCLUDED
#include "/lib/water_optics_settings.glsl"
#define WATER_CELESTIAL_GLINT 0 // [0 1]
#ifdef AURORA_WATER_OPTICS_ACTIVE
#if WATER_CELESTIAL_GLINT == 1
#define AURORA_WATER_GLINT_ACTIVE
#include "/lib/water_glint_model.glsl"
#include "/lib/water_fft_dynamics.glsl"
#if WATER_WAVES == 1 && WATER_SURFACE_DETAIL == 1
#define AURORA_WATER_CENTERED_GLINT
#include "/lib/water_fft_footprint.glsl"
#include "/lib/water_sun_ripples.glsl"
#endif
#include "/lib/water_interface_lighting.glsl"
// The sky halo also reads the phase when both lighting effects are active.
#ifndef AURORA_CELESTIAL_GLOW_INCLUDED
uniform int moonPhase;
#endif
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
vec3 applyWaterGlint(vec3 scene,ivec2 pixel,ivec2 size,vec3 impactNormal) {
#else
vec3 applyWaterGlint(vec3 scene,ivec2 pixel,ivec2 size) {
#endif
#if WATER_DIAGNOSTIC == 5 && defined(AURORA_WATER_DIAGNOSTIC_ACTIVE)
    waterDiagnosticRoughness = -1.0; // This pixel has not reached its BRDF evaluation.
#endif
    if(any(notEqual(textureSize(colortex7,0),size)) || any(notEqual(textureSize(colortex8,0),size))
       || any(notEqual(textureSize(depthtex0,0),size))) return scene;
    vec4 surface=texelFetch(colortex7,pixel,0),owner=texelFetch(colortex8,pixel,0);
#ifdef AURORA_WATER_IMPACT_ACTIVE
    owner = waterImpactOpticalOwner(owner);
#endif
    float z=texelFetch(depthtex0,pixel,0).r;
    if(!waterTraceFinite4(surface) || !waterTraceFinite4(owner) || !(z>=0.0 && z<1.0)
        || !(surface.a>=0.0 && surface.a<1.0) || abs(z-surface.a)>1.0/16777215.0
        || abs(dot(surface.xyz,surface.xyz)-1.0)>.001 || abs(owner.r*255.0-1.0)>.002
        || owner.a!=0.0 || owner.b<.05 || owner.b>1.0 || !waterResolveScalar(rainStrength)) return scene;
    vec3 point;
    if(!waterTraceUnproject(pixel,surface.a,size,point))return scene;
    vec3 n=surface.xyz,v=celestialUnit(-point),up=celestialUnit(upPosition);
#ifdef AURORA_WATER_IMPACT_RIPPLES_ACTIVE
    if (any(notEqual(impactNormal, vec3(0.0)))) n=impactNormal;
#endif
    if(!waterTraceFinite3(shadowLightPosition) || dot(shadowLightPosition,shadowLightPosition)<1e-8) return scene;
    vec3 l=celestialUnit(shadowLightPosition);
    float env=celestialEnvironmentWeight(), nl=dot(n,l),nv=dot(n,v),alt=dot(up,l);
    if(env<=0.0 || nl<=0.0 || nv<=0.0 || alt<=.01) return scene;
    float nh=dot(n,celestialUnit(v+l));
    // Even the widest calibrated lobe is negligible outside this range.
    if(nh<=.70) return scene;
    vec2 dx,dy;
#ifdef AURORA_WATER_CENTERED_GLINT
    // Match the centered pixel width on flat water. Retain the legacy
    // plane query for unsupported projections and near-horizon cases.
    // A tilted top can face the viewer above eye level. The old plane
    // query rejected those points; never create a horizontal glint there.
    if ((mat3(gbufferModelViewInverse) * point).y >= 0.0) return scene;
    if (!waterFftCenteredFootprint(point, vec2(size), dx, dy))
#endif
    if(!waterInterfaceFootprint(pixel,size,viewToPlayerPosition(point),dx,dy)) return scene;
    float roughness=mix(.060,.135,clamp(rainStrength,0.0,1.0));
    float alpha2=roughness*roughness;
#if WATER_WAVES == 1 && WATER_SURFACE_DETAIL == 1
#ifdef AURORA_WATER_FFT_ACTIVE
    alpha2+=waterFftMissingSlopeVariance(viewToPlayerPosition(point),dx,dy,float(WATER_WAVE_STRENGTH));
#else
    alpha2+=waterUnresolvedSlopeVariance(dx,dy,float(WATER_WAVE_STRENGTH));
#endif
#endif
#ifdef AURORA_WATER_CENTERED_GLINT
    // Resolve a small part of the dry glint into wind ripples. Use a
    // smooth fade at grazing angles and leave the moon and rain alone.
    float crestScale = 1.0;
    float elevation = min(dot(up,v),alt);
    if(nh > .85 && elevation > .10 && rainStrength < 1.0 && WATER_WAVE_STRENGTH > 0.0
       && dot(l,celestialUnit(sunPosition)) >= 0.0) {
        float s = clamp(float(WATER_WAVE_STRENGTH),0.0,1.0);
        float support = s*(2.0-s)*(1.-clamp(rainStrength,0.0,1.0))
                      * smoothstep(.10,.22,elevation)
                      * smoothstep(.09,.22,min(nv,nl))
                      * smoothstep(.85,.95,nh);
        float broadAlpha2 = alpha2;
        waterSunRipples(viewToPlayerPosition(point),dx,dy,support,n,alpha2);
        nv = dot(n,v);
        nl = dot(n,l);
        // Keep the former peak as the roughness narrows.
        crestScale = alpha2 / broadAlpha2;
    }
#endif
#if WATER_DIAGNOSTIC == 5 && defined(AURORA_WATER_DIAGNOSTIC_ACTIVE)
    waterDiagnosticRoughness = sqrt(alpha2);
#endif
    float brdf=waterGlintBRDF(n,v,l,alpha2,waterParams().refractiveIndex);
    if(brdf<=0.0)return scene;
    // A perturbed normal can pass the view tangent while its water face
    // stays visible. Fade the last fraction of the lobe before it vanishes.
    // Cap the width at half the flat face cosine to preserve horizon glints.
    float edgeWidth = min(0.020,0.5*max(dot(up,v),0.0001));
    float facing = smoothstep(0.0,edgeWidth,nv);
    // Tone mapping makes even a tiny fraction of a bright sun glint visible.
    facing *= facing;
// Use the captured receiver for shadow bias, even on a bright ripple.
#if defined(AURORA_WATER_IMPACT_RIPPLES_ACTIVE) || defined(AURORA_WATER_CENTERED_GLINT)
    float visible=waterInterfaceVisibility(point,surface.xyz,l);
#else
    float visible=waterInterfaceVisibility(point,n,l);
#endif
    if(visible<=0.0)return scene;
    bool moon=dot(l,celestialUnit(sunPosition))<0.0;
    float lunar=.5+.5*cos(6.2831853*float(clamp(moonPhase,0,7))/8.0);
    vec3 light=moon?vec3(.045,.064,.105)*lunar
                   :mix(vec3(1.50,.57,.20),vec3(1.10,1.04,.92),smoothstep(.04,.50,alt));
    // The low sun illuminates through a longer stretch of atmosphere.
    // Ease out the extra attenuation by daylight. Apply it only to the
    // solar source so foam, cloud and shadow visibility stay multiplicative.
    if (!moon) light *= mix(0.025, 1.0, smoothstep(0.08, 0.62, alt));
#ifdef AURORA_WATER_CENTERED_GLINT
    // Return the missing share to the sides of a daylight glint. Under
    // the Beckmann slope density exp(-u), E[u] = 1 and E[u*u] = 2.
    // The polynomial averages to one and vanishes at the peak. Ease in
    // with solar elevation to keep the existing low-sun highlight rolloff.
    if (crestScale < 1.0 && alt > .43) {
        // Use the perturbed normal and the same half-vector as the BRDF.
        // Its positive return above guarantees a valid denominator.
        float cosine = dot(n,normalize(v+l));
        float cosine2 = cosine*cosine;
        float u = max(0.0,1.0-cosine2)/(alpha2*cosine2);
        float shoulderWeight = (1.0-crestScale)*smoothstep(.43,.60,alt);
        crestScale += shoulderWeight*u*(.8+.1*u);
    }
    light *= crestScale;
#endif
    float exposure=facing*nl*brdf*visible*smoothstep(.05,.8,owner.b)*env*smoothstep(.01,.12,alt)
                  *(1.0-.92*clamp(rainStrength,0.0,1.0));
#if FOG_ENABLED != 0
    exposure*=fogTransmission(point);
#endif
#ifdef AURORA_WATER_CLOUD_CAPTURE
    // A ripple changes the reflected view but not the direction to the light.
    // Only a current observation on the water-to-light ray can reduce the glint.
    vec3 unusedRGB, cloudPosition;
    float opacity;
    if (sampleReflectedCloud(point, l, up, size, unusedRGB, opacity, cloudPosition))
        exposure *= 1.0 - opacity;
#endif
    vec3 color=scene+exposure*light;
    return waterTraceFinite3(color) && all(lessThanEqual(color,vec3(65504.0))) ? color : scene;
}
#endif
#endif
#endif
