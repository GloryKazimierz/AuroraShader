"""Explain the two independent pixel walks for a 128-step underwater reflection.

Pass two 64 x 1080 bottom-up GPU readbacks of the final display pass. Only the
diagram is analytical. Labels and ticks stay outside the enlarged GPU crops.
"""
from hashlib import sha256
import math
from pathlib import Path

import render_water_bench as bench
from render_water_shore_scale import typeset
from validate_gpu import require
from water_horizon_reach import reach, WIDTH


def render(path, before, after):
    path = Path(path)
    case = reach(1080)
    low, high, zoom = 400, 555, 4
    left, right, top = 40, 342, 172
    width, height = 1280, 884
    deep, ink, muted = (9,24,37), (235,247,255), (165,195,212)
    mint, warm, line = (90,232,204), (255,179,118), (47,78,96)
    en, zh, mono = 'Segoe UI', 'Microsoft YaHei UI', 'Consolas'
    labels = []

    def text(x,y,size,value,color=ink,font=en,weight=600):
        labels.append((x,y,size,weight,color,value,font))

    frames = []
    for image in (before, after):
        require(len(image)==1080 and all(len(row)==WIDTH for row in image)
                and bench.finite_image(image),'Expected a finite 64 x 1080 display readback')
        frames.append(bench.display_rows(image[low:high+1]))
    probe = high-case['y']
    require(frames[0][probe][case['x']]!=frames[1][probe][case['x']],
            'No visible difference at the reflection probe')

    text(left,18,17,'A U R O R A    /    W A T E R    L A B',mint)
    text(left-2,41,41,'Why reflections vanish')
    text(517,51,27,'水下倒影为什么会消失？',muted,zh)
    text(970,23,19,'64 × 1080    /    90° vertical FOV',ink)
    text(970,53,17,'水下 17 毫米，仰角 20°',muted,zh,400)
    for x,title,note,color in [(left,'Before','修正前',warm),(right,'After','修正后',mint)]:
        text(x,118,26,title,color)
        text(x+101,124,19,note,muted,zh)
    text(665,122,20,'Row',muted)
    text(768,119,24,'Two independent paths')
    text(1054,123,19,'两条独立的路径',muted,zh)

    # Y decreases down the plate just as it does in the camera readback.
    # The first cell counts, so 128 visited rows end 127 below the start.
    def ordinate(row):
        return 211+round((case['y']-row)*1.42)

    walks = [(case['y'],math.floor(case['cap_screen'][1]),case['footprint_cells'],
              'Check water coverage','核对水面','Projected endpoint','水面投影终点'),
             (math.floor(case['first_screen'][1]),math.floor(case['hit_screen'][1]),
              case['trace_steps'],'Trace the reflection','追踪反射光线','Pool floor hit','命中池底')]
    ticks = []
    for start,finish,count,title,note,end,enote in walks:
        stop = start-127
        require(start-finish+1==count and finish<stop,'Expected a single-column overrun')
        y,limit,bottom = map(ordinate,(start,stop,finish))
        for row,color in ((start,ink),(stop,warm),(finish,mint)):
            text(662,ordinate(row)-13,24,str(row),color,mono)
        text(768,y-17,24,title)
        text(1054,y-12,19,note,muted,zh)
        text(767,y+40,42,str(count),mint,mono)
        text(859,y+52,22,'pixels required',muted)
        text(1054,y+54,18,f'需检查 {count} 格',muted,zh,400)
        text(768,limit-13,20,f'Old limit    /    {count-128} short',warm)
        text(1054,limit-12,18,f'原上限还差 {count-128} 格',warm,zh,400)
        text(768,bottom-13,20,end,mint)
        text(1054,bottom-12,18,enote,mint,zh,400)
        ticks.append((y,limit,bottom))

    text(40,827,18,'GPU   /   4× crop   /   Rows 400–555   /   Probe (32, 510)',ink)
    text(664,827,17,'合成测试池，非游戏截图。橙色刻度标出原来的 128 格上限。',muted,zh,400)
    board = typeset(width,height,labels,deep)

    def rect(x,y,w,h,color):
        for row in board[y:y+h]:
            row[x*3:(x+w)*3] = bytes(color)*w

    for y in (100,807):
        rect(40,y,width-80,1,line)
    rect(630,119,1,677,line)
    for y,limit,bottom in ticks:
        rect(735,y,4,limit-y,muted)
        rect(735,limit,4,bottom-limit,mint)
        rect(731,y-6,12,12,ink)
        rect(723,limit-2,28,5,warm)
        for k in range(10):
            rect(727+k,bottom-5+k,20-2*k,1,mint)

    for x,image in zip((left,right),frames):
        for i,row in enumerate(image):
            strip = b''.join(bytes(rgb)*zoom for rgb in row)
            for j in range(zoom):
                board[top+i*zoom+j][x*3:x*3+len(strip)] = strip
        for tick in (x-13,x+WIDTH*zoom+3):
            rect(tick,top+probe*zoom,10,zoom,mint)
        rect(x+case['x']*zoom,top-10,zoom,7,mint)

    bench.png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in board])
    return sha256(path.read_bytes()).hexdigest()
