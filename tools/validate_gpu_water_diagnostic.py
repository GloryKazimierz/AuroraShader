"""Live diagnostic data from actual production shaders; no game/runtime claim."""
import copy,math
from pathlib import Path
from compile_glsl import SHADERS,expand
from validate_gpu import compare,require,write_text
import validate_gpu_water_transport as m1

BLUE=(0.,.25,1.);MAGENTA=(1.,0.,1.);ORANGE=(1.,.2,0.);UNKNOWN=(0.,.6,.6)

def draw(runner,scene,mode,**settings):
    return m1.render_resolve(runner,scene,dict(WATER_DIAGNOSTIC=mode,WATER_OPTICS=0,WATER_STYLE=0,
        WATER_TRACE_TILES=0,**settings),label='production water diagnostic '+str(mode))

def path_tests(runner,panels):
    reports=[]
    for depth in (.5,2.,12.):
        scene=m1.slab_scene(32,24,depth=depth);image=draw(runner,scene,1)
        expected=[];valid=0
        for y in range(scene['height']):
            row=[]
            for x in range(scene['width']):
                if x in (0,scene['width']-1) or y in (0,scene['height']-1):rgb=MAGENTA
                else:
                    length=math.dist(scene['front'][y][x],scene['back'][y][x]);v=min(1,length/16)
                    rgb=(v,v,0);valid+=1
                row.append(rgb+(scene['textures']['colortex0'][y][x][3],))
            expected.append(row)
        reports.append(compare(image,expected,'same-camera-ray '+str(depth),absolute=2e-5))
        require(valid>500,'Too few actual path records')
        if depth in (.5,12.):panels.append(('PATH '+str(depth)+' M',image))
    # Independent analytical Snell intersection with the authored horizontal bed.
    from validate_gpu_water_refraction import analytic_hit
    scene=m1.slab_scene(80,56,depth=3.);image=draw(runner,scene,1,WATER_REFRACTION=1)
    checked=0;worst=0
    for y in (18,25,32,39):
        for x in (24,32,40,48,56):
            try:_,_,distance=analytic_hit(scene,x,y,3.,1.333)
            except RuntimeError:continue
            p=image[y][x];want=distance/16
            require(p[0]==0 and abs(p[1]-want)<1e-4 and p[1]==p[2],'Diagnostic lost accepted Snell path')
            worst=max(worst,abs(p[1]-want));checked+=1
    require(checked>=8,'Snell fixture has too few independent interior samples')
    panels.append(('SNELL CENTER PATH',image))
    reports.append(dict(analytic_snell_queries=checked,max_normalized_path_error=worst))
    print('PASS: diagnostic same-ray and analytical Snell distances',flush=True)
    return reports


