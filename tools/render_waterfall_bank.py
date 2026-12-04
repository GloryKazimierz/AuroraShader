"""Measure how much of an opaque bank stays visible through the actual water draw."""
import argparse
import array
from dataclasses import replace
import json
import math
from pathlib import Path
import struct
import tempfile

import compile_glsl
import validate_gpu
from render_water_bench import draw_text, png
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_gpu_waterfall import Face, render_case

SIZE = 216


def bank(width, warm):
    """Authored linear-light rock ledges with moss and dark joints, in camera space."""
    rows = []
    for y in range(width):
        row = []
        for x in range(width):
            u, v = (x + .5) * 4.5 / width, (y + .5) * 4.5 / width
            course = math.floor(v)
            tx = u + .3 * (course % 2)
            stone = math.floor(tx)
            a, b = tx % 1, v % 1
            grain = .5 + .5 * math.sin(54*a + 13*b) * math.sin(19*a - 45*b)
            edge = min(a, 1-a, b, 1-b)
            bevel = min(1., .45 + 9 * edge)
            shade = (1 - .055 * ((3*stone + 7*course) % 5)) * bevel * (.89 + .12*grain)
            ledge = math.exp(-70 * (b - .94)**2)
            moss = ledge * min(1., max(0., .47 + .49*math.sin(2.8*u + course) + .18*grain))
            rock = (.22, .155, .099) if warm else (.14, .18, .21)
            cover = (.22, .19, .075) if warm else (.12, .21, .085)
            row.append(tuple(shade * ((1-moss)*r + moss*m) for r,m in zip(rock,cover)) + (1.,))
        rows.append(row)
    return rows


def write_background(path, image):
    data = array.array('f', (n for row in image for p in row for n in p))
    with path.open('xb') as out:
        data.tofile(out)


def draw_over(runner, manifest, previous_output, background, tag):
    target = runner.scratch / (tag + '.raw')
    text = manifest.read_text(encoding='utf8')
    assert text.count(quote(previous_output)) == 1
    instructions = text.replace(quote(previous_output), quote(target))
    path = runner.scratch / (tag + '.txt')
    write_text(path, instructions + 'source_over_background ' + quote(background) + '\n')
    runner.call('--render',path)
    pixels = list(struct.iter_unpack('<4f',target.read_bytes()))
    require(len(pixels)==SIZE*SIZE,'Incomplete blended framebuffer')
    return [pixels[i:i+SIZE] for i in range(0,len(pixels),SIZE)]


def check(combined, surface, backdrop, tolerance=2e-6):
    worst = 0.
    covered = 0
    for ry,sy,by in zip(combined,surface,backdrop):
        for out,src,bg in zip(ry,sy,by):
            alpha = max(0.,src[3])
            covered += alpha > 0.
            expected = tuple(src[k]*alpha + bg[k]*(1.-alpha) for k in range(3)) + (1.,)
            require(all(math.isfinite(v) for v in out), 'Nonfinite framebuffer')
            worst = max(worst, max(abs(a-b) for a,b in zip(out,expected)))
    require(covered==192*192 and worst<tolerance,'Source-over changed background visibility')
    return worst


def display(pixel):
    def tone(v):
        v = min(1.,max(0.,v))
        return round(255*(12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055))
    return tuple(tone(v) for v in pixel[:3])


