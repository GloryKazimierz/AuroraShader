"""Replace only the center lip texels with a coherent but nearer visible water record."""
import argparse
import json
from pathlib import Path
import tempfile

import validate_gpu_waterfall_impact as imp
from validate_gpu_impact_motion import project


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=imp.compile_glsl.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--observe-legacy',action='store_true')
    p.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=p.parse_args()
    imp.require(not args.report.exists(),'Fresh report required')
    imp.compile_glsl.SHADERS=imp.validate_gpu.SHADERS=args.shaders.resolve()
    digest=imp.shader_digest()
    # The lip occupies a single raster pixel in thickness. At this resolution
    # the real 5.2 cm side and 3.2 cm pool witnesses project into other texels.
    imp.W,imp.H=256,180
    scene=imp.Scene('covered-lip',packed=True,bottom=.001,sheet_z=-.001)
    cam=imp.Camera(scene.eye)
    with tempfile.TemporaryDirectory(prefix='controlled-water-lip-',dir=imp.compile_glsl.ROOT.parent) as tmp:
        r=imp.Runner(Path(tmp),args.cxx);r.face_programs={};r.depth_pair=None
        mesh=Path(tmp)/'lip.mesh'
        imp.write_mesh(mesh,scene,cam)
        depth=imp.front_depth(r,mesh,cam)
        captured=imp.capture(r,mesh,cam,scene,1)
        # Dense analytic rasterization of an ideal shared line. The fixture
        # changes just these texels; the actual pool, curtain, depth, and all
        # neighboring evidence are preserved everywhere else.
        edge={}
        for i in range(20001):
            x=-.93+1.86*i/20000
            world=(x,0.,0.)
            pixel=project(cam,world)
            d=imp.dot(imp.sub(world,cam.eye),cam.forward)
            raw=round(cam.raw(d-.25)*16777215.)/16777215.
            edge[pixel]=raw
        control,original=[imp.composite(r,cam,scene,captured,depth,flag,debug=3) for flag in (0,1)]
        active=set()
        for y in range(imp.H):
            for x in range(imp.W):
                if round(captured[2][y][x][0]*255)!=1 or control[y][x]==original[y][x]:continue
                w=cam.point(x,y,depth[y][x][0])
                if abs(w[0])<.64 and .065<w[2]<.25 and (x,y) not in edge:
                    active.add((x,y))
        imp.require(len(active)>300,'Insufficient verified active receivers')
        stats=[]
        for code in (1,254,0):
            src,norm,owners=([[row[:] for row in target] for target in captured])
            front=[row[:] for row in depth]
            up=tuple(cam.model[i][1] for i in range(3))
            for (x,y),v in edge.items():
                front[y][x]=(v,0.,0.,1.)
                owners[y][x]=(code/255.,0.,1. if code==1 else 0.,0.)
                norm[y][x]=(*up,v) if code==1 else (0.,.32,2.,v)
            altered=(src,norm,owners)
            base,out=[imp.composite(r,cam,scene,altered,front,flag,debug=3) for flag in (0,1)]
            residual=sum(out[y][x]!=base[y][x] for x,y in active)
            stats.append(dict(owner_byte=code,control_active_receivers=len(active),remaining_foam=residual))
            print(stats[-1],flush=True)
            if not args.observe_legacy or code==0:
                imp.require(residual==0,'Coherent foreground erroneously admitted')
        imp.require(digest==imp.shader_digest(),'Shaders changed')
        data=dict(ok=True,shader_sha256=digest,gl=r.gl,viewport=[imp.W,imp.H],
                  replaced_lip_texels=len(edge),move_toward_eye_m=.25,results=stats,
                  scope='Controlled attachment perturbation after actual gbuffers_water capture. Only one central lip raster-line receives coherent nearer depth; channel-1 ordinary water, channel-254 falling side, and channel-0 foreground tested separately. Receivers all demonstrated active in the undisturbed scene. Production composite1 foam diagnostic.')
    with args.report.open('x',encoding='utf8') as stream:json.dump(data,stream,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
