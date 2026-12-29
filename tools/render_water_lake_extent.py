"""Paired GPU sweep with an animated horizontal sheet and fixed pool lamps.

Synthetic 192 x 128 camera, moving analytical normals, production composite1
and final. Shared shadow and water capture. No FFT, fluid simulation or TAA.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_lake_horizon import tile_floor
from render_water_shore_breakup import bind
from render_water_shore_motion import FPS, write_apng, verify_apng
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon_capture import capture
from validate_gpu_water_horizon_shadow import _pool, make_scene
from validate_gpu_water_lake_horizon import draw, SETTINGS


WIDTH, HEIGHT = 976, 492
WAVE = dict(SETTINGS, WATER_REFLECTION_STEPS=64, WATER_WAVES=1,
            WATER_SURFACE_DETAIL=1, WATER_WAVE_STRENGTH=.6, WATER_WAVE_SPEED=1)


def view(runner,src,angle,t):
    scene = _pool(-angle,.017)
    scene['uniforms'].extend(u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow'))
    tile_floor(scene,angle)
    return capture(runner,scene,WAVE,wave_time=t)


def counts(scene,a,b):
    added = removed = 0
    for y,row in enumerate(scene['textures']['colortex0']):
        for x,native in enumerate(row):
            prior,now = a[y][x],b[y][x]
            require(prior[3]==now[3]==native[3],'Alpha changed')
            if prior==now:
                continue
            tag = scene['textures']['colortex8'][y][x]
            require(round(255*tag[0])==round(255*tag[3])==1 and
                    native in (prior,now),'Changed non-exit or re-lit an existing hit')
            added += prior==native
            removed += now==native
    return dict(added=added,removed=removed)


def canvas(index,angle,images):
    ink,mute,mint = (232,245,253),(164,195,209),(89,232,208)
    en,zh = 'Segoe UI','Microsoft YaHei UI'
    notes = [(24,14,16,600,mint,'A U R O R A    /    W A T E R    L A B',en),
             (375,10,23,600,ink,'Moving reflections',en),(606,14,17,400,mute,'波纹中的水底灯带',zh),
             (868,11,20,600,mint,f'{angle:.2f}°',en),
             (18,125,16,600,ink,'Before',en),(18,149,15,400,mute,'修复前',zh),
             (18,323,16,600,ink,'After',en),(18,347,15,400,mute,'修复后',zh),
             (24,453,15,400,mute,'GPU    /    17 mm underwater    /    64 steps    /    5x crop    /    Forward and reverse',en),
             (745,451,15,400,mute,'合成测试池，非游戏截图',zh)]
    bg = typeset(WIDTH,HEIGHT,notes,(9,24,37))
    for i,image in enumerate(images):
        start = 60+i*198
        for y,row in enumerate(image):
            line = bytes(c for p in row for _ in range(5) for c in p)
            for k in range(5):
                bg[start+5*y+k][270:270+len(line)] = line
    for y in range(434,437):
        bg[y][270:270+860*3] = bytes(mint)*(860*index//FPS)+bytes((36,66,84))*(860-860*index//FPS)
    return b''.join(b'\0'+bytes(row) for row in bg)


def run(runner,old,tree,path):
    roots = (old,tree)
    hashes = [bind(p) for p in roots]
    require(hashes[0]!=hashes[1] and FPS==12,'Expected two pack revisions and 12 Hz')
    src,light = make_scene(runner)
    frames,observations = [],[]
    for i in range(FPS+1):
        t,angle = 16.5+i/FPS,19.5+i/FPS
        data = view(runner,src,angle,t)
        colors,crops = [],[]
        for root,digest in zip(roots,hashes):
            require(bind(root)==digest,'Source changed')
            hdr = draw(runner,data,light,WAVE)
            raw = runner.render('Lamp display',runner.pair('final'),192,128,[('colortex0',hdr,'RGBA32F')])
            require(bench.finite_image(raw) and bench.finite_image(hdr),'Nonfinite reflection')
            colors.append(hdr)
            crops.append(bench.display_rows([row[10:182] for row in raw[37:71]]))
        info = counts(data,*colors)
        info.update(elevation=angle,seconds=t,normal=data['textures']['colortex7'][56][127][:3],
                    previous=colors[0][60][96],current=colors[1][60][96],
                    native=data['textures']['colortex0'][60][96])
        observations.append(info)
        frames.append(canvas(i,angle,crops))
        print(i,angle,info['added'],info['removed'],info['current'],flush=True)
    require(len({tuple(r['normal']) for r in observations})==len(frames),'Frozen normals')
    require(observations[6]['added']>0 and observations[0]['removed']>0,'Inactive comparison')
    # Play back the same GPU frames in reverse to return to the starting
    # view. No temporal or image interpolation is involved.
    loop = frames+frames[-2:0:-1]
    write_apng(path,loop,WIDTH,HEIGHT)
    verify_apng(path,loop,WIDTH,HEIGHT)
    return dict(ok=True,scope=__doc__,settings=WAVE,baseline_sha256=hashes[0],
                shader_sha256=hashes[1],graphics=runner.gl,probe=[96,60],normal_probe=[127,56],
                frames=observations,display_frames=len(loop),fps=FPS,plate_sha256=sha256(path.read_bytes()).hexdigest())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path)
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--plate',required=True,type=Path)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    old = args.baseline.resolve(strict=True)
    require(args.report.resolve()!=args.plate.resolve(),'Two outputs required')
    for dest in (args.report,args.plate):
        require(not dest.exists() and all(t not in dest.resolve().parents for t in (old,gpu.SHADERS)),
                'Choose fresh files outside the shader trees')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-sweep-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            report = run(runner,old,gpu.SHADERS,args.plate)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
