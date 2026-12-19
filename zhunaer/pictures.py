"""Bounded public image downloads and non-destructive evidence overlays."""
from __future__ import annotations
import base64
import io
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageOps
from . import ocr, vision
from .net import get_bytes


def jpg(img, quality=90):
    data = io.BytesIO()
    img.save(data, 'JPEG', quality=quality, optimize=True)
    return data.getvalue()


def photo(url):
    try:
        raw = get_bytes(url, timeout=6, limit=4_000_000)
        with Image.open(io.BytesIO(raw), formats=['JPEG','PNG','WEBP']) as im:
            if im.width * im.height > 12_000_000 or min(im.size) < 80:
                return None
            im.thumbnail((1440,1440), Image.Resampling.LANCZOS)
            im = ImageOps.exif_transpose(im).convert('RGB')
            im.info.clear()
            return jpg(im,92)
    except Exception:
        return None


@lru_cache(maxsize=24)
def font(size):
    for path in ('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
                 '/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc',
                 '/System/Library/Fonts/STHeiti Medium.ttc', 'C:/Windows/Fonts/msyh.ttc'):
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size, index=2 if 'CJK' in path else 0)
            except OSError:
                pass
    return None


def render(jpeg, marks):
    """Draw numbered outlines and captions below the image, keeping plan text visible."""
    if not marks:
        return jpeg
    im = Image.open(io.BytesIO(jpeg)).convert('RGB')
    if im.width < 700 and im.height/im.width < 3:
        im = im.resize((700, int(700*im.height/im.width)),Image.Resampling.LANCZOS)
    w,h = im.size
    size = max(20, round(w/38))
    face = font(size)
    line = round(size*1.65)
    out = Image.new('RGB',(w,h+line*len(marks)+size),'#103C36')
    out.paste(im)
    draw = ImageDraw.Draw(out)
    colors = ['#FFE06A','#72E6CB','#FFB188','#9CD9FF']
    lw = max(3,round(w/300))
    for i,mark in enumerate(marks):
        x,y,r,b = (round(mark['x']*w),round(mark['y']*h),
                   round((mark['x']+mark['w'])*w),round((mark['y']+mark['h'])*h))
        pad = lw*2 if mark['source']=='图中文字' else 0
        rect = (max(1,x-pad),max(1,y-pad),min(w-1,r+pad),min(h-1,b+pad))
        color = colors[i%4]
        draw.rectangle(rect,outline='#073934',width=lw+3)
        draw.rectangle(rect,outline=color,width=lw)
        nface = face or ImageFont.load_default(size=size)
        for cx,cy in [(max(size,min(w-size, x-size)),max(size,min(h-size,y-size))), (size,h+size+i*line)]:
            rad = round(size*.72)
            draw.ellipse((cx-rad,cy-rad,cx+rad,cy+rad),fill=color,outline='#073934',width=2)
            draw.text((cx,cy),str(i+1),fill='#073934',anchor='mm',font=nface)
        caption = mark['label']+'  ·  '+mark['source']+'线索' if face else 'See details in report'
        draw.text((size*2,h+size+i*line),caption,anchor='lm',font=nface,fill='#FAF9F4')
    return jpg(out)


def select(row, n, garage):
    """Prioritize plans, exterior and lower-level shots, then spread out the sample."""
    plans = row.get('plans',[])
    shots = [u for u in row.get('images',[]) if u not in plans]
    if not shots:
        return plans[:n]
    choices = ([1, .6, 0, .5, .8, .22, .4, .7, .9] if garage else
               [0, .5, .8, 1, .2, .65, .4, .1, .9])
    picked = list(plans[:min(2,max(1,n//2))])
    picked += [shots[round((len(shots)-1)*p)] for p in choices]
    return list(dict.fromkeys(picked+plans+shots))[:n]


def illustrate(rows, features, warnings, *, inspect=False, visual=True):
    if not rows:
        return
    cloud = visual and vision.configured()
    garage = any(i in features for i in ['车库','车库入户','独立车库','可关门','内门入户'])
    limits = [10] if inspect else ([4,3,2,1] if cloud and features else [2,2,2,2])
    tasks = [(i,u) for i,row in enumerate(rows[:len(limits)]) for u in select(row,limits[i],garage)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        data = [(i,u,p) for (i,u),p in zip(tasks,pool.map(photo,[t[1] for t in tasks])) if p]
    if not data:
        warnings.append('暂未取得可用图片，已保留挂牌信息与原链接。')
        return
    groups = [[] for _ in data]
    if cloud and features:
        try:
            groups = vision.locate([p for _,_,p in data],features)
        except vision.VisionError as exc:
            warnings.append(str(exc))
    elif visual and features:
        warnings.append('未接入视觉模型。仅在支持的 Mac 上定位图中文字，不推断照片中的物体。')
    hits = 0
    galleries = [[] for _ in rows]
    for (i,url,jpeg),marks in zip(data,groups):
        plan = url in rows[i].get('plans',[])
        if plan:
            marks = [m for m in marks if m['source'] != '视觉识别' or m['label'].startswith('图纸·')]
        if plan and not marks and features:
            marks = ocr.locate(jpeg,features)
        marks = marks[:4]
        hits += len(marks)
        picture = render(jpeg,marks)
        preview = 'data:image/jpeg;base64,'+base64.b64encode(picture).decode('ascii')
        galleries[i].append(dict(preview=preview,annotations=marks,caption='户型图' if plan else '房源展示图'))
    for row, pictures in zip(rows,galleries):
        pictures.sort(key=lambda p:(bool(p['annotations']),p['caption']=='户型图',len(p['annotations'])),reverse=True)
        if pictures:
            row['gallery']=pictures[:10] if inspect else [pictures[0]]+[p for p in pictures[1:] if p['annotations']][:2]
            row['preview']=pictures[0]['preview']
            row['annotations']=pictures[0]['annotations']
    if not hits and features:
        warnings.append('抽查的图片中没有足够依据做标注，未画猜测框。可点核查详情查看更多图片。' if not inspect
                        else '本次未定位到明确证据，请向经纪人索取对应位置的原图或连续视频。')
    if len(data)<len(tasks):
        warnings.append('部分图片未能加载，仅展示读取成功的图片。')
