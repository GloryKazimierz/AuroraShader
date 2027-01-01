"""Measure the isolated solar source in composite1 using frozen water records.

Follow the mirror direction at each elevation. Only light direction and
camera pitch vary between solar cases. Both builds and both states use
the same water at each pitch, including invalid, cave and stale-depth rows.
"""
import math

from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_glint_edge import fixture, W, H, OPTIONS


ANGLES = (3, 5, 8, 15, 25, 40, 65)


def expected_gain(degrees):
    t = min(1.,max(0.,(math.sin(math.radians(degrees))-.08)/.54))
    return .025+.975*t*t*(3.-2.*t)


def measure(runner, pairs, angle, moon):
    textures,u = fixture(angle,angle,False)
    if moon:
        u['sunPosition'] = ('sunPosition','f3',tuple(-v for v in u['shadowLightPosition'][2]))
    optional = set(u)|{name for name,_,_ in textures}
    native = next(img for name,img,_ in textures if name=='colortex0')
    direct,stats = {},{}
    for key,programs in pairs.items():
        samples = []
        for enabled,pair in enumerate(programs):
            required = {'colortex0'}
            if enabled:
                required.update(('colortex7','colortex8','depthtex0','shadowLightPosition','sunPosition'))
            image = runner.render('Solar elevation',pair,W,H,textures,list(u.values()),
                                  optional=optional-required)
            require(all(all(map(math.isfinite,p)) and p[3]==v[3]
                        for row,src in zip(image,native) for p,v in zip(row,src)),
                    'Non-finite result or lost alpha')
            samples.append(image)
        off,on = samples
        require(on[:3]==off[:3], 'Glint escaped the material, cave or depth guard')
        if key=='baseline':
            reference = off
        else:
            require(reference==off,'Changed disabled glint')
        delta = [v[c]-p[c] for row,src in zip(on,off) for v,p in zip(row,src) for c in range(3)]
        require(min(delta)>=0. and max(delta)>.0001,'Missing or negative direct response')
        direct[key] = delta
        stats[key] = dict(peak=max(delta),rgb_sum=math.fsum(delta))
    target = 1. if moon else expected_gain(angle)
    ratios = {metric:stats['candidate'][metric]/stats['baseline'][metric]
              for metric in ('peak','rgb_sum')}
    error = max(abs(b-target*a) for a,b in zip(direct['baseline'],direct['candidate']))
    require(all(abs(v-target)<2.e-5 for v in ratios.values())
            and error<2.e-5*max(1.,stats['baseline']['peak']),
            'Unexpected direct response '+str((angle,moon,ratios,target,error)))
    if target==1.:
        require(direct['baseline']==direct['candidate'],'Changed moon or daytime light')
    return dict(elevation_deg=angle,source='moon' if moon else 'sun',expected=target,
                ratios=ratios,max_channel_error=error,**stats)


def compare(runner,trees):
    current = gpu.SHADERS
    hashes,pairs = {},{}
    try:
        for key in ('baseline','candidate'):
            hashes[key] = bind(trees[key])
            pairs[key] = [runner.pair('composite1',dict(OPTIONS,WATER_CELESTIAL_GLINT=enabled))
                          for enabled in (0,1)]
        require(hashes['baseline']!=hashes['candidate'],'Compare distinct revisions')
        rows = [measure(runner,pairs,a,False) for a in ANGLES]
        rows.append(measure(runner,pairs,5,True))
        for key,digest in hashes.items():
            require(bind(trees[key])==digest,'Shader input changed')
    finally:
        bind(current)
    return dict(scope=__doc__,size=[W,H],draws=len(rows)*4,shader_sha256=hashes,
                exact_alpha=True,disabled_identical=True,rows=rows)
