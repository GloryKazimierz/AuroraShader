"""Validate the current pack's optical routing, legacy paths and test world.

Use --historical to also replay the original M0 suite on its pinned Git tree.
Offline compile/link and real driver rendering have separate entry points.
"""
import argparse
from functools import lru_cache
from io import BytesIO
from itertools import product
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from compile_glsl import ROOT, SHADERS, expand
from validate_settings_profiles import (option_definitions, parse_properties, parse_language,
                                       load_profiles, menu_options)
from validate_water_lab import main as test_lab
from validate_water_temporal import restore_temporal_entry,test_temporal
from validate_waterfall import check_falling_water, legacy_selection

BASE = '648c5fcfb13dbe5d47bfbb07db3b903a882fe6bc'
FEATURE = 'IRIS_FEATURE_PER_BUFFER_BLENDING'
WRITERS = {'gbuffers_terrain', 'gbuffers_block', 'gbuffers_entities'}
BLOOM = {'composite': 'composite2', 'composite1': 'composite3',
         'composite2': 'composite4', 'composite3': 'composite5'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def archive(*paths):
    return ZipFile(BytesIO(subprocess.check_output(
        ['git', '-C', str(ROOT), 'archive', '--format=zip', BASE, *paths])))


def test_history():
    # Use the historical validator and inputs as authored. Git history queries
    # from its temporary root use the same read-only object database.
    db = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', '--path-format=absolute',
                                  '--git-common-dir'], text=True).strip()
    parent = ROOT.parent.resolve()
    with TemporaryDirectory(prefix='aurora-legacy-', dir=parent) as directory:
        dest = Path(directory).resolve()
        require(dest.parent == parent and dest.name.startswith('aurora-legacy-'), 'Unexpected scratch path')
        with archive('shaders', 'tools') as tree:
            for name in tree.namelist():
                require(dest in (dest / name).resolve().parents, 'Invalid historical archive path')
            tree.extractall(dest)
        environment = dict(os.environ, GIT_DIR=db, GIT_WORK_TREE=str(dest))
        subprocess.run([sys.executable, '-B', str(dest/'tools/validate.py')], cwd=dest,
                       env=environment, check=True)


def condition(expr, macros):
    def clause(token):
        token = token.strip()
        defined = re.fullmatch(r'defined\s*\(\s*(\w+)\s*\)', token)
        if defined:
            return defined[1] in macros
        match = re.fullmatch(r'(\w+)\s*(==|!=|>)\s*(\d+)', token)
        require(match, 'Unsupported validation condition: ' + token)
        if match[2] == '>':
            return int(macros.get(match[1],'0')) > int(match[3])
        equal = str(macros.get(match[1], '0')) == match[3]
        return equal if match[2] == '==' else not equal
    return any(all(clause(c) for c in group.split('&&')) for group in expr.split('||'))


@lru_cache(maxsize=256)
def parsed(source):
    lines = []
    # Keep the exact Iris line directives inside comments. Strip explanatory prose.
    for line in source.splitlines():
        line = line.strip()
        if line.startswith('#'):
            line = line.partition('//')[0].rstrip()
        if not line or line.startswith('//'):
            if not line.startswith('//#define '):
                continue
        if line.startswith('/* RENDERTARGETS:') or line.startswith('const int colortex'):
            lines.append(('data', line))
        elif line.startswith(('#if ', '#elif ', '#ifdef ', '#ifndef ', '#define ', '//#define ')):
            op, rest = line.split(None, 1)
            lines.append((op, rest.split('//')[0].strip()))
        elif line in ('#else', '#endif'):
            lines.append((line, ''))
        else:
            body = line.split('//')[0].strip()
            if body:
                lines.append(('data', body))
    return lines


def select(source, options, starting=None):
    # Conditional evaluator for this pack's finite grammar. Fail on any new
    # condition we cannot evaluate. glslang and OpenGL compile the full GLSL.
    macros = dict(starting or {})
    if options.get(FEATURE):
        macros[FEATURE] = '1'
    selected, stack = [], []
    active = True
    for op, arg in parsed(source):
        if op in ('#if', '#ifdef', '#ifndef'):
            value = False
            if active:
                if op == '#if':
                    value = condition(arg, macros)
                elif op == '#ifdef':
                    value = arg in macros
                else:
                    value = arg not in macros
            stack.append((active, value))
            active = active and value
        elif op == '#elif':
            parent, taken = stack[-1]
            active = parent and not taken and condition(arg, macros)
            stack[-1] = (parent, taken or active)
        elif op == '#else':
            parent, taken = stack[-1]
            active = parent and not taken
            stack[-1] = (parent, True)
        elif op == '#endif':
            active = stack.pop()[0]
        elif active and op in ('#define', '//#define'):
            name, *value = arg.split(maxsplit=1)
            replacement = options.get(name, value[0] if value else op == '#define')
            if replacement is False:
                macros.pop(name, None)
            else:
                macros[name] = '1' if replacement is True else str(replacement)
        elif active:
            selected.append(arg)
    require(not stack, 'Unclosed conditional')
    return '\n'.join(selected), macros


