// Shared Base-330 vertex stage. Geometry writes scene color before final.

out vec2 texcoord;
out vec4 glcolor;

void main() {
#ifdef AURORA_CLOUD_QUAD_VERTEX
    // Both native face windings trace the same four boundaries cyclically.
#ifdef AURORA_NATIVE_CLOUD_CELLS
    cloudActualView = (gl_ModelViewMatrix * gl_Vertex).xyz;
#endif
    int corner = gl_VertexID % 4;
    cloudQuadUV = vec2(corner == 1 || corner == 2 ? 1.0 : 0.0, corner >= 2 ? 1.0 : 0.0);
#endif
	gl_Position = ftransform();
	texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;
	glcolor = gl_Color;
}