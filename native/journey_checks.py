"""Deduplicate segment checks and summarize only observed transport quotes."""
import math
from datetime import datetime, timedelta


def leg_key(leg):
    return (leg['type'], leg['from'], leg['to'], leg['date'])


def verification_jobs(plans):
    jobs = {}
    for plan in plans:
        for leg in plan['legs']:
            if leg['type'] in ('train', 'flight') and leg['from'] != leg['to']:
                jobs.setdefault(leg_key(leg), leg)
    return list(jobs.values())


def summarize_leg(leg, result):
    rows = result.get('routes' if leg['type'] == 'train' else 'flightQuotes', [])
    valid = []
    for row in rows:
        if row.get('simulated') is not False or row.get('type') != leg['type']:
            continue
        if leg['type'] == 'flight':
            if (row.get('from'), row.get('to'), row.get('date')) != (leg['from'], leg['to'], leg['date']):
                continue
            offers = row.get('offers', [])
            if not offers:
                continue
            amount = min(o['fareCents'] for o in offers) / 100
            source = offers[0].get('source', '机票平台')
        else:
            if row.get('priceVerified') is not True:
                continue
            amount = row['fare']
            source = '12306'
        if isinstance(amount,bool) or not isinstance(amount,(int,float)) or not math.isfinite(amount) or amount<=0:
            continue
        valid.append(dict(code=row.get('code', row.get('flightNo', '')), dep=row.get('dep', ''),
                          arrivalTime=row.get('arrivalTime', ''), arrivalDay=row.get('arrivalDay', 0),
                          stationA=row.get('stationA', ''), stationB=row.get('stationB', ''),
                          price=amount, source=source, availability=row.get('availability', 'unknown')))
    if result.get('allFailed'):
        return dict(state='error', detail='；'.join(result.get('warnings', [])) or '本段来源本次查询失败', rows=[])
    return dict(state='checked' if valid else 'empty', rows=valid,
                detail=f'已查到{len(valid)}条班次/席别' if valid else '本次未返回可核验班次', fetchedAt=result.get('fetchedAt'))


def leg_description(leg, checks):
    if leg['type'] == 'ground':
        return '接驳距离、耗时和费用：当前来源不提供，需要地图实际核对'
    value = checks.get(leg_key(leg), {})
    if value.get('state') == 'checking':
        return '正在查询实际班次和参考价…'
    if value.get('state') in ('error', 'empty'):
        return value['detail']
    if value.get('state') == 'checked':
        return value['detail'] + (' · 采集 '+str(value['fetchedAt']) if value.get('fetchedAt') else '') + '\n' + '\n'.join(
            f"{r['code']}  {r['stationA']} {r['dep']} → {r['stationB']} {r['arrivalTime']}"
            + (f" +{r['arrivalDay']}天" if r['arrivalDay'] else '')
            + f"  ¥{r['price']:.2f} · {r['source']} · " + {'available':'有票','unavailable':'无票'}.get(r['availability'],'余票未知')
            for r in sorted(value['rows'], key=lambda r: r['price'])[:3])
    return '已排队，按来源限频依次查询'


TRANSFER_NOTE = '规划预留假设：铁路同站30分钟，异站或站名未知90分钟，含飞机180分钟；中间接驳另加市内60/跨城180分钟，自填公里按30公里/小时估算。非官方最短换乘时间，实际路况、换站和安检仍需核对。'


def transfer_minutes(previous_leg, previous_row, leg, row, ground):
    """Conservative planning inputs, not verified transport or airport requirements."""
    if previous_leg['type'] == 'flight' or leg['type'] == 'flight':
        minutes = 180
    else:
        station = str(previous_row.get('stationB') or '').strip()
        minutes = 30 if station and station == str(row.get('stationA') or '').strip() else 90
    for segment in ground:
        km = segment.get('estimateKm')
        if isinstance(km, (int, float)) and not isinstance(km, bool) and math.isfinite(km) and 0 < km <= 3000:
            minutes += math.ceil(km * 2)
        else:
            minutes += 60 if segment['from'] == segment['to'] else 180
    return minutes


def row_times(leg, row):
    days = row.get('arrivalDay', 0)
    if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 7:
        raise ValueError('invalid arrival day')
    start = datetime.strptime(leg['date'] + ' ' + row['dep'], '%Y-%m-%d %H:%M')
    end = datetime.strptime(leg['date'] + ' ' + row['arrivalTime'], '%Y-%m-%d %H:%M') + timedelta(days=days)
    if end <= start:
        raise ValueError('invalid duration')
    return start, end


