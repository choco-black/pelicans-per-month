"""Public v1 acceptance tests. Never execute a submitted document."""
import math
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

COLORS = ('#ef4444', '#fbbf24', '#2563eb')
BALLS = ('ball-red', 'ball-yellow', 'ball-blue')
SIDES = ('left', 'right')
TIMES = range(121)
SVG = '{http://www.w3.org/2000/svg}'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def num(n, attr):
    value = float(n.get(attr, 'nan'))
    need(math.isfinite(value), f'{attr} 缺失或非有限数')
    return value


def line_coords(n):
    if 'transform' in n.attrib:
        return None
    coords = []
    for attr in ('x1', 'y1', 'x2', 'y2'):
        raw = n.get(attr)
        if raw is None:
            value = 0.0
        else:
            try:
                value = float(raw)
            except ValueError:
                return None
            if not math.isfinite(value):
                return None
        coords.append(value)
    return tuple(coords)


def is_spoke(n):
    coords = line_coords(n)
    if coords is None:
        return False
    x1, y1, x2, y2 = coords
    dx1, dy1 = x1 - 600, y1 - 690
    dx2, dy2 = x2 - 600, y2 - 690
    on_rim1 = abs(math.hypot(dx1, dy1) - 120) <= 2
    on_rim2 = abs(math.hypot(dx2, dy2) - 120) <= 2
    if (x1 == 600 and y1 == 690 and on_rim2) or (x2 == 600 and y2 == 690 and on_rim1):
        return True
    if on_rim1 and on_rim2 and dx1 * dx2 + dy1 * dy2 < 0:
        span = math.hypot(x2 - x1, y2 - y1)
        return span > 0 and abs(dx1 * dy2 - dy1 * dx2) / span <= 2
    return False


def is_road(n):
    coords = line_coords(n)
    if coords is None:
        return False
    x1, y1, x2, y2 = coords
    return y1 == y2 == 810 and x1 <= 0 and x2 >= 3500


def solid(n, attr='fill'):
    need(re.fullmatch('#[a-fA-F0-9]{6}',n.get(attr,'')), f'{attr} 应为六位颜色')


def object_at(parent, name, kind):
    node = next((n for n in parent if n.get('id') == name), None)
    need(node is not None and node.tag == SVG+kind, f'需要直接子元素 {kind}#{name}')
    need('transform' not in node.attrib, f'{name} 不可附加静态变换')
    return node