def reflection_tests(runner,panels):
    from validate_gpu_water_reflection_stability import roof_scene
    # The existing W3/M2 core has an independent analytical/CPU suite. This
    # direct native trace probe exposes confidence WITHOUT the UI color function,
    # while the actual compositor decides whether its source q is usable.
    probe='#version 330 compatibility\n'+expand(SHADERS/'lib/water_resolve.glsl')+r"""
layout(location=0) out vec4 result;
void main(){
 ivec2 p=ivec2(gl_FragCoord.xy),size=textureSize(colortex7,0);
 vec4 s=texelFetch(colortex7,p,0);result=vec4(-1,0,0,0);
 if(dot(s.xyz,s.xyz)<.9)return;
 vec3 origin;if(!waterTraceUnproject(p,s.a,size,origin))return;
 vec3 up=celestialUnit(upPosition),towardEye=celestialUnit(-origin),normal=normalize(s.xyz);
 vec3 direction=reflect(-towardEye,normal);
 ivec2 hp;vec3 hv,rgb;float distance,confidence;int steps,outcome;
 bool hit=traceWaterSceneClassified(origin+up*.01,direction,hp,hv,rgb,distance,confidence,steps,outcome);
 result=vec4(float(outcome),confidence,hit?texelFetch(colortex9,hp,0).r:0,hit?1:0);
}
"""
    options=dict(WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_SCREEN_REFLECTIONS=1,WATER_REFLECTION_STRENGTH=.5,WATER_TRACE_TILES=0)
    pair=runner.pair('composite1',options,probe);reports=[];hits=0;unknown_pairs=0
    for kind in ('unknown','contaminated','open'):
        scene=roof_scene(kind);image=draw(runner,scene,2,WATER_SCREEN_REFLECTIONS=1,WATER_REFLECTION_STRENGTH=.5)
        paths=draw(runner,scene,1,WATER_SCREEN_REFLECTIONS=1,WATER_REFLECTION_STRENGTH=.5)
        core=runner.render('independent direct trace '+kind,pair,scene['width'],scene['height'],
            [(n,v,m1.FORMATS[n]) for n,v in scene['textures'].items()],scene['uniforms'],
            optional=list(scene['textures'])+[u[0] for u in scene['uniforms']])
        count=0;states={};max_confidence_error=0.
        for y,row in enumerate(image):
            for x,p in enumerate(row):
                # Accepted same-ray path proves the actual outer compositor owned
                # this candidate; geometry/path acceptance is tested separately.
                if paths[y][x][2]!=0 or paths[y][x][0]<=0:continue
                state,confidence,share,hit=core[y][x]
                if state<0:continue
                if state==1 and hit and 0<=share<=1:rgb=(confidence,)*3;hits+=1
                elif state==1:rgb=MAGENTA
                elif state==2:rgb=ORANGE
                elif state==0:rgb=UNKNOWN;unknown_pairs+=1
                else:rgb=MAGENTA
                if state==1 and hit and 0<=share<=1:
                    # A direct trace and an inlined full compositor are separate
                    # FP32 compiler graphs. Use the existing W3 native reference
                    # bound here; the palette itself is checked exactly below.
                    require(p[0]==p[1]==p[2] and 0<=p[0]<=1,'Hit is not a confidence grayscale')
                    error=abs(p[0]-confidence);max_confidence_error=max(max_confidence_error,error)
                    require(error<=5e-4,'SSR confidence exceeds the existing W3 numerical bound')
                else:require(max(abs(a-b) for a,b in zip(p[:3],rgb))<1e-7,'SSR diagnostic discrete state differs')
                count+=1;states[str(int(state))]=states.get(str(int(state)),0)+1
        require(count>500,'Too few owned SSR diagnostic pixels')
        reports.append(dict(kind=kind,checked=count,trace_states=states,max_confidence_error=max_confidence_error,confidence_bound=5e-4));panels.append(('SSR '+kind.upper(),image))
    require(hits>100 and unknown_pairs>100,'SSR views did not distinguish hits and unknown rays')
    scene=m1.slab_scene(16,12)
    for settings in ({'WATER_SCREEN_REFLECTIONS':0},{'WATER_SCREEN_REFLECTIONS':1,'WATER_REFLECTION_STRENGTH':0.0}):
        image=draw(runner,scene,2,**settings)
        require(all(p[:3]==BLUE for row in image for p in row),'Disabled reflection must be blue, not a miss')
    print('PASS: diagnostic SSR hit confidence / blocked / unknown / disabled',flush=True)
    return dict(cases=reports,hit_pixels=hits,unknown_pixels=unknown_pairs,disabled_controls=2)


