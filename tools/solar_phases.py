"""Paired 35 degree highlights at nonconsecutive phases of a 200 second loop.

One fixed camera, synthetic water plane, native capture, resolve and final.
Sample display red in the central 64 x 120. No temporal derivatives or FPS.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
from statistics import mean, median
from tempfile import TemporaryDirectory

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import solar_motion as motion
import validate_gpu as gpu
from validate_gpu import require
from validate_iris_water_patch import archived_tree


REVISIONS = dict(baseline='d5bf78ee1653f9e04addf5d6d65f54f89b8fe6e8',
                 candidate='1f8360efe8db9a4e4173e18580434fe01e9fbabe')
PITCH = 35
MODES = (10,-13,7,24,-31,43,67,-73,89,97)
KEYS = ('mean_red','clipped','crest')


def sample(img):
    # Integer sums retain exact half-code detail in the original metric.
    red = [p[0] for row in img[12:-12] for p in row[16:-16]]
    n = len(red)
    require(n==64*120 and max(red)>160,'Missing glint or unexpected crop')
    twice = sum(abs(2*img[y][x][0]-img[y-4][x][0]-img[y+4][x][0])
                for y in range(12,motion.H-12) for x in range(16,motion.W-16))
    return dict(mean_red=sum(red)/n,clipped=red.count(255)/n,crest=twice/(2*n),
                red_sum=sum(red),red_255_count=red.count(255),twice_crest_sum=twice,
                rgb_sha256=sha256(bytes(c for row in img for p in row for c in p)).hexdigest())


def summary(values):
    return dict(mean=mean(values),median=median(values),minimum=min(values),maximum=max(values))


def compare(runner,trees,dest,count=17):
    frames = {label:[] for label in trees}
    require(all(math.gcd(k,count)==1 for k in MODES),'A mode repeats before the end of the sweep')
    current = gpu.SHADERS
    vertex = motion.crops.plane_vertex(runner)
    hashes,programs,rows = {},{},[]
    try:
        for label,tree in trees.items():
            hashes[label] = bind(tree)
            programs[label] = motion.programs(runner,vertex,1)
        for i in range(count):
            t = (motion.TIMES[0]+200.*i/count)%200.
            row = dict(index=i,phase_s=t,uniform_s=motion.bench.f32(t))
            for label,pairs in programs.items():
                image = motion.draw(runner,pairs,PITCH,t)
                frames[label].append(image)
                row[label] = sample(image)
            row['delta'] = {k:row['candidate'][k]-row['baseline'][k] for k in KEYS}
            rows.append(row)
            print(i,round(t,4),*[round(row[label]['mean_red'],3) for label in programs],flush=True)
        for label,tree in trees.items():
            require(bind(tree)==hashes[label],'Shader inputs changed')
    finally:
        bind(current)
    strips = {}
    for label,images in frames.items():
        p = dest/f'phase-{label}-{PITCH}-{count}.png'
        motion.bench.png(p,[sum((img[y] for img in images),[]) for y in range(motion.H)])
        strips[p.name] = sha256(p.read_bytes()).hexdigest()
    overall = {label:{k:summary([r[label][k] for r in rows]) for k in KEYS}
               for label in ('baseline','candidate','delta')}
    signs = {k:dict(lower=sum(r['delta'][k]<0 for r in rows),
                    equal=sum(r['delta'][k]==0 for r in rows),
                    higher=sum(r['delta'][k]>0 for r in rows)) for k in KEYS}
    return dict(scope=__doc__,gl=runner.gl,strips=strips,pitch_and_light_deg=PITCH,cycle_s=200.,samples=count,
                shader_sha256=hashes,size=[motion.W,motion.H],eye_m=motion.EYE,fov_y=motion.FOV,
                display_region_xywh=[16,12,64,120],mode_turns=MODES,
                metric='Display red in codes. Clipped is the fraction at 255. Crest is mean absolute residual against the average four rows above and below.',
                delta='candidate minus baseline',overall=overall,signs=signs,rows=rows)


def water_trees(work):
    trees = {}
    for label,revision in REVISIONS.items():
        folder = work/label
        folder.mkdir()
        commit,base = archived_tree(folder,revision)
        require(commit==revision,'Revision mismatch')
        trees[label] = base/'shaders'
    return trees


def sweep(work,sequence,cxx,count=17):
    trees = water_trees(work)
    with sequence(work,cxx) as runner:
        result = compare(runner,trees,work.parent,count)
    result.update(revisions=REVISIONS,ok=True)
    return result


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--samples',type=int,choices=(17,19,23),default=17)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    target = args.report.resolve()
    require(not target.exists() and gpu.SHADERS not in target.parents,'Choose a fresh report outside shaders')
    for label in REVISIONS:
        path = target.parent/f'phase-{label}-{PITCH}-{args.samples}.png'
        require(not path.exists() and target!=path,'Choose a fresh directory for the PNG strips')
    with TemporaryDirectory(dir=target.parent,prefix='sun-phases-') as tmp:
        result = sweep(Path(tmp),sequence,args.cxx,args.samples)
    with target.open('x',encoding='utf8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