def routing(source):
    matches = re.findall(r'/\* RENDERTARGETS: ([\d,]+) \*/', source)
    require(len(matches) <= 1, 'Multiple active draw-buffer declarations')
    return tuple(map(int, matches[0].split(','))) if matches else ()


def semantic_lines(source):
    # Historical fixtures used GLSL splats. Compare their numerical values here.
    # The installed Iris parser test separately verifies the spelling it accepts.
    lines = []
    for line in source.splitlines():
        if line in ('/*', '*/'):
            continue
        line = re.sub(r'^(const vec4 (?:colortex(?:5|7|8|12|13|14)|shadowcolor[01])ClearColor = )vec4\(0\.0, 0\.0, 0\.0, 0\.0\);$',
                      r'\g<1>vec4(0.0);', line)
        if line == 'const ivec3 workGroups=ivec3(1,1,1);':
            line = 'const ivec3 workGroups=ivec3(1);'
        lines.append(line)
    return tuple(lines)


def test_reflected_aurora():
    from validate_water_diagnostic import stage_fingerprint
    source=expand(SHADERS/'composite1.fsh')
    base={FEATURE:True,'WATER_OPTICS':1,'WATER_STYLE':1,'SCENE_COLOR_MODE':1,'SKY_STYLE':1,
          'AURORA_ENABLED':1,'DEBUG_VIEW':0,'WATER_DIAGNOSTIC':0}
    bypass=({FEATURE:False},{'WATER_OPTICS':0},{'WATER_STYLE':0},{'SCENE_COLOR_MODE':0},
            {'SKY_STYLE':0},{'AURORA_ENABLED':0},{'DEBUG_VIEW':7},{'WATER_DIAGNOSTIC':1},
            {'WATER_DIAGNOSTIC':5})
    for override in bypass:
        opts=dict(base,**override)
        require(stage_fingerprint(source,dict(opts,WATER_AURORA_REFLECTION=0))==
                stage_fingerprint(source,dict(opts,WATER_AURORA_REFLECTION=1)),
                f'Reflected ribbons changed a bypass stage {override}')
    for override in (*bypass, {'WATER_AURORA_REFLECTION':0}):
        opts={**base, 'WATER_AURORA_REFLECTION':1, **override}
        require(stage_fingerprint(source,dict(opts,WATER_AURORA_FILTER=0))==
                stage_fingerprint(source,dict(opts,WATER_AURORA_FILTER=1)),
                f'Angular filter changed an inactive stage {override}')
    for ssr in (0,1):
        opts=dict(base,WATER_SCREEN_REFLECTIONS=ssr)
        for enabled in (0,1):
            body,macros=select(source,dict(opts,WATER_AURORA_REFLECTION=enabled))
            require(('AURORA_WATER_RIBBON_REFLECTION_ACTIVE' in macros)==bool(enabled),
                    'Reflected aurora lost independent control')
            require(('vec3 applyNightAurora(' in body)==bool(enabled),'Shared sky field gate differs')
    print(f'PASS: {len(bypass)} unchanged ribbon bypass stages and independent SSR/aurora controls',
          flush=True)


def test_water_sky_glow():
    from validate_water_diagnostic import stage_fingerprint
    source = expand(SHADERS/'composite1.fsh')
    base = {FEATURE: True, 'WATER_OPTICS': 1, 'WATER_STYLE': 1, 'SCENE_COLOR_MODE': 1,
            'SKY_STYLE': 1, 'DEBUG_VIEW': 0, 'WATER_DIAGNOSTIC': 0}
    bypass = [{FEATURE: False}, {'WATER_OPTICS': 0}, {'WATER_STYLE': 0}, {'SCENE_COLOR_MODE': 0},
              {'SKY_STYLE': 0}, {'DEBUG_VIEW': 7}, *({'WATER_DIAGNOSTIC': mode} for mode in range(1, 9))]
    for override in bypass:
        options = {**base, **override}
        require(stage_fingerprint(source, dict(options, CELESTIAL_GLOW=0)) ==
                stage_fingerprint(source, dict(options, CELESTIAL_GLOW=1)),
                f'Inactive water sky glow changed the stage: {override}')
    for glow, glint, ribbons, ssr in product((0, 1), repeat=4):
        options = dict(base, CELESTIAL_GLOW=glow, WATER_CELESTIAL_GLINT=glint,
                       WATER_AURORA_REFLECTION=ribbons, AURORA_ENABLED=1, WATER_SCREEN_REFLECTIONS=ssr)
        body, macros = select(source, options)
        require(('AURORA_WATER_SKY_GLOW_ACTIVE' in macros) == bool(glow), 'Reflected sky glow gate')
        require(('AURORA_WATER_GLINT_ACTIVE' in macros) == bool(glint), 'Surface glint gate')
        require(('AURORA_WATER_RIBBON_REFLECTION_ACTIVE' in macros) == bool(ribbons), 'Reflected ribbon gate')
        require(body.count('uniform int moonPhase;') == int(bool(glow or glint)), 'Moon phase uniform ownership')
    print(f'PASS: {len(bypass)} unchanged water halo bypasses and 16 independent light/trace selections',
          flush=True)


