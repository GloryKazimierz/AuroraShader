"""Hold the eye/time/light fixed and rotate the crop one degree around world up."""
import argparse
import copy
import json
import math
from pathlib import Path
import statistics
import tempfile

import validate_gpu_curved_impact_fronts as cv
bank,imp=cv.bank,cv.imp
W,H=cv.W,cv.H

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--straight',required=True,type=Path);p.add_argument('--curved',required=True,type=Path)
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    a=p.parse_args();imp.require(not a.report.exists(),'Fresh report path required')
    imp.W=bank.W=W;imp.H=bank.H=H
    imp.OPTS.update(bank.FLAGS)
    original=bank.uniforms
    def uni(cam,t,l):
        u={n:(n,k,v) for n,k,v in original(cam,t,l)}
        light=imp.unit((-.26,.52,-.82))
        view=tuple(imp.dot(row[:3],light) for row in cam.model[:3])
        u.update(shadowLightPosition=('shadowLightPosition','f3',view),sunPosition=('sunPosition','f3',view),rainStrength=('rainStrength','f1',(.48,)))
        return list(u.values())
    bank.uniforms=uni
    eye=(1.05,1.60,3.48);look=(.23,0.,.15)
    d=imp.sub(look,eye);alpha=math.radians(1.)
    second=imp.add(eye,(d[0]*math.cos(alpha)+d[2]*math.sin(alpha),d[1],-d[0]*math.sin(alpha)+d[2]*math.cos(alpha)))
    cams=[imp.Camera(eye,target=target,fov=math.degrees(2*math.atan(.5*H/cv.FOCAL))) for target in (look,second)]
    points=[(x/100.,z/100.) for x in range(-75,86,2) for z in range(10,31)]
    rows=[];rms=lambda s:math.sqrt(statistics.mean(v*v for v in s))
    with tempfile.TemporaryDirectory(prefix='curved-front-one-degree-',dir=a.report.resolve().parent) as tmp:
        runner=imp.Runner(Path(tmp),a.cxx)
        for name,path in (('straight',a.straight.resolve()),('curved',a.curved.resolve())):
            digest=cv.use(path);paired=[]
            for cam in cams:
                with tempfile.TemporaryDirectory(prefix=name+'-',dir=tmp) as local:
                    loc=copy.copy(runner);loc.scratch=Path(local);loc.sequence=0;loc.face_programs={};loc.depth_pair=None;loc.observer=bank.observed_source()
                    scene=imp.Scene('fixed-eye',eye=eye,packed=True,bottom=.001,sheet_z=-.001)
                    inputs=bank.fbo_inputs(loc,scene,cam,1,.038)
                    beauty,hit,norm,glint,_=bank.solve(loc,inputs,cam,1,'sun',seconds=17.)
                    records=[]
                    for x,z in points:
                        u,v=cv.project(cam,(x,0.,z));i,j=math.floor(u),math.floor(v)
                        weights=[(s,t,(u-i if s else 1+i-u)*(v-j if t else 1+j-v)) for s,t in ((0,0),(1,0),(0,1),(1,1))]
                        yval=exposure=hy=hx=0.;valid=True
                        for s,t,w in weights:
                            yval+=w*imp.luma(beauty[j+t][i+s]);exposure+=w*glint[j+t][i+s][3]
                            q=hit[j+t][i+s]
                            if q[0]<0 or q[2]<=.60:valid=False;continue
                            ox,oy=map(int,q[:2])
                            world=cam.point(ox,oy,inputs['depthtex1'][oy][ox][0])
                            hx+=w*world[0];hy+=w*world[1]
                        records.append((yval,exposure,(hx,hy) if valid else None))
                    paired.append(records);renderer=loc.gl
            diff=[abs(q[0]-r[0]) for q,r in zip(*paired)]
            glint_delta=[abs(q[1]-r[1]) for q,r in zip(*paired)]
            distances=[math.dist(q[2],r[2]) for q,r in zip(*paired) if q[2] and r[2]]
            relative=[abs(q[1]-r[1])/max(.001,.5*(q[1]+r[1])) for q,r in zip(*paired) if min(q[1],r[1])>.12]
            row=dict(mode=name,shader_sha256=digest,samples=len(points),confident_ssr_in_both=len(distances),
                     confidence_60_percent_transition=sum(bool(q[2])!=bool(r[2]) for q,r in zip(*paired)),
                     reflected_bank_hit_rms_mm=1000*rms(distances),reflected_bank_hit_p95_mm=1000*cv.percentile(distances,.95),
                     p95_abs_linear_luminance_delta=cv.percentile(diff,.95),rms_abs_linear_luminance_delta=rms(diff),
                     p95_glint_exposure_delta=cv.percentile(glint_delta,.95),glint_above_point12=len(relative),
                     p95_relative_glint_exposure_delta=cv.percentile(relative,.95))
            print(row,flush=True)
            imp.require(len(distances)>len(points)*.55 and len(relative)>200,'Insufficient matched ray/light evidence')
            rows.append(row)
    data=dict(ok=True,views=rows,gl=renderer,yaw_change_deg=1.,world_points=len(points),time_s=17.,
              scope='Fixed eye, fixed light/time, horizontal rotation. Original native output sampled bilinearly at exactly the same world points. Wall endpoint coordinates use actual proven hit texels and W1 bed depth; valid in both cameras with all four interpolation corners above 0.60 confidence. This two-view statistic includes pixel quantization, source sampling and reflection confidence; not a guarantee for other trajectories or global absence of flicker.')
    a.report.write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf8')

if __name__=='__main__':main()