def advance_plan_dates(plans, checks):
    """Keep all reachable arrivals so station-specific buffers do not discard a connection."""
    for plan in plans:
        states = []; previous_leg = None; ground = []
        for leg in plan['legs']:
            if leg['type'] == 'ground':
                if states:
                    leg['date'] = min(end for end, _ in states).date().isoformat()
                    ground.append(leg)
                continue
            if states:
                # Unknown next station must not skip a day that a same-station connection could use.
                earliest = min(end for end, _ in states)
                if leg['date'] < earliest.date().isoformat():
                    leg['date'] = earliest.date().isoformat()
            value = checks.get(leg_key(leg), {})
            rows = value.get('rows', []) if value.get('state') == 'checked' else []
            following = []; valid = False
            for row in rows:
                if row.get('availability') == 'unavailable':
                    continue
                try:
                    departure, end = row_times(leg, row)
                    valid = True
                    if not states or any(departure >= arrival + timedelta(minutes=transfer_minutes(previous_leg, before, leg, row, ground)) for arrival, before in states):
                        following.append((end, row))
                except (ValueError, KeyError, TypeError):
                    pass
            if valid and states and not following:
                leg['date'] = (datetime.fromisoformat(leg['date']) + timedelta(days=1)).date().isoformat()
            if not following:
                break
            states = following; previous_leg = leg; ground = []


def ground_budget(leg):
    """Planning assumptions, not a local taxi tariff or platform quote."""
    distance = leg.get('estimateKm')
    if isinstance(distance,(int,float)) and not isinstance(distance,bool) and math.isfinite(distance) and 0<distance<=3000:
        return (math.ceil(max(10,distance*2)),math.ceil(max(20,distance*4)),f'按自填{distance:g}公里、2–4元/公里预算')
    local = leg['from']==leg['to']
    return (20,160,'暂按市内10–40公里、2–4元/公里预算') if local else (160,1200,'暂按跨城80–300公里、2–4元/公里预算')


def plan_cost_reference(plan, checks):
    fare=0;low=0;high=0;missing=0;groups=[];ground=[]
    for leg in plan['legs']:
        if leg['type']=='ground':
            a,b,_=ground_budget(leg);low+=a;high+=b
            if groups:ground.append(leg)
        else:
            value=checks.get(leg_key(leg),{})
            rows=[r for r in value.get('rows',[]) if r.get('availability')!='unavailable' and not isinstance(r.get('price'),bool) and isinstance(r.get('price'),(int,float)) and math.isfinite(r['price']) and r['price']>0] if value.get('state')=='checked' else []
            groups.append((leg,rows,ground));ground=[]
            if rows:fare+=min(r['price'] for r in rows)
            else:missing+=1
    timing='partial' if missing else 'single';selected=[]
    if not missing and len(groups)>1:
        states=[(None,0,[])];invalid=False
        previous_leg=None
        for leg,rows,ground in groups:
            following=[]
            for row in rows:
                try:
                    start,end=row_times(leg,row)
                except (ValueError,KeyError,TypeError):invalid=True;continue
                eligible=[s for s in states if s[0] is None or s[0]+timedelta(minutes=transfer_minutes(previous_leg,s[2][-1],leg,row,ground))<=start]
                if eligible:
                    previous=min(eligible,key=lambda s:s[1])
                    chosen=dict(row,date=leg['date'])
                    if previous[0] is not None:
                        chosen['transferMinutes']=transfer_minutes(previous_leg,previous[2][-1],leg,row,ground)
                        chosen['gapMinutes']=int((start-previous[0]).total_seconds()//60)
                    following.append((end,previous[1]+round(row['price']*100),previous[2]+[chosen]))
            states=following;previous_leg=leg
        if states:
            _,cents,selected=min(states,key=lambda s:s[1]);fare=cents/100;timing='matched'
        else:timing='unknown' if invalid else 'unmatched'
    fare=round(fare,2)
    title='已知部分参考' if missing else '组合费用参考'
    if timing in ('unknown','unmatched'):title='各段低价参考（未确认衔接）'
    amount=f'¥{math.ceil(fare+low)}–{math.ceil(fare+high)}' if low!=high else f'¥{math.ceil(fare+low)}'
    detail=((f'按预留假设匹配票价 ¥{fare:.2f} + ' if timing=='matched' else f'已查各段最低票价 ¥{fare:.2f} + ') if fare else '票价尚未返回；')+f'接驳预算 ¥{low}–{high}'
    if missing:detail+=f'；还有{missing}个交通段未计价'
    if timing=='unmatched':detail+='；当前日期下未找到满足换乘预留假设的班次'
    if timing=='unknown':detail+='；部分班次缺少有效起降时刻，无法核对衔接'
    return dict(label=f'{title} {amount}',detail=detail,missing=missing,low=fare+low,high=fare+high,timing=timing,selected=selected)


def ground_override_key(query,plan,index):
    leg=plan['legs'][index]
    return '|'.join([query['from'],query['to'],plan['title'],str(index),leg['from'],leg['to']])