def test_cloud_capture():
    defaults = {key: spec['default'] for key, spec in option_definitions(ROOT).items()}
    require(defaults['WATER_REFLECTED_CLOUDS'] == '0', 'Cloud observations must be opt-in')
    props = (SHADERS / 'shaders.properties').read_text(encoding='utf8')
    props = '\n'.join(line for line in props.splitlines() if not line.startswith('# '))
    for mode, native, ssr, support in product((0, 1, 2), (False, True), (0, 1), (False, True)):
        versions = {'MC_VERSION': '12111' if native else '12110', 'IRIS_VERSION': '11005'}
        case = {FEATURE: support, 'WATER_OPTICS': 1, 'WATER_SCREEN_REFLECTIONS': ssr,
                'WATER_REFLECTED_CLOUDS': mode}
        values = {**defaults, **versions, **case}
        values.pop(FEATURE)
        active = support and ssr and (mode == 1 or mode == 2 and native)
        targets = parse_properties(select(props, case, values)[0])
        stage, macros = select(expand(SHADERS / 'gbuffers_clouds.fsh'), case, versions)
        require(('AURORA_WATER_CLOUD_CAPTURE' in macros) == bool(active), f'Cloud producer gate {case}')
        require(routing(stage) == ((0, 8, 7) if active else (0, 8) if support else (0,)), 'Cloud MRT')
        require((targets.get('blend.gbuffers_clouds.colortex8') == 'ONE ZERO ONE ONE') == bool(active),
                'Cloud material and layer-count blending')
        # A sky tag is meaningful only under additive ownership blending.
        native_cells = active and mode == 2
        for key,code in (('skybasic','64.0, 1.0, 0.0, 0.0'),('skytextured','16.0, 0.0, 1.0, 0.0')):
            program = 'gbuffers_' + key
            body, _ = select(expand(SHADERS / (program+'.fsh')), case, versions)
            require((code in body) == bool(native_cells), 'Sky ownership marker '+program)
            if native_cells:
                require(targets.get('blend.' + program + '.colortex8') == 'ONE ONE ONE ONE',
                        'Sky observations require additive material tags')
        for program in ('deferred.fsh', 'composite1.fsh'):
            body, macros = select(expand(SHADERS / program), case, versions)
            require(('AURORA_WATER_CLOUD_CAPTURE' in macros) == bool(active), f'Cloud reader {program}')
            require(('sampleReflectedCloud(' in body) == bool(active and program == 'composite1.fsh'),
                    'Cloud sampling stage')
            tag = 'skyCode' if program=='deferred.fsh' else 'cloudNearbyPlane'
            require((tag in body) == bool(native_cells), 'Clear-sky height recovery gate')
            require(('AURORA_NATIVE_CLOUD_CELLS' in macros) == bool(native_cells),
                    'Native cloud cells escaped their version gate')
            if program == 'composite1.fsh':
                require(('bool cloudObservedCell(' in body) == bool(native_cells),
                        'Native cell intersection gate')
    print('PASS: 24 cloud capture, ownership and resolve configurations', flush=True)


def test_lake_guard():
    options = option_definitions(ROOT)
    require(options['WATER_LAKE_GUARD']['default'] == '0', 'Lake guard must be off by default')
    for name, profile in load_profiles(ROOT).items():
        expected = '1' if name in ('WATER_AURORA', 'WATER_ULTRA', 'WATER_INLET') else '0'
        require(profile['WATER_LAKE_GUARD'] == expected, f'Unexpected lake guard profile {name}')
    defaults = {key: spec['default'] for key, spec in options.items()}
    props = (SHADERS / 'shaders.properties').read_text(encoding='utf-8')
    props = '\n'.join(line for line in props.splitlines() if not line.startswith('# '))
    programs = ['shadow.vsh', 'shadow.fsh', 'gbuffers_water.fsh', 'composite1.fsh']
    sources = {name: expand(SHADERS / name) for name in programs}
    for guard, caustics, ssr, shadows, blend in product((0, 1), repeat=5):
        case = {FEATURE: bool(blend), 'WATER_LAKE_GUARD': guard, 'WATER_CAUSTICS': caustics,
                'WATER_OPTICS': 1, 'WATER_SCREEN_REFLECTIONS': ssr, 'SHADOWS_ENABLED': bool(shadows)}
        values = {**defaults, **case}
        values.pop(FEATURE)
        if not shadows:
            values.pop('SHADOWS_ENABLED', None)
        selected = parse_properties(select(props, case, values)[0])
        lake = bool(guard and ssr and shadows and blend)
        caustic = bool(caustics and shadows and blend)
        require((selected['shadowTranslucent'] == 'true') == (lake or caustic),
                f'Incorrect translucent shadow scheduling {case}')
        for name, source in sources.items():
            body, macros = select(source, case)
            require(('AURORA_WATER_LAKE_ACTIVE' in macros) == lake, f'Lake option in {name}: {case}')
            if name == 'shadow.fsh' and lake:
                require(routing(body) == ((0, 1) if caustic else (0,)), f'Lake shadow targets {case}')
                target = 1 if caustic else 0
                require(f'const int shadowcolor{target}Format = R32F;' in body, 'Lake record precision')
    print('PASS: 32 lake shadow routing cases across capture and both reflection paths', flush=True)


