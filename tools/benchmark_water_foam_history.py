"""Compare two waterfall draws on a fixed 320 x 192 crop, with local foam alone.

GPU queries exclude linking, readbacks and inputs. Count the exact outputs
selected by each shader. A matching resolved scene and the same valid prior
frame isolate temporal history. This does not measure game FPS.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics
import tempfile

import validate_gpu_impact_foam_temporal as test
from validate_gpu import Runner, require, write_text, quote, shader_digest


def stats(values):
    q = statistics.quantiles(values, n=10, method='inclusive')
    return dict(n=len(values), median_us=statistics.median(values), p10_us=q[0], p90_us=q[-1])


def paired(r, key, shaders, outputs):
    # Allocate enough attachments for both draws, and bind the actual count
    # per program. The last draw is always the first variant in the pair.
    records, diffs, raw = [[], []], [], []
    counts = [len(s[1]) for s in shaders]
    template = outputs[1][0].with_suffix('.txt').read_text('utf8')
    require(template.count('capture_all\n') == 1, 'Expected MRT reference')
    tail = template.split('\n', 1)[1].replace('capture_all\n', '')
    for i in (0,1):
        target = r.scratch / (key + str(i) + '.raw')
        spec = target.with_suffix('.txt')
        prefix = 'shaders {} {}\n'.format(*map(quote, shaders[i][0]))
        require(tail.count(quote(outputs[1][0])) == 1, 'Unknown target')
        write_text(spec, prefix + tail.replace(quote(outputs[1][0]), quote(target)))
        ns = r.call('--time-render-pair', spec, *shaders[1-i][0], counts[i], counts[1-i])['gpu_nanoseconds']
        require(target.read_bytes() == outputs[i][0].read_bytes(), 'Timed RGBA draw changed')
        require(len(ns) == 64 and all(0 < x < 1e9 for x in ns), 'Invalid GPU time')
        order = [i,1-i,1-i,i]*16
        raw.append(dict(order=order, nanoseconds=ns))
        for flag,value in zip(order,ns):
            records[flag].append(value/1000.)
        for j in range(0,len(ns),2):
            ab = dict(zip(order[j:j+2],ns[j:j+2]))
            diffs.append((ab[1]-ab[0])/1000.)
    return dict(old=stats(records[0]), new=stats(records[1]), paired=stats(diffs),
                targets=counts, runs=raw, rgba_exact=True)


def check(r, roots):
    opts = dict(test.bank.imp.OPTS)
    opts.update(test.bank.FLAGS)
    opts.update(WATER_IMPACT_FOAM=1, WATER_FOAM=1, WATER_IMPACT_RIPPLES=0,
                WATER_TEMPORAL=1, SCENE_COLOR_MODE=1, BLOOM_STRENGTH=0.)
    before, after = roots
    writer, reader, digests = [], [], []
    for root in roots:
        digests.append(test.bind(root))
        writer.append(test.program(r, 'composite1', opts))
        reader.append(test.program(r, 'composite5', opts))
    require([s[1] for s in writer+reader] == [(0,), (0,9), (0,12), (0,12)], 'Wrong output slots')
    cam, tex, blocked, groups = test.fixture(r, opts)
    n = test.W*test.H
    zero = r.scratch / 'zero.bin'
    zero.write_bytes(bytes(n*test.PIXEL.size))
    prev, now = test.uniforms(cam,5), test.uniforms(cam,6)
    color = test.draw(r, 'seed', writer[0], tex, prev)[0]
    feedback = {k:tex[k] for k in ('colortex7','colortex8','depthtex0')}
    feedback.update(colortex0=color, colortex3=zero, colortex12=zero)
    seed = test.draw(r, 'seed_history', reader[0], feedback, prev)[12]
    require(all(0.<p[3]<1. for p in test.pixels(seed,groups['lip'])), 'Expected valid baseline history')
    scenes = [test.draw(r, 'plane'+str(i), s, tex, now) for i,s in enumerate(writer)]
    require(scenes[0][0].read_bytes() == scenes[1][0].read_bytes(), 'Pre-filter color changed')
    feedback.update(colortex0=scenes[1][0], colortex12=seed, colortex9=scenes[1][9])
    draws = [test.draw(r, 'feedback'+str(i), s, feedback, now) for i,s in enumerate(reader)]
    markers = [p[0] for p in test.pixels(scenes[1][9], range(n))]
    require(set(markers)=={0.,1.}, 'Bad mask')
    changed = 0
    for tag,a,b in zip(markers,*(test.pixels(g[0],range(n)) for g in draws)):
        require(all(map(math.isfinite,a+b)) and a[3]==b[3], 'Invalid color or alpha')
        if a!=b:
            require(tag==1., 'History change leaked outside the contact')
            changed+=1
    require(changed>100, 'Missing temporal difference')
    # Remove all local light evidence while retaining the packed face tags,
    # or invalidate only the sheet. Neither should invalidate history.
    unlit = r.scratch / 'unlit-tags.raw'
    tags = test.pixels(tex['colortex8'],range(n))
    unlit.write_bytes(b''.join(test.PIXEL.pack(p[0],0.,0.,p[3]) for p in tags))
    controls = {}
    for label, tag in [('unlit',unlit), ('untagged',blocked)]:
        mask = test.draw(r, label, writer[1], dict(tex,colortex8=tag), now)[9]
        controls[label] = sum(p[0]!=0. for p in test.pixels(mask,range(n)))
        require(controls[label]==0, 'Unverified foam rejected history')
    result = dict(ok=True, scope=__doc__, shader_sha256=digests[1], baseline_sha256=digests[0],
                  graphics=r.gl, resolution=[test.W,test.H], marked=int(sum(markers)),
                  changed=changed, unchanged_outside_mask=True, controls=controls,
                  scene_sha256=hashlib.sha256(scenes[1][0].read_bytes()).hexdigest(),
                  composite1=paired(r,'capture',writer,scenes),
                  composite5=paired(r,'resolve',reader,draws))
    require([test.bind(before),test.bind(after)]==digests and shader_digest()==digests[1],
            'Shader changed during queries')
    return result


def main(sequence=Runner):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=test.gpu.SHADERS)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    out = args.report.resolve()
    roots = [args.baseline.resolve(),args.shaders.resolve()]
    require(args.cxx and not out.exists() and all(root not in out.parents for root in roots),
            'Supply a new report outside both trees')
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='contact-time-') as tmp:
        record = check(sequence(Path(tmp),args.cxx),roots)
    with out.open('x',encoding='utf8',newline='\n') as f:
        f.write(json.dumps(record,indent=2,allow_nan=False)+'\n')
    print(record['marked'],record['changed'],record['composite1']['paired'],record['composite5']['paired'])


if __name__=='__main__':
    main()
