"""Analytic water terrace for testing refraction in a captured depth buffer.

The opaque image uses ray/box hits. The independent oracle applies Snell's
law in world space and intersects three bounded planes before projecting.
Distances are metres. The eye is the origin, water is Y=-4, forward is -Z.
Run with the repository's tools directory on sys.path. CPU only.
"""
from collections import Counter
import math

from render_water_bench import add, box_hit, dot, mul, sub, unit
from validate_gpu import half, require
from validate_gpu_water_transport import slab_scene
from validate_water_waves import f32


def _world(scene, view):
    return tuple(dot(row, view) for row in scene['model'][:3])


def _view(scene, world):
    x, y, z = world
    _, c, s, _ = scene['model'][1]
    return x, c*y-s*z, s*y+c*z


def _boxes(origin, ray, scene):
    """Closest opaque point of two adjoining solids along a unit world ray."""
    step, shallow, deep = scene['bed']
    best = None
    for face, depth in (('shelf', shallow), ('deep', deep)):
        near = (face == 'shelf') == scene['near_shelf']
        lo = (-256., -128., -step if near else -256.)
        hi = (256., -4.-depth, 256. if near else -step)
        hit = box_hit(origin, ray, lo, hi)
        if hit and (best is None or hit[0] < best[0]):
            length, normal = hit
            best = length, normal, face if normal[1] else 'wall'
    require(best is not None, 'Ray missed terrace')
    return best


def _ray(scene, x, y):
    p = scene['projection']
    return unit(_world(scene, ((2.*(x+.5)/scene['width']-1.)/p[0],
                               (2.*(y+.5)/scene['height']-1.)/p[5], -1.)))


def _color(face, point):
    base = {'wall': (.92,.22,.06), 'deep': (.12,.36,.86), 'shelf': (.74,.79,.21)}[face]
    x, y, z = point
    u, v = 2.*x, 2.*(y if face == 'wall' else z)
    checker = .52 if (math.floor(u)+math.floor(v)) % 2 else 1.
    return tuple(half(checker*a*(.8+.2*math.cos(t))) for a,t in zip(base,(u,v,u+v)))


def terrace_scene(width=160, height=96, pitch=45., *, waves=0., near_shelf=False,
                  step=4.3, shallow=1., deep=2.5):
    """Return a slab_scene with two levels, receiver normals and per-pixel face labels.

    The near_shelf variant hides some true endpoints behind the nearer slab.
    Waves tilt only the shading normal. Geometric water height stays constant.
    """
    require(0. < shallow < deep and step > 0., 'Invalid bed dimensions')
    scene = slab_scene(width,height,deep,pitch)
    p = next(v for name,_,v in scene['uniforms'] if name == 'gbufferProjection')
    scene.update(projection=p, bed=(step,shallow,deep), near_shelf=near_shelf, faces=[])
    tex = scene['textures']
    tex['colortex1'] = []
    for y in range(height):
        labels, normals = [], []
        for x in range(width):
            ray = _ray(scene,x,y)
            length, normal, face = _boxes((0.,0.,0.),ray,scene)
            point = mul(ray,length)
            back = _view(scene,point)
            z = f32(.5+.5*(p[10]*back[2]+p[14])/-back[2])
            require(tex['depthtex0'][y][x][0] < z < 1., 'Invalid water/bed order')
            scene['back'][y][x] = back
            tex['depthtex1'][y][x] = tex['colortex6'][y][x] = (z,0.,0.,1.)
            rgb = _color(face,point)
            tex['colortex5'][y][x] = rgb+(1.,)
            alpha = tex['colortex0'][y][x][3]
            tex['colortex0'][y][x] = tuple(f32(.55*w+.45*b) for w,b in zip((.045,.11,.13),rgb))+(alpha,)
            normals.append(tuple(.5+.5*v for v in _view(scene,normal))+(1.,))
            labels.append(face)
            if waves:
                u,_,v = mul(ray,-4./ray[1])
                n = unit((waves*math.sin(2.*u-v),1.,waves*math.cos(u+3.*v)))
                tex['colortex7'][y][x] = tuple(map(f32,_view(scene,n)))+(tex['depthtex0'][y][x][0],)
        tex['colortex1'].append(normals)
        scene['faces'].append(labels)
    return scene


