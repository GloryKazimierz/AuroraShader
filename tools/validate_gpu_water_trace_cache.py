"""Compare water SSR traversal before and after reusing a segment endpoint.

One native draw per fixture and budget/tile variant captures all twelve
return values from the production classified trace. Compare raw bytes, not
a tolerance or an image metric. Synthetic inputs only, no gameplay or timing.
Use --cpu-only to inspect fixtures and compile the probes without a GPU.
"""
import argparse
from collections import Counter
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

import compile_glsl as glsl
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
import validate_gpu_water_ray_budget as rays
import validate_gpu_water_ssr_limits as limits
from validate_water_screen_reflection import inverse, perspective, project, trace_fixtures
from validate_water_waves import f32

BUDGETS = (64,128)
CHANNELS = (('outcome','pixel_x','pixel_y','confidence'),('red','green','blue','steps'),
            ('view_x','view_y','view_z','distance'))
CODES = ('unresolved','hit','occluded','invalid')
PROBE = """
uniform sampler2D testOrigin, testDirection;
layout(location=0) out vec4 traceState;
layout(location=1) out vec4 traceData;
layout(location=2) out vec4 tracePoint;
void main() {
    ivec2 p = ivec2(gl_FragCoord.xy), cell;
    vec3 origin = texelFetch(testOrigin,p,0).xyz;
    vec3 direction = texelFetch(testDirection,p,0).xyz;
    vec3 point, rgb;
    int steps, outcome;
    float distance, confidence;
    bool hit = traceWaterSceneClassified(origin,direction,cell,point,rgb,distance,confidence,steps,outcome);
    traceState = vec4(float(outcome),vec2(cell),confidence);
    traceData = vec4(rgb,hit == (outcome == WATER_TRACE_HIT) ? float(steps) : -1.);
    tracePoint = vec4(point,distance);
}
"""


def matrices(projection):
    return [('gbufferProjectionInverse','m4',matrix_uniform(inverse(projection))),
            ('gbufferProjection','m4',matrix_uniform(projection))]


def ray(label,origin,target):
    return label,origin[:3],tuple(b-a for a,b in zip(origin[:3],target[:3]))


def edges(budget):
    tx,uniforms,starts,labels = limits.ray_fixture(budget)
    color,paired,raw = [t[1] for t in tx]
    depth,_ = limits.projection(1.)
    queries = []
    for (x,y,dx,dy),label in zip(starts,labels):
        length = math.hypot(dx,dy)
        direction = (dx/length,dy/length,0.)
        origin = ((x/128.-1.)*4.-direction[0]*.05,(y/128.-1.)*4.-direction[1]*.05,-4.)
        queries.append(('start-'+label[0],origin,direction))

    # For the middle of a trace, force a tiny skipped interval immediately
    # BEFORE the hit cell. A stale cached endpoint can put firstT just inside
    # the preceding cell. A larger offset encounters a real unpaired blocker.
    # Use a separate corridor for each sign, away from the start-limit tests.
    def point(x,y,z):
        return ((x/128.-1.)*z,(y/128.-1.)*z,-z)
    for sx,sy in product((-1,1),repeat=2):
        a,b = (40.5 if sx>0 else 215.5),(62.5 if sy>0 else 193.5)
        x,y = int(a+48*sx),int(b+48*sy)
        # At the corner, z = 4 / (1 - 47.5/120) = 6.621 m. The
        # center sample starts slightly in front of the ray's entry depth.
        color[y][x] = limits.BRIGHT
        paired[y][x] = raw[y][x] = depth(6.58)
        raw[y][x-sx] = depth(2.)
        for dy in (0.,limits.TINY/2,limits.TINY,-limits.TINY,limits.NORMAL,-limits.NORMAL):
            y0 = b+sy*dy
            label = 'middle-tie' if not dy else ('middle-skip' if abs(dy)<.0001 else 'middle-side')
            queries.append(ray(label,point(a,y0,4.),point(a+60*sx,y0+60*sy,8.)))

    # Corrupt only a later cell. The query must have traversed valid
    # intervals before finding malformed payloads and mismatched depths.
    valid = depth(4.)
    bad = ((limits.BRIGHT,valid,depth(3.9)),((math.inf,0.,0.,1.),valid,valid),
           ((math.nan,0.,0.,1.),valid,valid),(limits.BRIGHT,(math.nan,0.,0.,1.),valid),
           (limits.EMPTY,limits.CLEAR,(math.inf,0.,0.,1.)),
           (limits.EMPTY,limits.CLEAR,(math.nan,0.,0.,1.)))
    for j,samples in enumerate(bad):
        y = 26+j
        for sign in (-1,1):
            x = 128+sign*26
            color[y][x],paired[y][x],raw[y][x] = samples
            queries.append(('invalid-record',point(128.,y+.5,4.),(sign,0.,0.)))
    return 'limits'+str(budget),tx,uniforms,queries,(budget,)


