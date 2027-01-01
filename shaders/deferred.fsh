#version 330 compatibility
#include "/lib/lighting_settings.glsl"
#include "/lib/lighting.glsl"
#include "/lib/shadow.glsl"
#include "/lib/celestial_lighting.glsl"
#include "/lib/fog.glsl"
#include "/lib/water_scene_snapshot.glsl"
#include "/lib/water_optics_capture.glsl"
#include "/lib/water_window_settings.glsl"
uniform sampler2D colortex0;
uniform sampler2D colortex1;
uniform sampler2D colortex2;
uniform sampler2D depthtex2;

// Explicit precision and clears: a sky/background pixel must be invalid.
// RGBA16 avoids visible 8-bit quantization of rotating view-space normals.
/*
const int colortex1Format = RGBA16;
const int colortex2Format = RG16;
*/
const bool colortex1Clear = true;
const vec4 colortex1ClearColor = vec4(0.5, 0.5, 0.5, 0.0);
const bool colortex2Clear = true;
const vec4 colortex2ClearColor = vec4(0.0, 0.0, 0.0, 0.0);

// Water tracing infrastructure: full-resolution, read-only throughout later geometry.
// Buffer 5 stores pre-camera-fog linear radiance and validity; buffer 6 stores matched depth.
/*
const int colortex5Format = RGBA16F;
const int colortex6Format = R32F;
*/
const bool colortex5Clear = true;
const bool colortex6Clear = true;
const vec4 colortex5ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
const vec4 colortex6ClearColor = vec4(1.0, 0.0, 0.0, 0.0);

