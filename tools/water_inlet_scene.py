"""Moonlit inlet for the Aurora Coast GPU fixture.

Only opaque scenery, coverage, depth and an overhead light view are authored.
The water shader supplies its own radiance and all reflection/refraction. Leave
the background empty for gbuffers_skybasic. Use the pitch, width and height
below with render_water_ribbon_coast.capture. Do not tint the scene twice.
"""
from collections import Counter
from functools import lru_cache
import math
from random import Random

from validate_gpu import half
from validate_gpu_depth import matrix_uniform
from validate_water_depth import inverse_matrix, perspective_matrix
from validate_water_waves import f32

WIDTH, HEIGHT, PITCH = 512, 288, 2.
FOV = 78.
EYE = (0., 1.8, 9.)
# All colors below are scene-linear radiance of opaque surfaces facing upward.
# A diffuse ambient term keeps the bank faces darker than the top surfaces.
STONE = (.026,.038,.064)
SHALE = (.014,.020,.037)
MOSS = (.015,.052,.046)
BARK = (.032,.018,.018)
SPRUCE = (.005,.022,.024)
ICE = (.17,.25,.36)
PLANK = (.125,.056,.026)
BASE = (.036,.028,.058)
SURFACE = (0.,0.,0.,0.)


def tint(rgb, weight):
    return tuple(c*weight for c in rgb)


