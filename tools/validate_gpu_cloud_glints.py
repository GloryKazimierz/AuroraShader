"""Validate cloud attenuation of directional surface glints on an indexed 12 m grid.

The camera and the reflected eye can see different portions of the same grid.
Check a third direction, from the actual water receiver to the active light.
The water G-buffer and opaque shadow depths are controlled inputs. Clouds and
the early cover use real geometry followed by production deferred and composite1.
"""
import argparse
import json
import math
from pathlib import Path
import tempfile

import validate_gpu_cloud_cells_optics as optics
import validate_gpu_cloud_early_cover as block
import validate_cloud_cell_resolution as cell
import validate_gpu_cloud_reflection as chain
import validate_gpu_cloud_quad as quad
import validate_cloud_water_observation as o
from validate_gpu_water_transport import FORMATS

T=cell.T
require=o.gpu.require


def produce(r,alpha,mode,angle=14.,cover=False):
    c,mirror,z,crop=optics.display_cameras(1280,720,angle)
    _,_,w,h=crop
    chain.OPTIONS['WATER_REFLECTED_CLOUDS']=mode
    options=dict(chain.OPTIONS,CELESTIAL_GLOW=1, SHADOWS_ENABLED=True,WATER_CELESTIAL_GLINT=1)
    o.cloud_sheet_mesh=lambda cam,a,p,*args,**kw:cell.grid(cam,z,p.with_suffix('.quad.mesh'))
    rgb,raw,tag=chain.capture(r,c,cell.ALT,alpha,'cloud')
    if cover:
        angle=math.radians(angle)
        light=(0.,math.sin(angle),-math.cos(angle))
        seed=tuple(T.dot(light,row[:3]) for row in c.model[:3])
        at=block.contains(c,seed,w,h)
        o.cloud_sheet_mesh=lambda cam,a,p,*args,**kw:block.glass_mesh(cam,[at],p)
        glass,_,glass_tag=o.cloud_draw(r,c,128.,.65,'seed-glass',glass=True,neutral=True)
        glass_surface=o.extract(r,1)
        x,y=at
        require(glass[y][x][3]>0. and raw[y][x][2]>1.,'Missing early glass or cloud at the light seed')
        tag[y][x]=tuple(min(1.,a+b) for a,b in zip(tag[y][x],glass_tag[y][x]))
        raw[y][x]=glass_surface[y][x]
    carry,owner=chain.certify(r,c,rgb,raw,tag)
    scratch=o.extract(r,1)
    # The tested ray reads only the actual cloud observations and shadow map.
    background=chain.constant((.12,.23,.32,1.))
    depth=chain.constant((1.,0.,0.,1.))
    data,wet=o.water_scene(c,background,rgb,depth,owner,True,False)
    for y in range(h):
        for x in range(w):
            if not wet[y][x]:
                data['textures']['colortex7'][y][x]=carry[y][x]
                data['textures']['colortex5'][y][x]=scratch[y][x]
    return data,wet,c,options,alpha