def test_scene_aa():
    """Inspect the live final pass, including unsupported diagnostic paths."""
    from validate_water_diagnostic import stage_fingerprint
    source = expand(SHADERS/'final.fsh')
    checks = 0
    for hdr, debug, diagnostic, blend in product((0,1), range(10), range(9), (False,True)):
        base = dict(SCENE_COLOR_MODE=hdr, DEBUG_VIEW=debug, WATER_DIAGNOSTIC=diagnostic,
                    IRIS_FEATURE_PER_BUFFER_BLENDING=blend)
        active = bool(hdr and not debug and not diagnostic)
        hashes = []
        for mode in (0,1,2):
            case = dict(base, SCENE_AA=mode)
            body, _ = select(source, case)
            enabled = active and mode != 0
            require(body.count('smoothSceneEdges(')==(2 if enabled else 0), f'Scene AA gate: {case}')
            if enabled:
                call = 'scene.rgb = smoothSceneEdges(texcoord, scene.rgb);'
                require(body.count(call)==1 and body.index(call)<body.index('vec3 exposed ='),
                        f'Scene AA must precede exposure and preserve alpha: {case}')
            hashes.append(stage_fingerprint(source, case))
        require(stage_fingerprint(source, base)==hashes[1], f'Unexpected default AA: {base}')
        require(len(set(hashes))==(3 if active else 1), f'Unexpected AA mode selection: {base}')
        checks += 1
    print(f'PASS: {checks} scene AA selections, distinct HDR modes and unchanged diagnostic paths')


