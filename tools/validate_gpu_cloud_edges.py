"""Check the production cloud query in isolation against projected pixel distances.

A synthetic flat cloud sheet faces the camera. Each output texel requests a
different angular seed and a different intersection, including points beyond
each viewport boundary. This is a sampler test. Separate mirror and glint
fixtures exercise visible water and real cloud draws.
"""
import argparse
import json
from pathlib import Path
import tempfile

import validate_cloud_water_observation as o
import validate_gpu_cloud_quad as quad
import validate_gpu_cloud_reflection as chain

require = o.gpu.require
W, H = 256, 144
OPACITY = 173
DISTANCE = 124.
SOURCE = """
uniform sampler2D projectedSites;
vec3 planePoint(vec2 px, vec2 size) {
    vec2 ndc = 2.0 * px / size - 1.0;
    return vec3(ndc.x / gbufferProjection[0][0], ndc.y / gbufferProjection[1][1], -1.0);
}
void main() {
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    ivec2 size = textureSize(colortex7, 0);
    vec4 request = texelFetch(projectedSites, pixel, 0);
    vec3 direction = planePoint(request.xy, vec2(size));
    // Align the test sheet to its *stored* plane. A float window-depth
    // round trip in portable mode moves the physical plane slightly.
    float distanceToSheet = -texelFetch(colortex7, ivec2(0), 0).a;
#ifndef AURORA_NATIVE_CLOUD_CELLS
    vec3 measured;
    if (!waterTraceUnproject(ivec2(0), distanceToSheet, size, measured)) {
        color = vec4(-1.0);
        return;
    }
    distanceToSheet = -measured.z;
#endif
    vec3 target = planePoint(request.zw, vec2(size)) * distanceToSheet;
    vec3 origin = target - direction * (distanceToSheet + 8.0);
    vec3 light, hit;
    float opacity;
    bool found = sampleReflectedCloud(origin, normalize(direction), vec3(0.,0.,-1.),
                                      size, light, opacity, hit);
    color = found ? vec4(light, opacity) : vec4(0.);
}
"""


def requests(width):
    """Sweep every side, including diagonally through all four corners."""
    center = W/2, H/2
    for name, place in (
        ('left', lambda d: (d, H/2)), ('right', lambda d: (W-d, H/2)),
        ('bottom', lambda d: (W/2, d)), ('top', lambda d: (W/2, H-d)),
        ('bottom-left', lambda d: (d, d)), ('bottom-right', lambda d: (W-d, d)),
        ('top-left', lambda d: (d, H-d)), ('top-right', lambda d: (W-d, H-d))):
        for channel in ('seed', 'hit', 'both'):
            for step in range(-8, 89):
                d = step * .25
                seed = center if channel == 'hit' else place(d)
                hit = center if channel == 'seed' else place(d)
                t = min(1., max(0., (d - .5) / width))
                yield name, channel, d, (*seed, *hit), OPACITY / 255. * t*t*(3.-2.*t)


def run(r, camera, mode, fov, wrong_size=False):
    radius = max(4., min(camera.focal * .035, min(W,H)/8., 96.))
    rows = list(requests(radius))
    sites = [item[3] for item in rows]
    sites.extend([(W/2,H/2,W/2,H/2)]*(W*H-len(sites)))
    data = [sites[y*W:(y+1)*W] for y in range(H)]
    empty = (0.,0.,0.,0.)
    # A full source pixel is unambiguous in both modes. The native code
    # additionally identifies the local center of a measured 12 m face.
    offset = 2.*127 if mode == 2 else 0.
    rgba = (.25,.5,16384./32767.5)
    record = ((-1.-offset-rgba[0] if mode == 2 else rgba[0]), offset+rgba[1],
              -1.-OPACITY*65536.-16384., -DISTANCE if mode == 2 else -camera.raw(DISTANCE))
    textures = [('projectedSites',data,'RGBA32F'),
                ('colortex7',[[record]*W]*H,'RGBA32F'),
                ('colortex8',[[empty]*W]*H,'RGBA8'),
                ('colortex5',[[empty]*(W-1 if wrong_size else W)]*H,'RGBA16F')]
    if mode == 2:
        textures.append(('depthtex0',[[(1.,0.,0.,1.)]*W]*H,'R32F'))
    source = o.cg.expand(o.cg.SHADERS/'composite1.fsh')
    require(source.count('void main() {') == 1, 'Composite entry changed')
    source = source.split('void main() {')[0]+SOURCE
    opts = dict(chain.OPTIONS,WATER_REFLECTED_CLOUDS=mode)
    bindings = camera.uniforms()
    result = r.render('Cloud border sweep',r.pair('composite1',opts,source),W,H,textures,bindings,
                      optional=[t[0] for t in bindings]+['colortex5'])
    worst = 0.
    transitioned = full = missing = 0
    for i,(edge,channel,d,_,alpha) in enumerate(rows):
        pixel = result[i//W][i%W]
        if wrong_size:
            require(pixel == empty, 'Native query accepted mismatched scene dimensions')
            continue
        error = abs(pixel[3]-alpha)
        require(error < 2e-5, (mode,fov,edge,channel,d,pixel[3],alpha))
        worst = max(worst,error)
        if d < .5:
            require(pixel == empty,'Offscreen observation')
            missing += 1
        elif alpha > 0.:
            require(max(abs(a-b) for a,b in zip(rgba,pixel)) < 2e-6, 'Cloud color changed')
            if d >= .5+radius:
                require(error < 6e-8,'Interior opacity changed')
                full += 1
            else:
                transitioned += 1
    return dict(mode=mode,fov=fov,radius_pixels=radius,samples=len(rows),transition=transitioned,
                full=full,outside=missing,max_opacity_error=worst,size_mismatch=wrong_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    args = parser.parse_args()
    path = args.report.resolve()
    require(not path.exists(),'Fresh output needed')
    o.cg.SHADERS = o.gpu.SHADERS = args.shaders.resolve()
    o.cg.expand.cache_clear()
    digest = o.gpu.shader_digest()
    o.W,o.H = o.terrain.W,o.terrain.H = W,H
    rows = []
    with tempfile.TemporaryDirectory(prefix='cloud-edge-',dir=path.parent) as tmp:
        runner = quad.make_runner(Path(tmp))
        for fov in (90.,45.,12.):
            camera = o.terrain.Camera((0.,0.,0.),(0.,0.,-1.),fov)
            camera.proj = o.perspective_matrix(fov,W/H,.1,1024.)
            for mode in (1,2):
                rows.append(run(runner,camera,mode,fov))
        rows.append(run(runner,camera,2,fov,True))
        require(o.gpu.shader_digest()==digest,'Shader files changed during capture')
        report = dict(ok=True,shader_sha256=digest,driver=runner.gl,display=[W,H],
                      opacity_byte=OPACITY,cases=rows,scope=__doc__)
    with path.open('x',encoding='utf8') as f:
        json.dump(report,f,allow_nan=False,indent=2)
        f.write('\n')


if __name__=='__main__':
    main()
