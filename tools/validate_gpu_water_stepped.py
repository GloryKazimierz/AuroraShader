"""Validate stepped-bed refraction against bounded geometry and occlusion.

The driver runs the real post-water producer and a readback of the production
ray function. A second check draws composite1 itself on the same receivers.
All geometry is synthetic. No game timing or Minecraft draw order is implied.
"""
import argparse
from collections import Counter
import math
import copy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_refraction import OPTIONS
import compile_glsl as glsl
from validate_gpu_water_refraction import HEADER
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_transport import FORMATS
import bed_fixture as bed
from bed_rim_oracle import check_planar_hit


FRAG="""
layout(location=0) out vec4 result;
void main(){
    ivec2 cell = ivec2(gl_FragCoord.xy);
    vec2 uv = gl_FragCoord.xy/vec2(textureSize(colortex7,0));
    vec4 record = texelFetch(colortex7,cell,0);
    vec4 h = gbufferProjectionInverse * vec4(uv*2.-1.,record.a*2.-1.,1.);
    vec3 surface = h.xyz/h.w;
    WaterRefractionHit hit;
    result = vec4(-1.0);
    if (!selectWaterRefraction(surface,fixtureUp,record.xyz,1.,1.333,128,hit)) return;
    result = vec4(vec2(hit.pixel),hit.pathLength,hit.confidence);
}
"""

def trace(runner,scene,mode,tiles=None):
    opts=dict(WATER_REFRACTION=mode)
    tex = prepare_tiles(runner,scene,opts) if tiles is None else tiles
    src=HEADER.replace('WATER_REFRACTION 1',f'WATER_REFRACTION {mode}')
    src+=glsl.expand(glsl.SHADERS/'lib/water_refraction.glsl')
    src+=glsl.expand(glsl.SHADERS/'lib/water_refraction_tiles.glsl')+FRAG
    pair=runner.pair('composite1',wrapper=src)
    uniforms=[u for u in scene['uniforms'] if u[0] in ('gbufferProjection','gbufferProjectionInverse')]
    uniforms.append(('fixtureUp','f3',scene['up']))
    inputs=[(n,tex[n],FORMATS[n]) for n in ('colortex5','colortex6','colortex7','colortex8','colortex9','depthtex0','depthtex1','colortex11')]
    return runner.render('Bed ray',pair,scene['width'],scene['height'],inputs,uniforms)


def compare(runner,pitch,waves,near):
    scene=bed.terrace_scene(pitch=pitch,waves=waves,near_shelf=near)
    flat=trace(runner,scene,1)
    stepped=trace(runner,scene,4)
    counts=Counter()
    error=0.
    for y,row in enumerate(stepped):
        for x,actual in enumerate(row):
            before=flat[y][x]
            expected=bed.expected_hit(scene,x,y)
            if expected['on_screen'] and not expected['visible']:
                counts['hidden']+=1
                require(actual[3]<0,'Occluded receiver was visible')
            if before[3]>0:
                counts['planar']+=1
                scale=check_planar_hit(scene,x,y,expected,before,actual)
                if scale<1.:
                    counts['rim']+=1
            require(all(map(math.isfinite,actual)),'Nonfinite ray')
            if actual[3]<0:
                require(actual==(-1.,)*4,'Invalid fallback')
                continue
            px,py,length,confidence=actual
            require(0.<confidence<=1.,'Invalid confidence')
            require(expected['visible'] and (px,py)==expected['pixel'],'Wrong first hit')
            require(scene['faces'][int(py)][int(px)]==expected['face'],'Wrong plane')
            error=max(error,abs(length-expected['length']))
            counts['stepped']+=1
            counts[expected['face']]+=1
            if scene['faces'][y][x]!=expected['face']:
                counts['crossed_faces']+=1
    require(counts['stepped']>counts['planar']+1000 and counts['crossed_faces']>350,'Insufficient coverage')
    require(counts['hidden']>600 if near else counts['wall']>1000,'Missing occlusion or wall cases')
    require(error<.0005,'Intersection error over half a millimetre')
    print(pitch,waves,near,counts,error,flush=True)
    return dict(pitch=pitch,wave_slope=waves,near_shelf=near,rays=scene['width']*scene['height'],
                counts=dict(counts),max_path_error_m=error,matched_first_pixels=True,
                existing_geometry_exact=True,unchanged_outside_rim=True)


