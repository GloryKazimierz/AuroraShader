"""Read the actual glint BRDF input, light-space water capture and both FFT fields."""
import argparse
import copy
import json
import math
import struct
import tempfile
from pathlib import Path

from compile_glsl import ROOT
from nearclip_reference import World
from render_water_bench import draw_text, png, unit
from render_water_fft_gallery import native_frames
from validate_gpu import Runner, compare, require, shader_digest
from validate_gpu_water_nearclip import capture
from validate_gpu_water_transport import FORMATS, slab_scene


BLUE=(0.,.25,1.)
MISSING=(1.,0.,1.)
ORANGE=(1.,.25,0.)


def final(runner, mode, opts, width, height, textures=(), uniforms=()):
    options=dict(opts,WATER_DIAGNOSTIC=mode)
    return runner.render('production final water data',runner.pair('final',options),width,height,
                         textures,uniforms,optional=[n for n,_,_ in list(textures)+list(uniforms)])


def uniform_color(image,rgb,label):
    require(all(pixel[:3]==rgb for row in image for pixel in row),label)


def roughness(runner,panels):
    w,h=41,29
    scene=slab_scene(w,h,2.,55.)
    up=scene['up']
    eye=unit(tuple(-v for v in scene['front'][h//2][w//2]))
    cosine=sum(a*b for a,b in zip(eye,up))
    light=tuple(2*cosine*a-b for a,b in zip(up,eye))
    u={n:(n,k,v) for n,k,v in scene['uniforms']}
    u['shadowLightPosition']=('shadowLightPosition','f3',light)
    u['sunPosition']=('sunPosition','f3',light)
    textures=[(n,img,FORMATS[n]) for n,img in scene['textures'].items()]
    opts=dict(WATER_DIAGNOSTIC=5,WATER_OPTICS=0,WATER_STYLE=0,WATER_CELESTIAL_GLINT=1,
              WATER_WAVES=0,WATER_SCREEN_REFLECTIONS=0,SHADOWS_ENABLED=False,IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    def draw(options):
        result=runner.render('physical glint input',runner.pair('composite1',options),w,h,textures,list(u.values()),
                            optional=list(u)+[n for n,_,_ in textures])
        # Use each source texel directly. Display bypass should preserve the measured RGB.
        out=final(runner,5,options,w,h,[('colortex0',result,'RGBA32F')])
        require(all(a[:3]==b[:3] for ar,br in zip(out,result) for a,b in zip(ar,br)), 'Final changed roughness')
        return out
    records=[]
    for rain in (0.,.5,1.):
        u['rainStrength']=('rainStrength','f1',(rain,))
        img=draw(opts)
        truth=4*(.06+(.135-.06)*rain)
        values=[p[0] for row in img for p in row if p[0]==p[1]==p[2] and p[0]>0.]
        require(len(values)>w*h/2 and max(abs(v-truth) for v in values)<1e-6,'Rain / roughness mismatch')
        records.append(dict(rain=rain,expected_roughness=truth/4,pixels=len(values)))
        if rain==1.:panels.append(('RAIN / GLINT ROUGHNESS',img))
    u['shadowLightPosition']=('shadowLightPosition','f3',(0,0,0))
    uniform_color(draw(opts),MISSING,'Absent light produced roughness')
    uniform_color(draw(dict(opts,WATER_CELESTIAL_GLINT=0)),BLUE,'Disabled glint produced roughness')
    uniform_color(final(runner,5,dict(opts,IRIS_FEATURE_PER_BUFFER_BLENDING=False),2,2),ORANGE,'Unsupported blend not identified')
    return records


def caustic_source(runner,panels):
    world=World(bounds=(-6,6,-6,6))
    shadow,_=capture(runner,world,waves=1)
    record,depth=(item[1] for item in shadow[:2])
    size=len(record)
    opts=dict(WATER_CAUSTICS=1,WATER_OPTICS=1,WATER_STYLE=1,SHADOWS_ENABLED=True,
              IRIS_FEATURE_PER_BUFFER_BLENDING=True,SCENE_COLOR_MODE=1)
    w,h=size,size
    image=final(runner,6,opts,w,h,shadow[:2])
    counts=[0,0]
    worst=0.
    for y,row in enumerate(image):
        v=int((y+.5)*size/h)
        for x,pixel in enumerate(row):
            u=int((x+.5)*size/w)
            a,b,hi,lo=[math.floor(s*65535+.5) for s in record[v][u]]
            bits=(hi<<16)|lo
            if a and b and bits:
                z=struct.unpack('<f',struct.pack('<I',bits-1))[0]
                if abs(z-depth[v][u][0])<=1/16777215:
                    rgb=(.5+(a-32768)/65534.,1.,.5+(b-32768)/65534.)
                    worst=max(worst,max(abs(f-g) for f,g in zip(pixel[:3],rgb)));counts[0]+=1
                    continue
            require(pixel[:3]==MISSING,'Unknown shadow cell appeared valid')
            counts[1]+=1
    require(min(counts)>200 and worst<2e-6,f'Insufficient/mismatched water capture: counts={counts}, error={worst}')
    panels.append(('FOCUSING SOURCE / XZ SLOPES',image))
    bad_depth=[('shadowcolor0',record,'RGBA16'),('shadowtex0',[[(.01,0,0,1)]*size for _ in range(size)],'R32F')]
    uniform_color(final(runner,6,opts,16,16,bad_depth),MISSING,'Mismatched depth accepted')
    uniform_color(final(runner,6,dict(opts,WATER_CAUSTICS=0),4,4),BLUE,'Disabled caustic capture hidden')
    uniform_color(final(runner,6,dict(opts,IRIS_FEATURE_PER_BUFFER_BLENDING=False),4,4),ORANGE,'Unsupported caustic capture hidden')
    return dict(valid=counts[0],invalid=counts[1],max_rgb_error=worst)


def spectral(runner,cxx,panels):
    frames,times,driver=native_frames(runner,cxx)
    opts=dict(WATER_FFT=1,IRIS_FEATURE_COMPUTE_SHADERS=True,IRIS_FEATURE_CUSTOM_IMAGES=True)
    cases=[]
    for index in (1,2):
        frame=frames[index]
        stamp=[('frameTimeCounter','f1',(times[index],))]
        source=[('waterFftOutputSampler',frame['field'],'RGBA32F'),('waterFftMomentSampler',frame['moments'],'RGBA32F')]
        for mode in (7,8):
            w,h=99,77
            image=final(runner,mode,opts,w,h,source,stamp)
            expected=[]
            for y in range(h):
                row=[]
                for x in range(w):
                    texel=frame['field'][int((y+.5)*64/h)][(mode-7)*64+int((x+.5)*64/w)]
                    row.append(tuple(max(0.,min(1.,.5+v*s)) for v,s in zip(texel,(2.,4.,4.)))+(1.,))
                expected.append(row)
            error=compare(image,expected,'Independent field to display',absolute=1e-6)
            require(max(p[0] for row in image for p in row)-min(p[0] for row in image for p in row)>.01,
                    'No visible wave height')
            cases.append(dict(time=times[index],mode=mode,pixels=w*h,max_error=error['max_absolute_error']))
            if index==2:panels.append(('16 M SPECTRUM' if mode==7 else '64 M SPECTRUM',image))
        uniform_color(final(runner,7,opts,3,3,source,[('frameTimeCounter','f1',(times[index]+1,))]),MISSING,'Stale FFT accepted')
    bad=copy.deepcopy(frames[2]['field'])
    bad[32][32]=(0.,0.,0.,0.)
    source[0]=('waterFftOutputSampler',bad,'RGBA32F')
    uniform_color(final(runner,7,opts,1,1,source,stamp),MISSING,'Invalid Fourier texel accepted')
    for bad_opts,color in ((dict(opts,WATER_FFT=0),BLUE),(dict(opts,WATER_SURFACE_DETAIL=0),BLUE),
                          (dict(opts,IRIS_FEATURE_CUSTOM_IMAGES=False),ORANGE),(dict(opts,IRIS_FEATURE_COMPUTE_SHADERS=False),ORANGE)):
        uniform_color(final(runner,8,bad_opts,4,4),color,'FFT status indistinguishable')
    for mode in (5,6,7,8):
        old=dict(opts,DEBUG_VIEW=4)
        tex=[('shadowtex1',[[(.375,0.,0.,1.)]],'R32F')]
        compare(final(runner,mode,old,4,4,tex),final(runner,0,old,4,4,tex),'Legacy depth view wins')
    return dict(cases=cases,compute_driver=driver['gl'],samples=sum(c['pixels'] for c in cases))


def plate(path,panels):
    w,h=216,132
    sheet=[[(24,29,34)]*(2*w) for _ in range(2*(h+18))]
    for i,(label,image) in enumerate(panels):
        x,y=(i%2)*w,(i//2)*(h+18)
        draw_text(sheet,x+3,y+4,label)
        for dy in range(h):
            row=image[len(image)-1-int((dy+.5)*len(image)/h)]
            sheet[y+18+dy][x:x+w]=[tuple(round(255*c) for c in row[int((dx+.5)*len(row)/w)][:3]) for dx in range(w)]
    png(path,sheet)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--plate',type=Path,required=True)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    target,preview=((ROOT / p).resolve() for p in (args.report,args.plate))
    require(all(ROOT.resolve() in p.parents and not p.exists() for p in (target,preview)),'Choose new evidence paths')
    digest=shader_digest()
    panels=[]
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-material-views-') as tmp:
        runner=Runner(Path(tmp),args.cxx)
        checks=dict(roughness=roughness(runner,panels),caustic_source=caustic_source(runner,panels),
                    spectral=spectral(runner,args.cxx,panels))
        require(digest==shader_digest(),'Shaders changed during readback')
        result=dict(ok=True,shader_sha256=digest,gl=runner.gl,checks=checks,
                    scope='Native production fragment and compute stages on controlled inputs. Minecraft world rendering unobserved.')
    plate(preview,panels)
    with target.open('x',encoding='utf8') as out:json.dump(result,out,indent=2)
    print('PASS water diagnostics 5-8:',digest,flush=True)


if __name__=='__main__':main()
