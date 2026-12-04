#ifndef AURORA_WATER_MATERIAL_GLSL
#define AURORA_WATER_MATERIAL_GLSL

// 0 = other draw, 1 = source or lateral flow, 2 = falling fluid.
// A waterlogged block's model and its fluid are separate Iris draws.
int waterMaterialClass(vec2 material) {
    if (material.y != 1.0) return 0;
    if (material.x == 10001.0) return 1;
    if (material.x == 10006.0) return 2;
    return 0;
}

#endif
