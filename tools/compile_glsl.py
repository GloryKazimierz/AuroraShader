"""Optional offline GLSL compile/link matrix; does not run Iris or a GPU.

Run with: python -B tools/compile_glsl.py
Requires glslangValidator on PATH (or --compiler PATH). No downloads.
"""
from pathlib import Path
from functools import lru_cache
from itertools import product
import argparse
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHADERS = ROOT / 'shaders'

@lru_cache(maxsize=None)
def expand(path, chain=()):
    path = path.resolve()
    if path in chain or SHADERS.resolve() not in path.parents:
        raise ValueError('Invalid include: ' + str(path))
    source = path.read_text(encoding='utf-8')
    return re.sub(r'^#include "([^"]+)"\s*$',
                  lambda m: expand(SHADERS / m[1].lstrip('/'), chain + (path,)),
                  source, flags=re.M)

def configure(source, overrides):
    lines = []
    for line in source.splitlines():
        match = re.match(r'^\s*(?://\s*)?#define\s+(\w+)\b', line)
        if match and match[1] in overrides:
            key, value = match[1], overrides[match[1]]
            line = ('//#define ' + key) if value is False else '#define ' + key + ' ' + str(value)
        lines.append(line)
    # Distinct compile-only placeholders. Iris provides actual stage constants at runtime.
    lines[1:1] = ['#define MC_RENDER_STAGE_SKY 4', '#define MC_RENDER_STAGE_STARS 5', '#define MC_RENDER_STAGE_VOID 6']
    if overrides.get('IRIS_FEATURE_PER_BUFFER_BLENDING'):
        lines.insert(1, '#define IRIS_FEATURE_PER_BUFFER_BLENDING')
    for feature in ('IRIS_FEATURE_COMPUTE_SHADERS','IRIS_FEATURE_CUSTOM_IMAGES'):
        if overrides.get(feature):lines.insert(1,'#define '+feature)
    return '\n'.join(lines) + '\n'

def scene_aa_configurations():
    """Final-pass modes and bypasses on the live scene pipeline."""
    for aa in (0, 1, 2):
        for hdr, tone, exposure in product((0, 1), (0, 1), (-2.0, 0.0, 2.0)):
            yield 'final',dict(SCENE_AA=aa, SCENE_COLOR_MODE=hdr, TONE_MAPPING=tone, EXPOSURE=exposure)
        for debug in range(1,10):
            yield 'final',dict(SCENE_AA=aa, DEBUG_VIEW=debug)
        for diagnostic, support in product(range(1,9), (False, True)):
            yield 'final',dict(SCENE_AA=aa, WATER_DIAGNOSTIC=diagnostic, IRIS_FEATURE_PER_BUFFER_BLENDING=support)


def water_debug_configurations():
    """M0 live debug paths, without multiplying unrelated graphics controls."""
    for debug, mode in product((7, 8, 9), (0, 1)):
        for path in sorted(SHADERS.glob('*.vsh')):
            yield path.stem, dict(DEBUG_VIEW=debug, SCENE_COLOR_MODE=mode)
        for style, waves, detail in product((0, 1), repeat=3):
            if (style, waves, detail) == (1, 1, 1):
                continue  # Already covered by the all-program default above.
            yield 'gbuffers_water', dict(DEBUG_VIEW=debug, SCENE_COLOR_MODE=mode,
                                        WATER_STYLE=style, WATER_WAVES=waves,
                                        WATER_SURFACE_DETAIL=detail)


