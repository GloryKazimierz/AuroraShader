"""Two synthetic pool crops rendered through composite1 and final on both trees."""
import argparse
from hashlib import sha256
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
from validate_gpu_water_terrace import _stairs
from validate_gpu_water_transport import render_resolve
from validate_gpu_water_underwater import finite_pool_scene


def skylight():
    # A backlit opaque rosette on the ceiling, seen through a finite pool.
    scene = finite_pool_scene(pitch=-90.)
    textures = scene['textures']
    for j, row in enumerate(textures['colortex5']):
        for i in range(len(row)):
            x, y = i-47.5, j-31.5
            r, a = math.hypot(x,y), math.atan2(y,x)
            vane = math.cos(8.*a)
            glass = ((.03,.39,.64) if vane < 0. else (.018,.112,.33))
            if r < 4. or r < 10.*max(vane,0.)**1.8:
                color = (3.5,1.39,.38)
            elif min(abs(r-4.6),abs(r-12.),abs(r-18.)) < .4:
                color = (1.22,.51,.145)
            elif vane < -.91 or r > 20.:
                color = (.009,.027,.064)
            else:
                color = tuple(t*(.65+.35*math.sin(3.*r+vane)) for t in glass)
            row[i] = color+(1.,)
    return scene, dict(WATER_UNDERWATER=1,WATER_SCREEN_REFLECTIONS=1,
                       WATER_REFLECTION_STRENGTH=0.,WATER_REFLECTION_STEPS=128,
                       WATER_TRACE_TILES=0,WATER_FOAM=0,WATER_REFRACTION=0)


def steps():
    scene, planes = _stairs(80.,(1.,2.))
    inputs = scene['textures']
    for j, row in enumerate(inputs['colortex5']):
        for i in range(len(row)):
            plane = planes[int(i>=24)]
            point = plane['back'][j][i]
            x, z = point[0], bench.dot(point, plane['model'][2])
            a, b = math.floor(x*1.5+.5), math.floor(z*1.5+.5)
            grout = min((x*1.5+.5)%1.,(z*1.5+.5)%1.) < .08
            tone = .72+.25*math.cos(a*43.+b*11.)
            rgb = (.045,.44,.44) if (a+b)%2 else (.026,.25,.35)
            if (a-b)%5==0:
                rgb = (1.21,.52,.13)
            color = tuple(k*tone*(.19 if grout else 1.) for k in rgb)
            row[i] = color+(1.,)
            # Fixed native blend, independent of which shader is being tested.
            inputs['colortex0'][j][i] = tuple(.23*k+t for k,t in zip(color,(.014,.049,.135)))+(1.,)
    return scene, dict(WATER_SCREEN_REFLECTIONS=0,WATER_REFLECTION_STRENGTH=0.,
                       WATER_FOAM=0,WATER_REFRACTION=0)


def view(runner, scene, options):
    w,h = scene['width'],scene['height']
    hdr = render_resolve(runner, scene, options)
    raw = runner.render('Display',runner.pair('final'),w,h,[('colortex0',hdr,'RGBA32F')])
    require(bench.finite_image(raw) and bench.finite_image(hdr),'Nonfinite pool')
    return bench.display_rows([row[w//2-20:w//2+20] for row in raw[h//2-10:h//2+10]])


def plate(runner, old, tree, path):
    ink, mint, muted = (228,244,251), (86,228,202), (158,191,204)
    latin, zh = 'Segoe UI','Microsoft YaHei UI'
    text = [(24,15,16,600,mint,'A U R O R A    /    W A T E R    L A B',latin),
            (24,45,24,600,ink,'Before',latin), (111,49,17,400,muted,'修复前',zh),
            (448,45,24,600,ink,'After',latin), (525,49,17,400,muted,'修复后',zh),
            (24,293,17,600,ink,'01    Looking up through the pool',latin),
            (448,294,16,400,muted,'水下仰视 · 中央的金色天窗恢复连续',zh),
            (24,555,17,600,ink,'02    Looking down at a 1 m step',latin),
            (448,555,16,400,muted,'水上俯视 · 池底有落差，水面仍然连续',zh),
            (24,606,15,400,mint,'OpenGL    /    10× crop    /    Identical inputs',latin),
            (448,605,15,400,muted,'合成测试场景，非 Minecraft 游戏截图',zh)]
    canvas = typeset(872,650,text,(9,24,37))
    changes = {}
    for top, make in ((82,skylight),(344,steps)):
        scene,options = make()
        frames = []
        for col, shaders in enumerate((old,tree)):
            bind(shaders)
            frame = view(runner,scene,options)
            frames.append(frame)
            for j,row in enumerate(frame):
                stripe = bytes(v for p in row for _ in range(10) for v in p)
                left = (24+col*424)*3
                for k in range(10):
                    canvas[top+j*10+k][left:left+len(stripe)] = stripe
        locations = [(x,y) for y in range(20) for x in range(40) if frames[0][y][x]!=frames[1][y][x]]
        require(len(locations)>0,'Inactive '+make.__name__)
        if make == steps:
            require({x for x,y in locations}=={19,20},'Changed pixels outside the step')
        changes[make.__name__] = len(locations)
    bench.png(path,[[tuple(row[x:x+3]) for x in range(0,len(row),3)] for row in canvas])
    return changes


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    tree = gpu.SHADERS
    digest = gpu.shader_digest()
    require(not args.report.exists() and not args.plate.exists(),'Use fresh outputs')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-pool-crops-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            old = bind(args.baseline)
            require(old!=digest,'Two different revisions required')
            changes = plate(runner,args.baseline,tree,args.plate)
    require(digest==gpu.shader_digest(),'Shader tree changed')
    data = dict(ok=True, scope=__doc__, shader_sha256=digest, baseline_sha256=old,
                graphics=runner.gl, changed_display_pixels=changes, crop=[40,20],
                png_sha256=sha256(args.plate.read_bytes()).hexdigest())
    args.report.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf8')


if __name__ == '__main__':
    main()
