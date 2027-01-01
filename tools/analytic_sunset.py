"""Warm low sun on the authored inlet with analytic waves.

The land, lake boundary and linear opaque colours are synthetic. Use a
perspective water triangle with real clip W. The water pass, sky, screen
reflections, bloom and final display use the pack programs. Shadows stay
disabled because the old overhead light map cannot represent this sun.
"""
from hashlib import sha256
import math
from pathlib import Path

import render_water_bench as bench
from render_water_fft_gallery import read_field
from render_water_shore_breakup import bind
from validate_gpu import require, half, write_text
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_transport import FORMATS
from validate_settings_profiles import load_profiles
from validate_water_aurora_coast import final_display
from water_inlet_scene import make_scene, WIDTH as W, HEIGHT as H


def vertex_file(runner):
    # The plane must end below the horizon so all vertices have positive W.
    # The mask is applied after capture to keep its UVs independent of W.
    source = """#version 330 compatibility
uniform mat4 gbufferProjection;
uniform vec3 benchNormal;
uniform float benchEyeHeight;
out vec2 lmcoord,texcoord;
out vec4 glcolor;
out vec3 normalView;
flat out int waterSurface;
out float waterInterfaceHeight;
void main(){
    lmcoord=vec2(.5/16.,15.5/16.);
    texcoord=vec2(.5);
    glcolor=vec4(1.);
    normalView=benchNormal;
    waterSurface=1;
    waterInterfaceHeight=.875;
    float top=(benchNormal.z/benchNormal.y)*gbufferProjection[1][1]-.002;
    vec2 screen=vec2(-gl_Vertex.x,top-.5*(gl_Vertex.y+1.)*(top+1.));
    float facing=benchNormal.y*screen.y/gbufferProjection[1][1]-benchNormal.z;
    float w=-benchEyeHeight/facing;
    float z=-gbufferProjection[2][2]*w+gbufferProjection[3][2];
    gl_Position=vec4(screen*w,z,w);
}
"""
    p=runner.scratch/'sunset-plane.vert'
    write_text(p,source)
    return p


def setup(scene,altitude,bearing):
    pitch=math.radians(scene['pitch'])
    a,b=map(math.radians,(altitude,bearing))
    s,c=math.sin(pitch),math.cos(pitch)
    x,y,z=math.sin(b)*math.cos(a),math.sin(a),-math.cos(b)*math.cos(a)
    sun=(100*x,100*(y*c-z*s),100*(y*s+z*c))
    common={n:(k,v) for n,k,v in scene['uniforms']}
    common.update(gbufferModelView=('m4',bench.matrix_uniform(((1,0,0,0),(0,c,-s,0),(0,s,c,0),(0,0,0,1)))),
                  sunPosition=('f3',sun),moonPosition=('f3',tuple(-v for v in sun)),
                  shadowLightPosition=('f3',sun),moonPhase=('i1',(0,)),renderStage=('i1',(4,)),
                  fogColor=('f3',(.79,.44,.40)),skyColor=('f3',(.16,.24,.42)),
                  frameTimeCounter=('f1',(17.375,)),biome_precipitation=('i1',(1,)))
    return [(k,t,v)for k,(t,v) in common.items()]


