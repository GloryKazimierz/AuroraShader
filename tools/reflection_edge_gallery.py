"""Unmodified composite1 and final on a synthetic waterside lantern gallery.

The camera is level. Wave normals tilt only in YZ. The horizontal coordinate
of each mirror ray is fixed, so a post beside the ray should not change the
brightness on the window. An exact same-view sky slot tests this property.
"""
from hashlib import sha256
import math

from benchmark_water_current import measure
import render_water_bench as bench
from render_water_ray_budget import wall, OPTIONS
from render_water_shore_breakup import bind
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import FORMATS, slab_scene
from validate_water_depth import perspective_matrix, inverse_matrix


W,H,F = 256,160,160.


def column(i):
    # Recessed panes separated by two-pixel dark ribs.
    return int(i-W//2+9)%28 in (0,1,16,17)


def scene(degrees,solid):
    projection = perspective_matrix(math.degrees(2.*math.atan(.5*H/F)),W/H,.05,128.)
    model = tuple(tuple(float(i==j) for i in range(4)) for j in range(4))
    up = (0.,1.,0.)
    values = dict(gbufferProjection=matrix_uniform(projection),
                  gbufferProjectionInverse=matrix_uniform(inverse_matrix(projection)),
                  gbufferModelViewInverse=matrix_uniform(model),
                  upPosition=up,sunPosition=up,shadowLightPosition=up)
    uniforms = [(k,t,values.get(k,v)) for k,t,v in slab_scene()['uniforms']]
    def depth(z):
        return .5+.5*(projection[2][3]/z-projection[2][2])
    back,post = depth(8.),depth(7.)
    images = {k:[] for k in ('colortex0','colortex5','colortex6','colortex7',
                             'colortex8','colortex9','depthtex0','depthtex1')}
    for j in range(H):
        y = j+.5-H/2
        water = y < -F/8.
        rows = {k:[] for k in images}
        for i in range(W):
            x = i+.5-W/2
            rib = column(i) and y>=-F/8.
            rgb = wall(x,y-12.)
            d = back
            if rib:
                d = post if solid else 1.
                rgb = (.014,.021,.049) if solid else (.11,.12,.38)
            color = rgb+(1.,)
            z = depth(-F/y) if water else d
            # Fixed phase in both revisions. Only compare matching camera inputs.
            t = math.radians(degrees+.26*math.sin(.079*x+.63*y)+.09*math.cos(.28*x-.54*y))
            rows['colortex0'].append((.02,.07,.10,1.) if water else color)
            rows['colortex5'].append((0.,)*4 if d==1. else color)
            rows['colortex6'].append((d,0.,0.,1.))
            rows['colortex7'].append((0.,math.cos(t),math.sin(t),z) if water else (0.,)*4)
            rows['colortex8'].append((1./255.,0.,1.,0.) if water else (0.,)*4)
            rows['colortex9'].append((-1. if d==1. else .5,0.,0.,1.))
            rows['depthtex0'].append((z,0.,0.,1.))
            rows['depthtex1'].append((d,0.,0.,1.))
        for k in images:
            images[k].append(rows[k])
    return [(k,v,FORMATS[k]) for k,v in images.items()],uniforms


def compare(runner,trees,dest):
    records = []
    for index,angle in enumerate((-.1,0.,.1)):
        draws,images = {},{}
        for solid in (True,False):
            fields,uniforms = scene(angle,solid)
            optional = [k for k,_,_ in fields+uniforms if k not in ('colortex5','colortex6','depthtex1')]
            for key,tree in trees.items():
                bind(tree)
                pair = runner.pair('composite1',OPTIONS)
                hdr = runner.render('Lantern wall',pair,W,H,fields,uniforms,optional=optional,storage='RGBA16F')
                require(bench.finite_image(hdr),'Invalid water colour')
                images[key,solid] = hdr
                if solid:
                    draws[key] = (*runner.draws[-1],pair)
        result = dict(tilt=angle,changed=0,affected_band=0,files={})
        for key in trees:
            lit = images[key,True]
            open_slot = images[key,False]
            errors = []
            for j,row in enumerate(lit):
                for i,p in enumerate(row):
                    if j>=H//2-F/8. or column(i) or not (column(i-1) or column(i+1)):
                        continue
                    errors.append(max(abs(a-b) for a,b in zip(p,open_slot[j][i])))
            result[key] = dict(peak=max(errors),different=sum(d>0. for d in errors),
                               rms=math.sqrt(sum(d*d for d in errors)/len(errors)))
            result['affected_band'] = len(errors)
            if index==1:
                final = runner.render('Display',runner.pair('final',OPTIONS),W,H,[('colortex0',lit,'RGBA16F')])
                require(bench.finite_image(final),'Bad display pixels')
                path = dest/('wall-'+key+'.png')
                bench.png(path,bench.display_rows(final))
                result['files'][key] = sha256(path.read_bytes()).hexdigest()
        for j,row in enumerate(images['candidate',True]):
            for i,p in enumerate(row):
                old = images['baseline',True][j][i]
                require(old[3]==p[3],'Changed alpha')
                if old!=p:
                    require(j<H//2-F/8. and (column(i-1) or column(i+1)),'Changed non-edge pixel')
                    result['changed']+=1
        require(images['candidate',False]==images['baseline',False],'Changed open edges')
        require(result['baseline']['peak']>.05 and result['candidate']['rms']<.1*result['baseline']['rms'],
                'No meaningful reduction of sensitivity to adjacent depth')
        print(angle,result,flush=True)
        result['timing'] = measure(runner,draws,'column-'+str(index))
        records.append(result)
    return dict(scope=__doc__,size=[W,H],settings=OPTIONS,cases=records)
