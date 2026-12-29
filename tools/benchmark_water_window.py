"""Synthetic open-water sky, using the real composite and composite1 programs.
GL_TIME_ELAPSED excludes compilation, upload, readback, sky draws, deferred and
other passes. The sum of independent stage medians is not an in-game frame time.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
from statistics import median
import tempfile

import validate_gpu as gpu
from validate_gpu_water_window import opening, WINDOW
from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
from validate_gpu import require
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_transport import BASE_OPTIONS, FORMATS, tile_modes

def compare(timer, scene, options, hashes, roots):
    # The old tree never scheduled composite here. Run its original resolve
    # with -1 first, then prove the paired draws use equivalent inputs.
    w, h = scene['width'], scene['height']
    timer.draws = []
    def draw(inputs, label):
        uniforms = scene['uniforms']
        textures = [(key,img,FORMATS[key]) for key,img in inputs.items()]
        return timer.render(label, timer.pair('composite1', options), w, h, textures, uniforms,
                            optional=[n for n,_,_ in textures+uniforms])
    require(bind(roots['baseline']) == hashes['baseline'], 'Baseline changed')
    archived = dict(scene['textures'], colortex9=[[(-1.,0.,0.,1.)]*w for _ in range(h)])
    original = draw(archived,'archived clear sky')
    require(original == scene['textures']['colortex0'], 'Unexpected baseline sky response')
    require(bind(roots['candidate']) == hashes['candidate'], 'Candidate changed')
    common = prepare_tiles(timer,scene,options)
    require(len(timer.draws)==2, 'Expected one real tile producer')
    producer = timer.draws[-1]
    bounds = common['colortex11']
    require(len(bounds)==h//8 and len(bounds[0])==w//8 and
            all(0.<p[0]<=p[1]<64. and p[2:]==(1.,-1.) for row in bounds for p in row),
            'Incomplete clear-sky coverage')
    draws = {}
    for key,tree in roots.items():
        require(bind(tree)==hashes[key], 'Shader tree changed')
        frame = draw(common,key)
        draws[key] = (*timer.draws[-1], timer.sources)
        if key=='baseline':
            require(frame==original, 'Common marker or tile changed baseline')
    require(all(a[3]==b[3] and all(map(math.isfinite,b))
                for r,s in zip(original,frame) for a,b in zip(r,s)), 'Nonfinite result or alpha changed')
    changed = sum(a!=b for r,s in zip(original,frame) for a,b in zip(r,s))
    require(0<changed<w*h, 'Expected both refracted and retained pixels')

    # Standalone tile batches bracket the paired resolve measurements.
    runs = [timer.measure(*producer,0)]
    resolve = measure(timer,draws,'window')
    runs.append(timer.measure(*producer,1))
    tile_ns = sorted(v for batch in runs for v in batch)
    tiles = dict(median_us=median(tile_ns)/1000,p10_us=tile_ns[4]/1000,p90_us=tile_ns[44]/1000,
                 batches_gpu_ns=runs, viewport=[w//8,h//8], timed_readbacks_match=True)
    med = resolve['summary']
    delta = med['candidate']['median_us'] - med['baseline']['median_us']
    require(hashes=={k:bind(t) for k,t in roots.items()}, 'Input tree changed')
    return dict(ok=True, scope=__doc__, graphics=timer.gl, build=timer.build, trees=hashes,
                viewport=[w,h], options=options, resolved_pixels=changed,
                paired_inputs='Same -2 marker and candidate tiles. Archived -1 result verified identical.',
                timing='Two 25-query producer batches, 6 warmups each. Paired ABBA then BAAB resolves, '
                       '16 warmups per run and 64 timed queries per revision.',
                composite1=resolve, candidate_composite=tiles, resolve_delta_us=delta,
                sum_of_stage_median_deltas_us=delta+tiles['median_us'])


def main(timer=CaptureTimer):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--width', type=int, default=640)
    parser.add_argument('--height', type=int, default=360)
    parser.add_argument('--fov', type=float, default=70.)
    parser.add_argument('--cxx', default=shutil.which('g++'))
    args=parser.parse_args()
    out=args.report.resolve()
    require(not out.exists() and gpu.SHADERS not in out.parents, 'Use a fresh report outside the pack')
    roots={'baseline':args.baseline, 'candidate':gpu.SHADERS}
    w,h=args.width,args.height
    require(32<=w<=1920 and 32<=h<=1080 and w*h<=1280*720 and 40.<=args.fov<=110.,
            'Use a 32+ pixel viewport up to 921600 pixels and a vertical FOV of 40 to 110 degrees')
    scene=opening(w,h,1.,args.fov)
    options=dict(BASE_OPTIONS,**WINDOW)
    require(tile_modes(options)==(False, True), 'Expected only the underwater tile producer')
    hashes={k:bind(t) for k,t in roots.items()}
    require(len(set(hashes.values()))==2 and (roots['candidate']/'lib'/'water_sky_transmission.glsl').is_file(),
            'Need distinct archived and window shader trees')
    require(scene['textures']['colortex9'][0][0][0]==-2., 'Missing clear-sky marker')
    require(args.cxx, 'Supply the native compiler with --cxx')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='window-timer-') as folder:
        report=compare(timer(Path(folder),args.cxx),scene,options,hashes,roots)
    report.update(vertical_fov=args.fov,immersion_m=1.,shader_sha256=hashes['candidate'])
    with out.open('x',encoding='utf8',newline='\n') as stream:
        json.dump(report,stream,indent=2,allow_nan=False)
        stream.write('\n')
    print(out,report['composite1']['summary'],flush=True)
    print('Tile median us',report['candidate_composite']['median_us'],
          'Sum of stage median deltas us',report['sum_of_stage_median_deltas_us'],flush=True)


if __name__=='__main__':
    main()
