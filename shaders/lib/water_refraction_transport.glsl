#ifndef AURORA_WATER_REFRACTION_TRANSPORT_INCLUDED
#define AURORA_WATER_REFRACTION_TRANSPORT_INCLUDED
#include "/lib/water_refraction_tiles.glsl"
#if WATER_REFRACTION > 0
vec3 waterRefractedTransport(WaterRefractionHit hit,vec3 surfaceView,vec3 up,
                            float lightCosine,float waterIOR,vec2 levels,vec3 skySource) {
    WaterParams params=waterParams();
    float drop=dot(surfaceView-hit.position,up)*params.worldBlockMeters;
    float viewMeters=hit.pathLength*params.worldBlockMeters;
    float waterCosine=sqrt(max(1.0-(1.0-lightCosine*lightCosine)/(waterIOR*waterIOR),0.0));
    float lightMeters=drop/max(waterCosine,.001);
    // Transport is linear in nonnegative receiver light at a fixed endpoint.
    // Only the direct portion traverses the incoming leg and can be focused.
    // Give the sky source to the indirect leg exactly once.
    vec3 indirect=waterTransportRadiance(hit.indirectRadiance,0.0,viewMeters,lightMeters,
                                        levels.x,levels.y,skySource);
#ifdef AURORA_WATER_CAUSTICS_ACTIVE
    float causticGain=1.0;
    vec2 footprintX,footprintY;
    // Every color ray owns its actual endpoint, fitted receiver normal and q.
    // Never substitute source-pixel metadata for a displaced refraction hit.
    if(float(WATER_CAUSTICS_STRENGTH)>0.0 && WATER_WAVES!=0 && float(WATER_WAVE_STRENGTH)>0.0
       && hit.directShare>0.0 && waterCausticPixelFootprint(hit.position,textureSize(colortex5,0),
        gbufferProjection,gbufferProjectionInverse,gbufferModelViewInverse,footprintX,footprintY)) {
        vec3 receiverNormal=normalize(mat3(gbufferModelViewInverse)*hit.receiverNormal);
        vec3 lightWorld=mat3(gbufferModelViewInverse)*celestialUnit(shadowLightPosition);
        causticGain=waterShadowCausticGain(viewToPlayerPosition(surfaceView),
            viewToPlayerPosition(hit.position),receiverNormal,lightWorld,hit.directShare,
            footprintX,footprintY,waterIOR);
    }
    return indirect+waterTransportRadiance(hit.directRadiance,1.0,viewMeters,lightMeters,
                                           levels.x,levels.y,vec3(0.0),causticGain);
#else
    return indirect+waterTransportRadiance(hit.directRadiance,1.0,viewMeters,lightMeters,
                                           levels.x,levels.y,vec3(0.0));
#endif
}
vec3 applyWaterRefractionTransport(vec3 sameRay,vec3 surfaceView,vec3 up,vec3 normal,
                                   float lightCosine,vec2 levels,vec3 skySource) {
    WaterParams params=waterParams();
    float greenIOR=params.refractiveIndex;
#if WATER_DISPERSION == 1
    // IAPWS R9-97 Eq.1 at 293.15 K, 998.207 kg/m^3:
    // representative R/G/B wavelengths 650/550/450 nm. Three RGB samples are
    // an approximation, not spectral rendering or a temperature simulation.
    greenIOR=1.334682548;
#endif
    WaterRefractionHit greenHit;
    if(!selectWaterRefraction(surfaceView,up,normal,1.0,greenIOR,WATER_REFRACTION_STEPS,greenHit))return sameRay;
#ifdef AURORA_WATER_DIAGNOSTIC_ACTIVE
    waterDiagnosticPath=greenHit.pathLength*params.worldBlockMeters;waterDiagnosticPathKind=2;
#endif
    vec3 green=waterRefractedTransport(greenHit,surfaceView,up,lightCosine,greenIOR,levels,skySource);
    vec3 result=mix(sameRay,green,greenHit.confidence);
#if WATER_DISPERSION == 1
    WaterRefractionHit redHit,blueHit;
    bool redValid=selectWaterRefraction(surfaceView,up,normal,1.0,1.331667825,WATER_REFRACTION_STEPS,redHit);
    bool blueValid=selectWaterRefraction(surfaceView,up,normal,1.0,1.339607890,WATER_REFRACTION_STEPS,blueHit);
    // A missing color ray falls back to the coherent center result; it never
    // creates a colored hole by borrowing an invalid or foreground sample.
    if(redValid && blueValid) {
        vec3 red=waterRefractedTransport(redHit,surfaceView,up,lightCosine,1.331667825,levels,skySource);
        vec3 blue=waterRefractedTransport(blueHit,surfaceView,up,lightCosine,1.339607890,levels,skySource);
        float confidence=min(greenHit.confidence,min(redHit.confidence,blueHit.confidence));
        result=mix(sameRay,vec3(red.r,green.g,blue.b),confidence);
    }
#endif
    return result;
}
#endif
#endif