def track(svg, name):
    n = object_at(svg, name, 'g' if name in ('wheel','ground') else 'circle')
    if n.tag == SVG+'circle':
        solid(n)
        need(num(n,'cx') == num(n,'cy') == 0, '圆心设为 0 0')
        r = num(n,'r')
        if name in BALLS:
            need(r==18 and n.get('fill').lower()==COLORS[BALLS.index(name)], '球半径或颜色错误')
        elif name.startswith('wing'):
            need(8<=r<=26, '翅尖半径错误')
        else:
            need(7<=r<=24, '踏点半径错误')
    anim = n.findall(SVG+'animateTransform')
    need(len(anim)==1, f'{name} 需要一条动画轨道')
    attrs = dict(anim[0].attrib)
    data = attrs.pop('values','').split(';')
    rotation = name=='wheel'
    need(attrs==dict(attributeName='transform', type='rotate' if rotation else 'translate',
                     dur='6s', repeatCount='indefinite'), '动画属性与 TASK.md 不符')
    need(len(data)==121,'需要 121 个关键帧')
    frames = []
    for i, item in enumerate(data):
        parts = item.split()
        need(len(parts)==(3 if rotation else 2) and all(
            re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?',s) for s in parts), f'第 {i} 帧请使用空格分隔的十进制数')
        p = tuple(map(float,parts))
        need(all(math.isfinite(v) for v in p), '坐标溢出')
        frames.append(p)
    return frames


def ball(i,j):
    cycle = (i-40*j)%60
    sign = 1 if cycle<30 else -1
    t = cycle%30
    if t<=24:
        u = t/24
        return 600+sign*(365*u-130),400-1280*u*(1-u)
    return 600+sign*(235-105*(t-24)/6),400


def wing(i,j):
    t = (i-10*j)%20
    return 600+(2*j-1)*(130+105*min(t/14,(20-t)/6)),400


def evaluate(svg):
    results = {}
    def run(name, fn):
        try:
            fn()
            results[name] = None
        except (ValueError, TypeError, OverflowError) as e:
            results[name] = str(e)[:160] or '无效数据'

    def scene():
        ids = [n.get('id') for n in svg.iter() if 'id' in n.attrib]
        need(len(ids)==len(set(ids)), '重复 ID')
        need('transform' not in svg.attrib,'画布不能变换')
        need(len(list(svg.iter(SVG+'animateTransform')))==9,'需要九条轨道')
        for n in svg.iter():
            need(not {'display','visibility','opacity','fill-opacity','stroke-opacity','stop-opacity','mask','clip-path'} & n.attrib.keys(),
                 '验收画面请勿使用隐藏、透明、遮罩或裁切属性')
        order = {n.get('id'): i for i, n in enumerate(svg) if 'id' in n.attrib}
        wings = [order[f'wing-{s}'] for s in SIDES if f'wing-{s}' in order]
        balls = [order[name] for name in BALLS if name in order]
        need(len(wings) == len(SIDES) and len(balls) == len(BALLS) and min(balls) > max(wings),
             '三个球须作为直接子元素绘制在双侧翅尖上方')

    def bird():
        bird = object_at(svg,'pelican','g')
        body = object_at(bird,'body-shape','ellipse')
        solid(body)
        need(500<=num(body,'cx')<=700 and 300<=num(body,'cy')<=540
             and num(body,'rx')>=55 and num(body,'ry')>=55,'检查身体位置与半径')
        bill = next((n for n in bird if n.get('id')=='bill'),None)
        need(bill is not None and bill.tag in (SVG+'path',SVG+'polygon')
             and (bill.get('d') or bill.get('points')), '缺少喙部图形')
        need('transform' not in bill.attrib, 'bill 不可附加静态变换')
        solid(bill)

    def rim():
        wheel = object_at(svg,'wheel','g')
        r = object_at(wheel,'rim','circle')
        solid(r,'stroke')
        need([num(r,k) for k in ('cx','cy','r')]==[600,690,120],'轮圈几何错误')
        need(any(is_spoke(n) for n in wheel.findall(SVG+'line')), '缺少从轮心到轮缘的辐条')

    def road():
        g = object_at(svg,'ground','g')
        need(any(is_road(n) for n in g.findall(SVG+'line')), '检查地平线位置和长度')

    def compare(name, target):
        for i,p in enumerate(track(svg,name)):
            q = target(i)
            if name=='wheel':
                ok = abs(p[0]-q[0])<=0.5 and p[1:]==q[1:]
            else:
                ok = math.dist(p,q)<=2
            need(ok,f'{i*50} ms 应为 {tuple(round(v,2) for v in q)}，得到 {p}')

    def contact():
        for j,name in enumerate(BALLS):
            points = track(svg,name)
            for i in TIMES:
                t = (i-40*j)%60
                if t%30>=24 or t%30==0:
                    side = SIDES[int(0<t<=30)]
                    w = tracks['wing-'+side]
                    need(math.dist(points[i],w[i])<=2, f'{name} 在 {i*50} ms 未接住')

    run('scene',scene)
    run('pelican',bird)
    run('rim',rim)
    run('road',road)
    run('wheel',lambda: compare('wheel',lambda i:(9*i,600,690)))
    run('ground',lambda: compare('ground',lambda i:(-6*math.pi*i,0)))
    tracks = {}
    for j,side in enumerate(SIDES):
        name = 'pedal-'+side
        run(name,lambda: compare(name,lambda i:(600+(2*j-1)*48*math.cos(i*math.pi/20),
                                                690+(2*j-1)*48*math.sin(i*math.pi/20))))
        name = 'wing-'+side
        run(name,lambda: compare(name,lambda i:wing(i,j)))
        if results[name] is None:
            tracks[name] = track(svg,name)
    for j,name in enumerate(BALLS):
        run(name,lambda: compare(name,lambda i:ball(i,j)))
    run('contact', contact if len(tracks)==2 else lambda: need(False,'请先修复翅尖轨道'))
    return results


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    from ppm import check_html
    if len(sys.argv) != 2:
        print('用法: python3 acceptance.py <pelican.html>', file=sys.stderr)
        sys.exit(1)
    try:
        root = check_html(Path(sys.argv[1]).read_bytes())
    except (OSError, UnicodeDecodeError, ValueError, ET.ParseError) as e:
        print(f'错误: {e}', file=sys.stderr)
        sys.exit(1)
    results = evaluate(root)
    for k,v in results.items():
        print(k, v or 'PASS')
    print(f'{sum(v is None for v in results.values())}/{len(results)}')
    sys.exit(int(any(results.values())))
