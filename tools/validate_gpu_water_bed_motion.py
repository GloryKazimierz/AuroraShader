"""Check stepped refraction while moving over a stationary underwater ledge.

All scenes are analytic. GPU timer queries cover only composite1 on identical
320x192 inputs. No Minecraft frame time or in-game camera path is measured.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import tempfile

import bed_fixture as bed
from bed_fixture import expected_hit
from benchmark_water_current import CaptureTimer, measure
from render_water_bench import display_rows, finite_image, png
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_stepped import FORMATS, OPTIONS, prepare_tiles, trace
from validate_iris_water_patch import archived_tree


REFERENCE = '97eb49ba2d7e06a5d28f178165c101df80ff13b7'


def _totals():
    return dict(hits=0, weight=0., cross_weight=0., hidden_rejected=0, wrong_face=0,
                max_path_error_m=0., pixel_mismatches=0, max_pixel_error=0., mixed_taps=0,
                squared_delta=0., cross_squared_delta=0., jumps_05=0, jumps_09=0)


def _sample(row, actual, ideal, faces, hidden, cross):
    """Return confidence and whether the analytic bilinear footprint crosses a face."""
    px, py, length, weight = actual
    if weight < 0.:
        if tuple(actual) != (-1.,)*4:
            raise ValueError('Malformed miss')
        row['hidden_rejected'] += int(hidden)
        return 0., False
    if not (0. < weight <= 1. and 0. < length < 64. and px in range(1,159) and py in range(1,95)):
        raise ValueError('Malformed hit')
    i, j = int(px), int(py)
    row['hits'] += 1
    row['weight'] += weight
    if cross:
        row['cross_weight'] += weight
    row['wrong_face'] += int(not ideal['visible'] or faces[j][i] != ideal['face'])
    row['max_path_error_m'] = max(row['max_path_error_m'], abs(length-ideal['length']))
    # Keep the exact count and the distance to the reported pixel's closed box.
    u, v = ideal['screen']
    if (i,j) != ideal['pixel']:
        row['pixel_mismatches'] += 1
        row['max_pixel_error'] = max(row['max_pixel_error'], i-u, u-i-1., j-v, v-j-1.)
    ii = i-1 if u < i+.5 else i+1
    jj = j-1 if v < j+.5 else j+1
    mixed = any(faces[y][x] != ideal['face'] for x in (i,ii) for y in (j,jj))
    row['mixed_taps'] += int(mixed)
    return weight, mixed


class MotionStats:
    """Compare two trace readbacks on the same 160x96, 42 degree, flat-water path.

    Sources use [16,144) x [12,72). Validate all rays there, including misses.
    Temporal pairs additionally need two visible, inset hits on the same true
    receiver, with no change of the same-ray face. No GPU-dependent selection.
    """
    def __init__(self, near):
        self.stats = dict(near=near, frames=0, rays=0, hidden=0, pairs=0, cross_pairs=0,
                          new_hits=0, lost_hits=0, new_mixed_taps=0,
                          baseline=_totals(), candidate=_totals())
        self.previous = {}

    def add(self, scene, baseline, candidate, *, frames=None):
        result = self.stats
        frame = result['frames']
        if (frame >= 33 or scene['near_shelf'] != result['near']
                or abs(scene['bed'][0]-(4.64-.02*frame)) > 1e-7
                or (scene['width'],scene['height']) != (160,96)
                or abs(scene['up'][2]-math.sin(math.radians(42.))) > 1e-6
                or any(len(a) != 96 or any(len(row) != 160 for row in a) for a in (baseline,candidate))):
            raise ValueError('Unexpected camera path or image dimensions')
        faces = scene['faces']
        before, after = result['baseline'], result['candidate']
        current = {}
        for y in range(12,72):
            for x in range(16,144):
                ideal = expected_hit(scene,x,y)
                key = faces[y][x], ideal['face']
                cross = key[0] != key[1]
                hidden = ideal['on_screen'] and not ideal['visible']
                result['hidden'] += int(hidden)
                first, _ = _sample(before,baseline[y][x],ideal,faces,hidden,cross)
                second, mixed = _sample(after,candidate[y][x],ideal,faces,hidden,cross)
                if first == 0. and second > 0.:
                    result['new_hits'] += 1
                    result['new_mixed_taps'] += int(mixed)
                if first > 0. and second == 0.:
                    result['lost_hits'] += 1
                u,v = ideal['screen']
                if not (ideal['visible'] and 10. <= u <= 150. and 10. <= v <= 86.):
                    continue
                colours = () if frames is None else tuple(frames[n][y][x][:3] for n in ('baseline','candidate'))
                current[x,y] = (key,first,second,colours)
                prior = self.previous.get((x,y))
                if not prior or prior[0] != key:
                    continue
                for row,prev,now in zip((before,after),prior[3],colours):
                    row['hdr_squared_delta'] = row.get('hdr_squared_delta',0.) + sum((a-b)**2 for a,b in zip(prev,now))
                result['pairs'] += 1
                result['cross_pairs'] += int(cross)
                for row, delta in ((before,abs(first-prior[1])),(after,abs(second-prior[2]))):
                    row['squared_delta'] += delta*delta
                    row['jumps_05'] += int(delta > .5)
                    row['jumps_09'] += int(delta > .9)
                    if cross:
                        row['cross_squared_delta'] += delta*delta
        self.previous = current
        result['rays'] += 128*60
        result['frames'] += 1

    def finish(self):
        s = self.stats
        if s['frames'] != 33 or not s['pairs'] or not s['cross_pairs']:
            raise ValueError('Incomplete terrace motion sequence')
        for row in (s['baseline'],s['candidate']):
            if 'hdr_squared_delta' in row:
                row['hdr_energy'] = row['hdr_squared_delta']/(3*s['pairs'])
            row['energy'] = row['squared_delta']/s['pairs']
            row['cross_energy'] = row['cross_squared_delta']/s['cross_pairs']
        return s


def resolve_pair(runner, scene, tex, trees, *, timing=False):
    frames, draws = {}, {}
    inputs = [(name,data,FORMATS[name]) for name,data in tex.items()]
    optional = list(tex) + [u[0] for u in scene['uniforms']]
    for label, tree in trees.items():
        bind(tree)
        pair = runner.pair('composite1',dict(OPTIONS,WATER_REFRACTION=4))
        image = runner.render(label,pair,scene['width'],scene['height'],inputs,scene['uniforms'],
                              storage='RGBA16F',optional=optional)
        require(finite_image(image),'Non-finite water composite')
        draws[label] = (*runner.draws[-1],runner.sources)
        frames[label] = image
    delta = 0
    for row,col in zip(frames['baseline'],frames['candidate']):
        for a,b in zip(row,col):
            require(a[3] == b[3],'Alpha changed')
            delta += a != b
    if timing:
        require(delta>0,'No change in the timing scene')
        return dict(changed_hdr=delta,timing=measure(runner,draws,'terrace-motion'))
    return frames


def timing_scene(runner,trees):
    # Use the same benchmark as the original stepped release, now mode 4 vs 4.
    sc = bed.terrace_scene(320,192,pitch=42.,waves=.07)
    tex = prepare_tiles(runner,sc,dict(WATER_REFRACTION=4))
    result = resolve_pair(runner,sc,tex,trees,timing=True)
    print('Composite1',result['timing']['summary'],flush=True)
    return result


def flat_materials(scene):
    # Constant colour per face isolates the bend at the ledge. A moving
    # checkerboard would inject unrelated texture aliasing into this test.
    colors = {'deep':(.055,.24,.61), 'wall':(.96,.24,.07), 'shelf':(.76,.74,.18)}
    tex = scene['textures']
    for y,row in enumerate(scene['faces']):
        for x,face in enumerate(row):
            rgb = tuple(map(gpu.half,colors[face]))
            tex['colortex5'][y][x] = rgb+(1.,)
            alpha = tex['colortex0'][y][x][3]
            tex['colortex0'][y][x] = tuple(.55*w+.45*b for w,b in zip((.045,.11,.13),rgb))+(alpha,)


def draw_sheet(runner, frames):
    # One final draw per variant keeps the comparison on the production
    # display path. File rows start at the top, while the oracle counts up.
    images = []
    for key in ('baseline','candidate'):
        frame = runner.render('display',runner.pair('final'),160,96,[('colortex0',frames[key],'RGBA16F')])
        require(finite_image(frame),'Invalid display colour')
        images.append(display_rows(frame))
    return [a+b for a,b in zip(*images)]


def sequence(runner, trees, dest, near, *, track=None):
    metrics = MotionStats(near)
    sheet = []
    for i in range(33):
        sc = bed.terrace_scene(pitch=42.,step=4.64-.02*i,near_shelf=near)
        if not near:
            flat_materials(sc)
        tex = prepare_tiles(runner,sc,dict(WATER_REFRACTION=4))
        traces = []
        for tree in trees.values():
            bind(tree)
            traces.append(trace(runner,sc,4,tex))
        if track is not None:
            track.append([image[36][50] for image in traces])
        frames = None
        if not near:
            frames = resolve_pair(runner,sc,tex,trees)
            sheet.extend(draw_sheet(runner,frames))
        metrics.add(sc,*traces,frames=frames)
        if i%8 == 0:
            print('Near shelf' if near else 'Visible wall',i,flush=True)
    result = metrics.finish()
    if not near:
        image = dest/'water-bed-motion.png'
        png(image,sheet)
        result['sheet_sha256'] = sha256(image.read_bytes()).hexdigest()
    print(result,flush=True)
    return result


def check_motion(result):
    near = result['near']
    before,after = result['baseline'],result['candidate']
    require(result['pairs'] == (220918 if near else 223652),'Wrong camera path')
    require(result['hidden'] == (19064 if near else 0),'Incorrect hidden control')
    require(result['new_hits']>2000 and not result['lost_hits'],'Lost or missing hits')
    for row in (before,after):
        require(row['hidden_rejected']==result['hidden'] and not row['wrong_face'],'Visibility leak')
        require(not row['mixed_taps'] and not row['pixel_mismatches'],'Mixed face or wrong pixel')
        require(row['max_path_error_m']<.0005,'Bad optical path length')
    require(after['weight']>.95*before['weight'] and after['cross_weight']>.90*before['cross_weight'],
            'Reduced flicker by suppressing too much refraction')
    for key in ('energy','cross_energy','jumps_05','jumps_09'):
        require(after[key]<before[key], 'No improvement in '+key)
    if not near:
        require(after['hdr_energy'] < before['hdr_energy'],'Final water colour less stable')


def roll_quarter(scene):
    # (x,y,z) -> (y,-x,z). Only the focal entries change in P and inverse P.
    uniforms = []
    for name,kind,value in scene['uniforms']:
        if name in ('gbufferProjection','gbufferProjectionInverse'):
            m = list(value)
            m[0],m[5] = m[5],m[0]
            uniforms.append((name,kind,m))
    up = scene['up']
    up = (up[1],-up[0],up[2])
    textures = {k:[list(row) for row in reversed(list(zip(*image)))]
                for k,image in scene['textures'].items()}
    for key,offset in (('colortex1',1.),('colortex7',0.)):
        textures[key] = [[(y,offset-x,z,a) for x,y,z,a in row] for row in textures[key]]
    return dict(width=scene["height"],height=scene["width"],textures=textures,up=up,
                  uniforms=uniforms+[('upPosition','f3',up)])


def side_probe(runner):
    """Rotate the depth fixture clockwise, preserving the same physical ray."""
    scene = bed.terrace_scene(pitch=42.,step=5.73)
    oracle = bed.expected_hit(scene,80,55)
    require(not oracle['supported'] and oracle['pixel']==(80,50),'Expected an off-centre witness')
    rolled = roll_quarter(scene)
    results = {}
    for axis,sc,source,target,broken,control in (
        ('y',scene,(80,55),(80,50),(80,52),(84,55)),
        ('x',rolled,(55,79),(50,79),(52,79),(55,75))):
        tex = prepare_tiles(runner,sc,dict(WATER_REFRACTION=4))
        before = trace(runner,sc,4,tex)
        x,y = source
        hit = before[y][x]
        require(hit[:2]==target and abs(hit[2]-oracle['length'])<.0005 and 0.<hit[3]<1.,
                'Wrong receiver after roll '+axis)
        # Freeze the tile proof. Only the shifted footprint reads this outer texel.
        i,j = broken
        tex['colortex5'][j][i] = tex['colortex5'][j][i][:3]+(0.,)
        after = trace(runner,sc,4,tex)
        u,v = control
        require(after[y][x]==(-1.,)*4 and before[v][u][3]>0. and before[v][u]==after[v][u],
                'Missing shifted-footprint rejection or lost control '+axis)
        results[axis] = dict(source=source,hit=hit,broken=broken,rejected=True,unchanged=control)
    require(abs(results['x']['hit'][3]-results['y']['hit'][3])<.002,'Roll changed support')
    return results


def probes(runner,trees):
    cases = []
    for pitch,step,y in [(42.,5.71,55),(42.,5.73,55),(42.,5.85,55),
                         (41.9,5.72,55),(42.,5.72,55),(42.1,5.72,55),(42.6,5.72,55),
                         (42.,5.49,53),(42.,5.505,53)]:
        scene = bed.terrace_scene(pitch=pitch,step=step)
        tex = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
        expected = expected_hit(scene,80,y)
        entry = dict(pitch=pitch,step=step,source=[80,y],target=expected['screen'])
        for label,tree in trees.items():
            bind(tree)
            hit = trace(runner,scene,4,tex)[y][80]
            if hit[3]>0.:
                require(hit[:2]==expected['pixel'] and abs(hit[2]-expected['length'])<.0005,
                        'Different receiver at the ledge')
            entry[label] = max(0.,hit[3])
        cases.append(entry)
    print(cases,flush=True)
    for start,stop in ((0,2),(3,6)):
        subset = cases[start:stop]
        require(subset[0]['baseline']==1. and subset[1]['baseline']==0.,'Missing control failure')
        require(all(c['candidate']>0. for c in subset),'Lost supported taps')
        require(abs(subset[0]['candidate']-subset[1]['candidate'])<.3,'Abrupt loss of support')
        require(cases[stop]['candidate']==0.,'Mixed taps accepted')
    require(min(c['candidate'] for c in cases[7:])>.85,'Planar boundary lost weight')
    return cases


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    original = gpu.shader_digest()
    require(not dest.exists() and current not in dest.parents,'Choose a fresh directory outside shaders')
    dest.mkdir()
    results = dict(shader_sha256=original,reference_commit=REFERENCE,scope=__doc__)
    try:
        with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-bed-motion-') as temp:
            work = Path(temp)
            commit,base = archived_tree(work,REFERENCE)
            require(commit==REFERENCE,'Wrong baseline')
            trees = dict(baseline=base/'shaders',candidate=current)
            results['reference_sha256'] = bind(trees['baseline'])
            bind(current)
            runner = timer(work,args.cxx)
            runner.draws = []
            results['quarter_turn'] = side_probe(runner)
            results['probes'] = probes(runner,trees)
            results['motion'] = [sequence(runner,trees,dest,near) for near in (False,True)]
            for result in results['motion']:
                check_motion(result)
            results['checker'] = timing_scene(runner,trees)
            results['graphics'] = runner.gl
    finally:
        bind(current)
    require(gpu.shader_digest()==original,'Shader tree changed')
    results['ok'] = True
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as f:
        json.dump(results,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
