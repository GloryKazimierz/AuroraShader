"""Revisit the night pool with real composite1 and final programs.

This synthetic test holds geometry and lighting fixed. It bypasses bloom
and the temporal resolve, samples one second at 20 Hz and plays it at half
speed. No frame interpolation, game capture or frame-time claim.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile
import zlib

import validate_gpu_waterfall_glow as glow
from validate_gpu import require, Runner, shader_digest

FRAMES = 21
W, H = 1000, 352


def render(runner):
    opts = glow.settings(1)
    test = glow.test
    cam, variants, groups = glow.fixture(runner, opts, glow.captures(opts))
    water = test.program(runner, 'composite1', opts)
    final = runner.pair('final', opts), (0,)
    require(water[1] == (0, 9), 'No impact data')
    frames, trace = [], []
    mask = None
    for i in range(FRAMES):
        u = glow.lighting(cam, 3*i, 'night')
        scene = test.draw(runner, f'water{i}', water, variants['night'], u)
        markers = scene[9].read_bytes()
        if mask is None:
            mask = markers
        require(mask == markers, 'Mask changed across phases')
        image = test.draw(runner, f'display{i}', final, {'colortex0':scene[0]}, {})[0]
        rgba = test.pixels(image, range(glow.N))
        require(all(all(map(math.isfinite,p)) for p in rgba), 'Non-finite display values')
        lip = groups['lip']
        y = sum(glow.luma(rgba[k]) for k in lip)/len(lip)
        row = lip[0]//glow.W
        crop = []
        for j in range(54):
            first = (row+17-j)*glow.W+40
            line = bytearray()
            for p in rgba[first:first+240]:
                line += bytes(min(255,max(0,round(v*255))) for v in p[:3])*4
            crop.append(line)
        frames.append(crop)
        trace.append(dict(seconds=17.+i/20, mean_lip_display=y,
                          scene_sha256=hashlib.sha256(scene[0].read_bytes()).hexdigest(),
                          display_sha256=hashlib.sha256(image.read_bytes()).hexdigest()))
        if i%5 == 0:
            print(i, y, flush=True)
    require(len({t['display_sha256'] for t in trace}) == FRAMES, 'Repeated display')
    require(max(t['mean_lip_display'] for t in trace)-min(t['mean_lip_display'] for t in trace)>.005,
            'Missing light motion')
    return frames, trace


def animate(path, frames):
    bg, mint, ink, muted = (8,21,35),(101,235,210),(239,246,251),(163,192,208)
    labels = [(20,12,17,600,mint,'A U R O R A    /    W A T E R','Segoe UI'),
              (19,39,27,600,ink,'Bioluminescent foam','Segoe UI'),
              (317,43,21,400,ink,'瀑布入水处的夜光泡沫','Microsoft YaHei UI'),
              (719,14,16,600,muted,'GPU    /    SYNTHETIC    /    0.5x','Segoe UI'),
              (719,45,16,400,muted,'合成水池    ·    半速回放','Microsoft YaHei UI')]
    for x,value in ((20,'0 s'),(480,'0.5 s'),(951,'1 s')):
        labels.append((x,317,16,600,muted,value,'Segoe UI'))
    board = glow.typeset(W,H,labels,bg)
    require(all(row[-24:] == bytes(bg)*8 for row in board), 'Labels outside frame')

    def chunk(tag, payload):
        return struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload))

    data = bytearray(b'\x89PNG\r\n\x1a\n')
    data += chunk(b'IHDR',struct.pack('>IIBBBBB',W,H,8,2,0,0,0))
    data += chunk(b'acTL',struct.pack('>II',FRAMES,0))
    seq = 0
    for i,frame in enumerate(frames):
        for j,row in enumerate(frame):
            for k in range(4):
                board[80+4*j+k][60:2940] = row
        n = round(960*i/(FRAMES-1))
        for row in board[305:309]:
            row[60:2940] = bytes(mint)*n+bytes((44,75,90))*(960-n)
        raw = b''.join(b'\0'+row for row in board)
        require(len(raw) == (W*3+1)*H, 'Bad frame size')
        delay = 10 if i==FRAMES-1 else 1
        data += chunk(b'fcTL',struct.pack('>IIIIIHHBB',seq,W,H,0,0,delay,10,0,0))
        seq += 1
        payload = zlib.compress(raw,6)
        if i:
            data += chunk(b'fdAT',struct.pack('>I',seq)+payload)
            seq += 1
        else:
            data += chunk(b'IDAT',payload)
    data += chunk(b'IEND',b'')
    with path.open('xb') as fp:
        fp.write(data)


def main(sequence=Runner):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders', type=Path, default=glow.gpu.SHADERS)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--plate', type=Path, required=True)
    p.add_argument('--cxx', default=shutil.which('g++'))
    args = p.parse_args()
    root = args.shaders.resolve()
    out, path = args.report.resolve(), args.plate.resolve()
    require(args.cxx and out != path and all(not t.exists() and root not in t.parents for t in (out,path)),
            'Supply two fresh outputs outside the shader tree')
    digest = glow.bind(root)
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='foam-light-') as tmp:
        r = sequence(Path(tmp),args.cxx)
        frames,trace = render(r)
    require(shader_digest()==digest, 'Shader changed')
    animate(path,frames)
    result = dict(ok=True, shader_sha256=digest, graphics=r.gl, scope=__doc__,
                  plate_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  sample_hz=20, playback_hz=10, last_frame_seconds=1., frames=trace)
    with out.open('x',encoding='utf8',newline='\n') as fp:
        fp.write(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
