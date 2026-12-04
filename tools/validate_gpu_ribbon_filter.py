"""Compare native water reflection filtering with integration over a moving angular field."""
import argparse
import copy
import json
import math
from pathlib import Path
import tempfile

from compile_glsl import ROOT
from render_water_bench import dot, draw_text, png, unit
from validate_aurora import aurora_result
from validate_gpu import Runner, require, shader_digest
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_aurora_reflection import OPTIONS, camera, replace_uniforms
from validate_gpu_water_transport import render_resolve, slab_scene, smooth

WIDTH, HEIGHT = 65, 49
CX, CY = WIDTH // 2, HEIGHT // 2
SAMPLES = [(x,y) for y in range(CY-3,CY+4) for x in range(CX-5,CX+6)]
PHASES = (0., .23, .46, .69)
SKY_TIME = 17.
LUMA = (.2126, .7152, .0722)


class AngularPatch:
    """A continuous angular map. Inverting the reflection law supplies each captured normal."""
    def __init__(self, azimuth, altitude, footprint, phase):
        a, e = map(math.radians, (azimuth, altitude))
        self.center = (math.sin(a)*math.cos(e), math.sin(e), -math.cos(a)*math.cos(e))
        self.right = (math.cos(a), 0., math.sin(a))
        self.vertical = (-math.sin(a)*math.sin(e), math.cos(e), math.cos(a)*math.sin(e))
        self.step = 2. * math.tan(math.radians(footprint)*.5)
        self.phase = phase

    def direction(self, x, y):
        u = (x-CX+self.phase)*self.step
        v = (y-CY+.41*self.phase)*self.step
        return unit(tuple(c+u*r+v*t for c,r,t in zip(self.center,self.right,self.vertical)))

    def reference(self, x, y, samples):
        total = [0., 0., 0.]
        for j in range(samples):
            for i in range(samples):
                ray = self.direction(x+(i+.5)/samples-.5, y+(j+.5)/samples-.5)
                rgb = aurora_result(ray,scene=(0.,0.,0.),seconds=SKY_TIME)
                for k in range(3):
                    total[k] += rgb[k]
        return tuple(c/(samples*samples) for c in total)


def scene_for(azimuth, patch):
    scene = slab_scene(WIDTH,HEIGHT,pitch=39.,depth=.8,source_rgb=(.024,.038,.055))
    orientation = camera(39.,-azimuth)
    up = orientation[1][:3]
    replace_uniforms(scene, {'gbufferModelViewInverse':('m4',matrix_uniform(orientation)),
                             'upPosition':('f3',up),'sunPosition':('f3',tuple(-v for v in up)),
                             'frameTimeCounter':('f1',(SKY_TIME,)), 'fogColor':('f3',(.04,.06,.09))})
    for y,row in enumerate(scene['textures']['colortex7']):
        for x,p in enumerate(row):
            sky = patch.direction(x,y)
            reflected_view = tuple(sum(orientation[r][c]*sky[r] for r in range(3)) for c in range(3))
            eye = unit(tuple(-a for a in scene['front'][y][x]))
            normal = unit(tuple(a+b for a,b in zip(eye,reflected_view)))
            row[x] = (*normal,p[3])
    return scene


def weight(scene, x, y):
    # All compared pixels see one horizontal bed, full local skylight and clear air.
    front,bed = scene['front'][y][x],scene['back'][y][x]
    eye = unit(tuple(-v for v in front))
    up = scene['up']
    n = scene['textures']['colortex7'][y][x][:3]
    confidence = smooth(.65,.90,dot(n,up))*smooth(.03,.12,dot(eye,up))
    distance = math.dist(front,bed)
    for dx,dy in ((1,0),(-1,0),(0,-1),(0,1)):
        dz = abs(scene['back'][y+dy][x+dx][2]-bed[2])
        confidence *= 1.-smooth(max(.25,.05*distance),max(.5,.15*distance),dz)
    return confidence*.35*(.02 + .98*(1.-max(0.,min(1.,dot(n,eye))))**5)


def draw(runner, scene, enabled, ribbons=1, extra=None):
    opts = dict(OPTIONS,WATER_AURORA_REFLECTION=ribbons,WATER_AURORA_FILTER=enabled)
    opts.update(extra or {})
    return render_resolve(runner,scene,opts)


def difference(a,b):
    return tuple(p-q for p,q in zip(a[:3],b[:3]))


def scale(rgb, factor):
    return tuple(c*factor for c in rgb)


