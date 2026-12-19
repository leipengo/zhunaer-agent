"""Stateless search and inspection, shared by the chat tool, terminal and Web UI."""
from __future__ import annotations
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from . import intent, source, pictures


def _attempt(fn, arg):
    try:
        return fn(*arg)
    except Exception:
        return None


def _parallel(fn, args):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lambda a: _attempt(fn,a),args))


def _candidates(q,warnings):
    districts = [x for x in q['district'].split('、') if x] or ['']
    if len(q['cities'])*len(districts)>6:
        warnings.append('本次最多查六组城市与地段，可分批补查。')
    args = [(city,q['mode'],district or q['keyword'],q['villa'],q['maximum'],24)
            for city in q['cities'] for district in districts][:6]
    if not q['district'] and q['keyword'] and len(args) == 1 and q['keyword'] != '车库':
        args.append((q['cities'][0],q['mode'],'',q['villa'],q['maximum'],24))
    if q['district'] and q['keyword']:
        args.extend((city,q['mode'],q['keyword'],q['villa'],q['maximum'],24)
                    for city in q['cities'][:6-len(args)])
    results = _parallel(source.search,args)
    cards = {}
    for arg,page in zip(args,results):
        if page is None:
            warnings.append(arg[0]+(arg[2] or '全市')+'列表未读到，可能受网络或站点验证限制。')
            continue
        for item in page:
            scores=intent.rank(q,item)
            if not scores:
                continue
            # Garage searches cannot be satisfied with parking spaces alone.
            if q['keyword']=='车库' and not re.search('车房|车库|库门',item['title']+item['description']):
                continue
            item.update(scores)
            cards[item['url']]=item
    ranked=sorted(cards.values(),key=lambda r:(-r['score'], -len(r['matched']),-int(bool(r.get('area')))))
    # Protect city diversity and avoid spending all requests on one repeated ad.
    chosen=[]; seen=set()
    for attr in ('city','community','url'):
        used=set()
        for row in ranked:
            if len(chosen)>=9: break
            if row[attr] in used: continue
            used.add(row[attr])
            if row['url'] not in seen:
                chosen.append(row)
                seen.add(row['url'])
    return chosen


def run(text: str, url=None, *, visual=True):
    if not isinstance(text,str) or not 0<len(text.strip())<=600:
        raise ValueError('请用 1 至 600 字说明需求')
    if re.search(r'(?<!\d)1[3-9]\d{9}(?!\d)|\d{15,}',text):
        raise ValueError('请移除手机号或证件号后再搜索')
    links=re.findall(r'https://m\.fang\.com/(?:esf|zf)/[a-z]+/\d+_\d+\.html', text)
    if links:
        url=url or links[-1]
        for link in links:
            text=text.replace(link,'')
    q=intent.parse(text)
    for label in ('露台','厨房','卫生间','卧室'):
        if label in text and label not in q['features'] and '不要'+label not in text:
            q['features'].append(label)
    warnings=[]
    answer=dict(query=q,items=[],warnings=warnings,checked_at=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='minutes'))
    if any(re.search(r"\d{7,}|街道.{2,}|路.{1,}[号栋]", part) for part in q["district"].split("、")):
        raise ValueError("请只填写城市、片区或小区名")
    if q['maximum'] is not None and not 0<q['maximum']<1_000_000_000:
        raise ValueError("请核对预算")
    if url:
        if not isinstance(url,str) or not source._DETAIL.fullmatch(url):
            raise ValueError('请使用房天下手机站的房源详情链接')
        candidates=[{'url':url}]
        q['questions']=[]
    else:
        if q['questions']:return answer
        if not any(c in source.CITIES for c in q['cities']):
            warnings.append('当前来源暂不支持这座城市，请换一个地区。')
            return answer
        candidates=_candidates(q,warnings)
    rows=[];seen=set()
    failed=0
    for card,row in zip(candidates,_parallel(source.detail,[(c['url'],) for c in candidates])):
        if not row:
            failed+=1
            continue
        for k in ['district','community','area','rooms']:
            if not row.get(k) and card.get(k): row[k]=card[k]
        if card.get('description'):
            row['description']=(row['description']+'，'+card['description']).strip('，')
        if url:
            q['mode']=q['mode'] or row['mode']
            q['cities']=q['cities'] or [row['city']]
        evidence=intent.rank(q,row)
        if evidence is None:
            if url:warnings.append('此条详情与现有条件有冲突，已排除。')
            continue
        if q['villa'] and '别墅' in evidence['pending'] and not url:continue
        if q['keyword']=='车库' and not re.search('车房|车库|库门',row['title']+row['description']) and not url:continue
        if '地段' in evidence['pending'] and not url:continue
        ident=(row['city'],row['community'],row['price'],row['area'],row['rooms'])
        if ident in seen:continue
        seen.add(ident)
        row.update(evidence)
        rows.append(row)
    rows.sort(key=lambda r:(r['score'],r['published']),reverse=True)
    if failed:warnings.append(f'{failed} 条详情未读到，已跳过，未使用列表价格替代。')
    if not rows:
        warnings.append('当前公开样本没有可核对的房源。可调整区域或发来一条具体房源链接。')
        return answer
    if len(q['cities'])>1:
        # Show the strongest option per searched city before duplicating locations.
        first = {}
        for row in rows:
            first.setdefault(row['city'],row)
        rows=list(first.values())+[row for row in rows if row != first[row['city']]]
    rows=rows[:4]
    if q['min_rooms']:
        rows.sort(key=lambda r: (-r['score'],r['rooms'] != q['min_rooms']))
    pictures.illustrate(rows,q['features'],warnings,inspect=bool(url),visual=visual)
    rows.sort(key=lambda r: (not bool(r.get('annotations')), -r['score']))
    for row in rows:
        row.pop('images',None);row.pop('plans',None)
        row.setdefault('annotations',[])
    answer['items']=rows
    return answer