def expected_hit(scene, x, y, ior=1.333):
    """Return the exact nearest hit, before any screen-space rejection.

    pixel is floor(screen), in bottom-left coordinates and possibly out of bounds.
    position and normal use view space. visible tests the eye-to-hit segment.
    supported additionally requires the 3x3 pixel footprint to see that face.
    """
    eye_ray = _ray(scene,x,y)
    surface = mul(eye_ray,-4./eye_ray[1])
    n = unit(_world(scene,scene['textures']['colortex7'][y][x][:3]))
    tangent = mul(sub(eye_ray,mul(n,dot(n,eye_ray))),1./ior)
    ray = sub(tangent,mul(n,math.sqrt(1.-dot(tangent,tangent))))
    require(dot(n,eye_ray)<0. and ray[1]<0., 'Expected air-to-water refraction')
    step, shallow, deep = scene['bed']
    sign = -1. if scene['near_shelf'] else 1.
    hits = []
    for face, depth in (('shelf',shallow),('deep',deep)):
        t = -depth/ray[1]
        reach = sign*(-surface[2]-t*ray[2]-step)
        if (reach>=0.) == (face=='shelf'):
            hits.append((t,face,(0.,1.,0.)))
    if abs(ray[2]) > 1e-12:
        t = (-step-surface[2])/ray[2]
        if t>0. and shallow<=-t*ray[1]<=deep:
            hits.append((t,'wall',(0.,0.,sign)))
    length, face, normal = min(hits)
    point = add(surface,mul(ray,length))
    position = _view(scene,point)
    p = scene['projection']
    w,h = scene['width'],scene['height']
    screen = ((1.-p[0]*position[0]/position[2])*w*.5,(1.-p[5]*position[1]/position[2])*h*.5)
    i,j = map(math.floor,screen)
    on_screen = 0<=i<w and 0<=j<h
    distance = math.sqrt(dot(point,point))
    visible = on_screen and abs(_boxes((0.,0.,0.),unit(point),scene)[0]-distance)<1e-6
    supported = (visible and 1<=i<w-1 and 1<=j<h-1 and
                 all(scene['faces'][b][a]==face for b in range(j-1,j+2) for a in range(i-1,i+2)))
    return dict(face=face,pixel=(i,j),screen=screen,length=length,
                position=position,normal=_view(scene,normal),visible=visible,
                supported=supported,on_screen=on_screen)


def check():
    """Cross-check the plane oracle against solid geometry and Snell's sine ratio."""
    for pitch, waves, near in ((42.,0.,False),(62.,.08,False),(42.,0.,True)):
        scene = terrace_scene(pitch=pitch,waves=waves,near_shelf=near)
        counts = Counter()
        for y in range(scene['height']):
            for x in range(scene['width']):
                hit = expected_hit(scene,x,y)
                if hit['supported']:
                    counts[hit['face']] += 1
                    if scene['faces'][y][x] != hit['face']:
                        counts['crossing'] += 1
                if hit['on_screen'] and not hit['visible']:
                    counts['hidden'] += 1
                incident = _ray(scene,x,y)
                source = mul(incident,-4./incident[1])
                bent = unit(sub(_world(scene,hit['position']),source))
                n = unit(_world(scene,scene['textures']['colortex7'][y][x][:3]))
                require(abs(1.-dot(n,incident)**2-1.333**2*(1.-dot(n,bent)**2))<1e-11,
                        'Snell ratio mismatch')
                length, normal, face = _boxes(source,bent,scene)
                require(abs(length-hit['length'])<1e-9 and face==hit['face']
                        and dot(_view(scene,normal),hit['normal'])>.999999,'First solid hit mismatch')
        require(counts['shelf'] and counts['deep'] and counts['crossing'],'Missing level or crossing')
        require(counts['hidden' if near else 'wall']>0,'Occlusion or wall not exercised')
        print(pitch,waves,near,dict(counts))


if __name__ == '__main__':
    check()