def moving_sheet(runner, path, background, bg_path):
    from render_water_shore_motion import FPS, scanlines, verify_apng, write_apng
    face = Face('day')
    frames, changes = [], []
    old = None
    for i in range(24):
        surface = render_case(runner,face,2,17. + i/FPS,0,size=SIZE)
        pixels = draw_over(runner,runner.last_manifest,runner.last_output,bg_path,'moving-'+str(i))
        check(pixels,surface,background)
        if old is not None:
            changes.append(sum(a!=b for ar,br in zip(pixels,old) for a,b in zip(ar,br)))
        old = pixels
        frames.append(scanlines([[display(p) for p in row] for row in reversed(pixels)]))
    require(min(changes)>SIZE*SIZE//5,'Motion stopped between two consecutive frames')
    write_apng(path,frames,SIZE,SIZE)
    verify_apng(path,frames,SIZE,SIZE)
    return dict(frames=len(frames),fps=FPS,minimum_changed_pixels=min(changes))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--plate',type=Path,required=True)
    ap.add_argument('--motion',type=Path,help='Optional two-second animated PNG of the daylight sheet')
    ap.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args = ap.parse_args()
    report, plate = args.report.resolve(), args.plate.resolve()
    motion = args.motion.resolve() if args.motion else None
    targets = [report,plate] + ([motion] if motion else [])
    require(len(set(targets))==len(targets) and all(not p.exists() for p in targets),'Use distinct fresh outputs')
    sequence = None
    compile_glsl.SHADERS = validate_gpu.SHADERS = args.shaders.resolve()
    digest = shader_digest()
    rows, counts = [], []
    with tempfile.TemporaryDirectory(dir=report.parent,prefix='waterfall-bank-') as scratch:
        runner = Runner(Path(scratch),args.cxx)
        runner.terrain_programs = {}
        for face, warm in ((Face('day'),False),(replace(Face('torch'),light=(1.,0.),lamp=(1.,.64,.25)),True)):
            backdrop = bank(SIZE,warm)
            bg_path = Path(scratch)/(face.label+'-bank.raw')
            write_background(bg_path,backdrop)
            if motion and not warm:
                sequence = moving_sheet(runner,motion,backdrop,bg_path)
            views = []
            for setting in (0,2):
                surface = render_case(runner,face,setting,17.,0,size=SIZE)
                result = draw_over(runner,runner.last_manifest,runner.last_output,bg_path,face.label+str(setting))
                error = check(result,surface,backdrop)
                # Repeat the draw in Iris's HDR attachment format. The uploaded destination and the final
                # blended result are both stored in binary16.
                hdr_source = render_case(runner,face,setting,17.,0,size=SIZE,color_format='RGBA16F')
                hdr = draw_over(runner,runner.last_manifest,runner.last_output,bg_path,face.label+str(setting)+'-half')
                hdr_error = check(hdr,hdr_source,backdrop,tolerance=.0006)
                counts.append(dict(light=face.label,streaks=setting,max_rgba_error=error,
                                   max_rgba16f_error=hdr_error))
                views.append(result)
            changed = sum(a!=b for ar,br in zip(*views) for a,b in zip(ar,br))
            require(changed>SIZE*SIZE//5,'Water did not visibly change over the bank')
            counts[-1]['changed_pixels'] = changed
            banner = [[(17,23,30)]*(SIZE*3) for _ in range(22)]
            for i,title in enumerate((face.label.upper()+' / EXPOSED BANK','WATER / STREAKS OFF','WATER / STANDARD')):
                draw_text(banner,i*SIZE+5,7,title)
            rows.extend(banner)
            for y in reversed(range(SIZE)):
                rows.append([display(p) for img in (backdrop,*views) for p in img[y]])
        gl = runner.gl
    require(shader_digest()==digest,'Shader tree changed during capture')
    png(plate,rows)
    with report.open('x',encoding='utf8') as output:
        json.dump(dict(ok=True,shader_sha256=digest,gl=gl,cases=counts,motion=sequence,source_alpha=.625,
                       background_transmission=.375,dimensions=[SIZE,SIZE],
                       scope='Actual gbuffers_water pair and native indexed source-over on a patterned opaque destination in RGBA32F and the pack HDR format RGBA16F. '
                             'Fixed material and supplied lightmap. Display uses sRGB only. No world, game ordering or FPS.'),output,indent=2,allow_nan=False)
        output.write('\n')
    print('PASS',digest,counts)


if __name__=='__main__':
    main()