@lru_cache(maxsize=1)
def landscape(shelf=True):
    """Axis-aligned solids in metres, in local coordinates with sea level Y=0."""
    rng = Random(147)
    solids = []

    def block(x,y,z,w,h,d,rgb,tag):
        assert min(w,h,d)>0. and z+d<EYE[2]
        solids.append(((x,y,z),(x+w,y+h,z+d),rgb,tag))

    def island(x,z,rx,rz,steps):
        # Sand apron, low stone, vertical stone face and topsoil.
        for i in range(-math.ceil(rx),math.ceil(rx)+1):
            for j in range(-math.ceil(rz),math.ceil(rz)+1):
                radial = math.hypot(i/rx,j/rz)+rng.uniform(-.085,.085)
                if radial>1.06:
                    continue
                top = (steps[0] if radial<.69 else steps[1] if radial<.83
                       else steps[2] if radial<.94 else -.42)
                mat = MOSS if top==steps[0] else STONE
                block(x+i-.5,-5.5,z+j-.5,1.,top+5.5,1.,tint(mat,rng.uniform(.7,1.33)),'bank')

    def tree(x,y,z,scale):
        # Five irregular tiers with a narrow top. Crossed rows retain
        # individual horizontal branches in the small distant silhouettes.
        def piece(a,b,c,w,h,d,rgb):
            block(x+(a-w/2)*scale,y+b*scale,z+(c-d/2)*scale,
                  w*scale,h*scale,d*scale,rgb,'pine')
        piece(0.,0.,0.,.42,5.85,.42,BARK)
        tint_scale = rng.uniform(.73,1.14)
        for i,(base,w) in enumerate(((1.05,3.4),(2.15,2.7),(3.25,2.12),(4.35,1.46),(5.4,.68))):
            w *= rng.uniform(.8,1.1)
            green = tint(SPRUCE,tint_scale*(.57+.16*i))
            piece(0.,base,0.,w*.64,1.18,w*.64,green)
            if i<4:
                piece(rng.uniform(-.12,.12),base+.12,0.,w,.65,w*.42,tint(green,1.14))
                piece(0.,base+.18,0.,w*.36,.57,w*.95,tint(green,.9))
                if rng.random()<.26:
                    piece(-w*.3,base+.77,0.,w*.36,.09,w*.38,tint(ICE,.46))
        piece(0.,6.47,0.,.36,.54,.36,tint(SPRUCE,1.6))

    # Layered ridges leave the northward centre low and open.
    for i,(z,peaks,albedo) in enumerate((
        (-72,((-93,32),(-64,21),(-39,29),(-15,13),(16,18),(55,31),(92,24)),(.021,.030,.079)),
        (-49,((-58,16),(-23,11),(4,3),(28,12),(63,16)),(.013,.021,.050)),
        (-33,((-38,8),(-21,4),(12,3),(40,9)),(.008,.014,.030)))):
        for x in range(-120,120):
            summit = max(peak-.82*abs(x-centre) for centre,peak in peaks)
            height = math.floor(max(.7,summit+rng.uniform(-1.45,1.45))*1.6)/1.6
            depth = rng.choice((2.,3.,4.,5.))
            block(x,-6.,z,1.,height+6.,depth,tint(albedo,rng.uniform(.86,1.13)),'ridge')
            if i==0 and height>18+rng.randrange(5):
                block(x,height,z,1.,rng.uniform(.25,1.55),depth,tint(ICE,rng.uniform(.22,.52)),'snow')
            if i==2 and rng.random()<.41:
                tree(x+.5,height,z+1.,rng.uniform(.29,.62))

    # Pebbled shallows, a deeper channel under the middle of the lake, and
    # submerged shelves bordering the two headlands. No painted water colors.
    block(-121.,-8.,-76.,242.,2.,84.,SHALE,'bed')
    for z in range(-30,8):
        for x in range(-24,24):
            radial = min(math.hypot((x+9)/8,(z+8)/6),math.hypot((x-12)/7,(z+4)/7))
            h = min(5.8, .85+max(0.,radial-1)*4.6 + rng.random()*.46)
            if z>=2:
                h = min(h, .73+(8-z)*.35+abs(x+2)*.26+rng.uniform(-.17,.17))
            # A contiguous shallow shelf among rough steps. Preserve the
            # random stream and albedo so only bed height changes.
            if shelf and -6<=x<0 and 1<=z<8:
                h=1.5
            rock = tint((.088,.116,.132),rng.uniform(.49,1.28))
            block(x,-6.,z,1.,6.-round(h*8)/8,1.,rock,'bed')

    island(-10,-8,7.7,5.4,(1.,.57,.21))
    island(13,-4,7.,7.4,(1.75,.86,.39))
    island(6,-20,5.5,3.3,(.83,.61,.25))
    island(-19,-16,7.,4.,(1.6,1.,.28))
    for x,y,z,s in ((-14,1,-8,1.35),(-12,1,-10,1.42),(-10,1,-10,1.02),
                    (-7,1,-10,1.34),(-5,.5,-9,.72),(-4,.16,-8,.41),
                    (9,1.75,-4,1.28),(11,1.75,-5,1.68),(13,1.75,-4,1.42),
                    (10,1.75,-2,1.04),(13,1.75,-2,1.31),(7,.31,-4,.65),
                    (12,1.75,-1,.75),(13,1.75,-7,1.16),(14,1.75,-7,1.55)):
        tree(x,y-.2,z,s)
    for x in (3,4.6,6.2,7.9,9):
        tree(x,.59,-20+rng.uniform(-.55,.55),rng.uniform(.45,.96))

    # Gabled cabin. The lamp panes, crossbars and eaves are solid geometry,
    # so the reflection has to resolve their individual depths.
    block(-11.25,.80,-8.4,6.0,.47,3.92,STONE,'cabin')
    for j in range(7):
        block(-11.1,1.27+j*.37,-8.32,5.7,.37,3.58+.023*(j%2),
              tint(PLANK,rng.uniform(.54,1.)), 'cabin')
    for x in (-11.18,-8.38,-5.58):
        block(x,1.24,-4.78,.24,2.83,.22,BARK,'cabin')
    for i in range(7):
        w = 6.62-.86*i
        block(-8.25-w/2,3.86+i*.39,-8.87,w,.43,4.78,BASE,'roof')
        if i>0:
            block(-8.25-w*.45,3.86+i*.39,-4.14,w*.9,.39,.08,
                  tint(PLANK,.58+.1*(i%2)),'cabin')
        for side in (-1,1):
            dx = -8.25-w/2 if side<0 else -8.25+w/2-.43
            block(dx,4.29+i*.39,-8.87,.43,.105,4.82,tint(ICE,.74),'snow')
    block(-10.35,4.74,-7.5,.65,1.92,.76,SHALE,'cabin')
    block(-10.42,6.59,-7.57,.8,.23,.9,STONE,'cabin')
    block(-8.64,1.24,-4.6,.87,2.03,.15,BARK,'cabin')
    for x in (-9.82,-6.80):
        block(x-.78,1.84,-4.74,1.56,1.6,.19,BARK,'cabin')
        block(x-.63,2.,-4.56,1.26,1.28,.045,(3.85,1.53,.28),'window')
        block(x-.043,2.,-4.52,.086,1.28,.056,BARK,'cabin')
        block(x-.63,2.64,-4.52,1.26,.08,.056,BARK,'cabin')
        block(x-.80,1.81,-4.6,1.6,.13,.35,tint(PLANK,1.7),'cabin')
    block(-8.63,4.65,-4.08,.76,.68,.06,(2.3,.78,.15),'window')

    # Timber jetty leading from the porch to the cove.
    for i in range(17):
        block(-8.7+.325*i,.62,-3.5,.315,.2,1.38,tint(PLANK,rng.uniform(.45,.94)),'pier')
    for z in (-3.41,-2.30):
        block(-8.68,.48,z,5.45,.14,.14,BARK,'pier')
    for x in (-8.58,-6.3,-3.34):
        for z in (-3.45,-2.3):
            block(x,-4.6,z,.21,5.68,.21,BARK,'pier')
    for i in range(3):
        block(-8.7,.72+i*.16,-3.9-i*.36,1.18,.22,.37,PLANK,'pier')
    block(-3.32,.94,-2.29,.14,1.11,.14,BARK,'pier')
    block(-3.43,2.05,-2.39,.36,.40,.36,(5.7,2.7,.55),'lamp')
    block(-3.48,2.45,-2.44,.46,.09,.46,BARK,'pier')
    for x,z,s in ((-4.5,-2.7,.8),(-3.6,-3.2,.53),(5.18,-3.5,.95),
                  (5.78,-3,.64),(4.4,-6,.47),(3.1,-17,.72),(5.5,-1,.27)):
        block(x,-4.,z,s,s*.68+4.,s,STONE,'skerry')
    return tuple(solids)