def test_pack():
    from validate_scene_history import legacy_scene_source
    options = option_definitions(ROOT)
    defaults = {key: spec['default'] for key, spec in options.items()}
    require(options.get('SCENE_AA')==dict(kind='number', default='1', values=('0','1','2')),
            'Scene AA must default to 1 and offer modes 0, 1 and 2')
    require(defaults['WATER_OPTICS'] == '0' and defaults['WATER_CLARITY'] == '1.0', 'Water defaults')
    require(options['WATER_AURORA_REFLECTION']['default']=='0' and
            options['WATER_AURORA_REFLECTION']['values']==('0','1'),'Reflected aurora must be opt-in')
    require(options['WATER_AURORA_FILTER']['default']=='0' and
            options['WATER_AURORA_FILTER']['values']==('0','1'),'Reflected sky filter option domain')
    props = (SHADERS/'shaders.properties').read_text(encoding='utf-8')
    # Ordinary property comments can contain English text starting with #.
    props = '\n'.join(line for line in props.splitlines() if not line.startswith('# '))
    entries = sorted(p.stem for p in SHADERS.glob('*.vsh'))
    require(set(entries) == {p.stem for p in SHADERS.glob('*.fsh')}, 'Unpaired programs')
    geometry = {p for p in entries if p.startswith('gbuffers_')}
    profiles = load_profiles(ROOT)
    from validate_settings_profiles import matching_profiles
    expected=('BALANCED','LIGHT','SOFT_SHADOWS','WATER_LOW','WATER_MEDIUM','WATER_HIGH','WATER_ULTRA','WATER_AURORA','WATER_INLET')
    require(set(profiles)==set(expected),'Unexpected selectable quality profiles')
    require(all('SCENE_AA' not in profile for profile in profiles.values()), 'Profile overrides scene AA')
    require(matching_profiles(profiles,defaults)==('BALANCED',),'Default shaderpack profile')
    for before,after in product(profiles,repeat=2):
        selected=dict(defaults,**profiles[before]);selected.update(profiles[after])
        require(matching_profiles(profiles,selected)==(after,),f'Ambiguous profile: {before} -> {after}')
    for name in expected[:-2]:
        require(profiles[name]['WATER_IMPACT_RIPPLES']=='0', f'Unexpected waterfall ripple preset: {name}')
        require({'WATER_BODY','WATER_CLARITY','WATER_BIOLUMINESCENCE','WATER_AURORA_REFLECTION','WATER_AURORA_FILTER'}.isdisjoint(profiles[name]),
                f'Quality profile {name} overwrites an artistic choice')
    require(profiles['WATER_AURORA']==dict(profiles['WATER_HIGH'],WATER_FFT='1',WATER_BODY='4',
                                           WATER_BIOLUMINESCENCE='1',WATER_AURORA_REFLECTION='1',
                                           WATER_IMPACT_RIPPLES='1',WATER_LAKE_GUARD='1'),'Aurora Coast artistic preset')
    require(profiles['WATER_INLET']==dict(profiles['WATER_AURORA'],WATER_REFLECTION_STEPS='128',
                                          WATER_REFRACTION='4',WATER_WAVE_STRENGTH='1.0',
                                          WATER_REFLECTION_STRENGTH='0.75',WATER_CLARITY='0.5',
                                          WATER_AURORA_FILTER='1'),'Moonlit Inlet artistic preset')
    require(profiles['WATER_MEDIUM']['WATER_SCREEN_REFLECTIONS']=='0' and
            profiles['WATER_MEDIUM']['WATER_REFRACTION']=='0','Unexpected ray cost in Coastal')
    checks = 0
    with archive('shaders') as tree:
        @lru_cache(maxsize=None)
        def prior(name):
            source = tree.read('shaders/'+name).decode('utf-8')
            return re.sub(r'^#include "([^"]+)"\s*$',
                          lambda m: prior(m[1].lstrip('/')), source, flags=re.M)
        for before, after in BLOOM.items():
            for suffix in ('.fsh', '.vsh'):
                entry=SHADERS/(after+suffix)
                data=(restore_temporal_entry(entry.read_text(encoding='utf-8')).encode('utf-8')
                      if entry.name=='composite5.fsh' else entry.read_bytes())
                require(tree.read('shaders/'+before+suffix).replace(b'\r\n',b'\n')==data.replace(b'\r\n',b'\n'),
                        'Changed bloom program ' + after + suffix)
        old = {Path(n).stem for n in tree.namelist() if n.endswith('.vsh')}
        require(set(entries) == old | {'composite4', 'composite5', 'deferred1', 'prepare1'}, 'Unexpected pass set')
        # Cover every former display selection, both storage modes and all genuine
        # opt-out routes. Compare BOTH live stages, directives and referenced macro
        # values against M0, with the four bloom entry names mapped above.
        cases = [dict(DEBUG_VIEW=j, SCENE_COLOR_MODE=m) for j,m in product(range(10), (0,1))]
        cases.extend([{FEATURE: True, 'WATER_OPTICS': 0}, {'WATER_OPTICS': 1},
                      {FEATURE: True, 'WATER_OPTICS': 1, 'WATER_STYLE': 0},
                      {FEATURE: True, 'WATER_OPTICS': 1, 'DEBUG_VIEW': 9},
                      {FEATURE: True, 'WATER_OPTICS': 1, 'SCENE_COLOR_MODE': 0}])
        for name in sorted(old):
            for ext in ('.vsh','.fsh'):
                old_source = prior(name+ext)
                new_source = legacy_scene_source(SHADERS/(BLOOM.get(name,name)+ext))
                for case in cases:
                    a, ma = select(old_source, case)
                    # The archived display predates AA. Exercise its live option-off path.
                    settings = dict(case, SCENE_AA=0) if name+ext=='final.fsh' else case
                    b, mb = legacy_selection(name+ext, new_source, settings)
                    require(semantic_lines(a) == semantic_lines(b), f'Legacy stage differs: {name}{ext} {case}')
                    words = set(re.findall(r'\b\w+\b', a))
                    require(all(ma.get(k)==mb.get(k) for k in words), f'Legacy macro differs: {name}{ext} {case}')
                    checks += 1
    print(f'PASS: {checks} legacy stages matched with scene AA off, pinned scene edits, reviewed water IDs, shared flow and opt-in temporal hook', flush=True)
    for supported, enabled, style, hdr, debug in product((False,True),(0,1),(0,1),(0,1),(0,7,8,9)):
        case = {FEATURE:supported, 'WATER_OPTICS':enabled, 'WATER_STYLE':style, 'SCENE_COLOR_MODE':hdr, 'DEBUG_VIEW':debug}
        active = bool(supported and enabled and style and hdr and not debug)
        values = dict(defaults, **case)
        values.pop(FEATURE)
        properties = parse_properties(select(props, case, values)[0])
        require(set(properties['iris.features.optional'].split())=={ 'PER_BUFFER_BLENDING','COMPUTE_SHADERS','CUSTOM_IMAGES' }, 'Missing optional feature')
        require((properties.get('program.composite1.enabled', 'true')=='true') == active, 'Resolve scheduling')
        require(menu_options(properties, options)[0].count('WATER_OPTICS') == 1, 'Water option placement')
        require(properties['screen.COLOR_PIPELINE'].split()[-1]=='SCENE_AA' and
                'SCENE_AA' not in properties.get('sliders','').split(), 'Scene AA menu placement')
        for name in geometry | {'deferred','composite1'}:
            source, macros = select(expand(SHADERS/(name+'.fsh')), case)
            require(('AURORA_WATER_OPTICS_ACTIVE' in macros) == active, 'Shader/property option mismatch')
            route = routing(source)
            if name in geometry:
                require((8 in route) == active, 'Ownership target in '+name)
                blend = properties.get('blend.'+name+'.colortex8')
                expected = ('off' if name in WRITERS else 'ONE ONE ONE ONE') if active else None
                require(blend == expected, 'Unexpected blend for '+name)
            elif name == 'deferred':
                require(route == ((0,5,6,7,8,9) if active else (0,5,6)), 'Snapshot routing')
                if active:
                    for index, fmt in ((7,'RGBA32F'),(8,'RGBA8'),(9,'R16F')):
                        require(f'const int colortex{index}Format = {fmt};' in source, 'Attachment format')
            else:
                require(route == (0,), 'Full resolution optical output')
        require(('blend.gbuffers_water.colortex7' in properties) == (supported and (active or debug in (7,8,9))),
                'Surface record blend mode')
    for mode,support,optics,style,hdr,debug in product(range(5),(0,1),(0,1),(0,1),(0,1),(0,8)):
        case={FEATURE:bool(support),'WATER_REFRACTION':mode,'WATER_OPTICS':optics,
              'WATER_STYLE':style,'SCENE_COLOR_MODE':hdr,'DEBUG_VIEW':debug}
        active=bool(mode and support and optics and style and hdr and not debug)
        values=dict(defaults,**case);values.pop(FEATURE)
        selected=parse_properties(select(props,case,values)[0])
        require((selected.get('program.composite.enabled','true')=='true')==active,'Planar dispatch')
        require(selected.get('size.buffer.colortex11')==('0.125 0.125' if active else None),'Planar resolution')
        source,_=select(expand(SHADERS/'composite.fsh'),case)
        require(routing(source)==((11,) if active else (0,)),'Planar target')
        require(('const int colortex11Format = RGBA32F;' in source)==active,'Planar storage')
    print('PASS: 160 water bed proof scheduling, resolution and target checks')
    for supported, optics, tiles, ssr, debug, hdr, style in product((0,1), repeat=7):
        case={FEATURE:bool(supported),'WATER_OPTICS':optics,'WATER_TRACE_TILES':tiles,
              'WATER_SCREEN_REFLECTIONS':ssr,'DEBUG_VIEW':8*debug,'SCENE_COLOR_MODE':hdr,'WATER_STYLE':style}
        values=dict(defaults, **case)
        values.pop(FEATURE)
        selected=parse_properties(select(props,case,values)[0])
        active=bool(supported and optics and tiles and ssr and not debug and hdr and style)
        require((selected.get('program.deferred1.enabled','true')=='true')==active, 'Depth-bound scheduling')
        require(selected.get('size.buffer.colortex10')==('0.125 0.125' if active else None), 'Depth-bound size')
        source,_=select(expand(SHADERS/'deferred1.fsh'),case)
        require(routing(source)==((10,) if active else (0,)), 'Depth-bound target')
        require(('const int colortex10Format = R32F;' in source)==active, 'Depth-bound format')
    print('PASS: 128 reflection depth-bound scheduling and buffer checks')
    for support,optics,detail,contacts,style,hdr,debug in product((0,1),repeat=7):
        case={FEATURE:bool(support),'WATER_OPTICS':optics,'WATER_SURFACE_DETAIL':detail,
              'WATER_INTERACTIONS':contacts,'WATER_STYLE':style,'SCENE_COLOR_MODE':hdr,'DEBUG_VIEW':debug}
        active=bool(support and optics and detail and contacts and style and hdr and not debug)
        values=dict(defaults,**case)
        values.pop(FEATURE)
        selected=parse_properties(select(props,case,values)[0])
        require((selected.get('program.prepare1.enabled','true')=='true')==active,'Contact scheduling')
        require(selected.get('size.buffer.colortex15')==('16 2' if active else None),'Contact storage dimensions')
        text,_=select(expand(SHADERS/'prepare1.fsh'),case)
        require(routing(text)==((15,) if active else (0,)),'Contact attachment')
        require(('const bool colortex15Clear = false;' in text)==active,'Contact persistence')
    print('PASS: 128 contact/history setting combinations')
    for language in ('en_us','zh_cn'):
        labels = parse_language((SHADERS/'lang'/(language+'.lang')).read_text(encoding='utf-8'))
        require(all('option.'+key in labels for key in options), 'Missing translation for '+language)
        choices = [labels.get('value.SCENE_AA.'+mode) for mode in options['SCENE_AA']['values']]
        require('option.SCENE_AA.comment' in labels and all(choices) and len(set(choices))==3,
                'Missing or duplicate scene AA labels in '+language)
    print('PASS: 64 live capability/setting combinations, writer routing, formats, profiles and translations')


