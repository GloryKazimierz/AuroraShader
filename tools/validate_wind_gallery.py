"""Recompute the wind viewer data from the exact RGB strips and GPU reports.

The small PNG reader only supports render_water_bench.png's unfiltered
8-bit RGB rows in one IDAT. Never resample, color convert or interpolate.
"""
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import struct
import zlib


DOCS = Path(__file__).resolve().parents[1]/'docs'
LABELS = ('baseline','candidate')


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def frames(path,digest,count):
    data = path.read_bytes()
    check(sha256(data).hexdigest()==digest,path.name+' checksum')
    width = 96*count
    check(data[:8]==b'\x89PNG\r\n\x1a\n' and data[12:16]==b'IHDR'
          and data[16:29]==struct.pack('>IIBBBBB',width,144,8,2,0,0,0)
          and data[37:41]==b'IDAT',path.name+' layout')
    size, = struct.unpack('>I',data[33:37])
    raw = zlib.decompress(data[41:41+size])
    stride = 3*width+1
    check(len(raw)==144*stride and not any(raw[::stride]),path.name+' scanlines')
    for i in range(count):
        start = 1+288*i
        yield b''.join(raw[y:y+288] for y in range(start,len(raw),stride))


def measure(rgb):
    # 64 x 120 inside a 96 x 144 crop, using an additional four rows of
    # real samples on either side. Normalize at each pixel before averaging.
    red = rgb[::3]
    total = clipped = residual = 0
    contrast = 0.
    for y in range(12,132):
        for x in range(16,80):
            i = y*96+x
            a,b,c = red[i-384],red[i],red[i+384]
            diff = abs(2*b-a-c)
            total += b
            clipped += b==255
            residual += diff
            contrast += diff/max(1,2*b+a+c)
    area = 64*120
    return (total/area,clipped/area,residual/(2*area),contrast/area)


def present(values):
    red,clipped,_,contrast = values
    return [round(v,2) for v in (100*contrast,red,100*clipped)]


def report(name):
    data = json.loads((DOCS/'validation'/('WATER_WIND_'+name+'.json')).read_text('utf8'))
    check(data['ok'],name+' failed')
    return data


def collect():
    sample = report('PHASES')
    check(sample['samples']==17 and sample['pitch_and_light_deg']==35 and sample['cycle_s']==200,'Phases')
    angles = {}
    first = {}
    for name in ('GPU','ANGLES'):
        data = report(name)
        check(data['shader_sha256']==sample['shader_sha256'],'Different shaders')
        motion = data['motion']
        check(motion['display_region_xywh']==[16,12,64,120] and len(motion['times_s'])==12,'Crop')
        for label in LABELS:
            for key,row in motion[label]['angles'].items():
                strip = list(frames(DOCS/'images'/row['file'],row['sha256'],12))
                if key=='35':
                    first[label] = strip[0]
                stats = list(map(measure,strip))
                avg = list(map(mean,zip(*stats)))
                # solar_motion.stats averages half-code residuals in one pass.
                # Recreate that exact sum before the single final division.
                avg[2] = sum(round(s[2]*15360) for s in stats)/(15360*len(stats))
                check([s[1] for s in stats]==row['clipped_per_frame'] and
                      avg[:3]==[row['mean_red'],row['clipped_mean'],row['crest']['mean']],row['file'])
                angles.setdefault(key,[]).append(present(avg))
    check(sorted(angles)==['15','25','35','55','75'] and all(len(p)==2 for p in angles.values()),'Angles')
    pairs = []
    series = {}
    for label in LABELS:
        filename = f'phase-{label}-35-17.png'
        series[label] = list(frames(DOCS/'images'/filename,sample['strips'][filename],17))
        check(series[label][0]==first[label],'The two 35 degree studies disagree')
    for index,row in enumerate(sample['rows']):
        seconds = (17.375+index*200/17)%200
        check(row['index']==index and row['phase_s']==seconds,'Phase spacing')
        pair = [round(seconds,2)]
        for label in LABELS:
            raw = series[label][index]
            item = row[label]
            measured = measure(raw)
            check(sha256(raw).hexdigest()==item['rgb_sha256'] and
                  measured[:3]==(item['mean_red'],item['clipped'],item['crest']),'Individual sample')
            pair.append(present(measured))
        pairs.append(pair)
    check(len(pairs)==17,'Sample count')
    return dict(angles=angles,phases=pairs)


def validate():
    html = (DOCS/'water-wind.html').read_text('utf8')
    rows = [s.removeprefix('const study=') for s in html.splitlines() if s.startswith('const study=')]
    check(len(rows)==1 and json.loads(rows[0])==collect(),'Wind viewer data does not match GPU readbacks')


if __name__=='__main__':
    validate()
    print('PASS: all five angle pairs and 17 paired phase samples')
