"""Measure continuity of the production aurora reflection response to a controlled optical tilt."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import compile_glsl
import validate_gpu
from validate_gpu import Runner, require
from validate_gpu_ribbon_filter import AngularPatch, SAMPLES, scene_for
from validate_gpu_water_aurora_reflection import OPTIONS
from validate_gpu_water_transport import FORMATS, render_resolve
from render_water_bench import draw_text, png

INJECTED_ENTRY = """
uniform float controlledTilt;
void main() {
    ivec2 p = ivec2(gl_FragCoord.xy), size = textureSize(colortex0,0);
    vec4 native = texelFetch(colortex0,p,0), captured = texelFetch(colortex7,p,0);
    vec3 view;
    if (!waterTraceUnproject(p,captured.a,size,view)) { color=native; return; }
    vec3 eye = normalize(-view);
    vec3 ray = reflect(-eye,normalize(captured.xyz));
    float c = cos(controlledTilt), s = sin(controlledTilt);
    vec3 reflected = vec3(c*ray.x+s*ray.z, ray.y, -s*ray.x+c*ray.z);
    vec3 normal = controlledTilt == 0.0 ? vec3(0.0) : normalize(eye+reflected);
    color = vec4(resolveWaterOptics(native.rgb,p,size,normal),native.a);
}
"""

def pixels(rgb):
    return [rgb[y][x][:3] for x,y in SAMPLES]


def largest(a,b):
    return max(abs(x-y) for ra,rb in zip(pixels(a),pixels(b)) for x,y in zip(ra,rb))


def draw(runner, scene, tilt, filter_on):
    # The controlled view-space tilt isolates the resolver from the separate
    # contact/capture test. All surrounding optics, visibility and filter guards are real.
    options=dict(OPTIONS,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_STYLE=1,
                 WATER_IMPACT_RIPPLES=1,WATER_FOAM=0,WATER_IMPACT_FOAM=0,
                 WATER_AURORA_REFLECTION=1,WATER_AURORA_FILTER=filter_on)
    source = compile_glsl.expand(compile_glsl.SHADERS/'composite1.fsh')
    source = source[:source.index('void main()')] + INJECTED_ENTRY
    pair=runner.pair('composite1',options,source)
    textures=[(key,img,FORMATS[key]) for key,img in scene['textures'].items()]
    uniforms=scene['uniforms']+[('controlledTilt','f1',(tilt,))]
    return runner.render('Iris ripple angular footprint',pair,scene['width'],scene['height'],textures,uniforms,
                         optional=[key for key,_,_ in textures]+[key for key,_,_ in scene['uniforms']])


def error_plate(path, examples):
    # Both columns use the same linear peak-channel-error scale. Rows are GPU frames.
    scale = 4
    width = 65*scale
    height = 49*scale
    rows = [[(12,16,23)]*(2*width+12) for _ in range(2*(height+25)+22)]
    for i,(azimuth,base,original,corrected) in enumerate(examples):
        top=8+i*(height+25)
        for j,(image,label) in enumerate(((original,"POINT SWITCH"),(corrected,"ROTATED FOOTPRINT"))):
            left=4+j*(width+4)
            draw_text(rows,left,top,f"{azimuth:.0f} DEG  {label}")
            for y,scan in enumerate(image):
                for x,point in enumerate(scan):
                    delta=max(abs(a-b) for a,b in zip(point[:3],base[y][x][:3]))
                    level=min(1.0,delta/.010)
                    color=(round(250*level),round(190*level),round(90*level))
                    py=top+13+(len(image)-1-y)*scale
                    for dy in range(scale):
                        rows[py+dy][left+x*scale:left+(x+1)*scale]=[color]*scale
    draw_text(rows,4,len(rows)-14,"SAME RGB ERROR SCALE   BLACK 0   GOLD 0.010   TILT +0.00001 RAD")
    png(path,rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--plate',type=Path)
    args=parser.parse_args()
    compile_glsl.SHADERS=validate_gpu.SHADERS=args.shaders.resolve()
    compile_glsl.expand.cache_clear()
    target=args.report.resolve()
    require(target.parent.is_dir() and not target.exists(),'Select a fresh report')
    before=validate_gpu.shader_digest()
    measurements=[]
    examples=[]
    if args.plate: require(args.plate.parent.is_dir() and not args.plate.exists(),"Select a fresh plate")
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='ripple-angular-') as scratch:
        runner=Runner(Path(scratch),args.cxx)
        for azimuth, phase in ((55.,.23),(45.,.46)):
            scene=scene_for(azimuth,AngularPatch(azimuth,12.,3.,phase))
            base=draw(runner,scene,0.,1)
            # The previous non-contact path at zero tilt supplies the exact control.
            reference = render_resolve(runner,scene,dict(OPTIONS,WATER_STYLE=1,WATER_IMPACT_RIPPLES=0,
                                              WATER_IMPACT_FOAM=0,WATER_AURORA_REFLECTION=1,WATER_AURORA_FILTER=1))
            require(reference==base,'Zero tilt differs from the disabled production optical resolver')
            point=draw(runner,scene,0.,0)
            strong=largest(base,point)
            require(strong>1.e-5, 'No responsive positive control in the angular field')
            small=[]
            for tilt in (-1.e-5,1.e-5):
                fixed=draw(runner,scene,tilt,1)
                # At nonzero tilt the previous experiment always used this direct point sample.
                abrupt=draw(runner,scene,tilt,0)
                new_delta=largest(fixed,base);previous_delta=largest(abrupt,base)
                require(previous_delta>.75*strong and new_delta < .1*previous_delta,
                        f'Tiny tilt exposes full filter step: {new_delta}, {previous_delta}')
                small.append(dict(tilt_radians=tilt,retained_filter_peak=new_delta,
                                  point_switch_peak=previous_delta))
            examples.append((azimuth,base,abrupt,fixed))
            active=draw(runner,scene,.045,1)
            active_point=draw(runner,scene,.045,0)
            require(largest(active,base)>1.e-5 and largest(active,active_point)>1.e-5,
                    'Finite tilt did not move the reflection or keep it filtered')
            measurements.append(dict(azimuth_deg=azimuth,phase=phase,zero_exact=True,prior_filter_gain=strong,
                                     small_tilts=small,finite_tilt_radians=.045,
                                     finite_tilt_change=largest(active,base),finite_filter_change=largest(active,active_point)))
        gl=runner.gl
    require(before==validate_gpu.shader_digest(),'Shader inputs changed')
    if args.plate: error_plate(args.plate,examples)
    with target.open('x',encoding='utf8') as f:
        json.dump(dict(ok=True,shader_sha256=before,gl=gl,cases=measurements,
                       scope='Production water resolver and angular filter using controlled shifts of the local reflected ray. Native authored inputs, without game or contact capture.'),f,indent=2)
    print('PASS zero, small positive/negative and finite optical tilts on two aurora views')

if __name__=='__main__':
    main()
