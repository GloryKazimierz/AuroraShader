"""Bitwise equivalence of stepped refraction on synthetic depth and colour inputs.

Timings cover four 320 x 192 water resolves and optionally the full preset
at 512 x 288. Only composite1 is timed. Query pairs exclude the
tile pass, diagnostic shader, uploads and readbacks. No in-game FPS inference.
"""
import argparse
from hashlib import sha256
import json
import shutil
import tempfile
import math
from pathlib import Path
import struct

import bed_fixture as bed
from benchmark_water_current import CaptureTimer, measure
import compile_glsl as glsl
from render_water_bench import finite_image
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_stepped import FORMATS, FRAG, HEADER, OPTIONS, prepare_tiles
from validate_gpu_water_transport import slab_scene
from validate_iris_water_patch import archived_tree

REFERENCE = '06b22fe9d02207d33f9a18df5adc22b2570f921a'


def _trace(runner, scene, tex):
    # Extend the existing ray probe with both RGB components before transport.
    # A matching half-float composite alone could hide a small radiance change.
    src = HEADER.replace('WATER_REFRACTION 1','WATER_REFRACTION 4')
    src += glsl.expand(glsl.SHADERS/'lib/water_refraction.glsl')
    src += glsl.expand(glsl.SHADERS/'lib/water_refraction_tiles.glsl')
    src += """
layout(location=1) out vec4 sunPart;
layout(location=2) out vec4 indirectPart;
"""
    require(FRAG.count('result = vec4(-1.0);') == 1 and FRAG.strip().endswith('}'), 'Ray probe changed')
    src += FRAG.strip()[:-1].replace('result = vec4(-1.0);',
                                     'sunPart = indirectPart = result = vec4(-1.0);')
    src += """
    sunPart = vec4(hit.directRadiance,hit.directShare);
    indirectPart = vec4(hit.indirectRadiance,1.);
}
"""
    uniforms = [u for u in scene['uniforms'] if u[0] in ('gbufferProjection','gbufferProjectionInverse')]
    uniforms.append(('fixtureUp','f3',scene['up']))
    inputs = [(n,data,FORMATS[n]) for n,data in tex.items() if n not in ('colortex0','colortex1')]
    image = runner.render('Bed ray and RGB',runner.pair('composite1',wrapper=src),
                          scene['width'],scene['height'],inputs,uniforms,
                          extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F')),capture_all=True)
    require(finite_image(image),'Nonfinite ray')
    raw = {'trace': runner.last_output.read_bytes()}
    for index,key in enumerate(('direct_share','indirect'),1):
        data = Path(str(runner.last_output)+'.slot'+str(index)).read_bytes()
        require(len(data)==len(raw['trace']) and all(math.isfinite(v) for v, in struct.iter_unpack('<f',data)),
                'Invalid RGB readback')
        raw[key] = data
    return image,raw


def _compare(runner, trees, label, scene, tex, *, timed=False):
    w,h = scene['width'],scene['height']
    inputs = [(n,data,FORMATS[n]) for n,data in tex.items()]
    optional = list(tex)+[u[0] for u in scene['uniforms']]
    sources,draws = {},{}
    for name,tree in trees.items():
        bind(tree)
        rays,raw = _trace(runner,scene,tex)
        pair = runner.pair('composite1',dict(OPTIONS,WATER_REFRACTION=4))
        image = runner.render(label,pair,w,h,inputs,scene['uniforms'],storage='RGBA16F',optional=optional)
        draws[name] = (*runner.draws[-1],pair)
        sources[name] = sha256(pair[1].read_bytes()).hexdigest()
        require(finite_image(image),'Nonfinite HDR')
        raw['hdr'] = runner.last_output.read_bytes()
        if name=='baseline':
            reference = raw
        else:
            for key,data in raw.items():
                require(data==reference[key],label+' '+key+' differs at the bit level')
    require(sources['baseline']!=sources['candidate'],'Identical composite source')
    hits = sum(p[3]>0. for row in rays for p in row)
    require(hits>0,label+' has no hits')
    result = dict(size=[w,h],pixels=w*h,hits=hits,source_sha256=sources,
                  identical_sha256={k:sha256(v).hexdigest() for k,v in reference.items()})
    if timed:
        t = measure(runner,draws,'equivalence-'+label)
        medians = t['summary']
        result.update(timing=t,median_ratio=medians['candidate']['median_us']/medians['baseline']['median_us'])
    print(label,hits,'matched',result.get('median_ratio',''),flush=True)
    return result,rays


def _edges(runner,trees):
    # Normal production tiles with a missing halo are deliberately invalid.
    # Force the fine reader to the last legal 3x3 centres with a synthetic,
    # conservative nearest depth over this uniformly valid slab.
    scene = slab_scene(81,57,depth=.09,pitch=82.)
    tex = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
    z = min(p[0] for row in tex['colortex6'] for p in row)
    tex['colortex11'] = [[(-4.,-4.,z,-2.)]*10 for _ in range(7)]
    result,rays = _compare(runner,trees,'synthetic-border',scene,tex)
    edges = {}
    for name,x,y in [('left',1,28),('right',79,28),('bottom',40,1),('top',40,55)]:
        hit = rays[y][x]
        require(hit[:2]==(x,y) and 0.<hit[3]<1.,'Missing border coverage '+name)
        edges[name] = hit
    result['edges'] = edges
    return result


def _damage(runner,trees):
    scene = bed.terrace_scene(pitch=42.,step=5.73)
    tex = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
    clean,before = _compare(runner,trees,'witness',scene,tex)
    # Freeze the original valid tiles, so only the shifted endpoint check
    # can observe a failure two rows beyond the nominal receiver centre.
    failures = [('colortex5',(0.,0.,0.,0.)),('depthtex1',(.5,0.,0.,1.)),
                ('colortex8',(2./255.,.5,1.,0.)),('colortex9',(-1.,0.,0.,1.)),
                ('depthtex0',(.1,0.,0.,1.))]
    probes = {}
    for x,(name,value) in zip((48,64,80,96,112),failures):
        u,v,_,weight = before[55][x]
        require(v==50 and 0.<weight<1.,'Missing shifted fit for '+name)
        tex[name][52][int(u)] = value
        probes[name] = dict(source=[x,55],damaged=[int(u),52])
    damaged,after = _compare(runner,trees,'damaged',scene,tex)
    require(all(after[y][x]==(-1.,)*4 for x,y in (p['source'] for p in probes.values())),
            'Broken witness remained active')
    require(before[55][84][3]>0. and before[55][84]==after[55][84],'Lost unaffected fit')
    damaged.update(rejected=probes,unchanged=[84,55])
    return clean,damaged


def boundary_samples(runner, trees):
    """Compare raw inputs before a tile can screen out invalid samples."""
    # Spread one mutation per pixel across the middle of the slab. The
    # surface is horizontal in world space. Its height is always -4.
    tests = [
        ('black','colortex5',0,0.,True), ('bright','colortex5',1,65504.,True),
        ('negative','colortex5',2,-.1,False), ('alpha','colortex5',3,.999,False),
        ('direct_off','colortex9',0,0.,True), ('direct_full','colortex9',0,1.,True),
        ('direct_below','colortex9',0,-.001,False), ('direct_above','colortex9',0,1.01,False),
        ('other_layer','colortex8',0,2./255.,False), ('overlap','colortex8',3,1./255.,False),
        ('wrong_opaque','depthtex1',0,.1,False), ('wrong_front','depthtex0',0,.5,False),
        ('negative_front','depthtex0',0,-.0001,False), ('sky','depthtex0',0,1.,False),
        ('far_bed','colortex6',0,1.,False), ('no_water','colortex7',3,1.,False),
        ('normal_length','colortex7',0,.2,False)
    ]
    for texture,channel in [('colortex5',0),('colortex5',3),('colortex6',0),
                            ('colortex7',1),('colortex7',3),('colortex9',0),
                            ('depthtex1',0),('depthtex0',0)]:
        for name,value in (('nan',float('nan')),('inf',float('inf')),('negative_inf',-float('inf'))):
            tests.append((f'{texture}_{channel}_{name}',texture,channel,value,False))
    w,h = 96,48
    sc = slab_scene(w,h,depth=1.8,pitch=42.)
    tex = sc['textures']
    for x,(_,name,channel,value,_) in enumerate(tests,24):
        tap = list(tex[name][24][x])
        tap[channel] = value
        tex[name][24][x] = tuple(tap)
    for i in (1,2):
        x = 24+len(tests)
        tex['depthtex0'][24][x] = (tex['colortex7'][24][x][3]+i/16777216.,0.,0.,1.)
        tests.append((f'depth_delta_{i}',None,None,None,i==1))
    inputs = [(n,tex[n],FORMATS[n]) for n in ('colortex5','colortex6','colortex7','colortex8',
                                              'colortex9','depthtex0','depthtex1')]
    uniforms = [u for u in sc['uniforms'] if u[0]=='gbufferProjectionInverse']
    uniforms.append(('fixtureUp','f3',sc['up']))
    for label,tree in trees.items():
        bind(tree)
        src = HEADER.replace('WATER_REFRACTION 1','WATER_REFRACTION 4')
        src += glsl.expand(tree/'lib/water_refraction.glsl')
        src += """
layout(location=0) out vec4 result;
void main() {
    vec3 point,rgb;
    float depth;
    bool valid=waterRefractSample(ivec2(gl_FragCoord.xy),textureSize(colortex7,0),
                                 -4.*fixtureUp,fixtureUp,point,rgb,depth);
    result=valid ? vec4(rgb,depth) : vec4(-1.);
}
"""
        frame = runner.render('Raw receiver',runner.pair('composite1',wrapper=src),w,h,inputs,uniforms)
        require(finite_image(frame),'Invalid raw tap output')
        for x,(name,_,_,_,expected) in enumerate(tests,24):
            require((frame[24][x][3]>=0.)==expected,label+' input '+name)
        raw = runner.last_output.read_bytes()
        if label=='baseline':
            reference = raw
        else:
            require(raw==reference,'Different receiver samples')
    return dict(accepted=[t[0] for t in tests if t[-1]],rejected=[t[0] for t in tests if not t[-1]],
                identical_sha256=sha256(reference).hexdigest())


def run(runner,baseline,candidate):
    """Use fresh runner scratch space and the two revisions' shaders directories."""
    original = gpu.SHADERS
    trees = dict(baseline=baseline,candidate=candidate)
    runner.draws = []
    try:
        hashes = {key:bind(path) for key,path in trees.items()}
        require(hashes['baseline']!=hashes['candidate'],'Supply distinct revisions')
        raw = boundary_samples(runner,trees)
        cases = {}
        for name in ('flat','wall','reverse','steep','odd'):
            w,h = (163,99) if name=='odd' else (320,192)
            scene = (slab_scene(w,h,depth=1.8,pitch=42.) if name=='flat' else
                     bed.terrace_scene(w,h,pitch=62. if name=='steep' else 42.,
                                       waves=.07,near_shelf=name=='reverse'))
            tiles = {}
            for key,path in trees.items():
                bind(path)
                tex = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
                tiles[key] = runner.last_output.read_bytes()
            require(tiles['baseline']==tiles['candidate'],name+' tile producer changed')
            cases[name],_ = _compare(runner,trees,name,scene,tex,timed=name!='odd')
            cases[name]['tile_sha256'] = sha256(tiles['candidate']).hexdigest()
        cases['border'] = _edges(runner,trees)
        cases['witness'],cases['damaged'] = _damage(runner,trees)
        require(hashes=={key:bind(path) for key,path in trees.items()},'Shader tree changed')
        return dict(ok=True,scope=__doc__,graphics=runner.gl,baseline_sha256=hashes['baseline'],
                    shader_sha256=hashes['candidate'],taps=raw,cases=cases,queries_per_timed_version=64)
    finally:
        bind(original)


def cove(runner, baseline, candidate):
    """Replay the published cove with the full preset. Time composite1 only."""
    import render_water_inlet as inlet
    cxx = shutil.which('g++')
    require(cxx,'FFT input generation requires g++')
    original = gpu.SHADERS
    try:
        bind(candidate)
        frames,times,driver = inlet.native_frames(runner,cxx,(16.,17.,20.,24.))
        scene = inlet.make_scene(2.,shelf=False)
        shadow = inlet.shadows(scene['eye'],shelf=False)
        draws = {}
        expected = (gpu.ROOT/'docs/images/water-bed-motion-cove.png').read_bytes()
        for name,tree in [('baseline',baseline),('candidate',candidate)]:
            bind(tree)
            for label,hdr,display in inlet.snapshots(runner,tree.parent,scene,shadow,frames[1],
                                                     times[1],'WATER_INLET',{name:{}},draws=draws):
                raw = draws[label][1].read_bytes()
                image = runner.scratch/(name+'.png')
                inlet.bench.png(image,display)
                require(image.read_bytes()==expected,'Cove display changed')
                if name=='baseline':
                    reference = raw
                else:
                    require(raw==reference,'Cove HDR changed')
        results = measure(runner,draws,'moonlit-inlet')
        return dict(size=[inlet.WIDTH,inlet.HEIGHT],seconds=times[1],pitch=2.,compute=driver['gl'],
                    hdr_sha256=sha256(reference).hexdigest(),display_sha256=sha256(expected).hexdigest(),
                    timing=results,median_ratio=results['summary']['candidate']['median_us']/
                                                results['summary']['baseline']['median_us'])
    finally:
        bind(original)


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--cove',action='store_true',help='Also time Moonlit Inlet with FFT and SSR (needs g++)')
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    require(not dest.exists() and current not in dest.parents,'Choose an unused report path outside shaders')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-bed-fast-') as temp:
        work = Path(temp)
        commit,base = archived_tree(work,REFERENCE)
        runner = timer(work,args.cxx)
        report = run(runner,base/'shaders',current)
        report['reference_commit'] = commit
        if args.cove:
            report['cove'] = cove(runner,base/'shaders',current)
        require(gpu.shader_digest()==report['shader_sha256'],'Shader tree changed during validation')
    with dest.open('x',encoding='utf8',newline='\n') as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
