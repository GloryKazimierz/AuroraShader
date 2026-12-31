"""Read active sampler bindings from the native driver for the shipped water profiles."""
import argparse
import json
from pathlib import Path
import re
import struct
import tempfile

from compile_glsl import ROOT
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_settings_profiles import load_profiles


def active_bindings(runner, program, options, dummy):
    vertex, fragment = runner.pair(program, options)
    declarations = re.findall(r'\buniform\s+sampler2D\s+([\w,\s]+);', fragment.read_text(encoding='utf8'))
    declarations += re.findall(r'\buniform\s+sampler2D\s+([\w,\s]+);', vertex.read_text(encoding='utf8'))
    names = sorted({name.strip() for group in declarations for name in group.split(',')})
    # Link-time activity is independent of the other names in this group.
    # Small groups keep each probe inexpensive; the Ultra draw checks the
    # complete binding set in one draw.
    active = set()
    for start in range(0,len(names),12):
        group=names[start:start+12]
        stem=f'{fragment.stem}-{start}'
        spec=runner.scratch/(stem+'.txt')
        out=runner.scratch/(stem+'.raw')
        lines=['shaders {} {}'.format(quote(vertex),quote(fragment)), f'target 1 1 RGBA32F {quote(out)}']
        lines.extend(f'texture {quote(name)} 1 1 RGBA32F {quote(dummy)}' for name in group)
        write_text(spec,'\n'.join(lines)+'\n')
        result=runner.call('--render',spec)
        require(set(result['inactive_bindings'])<=set(group),'Unexpected binding name')
        active.update(set(group)-set(result['inactive_bindings']))
    return sorted(active)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    parser.add_argument('--artistic-pair',action='store_true',help='Inspect the two artistic presets including the post-water tile pass')
    args=parser.parse_args()
    target=(ROOT/args.report).resolve()
    require(ROOT.resolve() in target.parents and not target.exists(),'Choose a new report inside the project')
    digest=shader_digest()
    profiles=load_profiles(ROOT)
    selected={name:profiles[name] for name in ('BALANCED','WATER_LOW','WATER_MEDIUM','WATER_HIGH','WATER_ULTRA')}
    if 'WATER_AURORA' in profiles:
        selected['WATER_AURORA']=profiles['WATER_AURORA']
    if 'WATER_INLET' in profiles:
        selected['WATER_INLET']=profiles['WATER_INLET']
    selected['ALL_WATER']=dict(profiles['WATER_ULTRA'],WATER_BIOLUMINESCENCE=1,WATER_NEARCLIP=1,
                               WATER_BODY=4,WATER_REFRACTION=3,WATER_TEMPORAL=1)
    if args.artistic_pair:
        selected={key:profiles[key] for key in ('WATER_INLET','WATER_AURORA')}
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-sampler-check-') as tmp:
        folder=Path(tmp)
        runner=Runner(folder,args.cxx)
        dummy=folder/'sampler.raw'
        dummy.write_bytes(struct.pack('<4f',0.,0.,0.,0.))
        budgets={}
        for name,selection in selected.items():
            options=dict(selection,IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_CUSTOM_IMAGES=True,
                         IRIS_FEATURE_COMPUTE_SHADERS=True)
            programs=('gbuffers_water','composite1','composite5','final')
            if args.artistic_pair:
                programs=('gbuffers_water','composite','composite1','composite5','final')
            budgets[name]={program:active_bindings(runner,program,options,dummy) for program in programs}
            print(name,{key:len(value) for key,value in budgets[name].items()},flush=True)
    require(digest==shader_digest(),'Shaders changed during measurement')
    if args.artistic_pair:
        from validate_water_aurora_coast import COAST_SAMPLERS
        for name in selected:
            require(set(budgets[name]['composite1'])==COAST_SAMPLERS, 'Unexpected sampler set for '+name)
    else:
        require('waterFftMomentSampler' in budgets['WATER_ULTRA']['composite1'],'Spectral branch inactive')
        require('colortex12' in budgets['ALL_WATER']['composite5'],'Temporal history inactive')
        require('colortex11' not in budgets['WATER_MEDIUM']['composite1'],'Unexpected refraction on medium')
    data=dict(ok=True,shader_sha256=digest,gl=runner.gl,profiles=budgets,
              scope='Driver-active named sampler2D uniforms per linked pack program. Synthetic 1x1 probe; '
                    'Iris may reserve additional units. Program scheduling, visual correctness and FPS are measured separately.')
    with target.open('x',encoding='utf8') as out:json.dump(data,out,indent=2)

if __name__=='__main__':main()
