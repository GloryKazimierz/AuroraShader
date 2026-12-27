"""Reproduce release cloud-reflection checks in a fresh local output directory.

Windows requires the same Python and C++/OpenGL toolchain used by validate_gpu.py.
Run from a normal clone: python -B tools/validate_gpu_cloud_suite.py --out ../cloud-results
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys


CASES=(
    ('portable','validate_gpu_cloud_reflection.py',True,()),
    ('native_fallback','validate_gpu_cloud_quad.py',True,()),
    ('lake_720','validate_gpu_cloud_cells_optics.py',True,('--height','720','--angle','8')),
    ('lake_1080','validate_gpu_cloud_cells_optics.py',True,('--height','1080','--angle','14','--alpha','0.65')),
    ('early_glass','validate_gpu_cloud_early_cover.py',False,()),
    ('pixel_coverage','validate_cloud_cell_resolution.py',False,()),
    ('angles','validate_gpu_cloud_angles.py',False,()),
    ('glints','validate_gpu_cloud_glints.py',False,()),
)


def main():
    folder=Path(__file__).resolve().parent
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=folder.parent/'shaders')
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--jobs',type=int,default=1,choices=(1,2,3),help='Independent native correctness runs; do not combine with GPU timing')
    args=parser.parse_args()
    dest=args.out.resolve();dest.mkdir(parents=False,exist_ok=False)
    def check(config):
        name,script,has_plate,extra=config
        target=dest/(name+'.json')
        cmd=[sys.executable,'-B',str(folder/script),'--shaders',str(args.shaders.resolve()),'--report',str(target)]
        if has_plate:cmd.extend(('--plate',str(dest/(name+'.png'))))
        print('Checking '+name,flush=True)
        subprocess.run(cmd+list(extra),check=True)
        return name,json.loads(target.read_text(encoding='utf8'))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results=dict(pool.map(check,CASES))
    hashes={r['shader_sha256'] for r in results.values()}
    if len(hashes)!=1:raise RuntimeError('Shader tree changed during the test suite')
    lines=['# Reflections of native clouds','',
           'Linear HDR water from native OpenGL draws. Off-axis crops retain the listed display pixel spacing. A second camera independently rasterizes the same cloud geometry at the reflected viewpoint.',
           '', '| Display and cloud | Screen observations, true / false | Full-pixel reference, true / false | Native cells, true / false |',
           '| --- | ---: | ---: | ---: |']
    for name in ('lake_720','lake_1080'):
        case=results[name]['case']
        counts=[]
        for kind in ('screen','full_pixel_reference','native'):
            sample=case['results'][kind]
            counts.append(str(sample['accepted']-sample['false_cloud'])+' / '+str(sample['false_cloud']))
        w,h=case['display'];angle=case['elevation_deg'];alpha=case['cloud_source_alpha']
        lines.append('| '+str(w)+' × '+str(h)+', '+str(angle)+'°, opacity '+str(alpha)+' | '+' | '.join(counts)+' |')
    overlay=results['early_glass'];coverage=results['pixel_coverage'];q=results['native_fallback']
    glint=results['glints']['cases'][0]
    views=results['angles']['cases']
    lines+=['',f"Direct light was attenuated on {glint['changed']} water pixels. "
                f"Their mirrored direction pointed to a gap in {glint['mirror_gap']} cases.",
            '',f"The yawed camera checked {sum(v.get('full_pixel',0) or 0 for v in views)} full-pixel flags.",
            '','The full-pixel column uses the same published native shader with only the measured-cell return disabled. '
             'The public settings are Off (0), Screen observations (1), and Native cloud cells (2).',
            '',f"Early glass blocked {overlay['blocked_after_losing_early_source']} of {overlay['tested_receiver_rays']} sampled reflections. "
            f"The independent geometry check evaluated {sum(row['full_pixel_source'] for row in coverage['cases'])} full-pixel flags.",
            '',f"The independent virtual camera saw {q['mirror_pixels_changed_by_slit']} pixels change at the narrow slit. "
            'Large nonstandard cloud faces are evaluated by the native full-pixel fallback.',
            '', 'These are finite planar native cloud meshes over an analytic calm-water G-buffer. A real game run, offscreen blockers and other GPUs are outside this optical fixture.']
    (dest/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    payload=dict(ok=True,shader_sha256=hashes.pop(),mode_values={'Off':0,'Screen observations':1,'Native cells':2},
                 files={name:name+'.json' for name in results},table='RESULTS.md')
    (dest/'summary.json').write_text(json.dumps(payload,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