def fixtures():
    for budget in BUDGETS:
        yield edges(budget)
    wall = [ray(label,origin,target) for budget in BUDGETS
            for label,origin,target,_,_ in rays.cases('wall',budget)]
    yield 'wall',rays.scene('wall'),matrices(rays.PROJECTION),wall,BUDGETS

    # Reuse the independent world-plane fixture, with depth varying per texel.
    slab = next(f for f in trace_fixtures() if f['name']=='slanted')
    tx = [('colortex5',slab['color'],'RGBA16F')]
    for name,key in (('colortex6','depth'),('depthtex1','opaque_depth')):
        tx.append((name,[[(z,0.,0.,1.) for z in row] for row in slab[key]],'R32F'))
    yield 'slanted',tx,matrices(slab['projection']),[
        ('slanted',q['origin'],q['direction']) for q in slab['queries']],BUDGETS

    # Approach the camera from behind a plane only 15 mm past near.
    # Test just inside and outside both near rejection thresholds.
    p = perspective(115.,1.5)
    z = project((0.,0.,-.065),p)[1]
    colors = [[rays.SIDE]*96 for _ in range(64)]
    depths = [[(z,0.,0.,1.)]*96 for _ in range(64)]
    tx = [('colortex5',colors,'RGBA16F'),('colortex6',depths,'R32F'),('depthtex1',depths,'R32F')]
    queries = []
    for d,u,v in product((.0499,.05009,.05011,.09999,.10011,.12,.25,1.),
                         (-.98,-.75,-.3,.3,.75,.98),(-.9,-.4,.4,.9)):
        target = (.065*u/p[0][0],.065*v/p[1][1],-.065)
        queries.append(ray('near',(0.,0.,-d),target))
    for value in (math.inf,-math.inf,math.nan):
        queries.append(('invalid-origin',(value,0.,-1.),(1.,1.,0.)))
        queries.append(('invalid-direction',(0.,0.,-1.),(1.,value,0.)))
    yield 'wide-near',tx,matrices(p),queries,BUDGETS


def source():
    return ('#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_optics_settings.glsl')+
            '\n'+glsl.expand(glsl.SHADERS/'lib/water_screen_reflection.glsl')+PROBE)


def options(b,t):
    return dict(rays.OPTIONS,WATER_REFLECTION_STEPS=b,WATER_TRACE_TILES=t)


def prepare():
    cases = list(fixtures())
    for name,tx,uniforms,queries,budgets in cases:
        require(len(tx)==3 and len(uniforms)==2 and 0<len(queries)<=2048,name)
        w,h = len(tx[0][1][0]),len(tx[0][1])
        require(w%8==h%8==0 and all(len(image)==h and all(len(r)==w for r in image)
                for _,image,_ in tx),'Inconsistent texture shape')
        for label,o,d in queries:
            require(len(o)==len(d)==3,label)
            if not label.startswith('invalid-'):
                require(all(map(math.isfinite,o+d)) and math.hypot(*d)>0.,label)
        print(name,len(queries),'queries',budgets,flush=True)
    return cases