def water_optics_configurations():
    """All producers and consumers, independent capability and bypass gates."""
    enabled = dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, WATER_OPTICS=1)
    variants = ({}, {'IRIS_FEATURE_PER_BUFFER_BLENDING': False}, {'WATER_OPTICS': 0},
                {'SCENE_COLOR_MODE': 0}, {'DEBUG_VIEW': 8}, {'WATER_STYLE': 0})
    for variant in variants:
        for path in sorted(SHADERS.glob('*.vsh')):
            yield path.stem, dict(enabled, **variant)
    # Exercise both target layouts and both consumers of the lake surface record.
    for caustics in (0, 1):
        for program in ('shadow', 'gbuffers_water', 'composite1'):
            yield program, dict(enabled, WATER_LAKE_GUARD=1, WATER_CAUSTICS=caustics)
    # The reflected sky can also be selected independently of screen reflections.
    for variant in ({}, {'WATER_SCREEN_REFLECTIONS':0}, {'AURORA_ENABLED':0},
                    {'IRIS_FEATURE_PER_BUFFER_BLENDING':False}, {'DEBUG_VIEW':7},
                    {'WATER_OPTICS':0}, {'SCENE_COLOR_MODE':0}):
        yield 'composite1', dict(enabled,WATER_AURORA_REFLECTION=1,**variant)
    for variant in ({}, {'WATER_SCREEN_REFLECTIONS':0}, {'WATER_AURORA_REFLECTION':0},
                    {'AURORA_ENABLED':0}, {'DEBUG_VIEW':7}, {'WATER_DIAGNOSTIC':2}):
        options = dict(enabled,WATER_AURORA_REFLECTION=1,WATER_AURORA_FILTER=1)
        yield 'composite1', {**options, **variant}
    impact = dict(enabled, WATER_FOAM=1, WATER_IMPACT_FOAM=1)
    for variant in ({}, {'WATER_DIAGNOSTIC':3}, {'WATER_FOAM':2}, {'WATER_REFRACTION':1},
                    {'WATER_FOAM':0}, {'WATER_DIAGNOSTIC':2}, {'IRIS_FEATURE_PER_BUFFER_BLENDING':False},
                    {'WATER_TEMPORAL':1}, {'WATER_FALLING_STREAKS':0, 'WATER_FLOW':0}):
        for program in ('gbuffers_water', 'composite', 'composite1', 'composite5'):
            yield program, {**impact, **variant}
    ripples = dict(enabled, WATER_IMPACT_RIPPLES=1)
    for variant in ({'WATER_FOAM':0}, {'WATER_FOAM':1,'WATER_IMPACT_FOAM':1},
                    {'WATER_FOAM':2,'WATER_IMPACT_FOAM':1,'WATER_TEMPORAL':1},
                    {'WATER_REFRACTION':3,'WATER_CELESTIAL_GLINT':1}, {'WATER_SCREEN_REFLECTIONS':0},
                    {'WATER_TEMPORAL':1,'WATER_FOAM':0},
                    {'WATER_TEMPORAL':1,'WATER_FOAM':1,'WATER_WAVE_SPEED':0},
                    {'WATER_AURORA_REFLECTION':1,'WATER_AURORA_FILTER':1},
                    {'IRIS_FEATURE_PER_BUFFER_BLENDING':False}, {'WATER_DIAGNOSTIC':3}):
        for program in ('gbuffers_water', 'composite1', 'composite5'):
            yield program, {**ripples, **variant}
    # The waterfall can disturb a calm pool independently of the wind.
    # Compile both foam routes with and without ripple and temporal history.
    for strength,speed,foam,contact,ripples,temporal in product((0.,.6),(0,1,2),(0,1,2),(0,1),(0,1),(0,1)):
        yield 'composite1', dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, WATER_OPTICS=1,
                                 SCENE_COLOR_MODE=1, WATER_STYLE=1, WATER_BIOLUMINESCENCE=1,
                                 WATER_FOAM=foam, WATER_IMPACT_FOAM=contact, WATER_IMPACT_RIPPLES=ripples,
                                 WATER_WAVE_STRENGTH=strength, WATER_WAVE_SPEED=speed, WATER_TEMPORAL=temporal)
    base_flow = dict(enabled, WATER_FLOW=1, WATER_FALLING_STREAKS=2)
    for variant in ({'WATER_FALLING_STREAKS':0}, {}, {'WATER_FALLING_STREAKS':1}, {'WATER_FALLING_STREAKS':3},
                    {'WATER_FLOW':0}, {'WATER_WAVES':0}, {'WATER_SURFACE_DETAIL':0}, {'WATER_DIAGNOSTIC':1},
                    {'DEBUG_VIEW':7}, {'WATER_OPTICS':0}, {'IRIS_FEATURE_PER_BUFFER_BLENDING':False}):
        yield 'gbuffers_water', {**base_flow, **variant}
    # Foam is an independent overlay after optical transport; local/history paths
    # are exercised with and without refraction and actual receiver shadows.
    for foam, refraction, shadows in product((1,2),(0,1,3,4),(False,True)):
        yield 'composite1', dict(enabled,WATER_FOAM=foam,WATER_REFRACTION=refraction,
                                SHADOWS_ENABLED=shadows)
    for foam in (1,2):
        for variant in ({'IRIS_FEATURE_PER_BUFFER_BLENDING':False},{'WATER_OPTICS':0},
                        {'WATER_STYLE':0},{'SCENE_COLOR_MODE':0},{'DEBUG_VIEW':7}):
            yield 'composite1', dict(enabled,WATER_FOAM=foam,**variant)
    for mode, hdr, debug, support in product((0,1,2,3,4),(0,1),(0,8),(False,True)):
        yield 'composite1', dict(WATER_OPTICS=1,WATER_REFRACTION=mode,SCENE_COLOR_MODE=hdr,
                                DEBUG_VIEW=debug,IRIS_FEATURE_PER_BUFFER_BLENDING=support)
    for current, contacts, detail, capability in product((0,1),repeat=4):
        for name in ('gbuffers_water','prepare1'):
            yield name, dict(WATER_OPTICS=1,WATER_FLOW=current,WATER_INTERACTIONS=contacts,
                             WATER_SURFACE_DETAIL=detail,IRIS_FEATURE_PER_BUFFER_BLENDING=bool(capability))
    for caustics,shadows in product((0,1),(False,True)):
        yield 'shadow',dict(enabled,WATER_CAUSTICS=caustics,SHADOWS_ENABLED=shadows)
        for refraction,foam in product((0,1,3,4),(0,2)):
            yield 'composite1',dict(enabled,WATER_CAUSTICS=caustics,SHADOWS_ENABLED=shadows,
                                   WATER_CELESTIAL_GLINT=1,WATER_FOAM=foam,WATER_REFRACTION=refraction)
    for exits,reflection,foam,feature in product((0,1),(0,1),(0,2),(False,True)):
        for name in ('gbuffers_water','composite1'):
            yield name,dict(enabled,WATER_UNDERWATER=exits,WATER_SCREEN_REFLECTIONS=reflection,
                            WATER_FOAM=foam,WATER_CELESTIAL_GLINT=1,WATER_INTERACTIONS=1,
                            WATER_FLOW=1,WATER_CAUSTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=feature)
    for glints,foam,shadows,fog in product((0,1),(0,1,2),(False,True),(0,1)):
        yield 'composite1',dict(enabled,WATER_CELESTIAL_GLINT=glints,WATER_FOAM=foam,SHADOWS_ENABLED=shadows,FOG_ENABLED=fog)
    for tiles, ssr, budget in product((0,1),(0,1),(64,128)):
        for name in ('deferred1','gbuffers_water','composite1'):
            yield name, dict(enabled,WATER_TRACE_TILES=tiles,WATER_SCREEN_REFLECTIONS=ssr,
                             WATER_REFLECTION_STEPS=budget)
    for clarity, ssr, waves in product((0.5, 1.0, 2.0), (0, 1), (0, 1)):
        for name in ('composite1', 'gbuffers_water'):
            yield name, dict(enabled, WATER_CLARITY=clarity, WATER_SCREEN_REFLECTIONS=ssr,
                             WATER_WAVES=waves)
    for palette, shadows, mode in product((0, 1), (False, True), (0, 1)):
        yield 'deferred', dict(enabled, LIGHT_PALETTE=palette, SHADOWS_ENABLED=shadows,
                               SHADOW_BIAS_MODE=mode)


    for mode,support,optics,hdr,debug,style in product(range(5),(0,1),(0,1),(0,1),(0,8),(0,1)):
        yield 'composite', dict(WATER_REFRACTION=mode,WATER_OPTICS=optics,SCENE_COLOR_MODE=hdr,
            DEBUG_VIEW=debug,WATER_STYLE=style,IRIS_FEATURE_PER_BUFFER_BLENDING=bool(support))


