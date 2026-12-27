"""Time the production cloud-seam refinement on a fixed calm-lake crop."""
import argparse
import json
from pathlib import Path
from statistics import median
import tempfile

import validate_gpu_cloud_glint_clear as gap
from validate_gpu import quote, require, write_text


def time_pair(r, data, options, old, new):
    # Render real uninstrumented production variants. Reuse the resulting
    # input manifests for the timer queries, changing only the readback path.
    tex=[(n,image,'RGBA16F' if n=='colortex0' else gap.glints.FORMATS[n])
         for n,image in data['textures'].items()]
    u=data['uniforms']
    w,h=data['width'],data['height']
    outputs=[]
    variants=[]
    for tree in (old,new):
        digest=gap.bind(tree)
        pair=r.pair('composite1', options)
        pixels=r.render('Optical crop',pair,w,h,tex,u,storage='RGBA16F',optional=[n for n,_,_ in tex+u])
        outputs.append(pixels)
        variants.append((digest,pair,r.last_manifest,r.last_output))
    require(variants[0][0]!=variants[1][0], 'Identical shader trees')
    changed=0
    for row,other in zip(*outputs):
        for a,b in zip(row,other):
            require(a[3]==b[3],'Alpha changed')
            changed+=a[:3]!=b[:3]
    require(changed>30,'No visible correction in timed crop')
    # Each batch contains 16 warm-ups followed by 16 four-draw blocks.
    # Rotate which implementation owns the outside slots between batches.
    runs=[]
    all_times=[[],[]]
    deltas=[]
    for i,first in enumerate((0,1,1,0)):
        _,_,manifest,image=variants[first]
        spec=r.scratch/('pair-'+str(i)+'.txt')
        result_path=spec.with_suffix('.raw')
        src=manifest.read_text(encoding='utf8')
        require(src.count(quote(image))==1,'Missing frame output')
        write_text(spec,src.replace(quote(image),quote(result_path)))
        result=r.call('--time-render-pair',spec,*variants[1-first][1])
        ns=result['gpu_nanoseconds']
        require(len(ns)==64 and all(0<t<1.e9 for t in ns),'Invalid timer query')
        require(result_path.read_bytes()==image.read_bytes(),'Timed draw disagrees with ordinary rendering')
        order=(first,1-first,1-first,first)
        for j,t in enumerate(ns):all_times[order[j%4]].append(t/1.e6)
        for j in range(0,len(ns),4):
            outer=ns[j]+ns[j+3]
            inner=ns[j+1]+ns[j+2]
            deltas.append((1 if first==1 else -1)*(outer-inner)/2.e6)
        runs.append(dict(first=('previous','current')[first],gpu_ns=ns))
    def distribution(values):
        ordered=sorted(values)
        return dict(p10=ordered[len(values)//10],median=median(values),p90=ordered[9*len(values)//10])
    return dict(ok=True,shader_sha256=variants[1][0],baseline_sha256=variants[0][0],driver=r.gl,
                crop_px=[w,h],changed_rgb_pixels=changed,warmup_per_batch=16,
                previous_ms=distribution(all_times[0]),current_ms=distribution(all_times[1]),
                paired_delta_ms=distribution(deltas),batches=runs,
                scope='GL_TIME_ELAPSED, ABBA blocks with outer program reversed in batches 2 and 3. '
                      'Paired delta is current minus previous using two draws each per block. '
                      'Only composite1 over a fixed off-axis 14 degree solar gap crop at 720p pixel spacing. '
                      'RGBA16F scene and output, prebuilt water and cloud data, shared GPU. '
                      'Excludes geometry, capture, post effects and the game. Do not scale to full-frame FPS.')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',type=Path,help='Previous shaders folder, defaults to ad224d7 in local Git')
    ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',type=Path,required=True)
    args=ap.parse_args()
    out=args.report.resolve()
    require(not out.exists(),'Supply a new report path')
    gap.glints.FORMATS['shadowtex1']='R32F'
    with tempfile.TemporaryDirectory(prefix='seam-timer-',dir=out.parent) as tmp:
        r=gap.glints.quad.make_runner(Path(tmp))
        old=args.baseline
        if old is None:
            _,root=gap.o.archived_tree(Path(tmp),'ad224d7a0c467119a6c71ef7db0684d63bf131f0')
            old=root/'shaders'
        digest=gap.bind(args.shaders)
        scene=gap.make_scene(r)
        carry,owner=gap.chain.certify(r,scene.camera,scene.rgb,scene.raw,scene.tags)
        data,wet=gap.lake_inputs(scene,owner)
        for y,row in enumerate(wet):
            for x,is_water in enumerate(row):
                if not is_water:
                    data['textures']['colortex7'][y][x]=carry[y][x]
                    data['textures']['colortex8'][y][x]=owner[y][x]
        report=time_pair(r,data,scene.options,old,args.shaders)
        require(digest==gap.o.gpu.shader_digest()==report['shader_sha256'],'Shader tree changed')
        with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)
        print('PASS',report['previous_ms'],report['current_ms'],report['paired_delta_ms'])


if __name__=='__main__':
    main()
