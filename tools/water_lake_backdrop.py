"""Isolate the light map's dry floor from the finite water footprint."""
from collections import Counter

from validate_gpu import require
from validate_gpu_water_horizon_shadow import make_scene
from validate_gpu_water_lake_extent import FLAT, WAVE, classify, counts, draw, view


def evidence(scene,short,wide):
    """Count geometry agreement only on changed pixels, with bottom-up coordinates."""
    delta = counts(scene,short,wide)
    reasons,region = Counter(),Counter()
    xs,ys = [],[]
    for y,row in enumerate(short):
        for x,pixel in enumerate(row):
            if pixel==wide[y][x]:
                continue
            xs.append(x)
            ys.append(y)
            ref = classify(scene,x,y)
            if ref['reliable']:
                region['inside' if ref['physical_inside'] else 'outside'] += 1
            else:
                reasons[ref['reason']] += 1
    require(len(xs)==sum(delta.values()),'Changed pixel count mismatch')
    return dict(**delta,changed=len(xs),left=sum(x<96 for x in xs),
                right=sum(x>=96 for x in xs),bounds_xyxy=[min(xs),min(ys),max(xs),max(ys)] if xs else None,
                inside=region['inside'],outside=region['outside'],
                ambiguous=sum(reasons.values()),reasons=dict(reasons))


def run(runner):
    """Only vary the shadow fixture. The eye and camera W1 stay fixed."""
    source,light = make_scene(runner)
    waves = view(runner,source,19.5,16.5)
    short = draw(runner,waves,light,WAVE)
    del light
    flat = view(runner,source,19.5,None)
    native = flat['textures']['colortex0']
    banks = []
    for z,expected in ((-10,[False,True]),(-14,[True,True]),(-4,[False,False])):
        _,light = make_scene(runner,bounds=(-6,6,z,5),wide_floor=True)
        require(light[2][0]=='shadowtex1','Expected opaque light depth')
        if z==-10:
            floor = light[2][1]
            delta = evidence(waves,short,draw(runner,waves,light,WAVE))
        else:
            require(light[2][1]==floor,'Moving the bank also changed opaque light depth')
        frame = draw(runner,flat,light,FLAT)
        reflected = [frame[y][96]!=native[y][96] for y in (53,60)]
        require(reflected==expected,f'Unexpected bank visibility at {z}: {reflected}')
        banks.append(dict(far_z=z,reflected=reflected))
        del light
    return dict(elevation=19.5,probes=[[96,53],[96,60]],banks=banks,
                fixed_opaque_depth=True,wave_seconds=16.5,short_to_wide=delta)