def offline(trees,cases):
    # The older CPU reference counts processed cells, not dominant-axis
    # reach. Use a roomy 128 budget only to check the fixture geometry.
    from validate_water_screen_reflection import trace_scene
    for name,tx,uniforms,queries,_ in cases:
        if not (name.startswith('limits') or name=='wide-near'):
            continue
        depths = [[[f32(p[0]) for p in row] for row in image] for _,image,_ in tx[1:]]
        inv,projection = (tuple(tuple(f32(v[r+4*c]) for c in range(4)) for r in range(4))
                          for _,_,v in uniforms)
        hits = Counter()
        for label,o,d in queries:
            if label.startswith('start-'):
                continue
            trace = trace_scene(tuple(map(f32,o)),tuple(map(f32,d)),projection,inv,tx[0][1],*depths,steps=128)
            hits[label] += int(trace['valid'])
        if name.startswith('limits'):
            require(hits['middle-skip']==12 and hits['middle-side']==4 and not hits['invalid-record'],
                    'The CPU controls no longer straddle the corner')
        else:
            require(0<hits['near']<192,'Missing near-plane controls')
        print('CPU reference hits',name,dict(hits))
    compiler = shutil.which('glslangValidator')
    require(compiler,'glslangValidator not found')
    for tree in trees:
        digest = bind(tree)
        for b,t in product(BUDGETS,(0,1)):
            src = glsl.configure(source(),options(b,t))
            result = subprocess.run([compiler,'--stdin','-S','frag'],input=src,text=True,
                                    capture_output=True,timeout=30)
            require(result.returncode==0,result.stdout+result.stderr)
        require(digest==gpu.shader_digest(),'Shaders changed')
        print('Compiled four fragment probes on CPU',digest,flush=True)


def inspect(raw,queries,budget):
    counts = Counter()
    for (label,_,_),state,data,point in zip(queries,*(struct.iter_unpack('<4f',r) for r in raw)):
        code = state[0]
        require(all(map(math.isfinite,state+data+point)) and code in range(4),'Invalid trace record')
        require(0.<=data[3]<=budget and 0.<=state[3]<=1.,'Step count or confidence out of range')
        if code==1:
            require(min(state[1:3])>=0. and state[3]>0. and .0499<=point[3]<=64.001,'Invalid hit')
        else:
            require(state[1:]==(-1.,-1.,0.) and data[:3]==(0.,)*3 and point==(0.,)*4,'Invalid miss')
        if label.startswith('invalid-'):
            require(code==3,'Malformed record escaped')
        counts[label+'/'+CODES[int(code)]] += 1
    return dict(counts)