def foam_scene():
    from validate_gpu_depth import matrix_uniform
    scene=m1.slab_scene(96,64,depth=2.,pitch=55.)
    identity=tuple(tuple(float(r==c) for c in range(4)) for r in range(4))
    shadow=tuple(tuple(1/128 if r==c and r<3 else float(r==c==3) for c in range(4)) for r in range(4))
    scene['uniforms'] += [('shadowModelView','m4',matrix_uniform(identity)),('shadowProjection','m4',matrix_uniform(shadow)),('frameTimeCounter','f1',(17.,))]
    scene['textures']['shadowtex1']=[[(1,0,0,1)]*16 for _ in range(16)];m1.FORMATS['shadowtex1']='R32F'
    for y in range(scene['height']):
        for x in range(scene['width']//3):
            depth=scene['textures']['colortex7'][y][x][3]
            for name in ('colortex6','depthtex0','depthtex1'):scene['textures'][name][y][x]=(depth,0,0,1)
            scene['textures']['colortex7'][y][x]=(0,0,0,0);scene['textures']['colortex8'][y][x]=(0,0,0,0)
            scene['textures']['colortex5'][y][x]=(.28,.19,.08,1)
    return scene


def foam_tests(runner,panels):
    scene=foam_scene();disabled=draw(runner,scene,3,WATER_FOAM=0)
    actual=draw(runner,scene,3,WATER_FOAM=1,WATER_WAVES=0)
    # The actual beauty pipeline must use the same coverage: solve its alpha
    # mixture independently from two known lit endpoints with the existing pure
    # lighting/oracle tests as foundation. A raw probe only changes the final
    # return into coverage, leaving all shore/flow/history calculations intact.
    source=expand(SHADERS/'composite1.fsh')
    needle='return mix(resolvedScene,radiance,coverage*environment);'
    require(source.count(needle)==1,'Foam probe lost its production return')
    source=source.replace(needle,'return vec3(coverage);').replace('if(coverage<=0.0)return resolvedScene;','if(coverage<=0.0)return vec3(0);')
    # Set base scene black: valid zero coverage and rejected pixels remain black.
    data=copy.deepcopy(scene);data['textures']['colortex0']=[[(0,0,0,p[3]) for p in row] for row in data['textures']['colortex0']]
    options=dict(WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_FOAM=1,WATER_WAVES=0,WATER_SCREEN_REFLECTIONS=0,WATER_REFLECTION_STRENGTH=0.0,FOG_ENABLED=0,SKY_STYLE=0)
    # Bypass prior optical color only in this diagnostic test harness.
    source=source.replace('color.rgb = resolveWaterOptics(scene.rgb, pixel, textureSize(colortex0, 0));','color.rgb=vec3(0);')
    raw=runner.render('raw production shore coverage',runner.pair('composite1',options,source),scene['width'],scene['height'],
        [(n,v,m1.FORMATS[n]) for n,v in data['textures'].items()],data['uniforms'],optional=list(data['textures'])+[u[0] for u in data['uniforms']])
    positive=0
    for y,row in enumerate(actual):
        for x,p in enumerate(row):
            if x<scene['width']//3:
                require(p[:3]==(0,0,0) and disabled[y][x][:3]==(0,0,0),'Nonwater acquired foam data');continue
            require(disabled[y][x][:3]==BLUE,'Disabled foam must be distinct')
            require(p[0]==p[1]==p[2] and abs(p[0]-raw[y][x][0])<2e-6,'Coverage display differs from production evidence')
            positive+=p[0]>0
    require(positive>25,'Known shoreline has no diagnostic foam')
    panels.append(('FOAM SHORE COVERAGE',actual))
    print('PASS: diagnostic foam coverage and explicit disabled state',flush=True)
    return dict(positive_shore_pixels=positive,nonwater_black=True,disabled_blue=True)



def auxiliary_capture_test(runner):
    from render_water_bench import make_scene,WATER_VERTEX,WIDTH,HEIGHT
    from validate_gpu_water_capture import WATER_TARGETS
    from validate_water_waves import f32
    scene=make_scene(35.);common={n:(n,k,v) for n,k,v in scene['uniforms']}
    varying='uniform int material;uniform vec3 testNormal;uniform vec2 testLightmap;uniform vec4 testColor;\nout vec2 lmcoord,texcoord;out vec4 glcolor;out vec3 normalView;flat out int waterSurface;\n'
    setup='texcoord=gl_MultiTexCoord0.xy;lmcoord=testLightmap;glcolor=testColor;normalView=testNormal;waterSurface=material;\n'
    vertex=runner.scratch/'diagnostic-water-plane.vert';write_text(vertex,WATER_VERTEX.replace('void main() {',varying+'void main() {'+setup))
    textures=[('gtexture',[[(.25,.5,.75,p[0]) for p in row] for row in scene['mask']],'RGBA32F'),
              ('lightmap',[[(1,1,1,1)]],'RGBA32F'),('colortex5',scene['color'],'RGBA16F'),
              ('colortex6',scene['depth'],'R32F'),('depthtex1',scene['depth'],'R32F')]
    bindings=dict(common);bindings.pop('benchWaterSource');bindings.pop('benchAlpha')
    bindings.update(material=('material','i1',(1,)),testNormal=('testNormal','f3',common['upPosition'][2]),
        testLightmap=('testLightmap','f2',(.5/16+.25*15/16,.5/16+.75*15/16)),
        testColor=('testColor','f4',(1,1,1,.55)),alphaTestRef=('alphaTestRef','f1',(.1,)))
    options=dict(WATER_DIAGNOSTIC=1,WATER_OPTICS=0,WATER_STYLE=0,IRIS_FEATURE_PER_BUFFER_BLENDING=True,
                 FOG_ENABLED=0,WATER_WAVES=0,WATER_SCREEN_REFLECTIONS=0)
    _,fragment=runner.pair('gbuffers_water',options)
    optional=list(bindings)+[n for n,_,_ in textures]
    normal=runner.render('diagnostic auxiliary normal',(vertex,fragment),WIDTH,HEIGHT,textures,list(bindings.values()),
        optional=optional,extra_targets=WATER_TARGETS,read_target=1)
    ownership=runner.render('diagnostic auxiliary ownership',(vertex,fragment),WIDTH,HEIGHT,textures,list(bindings.values()),
        optional=optional,extra_targets=WATER_TARGETS,read_target=2)
    count=0
    for a,b in zip(normal,ownership):
        for surface,owner in zip(a,b):
            if owner[0]!=f32(1/255):continue
            require(0<surface[3]<1 and abs(sum(v*v for v in surface[:3])-1)<2e-5,'Auxiliary capture invalid')
            require(owner[3]==0 and abs(owner[1]-.25)<1/255 and abs(owner[2]-.75)<1/255,'Auxiliary light/count layout changed')
            count+=1
    require(count>1000,'Optics/style-off diagnostic did not capture actual water')
    return dict(actual_water_pixels=count,normal_and_depth=True,optics_off=True,style_off=True)

def display_tests(runner):
    data=[[(.125,.125,0,1),(0,.25,1,1),(1,0,1,1),(1,.2,0,1)],[(0,.4,.4,1),(.9,.9,.9,1),(0,0,0,1),(.5,.5,.5,1)]]
    from validate_water_waves import f32
    data=[[tuple(map(f32,p)) for p in row] for row in data]
    reports=[]
    for mode in (1,2,3):
        options=dict(WATER_DIAGNOSTIC=mode,IRIS_FEATURE_PER_BUFFER_BLENDING=True,EXPOSURE=4.0,SATURATION=0.0,CONTRAST=2.0)
        image=runner.render('diagnostic ungraded final',runner.pair('final',options),4,2,[('colortex0',data,'RGBA32F')])
        reports.append(compare(image,data,'Diagnostic bypasses exposure/tone/grading'))
        bloom=runner.render('diagnostic skips bloom',runner.pair('composite5',dict(options,WATER_OPTICS=1,WATER_TEMPORAL=1,BLOOM_STRENGTH=1.0)),4,2,
            [('colortex0',data,'RGBA32F'),('colortex3',[[(32,32,32,1)]*2],'RGBA32F')],optional=['colortex3'])
        reports.append(compare(bloom,data,'Diagnostic bypasses bloom and temporal history'))
    for options in ({'IRIS_FEATURE_PER_BUFFER_BLENDING':False},{'IRIS_FEATURE_PER_BUFFER_BLENDING':True,'SCENE_COLOR_MODE':0}):
        image=runner.render('diagnostic unsupported mode',runner.pair('final',dict(WATER_DIAGNOSTIC=1,**options)),4,2)
        reports.append(compare(image,[[(1,.25,0,1)]*4 for _ in range(2)],'Explicit unsupported capability/storage'))
    return reports


def diagnostic_plate(panels,path):
    from render_water_bench import png,draw_text
    w,h=192,128;columns=3;rows_count=math.ceil(len(panels)/columns)
    rows=[[(16,20,28)]*(w*columns) for _ in range(24+rows_count*(h+20))]
    draw_text(rows,4,5,'ACTUAL SHADER DIAGNOSTICS / SYNTHETIC INPUTS')
    for i,(label,image) in enumerate(panels):
        ox=(i%columns)*w;oy=24+(i//columns)*(h+20);draw_text(rows,ox+3,oy+4,label)
        ih,iw=len(image),len(image[0])
        for y in range(h):rows[oy+20+y][ox:ox+w]=[tuple(round(max(0,min(1,v))*255) for v in image[y*ih//h][x*iw//w][:3]) for x in range(w)]
    png(path,rows)



def palette_tests(runner):
    source='#version 330 compatibility\n'+expand(SHADERS/'lib/water_resolve.glsl')+r"""
layout(location=0) out vec4 result;
void main(){
 int x=int(gl_FragCoord.x);
 const int states[9]=int[9](-1,3,2,0,1,1,1,1,1);
 const float confidence[4]=float[4](0.0,0.125,0.5,1.0);
 waterDiagnosticSeen=x!=8;waterDiagnosticReflection=states[x];
 waterDiagnosticConfidence=confidence[clamp(x-4,0,3)];
 result=vec4(waterDiagnosticColor(),1);
}
"""
    options=dict(WATER_DIAGNOSTIC=2,WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    actual=runner.render('exact diagnostic confidence palette',runner.pair('composite1',options,source),9,1)
    expected=[[v+(1.,) for v in (BLUE,MAGENTA,ORANGE,UNKNOWN,(0.,)*3,(.125,)*3,(.5,)*3,(1.,)*3,(0.,)*3)]]
    result=compare(actual,expected,'Discrete statuses and unmodified confidence',absolute=1e-7)
    require(all(actual[0][x]==expected[0][x] for x in range(4,9)),'Palette alters exact input confidence')
    result['binary_confidence_exact']=True;return result

def diagnostic_tests(runner,plate=None):
    panels=[]
    report=dict(palette=palette_tests(runner),auxiliary_capture=auxiliary_capture_test(runner),paths=path_tests(runner,panels),reflections=reflection_tests(runner,panels),
                foam=foam_tests(runner,panels),display=display_tests(runner))
    from validate_gpu_water_nearclip_diagnostic import tests as nearclip_diagnostic_tests
    nearclip_plate=plate.with_name(plate.stem+'_nearclip.png') if plate else runner.scratch/'water-diagnostic-nearclip.png'
    report['nearclip']=nearclip_diagnostic_tests(runner,nearclip_plate)
    if plate:diagnostic_plate(panels,plate)
    return report

if __name__=='__main__':
    import tempfile,json
    from compile_glsl import ROOT
    from validate_gpu import Runner,shader_digest
    before=shader_digest()
    with tempfile.TemporaryDirectory(prefix='water-diagnostic-native-',dir=ROOT.parent) as d:
        runner=Runner(Path(d),r'C:\msys64\ucrt64\bin\g++.exe')
        result=diagnostic_tests(runner,ROOT/'docs/validation/diagnostic_preflight.png')
        require(before==shader_digest(),'Shaders changed during diagnostics')
        result.update(shader_digest=before,gl=runner.gl)
        (ROOT/'docs/validation/diagnostic_preflight.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('PASS: production water diagnostics')
