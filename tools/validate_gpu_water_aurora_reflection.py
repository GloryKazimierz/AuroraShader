"""Compare production sky and water ribbons at mirror angles on a native GPU."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from compile_glsl import ROOT
from render_water_bench import display_rows, draw_text, png, unit
from validate_gpu import Runner, require, shader_digest
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_reflection_stability import roof_scene
from validate_gpu_water_transport import render_resolve, slab_scene, smooth

# Isolate the reflected angular signal. The bed, sky, spectral material inputs and
# post-processing have independent validation; this test uses a flat interface.
OPTIONS = dict(SKY_STYLE=1, SKY_BLEND=1.0, AURORA_ENABLED=1, WATER_REFLECTION_STRENGTH=.35,
               WATER_SCREEN_REFLECTIONS=0, WATER_TRACE_TILES=0, WATER_WAVES=0, WATER_FOAM=0,
               WATER_CELESTIAL_GLINT=0, WATER_BIOLUMINESCENCE=0, CELESTIAL_GLOW=0,
               SCENE_COLOR_MODE=1, FOG_ENABLED=0, BLOOM_ENABLED=0)
W, H, PITCH = 176, 104, 39.


def camera(pitch, yaw):
    """Rigid view-to-world orientation. Azimuth zero points along world north."""
    c, s = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    a, b = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return ((a, -b*s, b*c, 0.), (0., c, s, 0.), (-b, -a*s, a*c, 0.), (0., 0., 0., 1.))


def replace_uniforms(scene, updates):
    old = {n:(k,v) for n,k,v in scene['uniforms']}
    old.update(updates)
    scene['uniforms'] = [(n,k,v) for n,(k,v) in old.items()]


def planes(yaw, night, weather, blindness, seconds):
    scene = slab_scene(W,H,depth=1.25,pitch=PITCH,source_rgb=(.030,.044,.058),share=.25)
    # A dry strip, open water and partial/fully blocked local skylight share one draw.
    for row in scene['textures']['colortex8']:
        for x, owner in enumerate(row):
            if x < W//12:
                row[x] = (0.,0.,0.,0.)
            elif x >= 5*W//6:
                row[x] = (owner[0],owner[1],0.,owner[3])
            elif x >= 2*W//3:
                row[x] = (owner[0],owner[1],128./255.,owner[3])
    orientation = camera(PITCH,yaw)
    up = orientation[1][:3]
    replace_uniforms(scene,{'gbufferModelViewInverse':('m4',matrix_uniform(orientation)),
                            'upPosition':('f3',up),'sunPosition':('f3',tuple(-v if night else v for v in up)),
                            'frameTimeCounter':('f1',(seconds,)),'rainStrength':('f1',(weather,)),
                            'blindness':('f1',(blindness,)),'fogColor':('f3',(.035,.055,.085))})
    return scene


def mirrored_sky(runner, scene, yaw, night, options, tilt=0.):
    # A second conventional camera looks *up* by the same pitch. Read its rows
    # in reverse to get the independently rendered sky that the water should see.
    # A normal tilted t degrees about the camera right axis rotates the reflected camera by 2t.
    model = camera(-PITCH-2*tilt,yaw)
    uniforms = {n:(k,v) for n,k,v in scene['uniforms']}
    up = model[1][:3]
    uniforms.update(gbufferModelViewInverse=('m4',matrix_uniform(model)),
                    gbufferModelView=('m4',matrix_uniform(tuple(zip(*model)))),
                    viewWidth=('f1',(W,)), viewHeight=('f1',(H,)), upPosition=('f3',up),
                    renderStage=('i1',(4,)), skyColor=('f3',(.055,.09,.15)),
                    sunPosition=('f3',tuple(-v if night else v for v in up)))
    bound = [(n,k,v) for n,(k,v) in uniforms.items()]
    images = []
    for enabled in (0,1):
        pair=runner.pair('gbuffers_skybasic',dict(options,AURORA_ENABLED=enabled,WATER_OPTICS=0))
        images.append(runner.render('real sky upper-background draw',pair,W,H,
                                    uniforms=bound,optional=list(uniforms)))
    return images


def water_weight(scene,x,y):
    """M1 BRDF and observation confidence, computed from authored CPU geometry."""
    owner=scene['textures']['colortex8'][y][x]
    if owner[0] == 0. or x in (0,W-1) or y in (0,H-1):
        return 0.
    front,bed=scene['front'][y][x],scene['back'][y][x]
    eye=unit(tuple(-p for p in front))
    cosine=sum(a*b for a,b in zip(eye,scene['up']))
    distance=math.dist(front,bed)
    confidence=smooth(0.,2.,min(x+.5,W-x-.5,y+.5,H-y-.5))*smooth(.03,.12,cosine)
    confidence*=1.-smooth(48.,64.,distance)
    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
        delta=abs(scene['back'][y+dy][x+dx][2]-bed[2])
        confidence*=1.-smooth(max(.25,.05*distance),max(.50,.15*distance),delta)
    normal=unit(scene['textures']['colortex7'][y][x][:3])
    incidence=sum(a*b for a,b in zip(eye,normal))
    return .35*(.02+.98*(1.-incidence)**5)*owner[2]*confidence


def mirror_cases(runner, plate):
    rows=[]
    reports=[]
    for label,yaw,night,weather,blend,blind,seconds in (
        ('NORTH',0,True,0.,1.,0.,17.),('TURN 38 DEG',38,True,0.,1.,0.,17.),
        ('LATER',0,True,0.,1.,0.,61.),('HALF SKY BLEND',0,True,0.,.5,0.,17.),
        ('HALF VISION',0,True,0.,1.,.5,17.),('HALF RAIN',0,True,.5,1.,0.,17.),
        ('DAY',0,False,0.,1.,0.,17.),('RAIN',0,True,1.,1.,0.,17.),
        ('SOUTH',180,True,0.,1.,0.,17.)):
        scene=planes(yaw,night,weather,blind,seconds)
        options=dict(OPTIONS,SKY_BLEND=blend)
        sky0,sky1=mirrored_sky(runner,scene,yaw,night,options)
        off,on=[render_resolve(runner,scene,dict(options,WATER_AURORA_REFLECTION=v)) for v in (0,1)]
        peak=error=0.
        changed=dry=blocked=partial=0
        for y in range(H):
            for x in range(W):
                a,b=off[y][x],on[y][x]
                require(a[3]==b[3]==scene['textures']['colortex0'][y][x][3], 'Water alpha changed')
                scale=water_weight(scene,x,y)
                for k in range(3):
                    expected=(sky1[H-1-y][x][k]-sky0[H-1-y][x][k])*scale
                    actual=b[k]-a[k]
                    error=max(error,abs(expected-actual))
                    require(abs(expected-actual)<2e-5,
                            f'{label} {(x,y,k)} mirror expected {expected}, water delta {actual}')
                delta=max(abs(b[k]-a[k]) for k in range(3))
                if x<W//12:
                    require(a==b,'Dry shore acquired sky ribbons');dry+=1
                if x>=5*W//6:
                    require(a==b,'Locally unlit water acquired sky ribbons');blocked+=1
                if delta>1e-4:
                    changed+=1
                    if 2*W//3<=x<5*W//6:partial+=1
                peak=max(peak,delta)
        if not night or weather==1. or yaw==180:
            require(off==on,label+' must be bit-exact')
        else:
            require(changed>100 and peak>.002,label+' lacked visible directional reflection')
        if label=='NORTH':
            require(partial>50,'No measured effect at half local skylight')
        reports.append(dict(case=label,yaw_deg=yaw,simulation_seconds=seconds,compared_pixels=W*H,
                            changed_over_0p0001=changed,peak_linear_rgb=peak,max_oracle_error=error,
                            exact_dry=dry,exact_unlit_water=blocked,changed_partial_skylight=partial))
        if label in ('NORTH','TURN 38 DEG','LATER'):
            imgs=[]
            for raw in (sky1,off,on):
                image=runner.render('production final display',runner.pair('final',options),W,H,
                                    [('colortex0',raw,'RGBA32F')])
                imgs.append(display_rows(image))
            rows.append((label,imgs))
        print(label, 'changed',changed,'max mirror error',error,flush=True)
    write_plate(plate,rows)
    return reports


def write_plate(plate, rows):
    sheet=[[(19,25,35)]*(4*W) for _ in range(22)]
    draw_text(sheet,3,5,'AURORASHADER / NATIVE GLSL / AUTHORED MIRROR TEST')
    for label,images in rows:
        header=[[(19,25,35)]*(4*W) for _ in range(17)]
        for i,title in enumerate(('SKY','WATER OFF','WATER ON','DISPLAY DELTA X6')):
            draw_text(header,i*W+3,4,label+' / '+title)
        sheet.extend(header)
        for sky,off,on in zip(*images):
            delta=[tuple(min(255,6*abs(a-b)) for a,b in zip(p,q)) for p,q in zip(on,off)]
            sheet.append(sky+off+on+delta)
    png(plate,sheet)


def occluders(runner):
    results=[]
    for kind in ('unknown','contaminated','open'):
        scene=roof_scene(kind)
        inputs={n:v for n,_,v in scene['uniforms']}
        replace_uniforms(scene,{'sunPosition':('f3',tuple(-v for v in inputs['upPosition'])),
                                'frameTimeCounter':('f1',(17.,))})
        config=dict(OPTIONS,WATER_SCREEN_REFLECTIONS=1)
        off,on=[render_resolve(runner,scene,dict(config,WATER_AURORA_REFLECTION=v)) for v in (0,1)]
        status=render_resolve(runner,scene,dict(config,WATER_DIAGNOSTIC=2))
        distance=render_resolve(runner,scene,dict(config,WATER_DIAGNOSTIC=1))
        counts=dict(hit=0,occluded=0,invalid=0,unresolved=0,changed_unresolved=0)
        for y,row in enumerate(status):
            for x,p in enumerate(row):
                r,g,b=p[:3]
                if distance[y][x][0]<=0 or distance[y][x][2]!=0:
                    continue
                if r==g==b:state='hit'
                elif r>.99 and .19<g<.21 and b==0.:state='occluded'
                elif r>.99 and g==0. and b>.99:state='invalid'
                elif r==0. and .59<g<.61 and .59<b<.61:state='unresolved'
                else:raise AssertionError(('Unknown reflection state',kind,p))
                counts[state]+=1
                if state!='unresolved':require(off[y][x]==on[y][x],kind+' leaked ribbons through '+state)
                elif max(abs(a-b) for a,b in zip(off[y][x],on[y][x]))>1e-6:
                    counts['changed_unresolved']+=1
        results.append(dict(roof=kind,**counts))
        print('SSR',kind,counts,flush=True)
    require(sum(r['hit'] for r in results)>30 and results[0]['occluded']>30 and
            results[1]['invalid']>30 and results[-1]['changed_unresolved']>10,'Weak SSR controls: '+str(results))
    return results


def slopes(runner):
    """A two-slope captured normal field must bend distinct parts of the same ribbon."""
    scene=planes(0,True,0.,0.,17.)
    options=dict(OPTIONS)
    angles=(-6.,6.)
    original=render_resolve(runner,scene,dict(options,WATER_AURORA_REFLECTION=1))
    original_off=render_resolve(runner,scene,dict(options,WATER_AURORA_REFLECTION=0))
    sky=[mirrored_sky(runner,scene,0,True,options,tilt) for tilt in angles]
    for row in scene['textures']['colortex7']:
        for x,p in enumerate(row):
            radians=math.radians(PITCH+angles[int(x>=W//2)])
            row[x]=(0.,math.cos(radians),math.sin(radians),p[3])
    off,on=[render_resolve(runner,scene,dict(options,WATER_AURORA_REFLECTION=v)) for v in (0,1)]
    moved=[0,0]
    worst=0.
    for y in range(H):
        for x in range(W):
            i=int(x>=W//2)
            baseline,active=sky[i]
            scale=water_weight(scene,x,y)
            delta=[on[y][x][k]-off[y][x][k] for k in range(3)]
            predicted=[(active[H-1-y][x][k]-baseline[H-1-y][x][k])*scale for k in range(3)]
            error=max(abs(a-b) for a,b in zip(delta,predicted))
            require(error<3e-5,f'Sloped water did not match doubled mirror angle: {x,y,error}')
            worst=max(worst,error)
            flat=[original[y][x][k]-original_off[y][x][k] for k in range(3)]
            moved[i]+=max(abs(a-b) for a,b in zip(delta,flat))>1e-4
            require(on[y][x][3]==off[y][x][3]==original[y][x][3],'Sloped capture changed alpha')
    require(min(moved)>200,'Tilted water insufficiently distinguished from level surface')
    print('Sloped mirror',moved,'max error',worst,flush=True)
    return dict(captured_world_normal_degrees=angles,reflected_elevation_shift_degrees=[2*t for t in angles],
                changed_ribbon_vs_flat=moved,compared_pixels=W*H,max_oracle_error=worst)


def inactive_controls(runner):
    scene=slab_scene(32,24,pitch=PITCH,source_rgb=(.030,.044,.058))
    up=scene['up']
    replace_uniforms(scene,{'sunPosition':('f3',tuple(-v for v in up)),'frameTimeCounter':('f1',(17.,))})
    controls=(('sky_disabled',{'AURORA_ENABLED':0},{}),('base_sky',{'SKY_STYLE':0},{}),
              ('no_reflectance',{'WATER_REFLECTION_STRENGTH':0.},{}),
              ('underwater',{}, {'isEyeInWater':('i1',(1,))}),('ceiling',{}, {'hasCeiling':('i1',(1,))}),
              ('blind',{}, {'blindness':('f1',(1.,))}))
    original=scene['uniforms']
    for label,settings,inputs in controls:
        scene['uniforms']=original
        replace_uniforms(scene,inputs)
        options=dict(OPTIONS,**settings)
        off,on=[render_resolve(runner,scene,dict(options,WATER_AURORA_REFLECTION=v)) for v in (0,1)]
        require(off==on,'Inactive control changed RGBA '+label)
    return {name:scene['width']*scene['height'] for name,_,_ in controls}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    out,plate=((ROOT/p).resolve() for p in (args.report,args.plate))
    require(all(ROOT in p.parents and not p.exists() for p in (out,plate)),'Choose new output paths within the pack')
    digest=shader_digest()
    with tempfile.TemporaryDirectory(prefix='aurora-night-reflections-',dir=ROOT.parent) as tmp:
        runner=Runner(Path(tmp),args.cxx)
        cases=mirror_cases(runner,Path(tmp)/'preview.png')
        roof=occluders(runner)
        controls=inactive_controls(runner)
        tilted=slopes(runner)
        require(digest==shader_digest(),'Shaders changed during readback')
        with plate.open('xb') as stream:stream.write((Path(tmp)/'preview.png').read_bytes())
    data=dict(ok=True,shader_sha256=digest,gl=runner.gl,options=OPTIONS,mirror_cases=cases,occlusion=roof,exact_controls=controls,sloped_normals=tilted,
              scope='Actual gbuffers_skybasic, composite1 and final. Matched up/down cameras on a controlled flat pool. Native WGL draws, authored geometry, isolated reflection route with separate SSR controls. No Minecraft world or FPS.')
    with out.open('x',encoding='utf8') as stream:json.dump(data,stream,indent=2,allow_nan=False)

if __name__=='__main__':
    main()
