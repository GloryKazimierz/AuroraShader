"""Compare day and night surf emission in the actual Aurora Coast profile."""
import argparse
import json
from pathlib import Path
import tempfile

from compile_glsl import ROOT
from render_water_bench import display_rows, draw_text, png
from render_water_fft_gallery import native_frames
from validate_gpu import Runner, half, require, shader_digest
from validate_gpu_water_caustics import shadow_scene, shadow_uniforms
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_surf_glow import surf_scene
from validate_gpu_water_transport import FORMATS, tile_modes
from validate_settings_profiles import load_profiles


COAST_SAMPLERS = {
    'colortex0','colortex5','colortex6','colortex7','colortex8','colortex9','colortex10','colortex11',
    'depthtex0','depthtex1','shadowtex0','shadowtex1','shadowcolor0',
    'waterFftDisplacementSampler','waterFftPreviousDisplacementSampler','waterFftMomentSampler',
}


def coast_tiles(runner, options, fields, uniforms):
    """Run the real prepass. Both coastal fixtures view the water from air."""
    require(('isEyeInWater','i1',(0,)) in uniforms and tile_modes(options) == (False,True),
            'Expected an above-water coast without planar refraction')
    textures = {name:data for name,data,_ in fields}
    surface = textures['colortex7']
    scene = dict(width=len(surface[0]),height=len(surface),textures=textures,uniforms=uniforms)
    tiles = prepare_tiles(runner,scene,options)['colortex11']
    require(all(p[0]>p[1] and p[2]>p[3] for row in tiles for p in row),
            'Air-side coast retained sky or bed intervals')
    return ('colortex11',tiles,FORMATS['colortex11'])


def final_display(runner, options, scene):
    height, width = len(scene), len(scene[0])
    sw, sh = width//2, height//2
    empty = [[(0.,)*4]*sw for _ in range(sh)]
    def render(name, w, h, bindings):
        return runner.render(name,runner.pair(name,options),w,h,bindings,storage='RGBA16F')
    source = ('colortex0',scene,'RGBA16F')
    bright = render('composite2',sw,sh,[source,('colortex3',empty,'RGBA16F')])
    horizontal = render('composite3',sw,sh,[('colortex3',bright,'RGBA16F')])
    vertical = render('composite4',sw,sh,[('colortex4',horizontal,'RGBA16F')])
    full = render('composite5',width,height,[source,('colortex3',vertical,'RGBA16F')])
    pixels=runner.render('profile final',runner.pair('final',options),width,height,[('colortex0',full,'RGBA16F')])
    return display_rows(pixels)


