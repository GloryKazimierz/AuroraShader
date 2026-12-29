"""Small underwater pitch sweep. Render the same illuminated bed with
world-space lane markers, using a shared shadow capture at a fixed eye."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_shore_breakup import bind
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon_capture import capture
from validate_gpu_water_horizon_shadow import make_scene, _pool
from validate_gpu_water_lake_horizon import SETTINGS, draw


def tile_floor(scene,angle):
    # Rays see one floor at y=-3 relative to the top. Place lamps and
    # seams in metres, independent of the camera orientation.
    fields = scene['textures']
    s,c = math.sin(math.radians(angle)), math.cos(math.radians(angle))
    for y,row in enumerate(scene['classes']):
        for x,kind in enumerate(row):
            if kind!='floor':
                continue
            u,v,w = scene['rays'][y][x]
            t = (.017-3.)/(v*c-w*s)
            side,forward = abs(t*u),-t*(v*s+w*c)
            rgb = (.025,.21,.42)
            if side<.27 or abs(side-2.55)<.22:
                rgb = (5.,2.5,.52)
            elif abs(side-1.25)<.13 or abs(side-4.)<.14:
                rgb = (.06,1.6,1.4)
            elif abs((forward+.8)%1.6-.8)<.10:
                rgb = (.012,.034,.073)
            color = tuple(map(gpu.half,rgb))
            fields['colortex5'][y][x] = color+(1.,)
            fields['colortex0'][y][x] = color+fields['colortex0'][y][x][3:]


def compare(runner,old,tree,path):
    roots = (old,tree)
    hashes = [bind(p) for p in roots]
    require(hashes[0]!=hashes[1],'Two revisions required')
    source,lights = make_scene(runner)
    matrices = [u for u in source['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    rows = []
    crops = []
    for angle in (19.5,19.75,20.,20.25,20.5):
        scene = _pool(-angle,.017)
        scene['uniforms'].extend(matrices)
        tile_floor(scene,angle)
        data = capture(runner,scene,SETTINGS)
        frames = []
        for i,root in enumerate(roots):
            require(bind(root)==hashes[i],'Shader change')
            hdr = draw(runner,data,lights)
            require(bench.finite_image(hdr),'Invalid reflection')
            frames.append(hdr)
            if angle in (19.5,20.,20.5):
                raw = runner.render('Display',runner.pair('final'),192,128,[('colortex0',hdr,'RGBA32F')])
                require(bench.finite_image(raw),'Invalid display')
                crops.append(bench.display_rows([row[60:132] for row in raw[38:68]]))
        changed = 0
        native = data['textures']['colortex0']
        for y,row in enumerate(frames[1]):
            for x,p in enumerate(row):
                prior = frames[0][y][x]
                require(p[3]==prior[3]==native[y][x][3],'Alpha change')
                if p!=prior:
                    require(prior==native[y][x] and scene['front'][y][x] is not None,
                            'Existing reflection or direct view changed')
                    changed += 1
        rows.append(dict(elevation=angle,changed=changed,previous=frames[0][60][96],
                         current=frames[1][60][96],native=native[60][96]))
        print(angle,changed,rows[-1]['current'],flush=True)
    require(rows[0]['changed']==0 and rows[2]['changed']>0 and
            rows[2]['previous']==rows[2]['native']!=rows[2]['current'],'Missing horizon transition')
    ink,muted,mint = (233,248,252),(166,198,213),(98,235,212)
    en,zh = 'Segoe UI','Microsoft YaHei UI'
    notes = [(24,16,16,600,mint,'A U R O R A    /    W A T E R    L A B',en),
             (430,12,24,600,ink,'Pitch sweep',en),(580,17,17,400,muted,'水下仰角对照',zh),
             (24,139,16,600,ink,'Before',en),(24,164,16,400,muted,'修复前',zh),
             (24,303,16,600,ink,'After',en),(24,328,16,400,muted,'修复后',zh),
             (24,447,15,400,mint,'GPU    /    17 mm underwater    /    Fixed light and floor    /    5x crop',en),
             (875,446,15,400,muted,'合成测试池，非游戏截图',zh)]
    for j,angle in enumerate(('19.5°','20.0°','20.5°')):
        notes.append((260+376*j,61,18,600,ink,angle,en))
    canvas = typeset(1240,486,notes,(9,24,37))
    for n,crop in enumerate(crops):
        left = 3*(102+376*(n//2))
        top = 94+166*(n%2)
        for y,row in enumerate(crop):
            line = bytes(v for p in row for _ in range(5) for v in p)
            for j in range(5):
                canvas[top+y*5+j][left:left+len(line)] = line
    bench.png(path,[[tuple(row[x:x+3]) for x in range(0,len(row),3)] for row in canvas])
    return dict(ok=True,scope=__doc__,graphics=runner.gl,shader_sha256=hashes[1],
                baseline_sha256=hashes[0],probe=[96,60],angles=rows,
                plate_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    old = args.baseline.resolve(strict=True)
    require(args.plate.resolve()!=args.report.resolve(),'Distinct outputs required')
    for path in (args.plate,args.report):
        require(not path.exists() and all(t not in path.resolve().parents for t in (old,gpu.SHADERS)),
                'Choose fresh paths outside the packs')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-pitch-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            report = compare(runner,old,gpu.SHADERS,args.plate)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
