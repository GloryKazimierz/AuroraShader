"""Track one frozen water reflection through consecutive sun elevations.

A 96 x 144 crop retains the angular resolution of a 720p perspective view.
Camera pitch follows the sun. The center ray meets a different part of the
same wave field at each degree. Adjacent changes include that spatial shift.
"""
from hashlib import sha256

from render_water_shore_breakup import bind
import solar_motion as motion
from solar_phases import sample
import validate_gpu as gpu
from validate_gpu import require


ANGLES = range(21,46)
KEYS = ('mean_red','clipped','peak_red','crest')


def changes(rows):
    # Red is measured after final in 8-bit codes. Clipping is a fraction.
    result = {}
    for key in KEYS:
        jumps = [(abs(y[key]-x[key]),x['angle'],y['angle']) for x,y in zip(rows,rows[1:])]
        peak,start,end = max(jumps)
        result[key] = dict(max_abs=peak,start=start,end=end)
    return result


def render(runner,vertex,tree,dest,label):
    digest = bind(tree)
    programs = motion.programs(runner,vertex,1)
    images,rows = [],[]
    for angle in ANGLES:
        img = motion.draw(runner,programs,angle,motion.TIMES[0])
        images.append(img)
        metrics = sample(img)
        peak = max(p[0] for row in img[12:-12] for p in row[16:-16])
        rows.append(dict(angle=angle,peak_red=peak,**metrics))
    require(bind(tree)==digest,'Shader inputs changed')
    path = dest/f'solar-sweep-{label}.png'
    motion.bench.png(path,[sum((img[y] for img in images),[]) for y in range(motion.H)])
    return dict(shader_sha256=digest,file=path.name,sha256=sha256(path.read_bytes()).hexdigest(),
                steps=changes(rows),rows=rows)


def compare(runner,trees,dest):
    current = gpu.SHADERS
    vertex = motion.crops.plane_vertex(runner)
    try:
        runs = {label:render(runner,vertex,tree,dest,label) for label,tree in trees.items()}
    finally:
        bind(current)
    result = dict(scope=__doc__,gl=runner.gl,size=[motion.W,motion.H],eye_m=motion.EYE,
                  fov_y=motion.FOV,full_height=720,display_region_xywh=[16,12,64,120],
                  seconds=motion.TIMES[0],**runs)
    if 'candidate' in runs:
        a,b = runs['baseline'],runs['candidate']
        require(a['shader_sha256']!=b['shader_sha256'],'Identical shader trees')
        rows = [dict(angle=x['angle'],**{k:y[k]-x[k] for k in KEYS}) for x,y in zip(a['rows'],b['rows'])]
        result['delta'] = dict(steps=changes(rows),rows=rows)
    return result
