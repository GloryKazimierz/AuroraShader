"""Test cache parity at unpaired blockers and paired slab limits.

Each row owns one obstacle. The analytic ray reaches one cell edge at a
known positive depth and crosses the other at a second known depth.
Sweep the actual R32F depth record by adjacent binary32 values around the
analytic threshold. Only bracketing samples have prescribed classifications.
At representational ties, compare the complete trace against the old shader.
No game or Iris runtime. --cpu-only uses no compiler and no graphics context.
"""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
import shutil
import struct
import tempfile

import validate_gpu_water_trace_cache as cache
from validate_gpu import require
from validate_water_screen_reflection import project, reconstruct, trace_scene
from validate_water_waves import f32

SIZE = 512
OFFSETS = (-128,-32,-8,-4,-2,-1,0,1,2,4,8,32,128)
KINDS = ('unpaired','front','back')
# Test the two plateaus, the linear region and both knees of clamp(dz,.15,.5).
SPANS = (('floor',6.625,.075),('linear',13.,.25),('cap',27.,.65),
         ('lower',8.,.15),('upper',22.,.5))
STORAGE = ('RGBA16F','R32F','R32F')
PROJECTION = tuple(tuple(map(f32,row)) for row in cache.perspective(90.,1.))
INVERSE = tuple(tuple(map(f32,row)) for row in cache.inverse(PROJECTION))
PERTURB = (-1,0,1)


def adjacent(x,steps):
    """Binary32 neighbors of positive, finite values only."""
    bits = struct.unpack('<I',struct.pack('<f',x))[0]
    require(0 < bits+steps < 0x7f800000, 'Invalid depth')
    return struct.unpack('<f',struct.pack('<I',bits+steps))[0]


def point(x,y,meters):
    return ((x*2./SIZE-1.)*meters/PROJECTION[0][0],
            (y*2./SIZE-1.)*meters/PROJECTION[1][1],-meters)


