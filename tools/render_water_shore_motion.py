"""Render and verify 24 regular samples of the production spectral water and shore reflections."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import zlib

from compile_glsl import ROOT
import render_water_bench as bench
from render_water_fft_gallery import OPTIONS, capture, native_frames
from validate_gpu import Runner, require, shader_digest
from validate_gpu_water_transport import FORMATS

WIDTH, HEIGHT, FRAMES, FPS, PITCH = 320, 180, 24, 12, 35.
SIGNATURE = b'\x89PNG\r\n\x1a\n'


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def write_apng(path, scenes, width, height):
    # Each IDAT/fdAT is a full opaque frame. All sample delays are exactly 1/FPS.
    pack = struct.pack
    content = bytearray(SIGNATURE)
    content.extend(chunk(b'IHDR', pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)))
    content.extend(chunk(b'acTL', pack('>II', len(scenes), 0)))
    sequence = 0
    for index, raw in enumerate(scenes):
        content.extend(chunk(b'fcTL', pack('>IIIIIHHBB', sequence, width, height, 0, 0, 1, FPS, 0, 0)))
        sequence += 1
        data = zlib.compress(raw, 9)
        if index:
            content.extend(chunk(b'fdAT', pack('>I', sequence) + data))
            sequence += 1
        else:
            content.extend(chunk(b'IDAT', data))
    content.extend(chunk(b'IEND', b''))
    with path.open('xb') as stream:
        stream.write(content)


def verify_apng(path, scenes, width, height):
    data = path.read_bytes()
    require(data.startswith(SIGNATURE), 'Invalid PNG signature')
    offset = len(SIGNATURE)
    sequence = frame = 0
    tags = []
    while offset < len(data):
        length, kind = struct.unpack_from('>I4s', data, offset)
        payload = data[offset+8:offset+8+length]
        checksum, = struct.unpack_from('>I', data, offset+8+length)
        require(checksum == zlib.crc32(kind+payload), 'Invalid APNG chunk checksum')
        tags.append(kind)
        if kind == b'IHDR':
            require(struct.unpack('>IIBBBBB', payload) == (width,height,8,2,0,0,0), 'Wrong RGB canvas')
        elif kind == b'acTL':
            require(struct.unpack('>II', payload) == (len(scenes),0), 'Wrong frame/loop count')
        elif kind == b'fcTL':
            require(struct.unpack('>IIIIIHHBB',payload) == (sequence,width,height,0,0,1,FPS,0,0), 'Invalid frame timing or geometry')
            sequence += 1
        elif kind in (b'IDAT', b'fdAT'):
            if kind == b'fdAT':
                require(struct.unpack_from('>I', payload)[0] == sequence, 'APNG sequence mismatch')
                sequence += 1
                payload = payload[4:]
            require(zlib.decompress(payload) == scenes[frame], 'Encoded pixels differ from GPU readback')
            frame += 1
        offset += 12+length
    expected = [b'IHDR', b'acTL', b'fcTL', b'IDAT'] + [b'fcTL',b'fdAT']*(len(scenes)-1) + [b'IEND']
    require(tags == expected and offset == len(data), 'Incomplete, out-of-order or trailing APNG data')


def scanlines(rows):
    return b''.join(b'\0' + bytes(v for p in row for v in p) for row in rows)


def render(runner, cxx, output):
    bench.SUN = bench.unit((.15,.6,-.785))
    authored = bench.make_scene(PITCH, WIDTH, HEIGHT)
    # One pre-roll for a valid previous displacement on the first visible frame.
    times = [17 + index/FPS for index in range(-1,FRAMES)]
    fields, native_times, compute = native_frames(runner, cxx, times)
    require(max(abs(t-s) for t,s in zip(times,native_times)) < 2e-6, 'Compute frame cadence differs')
    mask = [[bool(p[0]) for p in row] for row in reversed(authored['mask'])]
    depth = list(reversed(authored['depth']))
    water = [(x,y) for y in range(HEIGHT) for x in range(WIDTH) if mask[y][x]]
    land = [(x,y) for y in range(HEIGHT) for x in range(WIDTH) if not mask[y][x]]
    solid = sum(depth[y][x][0] < 1. for x,y in land)
    shoreline = [(x,y) for x,y in water if any(0<=x+dx<WIDTH and 0<=y+dy<HEIGHT
                 and not mask[y+dy][x+dx] and depth[y+dy][x+dx][0]<1.
                 for dx,dy in ((4,0),(-4,0),(0,4),(0,-4)))]
    require(water and solid and shoreline, 'Fixed scene has no water, solid or shore samples')
    captions = [[(19,24,31)]*WIDTH for _ in range(26)]
    bench.draw_text(captions,5,3,'AURORASHADER GLSL / AUTHORED SHORE / 1X / 12 FPS')
    bench.draw_text(captions,5,15,'CUSTOM / 2 FFT / SSR / FOAM / SUN GLINT')
    headers = scanlines(captions)
    images, samples, comparisons, effects = [], [], [], []
    hashes = set()
    previous = first = None
    pairs = {v: runner.pair('composite1',dict(OPTIONS,WATER_SCREEN_REFLECTIONS=v)) for v in (0,1)}
    final = runner.pair('final',OPTIONS)
    for index,(seconds,field) in enumerate(zip(native_times[1:],fields[1:])):
        scene = capture(runner,PITCH,seconds,field,1,index,authored)
        require(scene['water_pixels']==len(water), 'Coverage changed')
        tex = [(n,img,FORMATS[n]) for n,img in scene['textures'].items()]
        tex += [('waterFftDisplacementSampler',field['displacement'],'RG32F'),
                ('waterFftPreviousDisplacementSampler',field['previous'],'RG32F'),
                ('waterFftMomentSampler',field['moments'],'RGBA32F')]
        optional = [n for n,_,_ in tex + scene['uniforms']]
        def draw(ssr):
            hdr=runner.render('shore resolve',pairs[ssr],WIDTH,HEIGHT,tex,scene['uniforms'],optional=optional)
            require(bench.finite_image(hdr), 'Non-finite shore radiance')
            display=runner.render('shore final',final,WIDTH,HEIGHT,[('colortex0',hdr,'RGBA32F')])
            require(bench.finite_image(display), 'Non-finite display color')
            return bench.display_rows(display)
        image = draw(1)
        if index in (0,FRAMES-1):
            control = draw(0)
            require(all(image[y][x]==control[y][x] for x,y in land), 'SSR altered land')
            effect = [tuple(a-b for a,b in zip(image[y][x],control[y][x])) for x,y in water]
            count = sum(any(v) for v in effect)
            edge = sum(image[y][x]!=control[y][x] for x,y in shoreline)
            require(count>0 and edge>0,'No visible SSR contribution in the near-shore water')
            comparisons.append(dict(frame=index,water_pixels_with_visible_ssr=count,near_shore_pixels_with_visible_ssr=edge))
            effects.append(effect)
        if first is None:
            first=image
        require(all(image[y][x]==first[y][x] for x,y in land),'Dry/sky pixels drifted')
        sample = dict(frame=index,shader_seconds=seconds)
        if previous is not None:
            sample['changed_water_from_previous'] = sum(image[y][x]!=previous[y][x] for x,y in water)
            sample['changed_near_shore_from_previous'] = sum(image[y][x]!=previous[y][x] for x,y in shoreline)
            require(sample['changed_water_from_previous']>0 and sample['changed_near_shore_from_previous']>0,
                    'Duplicate or static water sample')
        raw = scanlines(image)
        fingerprint = hashlib.sha256(raw).hexdigest()
        require(fingerprint not in hashes,'Duplicate rendered frame')
        hashes.add(fingerprint)
        sample['scene_rgb_scanlines_sha256'] = fingerprint
        images.append(headers + raw)
        samples.append(sample)
        previous=image
        print('Rendered {}/{} real frames'.format(index+1,FRAMES),flush=True)
    motion = sum(a!=b for a,b in zip(*effects))
    require(motion>0,'Isolated SSR contribution remained static')
    write_apng(output, images, WIDTH, HEIGHT+len(captions))
    verify_apng(output, images, WIDTH, HEIGHT+len(captions))
    return dict(scope='Authored static geometry and opaque radiance, plane vertex fixture, production water fragment, composite1 and final, native spectral compute and explicit CPU source-alpha composition. Synthetic scene, not an in-game recording.',
                display=dict(width=WIDTH,height=HEIGHT,caption_height=len(captions),frame_count=FRAMES,fps=FPS,seconds=FRAMES/FPS,
                             playback_speed=1,pitch_degrees=PITCH,eye=authored['eye'],world_sun=bench.SUN),
                settings=OPTIONS,water_pixels=len(water),static_nonwater_pixels=len(land),static_solid_pixels=solid,
                near_shore_water_pixels=len(shoreline),changed_nonwater_pixels=0,ssr_controls=comparisons,
                water_pixels_with_changed_isolated_ssr_between_endpoints=motion,frames=samples,
                apng_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),apng_bytes=output.stat().st_size,
                graphics_gl=runner.gl, compute_gl=compute['gl'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--expected-digest',required=True)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    output,report=((ROOT/p).resolve() for p in (args.output,args.report))
    require(output!=report and all(p.parent.is_dir() and p.drive==ROOT.drive and not p.exists() for p in (output,report)),
            'Use distinct, fresh output paths on the project drive')
    before=shader_digest()
    require(before==args.expected_digest,'Shader digest differs from requested source')
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-shore-motion-') as scratch:
        data=render(Runner(Path(scratch),args.cxx),args.cxx,output)
    require(before==shader_digest(),'Shaders changed during the render')
    data.update(shader_sha256=before,ok=True)
    with report.open('x',encoding='utf8') as stream:
        json.dump(data,stream,indent=2,allow_nan=False)
        stream.write('\n')
    print('PASS',FRAMES,'native frames,',data['apng_bytes'],'bytes;',data['ssr_controls'],flush=True)
