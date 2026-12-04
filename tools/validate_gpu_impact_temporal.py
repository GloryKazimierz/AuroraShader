"""Native ripple reflection followed by the actual disabled/enabled composite5, with history feedback."""
import argparse
import cmath
import hashlib
import json
import math
from pathlib import Path
import statistics
import struct
import sys
import tempfile

FRAME_COUNT = 24
WIDTH, HEIGHT = 320, 192
PIXEL = struct.Struct('<4f')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    tools_dir=Path(__file__).resolve().parent
    ap.add_argument('--tools',type=Path,default=tools_dir,help='Optional alternate AuroraShader tools directory')
    ap.add_argument('--shaders',type=Path,default=tools_dir.parent/'shaders')
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    a=ap.parse_args();out=a.report.resolve()
    if out.exists():raise FileExistsError(out)
    sys.path.insert(0,str(a.tools.resolve()))
    import validate_gpu_impact_bank_rays as bank
    import validate_gpu as gpu
    from validate_gpu import quote,write_text,require
    from validate_gpu_depth import matrix_uniform
    imp=bank.imp
    imp.compile_glsl.SHADERS=gpu.SHADERS=a.shaders.resolve()
    imp.W,imp.H=WIDTH,HEIGHT
    require(bank.W==WIDTH and bank.H==HEIGHT,'Unexpected fixture viewport')
    digest=gpu.shader_digest()

    def serve(r,root,label,pair,img,extra,uniforms,textures):
        m=root/(label+'.txt')
        lines=['shaders {} {}'.format(*map(quote,pair)),'target {} {} RGBA16F {}'.format(WIDTH,HEIGHT,quote(img)),*extra]
        for n,(fmt,p) in textures.items():
            lines.append('texture {} {} {} {} {}'.format(quote(n),WIDTH,HEIGHT,fmt,quote(p)))
        for n,kind,values in uniforms:
            lines.append('uniform '+quote(n)+' '+kind+' '+' '.join(map(str,values)))
        write_text(m,'\n'.join(lines)+'\n')
        result=r.call('--render',m)
        require(result['read_format']=='RGBA16F','Incorrect target')
        return img

    def raw(path,xy):
        data=path.read_bytes()
        require(len(data)==WIDTH*HEIGHT*16,'Wrong size')
        return [PIXEL.unpack_from(data,i*16) for i in xy]

    with tempfile.TemporaryDirectory(dir=out.parent,prefix='impact-temporal-native-') as tmp:
        root=Path(tmp)
        r=imp.Runner(root,a.cxx);r.face_programs={};r.depth_pair=None
        eye=(.018,1.6,.15+1.6/math.tan(math.radians(25.)))
        cam=imp.Camera(eye,target=(.018,0.,.15),fov=math.degrees(2.*math.atan(.5*HEIGHT/bank.FOCAL)))
        scene=imp.Scene('packed-bank',eye=eye,packed=True,bottom=.001,sheet_z=-.001)
        inputs=bank.fbo_inputs(r,scene,cam,1,.04)
        regions=bank.gate(cam,inputs)
        indices=[y*WIDTH+x for x,y in sorted(regions,key=lambda v:(v[1],v[0]))]
        region=[regions[i%WIDTH,i//WIDTH] for i in indices]
        require(sum(x=='inner' for x in region)>500,'Insufficient verified pool region')
        # Keep the geometry, depth and opaque-bed W1 data. Vary surface material contrast
        # across the illuminated wall so both low and medium reflection signals are present.
        bank_tex=inputs['colortex5']
        for y,row in enumerate(bank_tex):
            for x,p in enumerate(row):
                if max(p[:3])>.15:
                    gain=.19 if x<WIDTH//2 else .73
                    row[x]=tuple(.32+gain*(c-.32) for c in p[:3])+(1.,)
        tex={}
        for n,img in inputs.items():
            path=root/(n+'.bin')
            with path.open('xb') as stream:
                for row in img:stream.write(b''.join(PIXEL.pack(*p) for p in row))
            tex[n]=(dict(bank.FORMATS,colortex0='RGBA16F')[n],path)
        # Remove just the visible side evidence to extinguish optical motion at the receiver.
        blocked=root/'blocked.bin'
        with blocked.open('xb') as stream:
            for row in inputs['colortex8']:
                stream.write(b''.join(PIXEL.pack(*( (1.,0.,0.,0.) if round(p[0]*255)==254 else p )) for p in row))
        zero=root/'zero.bin';zero.write_bytes(PIXEL.pack(0.,0.,0.,0.)*(WIDTH*HEIGHT))
        opts={**imp.OPTS,**bank.FLAGS,'WATER_IMPACT_RIPPLES':1,'WATER_FOAM':0,'WATER_IMPACT_FOAM':0,
              'SCENE_COLOR_MODE':1,'WATER_WAVE_STRENGTH':0.,'WATER_CELESTIAL_GLINT':0,'BLOOM_STRENGTH':0.}
        pair=r.pair('composite1',opts)
        p5=[r.pair('composite5',dict(opts,WATER_TEMPORAL=x)) for x in (0,1)]
        def temporal_uniforms(frame):
            seconds=17.+frame/60.
            base={n:(n,k,v) for n,k,v in cam.uniforms(seconds)}
            base.update(gbufferPreviousProjection=('gbufferPreviousProjection','m4',matrix_uniform(cam.proj)),
                        gbufferPreviousModelView=('gbufferPreviousModelView','m4',matrix_uniform(cam.model)),
                        previousCameraPositionInt=('previousCameraPositionInt','i3',base['cameraPositionInt'][2]),
                        previousCameraPositionFract=('previousCameraPositionFract','f3',base['cameraPositionFract'][2]),
                        frameCounter=('frameCounter','i1',(200+frame,)),frameTime=('frameTime','f1',(1./60.,)),
                        currentDate=('currentDate','i3',(2026,12,3)),currentTime=('currentTime','i3',(12,0,int(seconds))))
            return list(base.values())
        def previous_inputs(g,history):
            return dict(colortex0=('RGBA16F',g),colortex3=('RGBA16F',zero),colortex7=tex['colortex7'],
                        colortex8=tex['colortex8'],depthtex0=tex['depthtex0'],colortex12=('RGBA32F',history))
        rawseq=[]
        offcols=[]
        ownedhash=[]
        for i in range(FRAME_COUNT+1):
            on=i<FRAME_COUNT
            fields=tex if on else dict(tex,colortex8=('RGBA8',blocked))
            g=serve(r,root,'c1-'+str(i),pair,root/('c1-'+str(i)+'.raw'),[],bank.uniforms(cam,17.+i/60.,'off'),fields)
            off=serve(r,root,'c5off-'+str(i),p5[0],root/('c5off-'+str(i)+'.raw'),[],temporal_uniforms(i),previous_inputs(g,zero))
            require(off.read_bytes()==g.read_bytes(),'Temporal off changed the real input')
            rawseq.append(g);offcols.append(raw(off,indices))
            ownedhash.append(hashlib.sha256(off.read_bytes()).hexdigest())
            if i%8==0:print('actual SSR + temporal-off',i,flush=True)
        history=zero
        oncols=[];tail=[]
        for frame in range(3*FRAME_COUNT+10):
            phase=frame%FRAME_COUNT if frame<3*FRAME_COUNT else FRAME_COUNT
            name='c5on-'+str(frame)
            g=serve(r,root,name,p5[1],root/(name+'.raw'),['color_target 1 1 RGBA32F','capture_all'],
                    temporal_uniforms(frame),previous_inputs(rawseq[phase],history))
            history=Path(str(g)+'.slot1')
            rgba=raw(g,indices)
            require(all(v[3]==u[3] for v,u in zip(rgba,offcols[phase])),'Temporal changed scene alpha')
            if frame==3*FRAME_COUNT-1:
                states=raw(history,indices)
                history_owned=sum(0.<p[3]<1. for p in states)
                require(history_owned>.96*len(indices),'Too few valid temporal-side records')
            if 2*FRAME_COUNT<=frame<3*FRAME_COUNT:oncols.append(rgba)
            if frame>=3*FRAME_COUNT:tail.append(rgba)
            if frame%20==0:print('native feedback',frame,flush=True)

        def lum(p):return .2126*p[0]+.7152*p[1]+.0722*p[2]
        phase=[cmath.exp(-2j*math.pi*i/FRAME_COUNT) for i in range(FRAME_COUNT)]
        groups={};whole=0
        for k,reg in enumerate(region):
            current=[lum(v[k]) for v in offcols[:FRAME_COUNT]]
            filtered=[lum(v[k]) for v in oncols]
            require(all(math.isfinite(x) for x in current+filtered),'Invalid color')
            var=max(current)-min(current)
            if reg=='distant':
                continue
            whole+=var>1e-4
            ratio=var/max(.01,statistics.mean(current))
            name='low' if .005<=ratio<.10 else ('medium' if .1<=ratio<.5 else '')
            if not name:continue
            c=sum(v*p for v,p in zip(current,phase));h=sum(v*p for v,p in zip(filtered,phase))
            if abs(c)/FRAME_COUNT<.0002:continue
            samples=groups.setdefault((reg,name),[])
            samples.append((abs(h)/abs(c),-cmath.phase(h/c)/(2.*math.pi*2.5)*1000.,h*c.conjugate(),abs(c)**2,
                            math.sqrt(sum((x-y)**2 for x,y in zip(current,filtered))/FRAME_COUNT),
                            [abs(lum(v[k])-lum(offcols[-1][k])) for v in tail],ratio))
        report={}
        for (reg,name),g in groups.items():
            a=sum(v[2] for v in g)/sum(v[3] for v in g)
            report[reg+'_'+name]=dict(pixels=len(g),coherent_amplitude_ratio=abs(a),lag_ms=-cmath.phase(a)/(2.*math.pi*2.5)*1000.,
                                      median_pixel_amplitude_ratio=statistics.median(v[0] for v in g),
                                      measured_median_relative_peak_to_peak=statistics.median(v[6] for v in g),
                                      median_rms_abs_error=statistics.median(v[4] for v in g),
                                      mean_abs_after_blocking_contact={str(i):statistics.mean(v[5][i] for v in g) for i in (0,1,4,9)})
        require(whole>200 and sum(v['pixels'] for k,v in report.items() if k.endswith('_low'))>=8,'Insufficient varying low-contrast receivers')
        require(sum(v['pixels'] for k,v in report.items() if k.endswith('_medium'))>=8,'Insufficient varying medium-contrast receivers')
        payload=dict(ok=True,shader_sha256=digest,gl=r.gl,viewport=[WIDTH,HEIGHT],frequency_hz=2.5,fps=60,
           inputs=dict(origin='Production gbuffers_water + packed Sodium-style mesh, real source-over and quantized depth, analytic lit rock wall. SSR/glint/refraction flags 1/0/0. 25-degree camera, 1280x720-equivalent crop.',source_wall_radiance_gains=[.19,.73]),
           phase_count=FRAME_COUNT,native_temporal_off_matches_composite1=True,alpha_exact=True,
           history_valid_receivers=history_owned,ordinary_pool_samples=len(indices),changed_in_inner_or_outer=whole,
           optical_sha256=ownedhash,metrics=report,options=opts,
           scope='Production composite1 mode-zero traced reflection. Actual composite5 on/off, RGBA16F colors and RGBA32F feedback; first two cycles warm, final cycle measured. Initial empty history. After cycle 3, only falling-side evidence is blocked. Static camera, static geometry and lighting. Coherent amplitude/lag are pooled complex Fourier responses at 2.5 Hz; not a live Minecraft frame or performance measurement.')
        require(gpu.shader_digest()==digest,'Shader changed during test')
        with out.open('x',encoding='utf8') as f:json.dump(payload,f,indent=2,allow_nan=False)
        print(json.dumps(report),flush=True)

if __name__=='__main__':
    main()