def compare_surf(runner, cxx, plate):
    profile = load_profiles(ROOT)['WATER_AURORA']
    expected = {'WATER_FFT':'1','WATER_BODY':'4','WATER_BIOLUMINESCENCE':'1','WATER_FOAM':'1',
                'WATER_SCREEN_REFLECTIONS':'1','WATER_UNDERWATER':'1','WATER_LAKE_GUARD':'1'}
    require(all(str(profile.get(name))==v for name,v in expected.items()), 'Aurora Coast settings differ')
    options = dict(profile,IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_COMPUTE_SHADERS=True,IRIS_FEATURE_CUSTOM_IMAGES=True)
    options.setdefault('SKY_STYLE',1)  # The planar test helper defaults to a disabled sky.
    frames,times,compute = native_frames(runner,cxx)
    index=3
    frame=frames[index]
    ssr=runner.pair('deferred1',options)
    render_pairs=[runner.pair('composite1',dict(options,WATER_BIOLUMINESCENCE=value)) for value in (0,1)]
    mask_pair=runner.pair('composite1',dict(options,WATER_DIAGNOSTIC=3))
    reports=[]
    sheet=[]
    shadow=next(v for v in shadow_scene(depth=2.,water_y=-4.) if v[0]=='shadowtex1')
    # The authored shadow view has an opaque bed and no observed lake tops.
    empty_tops=[[(0.,)*4]*len(row) for row in shadow[1]]
    for night in (False,True):
        scene=surf_scene(times[index],night)
        width,height=scene['width'], scene['height']
        t=scene['textures']
        t['colortex0']=[[tuple(half(c) for c in pixel) for pixel in row] for row in t['colortex0']]
        # The right eighth has no local sky; the left quarter is dry shore.
        for row in t['colortex8']:
            for x in range(7*width//8,width):
                owner=row[x]
                row[x]=(owner[0],owner[1],0.,owner[3])
        projection=[u for u in scene['uniforms'] if u[0]=='gbufferProjectionInverse']
        bound_inputs=[(n,t[n],FORMATS[n]) for n in ('colortex5','colortex6','depthtex1')]
        bounds=runner.render('profile depth bounds',ssr,max(1,width//8),max(1,height//8),bound_inputs,projection,storage='R32F')
        require(any(p[0]>0 for row in bounds for p in row),'No valid reflection depth')
        fields=[(n,image,'RGBA16F' if n=='colortex0' else FORMATS[n]) for n,image in t.items()]
        fields.append(coast_tiles(runner,options,fields,scene['uniforms']))
        fields.extend([('colortex10',bounds,'R32F'),shadow,('shadowtex0',shadow[1],'R32F'),
                       ('shadowcolor0',empty_tops,'R32F'),('waterFftDisplacementSampler',frame['displacement'],'RG32F'),
                       ('waterFftPreviousDisplacementSampler',frame['previous'],'RG32F'),('waterFftMomentSampler',frame['moments'],'RGBA32F')])
        samplers=sorted(key for key,_,_ in fields)
        require(samplers==sorted(COAST_SAMPLERS),'Unexpected Aurora Coast bindings: '+str(samplers))
        uniforms=scene['uniforms']+shadow_uniforms()+[
            ('auroraWaterBiomeWeights','f3',(0.,0.,1.)), ('moonPhase','i1',(0,)),
            ('viewWidth','f1',(width,)),('viewHeight','f1',(height,))]
        optional_uniforms=[key for key,_,_ in uniforms]
        def draw(program,optional=()):
            return runner.render('profile water resolve',program,width,height,fields,uniforms,
                                 optional=optional_uniforms+list(optional),storage='RGBA16F')
        off=draw(render_pairs[0],samplers)
        on=draw(render_pairs[1])
        mask=draw(mask_pair,samplers)
        changed=positive=0
        peak_blue=0.
        for y in range(height):
            for x in range(width):
                a,b=off[y][x],on[y][x]
                require(a[3]==b[3]==t['colortex0'][y][x][3],'Native alpha changed')
                coverage=mask[y][x]
                has_foam=coverage[0]==coverage[1]==coverage[2] and coverage[0]>0.
                positive+=has_foam
                if x<width//4:
                    require(a==b==t['colortex0'][y][x],'Dry shore changed')
                if a!=b:
                    require(night and has_foam and width//4<=x<7*width//8, 'Emission escaped lit nighttime foam')
                    delta=[after-before for before,after in zip(a[:3],b[:3])]
                    require(min(delta)>=0., 'Emission reduced scene radiance')
                    peak_blue=max(peak_blue,delta[2])
                    changed+=1
        require(positive>0 and (changed>0 and peak_blue>.001 if night else changed==0),'Missing expected day/night behavior')
        displays=[final_display(runner,options,image) for image in (off,on)]
        difference=[[tuple(min(255,abs(a-b)*4) for a,b in zip(p,q)) for p,q in zip(ar,br)]
                    for ar,br in zip(*displays)]
        display_changed=sum(p!=q for ar,br in zip(*displays) for p,q in zip(ar,br))
        require((display_changed>0)==night,'Expected emission was absent after display mapping')
        title='NIGHT' if night else 'DAY'
        labels=[[(20,24,32)]*(3*width) for _ in range(18)]
        for i,caption in enumerate(('OFF','SURF LIGHT','DISPLAY DELTA X4')):
            draw_text(labels,i*width+3,5,title+' / '+caption)
        sheet.extend(labels)
        for y in range(height):sheet.append(displays[0][y]+displays[1][y]+difference[y])
        reports.append(dict(night=night,nonzero_foam_pixels=positive,changed_linear_pixels=changed,peak_added_linear_blue=peak_blue,
                            changed_display_pixels=display_changed,dry_pixels=height*(width//4),no_skylight_water_pixels=height*(width//8)))
    png(plate,sheet)
    return dict(ok=True,shader_sha256=shader_digest(),gl=runner.gl,compute_gl=compute['gl'],profile='WATER_AURORA',
                samplers=samplers,simultaneous_samplers=len(samplers),profile_values=profile,cases=reports,
                scope='Actual FFT, reflection bound, air-side tile prepass, profile resolve, foam coverage, bloom and final display on an authored shore. '
                      'Changed linear pixels must have observed foam, local sky access and water ownership. No game frame or timing.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    output,plate=((ROOT/path).resolve() for path in (args.report,args.plate))
    require(all(ROOT.resolve() in path.parents and not path.exists() for path in (output,plate)), 'Use fresh output paths')
    before=shader_digest()
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-coast-draw-') as tmp:
        data=compare_surf(Runner(Path(tmp),args.cxx),args.cxx,plate)
    require(before==data['shader_sha256'],'Shader changed during test')
    with output.open('x',encoding='utf8') as stream:json.dump(data,stream,indent=2,allow_nan=False)
    print('PASS Aurora Coast',data['simultaneous_samplers'],data['cases'])