def scene(name,spans):
    rows = list(product(spans,(-1,1),(-1,1),KINDS,OFFSETS))
    require(len(rows)<SIZE,'Too many obstacle rows')
    image,pairs,raw = [cache.limits.grid(SIZE,item)
                       for item in (cache.limits.EMPTY,cache.limits.CLEAR,cache.limits.CLEAR)]
    queries,meta = [],[]
    for row,((label,entry,delta),dx,dz,kind,n) in enumerate(rows,(SIZE-len(rows))//2):
        # 1/depth varies linearly in screen space. Put 16 complete cells
        # between the source pixel and the potentially blocking interval.
        exit_depth = entry + dz*delta
        start_depth = 1./(1./entry-16.5*(1./exit_depth-1./entry))
        edge = 256+dx*17
        x,y = edge-(dx<0),row+.5
        a = point(edge-dx*16.5,y,start_depth)
        b = point(edge,y,entry)
        direction = tuple(f32(t-s) for s,t in zip(a,b))
        slab = min(.5,max(.15,abs(exit_depth-entry)))
        limit = min(entry,exit_depth)-slab if kind=='back' else max(entry,exit_depth)
        center = f32(project((0.,0.,-limit),PROJECTION)[1])
        record = (adjacent(center,n),0.,0.,1.)
        require(.5 < record[0] < 1.,'Bad depth range')
        raw[row][x] = record
        if kind!='unpaired':
            image[row][x] = cache.limits.BRIGHT
            pairs[row][x] = record

        # Perturb the origin independently while retaining the same direction.
        for shift in PERTURB:
            origin = (f32(a[0]),f32(a[1]),-adjacent(start_depth,shift))
            queries.append((kind,origin,direction))
            meta.append(dict(span=label,dx=dx,dz=dz,kind=kind,depth_ulp=n,origin_ulp=shift,
                             pixel=(x,row),limit=limit,raw=record[0]))
    tx = list(zip(('colortex5','colortex6','depthtex1'),(image,pairs,raw),STORAGE))
    require(0<len(queries)<=2048 and len(meta)==len(queries),'Query shape')
    return (name,tx,cache.matrices(PROJECTION),queries,cache.BUDGETS),meta


def expected(item):
    """Only control the tails. Near ties are deliberately driver-dependent."""
    n = item['depth_ulp']
    if abs(n)<32:
        return None
    if item['kind']=='unpaired':
        return 2 if n<0 else 0
    return int(n>0 if item['kind']=='back' else n<0)


def geometric_controls(case,info):
    # Check the uploaded ray geometry independently in double precision.
    # Solve x(t) / -z(t) at both boundaries directly. The older CPU DDA
    # is used only for paired controls, well inside either trace budget.
    name,tx,_,queries,_ = case
    paired,opaque = [[[p[0] for p in row] for row in image] for _,image,_ in tx[1:]]
    checked = Counter()
    for (_,origin,direction),item in zip(queries,info):
        status = expected(item)
        if status is None:
            continue
        x,y = item['pixel']
        depths = []
        for boundary in (x,x+1):
            u = (boundary*2./SIZE-1.)/PROJECTION[0][0]
            t = -(origin[0]+u*origin[2])/(direction[0]+u*direction[2])
            p = tuple(a+t*b for a,b in zip(origin,direction))
            require(t>0. and abs(project(p,PROJECTION)[0][1]*SIZE-y-.5)<.001,'Row drift')
            depths.append(-p[2])
        nearest = -reconstruct(((x+.5)/SIZE,(y+.5)/SIZE),item['raw'],INVERSE)[2]
        thick = min(.5,max(.15,max(depths)-min(depths)))
        if item['kind']=='unpaired':
            require((max(depths)>=nearest)==(status==2),'CPU blocker control')
        else:
            require((max(depths)>=nearest and min(depths)<=nearest+thick)==(status==1),
                    'CPU slab control')
            result = trace_scene(origin,direction,PROJECTION,INVERSE,tx[0][1],paired,opaque,steps=64)
            require(result['valid']==bool(status) and (not status or result['pixel']==(x,y)),
                    'CPU paired control '+str(item))
        checked[item['kind']+'/'+cache.CODES[status]] += 1
    require(len(checked)==6,'Missing positive or negative control')
    return dict(checked)


def missed_controls(captures,metadata):
    """Record only errors at analytically classified brackets, never at ties."""
    misses = []
    for key,(raw,_,_) in captures.items():
        info = metadata[key.split('-')[0]]
        for i,(item,state) in enumerate(zip(info,struct.iter_unpack('<4f',raw[0]))):
            status = expected(item)
            if status is not None and state[0]!=status:
                misses.append(dict(draw=key,index=i,sample=item,
                                   expected=cache.CODES[status],observed=cache.CODES[int(state[0])]))
    return misses


def inspect(captures,metadata):
    controls = {}
    for key,(raw,_,queries) in captures.items():
        info = metadata[key.split('-')[0]]
        states = struct.iter_unpack('<4f',raw[0])
        values = struct.iter_unpack('<4f',raw[1])
        checked = Counter()
        tight = Counter()
        for item,state,data in zip(info,states,values):
            kind,code = item['kind'],state[0]
            require(code in ((0,2) if kind=='unpaired' else (0,1)),
                    key+' unexpected classification '+str((item,state)))
            if code==1:
                require(state[1:3]==item['pixel'] and data[:3]==cache.limits.BRIGHT[:3],
                        'Wrong hit at '+str(item))
            status = expected(item)
            if status is not None:
                require(code==status,key+' lost control '+str((item,state)))
                checked[kind+'/'+cache.CODES[status]] += 1
            elif abs(item['depth_ulp'])<=1:
                tight[kind+'/'+cache.CODES[int(code)]] += 1
        require(len(checked)==6 and len(info)==len(queries),'Incomplete controls')
        controls[key] = dict(brackets=dict(checked),within_one_ulp=dict(tight))
    return controls


def main(sequence=cache.Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--shaders',type=Path,default=cache.gpu.SHADERS)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--cpu-only',action='store_true')
    parser.add_argument('--isolate-retry',action='store_true',
                   help='Measure the original tree, then add just the pixel retry to isolate cache parity')
    args = parser.parse_args()
    cases,metadata,cpu = [],{},{}
    for name,spans in (('bands',SPANS[:3]),('knees',SPANS[3:])):
        case,info = scene(name,spans)
        cases.append(case)
        metadata[name] = info
        cpu[name] = geometric_controls(case,info)
        print(name,len(info),cpu[name],flush=True)
    if args.cpu_only:
        return
    require(args.cxx and args.baseline and args.report,'Supply compiler, baseline and report')
    path = args.report.resolve()
    trees = (args.baseline,args.shaders)
    require(not path.exists() and all(t.resolve() not in path.parents for t in trees),
            'Use a new report outside both shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='water-edges-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            base,old,current,new,retry,original = cache.capture_pair(
                runner,Path(tmp),trees,cases,args.isolate_retry)
    if retry is not None:
        retry['original_control_misses'] = missed_controls(original,metadata)
        require(set(retry['by_fixture']) <= {'front','back'}, 'Changed unpaired blocker')
    prior = inspect(old,metadata)
    revised = inspect(new,metadata)
    stats = cache.compare(old,new)
    for key,row in stats['draws'].items():
        if row.get('changed'):
            row['first_sample'] = metadata[key.split('-')[0]][row['first_index']]
    report = dict(ok=not stats['changed'],scope=__doc__,baseline=base,shader_sha256=current,
                  graphics=runner.gl,channels=cache.CHANNELS,retry=retry,offsets=OFFSETS,origin_offsets=PERTURB,
                  spans=SPANS,controls=cpu,reference=prior,candidate=revised,**stats)
    cache.gpu.write_text(path,json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(stats['changed'],'changed of',stats['queries'],'queries')
    require(report['ok'],'Trace mismatch, see '+str(path))


if __name__=='__main__':
    main()