def barriers(runner,y=26):
    # Place unrelated corruptions on disjoint paths across the same stair.
    scene=bed.terrace_scene(pitch=42.)
    tex=prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
    bounds=tex['colortex11']
    reference=trace(runner,scene,4,tex)
    flat=trace(runner,scene,1)
    changes=[
        ('layer','colortex8',(2./255.,.5,1.,0.)),
        ('mismatched-depth','depthtex1',(.5,0.,0.,1.)),
        ('alpha','colortex5',(0.,0.,0.,0.)),
        ('foreground','depthtex0',(.1,0.,0.,1.)),
        ('unpaired-sun','colortex9',(-1.,0.,0.,1.)),
        ('missing-normal','colortex1',(.5,.5,.5,0.)),
        ('invalid-wave','colortex7',(0.,0.,0.,.5)),
    ]
    # These rays all head down-screen. At y=24 the first fine cell
    # starts on row 23, whose tile already validates row 24 in its halo.
    # Pin the original row 26 as well as the interior and boundary cases.
    tile_y = (y-1)//8
    modified=copy.deepcopy(scene)
    forged=copy.deepcopy(tex)
    tests=[]
    for index,(label,key,fail) in enumerate(changes):
        x=28+16*index
        hit=reference[y][x]
        require(hit[3]>0. and (y==26 or hit[3]>.95) and hit[1]<y and flat[y][x][3]<0
                and bounds[tile_y][x//8][3]==-2.,'Missing active mixed path')
        modified['textures'][key][y][x]=fail
        rejected=[(1e20,-1e20,1e20,-1e20), (1.,1.,1.,-1.), (-4.,-4.,.9,-3.),
                  (-4.,-4.,float('nan'),-2.), (-3.,-3.,.9,-2.), (-4.,-3.,.9,-2.), (-4.,-4.,-1.,-2.)]
        forged['colortex11'][tile_y][x//8]=rejected[index]
        tests.append((label,x,y))
    after=prepare_tiles(runner,modified,dict(WATER_REFRACTION=4))
    bad=trace(runner,modified,4,after)
    wrong_tag=trace(runner,scene,4,forged)
    for label,x,y in tests:
        tile=after['colortex11'][tile_y][x//8]
        require(tile[0]>tile[1] and bad[y][x][3]<0,'Corrupt tile accepted '+label)
        require(wrong_tag[y][x][3]<0,'Malformed or wrong-medium record accepted '+label)
    require(sum(a==b and a[3]>0 for row,col in zip(bad,reference) for a,b in zip(row,col))>1000,
            'Missing unaffected positives')
    return dict(tile_y=tile_y,producer_rejections=tests,invalid_record_rejections=len(tests))

def ledge(runner):
    sc=bed.terrace_scene(pitch=42.)
    y=42
    tex=sc['textures']
    # An extremely shallow lip ends between two projected pixel centres.
    # It is wider than a texel on the camera side and spans the full row.
    for j in range(y,y+3):
        for x in range(sc['width']):
            z=tex['depthtex0'][j][x][0]+.000012
            tex['colortex6'][j][x]=tex['depthtex1'][j][x]=(z,0.,0.,1.)
    after=trace(runner,sc,4)
    accepted=[x for x,p in enumerate(after[y]) if p[3]>0.]
    require(not accepted,'Stepped ray crossed a shallow lip')
    return dict(width=sc['width'],invalid_hits=len(accepted))


def thin_board(runner):
    # A narrow, camera-facing strip spans the full pixel height of row 66.
    # Project the exact Snell endpoint to derive depth at that row's centre
    # and bottom boundary. Window depth varies linearly along the image ray.
    sc=bed.terrace_scene(pitch=42.)
    x,y=80,68
    expected=bed.expected_hit(sc,x,y)
    require(expected['pixel']==(80,63) and expected['supported'],'Wrong ledge receiver')
    p=sc['projection']
    z=expected['position'][2]
    start=sc['textures']['depthtex0'][y][x][0]
    end=.5+.5*(p[10]*z+p[14])/-z
    slope=(end-start)/(expected['screen'][1]-y-.5)
    middle=start-2.*slope
    edge=start-2.5*slope
    require(middle<.9942967<edge<.9948,'Expected an occluder only in the lower half of a cell')
    results=[]
    for depth in (.9942967,.99480):
        for i in range(72,88):
            tex=sc['textures']
            tex['colortex6'][66][i]=tex['depthtex1'][66][i]=(depth,0.,0.,1.)
            tex['colortex1'][66][i]=(.5,.5,1.,1.)
        hit=trace(runner,sc,4)[y][x]
        print('Strip',depth,middle,edge,hit,flush=True)
        results.append(hit)
    require(results[0]==(-1.,)*4 and results[1][:2]==expected['pixel'] and
            abs(results[1][2]-expected['length'])<.0005,'Failed to distinguish the two strip depths')
    return dict(source=[x,y],strip_centre=middle,strip_edge=edge,blocked=results[0],clear=results[1])


def plate(runner,dest):
    """Paired production resolves on a checker floor and a vertical step."""
    from render_water_bench import display_rows, png, finite_image
    width,height=320,192
    scene=bed.terrace_scene(width,height,pitch=42.,waves=.07)
    draws={'bounds':{},'resolve':{}}
    runner.draws=[]
    frames={}
    files={}
    # Compare both solvers with the same depth texture. A mixed interval
    # has z>w, exactly the invalid case for the original flat reader.
    tables={}
    for name,mode in [('baseline',1),('candidate',4)]:
        tables[name]=prepare_tiles(runner,scene,dict(WATER_REFRACTION=mode))
        draws['bounds'][name]=(*runner.draws[-1],runner.sources)
    for row,col in zip(tables['baseline']['colortex11'],tables['candidate']['colortex11']):
        for a,b in zip(row,col):
            if a[0]<=a[1]:
                require(a==b,'Flat interval changed')
            else:
                require(b[0]>b[1] or b[2]>b[3],'Mixed tile misinterpreted as planar')
    tex=tables['candidate']
    inputs=[(n,tex[n],FORMATS[n]) for n in tex]
    optional=list(tex)+[u[0] for u in scene['uniforms']]
    for name,mode in [('baseline',1),('candidate',4)]:
        pair=runner.pair('composite1',dict(OPTIONS,WATER_REFRACTION=mode))
        image=runner.render(name,pair,width,height,inputs,scene['uniforms'],storage='RGBA16F',optional=optional)
        draws['resolve'][name]=(*runner.draws[-1],runner.sources)
        require(finite_image(image),'Invalid HDR')
        frames[name]=image
        display=runner.render('final',runner.pair('final'),width,height,[('colortex0',image,'RGBA16F')])
        require(finite_image(display),'Invalid display')
        path=dest/(name+'.png')
        png(path,display_rows(display))
        files[name]=sha256(path.read_bytes()).hexdigest()
    changed=0
    for row,col in zip(frames['baseline'],frames['candidate']):
        for a,b in zip(row,col):
            require(a[3]==b[3],'Alpha changed')
            changed+=a!=b
    require(changed>width*height*.05,'Insufficient change in the lit result')
    times={}
    for label,programs in draws.items():
        times[label]=measure(runner,programs,label)
        print(label,times[label]['summary'],flush=True)
    return dict(size=[width,height],pitch=42.,wave_slope=.07,changed_hdr=changed,alpha_preserved=True,
                sha256=files,timing=times,
                scope='Identical synthetic scene. Matched GPU queries on composite and composite1 separately, '
                      '64 draws per variant per pass, no reflections, FFT, uploads, compilation or final pass in timings.')


def main(timer=CaptureTimer):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args=parser.parse_args()
    dest=args.output.resolve()
    require(not dest.exists() and gpu.SHADERS not in dest.parents,'Choose a fresh destination outside shaders')
    dest.mkdir()
    original=gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-bed-') as work:
        runner=timer(Path(work),args.cxx)
        runner.draws=[]
        results={}
        results['rays']=[compare(runner,*args) for args in [(42.,0.,False),(62.,.08,False),(42.,0.,True)]]
        results['barriers']=barriers(runner)
        results['adjacent_rows']=[barriers(runner,y) for y in (24,25)]
        results['lip']=ledge(runner)
        results['board']=thin_board(runner)
        results.update(graphics=runner.gl,shader_sha256=original)
        results['checker']=plate(runner,dest)
    require(gpu.shader_digest()==original,'Shader tree changed')
    results.update(ok=True,scope=__doc__)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as f:
        json.dump(results,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