def error_stats(data):
    return dict(rms=math.sqrt(sum(v*v for v in data)/len(data)),peak=max(map(abs,data)))


def case(runner, azimuth, altitude, footprint, label):
    spatial=[[],[]]
    temporal=[[],[]]
    previous=None
    point_error=grid_error=0.
    changed=compared=0
    preview=[]
    for index,phase in enumerate(PHASES):
        patch=AngularPatch(azimuth,altitude,footprint,phase)
        scene=scene_for(azimuth,patch)
        baseline=draw(runner,scene,0,0)
        point=draw(runner,scene,0)
        filtered=draw(runner,scene,1)
        values=[]
        for pindex,(x,y) in enumerate(SAMPLES):
            gain=weight(scene,x,y)
            require(gain>.001, 'Authored sample has no water response')
            require(baseline[y][x][3]==point[y][x][3]==filtered[y][x][3], 'Filter changed alpha')
            a=difference(point[y][x],baseline[y][x])
            b=difference(filtered[y][x],baseline[y][x])
            expected_point=scale(aurora_result(patch.direction(x,y),scene=(0.,0.,0.),seconds=SKY_TIME),gain)
            point_error=max(point_error,max(abs(u-v) for u,v in zip(a,expected_point)))
            reference=scale(patch.reference(x,y,16),gain)
            if pindex%13==0:
                refined=scale(patch.reference(x,y,32),gain)
                grid_error=max(grid_error,max(abs(u-v) for u,v in zip(reference,refined)))
            errs=[dot(difference(img,reference),LUMA) for img in (a,b)]
            for k in range(2):
                spatial[k].append(errs[k])
                if previous:
                    temporal[k].append(errs[k]-previous[pindex][k])
            values.append(errs)
            if index==1:preview.append((a,b,reference))
            if point[y][x]!=filtered[y][x]:changed+=1
            compared+=1
        previous=values
    require(point_error < 3e-5, f'{label}: independent point-radiance check failed {point_error}')
    require(grid_error < 3e-5, f'{label}: dense midpoint reference has not converged: {grid_error}')
    record=dict(scene=label,footprint_center_degrees=footprint,azimuth=azimuth,altitude=altitude,
                frames=len(PHASES),pixels=compared,changed_pixels=changed,
                center_oracle_max_rgb_error=point_error,midpoint16_to_32_max_rgb_error=grid_error,
                point_spatial=error_stats(spatial[0]),filtered_spatial=error_stats(spatial[1]),
                point_temporal=error_stats(temporal[0]),filtered_temporal=error_stats(temporal[1]))
    print(label,record,flush=True)
    if footprint<.5:
        require(changed==0, 'Narrow footprint did not preserve exact point route')
    else:
        for metric in ('spatial','temporal'):
            require(record['point_'+metric]['rms']>2e-5, 'Weak reference '+label+' '+metric)
            require(record['filtered_'+metric]['rms']<.7*record['point_'+metric]['rms'],
                    'Filtering failed to improve '+label+' '+metric)
    return record,preview