def render(runner,tree,scene,vertex,uniforms,glint_control):
    settings=dict(load_profiles(tree.parent)['WATER_HIGH'],IRIS_FEATURE_PER_BUFFER_BLENDING=True,
                  SKY_STYLE=1,SHADOWS_ENABLED=False)
    require(int(settings['WATER_FFT'])==0,'Need the analytic preset')
    bindings={n:(n,k,v) for n,k,v in uniforms}
    tex=dict(colortex5=scene['color'],colortex6=scene['depth'],depthtex1=scene['depth'])
    opaque=[(k,v,FORMATS[k]) for k,v in tex.items()]
    bounds=runner.render('Sunset bounds',runner.pair('deferred1',settings),W//8,H//8,opaque,
                         [bindings['gbufferProjectionInverse']],storage='R32F')
    water=[('gtexture',[[ (.13,.23,.28,.55) ]],'RGBA32F'),
           ('lightmap',[[ (.72,.68,.79,1.) ]],'RGBA32F'),('depthtex2',scene['depth'],'R32F'),
           ('colortex15',[[(0.,)*4]*16 for _ in range(2)],'RGBA32F'),*opaque]
    _,fragment=runner.pair('gbuffers_water',settings)
    native=runner.render('Sunset water',(vertex,fragment),W,H,water,uniforms,
                         optional=[n for n,_,_ in water+uniforms],storage='RGBA16F',
                         extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),capture_all=True)
    record,owner=[read_field(Path(str(runner.last_output)+'.slot'+str(i)),W,H)for i in (1,2)]
    sky=runner.render('Sunset sky',runner.pair('gbuffers_skybasic',settings),W,H,[],uniforms,
                      optional=list(bindings),extra_targets=((1,1,'RGBA8'),),storage='RGBA16F')
    colors,depth=[],[]
    for j in range(H):
        row,front=[],[]
        for i in range(W):
            land=scene['color'][j][i]
            if scene['mask'][j][i][0]:
                p=native[j][i]
                require(0.<p[3]<=1. and abs(owner[j][i][0]*255.-1.)<.01 and
                        0.<record[j][i][3]<scene['depth'][j][i][0],'Invalid sunset plane')
                row.append(tuple(half(p[k]*p[3]+land[k]*(1.-p[3])) for k in range(3))+(1.,))
                front.append((record[j][i][3],0.,0.,1.))
            else:
                record[j][i]=owner[j][i]=(0.,)*4
                row.append(land if land[3]==1. else sky[j][i])
                front.append(scene['depth'][j][i])
        colors.append(row)
        depth.append(front)
    tex.update(colortex0=colors,depthtex0=depth,colortex7=record,colortex8=owner,
               colortex9=[[(.25,0.,0.,1.)]*W for _ in range(H)])
    inputs=dict(tex,colortex1=scene['normals'])
    tiles=prepare_tiles(runner,dict(width=W,height=H,uniforms=uniforms,textures=inputs),settings)
    tex['colortex11']=tiles['colortex11']
    textures=[(k,v,FORMATS[k] if k!='colortex0' else 'RGBA16F') for k,v in tex.items()]
    textures.append(('colortex10',bounds,'R32F'))
    def resolve(cfg):
        img=runner.render('Sunset resolve',runner.pair('composite1',cfg),W,H,textures,uniforms,
                          optional=set(bindings)|{'colortex11'},storage='RGBA16F')
        require(bench.finite_image(img),'Non-finite sunset')
        for j,row in enumerate(img):
            for i,q in enumerate(row):
                require(q[3]==colors[j][i][3] and (scene['mask'][j][i][0] or q==colors[j][i]),
                        'Lost alpha or shaded dry land')
        return img
    hdr=resolve(settings)
    muted=resolve(dict(settings,WATER_CELESTIAL_GLINT=0)) if glint_control else None
    return hdr,final_display(runner,settings,hdr),muted


def compare(runner,trees,dest):
    scene=make_scene(4.,shelf=False)
    vertex=vertex_file(runner)
    altitude,bearing=5.,16.
    uniforms=setup(scene,altitude,bearing)
    summary=dict(scope=__doc__,size=[W,H],pitch_deg=scene['pitch'],altitude_deg=altitude,
                 bearing_deg=bearing,water_pixels=scene['water_pixels'],files={})
    def count(img,ref):
        return sum(p!=q for a,b in zip(img,ref)for p,q in zip(a,b))
    for key,tree in trees.items():
        digest=bind(tree)
        hdr,image,muted=render(runner,tree,scene,vertex,uniforms,key=='candidate')
        path=dest/('water-sunset-'+key+'.png')
        bench.png(path,image)
        summary['files'][path.name]=sha256(path.read_bytes()).hexdigest()
        print(key,path.name,flush=True)
        if key=='baseline':
            ref_hdr,ref_image=hdr,image
        else:
            summary.update(changed_hdr=count(hdr,ref_hdr),changed_display=count(image,ref_image),
                           glint_pixels=count(hdr,muted))
        require(bind(tree)==digest,'Changed scene tree')
    require(summary['glint_pixels']>100 and 0<summary['changed_hdr']<summary['water_pixels']
            and summary['changed_display']>0,'Missing direct light or lost the lake')
    return summary
