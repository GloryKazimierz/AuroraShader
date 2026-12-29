"""Real-time FFT shore comparison. Each displayed sample has its own native draws."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from statistics import mean
import subprocess
import tempfile
import threading

import render_water_shore_breakup as banks
from render_water_shore_breakup import W, H, LOW, HIGH, OPTIONS
from render_water_shore_scale import typeset
from render_water_shore_motion import FPS, write_apng, verify_apng
import validate_gpu as gpu
from validate_gpu import require

WIDTH, HEIGHT = 2*W+48, 4*H+166
COUNT = 2*FPS+1


class Sequence(gpu.Runner):
    """Each pass uses the ordinary renderer, with a shared OpenGL context."""
    def __enter__(self):
        self.process = subprocess.Popen([str(self.executable), '--render-stream'],
                                        env=self.environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, encoding='utf8')
        return self

    def call(self, command, manifest):
        require(command == '--render', 'Only untimed draws in the sequence')
        self.process.stdin.write(manifest.resolve().as_posix()+'\n')
        self.process.stdin.flush()
        timer = threading.Timer(120, self.process.kill)
        timer.start()
        try:
            line = self.process.stdout.readline()
        finally:
            timer.cancel()
        require(line, 'Sequence stopped or exceeded the two-minute draw deadline')
        payload = json.loads(line)
        require(payload.get('ok') and payload['output'] == self.last_expected_path(manifest),
                'Render stream failure: '+line[:500])
        if self.gl is None:
            self.gl = payload['gl']
        require(payload['gl'] == self.gl, 'Driver changed')
        return payload

    @staticmethod
    def last_expected_path(manifest):
        return manifest.with_suffix('.raw').resolve().as_posix()

    def __exit__(self, kind, error, traceback):
        self.process.stdin.close()
        try:
            status = self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            raise
        diagnostic = self.process.stderr.read()
        self.process.stdout.close()
        self.process.stderr.close()
        if kind is None:
            require(status == 0 and not diagnostic.strip(), 'Sequence exited with diagnostics: '+diagnostic)


def layout():
    mint, warm, ink, muted = (99,236,206), (255,190,134), (239,248,255), (168,196,209)
    labels = []
    def label(x, y, size, text, color, face='Segoe UI', weight=600):
        labels.append((x,y,size,weight,color,text,face))
    label(24,11,20,'A U R O R A    /    W A T E R   L A B',mint)
    label(508,12,17,'FFT   /   12 FPS   /   17–19 s   /   OPENGL',muted)
    label(24,48,23,'Before',warm)
    label(118,51,19,'旧版    ·    连续白边',ink,'Microsoft YaHei UI')
    label(24,4+2*H+88,23,'After',mint)
    label(118,4+2*H+91,19,'新版    ·    泡沫随波聚散',ink,'Microsoft YaHei UI')
    label(24,HEIGHT-32,16,'Synthetic shore   /   Two seconds, replayed   /   2× crop',muted)
    label(573,HEIGHT-32,16,'合成测试场景   ·   循环播放   ·   非游戏截图',muted,'Microsoft YaHei UI')
    background = (9,25,38)
    board = typeset(WIDTH, HEIGHT, labels, background)
    require(all(r[-48:] == bytes(background)*16 for r in board), 'Caption exceeds the safe area')
    return board


def pack(background, index, images):
    canvas = list(background)
    for top, image in zip((82, 2*H+126), images):
        for y,pixels in enumerate(image):
            row = bytearray(background[top+2*y])
            row[72:-72] = b''.join(bytes(p)*2 for p in pixels)
            canvas[top+2*y] = canvas[top+2*y+1] = row
    span = round(2*W*index/(COUNT-1))
    line = bytearray(background[40])
    line[72:-72] = bytes((99,236,206))*span+bytes((43,73,90))*(2*W-span)
    canvas[40] = canvas[41] = canvas[42] = line
    return b''.join(b'\0'+row for row in canvas)


def render(runner, cxx, trees):
    hashes = {name:banks.bind(tree) for name,tree in trees.items()}
    common = banks.shared_sources(OPTIONS)
    require(hashes['before'] != hashes['after'], 'Choose two revisions')
    for tree in trees.values():
        banks.bind(tree)
        require(banks.shared_sources(OPTIONS) == common, 'Only the optical resolve may differ')
    slab = banks.fixture()
    vertex = runner.scratch/'water-plane.vert'
    gpu.write_text(vertex,banks.VERTEX)
    fields,times,driver = banks.gallery.native_frames(runner,cxx,[17.+i/FPS for i in range(-1,COUNT)])
    bg = layout()
    frames, evidence, previous = [], [], {}
    for i,(field,t) in enumerate(zip(fields[1:],times[1:])):
        data = banks.capture(runner,slab,OPTIONS,t,field,vertex)
        versions = {}
        for name,root in trees.items():
            require(banks.bind(root) == hashes[name], 'Shaders changed while capturing')
            versions[name] = banks.resolve(runner,data,OPTIONS,1)
        old,new = versions.values()
        require(old[:LOW]==new[:LOW] and old[HIGH:]==new[HIGH:], 'Land changed')
        require(old[H//2-8:H//2+8] == new[H//2-8:H//2+8], 'Mid-channel changed')
        final = runner.render('Shore motion display',runner.pair('final',OPTIONS),W,H*2,
                              [('colortex0',old+new,'RGBA32F')])
        require(banks.bench.finite_image(final), 'Invalid display')
        images = [banks.bench.display_rows(final[j*H:(j+1)*H]) for j in range(2)]
        frames.append(pack(bg,i,images))
        stats = dict(seconds=t)
        for name,frame in versions.items():
            edge = [sum(p[c]*w for c,w in enumerate((.2126,.7152,.0722)))
                    for y in (LOW,HIGH-1) for p in frame[y][8:-8]]
            stats[name+'_edge_mean'] = mean(edge)
            if i:
                stats[name+'_mean_step'] = mean(abs(a-b) for a,b in zip(edge,previous[name]))
            previous[name] = edge
        evidence.append(stats)
        print('Frame',i+1,'of',COUNT,'at',t,flush=True)
    require(len(frames)==COUNT and all(e['after_mean_step']>0 for e in evidence[1:]), 'Static frame')
    return frames, dict(ok=True, shader_sha256=hashes, shared_sources=common, frames=evidence,
                        fps=FPS, resolution=[WIDTH,HEIGHT], native_crop=[W,H], options=OPTIONS,
                        compute=driver['gl'], graphics=runner.gl, identical_land_and_center=True,
                        scope='Native FFT, plane capture, two production resolves, shared final. '
                              'First water rows in linear luminance. Fixed synthetic camera, '
                              'no interpolation or historical foam. Playback speed is unrelated to game FPS.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args=p.parse_args()
    trees=dict(before=args.baseline.resolve(),after=args.shaders.resolve())
    output,report=args.output.resolve(),args.report.resolve()
    require(args.cxx and output!=report and all(p.parent.is_dir() and not p.exists() and
            not any(t in p.parents for t in trees.values()) for p in (output,report)), 'Choose fresh paths and a compiler')
    with tempfile.TemporaryDirectory(dir=report.parent,prefix='foam-frames-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            frames,results=render(runner,args.cxx,trees)
    write_apng(output,frames,WIDTH,HEIGHT)
    verify_apng(output,frames,WIDTH,HEIGHT)
    results.update(apng_sha256=hashlib.sha256(output.read_bytes()).hexdigest())
    gpu.write_text(report,json.dumps(results,indent=2,allow_nan=False)+'\n')
    print('PASS',len(frames),'individually verified frames')


if __name__=='__main__':
    main()