def test_planar_migration(baseline):
    require(re.fullmatch(r'[0-9a-f]{40}',baseline),'Supply the full pre-migration Git commit')
    allowed={'shaders.properties','lang/en_us.lang','lang/zh_cn.lang',
             'lib/water_refraction.glsl','lib/water_refraction_settings.glsl',
             'lib/water_refraction_transport.glsl'}
    def renamed(name):
        match=re.fullmatch(r'composite([1-4]?)\.(fsh|vsh)',name)
        return 'composite'+str(int(match[1] or '0')+1)+'.'+match[2] if match else name
    pinned=stages=0
    with ZipFile(BytesIO(subprocess.check_output(['git','-C',str(ROOT),'archive','--format=zip',baseline,'shaders']))) as tree:
        @lru_cache(maxsize=None)
        def prior(name):
            return re.sub(r'^#include "([^"]+)"\s*$',lambda m:prior(m[1].lstrip('/')),
                          tree.read('shaders/'+name).decode('utf-8'),flags=re.M)
        for entry in tree.namelist():
            if entry.endswith('/'):continue
            name=entry.removeprefix('shaders/')
            if name not in allowed:
                path=SHADERS/renamed(name)
                data=(restore_temporal_entry(path.read_text(encoding='utf-8')).encode('utf-8')
                      if path.name=='composite5.fsh' else path.read_bytes())
                require(tree.read(entry).replace(b'\r\n',b'\n')==data.replace(b'\r\n',b'\n'),'Migration changed '+name)
                pinned+=1
        cases=[{FEATURE:True,'WATER_OPTICS':1,'WATER_REFRACTION':0,'WATER_FOAM':foam,
                'WATER_CELESTIAL_GLINT':glint,'WATER_FLOW':flow,'WATER_INTERACTIONS':contacts}
               for foam,glint,flow,contacts in product((0,1,2),(0,1),(0,1),(0,1))]
        for entry in tree.namelist():
            if not entry.endswith(('.vsh','.fsh')):continue
            name=entry.removeprefix('shaders/')
            before=prior(name);after=expand(SHADERS/renamed(name))
            for case in cases:
                a,ma=select(before,case);b,mb=select(after,case)
                require(semantic_lines(a)==semantic_lines(b),'Refraction-off migration differs '+name+str(case))
                words=set(re.findall(r'\b\w+\b',a))
                require(all(ma.get(k)==mb.get(k) for k in words),'Migration macro differs '+name)
                stages+=1
    print(f'PASS: {pinned} Git-normalized baseline files after pass rename; {stages} full refraction-off stages preserve foam/glints/flow/contacts')