def rejection_tests(runner):
    patch=AngularPatch(55.,12.,3.,.23)
    source=scene_for(55.,patch)
    normal=draw(runner,source,0)
    aa=draw(runner,source,1)
    # A responsive pixel is necessary to distinguish a true guard from identical colors.
    x,y=max(SAMPLES,key=lambda xy:max(map(abs,difference(normal[xy[1]][xy[0]],aa[xy[1]][xy[0]]))))
    delta=max(map(abs,difference(normal[y][x],aa[y][x])))
    require(delta>5e-5,'No responsive control pixel')
    checked=[]
    for label,name,target,value in (
        ('dry neighbor','colortex8',(x+1,y),(0.,0.,0.,0.)),
        ('layered neighbor','colortex8',(x,y+1),(2/255,0.,1.,0.)),
        ('exit neighbor','colortex8',(x-1,y),(1/255,0.,1.,1.)),
        ('different local skylight','colortex8',(x-1,y),(1/255,0.,.5,0.)),
        ('different sheet at matched depth','paired sheet',(x+1,y),None),
        ('unmatched front depth','depthtex0',(x,y-1),(.1,0.,0.,1.)),
        ('invalid adjacent normal','colortex7',(x+1,y),(float('nan'),0.,0.,.5)),
        ('one-sided normal discontinuity','colortex7',(x+1,y),None),
        ('center not water','colortex8',(x,y),(0.,0.,0.,0.)),
    ):
        scene=copy.deepcopy(source)
        xx,yy=target
        if name=='paired sheet':
            name='colortex7'
            normal=scene['textures'][name][yy][xx][:3]
            value=(*normal,.8)
            scene['textures']['depthtex0'][yy][xx]=(.8,0.,0.,1.)
        elif value is None:
            p=scene['textures']['colortex7'][yy][xx]
            value=(1.,0.,0.,p[3])
        scene['textures'][name][yy][xx]=value
        off,on=(draw(runner,scene,i)[y][x] for i in (0,1))
        require(off==on,f'{label}: filter crossed a discontinuity at {(x,y)}: {off} {on}')
        checked.append(label)
    for label,opts in (('ribbons disabled',dict(AURORA_ENABLED=0)),('night intensity zero',dict(AURORA_INTENSITY=0.))):
        a,b=(draw(runner,source,i,extra=opts) for i in (0,1))
        require(a==b,label+' changed RGBA')
        checked.append(label)
    wide=AngularPatch(0.,35.,12.,.23)
    wide_scene=scene_for(0.,wide)
    a,b=(draw(runner,wide_scene,i) for i in (0,1))
    point=aurora_result(wide.direction(CX,CY),scene=(0.,0.,0.),seconds=SKY_TIME)
    dense=wide.reference(CX,CY,32)
    wide_error=weight(wide_scene,CX,CY)*abs(dot(difference(point,dense),LUMA))
    require(wide_error>1e-4 and a[CY][CX]==b[CY][CX],'Unsupported wide footprint lost its point fallback')
    checked.append('twelve-degree footprint')
    return dict(pixel=[x,y],undamaged_max_change=delta,wide_point_error=wide_error,exact_controls=checked)


def plate(path, rows):
    # Enlarged data pixels, a common exposure, and a signed-error-free luminance map.
    cell=9
    source_w,source_h=11,7
    panel_w=source_w*cell
    sheet=[[(15,21,29)]*(panel_w*5) for _ in range(22)]
    draw_text(sheet,3,6,'NATIVE WATER RIBBON TEST / SAME GAIN X12')
    for label,samples in rows:
        head=[[(15,21,29)]*(panel_w*5) for _ in range(29)]
        draw_text(head,3,3,label)
        for i,title in enumerate(('POINT','FILTER','DENSE REFERENCE','POINT ERROR X80','FILTER ERR X80')):
            draw_text(head,i*panel_w+2,16,title)
        sheet+=head
        for y in reversed(range(source_h)):
            line=[]
            for mode in range(5):
                for x in range(source_w):
                    a,b,ref=samples[y*source_w+x]
                    if mode>=3:
                        error=abs(dot(difference((a,b)[mode-3],ref),LUMA))
                        rgb=(min(1.,80*error),)*3
                    else:
                        rgb=scale((a,b,ref)[mode],12.)
                    display=tuple(round(255*(1.055*min(1.,v)**(1/2.4)-.055 if v>.0031308 else max(0.,v)*12.92)) for v in rgb)
                    line.extend([display]*cell)
            sheet.extend([line]*cell)
    png(path,sheet)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    report_path,plate_path=((ROOT/p).resolve() for p in (args.report,args.plate))
    require(all(ROOT in p.parents and not p.exists() for p in (report_path,plate_path)),'Use fresh output paths')
    before=shader_digest()
    data=[];previews=[]
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='water-angular-aa-') as tmp:
        runner=Runner(Path(tmp),args.cxx)
        for az,el,size,label in [(0.,35.,3.,'NORTH'),(55.,12.,3.,'LOW NORTHEAST'),(0.,35.,.25,'NARROW')]:
            result,view=case(runner,az,el,size,label)
            data.append(result)
            if size>.5:previews.append((label,view))
        guards=rejection_tests(runner)
        require(before==shader_digest(),'Shader changed during validation')
        plate(plate_path,previews)
    report=dict(ok=True,shader_sha256=before,gl=runner.gl,measurements=data,rejection=guards,
                subpixel_phases=PHASES,reference='Independent CPU sky function integrated on a 16x16 midpoint grid, '
                'spot checked at 32x32. Continuous field of prescribed reflected directions and corresponding '
                'captured water normals. Physical water weights at each pixel center. Luminance errors measured '
                'in linear water RGB; temporal errors use consecutive differences. Fixed camera, animated phase, '
                'no Minecraft FPS or visual-flicker claim.')
    with report_path.open('x',encoding='utf8') as output:json.dump(report,output,indent=2,allow_nan=False)
    print('PASS native water ribbon filter',before,flush=True)


if __name__=='__main__':
    main()