def water_temporal_configurations():
    enabled=dict(WATER_OPTICS=1,WATER_TEMPORAL=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    variants=({}, {'WATER_TEMPORAL':0},{'WATER_OPTICS':0},
        {'IRIS_FEATURE_PER_BUFFER_BLENDING':False},{'SCENE_COLOR_MODE':0},
        {'DEBUG_VIEW':8},{'WATER_STYLE':0},{'BLOOM_ENABLED':0},{'BLOOM_STRENGTH':0.0})
    for variant in variants:yield 'composite5',dict(enabled,**variant)
    # A writer and its reader must also compile when just one contact
    # effect is active. Include frozen and unfiltered controls.
    for speed,foam,history,ripples,impact in product((0,1,2),(0,1,2),(0,1),(0,1),(0,1)):
        settings=dict(enabled, WATER_STYLE=1, SCENE_COLOR_MODE=1, WATER_FOAM=foam,
                      WATER_WAVE_SPEED=speed, WATER_TEMPORAL=history,
                      WATER_IMPACT_RIPPLES=ripples, WATER_IMPACT_FOAM=impact)
        for program in ('composite1','composite5'):
            yield program,settings


def water_diagnostic_configurations():
    for mode in (1,2,3):
        enabled=dict(WATER_DIAGNOSTIC=mode,WATER_OPTICS=0,WATER_STYLE=0,IRIS_FEATURE_PER_BUFFER_BLENDING=True)
        for name in ('gbuffers_water','deferred','composite','composite1','composite2','composite5','final'):
            yield name,enabled
        for variant in ({'WATER_FOAM':1},{'WATER_FOAM':2},{'WATER_REFRACTION':1},{'WATER_REFRACTION':3},{'WATER_REFRACTION':4},
                        {'DEBUG_VIEW':7},{'IRIS_FEATURE_PER_BUFFER_BLENDING':False},
                        {'WATER_FFT':1,'IRIS_FEATURE_COMPUTE_SHADERS':True,'IRIS_FEATURE_CUSTOM_IMAGES':True}):
            yield 'composite1',dict(enabled,**variant)
        for variant in ({'IRIS_FEATURE_PER_BUFFER_BLENDING':False},{'SCENE_COLOR_MODE':0},{'DEBUG_VIEW':9}):
            yield 'final',dict(enabled,**variant)


    observed=dict(WATER_DIAGNOSTIC=4,WATER_OPTICS=1,WATER_STYLE=1,WATER_CAUSTICS=1,WATER_NEARCLIP=0,IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    for name in ('gbuffers_water','shadow','deferred','composite1','composite2','composite5','final'):
        yield name,observed
    for variant in ({'WATER_OPTICS':0},{'WATER_STYLE':0},{'WATER_CAUSTICS':0},{'SHADOWS_ENABLED':False},
                    {'IRIS_FEATURE_PER_BUFFER_BLENDING':False},{'SCENE_COLOR_MODE':0},{'WATER_NEARCLIP':1},
                    {'DEBUG_VIEW':4},{'DEBUG_VIEW':7},{'DEBUG_VIEW':8},{'DEBUG_VIEW':9},
                    {'WATER_FFT':1,'IRIS_FEATURE_COMPUTE_SHADERS':True,'IRIS_FEATURE_CUSTOM_IMAGES':True}):
        yield 'final',dict(observed,**variant)

    # Roughness comes from the live glint BRDF in composite1.
    spectral = dict(WATER_FFT=1, IRIS_FEATURE_COMPUTE_SHADERS=True, IRIS_FEATURE_CUSTOM_IMAGES=True)
    roughness = dict(WATER_DIAGNOSTIC=5, WATER_OPTICS=0, WATER_STYLE=0, WATER_CELESTIAL_GLINT=1,
                     IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    for program in ('gbuffers_water', 'deferred', 'composite1', 'composite2', 'final'):
        yield program, roughness
    for changes in ({'WATER_CELESTIAL_GLINT': 0}, {'WATER_WAVES': 0}, spectral):
        yield 'composite1', dict(roughness, **changes)
    for changes in ({'IRIS_FEATURE_PER_BUFFER_BLENDING': False}, {'SCENE_COLOR_MODE': 0}, {'DEBUG_VIEW': 7}):
        for program in ('composite1', 'final'):
            yield program, dict(roughness, **changes)

    # Compile both the shadow capture writer and the final atlas reader.
    caustics = dict(observed, WATER_DIAGNOSTIC=6)
    for changes in ({}, spectral, {'WATER_CAUSTICS': 0}, {'WATER_OPTICS': 0}, {'WATER_STYLE': 0},
                    {'SHADOWS_ENABLED': False}, {'IRIS_FEATURE_PER_BUFFER_BLENDING': False},
                    {'SCENE_COLOR_MODE': 0}, {'DEBUG_VIEW': 8}):
        for program in ('shadow', 'final'):
            yield program, dict(caustics, **changes)

    # Both FFT atlas readers have independent feature and option gates.
    for mode in (7, 8):
        atlas = dict(spectral, WATER_DIAGNOSTIC=mode)
        for changes in ({}, {'WATER_FFT': 0}, {'WATER_SURFACE_DETAIL': 0}, {'WATER_WAVES': 0},
                        {'IRIS_FEATURE_COMPUTE_SHADERS': False}, {'IRIS_FEATURE_CUSTOM_IMAGES': False},
                        {'SCENE_COLOR_MODE': 0}, {'DEBUG_VIEW': 9}):
            yield 'final', dict(atlas, **changes)

    # Every diagnostic bypasses temporal history even when reprojection is requested.
    for mode in (5, 6, 7, 8):
        yield 'composite5', dict(spectral, WATER_DIAGNOSTIC=mode, WATER_OPTICS=1, WATER_STYLE=1,
                                 WATER_TEMPORAL=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True)


def configurations():
    # Every geometry category, prepare and fullscreen path in both storage modes.
    for mode in (0, 1):
        for path in sorted(SHADERS.glob('*.vsh')):
            yield path.stem, dict(SCENE_COLOR_MODE=mode)
        for style, blend, sunset, night in product((0, 1), (0.0, 1.0), (0.0, 1.5), (0.5, 2.0)):
            yield 'gbuffers_skybasic', dict(SCENE_COLOR_MODE=mode, SKY_STYLE=style, SKY_BLEND=blend,
                                           SUNSET_GLOW=sunset, NIGHT_BRIGHTNESS=night)
        for palette, bias, filtering, shadows, strength in product((0, 1), (0, 1), range(4), (False, True), (0.0, 1.0)):
            yield 'deferred', dict(SCENE_COLOR_MODE=mode, LIGHT_PALETTE=palette, SHADOW_BIAS_MODE=bias,
                                   SHADOW_FILTER=filtering, SHADOWS_ENABLED=shadows,
                                   LIGHTING_STRENGTH=strength)
        for debug, filtering, bias in product(range(7), range(4), (0, 1)):
            yield 'final', dict(SCENE_COLOR_MODE=mode, DEBUG_VIEW=debug,
                                SHADOW_FILTER=filtering, SHADOW_BIAS_MODE=bias)
        yield 'final', dict(SCENE_COLOR_MODE=mode, GRAYSCALE=True)
    for mapping, knee, exposure, grayscale in product((0, 1), (.4, .6, .8), (-2.0, 0.0, 2.0), (False, True)):
        yield 'final', dict(SCENE_COLOR_MODE=1, TONE_MAPPING=mapping, TONEMAP_KNEE=knee,
                            EXPOSURE=exposure, GRAYSCALE=grayscale)

    # M9: every pair with fog explicitly enabled/disabled in both scene modes.
    for mode, fog in product((0, 1), repeat=2):
        for path in sorted(SHADERS.glob('*.vsh')):
            yield path.stem, dict(SCENE_COLOR_MODE=mode, FOG_ENABLED=fog)
    # Compile control extremes on each fogged path, avoiding the unrelated shadow
    # Cartesian product already covered above. Runtime blend states are uniforms.
    for program in ('deferred', 'gbuffers_water', 'gbuffers_weather',
                    'gbuffers_textured', 'gbuffers_textured_lit'):
        for density, start, base, falloff, rain in product((0.0, .02), (0.0, 64.0),
                                                         (32.0, 128.0), (16.0, 128.0), (0.0, 2.0)):
            yield program, dict(SCENE_COLOR_MODE=1, FOG_ENABLED=1, FOG_DENSITY=density,
                                FOG_START=start, FOG_BASE_HEIGHT=base,
                                FOG_HEIGHT_FALLOFF=falloff, FOG_RAIN_BOOST=rain)

    # M10: active and bypass code in every scene/debug combination on all passes.
    for program in ('composite2', 'composite3', 'composite4', 'composite5'):
        for mode, enabled, debug in product((0, 1), (0, 1), range(7)):
            yield program, dict(SCENE_COLOR_MODE=mode, BLOOM_ENABLED=enabled, DEBUG_VIEW=debug)
        # Every threshold/knee choice with zero and maximum intensity; intermediate
        # strengths use identical shader paths and are covered numerically.
        for strength, threshold, knee in product((0.0, .2), (.5, 1.0, 1.5, 2.0), (0.0, .25, .5, 1.0)):
            yield program, dict(SCENE_COLOR_MODE=1, BLOOM_ENABLED=1, BLOOM_STRENGTH=strength,
                                BLOOM_THRESHOLD=threshold, BLOOM_SOFT_KNEE=knee)

    # M11: every compile-time aurora gate and every exposed intensity/speed choice.
    for mode, enabled, style, debug in product((0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_skybasic', dict(SCENE_COLOR_MODE=mode, AURORA_ENABLED=enabled,
                                      SKY_STYLE=style, DEBUG_VIEW=debug)
    for intensity, speed, blend in product((0.0, .3, .6, 1.0), (0, 1, 2), (0.0, 1.0)):
        yield 'gbuffers_skybasic', dict(SCENE_COLOR_MODE=1, AURORA_ENABLED=1,
                                      AURORA_INTENSITY=intensity, AURORA_SPEED=speed, SKY_BLEND=blend)

    # M12: native cloud shader with every style/scene/debug/fog gate.
    for mode, style, cloud_fog, fog, debug in product((0, 1), (0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_clouds', dict(SCENE_COLOR_MODE=mode, CLOUD_STYLE=style,
                                    CLOUD_FOG=cloud_fog, FOG_ENABLED=fog, DEBUG_VIEW=debug)
    for strength, density, start in product((0.0, .3, .6, 1.0), (0.0, .02), (0.0, 64.0)):
        yield 'gbuffers_clouds', dict(SCENE_COLOR_MODE=1, CLOUD_STYLE=1,
                                    CLOUD_COLOR_STRENGTH=strength, FOG_DENSITY=density, FOG_START=start)

    # M13: material varying linkage, every compile-time water/sky/debug gate,
    # and all exposed tint/reflection choices with both atmospheric-fog states.
    for mode, style, sky_style, debug in product((0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=mode, WATER_STYLE=style,
                                    SKY_STYLE=sky_style, DEBUG_VIEW=debug)
    for tint, reflection, fog in product((0.0, .2, .35, .5, 1.0), (0.0, .2, .35, .5, .75), (0, 1)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=1, WATER_STYLE=1,
                                    WATER_TINT_STRENGTH=tint, WATER_REFLECTION_STRENGTH=reflection,
                                    FOG_ENABLED=fog)

    # M14: wave/scene/style/debug gates and every strength/speed option, including
    # reflection-off and atmospheric-fog-off integration paths.
    for mode, style, waves, debug in product((0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=mode, WATER_STYLE=style,
                                    WATER_WAVES=waves, DEBUG_VIEW=debug)
    for strength, speed, reflection, fog in product((0.0, .3, .6, 1.0), (0, 1, 2), (0.0, .75), (0, 1)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=1, WATER_STYLE=1, WATER_WAVES=1,
                                    WATER_WAVE_STRENGTH=strength, WATER_WAVE_SPEED=speed,
                                    WATER_REFLECTION_STRENGTH=reflection, FOG_ENABLED=fog)

    # M16: independent depth-color gates, every exposed strength/scale pair, and
    # active depth with both older water effects disabled and vanilla sky style.
    for mode, style, depth_color, debug in product((0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=mode, WATER_STYLE=style,
                                    WATER_DEPTH_TINT=depth_color, DEBUG_VIEW=debug)
    for strength, scale in product((0.0, .15, .25, .35), (4.0, 8.0, 16.0, 32.0)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=1, WATER_STYLE=1, WATER_DEPTH_TINT=1,
                                    WATER_DEPTH_STRENGTH=strength, WATER_DEPTH_SCALE=scale,
                                    WATER_TINT_STRENGTH=0.0, WATER_REFLECTION_STRENGTH=0.0,
                                    SKY_STYLE=0, FOG_ENABLED=0)
    for depth_color, waves, fog in product((0, 1), (0, 1), (0, 1)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=1, WATER_STYLE=1,
                                    WATER_DEPTH_TINT=depth_color, WATER_WAVES=waves,
                                    FOG_ENABLED=fog, WATER_REFLECTION_STRENGTH=.75)

    # M18: both vertex consumers across exact bypass gates and every exposed
    # strength/speed choice; the corresponding actual fragments are linked too.
    for program in ('gbuffers_terrain', 'shadow'):
        for mode, wind, debug in product((0, 1), (0, 1), range(7)):
            yield program, dict(SCENE_COLOR_MODE=mode, FOLIAGE_WIND=wind, DEBUG_VIEW=debug)
        for strength, speed in product((0.0, .25, .5, 1.0), (0, 1, 2)):
            yield program, dict(SCENE_COLOR_MODE=1, FOLIAGE_WIND=1,
                                FOLIAGE_WIND_STRENGTH=strength, FOLIAGE_WIND_SPEED=speed)

    # M19: independent glow gates plus all sun/moon strength choices with the
    # global sky blend off/on. The actual sky wrapper and vertex are linked.
    for mode, glow, style, debug in product((0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_skybasic', dict(SCENE_COLOR_MODE=mode, CELESTIAL_GLOW=glow,
                                      SKY_STYLE=style, DEBUG_VIEW=debug)
    for sun, moon, blend in product((0.0, .2, .4, .6, 1.0), (0.0, .05, .15, .3, .5), (0.0, 1.0)):
        yield 'gbuffers_skybasic', dict(SCENE_COLOR_MODE=1, CELESTIAL_GLOW=1,
                                      SUN_GLOW_STRENGTH=sun, MOON_GLOW_STRENGTH=moon, SKY_BLEND=blend)

    # W1 adds deferred debug-bypass linkage. Existing matrices already cover both
    # scene modes, shadow settings and fog states at debug 0; do not multiply them.
    for mode, debug in product((0, 1), range(1, 7)):
        yield 'deferred', dict(SCENE_COLOR_MODE=mode, DEBUG_VIEW=debug)

    # W2: existing water variants use detail1 by default. Add only the legacy
    # detail0 gate/control counterparts so the original wave route stays linked.
    for mode, style, waves, debug in product((0, 1), (0, 1), (0, 1), range(7)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=mode, WATER_STYLE=style,
                                    WATER_WAVES=waves, DEBUG_VIEW=debug, WATER_SURFACE_DETAIL=0)
    for strength, speed, reflection, fog in product((0.0, .3, .6, 1.0), (0, 1, 2), (0.0, .75), (0, 1)):
        yield 'gbuffers_water', dict(SCENE_COLOR_MODE=1, WATER_STYLE=1, WATER_WAVES=1,
                                    WATER_WAVE_STRENGTH=strength, WATER_WAVE_SPEED=speed,
                                    WATER_REFLECTION_STRENGTH=reflection, FOG_ENABLED=fog,
                                    WATER_SURFACE_DETAIL=0)

    # W3: current entries cover default SSR64. Add SSR-off and SSR128 gate paths,
    # plus the small shared wave/fog matrix without multiplying unrelated controls.
    for enabled, budget in ((0, 64), (1, 128)):
        for mode, style, sky, debug in product((0, 1), (0, 1), (0, 1), range(7)):
            yield 'gbuffers_water', dict(WATER_SCREEN_REFLECTIONS=enabled, WATER_REFLECTION_STEPS=budget,
                                        SCENE_COLOR_MODE=mode, WATER_STYLE=style, SKY_STYLE=sky, DEBUG_VIEW=debug)
        for detail, waves, fog in product((0, 1), (0, 1), (0, 1)):
            yield 'gbuffers_water', dict(WATER_SCREEN_REFLECTIONS=enabled, WATER_REFLECTION_STEPS=budget,
                                        WATER_SURFACE_DETAIL=detail, WATER_WAVES=waves, FOG_ENABLED=fog)

    # M0 keeps every W3 configuration and adds live water diagnostic paths.
    yield from scene_aa_configurations()
    yield from water_debug_configurations()
    yield from water_optics_configurations()
    yield from water_temporal_configurations()
    yield from water_diagnostic_configurations()

    # M17 adds actual profile selections without replacing prior configurations.
    from validate_settings_profiles import profile_configurations
    yield from profile_configurations(ROOT)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', help='Path to installed glslangValidator')
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--scene-aa-only',action='store_true',help='Compile scene AA and its bypasses')
    scope.add_argument('--water-diagnostic-only',action='store_true',help='Compile water diagnostic gates')
    scope.add_argument('--water-temporal-only',action='store_true',help='Compile K temporal routes')
    scope.add_argument('--water-optics-only', action='store_true', help='Compile the water optics and capability matrix')
    scope.add_argument('--profiles-only', action='store_true', help='Compile only the actual M17 profile/program pairs')
    scope.add_argument('--water-debug-only', action='store_true', help='Compile only the M0 water diagnostic configurations')
    args = parser.parse_args()
    compiler = args.compiler or shutil.which('glslangValidator')
    if not compiler:
        raise SystemExit('glslangValidator unavailable; install separately or pass --compiler. No runtime validation performed.')
    if args.scene_aa_only:
        configs=list(scene_aa_configurations())
    elif args.water_diagnostic_only:
        configs=list(water_diagnostic_configurations())
    elif args.water_temporal_only:
        configs=list(water_temporal_configurations())
    elif args.water_optics_only:
        configs = list(water_optics_configurations())
    elif args.water_debug_only:
        configs = list(water_debug_configurations())
    elif args.profiles_only:
        from validate_settings_profiles import profile_configurations
        configs = list(profile_configurations(ROOT))
    else:
        configs = list(configurations())
    # Generated source stays on the same drive as the project and out of Git.
    scratch_parent = ROOT.parent.resolve()
    scratch = Path(tempfile.mkdtemp(prefix='aurora-glsl-', dir=str(scratch_parent))).resolve()
    if scratch.parent != scratch_parent or not scratch.name.startswith('aurora-glsl-'):
        raise RuntimeError('Unexpected compiler temporary directory; refusing cleanup')
    try:
        for index, (program, overrides) in enumerate(configs, 1):
            paths = []
            for source_suffix, compile_suffix in (('vsh', 'vert'), ('fsh', 'frag')):
                path = scratch / ('program.' + compile_suffix)
                with path.open('w', encoding='utf-8', newline='\n') as stream:
                    stream.write(configure(expand(SHADERS / (program + '.' + source_suffix)), overrides))
                paths.append(str(path))
            result = subprocess.run([compiler, '-l'] + paths, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, universal_newlines=True)
            if result.returncode:
                raise RuntimeError('{} {}\n{}'.format(program, overrides, result.stdout))
            if index % 32 == 0:
                print('Compiled {}/{} configurations'.format(index, len(configs)), flush=True)
    finally:
        # Only the freshly created, verified temporary directory is removed.
        if scratch.parent != scratch_parent or not scratch.name.startswith('aurora-glsl-'):
            raise RuntimeError('Unsafe temporary cleanup path')
        shutil.rmtree(str(scratch))
    print('PASS: {} standalone GLSL program-pair compile/link configurations'.format(len(configs)))
    print('LIMIT: no Iris patcher, Minecraft rendering, GPU execution or performance measurement.')

if __name__ == '__main__':
    main()