def test_foam_routes():
    options=option_definitions(ROOT)
    require(options['WATER_FOAM']['default']=='0','Foam must remain opt-in')
    require(load_profiles(ROOT)['WATER_ULTRA']['WATER_FOAM']=='2','Persistent foam preset')
    source=expand(SHADERS/'composite1.fsh')
    require(options['WATER_IMPACT_FOAM']['default']=='0','Impact foam must remain opt-in')
    impact_sources = [expand(SHADERS / name) for name in
                      ('gbuffers_water.vsh', 'gbuffers_water.fsh', 'composite1.fsh')]
    impact_base = {FEATURE:True, 'WATER_STYLE':1, 'WATER_OPTICS':1, 'WATER_FOAM':1,
                   'SCENE_COLOR_MODE':1, 'DEBUG_VIEW':0, 'WATER_DIAGNOSTIC':0}
    for override, allowed in (({},True), ({'WATER_DIAGNOSTIC':3},True), ({'WATER_FOAM':2},True),
                              ({'WATER_FLOW':0,'WATER_WAVES':0,'WATER_FALLING_STREAKS':0},True),
                              ({FEATURE:False},False), ({'WATER_OPTICS':0},False), ({'WATER_STYLE':0},False),
                              ({'WATER_FOAM':0},False), ({'WATER_DIAGNOSTIC':1},False),
                              ({'WATER_DIAGNOSTIC':4},False), ({'DEBUG_VIEW':7},False), ({'SCENE_COLOR_MODE':0},False)):
        case = {**impact_base, **override}
        for stage in impact_sources:
            disabled, _ = select(stage, dict(case, WATER_IMPACT_FOAM=0))
            selected, macros = select(stage, dict(case, WATER_IMPACT_FOAM=1))
            require(('AURORA_WATER_IMPACT_ACTIVE' in macros)==allowed, 'Impact gate differs '+str(case))
            require(allowed or disabled==selected, 'Inactive impact changed shader code '+str(case))
    require(options['WATER_IMPACT_RIPPLES']['default']=='0','Impact ripples must remain opt-in')
    for override, allowed in (({},True), ({'WATER_FOAM':0},True), ({'WATER_FOAM':2},True),
                              ({FEATURE:False},False), ({'WATER_OPTICS':0},False), ({'WATER_STYLE':0},False),
                              ({'WATER_DIAGNOSTIC':2},False), ({'WATER_DIAGNOSTIC':3},False),
                              ({'DEBUG_VIEW':7},False), ({'SCENE_COLOR_MODE':0},False)):
        case = {**impact_base, 'WATER_IMPACT_FOAM':0, **override}
        for stage in impact_sources:
            off, _ = select(stage, dict(case, WATER_IMPACT_RIPPLES=0))
            on, macros = select(stage, dict(case, WATER_IMPACT_RIPPLES=1))
            require(('AURORA_WATER_IMPACT_RIPPLES_ACTIVE' in macros)==allowed, 'Ripple optics gate '+str(case))
            require(('AURORA_WATER_IMPACT_ACTIVE' in macros)==allowed, 'Ripple producer gate '+str(case))
            require(allowed or off==on, 'Inactive ripples changed shader code '+str(case))
    temporal = expand(SHADERS/'composite5.fsh')
    for speed,foam,history,ripples,impact in product((0,1,2),(0,1,2),(0,1),(0,1),(0,1)):
        case = dict(impact_base, WATER_WAVE_SPEED=speed, WATER_FOAM=foam,
                    WATER_TEMPORAL=history, WATER_IMPACT_RIPPLES=ripples, WATER_IMPACT_FOAM=impact)
        writer, _ = select(source, case)
        reader, _ = select(temporal, case)
        moving = bool((ripples or (impact and foam)) and history and speed)
        markers = (int(ripples) + int(bool(impact and foam))) if moving else 0
        require(writer.count('waterHasMovingImpact = true;')==markers, f'Impact evidence mismatch {case}')
        targets = (0,13,14) if foam==2 else (0,)
        require(routing(writer)==(targets+(9,) if moving else targets),
                f'Unexpected optical history output {case}')
        require(('out float impactHistoryMask' in writer)==moving, f'Impact history mask writer {case}')
        require(writer.count('impactHistoryMask = waterHasMovingImpact')==int(moving),
                f'Impact output must be written exactly once {case}')
        if moving:
            require(writer.rfind('impactHistoryMask =')>writer.rfind('resolveWaterFoam('),
                    f'Impact evidence written before foam evaluation {case}')
        require(('texelFetch(colortex9,pixel,0)' in reader)==moving, f'Impact history mask reader {case}')
    print('PASS: 72 waterfall history routes with independent foam and ripple controls',flush=True)
    checks=0
    for foam,support,optics,style,hdr,debug in product((0,1,2),(False,True),(0,1),(0,1),(0,1),(0,7)):
        case=dict(WATER_FOAM=foam,IRIS_FEATURE_PER_BUFFER_BLENDING=support,WATER_OPTICS=optics,
                  WATER_STYLE=style,SCENE_COLOR_MODE=hdr,DEBUG_VIEW=debug)
        selected,macros=select(source,case)
        active=bool(foam and support and optics and style and hdr and not debug)
        history=active and foam==2
        require(('AURORA_WATER_FOAM_ACTIVE' in macros)==active,'Foam gate mismatch')
        require(('AURORA_WATER_FOAM_HISTORY' in macros)==history,'Foam history gate mismatch')
        require(routing(selected)==((0,13,14) if history else (0,)),'Foam MRT routing')
        for text in ('const int colortex13Format = RGBA16F;','const int colortex14Format = RG32F;',
                     'const bool colortex13Clear = false;','const bool colortex14Clear = false;',
                     'uniform sampler2D colortex13;','uniform sampler2D colortex14;'):
            require((text in selected)==history,'Unexpected persistent attachment declaration')
        checks+=1
    print(f'PASS: {checks} opt-in foam routing, persistent formats and default-off checks',flush=True)


