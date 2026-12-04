"""Native ripple reflection followed by the actual disabled/enabled composite5, with history feedback."""
import argparse
import cmath
from contextlib import nullcontext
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


def fractional_control(runner,work,phase_frame=7):
    """Exercise real nonuniform alpha at both passes without changing their RGB inputs."""
    import shlex
    from validate_gpu import quote,require,write_text
    def fields(template):
        return [shlex.split(line) for line in template.read_text(encoding='utf8').splitlines()]
    def file_for(data,n):
        return Path(next(row[-1] for row in data if row[:2]==['texture',n]))
    def rerun(name,template,src):
        text=template.read_text(encoding='utf8')
        rows=fields(template)
        original=Path(next(row[-1] for row in rows if row[0]=='target'))
        old=file_for(rows,'colortex0')
        image=work/(name+'.raw')
        require(text.count(quote(original))==1 and text.count(quote(old))==1,'Ambiguous fixture paths')
        m=image.with_suffix('.txt')
        write_text(m,text.replace(quote(original),quote(image)).replace(quote(old),quote(src)))
        runner.call('--render',m)
        return image,original
    c1=work/'c1-6.txt'
    source=file_for(fields(c1),'colortex0')
    data=bytearray(source.read_bytes())
    for i in range(WIDTH*HEIGHT):
        struct.pack_into('<f',data,16*i+12,.375 if (i%WIDTH//4)%2 else .75)
    varied=work/'two-alpha.raw';varied.write_bytes(data)
    current,ref1=rerun('fractional-c1',c1,varied)
    filtered,ref5=rerun('fractional-c5',work/('c5on-'+str(phase_frame)+'.txt'),current)
    for path,original in ((current,ref1),(filtered,ref5)):
        for i,(actual,reference) in enumerate(zip(PIXEL.iter_unpack(path.read_bytes()),PIXEL.iter_unpack(original.read_bytes()))):
            require(actual[:3]==reference[:3] and actual[3]==(.375 if (i%WIDTH//4)%2 else .75),
                    'Fractional coverage or rendered RGB changed')
    return dict(values=[.375,.75],pixels_per_stage=WIDTH*HEIGHT,composite1_and_composite5_exact=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    tools_dir=Path(__file__).resolve().parent
    ap.add_argument('--tools',type=Path,default=tools_dir,help='Optional alternate AuroraShader tools directory')
    ap.add_argument('--shaders',type=Path,default=tools_dir.parent/'shaders')
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--keep-inputs',type=Path,help='Keep raw native fixtures in a new directory for a separate GPU cost comparison')
    ap.add_argument('--contact-mask',action='store_true',help='Check the phase-stable R16F marker and previous-frame history rejection')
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

    if a.keep_inputs:
        work=a.keep_inputs.resolve()
        work.mkdir(exist_ok=False)
        scratch=nullcontext(work)
    else:
        scratch=tempfile.TemporaryDirectory(dir=out.parent,prefix='impact-temporal-native-')
    with scratch as tmp:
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
        pair=r.pair('composite1',dict(opts,WATER_TEMPORAL=int(a.contact_mask)))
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
        masks=[]
        first_mask=None
        offcols=[]
        ownedhash=[]
        for i in range(FRAME_COUNT+1):
            on=i<FRAME_COUNT
            fields=tex if on else dict(tex,colortex8=('RGBA8',blocked))
            routing=['color_target 1 1 R16F','capture_all'] if a.contact_mask else []
            g=serve(r,root,'c1-'+str(i),pair,root/('c1-'+str(i)+'.raw'),routing,bank.uniforms(cam,17.+i/60.,'off'),fields)
            if a.contact_mask:
                mark=Path(str(g)+'.slot1')
                marks=raw(mark,indices)
                require(all(m[0] in (0.,1.) for m in marks),'Unknown R16F marker')
                if on and first_mask is None:
                    first_mask=[v[0]==1. for v in marks]
                    require(any(first_mask),'No verified moving pixels')
                if on:require([v[0]==1. for v in marks]==first_mask,'Mask changes with phase')
                else:require(all(v[0]==0. for v in marks),'Blocked sheet continues to mark history')
                require(all(v[0]==0. for v,reg in zip(marks,region) if reg=='distant'),'Mask outside optical range')
                masks.append(mark)
            off=serve(r,root,'c5off-'+str(i),p5[0],root/('c5off-'+str(i)+'.raw'),[],temporal_uniforms(i),previous_inputs(g,zero))
            require(off.read_bytes()==g.read_bytes(),'Temporal off changed the real input')
            rawseq.append(g);offcols.append(raw(off,indices))
            ownedhash.append(hashlib.sha256(off.read_bytes()).hexdigest())
            if i%8==0:print('actual SSR + temporal-off',i,flush=True)
        history=zero
        oncols=[];tail=[]
        # The contact guard invalidates history every active frame. Seed ordinary valid
        # history before the first ripple, then measure a full cycle and ten departure frames.
        # The baseline relies on blending, so give that history two settling cycles.
        measured_start=1 if a.contact_mask else 2*FRAME_COUNT
        departure=measured_start+FRAME_COUNT
        for frame in range(departure+10):
            phase=(frame-measured_start)%FRAME_COUNT if frame<departure else FRAME_COUNT
            if a.contact_mask and frame==0:phase=FRAME_COUNT
            name='c5on-'+str(frame)
            inp=previous_inputs(rawseq[phase],history)
            if a.contact_mask:inp['colortex9']=('R16F',masks[phase])
            g=serve(r,root,name,p5[1],root/(name+'.raw'),['color_target 1 1 RGBA32F','capture_all'],
                    temporal_uniforms(frame),inp)
            history=Path(str(g)+'.slot1')
            rgba=raw(g,indices)
            require(all(v[3]==u[3] for v,u in zip(rgba,offcols[phase])),'Temporal changed scene alpha')
            if a.contact_mask and frame==0:
                require(all(0.<s[3]<1. for s in raw(history,indices)),'Stationary prehistory was not populated')
            if frame==departure-1:
                states=raw(history,indices)
                history_owned=sum(0.<p[3]<1. for p in states)
                if a.contact_mask:
                    require(all(state[3]==2. if moving else 0.<state[3]<1. for state,moving in zip(states,first_mask)),
                            'History depth failed to distinguish participating and stationary water')
                else:require(history_owned>.96*len(indices),'Too few valid temporal-side records')
            if a.contact_mask and (measured_start<=frame<=departure):
                require(all(v==u for v,u,moving in zip(rgba,offcols[phase],first_mask) if moving),
                        'Moving or first-unmarked frame retained old color')
                if frame==departure:require(all(0.<s[3]<1. for s in raw(history,indices)),'First stationary frame failed to seed clean history')
            if measured_start<=frame<departure:oncols.append(rgba)
            if frame>=departure:tail.append(rgba)
            if frame%20==0:print('native feedback',frame,flush=True)

        local_controls={}
        if a.contact_mask:
            # A small known noise step demonstrates that stationary history actually filters.
            # Reusing the same accepted history and exact scene with the frozen-speed route
            # tests the fallback shader without requiring a second optical source.
            jitter=root/'stationary-variation.raw'
            data=bytearray(rawseq[-1].read_bytes())
            for i in range(WIDTH*HEIGHT):
                offset=i*16;p=PIXEL.unpack_from(data,offset)
                noise=.003 if (i%WIDTH+i//WIDTH)%2 else -.003
                PIXEL.pack_into(data,offset,*(max(0.,c+noise) for c in p[:3]),p[3])
            jitter.write_bytes(data)
            frame=departure+10
            positive=previous_inputs(jitter,history)
            marked=dict(positive,colortex9=('R16F',masks[-1]))
            tested=serve(r,root,'stationary-on',p5[1],root/'stationary-on.raw',['color_target 1 1 RGBA32F'],temporal_uniforms(frame),marked)
            frozen=r.pair('composite5',dict(opts,WATER_TEMPORAL=1,WATER_WAVE_SPEED=0))
            reference=serve(r,root,'stationary-frozen',frozen,root/'stationary-frozen.raw',['color_target 1 1 RGBA32F'],temporal_uniforms(frame),positive)
            require(tested.read_bytes()==reference.read_bytes(),'Stationary water changed temporal behavior')
            clean=raw(tested,indices)
            native=raw(jitter,indices)
            smoothed=sum(max(abs(p[k]-q[k]) for k in range(3))>.0004 for p,q,reg in zip(clean,native,region) if reg=='distant')
            require(smoothed>100,'Unrelated stationary water lost real noise suppression')
            frozen_optics=r.pair('composite1',dict(opts,WATER_TEMPORAL=1,WATER_WAVE_SPEED=0))
            freeze=[]
            for index,t in enumerate((17.,17.2)):
                x=serve(r,root,'frozen-optics-'+str(index),frozen_optics,root/('frozen-optics-'+str(index)+'.raw'),[],bank.uniforms(cam,t,'off'),tex)
                freeze.append(hashlib.sha256(x.read_bytes()).hexdigest())
            require(freeze[0]==freeze[1],'Frozen speed animated or changed the optical frames')
            local_controls=dict(phase_stable_mask=True,moving_pixels=sum(first_mask),invalid_depth_for_active=True,
                first_unmarked_frame_matches_current=True,first_unmarked_history_restored=True,
                distant_positive_noise_smoothed=smoothed,unmarked_matches_frozen_temporal=True,frozen_optics_static=True)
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
            transfer=sum(v[2] for v in g)/sum(v[3] for v in g)
            report[reg+'_'+name]=dict(pixels=len(g),coherent_amplitude_ratio=abs(transfer),lag_ms=-cmath.phase(transfer)/(2.*math.pi*2.5)*1000.,
                                      median_pixel_amplitude_ratio=statistics.median(v[0] for v in g),
                                      measured_median_relative_peak_to_peak=statistics.median(v[6] for v in g),
                                      median_rms_abs_error=statistics.median(v[4] for v in g),
                                      mean_abs_after_blocking_contact={str(i):statistics.mean(v[5][i] for v in g) for i in (0,1,4,9)})
        require(whole>200 and sum(v['pixels'] for k,v in report.items() if k.endswith('_low'))>=8,'Insufficient varying low-contrast receivers')
        require(sum(v['pixels'] for k,v in report.items() if k.endswith('_medium'))>=8,'Insufficient varying medium-contrast receivers')
        payload=dict(ok=True,shader_sha256=digest,gl=r.gl,viewport=[WIDTH,HEIGHT],frequency_hz=2.5,fps=60,
           inputs=dict(origin='Production gbuffers_water + packed Sodium-style mesh, real source-over and quantized depth, analytic lit rock wall. SSR/glint/refraction flags 1/0/0. 25-degree camera, 1280x720-equivalent crop.',source_wall_radiance_gains=[.19,.73]),
           phase_count=FRAME_COUNT,native_temporal_off_matches_composite1=True,alpha_exact=True,
           local_history_controls=local_controls,feedback_frames=departure+10,preexisting_stationary_history=a.contact_mask,
           fractional_scene_control=fractional_control(r,root,7 if a.contact_mask else 6),
           history_valid_receivers=history_owned,ordinary_pool_samples=len(indices),changed_in_inner_or_outer=whole,
           optical_sha256=ownedhash,metrics=report,options=opts,
           scope='Production composite1 mode-zero traced reflection. Actual composite5 on/off, RGBA16F colors and RGBA32F feedback; one 24-sample carrier period measured. The baseline warms two carrier cycles; the guard starts from a populated stationary frame. Afterwards only falling-side evidence is blocked. Static camera, static geometry and lighting. Coherent amplitude/lag are pooled complex Fourier responses at 2.5 Hz; not a live Minecraft frame or performance measurement.')
        require(gpu.shader_digest()==digest,'Shader changed during test')
        with out.open('x',encoding='utf8') as f:json.dump(payload,f,indent=2,allow_nan=False)
        print(json.dumps(report),flush=True)

if __name__=='__main__':
    main()
