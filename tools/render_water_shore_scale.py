"""Compare unmodified composite1 output on two shader trees, using native OpenGL.

Windows example: python -B tools/render_water_shore_scale.py --baseline OLD/shaders
--shaders shaders --report shore.json --plate shore.png
No Pillow or downloaded fonts. Outputs are create-only. This is a synthetic
radiance/depth fixture, not a world capture or an Iris integration test.
"""
import argparse
import ctypes as ct
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile

import compile_glsl as glsl
import render_water_bench as bench
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_transport as transport
from validate_water_waves import f32

W, H, EDGE = 72, 40, 24
SCALES = (.2995, .3005, .0600)
OPTIONS = dict(transport.BASE_OPTIONS, WATER_WAVES=0, WATER_IMPACT_FOAM=0,
               WATER_IMPACT_RIPPLES=0, WATER_BIOLUMINESCENCE=0, SHADOWS_ENABLED=False,
               IRIS_FEATURE_PER_BUFFER_BLENDING=True, SCENE_COLOR_MODE=1)
CROP = range(8, 64)
# All three linear difference strips have the same gain and sample locations.
GAIN = 1.6


def scene(scale):
    """Top-down bank with a horizontal edge. Depth and lighting match across revisions."""
    slab = transport.slab_scene(W, H, pitch=90.)
    images = slab['textures']
    proj = next(v for name, _, v in slab['uniforms'] if name == 'gbufferProjection')
    slab['uniforms'].append(('frameTimeCounter', 'f1', (17.,)))
    eye = scale*H*proj[5]*.5

    def z(distance):
        return (f32(.5+.5*(proj[14]/distance-proj[10])), 0., 0., 1.)

    front = z(eye)
    # Authored opaque shore, submerged riverbed and native translucent blend.
    # Keep the exact same texture coordinates on either side of .300 m/px.
    for y in range(H):
        for x in range(W):
            row = EDGE-y-1
            seed = (x*3701 + y*7177 + x*y*6421) % 997
            light = .88+.22*seed/997.
            fleck = (x//3*11+y//2*19) % 23
            if row < 0:
                bright = light*(.78 if row == -1 else 1.)
                sand = (.62, .39, .185) if seed > 90 else (.44, .26, .12)
                if fleck < 3 and row < -3:
                    sand = (.43, .32, .19)
                rgb = tuple(bright*c for c in sand)
                images['colortex0'][y][x] = rgb + (1.,)
                images['colortex5'][y][x] = rgb + (1.,)
                images['colortex6'][y][x] = images['depthtex1'][y][x] = front
                images['colortex7'][y][x] = images['colortex8'][y][x] = (0.,)*4
            else:
                d = (row+.5)*scale
                depth = .38 + min(3., d*.78)
                falloff = .28+.72*math.exp(-1.28*d)
                bed = (.064, .36, .30) if fleck > 2 else (.038, .24, .225)
                rgb = tuple(light*falloff*c for c in bed)
                images['colortex5'][y][x] = rgb+(1.,)
                images['colortex0'][y][x] = tuple(.45*b+.55*s for b, s in
                                                    zip(rgb, (.018, .123, .173)))+(.5,)
                images['colortex7'][y][x] = tuple(slab['up'])+(front[0],)
                images['colortex6'][y][x] = images['depthtex1'][y][x] = z(eye+depth)
            images['depthtex0'][y][x] = front
    return slab


def choose(root):
    gpu.SHADERS = glsl.SHADERS = root.resolve()
    glsl.expand.cache_clear()
    require((glsl.SHADERS/'composite1.fsh').is_file(), 'Pass a shaders directory')
    return gpu.shader_digest()


def capture(runner, root, fixtures):
    digest = choose(root)
    pairs = [runner.pair('composite1', dict(OPTIONS, WATER_FOAM=k)) for k in (0, 1)]
    frames = []
    for slab in fixtures:
        src, uniforms = slab['textures'], slab['uniforms']
        tex = [(n, v, transport.FORMATS[n]) for n, v in src.items()]
        off, on = [runner.render('shore', pair, W, H, tex, uniforms,
                                 optional=[t[0] for t in tex+uniforms]) for pair in pairs]
        require(bench.finite_image(off) and bench.finite_image(on), 'Nonfinite composite')
        require(all(off[y][x][3] == on[y][x][3] == src['colortex0'][y][x][3]
                    for y in range(H) for x in range(W)), 'Alpha changed')
        require(off[EDGE:] == on[EDGE:], 'Foam leaked onto the bank')
        require(off[:EDGE-11] == on[:EDGE-11], 'Foam leaked into open water')
        # Absolute difference of scene-linear Rec.709 luminance, before final.
        delta = [[abs(sum((b-a)*w for a,b,w in zip(p,q,(.2126,.7152,.0722))))
                  for p,q in zip(before,after)] for before,after in zip(off,on)]
        mean = [sum(delta[EDGE-i-1][x] for x in CROP)/len(CROP) for i in range(11)]
        frames.append(dict(on=on, off=off, delta=delta, mean=mean))
    require(digest == gpu.shader_digest(), 'Shader tree changed during rendering')
    return digest, frames


def compare(runner, baseline, shaders):
    fixtures = [scene(p) for p in SCALES]
    old, before = capture(runner, baseline, fixtures)
    new, after = capture(runner, shaders, fixtures)
    require(all(a['off'] == b['off'] for a,b in zip(before,after)), 'Foam-off control changed')
    # identical production display transform for both rows, no custom grading
    atlas = [sum((frame['on'][y] for frame in before+after), []) for y in range(H)]
    final = runner.render('shared final', runner.pair('final', OPTIONS), W*6, H,
                          [('colortex0',atlas,'RGBA32F')])
    require(bench.finite_image(final), 'Invalid display')
    for i, frame in enumerate(before+after):
        frame['display'] = bench.display_rows([row[i*W:(i+1)*W] for row in final])
    require(new == gpu.shader_digest(), 'Candidate changed during display pass')

    def measures(digest, frames):
        edge = [f['mean'][0] for f in frames]
        return dict(shader_sha256=digest, first_pixel_mean=edge, jump=abs(edge[1]-edge[0]),
                    profile=[f['mean'] for f in frames])

    report = dict(scope='Synthetic horizontal bank, native OpenGL composite1 plus shared final; no Iris or Minecraft',
                  gpu=runner.gl, pitch_degrees=90, scales_m_per_pixel=SCALES, crop_columns=len(CROP),
                  options=OPTIONS, foam_modes=[0,1], controls='Identical off, invariant alpha, dry bank and open water',
                  metric='Mean absolute change of linear luminance (foam on vs off), by water row',
                  strip_gain=GAIN, before=measures(old,before), after=measures(new,after))
    require(report['before']['jump'] > .1, 'Baseline should reproduce the brightness jump')
    require(report['after']['jump'] < .01 and min(report['after']['first_pixel_mean']) > .15,
            'Candidate did not keep foam visible and stable')
    return [before, after], report


def typeset(width, height, labels, background):
    """Draw only typography via Windows GDI. Color and delta panels are inserted later."""
    gdi = ct.WinDLL('gdi32')
    for name in ('CreateCompatibleDC', 'CreateFontW', 'CreateDIBSection', 'SelectObject'):
        getattr(gdi, name).restype = ct.c_void_p
    handle = ct.c_void_p
    dc = handle(gdi.CreateCompatibleDC(None))
    bits = handle()
    header = struct.pack('<IiiHHIIiiII',40,width,-height,1,32,0,0,0,0,0,0)
    bitmap = handle(gdi.CreateDIBSection(dc, header, 0, ct.byref(bits), None, 0))
    require(dc and bitmap and bits, 'Could not allocate GDI text canvas')
    old = handle(gdi.SelectObject(dc, bitmap))
    ct.memmove(bits, bytes(background[::-1]+(0,))*(width*height), 4*width*height)
    gdi.SetBkMode(dc, 1)
    try:
        for x,y,points,weight,ink,text,face in labels:
            font = handle(gdi.CreateFontW(-points,0,0,0,weight,0,0,0,1,0,0,4,0,face))
            require(font, 'Font unavailable')
            original = handle(gdi.SelectObject(dc, font))
            gdi.SetTextColor(dc, ink[0] | ink[1]<<8 | ink[2]<<16)
            ok = gdi.TextOutW(dc, x,y,text,len(text))
            gdi.SelectObject(dc, original)
            gdi.DeleteObject(font)
            require(ok, 'Failed to draw '+text)
        gdi.GdiFlush()
        data = ct.string_at(bits, 4*width*height)
    finally:
        gdi.SelectObject(dc, old)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
    rgb = bytearray(3*width*height)
    for i in range(3):
        rgb[i::3] = data[2-i::4]
    return [rgb[y*width*3:(y+1)*width*3] for y in range(height)]


def plate(frames, report, path):
    width, height = 1620, 1020
    background, white, muted = (10,24,38), (241,248,253), (165,192,209)
    warm, mint, rule = (255,184,129), (97,233,202), (49,74,93)
    left, step, zoom = 208, 464, 8
    tops = (231, 566)
    labels = []

    def text(x, y, size, value, color=white, weight=400, font='Segoe UI'):
        labels.append((x,y,size,weight,color,value,font))

    def zh(x,y,size,value,color=muted):
        text(x,y,size,value,color,400,'Microsoft YaHei UI')

    text(38, 25, 20, 'A U R O R A   /   W A T E R    L A B', mint, 650)
    text(36, 47, 47, 'Shore foam across scales', white, 700)
    zh(39, 112, 23, '俯视水岸  ·  每像素覆盖的水面宽度仅改变 1 毫米，岸边泡沫是否还在？')
    before, after = report['before']['jump'], report['after']['jump']
    text(1020, 33, 21, 'Brightness jump at the edge', muted, 600)
    zh(1332, 34, 18, '岸线亮度跳变')
    text(1017, 59, 49, f'{before:.6f}', warm, 700, 'Consolas')
    text(1260, 57, 42, '→', muted, 400, 'Segoe UI Symbol')
    text(1335, 59, 49, f'{after:.6f}', mint, 700, 'Consolas')
    text(1020, 119, 19, 'First water row    /    0.2995 to 0.3005 m/px', muted)
    text(38, 178, 19, 'TOP VIEW', muted, 700)
    for j,p in enumerate(SCALES):
        x = left + step*j
        text(x, 175, 29, f'{p:.4f} m/px', white, 650, 'Consolas')
        text(x+267, 178, 21, ('Scale A','Scale B','Close-up')[j], muted, 550)
    for i, y in enumerate(tops):
        ink = (warm,mint)[i]
        text(38, y+17, 31, ('Before','After')[i], ink, 700)
        zh(39, y+63, 22, ('旧版','修复后')[i], ink)
        text(38, y+117, 20, 'Final color', muted, 550)
        zh(39, y+146, 17, '最终颜色')
        text(38, y+208, 20, 'Foam only', muted, 550)
        zh(39, y+235, 17, '泡沫亮度差')
        for j, frame in enumerate(frames[i]):
            x=left+step*j
            text(x, y+270, 21, 'Mean edge change', muted, 500)
            text(x+321, y+267, 25, f"{frame['mean'][0]:.6f}", ink, 600, 'Consolas')
    text(38, 910, 19, '8× pixel zoom   /   Gray strips show the absolute change in linear luminance with foam on vs off, amplified 1.6×.', white, 500)
    zh(39, 945, 19, '图像放大 8 倍。灰度条显示开关泡沫后的亮度差，数值取岸边第一排 56 个水像素的平均绝对差。')
    text(1181, 911, 19, 'NATIVE OPENGL   /   SYNTHETIC', mint, 650)
    zh(1182, 945, 18, '合成测试场景，非游戏截图')
    board = typeset(width, height, labels, background)
    for y in (157, 544, 887):
        board[y][38*3:1584*3] = bytes(rule)*(1584-38)
    for y, group in zip(tops, frames):
        for j, frame in enumerate(group):
            start = left + j*step
            def strip(row, pixels):
                data = b''.join(bytes(c)*zoom for c in pixels)
                for k in range(zoom):
                    board[row+k][start*3:start*3+len(data)] = data
            # Top 7 rows are dry bank; 17 rows of water. Show first 8
            # water rows below at exactly the same scale and alignment.
            for k in range(24):
                strip(y+k*zoom, (frame['display'][H-EDGE-7+k][x] for x in CROP))
            for k in range(8):
                delta = frame['delta'][EDGE-1-k]
                strip(y+200+k*zoom, ((round(255*min(1.,GAIN*delta[x])),)*3 for x in CROP))
    bench.png(path, [list(zip(line[::3],line[1::3],line[2::3])) for line in board])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--shaders', type=Path, default=glsl.SHADERS)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--plate', type=Path, required=True)
    parser.add_argument('--cxx', default=shutil.which('g++'))
    args = parser.parse_args()
    require(args.cxx, 'Pass --cxx pointing to MinGW g++')
    out, image = args.report.resolve(), args.plate.resolve()
    require(out != image and not out.exists() and not image.exists(), 'Supply new paths for both outputs')
    require(out.drive == image.drive == glsl.ROOT.drive, 'Keep output on the project drive')
    with tempfile.TemporaryDirectory(prefix='shore-view-', dir=out.parent) as scratch:
        frames, report = compare(gpu.Runner(Path(scratch), args.cxx), args.baseline, args.shaders)
    plate(frames, report, image)
    report['plate_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
    gpu.write_text(out, json.dumps(report, indent=2, allow_nan=False)+'\n')
    print('Edge jump: {:.6f} -> {:.6f}'.format(report['before']['jump'],report['after']['jump']))


if __name__ == '__main__':
    main()
