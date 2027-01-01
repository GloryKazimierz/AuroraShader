"""Joint wet-weather check for the XY and depth fades.

Use the same camera sweep as validate_gpu_shadow_edge. Debug 5 displays
geometric visibility. A cloudy sky separately controls the deferred direct
light and its reported fraction in the water optics input.
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_capture import DEFERRED_TARGETS
import validate_gpu_shadow_edge as edge


class Rain:
    def __init__(self,runner,strength):
        self.runner = runner
        self.pair = runner.pair
        self.strength = strength

    def render(self,label,pair,w,h,textures,u,**options):
        # Do not replace shader code. Supply weather and control the
        # projection exactly as in the ordinary clear-sky edge fixture.
        values = [(k,kind,(self.strength,) if k=='rainStrength' else v) for k,kind,v in u]
        if not options['extra_targets']:
            return self.runner.render(label,pair,w,h,textures,values,**options)
        extra = [('isEyeInWater','i1',(0,)),('blindness','f1',(0.,)),('darknessFactor','f1',(0.,))]
        textures = textures+[('colortex8',[[(0.,0.,0.,0.)]*w]*h,'RGBA8')]
        options.update(extra_targets=DEFERRED_TARGETS,capture_all=True,
                       optional=options['optional']-{'rainStrength','hasSkylight','colortex8'})
        color = self.runner.render(label,pair,w,h,textures,values+extra,**options)
        data = Path(str(self.runner.last_output)+'.slot5').read_bytes()
        require(len(data)==16*w*h,'Missing direct fraction')
        self.fraction = [p[0] for p in struct.iter_unpack('<4f',data)]
        return color


def test(runner,tree):
    cases = []
    tex = edge.data('dark')
    for axis,mode in (('x',0),('y',1),('xy',2),('z',3)):
        for amount in (0.,.5,1.):
            proxy = Rain(runner,amount)
            debug,frame = [edge.draw(proxy,tree,axis,mode,i,tex,WATER_OPTICS=1,
                                     IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_STYLE=1) for i in (5,0)]
            if not amount:
                dry = debug
            require(debug==dry,'Rain changed debug visibility')
            weight = 1.-.8*amount*amount*(3.-2.*amount)
            peak = fraction_error = 0.
            for y,row in enumerate(frame):
                for i,pixel in enumerate(row):
                    direct = .55*weight*debug[y][i][0] if y==0 else 0.
                    factor = .65+direct if y<2 else 1.
                    expected = direct/factor if y<3 else -1.
                    observed = proxy.fraction[y*edge.W+i]
                    fraction_error = max(fraction_error,abs(observed-expected)/gpu.half_ulp(expected))
                    require(pixel[3]==edge.SCENE[3],'Alpha changed')
                    peak = max(peak,max(abs(pixel[c]-factor*edge.SCENE[c]) for c in range(3)))
            require(peak<2e-6 and fraction_error<=1.,'Mismatch between visibility, lighting and snapshot')
            cases.append(dict(axis=axis,filter=mode,rain=amount,direct_scale=weight,peak_rgb_error=peak,
                              max_fraction_half_ulp=fraction_error,debug_exact=True))
    return cases


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    output = args.report.resolve()
    current = gpu.SHADERS
    require(not output.exists() and current not in output.parents and args.shaders.resolve() not in output.parents,
            'Choose a fresh report outside shaders')
    try:
        digest = bind(args.shaders)
        with TemporaryDirectory(dir=output.parent,prefix='shadow-rain-') as tmp:
            with sequence(Path(tmp),args.cxx) as runner:
                rows = test(runner,args.shaders)
                result = dict(ok=True,scope=__doc__,shader_sha256=digest,gl=runner.gl,size=[edge.W,edge.H],cases=rows)
        require(bind(args.shaders)==digest,'Shader input changed')
    finally:
        bind(current)
    gpu.write_text(output,json.dumps(result,allow_nan=False,indent=2)+'\n')


if __name__=='__main__':
    main()