#ifdef AURORA_WATER_OPTICS_ACTIVE
uniform sampler2D colortex8;
#ifdef AURORA_WATER_CLOUD_CAPTURE
uniform sampler2D colortex7;
#endif
/*
const int colortex7Format = RGBA32F;
const int colortex8Format = RGBA8;
const int colortex9Format = R16F;
*/
const bool colortex7Clear = true;
const bool colortex8Clear = true;
const bool colortex9Clear = true;
const vec4 colortex7ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
const vec4 colortex8ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
const vec4 colortex9ClearColor = vec4(-1.0, 0.0, 0.0, 0.0);
/* RENDERTARGETS: 0,5,6,7,8,9 */
layout(location = 3) out vec4 waterOpticsSurfaceReset;
layout(location = 4) out vec4 waterOpticsOwnershipReset;
layout(location = 5) out float waterOpticsDirectionalData;
#else
/* RENDERTARGETS: 0,5,6 */
#endif
layout(location = 0) out vec4 color;
layout(location = 1) out vec4 waterSceneColor;
layout(location = 2) out float waterSceneDepth;
in vec2 texcoord;
void main() {
    // Integer texel fetch avoids blending normals across object silhouettes.
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    vec4 scene = texelFetch(colortex0, pixel, 0);
    vec4 surface = texelFetch(colortex1, pixel, 0);
    color = scene;
    waterSceneColor = vec4(0.0);
    waterSceneDepth = 1.0;
#ifdef AURORA_WATER_OPTICS_ACTIVE
    // Read early ownership from the main side below, and explicitly reset the
    // alternate side for the later water/transparent phase. Both flip normally.
    waterOpticsSurfaceReset = vec4(0.0);
    waterOpticsOwnershipReset = vec4(0.0);
    waterOpticsDirectionalData = -1.0;
#ifdef AURORA_WATER_WINDOW_ACTIVE
    // The water draw replaces #7 and #8. Keep a separate positive sky
    // observation in #9, leaving W1 completely empty for the geometry DDA.
    if (isEyeInWater == 1 && surface.a == 0.0) {
        ivec2 extent = textureSize(colortex0,0);
        if (all(equal(extent,textureSize(colortex8,0))) && all(equal(extent,textureSize(colortex1,0)))
            && all(equal(extent,textureSize(depthtex1,0))) && all(equal(extent,textureSize(depthtex2,0)))) {
            vec4 waterClearSkyTag = floor(texelFetch(colortex8,pixel,0)*255.0+0.5);
            if (all(equal(waterClearSkyTag,vec4(64.0,1.0,0.0,0.0)))
                && texelFetch(depthtex1,pixel,0).r == 1.0 && texelFetch(depthtex2,pixel,0).r == 1.0)
                waterOpticsDirectionalData = WATER_CLEAR_SKY;
        }
    }
#endif
#ifdef AURORA_WATER_CLOUD_CAPTURE
    if (surface.a == 0.0 && all(equal(textureSize(colortex7, 0), textureSize(colortex0, 0)))
        && all(equal(textureSize(colortex8, 0), textureSize(colortex0, 0)))) {
        vec4 owner = texelFetch(colortex8, pixel, 0);
#ifdef AURORA_NATIVE_CLOUD_CELLS
        // Additive tags distinguish one clear background, optionally with
        // one celestial overlay, from uninitialized data or an early blocker.
        vec4 skyCode = floor(owner * 255.0 + 0.5);
        if ((all(equal(skyCode, vec4(64.0, 1.0, 0.0, 0.0))) ||
             all(equal(skyCode, vec4(80.0, 1.0, 1.0, 0.0)))) &&
            all(equal(textureSize(depthtex1, 0), textureSize(colortex0, 0))) &&
            all(equal(textureSize(depthtex2, 0), textureSize(colortex0, 0))) &&
            texelFetch(depthtex1, pixel, 0).r == 1.0 && texelFetch(depthtex2, pixel, 0).r == 1.0)
            waterOpticsSurfaceReset = vec4(0.0, 0.0, 0.0, -4096.0);
#endif
        if (abs(owner.r * 255.0 - 128.0) < 0.01 && abs(owner.a * 255.0 - 1.0) < 0.01) {
            vec4 raw = texelFetch(colortex7, pixel, 0);
#ifdef AURORA_NATIVE_CLOUD_CELLS
            if (raw.a < 0.0 && raw.a > -2048.0 && raw.b >= 65536.0) {
                // Keep the empty scene snapshot (5/6) intact. In RGBA32F each
                // two-unit interval holds one cell byte plus a linear channel.
                vec2 offset = floor(owner.gb * 255.0 + 0.5) * 2.0;
                raw.r += raw.r <= -1.0 ? -offset.x : offset.x;
                raw.g += offset.y;
#else
            if (raw.a < 0.0 && raw.a > -1.0 && raw.b >= 65536.0) {
#endif
                // Negative B distinguishes carried early clouds from later cloud draws.
                waterOpticsSurfaceReset = vec4(raw.rg, -(1.0 + raw.b), raw.a);
            }
        }
    }
#endif
#endif
    if (surface.a > 0.5) {
        // The opaque hand can replace color and depth after the depthtex2
        // copy, leaving normals and light levels from the world behind it.
        // Keep the foreground RGB/alpha and the cleared auxiliary outputs.
        ivec2 extent = textureSize(colortex0, 0);
        if (any(notEqual(textureSize(depthtex1, 0), extent))) return;
        float surfaceDepth = texelFetch(depthtex1, pixel, 0).r;
        if (isnan(surfaceDepth) || isinf(surfaceDepth) || surfaceDepth < 0.0 || surfaceDepth > 1.0) return;
        // Without a matching pre-hand image keep ordinary world lighting.
        // A negative sentinel also prevents an unverified reflection hit.
        float preHandDepth = -1.0;
        if (all(equal(textureSize(depthtex2, 0), extent))) {
            preHandDepth = texelFetch(depthtex2, pixel, 0).r;
            if (surfaceDepth < preHandDepth && preHandDepth <= 1.0) return;
        }
        vec2 levels = texelFetch(colortex2, pixel, 0).rg;
        vec3 normalView = decodeNormal(surface.rgb);
        // Preserve the native lightmap when the world has no sun to cast
        // a directional shadow. Keep the pre-fog scene available to optics.
        float visibility = 0.0;
        if (hasSkylight && !auroraEndBiome) {
            visibility = shadowVisibility(pixel, normalView, shadowLightPosition);
#if SCENE_COLOR_MODE != 0 && DEBUG_VIEW == 0
            // Overcast skies soften the added directional contrast. Use the
            // same weight for light, tint and the pre-fog directional fraction.
            // The shadow map and its visibility debug view remain geometric.
            float overcast = smoothstep(0.0, 1.0, rainStrength) * celestialEnvironmentWeight();
            visibility *= mix(1.0, 0.20, overcast);
#endif
            color.rgb = lightScene(scene.rgb, normalView, levels, visibility);
            color.rgb = applyCelestialPalette(color.rgb, normalView, levels, visibility);
        }
        // Fog is added AFTER direct/ambient lighting, so shadows cannot darken its color.
        // Capture the same lit surface before applying camera-to-surface atmosphere.
        // Later reflection/transmission rays need their own path-dependent attenuation.
        encodeWaterSceneSnapshot(color.rgb, surface.a, surfaceDepth,
            preHandDepth, waterSceneColor, waterSceneDepth);
#ifdef AURORA_WATER_OPTICS_ACTIVE
        ivec2 ownershipSize = textureSize(colortex8, 0);
        if (waterSceneColor.a == 1.0 && waterSceneDepth >= 0.0 && waterSceneDepth < 1.0
            && all(equal(ownershipSize, textureSize(colortex0, 0)))
            && all(greaterThanEqual(pixel, ivec2(0))) && all(lessThan(pixel, ownershipSize))) {
            // W1 radiance/depth and native color remain unchanged. Only this new
            // fraction is invalidated by an unresolved early transparent layer.
            if (texelFetch(colortex8, pixel, 0).r == 0.0) {
                waterOpticsDirectionalData = waterOpticsDirectionalFraction(
                    diffuseTerm(normalView), levels, visibility);
            }
        }
#endif
        if (surfaceDepth < 1.0) {
            vec2 screenUV = (vec2(pixel) + 0.5) / vec2(textureSize(depthtex1, 0));
            color.rgb = applyAtmosphericFog(color.rgb, reconstructViewPosition(screenUV, surfaceDepth));
        }
    }
    // Alpha is unchanged. Iris flips colortex0 after this fullscreen pass.
    // Most transparent geometry renders afterward using its original shading.
}