def observe(r,data,options):
    # Passive MRT measurements of base radiance and direct energy before
    # attenuation. No test-controlled value feeds back into shading.
    source=o.cg.expand(o.cg.SHADERS/'composite1.fsh')
    def add(mark,code):
        nonlocal source
        require(source.count(mark)==1,'Glint observation site changed: '+mark)
        source=source.replace(mark,code+'\n'+mark)
    add('#define AURORA_WATER_GLINT_ACTIVE','vec4 beforeCloud=vec4(0.); vec4 directPart=vec4(0.);')
    # The older cloud fixtures predate the grazing-angle weight. Observe
    # the same site on both revisions and fail on an ambiguous match.
    sites = [line for line in source.splitlines()
             if line.startswith('    float exposure=') and 'nl*brdf*visible' in line]
    require(len(sites)==1,'Expected one direct water highlight')
    add(sites[0],'    beforeCloud = vec4(scene, 1.);')
    mark='    exposure*=fogTransmission(point);\n#endif'
    require(source.count(mark)==1,'Glint fog site changed')
    source=source.replace(mark,mark+'\n    directPart = vec4(exposure*light,exposure);')
    add('    vec3 color=scene+exposure*light;', '    directPart.w=directPart.w>0. ? 1.-exposure/directPart.w : 0.;')
    add('void main() {','layout(location=1) out vec4 underlying; layout(location=2) out vec4 incoming;')
    add('    // Full-resolution water optics','    underlying=beforeCloud; incoming=directPart;')
    tex=[(n,img,FORMATS[n]) for n,img in data['textures'].items()]
    u=data['uniforms']
    color=r.render('Observed glint',r.pair('composite1',options,source),o.W,o.H,tex,u,
           extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F')),capture_all=True,optional=[n for n,_,_ in tex+u])
    return color,o.extract(r,1),o.extract(r,2)


def check(r,basis,name,mode=2,angle=14.,yaw=0.,moon=-1,cover=False,shadow=1.,validate=False,tiles=None):
    orig,wet,c,options,alpha=basis
    data=dict(orig)
    tex=data['textures']=dict(orig['textures'])
    options=dict(options,WATER_REFLECTED_CLOUDS=mode)
    alt,az=map(math.radians,[angle,yaw])
    light=(math.sin(az)*math.cos(alt),math.sin(alt),-math.cos(az)*math.cos(alt))
    view=lambda l:tuple(T.dot(l,row[:3]) for row in c.model[:3])
    at=block.contains(c,view(light),o.W,o.H)
    if cover:
        x,y=at
        tex['colortex8']=[list(row) for row in tex['colortex8']]
        tex['colortex8'][y][x]=(1/255.,0.,0.,1.)
    u={n:(k,v) for n,k,v in orig['uniforms']}
    u['shadowLightPosition']=('f3',view(light))
    u['sunPosition']=('f3',view(T.scale(light,-1 if moon>=0 else 1)))
    u['moonPosition']=('f3',view(T.scale(light,1 if moon>=0 else -1)))
    u['moonPhase']=('i1',(max(0,moon),))
    for uniform,f in (('shadowProjection',.001),('shadowModelView',1.)):
        u[uniform]=('m4',tuple((1. if i==15 else f) if i%5==0 else 0. for i in range(16)))
    data['uniforms']=[(n,k,v) for n,(k,v) in u.items()]
    tex['shadowtex1']=[[(shadow,0.,0.,1.)]*8 for _ in range(8)]
    normal,base,incoming=observe(r,data,options)
    changed=wrong=distinct=usable=0
    abs_err=peak=peak_after=energy=old_energy=0.
    max_delta=lambda a,b:max(abs(p-q) for p,q in zip(a,b))
    alpha_byte=math.floor(alpha*255+.5)
    if validate:
        verification=o.render_resolve(r,data,options)
        error=max(max_delta(a,b) for row0,row1 in zip(verification,normal) for a,b in zip(row0,row1))
        require(error<2.e-5,('Readback altered result',error))
    for y in range(o.H):
        for x in range(o.W):
            new,zero,src=normal[y][x],base[y][x],incoming[y][x]
            if zero[3]<=0.:continue
            require(wet[y][x] and new[3]==tex['colortex0'][y][x][3],'Water mask or alpha changed')
            expected_opacity=alpha_byte/255 if src[3]>.001 else 0.
            require(abs(expected_opacity-src[3])<2.e-6,'Unexpected optical depth')
            expected=[zero[k]+src[k]*(1-expected_opacity) for k in range(3)]
            abs_err=max(abs_err,max_delta(expected,new))
            peak=max(peak,max(src[:3]))
            peak_after=max(peak_after,max_delta(new[:3],zero[:3]))
            old_energy+=sum(src[:3])
            energy+=sum(new[:3])-sum(zero[:3])
            if max(src[:3])<1.e-4:continue
            usable+=1
            if expected_opacity==0.:continue
            changed+=1
            ray=c.ray(x,y)
            pt=cell.at(c,ray,0)
            target=T.add(pt,T.scale(light,cell.ALT/light[1]))
            reflected=T.add(pt,T.scale((ray[0],-ray[1],ray[2]),-cell.ALT/ray[1]))
            if not cell.occupied(*cell.indices(target)):wrong+=1
            if not cell.occupied(*cell.indices(reflected)):distinct+=1
    row=dict(name=name,mode=mode,alpha=alpha,peak_before=peak,peak_after=peak_after,changed=changed,
             max_abs_err=abs_err,false_hits=wrong,mirror_gap=distinct,lit=usable,ratio=energy/max(1.e-7,old_energy))
    require(abs_err<2.e-5,(name,'Background changed or glint transmission error',abs_err))
    if name in ('shadow','new-moon'):
        require(peak==peak_after==0.,(name,'Unavailable light added glint'))
    elif name in ('late-glass','early-glass','offscreen','disabled'):
        require(usable>0 and changed==0 and abs(row['ratio']-1.)<1.e-5,(name,'Unexpected attenuation'))
    else:
        require(changed>100 and distinct>25 and row['ratio']<.99,(name,'No effective directional cloud hit'))
        if mode==2:
            require(wrong==0,(name,'Native cloud darkened a light ray through an open cell',wrong))
    if tiles is not None:
        # Retain the same reflected cloud and water. Restore only the original
        # direct glint from the pre-attenuation MRT for the left column.
        lines=[]
        for y in range(o.H):
            if not any(wet[y]):continue
            control=[]
            for x,after in enumerate(normal[y]):
                under=base[y][x]
                before=tuple(under[i]+incoming[y][x][i] for i in range(3))+(after[3],)
                control.append(before if under[3]>0. else after)
            lines.append(control+normal[y])
        tiles.append((name,lines))
    return row


def comparison(r,tiles,options,path):
    # Both halves pass through the pack's final color transform, at equal exposure.
    w,h=o.W,len(tiles[0][1])
    board=[[(12,19,28)]*(w*2+12) for _ in range((h+17)*len(tiles)+3)]
    for j,(label,lines) in enumerate(tiles):
        view=o.display(r,lines,options)
        y0=j*(h+17)
        title='SUN' if label=='opaque' else 'FULL MOON'
        o.draw_text(board,4,y0+4,title+'  CONTROL')
        o.draw_text(board,w+8,y0+4,title+'  SHADED')
        for y,row in enumerate(view):
            board[y0+14+y][4:4+w]=row[:w]
            board[y0+14+y][w+8:w+8+w]=row[w:]
    o.png(path,board)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--plate',type=Path,help='Optional matched sun and moon glint comparison')
    ap.add_argument('--wind',action='store_true',help='Resolve detailed wave highlights using the same receiver grid')
    a=ap.parse_args();out=a.report.resolve()
    plate=a.plate
    wind=a.wind
    if plate:require(not plate.exists() and plate.resolve()!=out,'Fresh comparison path required')
    tiles=[] if plate else None
    require(not out.exists(),'Fresh output needed')
    o.cg.SHADERS=o.gpu.SHADERS=a.shaders.resolve();o.cg.expand.cache_clear()
    digest=o.gpu.shader_digest()
    FORMATS['shadowtex1']='R32F'
    with tempfile.TemporaryDirectory(prefix='cloud-glint-',dir=out.parent) as tmp:
        r=quad.make_runner(Path(tmp))
        def scene(alpha,mode,cover=False):
            basis=produce(r,alpha,mode,cover=cover)
            if wind:
                basis[3].update(WATER_WAVES=1,WATER_SURFACE_DETAIL=1,WATER_WAVE_STRENGTH=.6)
            return basis
        a=scene(1.,2)
        rows=[check(r,a,'opaque',validate=True,tiles=tiles),
              check(r,a,'full-moon',moon=0,tiles=tiles),check(r,a,'quarter-moon',moon=2),
              check(r,a,'new-moon',moon=4),check(r,a,'shadow',shadow=0.),
              check(r,a,'late-glass',cover=True),check(r,a,'offscreen',yaw=7.5),
              check(r,a,'disabled',mode=0)]
        require(abs(rows[1]['peak_after']-2.*rows[2]['peak_after'])<1.e-5,'Lunar phase changed')
        for alpha in (.6,.3):
            rows.append(check(r,scene(alpha,2),'alpha'+str(alpha)))
        rows.append(check(r,scene(1.,2,cover=True),'early-glass'))
        rows.append(check(r,scene(.6,1),'screen',mode=1))
        require(o.gpu.shader_digest()==digest,'Shaders changed during run')
        if plate:comparison(r,tiles,a[3],plate)
        result=dict(shader_sha256=digest,driver=r.gl,cases=rows,scope=__doc__,
                    display=[1280,720],elevation_deg=14,minimum_glint=1.e-4)
        if wind:result.update(waves=1,detail=1,strength=.6)
        with out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
