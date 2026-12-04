"""Measure the cost of a moving-contact history mask at the two actual water passes."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import struct
import re
import shlex
import shutil
import sys
import tempfile


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    here=Path(__file__).resolve().parent
    ap.add_argument('--tools',type=Path,default=here)
    ap.add_argument('--shaders',type=Path,default=here.parent/'shaders')
    ap.add_argument('--reference',type=Path,help='Optional existing optical baseline. Default reconstructs it from the selected shaders.')
    ap.add_argument('--inputs',type=Path,required=True,help='Raw fixture kept by validate_gpu_impact_temporal.py --contact-mask --keep-inputs')
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=ap.parse_args();dest=args.report.resolve();data=args.inputs.resolve()
    if dest.exists():raise FileExistsError(dest)
    sys.path.insert(0,str(args.tools.resolve()))
    import compile_glsl
    import validate_gpu as gpu
    import validate_gpu_impact_bank_rays as bank
    from validate_gpu import Runner,quote,require,write_text
    from validate import select,semantic_lines
    # The timing mode lives next to this script or in the selected tools checkout.
    if (here/'gpu_harness.cpp').is_file():gpu.ROOT=here.parent
    W,H=bank.W,bank.H
    options={**bank.imp.OPTS,**bank.FLAGS,'WATER_IMPACT_RIPPLES':1,'WATER_FOAM':0,'WATER_IMPACT_FOAM':0,
             'WATER_TEMPORAL':1,'SCENE_COLOR_MODE':1,'WATER_WAVE_STRENGTH':0.,'WATER_CELESTIAL_GLINT':0,
             'BLOOM_STRENGTH':0.}
    sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    def dist(v):
        q=statistics.quantiles(v,n=100,method='inclusive')
        return dict(n=len(v),median=statistics.median(v),p10=q[9],p90=q[89])

    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='impact-history-timer-') as tmp:
        scratch=Path(tmp);r=Runner(scratch,args.cxx)
        candidate=args.shaders.resolve()
        reconstructed=scratch/'unprotected-shaders'
        shutil.copytree(candidate,reconstructed)
        switches=reconstructed/'lib/water_foam_settings.glsl'
        source=switches.read_text(encoding='utf8')
        switch='#define AURORA_WATER_IMPACT_TEMPORAL_ACTIVE\n'
        require(source.count(switch)==1,'Expected exactly one declaration of the temporal contact guard')
        switches.write_bytes(source.replace(switch,'// Contact history protection omitted for the matched baseline.\n').encode('utf8'))
        reference=args.reference.resolve() if args.reference else reconstructed
        variants=[];digests=[]
        for root in (reference,candidate):
            compile_glsl.SHADERS=gpu.SHADERS=root
            variants.append({n:r.pair(n,options) for n in ('composite1','composite5')})
            digests.append(gpu.shader_digest())
        def selected_hash(path):
            # Compare all remaining instructions, routing directives and referenced constants.
            body,macros=select(path.read_text(encoding='utf8'),{})
            used=set(re.findall(r'\b\w+\b',body))
            value=(semantic_lines(body),sorted((k,v) for k,v in macros.items() if k in used))
            return hashlib.sha256(json.dumps(value,separators=(',',':')).encode('utf8')).hexdigest()
        compile_glsl.SHADERS=gpu.SHADERS=reconstructed
        matching={}
        for program,fixture in (('composite1','c1-6.txt'),('composite5','c5on-7.txt')):
            want=[selected_hash(p) for p in r.pair(program,options)]
            have=[selected_hash(p) for p in variants[0][program]]
            require(want==have,'Optical baseline differs beyond history protection: '+program)
            values=shlex.split((data/fixture).read_text(encoding='utf8').splitlines()[0])
            require(values[0]=='shaders' and len(values)==3,'Invalid saved fixture shader paths')
            actual=[selected_hash(Path(p)) for p in values[1:]]
            require(actual==[selected_hash(p) for p in variants[1][program]],
                    'The candidate does not match the native inputs: '+program)
            matching[program]=dict(reference=have,candidate=actual)
        compile_glsl.SHADERS=gpu.SHADERS=candidate
        def manifest(name,template,pair,count,slot_format,previous=None,capture=False):
            image=scratch/(name+'.raw');m=image.with_suffix('.txt')
            fields=['shaders {} {}'.format(*map(quote,pair)),'target {} {} RGBA16F {}'.format(W,H,quote(image))]
            if count==2:fields.append('color_target 1 1 '+slot_format)
            if capture:fields.append('capture_all')
            for line in template.read_text(encoding='utf8').splitlines():
                if not (line.startswith('texture ') or line.startswith('uniform ')):continue
                if previous is not None and line.startswith('texture "colortex12"'):
                    line='texture "colortex12" {} {} RGBA32F {}'.format(W,H,quote(previous))
                fields.append(line)
            write_text(m,'\n'.join(fields)+'\n')
            return m,image
        # A real prior baseline frame seeds valid RGB/depth for the moving pool.
        # Reuse exactly that input for both programs; the protected shader must reject it locally.
        prior,image=manifest('seed',data/'c5on-6.txt',variants[0]['composite5'],2,'RGBA32F',capture=True)
        r.call('--render',prior)
        valid_history=Path(str(image)+'.slot1')
        mask=data/'c1-6.raw.slot1'
        marker_pixels=[p[0]==1. for p in struct.iter_unpack('<4f',mask.read_bytes())]
        require(len(marker_pixels)==W*H,'Invalid saved R16F mask size')
        payload={}
        for stage,template,attachment,counts,previous in (
                ('composite1',data/'c1-6.txt','R16F',(1,2),None),
                ('composite5',data/'c5on-7.txt','RGBA32F',(2,2),valid_history)):
            expected=[]
            for i in (0,1):
                m,g=manifest(stage+'-ref'+str(i),template,variants[i][stage],counts[i],attachment,previous)
                r.call('--render',m);expected.append(g)
            first,second=(p.read_bytes() for p in expected)
            larger=0.;changed=0
            for moving,a,b in zip(marker_pixels,struct.iter_unpack('<4f',first),struct.iter_unpack('<4f',second)):
                require(all(math.isfinite(x) for x in (*a,*b)) and a[3]==b[3],'Invalid color or alpha')
                if a!=b:
                    require(stage=='composite5' and moving,'Paired output differed outside a moving contact')
                    changed+=1;larger=max(larger,*(abs(x-y) for x,y in zip(a[:3],b[:3])))
            require((changed==0) if stage=='composite1' else (changed>100),'Unexpected temporal readback '+stage)
            shots=[];samples=[[],[]];diff=[]
            for primary in (0,1):
                alternate=1-primary
                # Allocate both attachments once, then set each program's real draw count outside the query.
                m,g=manifest(stage+'-timer'+str(primary),template,variants[primary][stage],2,attachment,previous)
                timed=r.call('--time-render-pair',m,*variants[alternate][stage],counts[primary],counts[alternate])
                ns=timed['gpu_nanoseconds'];order=[primary,alternate,alternate,primary]*16
                require(len(ns)==64 and all(isinstance(n,int) and n>0 for n in ns),'Invalid timer samples')
                require(sha(g)==sha(expected[primary]),'Timed draw differs from untimed readback')
                for flag,n in zip(order,ns):samples[flag].append(n/1e6)
                for i in range(0,len(order),2):
                    group=dict(zip(order[i:i+2],ns[i:i+2]))
                    diff.append((group[1]-group[0])/1e6)
                shots.append(dict(order=order,nanoseconds=ns))
            payload[stage]=dict(baseline_ms=dist(samples[0]),protected_ms=dist(samples[1]),paired_delta_ms=dist(diff),
                                draw_counts=counts,ordered_runs=shots,changed_rgb_pixels=changed,alpha_exact=True,
                                max_rgb_delta=larger,untimed_rgba_sha256=[sha(p) for p in expected])
            print(stage,payload[stage]['paired_delta_ms'],flush=True)
        marker=sum(marker_pixels)
        require(0<marker<W*H,'Missing genuine contact mask')
        require(marker>=payload['composite5']['changed_rgb_pixels'],'History differences escaped the mask count')
        result=dict(ok=True,gl=r.gl,resolution=[W,H],reference_shader_sha256=digests[0],shader_sha256=digests[1],
                baseline_construction='Disable only the shared temporal contact guard; optional supplied reference matched in all selected stages.',
                selected_stage_sha256=matching,mask_sha256=sha(mask),valid_prior_rgba_sha256=sha(valid_history),marked_pixels=marker,results=payload,
                options=options,scope='Fixed 320 x 192 crop, same packed waterfall and rock-bank reflection as native temporal check. '
                'Real composite1/5 measured separately with GL_TIME_ELAPSED and resident textures; target masks match each variant. '
                'ABBA and BAAB interleaving, 8 warmup and 32 measured draws per program per run. Driver linking, uploads, feedback '
                'preparation, readback and CPU work excluded. A prior baseline composite5 creates valid history; both alternatives '
                'see that same history and the real phase-6 marker. Single scene, not whole-frame or 720p time.')
        with dest.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,allow_nan=False)
if __name__=='__main__':
    main()
