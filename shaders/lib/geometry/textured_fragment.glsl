// M8 keeps baked Minecraft shading, then converts RGB for scene composition.
#include "/lib/water_optics_capture.glsl"
#include "/lib/scene_color.glsl"
#ifdef APPLY_CLOUD_ATMOSPHERE
#include "/lib/clouds.glsl"
#endif

uniform sampler2D gtexture;

uniform float alphaTestRef = 0.1;

in vec2 texcoord;
in vec4 glcolor;

#if defined(AURORA_WATER_CLOUD_CAPTURE) && defined(APPLY_CLOUD_ATMOSPHERE)
#include "/lib/water_cloud_capture.glsl"
/* RENDERTARGETS: 0,8,7 */
layout(location = 2) out vec4 cloudSurfaceRecord;
layout(location = 1) out vec4 waterOpticsOwnership;
#elif defined(AURORA_WATER_OPTICS_ACTIVE)
/* RENDERTARGETS: 0,8 */
layout(location = 1) out vec4 waterOpticsOwnership;
#else
/* RENDERTARGETS: 0 */
#endif
layout(location = 0) out vec4 color;

void main() {
#if defined(AURORA_WATER_CLOUD_CAPTURE) && defined(APPLY_CLOUD_ATMOSPHERE)
    // Evaluate fragment derivatives while every lane is still active.
    bool usableFace = waterCloudUnderside();
#ifdef AURORA_NATIVE_CLOUD_QUADS
    bool fullPixel = waterCloudFullPixel();
#ifdef AURORA_NATIVE_CLOUD_CELLS
    vec2 cellBytes = waterCloudCellBytes();
#endif
#endif
#endif
	color = texture(gtexture, texcoord) * glcolor;
	if (color.a < alphaTestRef) {
		discard;
	}
    // RGB only: alpha coverage, discard and surface-data attachments stay unchanged.
    color.rgb = sceneFromDisplay(color.rgb);
#ifdef AURORA_WATER_OPTICS_ACTIVE
    waterOpticsOwnership = vec4(1.0, 0.0, 0.0, 0.0);
#if defined(AURORA_NATIVE_CLOUD_CELLS) && defined(AURORA_SKY_TEXTURE_DRAW)
    // One celestial overlay may add to the sky tag. This alone is not a sky.
    waterOpticsOwnership = vec4(16.0, 0.0, 1.0, 0.0) / 255.0;
#endif
#endif
#ifdef APPLY_CLOUD_ATMOSPHERE
    // Cloud source color changes only after its original coverage/discard decision.
#ifdef AURORA_WATER_CLOUD_CAPTURE
    vec3 intrinsic;
    color.rgb = applyCloudAtmosphere(color.rgb, intrinsic);
    cloudSurfaceRecord = waterEncodeCloud(intrinsic, color.a, usableFace);
#ifdef AURORA_NATIVE_CLOUD_QUADS
    if (fullPixel && cloudSurfaceRecord.a < 0.0) cloudSurfaceRecord.r = -(1.0 + cloudSurfaceRecord.r);
#endif
#ifdef AURORA_NATIVE_CLOUD_CELLS
    waterOpticsOwnership = vec4(128.0 / 255.0, cellBytes, 1.0 / 255.0);
#else
    waterOpticsOwnership = vec4(128.0 / 255.0, 0.0, 0.0, 1.0 / 255.0);
#endif
#else
    color.rgb = applyCloudAtmosphere(color.rgb);
#endif
#endif
}