def test_underwater_routes():
    options=option_definitions(ROOT)
    require(options['WATER_UNDERWATER']['default']=='0','Underwater optics must remain opt-in')
    require(load_profiles(ROOT)['WATER_HIGH']['WATER_UNDERWATER']=='1','Underwater preset')
    count=0
    for option,support,optics,hdr,debug in product((0,1),(False,True),(0,1),(0,1),(0,7)):
        config=dict(WATER_UNDERWATER=option,IRIS_FEATURE_PER_BUFFER_BLENDING=support,
                    WATER_OPTICS=optics,SCENE_COLOR_MODE=hdr,DEBUG_VIEW=debug)
        active=bool(option and support and optics and hdr and not debug)
        for name,ext in (('gbuffers_water','vsh'),('gbuffers_water','fsh'),('composite1','fsh')):
            source,macros=select(expand(SHADERS/(name+'.'+ext)),config)
            require(('AURORA_WATER_UNDERWATER_ACTIVE' in macros)==active,'Underwater active mismatch')
            token='resolveWaterUnderwater' if name=='composite1' else 'waterInterfaceHeight'
            require((token in source)==active,'Unexpected underwater code in bypass stage')
            if ext=='fsh' and name=='gbuffers_water' and active:
                require(routing(source)==(0,7,8),'Exit records must reuse existing surface data')
        count+=1
    capture=(SHADERS/'lib/water_exit_capture.glsl').read_text()
    require('interfaceHeight<=.0625' in capture and 'if(dot(normal,up)<0.0)normal=-normal;' in capture,
            'Reversed top requires height evidence before orienting the normal')
    print(f'PASS: {count} finite-exit gates, buffer reuse and true-bottom exclusion checks',flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--historical', action='store_true', help='Also replay the complete pinned M0 suite')
    parser.add_argument('--migration-base', help='Compare this pass-layout migration with its pre-migration commit')
    args = parser.parse_args()
    test_pack()
    test_scene_aa()
    test_lake_guard()
    test_cloud_capture()
    test_reflected_aurora()
    test_water_sky_glow()
    check_falling_water()
    test_foam_routes()
    test_underwater_routes()
    test_temporal()
    from validate_water_diagnostic import diagnostic_tests
    diagnostic_tests()
    if args.migration_base:
        test_planar_migration(args.migration_base)
    test_lab()
    if args.historical:
        print('Replaying original M0 checks from '+BASE, flush=True)
        test_history()