def measure(runner,tree,cases):
    digest = bind(tree)
    programs = {(b,t):runner.pair('composite1',options(b,t),source()) for b,t in product(BUDGETS,(0,1))}
    prepass = runner.pair('deferred1',options(64,1))
    captures = {}
    for name,tx,uniforms,queries,budgets in cases:
        w,h = len(tx[0][1][0]),len(tx[0][1])
        tiles = runner.render('Bounds',prepass,w//8,h//8,tx,uniforms[:1],storage='R32F')
        rays_tx = [(n,[[q[i]+(1.,) for q in queries]],'RGBA32F')
                   for n,i in (('testOrigin',1),('testDirection',2))]
        for b,t in product(budgets,(0,1)):
            key = f'{name}-{b}-{t}'
            textures = tx+rays_tx+([('colortex10',tiles,'R32F')] if t else [])
            runner.render(key,programs[b,t],len(queries),1,textures,uniforms,
                          extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F')),capture_all=True)
            out = str(runner.last_output)
            raw = [Path(out+suffix).read_bytes() for suffix in ('','.slot1','.slot2')]
            require(all(len(r)==len(queries)*16 for r in raw),'Short capture')
            counts = inspect(raw,queries,b)
            if name.startswith('limits'):
                require(counts.get('middle-skip/hit',0)>0 and counts.get('middle-side/occluded',0)>0,
                        'Missing middle sliver controls')
            if name=='wide-near':
                require(counts.get('near/hit',0)>0 and counts.get('near/invalid',0)>0,'Missing near controls')
            captures[key] = raw,counts,queries
    require(digest==gpu.shader_digest(),'Shaders changed')
    print('Captured',digest,flush=True)
    return digest,captures


def compare(old,new):
    require(old.keys()==new.keys(),'Different draw sets')
    records = {}
    total = differences = 0
    for key,(reference,counts,queries) in old.items():
        candidate = new[key][0]
        row = dict(queries=len(queries),outcomes=counts,
                   baseline_sha256=hashlib.sha256(b''.join(reference)).hexdigest(),
                   candidate_sha256=hashlib.sha256(b''.join(candidate)).hexdigest())
        total += len(queries)
        if reference!=candidate:
            indices = [i for i in range(len(queries))
                       if any(a[i*16:i*16+16]!=b[i*16:i*16+16] for a,b in zip(reference,candidate))]
            differences += len(indices)
            i = indices[0]
            row.update(changed=len(indices),first_index=i,first_case=queries[i][0],
                       candidate_outcomes=new[key][1],channels=[])
            for slot,(a,b) in enumerate(zip(reference,candidate)):
                for j,channel in enumerate(CHANNELS[slot]):
                    k = i*16+j*4
                    if a[k:k+4]!=b[k:k+4]:
                        row['channels'].append([channel,a[k:k+4].hex(),b[k:k+4].hex()])
        records[key] = row
    return dict(queries=total,changed=differences,compared_bytes=total*48,draws=records)


def retry_only(root, previous, current):
    """Give the baseline only the interior projection retry for a fair timing control."""
    src = Path('lib/water_screen_reflection.glsl')
    code = (current/src).read_text('utf8')
    first = '#ifdef AURORA_WATER_OPTICS_ACTIVE\n                    // A very short overlap'
    hit = '                    if (all(equal(ivec2(floor(candidateScreen)), pixel))) {'
    baseline = (previous/src).read_text('utf8')
    require(code.count(first)==code.count(hit)==baseline.count(hit)==1 and first not in baseline,
            'Review retry isolation for this shader revision')
    block = code[code.index(first):code.index(hit)]
    require(block.endswith('#endif\n') and 'mix(firstT, lastT, 0.5)' in block
            and 'haveSegmentEnd' not in block, 'Unexpected retry block')
    require(root not in previous.resolve().parents and previous.resolve() not in root.parents,
            'Choose separate probe and shader locations')
    shutil.copytree(previous,root)
    (root/src).write_text(baseline.replace(hit,block+hit),encoding='utf8',newline='\n')
    return root


def retry_effect(unmodified, retried):
    """Every changed record must go from an unresolved ray to a real hit."""
    require(unmodified.keys()==retried.keys(),'Different retry draws')
    changes = Counter()
    for key,(raw,_,queries) in unmodified.items():
        after = retried[key][0]
        for i,(label,_,_) in enumerate(queries):
            end = (i+1)*16
            if all(a[end-16:end]==b[end-16:end] for a,b in zip(raw,after)):
                continue
            original = struct.unpack_from('<f',raw[0],end-16)[0]
            outcome = struct.unpack_from('<f',after[0],end-16)[0]
            require(original==0 and outcome==1, f'Unrelated retry change {key} {label} {i}')
            changes[label] += 1
    return dict(changed=sum(changes.values()),by_fixture=dict(changes))


def capture_pair(runner, tmp, trees, cases, isolate):
    previous,current = trees
    retry = original = None
    if isolate:
        held = retry_only(tmp/'control',previous,current)
        previous_hash,original = measure(runner,previous,cases)
        base,old = measure(runner,held,cases)
        retry = dict(original_sha256=previous_hash,control_sha256=base,
                     **retry_effect(original,old))
    else:
        base,old = measure(runner,previous,cases)
    candidate,new = measure(runner,current,cases)
    require(base!=candidate,'No shader change')
    return base,old,candidate,new,retry,original


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path)
    p.add_argument('--cxx',default=shutil.which('g++'))
    p.add_argument('--cpu-only',action='store_true')
    p.add_argument('--isolate-retry',action='store_true',
                   help='Measure the original tree, then add just the pixel retry to isolate cache parity')
    args = p.parse_args()
    trees = (args.baseline,args.shaders)
    require(trees[0].resolve()!=trees[1].resolve(),'Choose different shader trees')
    cases = prepare()
    if args.cpu_only:
        offline(trees,cases)
        return
    require(args.report and args.cxx,'Need --report and a C++ compiler')
    path = args.report.resolve()
    require(not path.exists() and all(t.resolve() not in path.parents for t in trees),
            'Need new report outside shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='water-cache-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            base,old,current,new,retry,_ = capture_pair(runner,Path(tmp),trees,cases,args.isolate_retry)
    stats = compare(old,new)
    report = dict(ok=not stats['changed'],scope=__doc__,baseline=base,shader_sha256=current,
                  graphics=runner.gl,channels=CHANNELS,retry=retry,**stats)
    gpu.write_text(path,json.dumps(report,allow_nan=False,indent=2)+'\n')
    print(stats['changed'],'changed of',stats['queries'],'queries')
    require(report['ok'],'Trace mismatch, see '+str(path))


if __name__=='__main__':
    main()
