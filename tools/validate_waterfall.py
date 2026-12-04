"""Compare legacy stages across the fluid ID split and exercise the active waterfall paths."""
import re
from compile_glsl import ROOT, SHADERS, expand


MATERIAL_CLASS = """int waterMaterialClass(vec2 material) {
if (material.y != 1.0) return 0;
if (material.x == 10001.0) return 1;
if (material.x == 10006.0) return 2;
return 0;
}
"""

WORLD_PHASE = """vec3 waterFlowPosition(vec3 playerPosition) {
vec3 anchor = vec3(uvec3(cameraPositionInt) & uvec3(127u));
return mod(anchor + cameraPositionFract + playerPosition, 128.0);
}
"""


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('Waterfall compatibility fragment changed: ' + before)
    return source.replace(before, after, 1)


def legacy_selection(program, source, options, starting=None):
    """Map the two water IDs to the pinned single ID for older raw-source comparisons.

    Only the three affected stages are adapted. Disable the newly introduced artistic
    option for these historical snapshots, then inline three known equivalent expressions.
    All actual gates, captures and the shader option itself are tested on unmodified source.
    """
    from validate import select

    changed = ('gbuffers_water.vsh', 'gbuffers_water.fsh', 'shadow.vsh')
    if program not in changed:
        return select(source, options, starting)
    body, macros = select(source, dict(options, WATER_FALLING_STREAKS=0), starting)
    if MATERIAL_CLASS.splitlines()[0] in body:
        body = replace_once(body, MATERIAL_CLASS, '')
        if program == 'gbuffers_water.vsh':
            body = replace_once(body, 'int material = waterMaterialClass(mc_Entity);\nwaterSurface = material != 0 ? 1 : 0;',
                                'waterSurface = (mc_Entity.x == 10001.0 && mc_Entity.y == 1.0) ? 1 : 0;')
        elif program == 'shadow.vsh':
            body = replace_once(body, 'causticWaterMaterial = waterMaterialClass(mc_Entity) != 0 ? 1 : 0;',
                                'causticWaterMaterial = mc_Entity.x == 10001.0 && mc_Entity.y == 1.0 ? 1 : 0;')
    if program == 'gbuffers_water.fsh':
        if macros.get('waterMask') != 'waterSurface':
            raise ValueError('Disabled waterfall must retain the original binary varying')
        body = re.sub(r'\bwaterMask\b', 'waterSurface', body)
        if 'AURORA_WATER_FLOW_ACTIVE' in macros:
            body = replace_once(body, WORLD_PHASE, '')
            body = replace_once(body, 'vec3 position=waterFlowPosition(playerPosition);',
                                'vec3 anchor=vec3(uvec3(cameraPositionInt)&uvec3(127u));\n'
                                'vec3 position=mod(anchor+cameraPositionFract+playerPosition,128.0);')
            body = replace_once(body, 'vec3 playerPosition = viewToPlayerPosition(fogView);\n'
                                'if (waterFlowFrame(flowDx,flowDy,normalView,playerPosition,ripple,sideWeight)) {',
                                'if (waterFlowFrame(flowDx,flowDy,normalView,viewToPlayerPosition(fogView),ripple,sideWeight)) {')
    return body, macros


def check_falling_water():
    from validate import FEATURE, require, select, routing
    from validate_settings_profiles import option_definitions, parse_properties

    options = option_definitions(ROOT)
    require(options['WATER_FALLING_STREAKS']['values'] == ('0','1','2','3')
            and options['WATER_FALLING_STREAKS']['default'] == '2', 'Falling water intensity domain')
    properties = parse_properties((SHADERS / 'block.properties').read_text(encoding='utf8'))
    for material, levels in ((10001, range(8)), (10006, range(8, 16))):
        tokens = properties['block.'+str(material)].split()
        require(len(tokens) == 8 and set(tokens) == {f'minecraft:water:level={i}' for i in levels},
                f'Unexpected selector for fluid material {material}')
    base = {FEATURE: True, 'WATER_OPTICS':1, 'WATER_STYLE':1, 'WATER_FLOW':1, 'WATER_WAVES':1,
            'WATER_SURFACE_DETAIL':1, 'SCENE_COLOR_MODE':1, 'DEBUG_VIEW':0, 'WATER_DIAGNOSTIC':0}
    disabled = ({FEATURE:False}, {'WATER_OPTICS':0}, {'WATER_STYLE':0}, {'WATER_FLOW':0}, {'WATER_WAVES':0},
                {'WATER_SURFACE_DETAIL':0}, {'SCENE_COLOR_MODE':0}, {'DEBUG_VIEW':7}, {'WATER_DIAGNOSTIC':1},
                {'WATER_DIAGNOSTIC':4}, {'WATER_DIAGNOSTIC':8})
    sources = [expand(SHADERS / ('gbuffers_water.'+ext)) for ext in ('vsh','fsh')]
    count = 0
    for override in ({}, *disabled):
        off = dict(base, **override, WATER_FALLING_STREAKS=0)
        reference = [select(source, off)[0] for source in sources]
        for level in range(4):
            active = not override and level != 0
            current = [select(source, dict(off,WATER_FALLING_STREAKS=level)) for source in sources]
            (vert, vm), (frag, fm) = current
            require(all(('AURORA_WATER_FALLING_STREAKS_ACTIVE' in macros) == active for macros in (vm, fm)),
                    f'Vertex/fragment waterfall gates {override}, intensity {level}')
            require(MATERIAL_CLASS in vert and 'int material = waterMaterialClass(mc_Entity);' in vert,
                    'Water capture must use both fluid IDs')
            require(('waterSurface = 2;' in vert) == active and ('vec3 waterFallingStreaks(' in frag) == active
                    and ('if (waterSurface == 2' in frag) == active, 'Waterfall exterior tag and RGB consumer must agree')
            require(routing(frag) == routing(reference[1]), 'Waterfall unexpectedly changes MRT routing')
            if active:
                require('int waterMask = min(waterSurface, 1);' in frag, 'Existing interfaces expect binary water')
            else:
                require(vert == reference[0] and frag == reference[1], 'Inactive waterfall changes a selected stage')
            count += 1
    shadow, _ = select(expand(SHADERS / 'shadow.vsh'), dict(base, WATER_CAUSTICS=1, SHADOWS_ENABLED=True))
    require(MATERIAL_CLASS in shadow and 'causticWaterMaterial = waterMaterialClass(mc_Entity) != 0 ? 1 : 0;' in shadow,
            'Caustics must classify falling water and ordinary water identically')
    print(f'PASS: {count} waterfall vertex/fragment gates, 16 water states, capture and shadow material agreement', flush=True)