def make_scene(pitch_degrees=PITCH, width=WIDTH, height=HEIGHT, *, shelf=True):
    """Return untinted HDR opaque inputs with the water bench uniform contract."""
    if not (0<=pitch_degrees<=12):
        raise ValueError('Use a low shore camera (0 to 12 degrees down)')
    p=math.radians(pitch_degrees)
    s,c=math.sin(p),math.cos(p)
    eye=EYE
    model_inverse=((1.,0.,0.,0.),(0.,c,s,0.),(0.,-s,c,0.),(0.,0.,0.,1.))
    projection=tuple(tuple(map(f32,row)) for row in perspective_matrix(FOV,width/height,.05,128.))
    inverse=tuple(tuple(map(f32,row)) for row in inverse_matrix(projection))
    fx,fy=projection[0][0]*width*.5,projection[1][1]*height*.5
    # Ray per metre of camera-axis depth, not per metre of travel.
    vx=[(i+.5-width*.5)/fx for i in range(width)]
    vy=[(j+.5-height*.5)/fy for j in range(height)]
    dy=[c*v-s for v in vy]
    dz=[-s*v-c for v in vy]
    distances=[[128.]*width for _ in range(height)]
    colors=[[SURFACE]*width for _ in range(height)]
    tags=[['sky']*width for _ in range(height)]
    normals=[[(0.,)*4]*width for _ in range(height)]
    def packed(x,y,z):
        return (.5+.5*x,.5+.5*(c*y-s*z),.5+.5*(s*y+c*z),1.)
    left_n,right_n,up_n,down_n,front_n = (packed(*n) for n in
            ((-1,0,0),(1,0,0),(0,1,0),(0,-1,0),(0,0,1)))
    for lo,hi,rgb,tag in landscape(shelf):
        xa,ya,za=lo[0]-eye[0],lo[1]-eye[1],lo[2]-eye[2]
        xb,yb,zb=hi[0]-eye[0],hi[1]-eye[1],hi[2]-eye[2]
        # Project a conservative bound around the box. Evaluate each
        # covered pixel at the intersection with the exact three slabs.
        corners=[(c*y-s*z,-s*y-c*z) for y in (ya,yb) for z in (za,zb)]
        if min(t for _,t in corners)<=0.:
            raise ValueError('Invalid projection of opaque fixture')
        xs=[fx*x/t+width*.5 for x in (xa,xb) for _,t in corners]
        ys=[fy*v/t+height*.5 for v,t in corners]
        left=max(0,math.floor(min(xs)))
        right=min(width,math.ceil(max(xs)))
        if left>=right:
            continue
        top,bottom=max(0,math.floor(min(ys))),min(height,math.ceil(max(ys)))
        if top>=bottom:
            continue
        luminous=tag in ('window','lamp')
        ambient=.82 if tag in ('ridge','snow') else .49
        faces=[tuple(half(ch*(1. if luminous else scale)) for ch in rgb)+(1.,)
               for scale in (ambient*.71,1. if yb<=0 else ambient*.43,ambient)]
        for j in range(top,bottom):
            high,low=zb/dz[j],za/dz[j]
            if abs(dy[j])<1e-12:
                if not ya<=0.<=yb:
                    continue
                entry,leave=-math.inf,math.inf
            elif dy[j]<0.:
                entry,leave=yb/dy[j],ya/dy[j]
            else:
                entry,leave=ya/dy[j],yb/dy[j]
            front,back=max(high,entry),min(low,leave)
            if front>back:
                continue
            for i in range(left,right):
                if front>=distances[j][i]:
                    continue
                if vx[i]<0.:
                    start,end=xb/vx[i],xa/vx[i]
                elif vx[i]>0.:
                    start,end=xa/vx[i],xb/vx[i]
                elif xa<=0.<=xb:
                    start,end=-math.inf,math.inf
                else:
                    continue
                t=max(front,start)
                if t>min(back,end) or t>=distances[j][i]:
                    continue
                distances[j][i]=t
                colors[j][i]=faces[0 if t==start else 1 if t==entry else 2]
                tags[j][i]=tag
                if t==start:
                    normals[j][i]=right_n if vx[i]<0. else left_n
                elif t==entry:
                    normals[j][i]=up_n if dy[j]<0. else down_n
                else:
                    normals[j][i]=front_n

    depth,coverage=[],[]
    opaque=water=0
    categories=Counter()
    sources = {'window': [], 'lamp': []}
    for j in range(height):
        depths,masks=[],[]
        interface=-eye[1]/dy[j] if dy[j]<0. else math.inf
        for i in range(width):
            t=distances[j][i]
            z=f32(.5+.5*(-projection[2][2]+projection[2][3]/t)) if t<128. else 1.
            wet=interface<t-1e-4 and eye[2]+interface*dz[j]>=-71.
            opaque+=int(t<128.)
            water+=int(wet)
            tag = 'water' if wet else tags[j][i]
            categories[tag]+=1
            if tag in sources:
                sources[tag].append((i,j))
            depths.append((z,0.,0.,1.))
            masks.append((float(wet),0.,0.,1.))
        depth.append(depths)
        coverage.append(masks)
    world=(eye[0],eye[1]+64.,eye[2])
    whole=tuple(math.floor(a) for a in world)
    frac=tuple(a-b for a,b in zip(world,whole))
    up=(0.,c,s)
    uniforms=[
        ('gbufferProjection','m4',matrix_uniform(projection)),
        ('gbufferProjectionInverse','m4',matrix_uniform(inverse)),
        ('gbufferModelViewInverse','m4',matrix_uniform(model_inverse)),
        ('cameraPositionInt','i3',whole),('cameraPositionFract','f3',frac),
        ('upPosition','f3',up),('sunPosition','f3',tuple(k*100. for k in up)),
        ('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),
        ('isEyeInWater','i1',(0,)),('blindness','f1',(0.,)),
        ('darknessFactor','f1',(0.,)),('rainStrength','f1',(0.,)),
        ('eyeBrightnessSmooth','i2',(240,240)),('fogColor','f3',(.055,.065,.11)),
        ('viewWidth','f1',(width,)),('viewHeight','f1',(height,)),
        ('frameTimeCounter','f1',(17.,)),('blendFunc','i4',(770,771,1,771)),
        ('benchEyeHeight','f1',(eye[1],)),('benchNormal','f3',up)]
    return dict(normals=normals,color=colors,depth=depth,mask=coverage,uniforms=uniforms,
                eye=eye,pitch=pitch_degrees,water_pixels=water,opaque_pixels=opaque,
                visible=dict(categories),sources=sources,width=width,height=height)


def shadows(eye,size=512,*,shelf=True):
    """Overhead moon, orthographic light view centred at (0,0,-40)."""
    model=((1,0,0,eye[0]),(0,0,-1,-eye[2]-40.),(0,1,0,eye[1]),(0,0,0,1))
    projection=((1/64,0,0,0),(0,1/64,0,0),(0,0,-1/64,0),(0,0,0,1))
    pixels=[[(1.,0.,0.,1.)]*size for _ in range(size)]

    def first(v):
        return min(size,max(0,math.ceil((v+64.)*size/128.-.5)))
    for lo,hi,_,_ in landscape(shelf):
        a,b=first(lo[0]),first(hi[0])
        z=f32(.5-hi[1]/128.)
        sample=(z,0.,0.,1.)
        for j in range(first(-hi[2]-40.),first(-lo[2]-40.)):
            row=pixels[j]
            for i in range(a,b):
                if z<row[i][0]:
                    row[i]=sample
    return ('shadowtex1',pixels,'R32F'), [('shadowModelView','m4',matrix_uniform(model)),
                                          ('shadowProjection','m4',matrix_uniform(projection)),
                                          ('shadowModelViewInverse','m4',matrix_uniform(inverse_matrix(model))),
                                          ('shadowProjectionInverse','m4',matrix_uniform(inverse_matrix(projection)))]


if __name__=='__main__':
    import render_water_bench as bench
    scene=make_scene()
    print('Solids',len(landscape()),'visible',scene['visible'])
    assert all(scene['visible'].get(t) for t in ('sky','water','window','lamp','pier','pine','bank'))
    assert scene['visible']['sky']+scene['opaque_pixels']==WIDTH*HEIGHT
    assert scene['water_pixels']>WIDTH*HEIGHT*.3
    assert all((z[0]==1.)==(rgb[3]==0.) and 0<=z[0]<=1. and
               (not mask[0] or rgb[3]==1.) for zs,cs,ms in zip(scene['depth'],scene['color'],scene['mask'])
               for z,rgb,mask in zip(zs,cs,ms))
    light,_=shadows(EYE)
    assert len(light[1])==512
    # Reconstruct physically independent rays and compare the closest
    # opaque hit with the projected box raster and the overhead shadow.
    theta=math.radians(PITCH)
    c,s=math.cos(theta),math.sin(theta)
    f=HEIGHT*.5*f32(1/math.tan(math.radians(FOV)*.5))
    m=tuple(tuple(map(f32,row)) for row in perspective_matrix(FOV,WIDTH/HEIGHT,.05,128.))
    for i,j in ((25,36),(70,153),(149,175),(203,106),(250,141),(254,99),
                (356,20),(444,204),(482,13),(468,147),(77,270),(412,245)):
        u,v=(i+.5-WIDTH/2)/f,(j+.5-HEIGHT/2)/f
        t=min((hit[0] for lo,hi,_,_ in landscape()
               if (hit:=bench.box_hit(EYE,(u,c*v-s,-s*v-c),lo,hi))),default=128.)
        expected=f32(.5+.5*(-m[2][2]+m[2][3]/t)) if t<128 else 1.
        assert abs(expected-scene['depth'][j][i][0])<1e-6,(i,j,t)
        x,z=(i+.5)*.25-64.,24.-(j+.5)*.25
        top=max((hi[1] for lo,hi,_,_ in landscape() if lo[0]<=x<hi[0] and lo[2]<z<=hi[2]),default=-64.)
        assert abs(light[1][j][i][0]-(.5-top/128.))<1e-6,(i,j)
    print('PASS: depth and overhead samples; complete sky and bed coverage')
