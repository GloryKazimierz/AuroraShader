"""Production diagnostic scheduling and unchanged normal/legacy stages."""
import hashlib,json,re
from itertools import product
from compile_glsl import ROOT,SHADERS,expand

# These are the only two existing diagnostic snapshots compiled with FFT.
# Verify the full new stages first, then remove only the additive helper
# and its call sites to keep both of the earlier golden checks intact.
CENTERED_STAGES = {
    'gbuffers_water.fsh': '35beba7f1145f05af56d3111c385c5e7efd38a87bf0257b90802b4825edc63eb',
    'composite1.fsh': '150f142a2c206c12ef440ac37e489db0fba3d077662296c22178c5349a97f7d4',
}


def previous_footprint(selected, program):
    lines=selected.splitlines()
    def remove(start,end):
        if lines.count(start)!=1:
            raise ValueError('Missing or repeated FFT footprint block in '+program)
        i=lines.index(start)
        del lines[i:lines.index(end,i)+1]
    remove('bool waterFftCenteredFootprint(vec3 viewPoint, vec2 size, out vec2 dx, out vec2 dy) {','}')
    if program=='gbuffers_water.fsh':
        remove('vec2 centeredDx, centeredDy;','}')
    else:
        call='if (!waterFftCenteredFootprint(point, vec2(size), dx, dy))'
        remove('if ((mat3(gbufferModelViewInverse) * point).y >= 0.0) return scene;',call)
    return '\n'.join(lines)


def stage_fingerprint(source,options,legacy_program=None,restore_footprint=False):
    from validate import select,semantic_lines
    starting={k:'1' for k,v in options.items() if k.startswith('IRIS_FEATURE_') and v}
    if legacy_program:
        from validate_waterfall import legacy_selection
        selected,macros=legacy_selection(legacy_program,source,options,starting)
    else:
        selected,macros=select(source,options,starting)
    if restore_footprint:
        selected=previous_footprint(selected,legacy_program)
    words=set(re.findall(r'\b\w+\b',selected))
    payload=dict(lines=semantic_lines(selected),macros={k:macros[k] for k in sorted(words) if k in macros})
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()


def diagnostic_tests():
    from validate import select,routing,require,FEATURE
    from validate_settings_profiles import option_definitions,parse_properties,load_profiles
    fixture=json.loads((ROOT/'tools/fixtures/water_diagnostic_baseline.json').read_text(encoding='utf-8'))
    checked=set()
    for case in fixture['stages']:
        # This frozen resolve predates reflected sky halos. Compare its original light sources.
        options = dict(case['options'])
        if case['program'] == 'composite1.fsh':
            options['CELESTIAL_GLOW'] = 0
        name=case['program']
        source=expand(SHADERS/name)
        live=stage_fingerprint(source,options,legacy_program=name)
        if name in CENTERED_STAGES and options.get('WATER_FFT') and options.get('IRIS_FEATURE_COMPUTE_SHADERS') and options.get('IRIS_FEATURE_CUSTOM_IMAGES'):
            require(live==CENTERED_STAGES[name],'Centered FFT stage changed: '+name)
            checked.add(name)
            live=stage_fingerprint(source,options,legacy_program=name,restore_footprint=True)
        require(live==case['sha256'],'Diagnostic changed normal/legacy stage '+name+str(case['options']))
    require(checked==set(CENTERED_STAGES),'Missing centered spectral diagnostic cases')
    options=option_definitions(ROOT);defaults={k:v['default'] for k,v in options.items()}
    require(defaults['WATER_DIAGNOSTIC']=='0','Diagnostic default must be off')
    require(all('WATER_DIAGNOSTIC' not in p for p in load_profiles(ROOT).values()),'Unrequested profile override')
    checks=0;source=(SHADERS/'shaders.properties').read_text(encoding='utf-8')
    for mode,support,hdr,debug,optics,style in product((1,2,3,5),(False,True),(0,1),(0,7),(0,1),(0,1)):
        case=dict(WATER_DIAGNOSTIC=mode,IRIS_FEATURE_PER_BUFFER_BLENDING=support,SCENE_COLOR_MODE=hdr,
                  DEBUG_VIEW=debug,WATER_OPTICS=optics,WATER_STYLE=style)
        active=bool(support and hdr and not debug)
        selected,macros=select(expand(SHADERS/'composite1.fsh'),case)
        require(('AURORA_WATER_DIAGNOSTIC_ACTIVE' in macros)==active,'Diagnostic capability gate mismatch')
        values=dict(defaults,**case);values.pop(FEATURE)
        properties=parse_properties(select(source,case,values)[0])
        require((properties.get('program.composite1.enabled','true')=='true')==active,'Diagnostic resolve scheduling differs')
        require((properties.get('blend.gbuffers_water.colortex8')=='ONE ONE ONE ONE')==active,'Diagnostic independent ownership blend missing')
        actual,_=select(expand(SHADERS/'gbuffers_water.fsh'),case)
        expected=(0,7,8) if active else ((0,7) if debug==7 else (0,))
        require(routing(actual)==expected,'Diagnostic auxiliary capture layout differs')
        if active:
            require('beginWaterDiagnostic(pixel,textureSize(colortex0,0));' in selected,'Live diagnostics not initialized')
            require('color.rgb=waterDiagnosticColor();' in selected,'Live diagnostics not displayed')
        checks+=1
    for mode in (1,2,3,4,5,6,7,8):
        case=dict(WATER_DIAGNOSTIC=mode,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_TEMPORAL=1)
        body,macros=select(expand(SHADERS/'composite5.fsh'),case)
        require('AURORA_WATER_TEMPORAL_ACTIVE' not in macros,'Diagnostic colors leaked into temporal history')
        require(routing(body)==(0,),'Diagnostic allocates unwanted temporal output')
        require('return false;' in body,'Diagnostic bloom bypass missing')
    evidence_checks=0
    for support,optics,style,caustics,shadows,debug in product((False,True),(0,1),(0,1),(0,1),(False,True),(0,7)):
        case=dict(WATER_DIAGNOSTIC=4,IRIS_FEATURE_PER_BUFFER_BLENDING=support,WATER_OPTICS=optics,
                  WATER_STYLE=style,WATER_CAUSTICS=caustics,SHADOWS_ENABLED=shadows,DEBUG_VIEW=debug,WATER_NEARCLIP=0)
        body,macros=select(expand(SHADERS/'final.fsh'),case)
        active=bool(support and optics and style and caustics and shadows and not debug)
        require(('AURORA_WATER_NEARCLIP_EVIDENCE' in macros)==active,'Diagnostic4 existing evidence gate differs')
        require('AURORA_WATER_NEARCLIP_ACTIVE' not in macros,'Diagnostic4 enabled visible nearclip correction')
        require('AURORA_WATER_DIAGNOSTIC_ACTIVE' not in macros,'Diagnostic4 forced auxiliary capture')
        values=dict(defaults,**case);values.pop(FEATURE)
        props=parse_properties(select(source,case,values)[0])
        scheduled=bool(support and optics and style and not debug)
        require((props.get('program.composite1.enabled','true')=='true')==scheduled,'Diagnostic4 changed native scheduling')
        evidence_checks+=1
    print(f'PASS: {len(fixture["stages"])} pinned normal/legacy stage comparisons, plus two centered FFT stages, {checks} auxiliary scheduling and {evidence_checks} existing-evidence cases')
    return dict(pinned_stages=len(fixture['stages']),routing_cases=checks,evidence_cases=evidence_checks)

if __name__=='__main__':diagnostic_tests()
