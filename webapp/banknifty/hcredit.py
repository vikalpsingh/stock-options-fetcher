"""Far-month BANKNIFTY discovery. No broker writes. V6 owns execution."""
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from math import exp, isfinite
from statistics import median
from .market import universe, require, RATE
from .condor import sessions
from .engine import evaluate
from .hcredit_limits import HC_EXECUTION_MAX

METHODS=('ATM fast credit','Premium equilibrium iron fly','Premium balance iron condor','OTM high credit')
FUTURE_FLY=4
SAFE_CONDOR,SPOT_CONDOR,FUTURE_CONDOR=5,6,7
OFFSET_CONDORS=(SAFE_CONDOR,SPOT_CONDOR,FUTURE_CONDOR)
LIVE_METHODS=METHODS+('Futures ATM iron fly','SAFE iron condor','Strict Spot OTM Iron Condor','Futures Iron Condor')
MAX_LOSS_PER_LOT = HC_EXECUTION_MAX
DEFAULT=dict(method=FUTURE_CONDOR,smart=False,cmp=False,deep_buy=False,timeout=10,hourly=True,width=600,offset=300,lots=1,horizon=20,calendar=False,minimum=20,
             target=25,stop=30,days=10,credit=7000,loss=MAX_LOSS_PER_LOT,stage=50000,pe=15000,ce=15000,
             allocation=50,ratio=.75,excellent=3,good=5,acceptable=10,tolerance=50,centre=0)


def settings(raw):
    require(isinstance(raw,dict) and set(raw)<=set(DEFAULT),'Check HCredit settings.')
    p={**DEFAULT,**raw}
    for k,v in p.items():
        require(type(v) is bool if k in ('calendar','hourly','smart','cmp','deep_buy') else type(v) in (int,float) and isfinite(v) and v>=0,
                'Invalid setting '+k)
    for k,allowed in dict(method=range(len(LIVE_METHODS)),width=range(200,1001,100),offset=range(0,1201,100),timeout=range(5,11),
                          lots=range(1,5),target=(15,25,35,50,65),days=(5,7,10,15),horizon=(15,20,25,30)).items():
        require(type(p[k]) is int and p[k] in allowed,'Check '+k)
    if p['smart']:
        require(p['method']==FUTURE_CONDOR and not p['centre'] and p['offset'] in (300,600,900,1200)
                and p['width'] in (300,400,500,600),'Select an optimizer combination.')
    elif p['method']==SAFE_CONDOR:
        require(not p['centre'],f'{LIVE_METHODS[SAFE_CONDOR]} uses the BANKNIFTY CMP only.')
    elif p['method'] in OFFSET_CONDORS:
        require(not p['centre'] and 100<=p['offset']<=600 and p['width']>=500,
                'Offset condors require automatic centre, 100–600 offset and 500–1000 hedges.')
    require(20<=p['minimum'] and 0<p['stop']<=100 and 0<p['allocation']<=50 and p['ratio']>=.75
            and 0<p['credit'] and 0<p['loss']<=MAX_LOSS_PER_LOT and all(0<p[k]<=HC_EXECUTION_MAX for k in ('stage','pe','ce'))
            and 0<p['excellent']<p['good']<p['acceptable'],'Check risk limits or balance bands.')
    return p


def expiries(master,today,p):
    choices=universe(master,today)[0]
    rows=[dict(expiry=e,days=d,sessions=sessions(today,e,True)) for e,d in sorted(choices.items())[1:]
          if d>=p['minimum']]
    require(rows,'No subsequent listed BANKNIFTY monthly expiry meets the minimum.')
    return sorted(rows,key=lambda r:abs((r['days'] if p['calendar'] else r['sessions'] or 9999)-p['horizon']))


def frame_direction(frame):
    stats=frame.get('values') or {}
    if any(stats.get(k) is None for k in ('plus_di','minus_di')):
        return 'Unavailable'
    return {'BULL':'Bullish','BEAR':'Bearish','MIXED':'Neutral'}.get(frame.get('bias'),'Unavailable')


def nearest_hundred(value):
    from decimal import Decimal,ROUND_HALF_UP
    return int(Decimal(str(value)).quantize(Decimal('1E2'),rounding=ROUND_HALF_UP))


def condor_future(future):
    # A directional fly and the condor can share the feed, never the rounding rule.
    if not future.get('price'):
        return future
    return dict(future,strike=nearest_hundred(future['price']),rule='Nearest 100')


def hourly_strike(value,frame,now,*,directional=True):
    from decimal import Decimal
    from nifty_options_engine.directional_trend import timestamp
    direction=frame_direction(frame)
    try:
        age=(now-timestamp(frame['asof'])).total_seconds()
        # Candle timestamps denote the opening time. Use the desk's 1h freshness limit.
        if not 3600<=age<=7500:
            direction='Unavailable'
    except (KeyError,TypeError,ValueError,AttributeError):
        direction='Unavailable'
    price=Decimal(str(value))
    nearest=nearest_hundred(price)
    lower=int(price//100)*100
    if directional and direction=='Bullish':
        return lower+100,direction,'Next higher 100'
    if directional and direction=='Bearish':
        return lower-(100 if price==lower else 0),direction,'Next lower 100'
    return nearest,direction,'Nearest 100'


def attach_future(m,master,book,now,*,hourly=False):
    from app_time import get_quote_age_seconds
    contracts=[r for r in master if r.get('name')=='BANKNIFTY' and r.get('exchange')=='NFO'
               and r.get('instrument_type')=='FUT' and r.get('instrument_token')
               and str(r.get('expiry'))[:10]==m['expiry']]
    m['future_fly']=dict(issue='No unique listed BANKNIFTY future for this expiry.')
    if len(contracts)!=1:
        return
    symbol=contracts[0]['tradingsymbol']
    q=book.get('NFO:'+symbol) or {}
    value=q.get('last_price')
    if type(value) not in (int,float) or not isfinite(value) or value<=0:
        m['future_fly']=dict(issue='Same-expiry futures LTP unavailable.')
        return
    age=get_quote_age_seconds(q,now)
    hour=m.get('frames',{}).get('60minute',{})
    strike,direction,rule=hourly_strike(value,hour,now,directional=hourly)
    other,_,other_rule=hourly_strike(value,hour,now,directional=not hourly)
    m['alternate_future']=dict(strike=other,rule=other_rule)
    issue=None
    if age is None or not -1<=age<=15:
        issue='Stale or missing same-expiry futures quote. Refresh before review.'
    m['future_fly']=dict(symbol=symbol,price=value,strike=strike,direction=direction,rule=rule,
                         hour_asof=hour.get('asof'),at=str(q.get('timestamp') or ''),issue=issue)


def usable(l):
    return all(type(l.get(k)) in (int,float) and isfinite(l[k]) and l[k]>0
               for k in ('bid','ask','bid_qty','ask_qty','last_price')) and l['bid']<=l['ask'] and (
                   l.get('age') is not None and -1<=l['age']<=15)


def deep_buy_allowed(leg,p,buy):
    return bool(buy and leg.get('deep_checked_at') and p and p.get('deep_buy')
                and p.get('cmp') and p.get('method')==SAFE_CONDOR and not p.get('smart')
                and leg.get('ask_qty',0)>1000)


def hedge_quote_issue(leg,allow_depth=False,delayed=False):
    age=leg.get('age')
    if age is None or not isfinite(age) or age < -1 or (age>15 and not delayed):
        return 'Quote timestamp missing or stale · refresh depth'
    def positive(key):
        v=leg.get(key)
        return type(v) in (int,float) and isfinite(v) and v>0
    if not all(positive(k) for k in ('bid','ask','bid_qty','ask_qty')) or leg['ask']<leg['bid']:
        return 'Missing or crossed two-sided depth · refresh quotes'
    # A deep OTM BUY in CMP mode is priced at the executable ask. Never
    # manufacture an LTP, sum worse levels, or relax freshness or spread.
    if not positive('last_price') and not (allow_depth and leg['ask_qty']>1000):
        return ('LTP missing · best ask quantity '+str(leg['ask_qty'])+' must exceed 1,000 for depth-only BUY'
                if allow_depth else 'Option LTP missing')
    return None


def wing_keys(pe,ce,width):
    # Shared by executable and indicative baskets: protective BUY, then SELL per wing.
    return [(pe-width,'PE'),(pe,'PE'),(ce+width,'CE'),(ce,'CE')]


def safe_condor_keys(spot,step=100):
    """Round each target away from spot. Never widen a wing to replace a missing listing."""
    require(isfinite(spot) and spot>0,'Index CMP unavailable')
    def strike(percent):
        rounding=ROUND_FLOOR if percent<100 else ROUND_CEILING
        units=Decimal(str(spot))*percent/(100*step)
        return int(units.to_integral_value(rounding=rounding))*step
    return [(strike(96),'PE'),(strike(97),'PE'),(strike(104),'CE'),(strike(103),'CE')]


def wing_widths(legs):
    return (legs[1]['strike']-legs[0]['strike'],legs[2]['strike']-legs[3]['strike'])


class PremiumEquilibriumService:
    def __init__(self,m,p):
        self.spot=m['spot']
        self.future=m.get('future_fly',{})
        self.index={(l['strike'],l['instrument_type']):l for l in m['chain'].values() if l['expiry']==m['expiry'] and l.get('underlying','BANKNIFTY')=='BANKNIFTY'}
        strikes=sorted(k for k,t in self.index if t=='CE' and (k,'PE') in self.index)
        require(strikes,'No listed same-expiry pairs.')
        self.atm=min(strikes,key=lambda k:abs(k-m['spot']))
        rows=[]
        cross=None
        prev=None
        for k in strikes:
            c,b=self.index[k,'CE'],self.index[k,'PE']
            if not usable(c) or not usable(b):
                prev=None
                continue
            cm,bm=[(l['bid']+l['ask'])/2 for l in (c,b)]
            diff=cm-bm
            if prev and prev[1]*diff<0:
                cross=prev[0]+prev[1]*(k-prev[0])/(prev[1]-diff)
            if diff==0:
                cross=k
            prev=k,diff
            pct=200*abs(diff)/(cm+bm)
            spread=max(100*(l['ask']/l['bid']-1) for l in (c,b))
            rows.append(dict(books=[{key:l.get(key) for key in ('bid','ask','volume','oi','asof')} for l in (c,b)],strike=k,ce=c['last_price'],pe=b['last_price'],cm=cm,pm=bm,difference=abs(diff),
                imbalance=pct,score=max(0,100-pct),spread=spread,bidDiff=c['bid']-b['bid'],
                depth=min(c['bid_qty'],c['ask_qty'],b['bid_qty'],b['ask_qty']),
                forward=k+exp(RATE*m['dte']/365)*diff))
        valid=[r for r in rows if r['spread']<=m['spread_limit']]
        near=sorted(valid,key=lambda r:abs(r['strike']-self.atm))[:9]
        implied=median(r['forward'] for r in near) if len(near)>=2 else None
        cluster=[r for r in valid if abs(r['strike']-(implied or self.atm))<=1500] or valid
        if cluster and min(r['imbalance'] for r in cluster)>p['acceptable']:
            cluster=valid
        best=min(cluster,key=lambda r:(r['difference'],r['imbalance'],r['spread'],-r['depth'],
                                     abs(r['strike']-(implied or self.atm))),default=None)
        self.best=best
        label=next((k for k in ('excellent','good','acceptable') if best and best['imbalance']<=p[k]),'unreliable')
        label={'acceptable':'approximate','unreliable':'poor'}.get(label,label)
        self.report=dict(rows=rows,atm=self.atm,best=best,implied=implied,cross=cross,label=label,
                         warning=not implied or any(abs(r['forward']-implied)>p['tolerance'] for r in near))

    def legs(self,p,future=None):
        method=p['method']
        if method==SAFE_CONDOR and not p.get('_legacy'):
            require(not p['centre'],f'{LIVE_METHODS[SAFE_CONDOR]} uses BANKNIFTY CMP only.')
            return self.listed(safe_condor_keys(self.spot),p)
        if method in OFFSET_CONDORS:
            smart=method==FUTURE_CONDOR and p.get('smart')
            require(not p['centre'] and (smart or p['offset'] in range(100,601,100) and p['width'] in range(500,1001,100)),
                    'Choose 100–600 offset and 500–1000 hedges.')
        balanced=method in (1,2,SAFE_CONDOR)
        if balanced and not p['centre']:
            require(self.best,'No reliable same-strike quotes.')
        k=p['centre'] or (self.best['strike'] if balanced else self.atm)
        if method in (FUTURE_FLY,FUTURE_CONDOR):
            require(not p['centre'],'Futures ATM uses the rounded futures strike only.')
            require(not self.future.get('issue') and self.future.get('strike'),
                    self.future.get('issue') or 'Same-expiry futures price unavailable.')
            k=condor_future(self.future)['strike'] if method==FUTURE_CONDOR else (future or self.future)['strike']
        elif method!=SPOT_CONDOR:
            require(any(r['strike']==k for r in self.report['rows']),'Centre unavailable or stale.')
        off=p['offset'] if method in (2,3,*OFFSET_CONDORS) else 0
        w=p['width']
        pe,ce=k-off,k+off
        if method==SPOT_CONDOR:
            pe=max((s for s,t in self.index if t=='PE' and s<=self.spot-off),default=None)
            ce=min((s for s,t in self.index if t=='CE' and s>=self.spot+off),default=None)
            require(pe and ce,'No listed strikes beyond both spot offsets.')
        return self.listed(wing_keys(pe,ce,w),p)

    def listed(self,keys,p):
        for i,key in enumerate(keys):
            require(key in self.index,'Missing listed contract '+str(key))
            strike,kind=key
            otm=strike<self.spot if kind=='PE' else strike>self.spot
            leg=self.index[key]
            issue=hedge_quote_issue(leg,i in (0,2) and otm and p.get('cmp') and not p.get('smart'),
                                    deep_buy_allowed(leg,p,otm and i in (0,2)))
            if issue:
                raise ValueError(f'{strike} {kind} · {issue}')
        return [self.index[key]['tradingsymbol'] for key in keys]


PremiumBalanceStrikeEngine=PremiumEquilibriumService


def basket_metrics(legs,values,costs,p,model):
    """Signed cash flows, in BUY PE, SELL PE, BUY CE, SELL CE order."""
    from math import log
    from statistics import NormalDist
    qty=legs[0]['quantity']
    width=p['width']
    if p['method'] in (1,FUTURE_FLY):
        k=legs[1]['strike']
        require([(l['option_type'],l['transaction_type'],l['strike']) for l in legs]==[
            ('PE','BUY',k-width),('PE','SELL',k),('CE','BUY',k+width),('CE','SELL',k)]
            and qty>0 and all(l['quantity']==qty for l in legs)
            and len({l.get('expiry') for l in legs})==1,'Invalid iron fly structure')
    if p['method']==SAFE_CONDOR and not p.get('_legacy'):
        widths=wing_widths(legs)
        require(min(widths)>0 and legs[1]['strike']<legs[3]['strike'] and qty>0
                and all(l['quantity']==qty for l in legs) and len({l['expiry'] for l in legs})==1
                and [(l['option_type'],l['transaction_type']) for l in legs]==
                [('PE','BUY'),('PE','SELL'),('CE','BUY'),('CE','SELL')],'Invalid SAFE iron condor')
        width=max(widths)
    elif p['method'] in OFFSET_CONDORS:
        pe,ce=legs[1]['strike'],legs[3]['strike']
        require(pe<ce and qty>0 and all(l['quantity']==qty for l in legs)
                and len({l['expiry'] for l in legs})==1 and
                [(l['option_type'],l['transaction_type'],l['strike']) for l in legs]==[
                    ('PE','BUY',pe-width),('PE','SELL',pe),('CE','BUY',ce+width),('CE','SELL',ce)],
                'Invalid offset condor structure.')
        if p['method'] in (SAFE_CONDOR,FUTURE_CONDOR):
            require(ce-pe==2*p['offset'],'Short offset changed.')
    gross=sum(values)
    net=gross-costs
    risk=width*qty-net
    lo=legs[1]['strike']-net/qty
    hi=legs[3]['strike']+net/qty
    pop=None
    if model and net>0 and risk>0 and lo>0:
        forward,sd,_=model
        if forward>0 and sd>0:
            normal=NormalDist()
            def cdf(x):
                return normal.cdf((log(x/forward)+sd*sd/2)/sd)
            pop=100*(cdf(hi)-cdf(lo))
    return dict(units=qty,width=width,exposure=width*qty,points=gross/qty,gross=gross,
                gross_loss=width*qty-gross,net=net,risk=risk,lower=lo,upper=hi,pop=pop,
                target=net*p['target']/100,stop=risk*p['stop']/100,
                max_ratio=net/risk if risk>0 else None)


def qualify(c,m,p):
    legs=c['legs']
    qty=legs[0]['quantity']
    confirmed=m.get('confirmed_prices',{})
    values=[]
    for l in legs:
        sell=l['transaction_type']=='SELL'
        px=confirmed.get(l['tradingsymbol'])
        if px is None:
            px=min(l['price'],l['bid']) if sell else max(l['price'],l['ask'])
        values.append(px*qty*(1 if sell else -1))
    from .summary import distribution
    model=distribution(m)
    metrics=basket_metrics(legs,values,c['costs'],p,model)
    widths=wing_widths(legs)
    safe=p['method']==SAFE_CONDOR and not p.get('_legacy')
    if safe:
        require([(l['strike'],l['option_type']) for l in legs]==safe_condor_keys(m['spot']),
                f'BANKNIFTY CMP changed {LIVE_METHODS[SAFE_CONDOR]} strikes. Refresh and review.')
        metrics.update(wing_widths=widths)
    net,risk,stop,target=(metrics[k] for k in ('net','risk','stop','target'))
    floor=max(p['credit']*p['lots'],stop*p['ratio']*100/p['target'])
    blocks=c['blocks']
    if p['method'] in OFFSET_CONDORS:
        from .engine import expiry_payoff
        check=expiry_payoff([dict(l,price=abs(v)/qty) for l,v in zip(legs,values)],c['costs'],m['spot'])
        require(not check['uncovered'] and abs(check['peak']-net)<.01 and abs(check['loss']-risk)<.01,
                'Conservative payoff mismatch.')
        if p['method']==SPOT_CONDOR:
            require(legs[1]['strike']<=m['spot']-p['offset'] and legs[3]['strike']>=m['spot']+p['offset'],
                    'Spot moved inside the required short offset.')
        if net<7000*p['lots']:
            blocks.append(('SAFE iron condor' if safe else 'Offset condor')+' requires ₹7,000 minimum net profit per lot.')
        floor=max(floor,7000*p['lots'])
    if p['method']==FUTURE_FLY:
        c['future_fly']=m['future_fly']
    elif p['method']==FUTURE_CONDOR:
        ref=condor_future(m['future_fly'])
        require(not ref.get('issue') and ref.get('price') and
                legs[1]['strike']==ref['strike']-p['offset'] and legs[3]['strike']==ref['strike']+p['offset'],
                'Futures centre changed. Refresh and review.')
        c['future_fly']=ref
    if p['method'] in (1,FUTURE_FLY):
        ce,pe=legs[3],legs[1]
        cm,pm=[(l['ask']+l['bid'])/2 for l in (ce,pe)]
        c['equilibrium']=dict(strike=pe['strike'],ce=cm,pe=pm,imbalance=200*abs(cm-pm)/(cm+pm))
        if c['equilibrium']['imbalance']>p['acceptable']:
            blocks.append('Research only · premium imbalance exceeds tolerance')
    c['available']=m.get('funds')
    if net<floor or risk<=0 or c['loss']<=0:
        blocks.append('Conservative credit below required floor or inconsistent prices')
    stage=max(c['stage_loss'],sum(-v for v in values[::2])+c['costs']+
              max(0,widths[0]*qty-values[1],widths[1]*qty-values[3]))
    if p.get('smart'):
        # Only the explicitly serial, fill-gated path can replace the parallel
        # both-hedges debit envelope. Same costs, wing limits and account caps.
        require(c['policy'].get('serial') and c.get('sequence'),'Missing serial plan.')
        stage=max(c['sequence']['peak'],risk)
        if metrics['pop'] is None:
            blocks.append('Model POP unavailable')
    if stage>min(p.get('stage',50000),c['stage_cap'],p['loss']*p['lots'],m.get('remaining') or 0):
        blocks.append('Staged debit or single-wing exposure exceeds allowance')
    if risk>min(p['loss']*p['lots'],c['budget']['basket_limit'],m.get('remaining') or 0):
        blocks.append('Conservative maximum loss exceeds allowance')
    sides={}
    for i,key in ((0,'PE'),(2,'CE')):
        sides[key]=widths[i//2]*qty-sum(values[i:i+2])+c['costs']/2
        if sides[key]>min(p[key.lower()],c['budget']['sides'][key]['limit']):
            blocks.append(key+' conservative standalone risk exceeds allowance')
    if not c['margin'] or c['margin']>(m.get('funds') or 0)*p['allocation']/100:
        blocks.append('Peak funding exceeds available allocation or unavailable')
    if c.get('quick'):
        c['quick'].update(pricing='HC_DEPTH' if p.get('smart') else 'HC_CMP' if p.get('cmp') else 'HC_LTP',floor=max(floor,c['quick']['floor']))
    greeks={}
    for key in ('delta','gamma','theta_per_day','vega_per_pp'):
        greeks[key]=sum(l[key]*qty*(1 if i%2==0 else -1) for i,l in enumerate(legs)) if all(
            l.get(key) is not None for l in legs) else None
    # Price paths describe spot excursions only. Same-strike fly has no short-strike interval.
    from .movement import study
    bars=(m['frames'].get('day') or {}).get('bars',[])
    def coverage(count,low,high):
        if not count or len(bars)<count+30 or high<=low:
            return None
        windows=study(bars,count,70)['windows']
        return 100*sum(low<m['spot']*(1-down/100) and high>m['spot']*(1+up/100)
                       for up,down in windows)/len(windows)
    touch=coverage(c.get('entry_sessions'),legs[1]['strike'],legs[3]['strike'])
    if p['method']==3 and (touch is None or touch<70):
        blocks.append('OTM High Credit requires verified 70% joint no-touch')
    metrics['readiness']=risk_summary(c,p,net,risk,stage,sides,m.get('remaining'),m.get('funds'),
                                      live=m.get('live_entry',False))
    if m.get('live_entry'):
        explain_capacity(metrics['readiness'],m,c,stage)
    c.update(pop=metrics['pop'],joint=touch,be_coverage=coverage(10,metrics['lower'],metrics['upper']),
             pop_model=dict(forward=model[0],iv=m['iv'],days=m['dte']) if model else None)
    c.update(hcredit=p,strategy_type=LIVE_METHODS[p['method']],stop=c['loss']*p['stop']/100,
             eligible=not blocks,conservative=dict(**metrics,pe=values[0]+values[1],ce=values[2]+values[3],
             stage=stage,sides=sides,required=floor,ratio=target/stop if stop>0 else None,greeks=greeks))
    if safe:
        c['strategy_type']+=' · SELL 3% OTM · BUY 4% OTM'
        c['hcredit']=dict(p,width=max(widths))
    elif p.get('_legacy'):
        c['strategy_type']=f"Equilibrium Iron Condor · {p['offset']} + {p['width']}"
        c['hcredit']={k:v for k,v in p.items() if k!='_legacy'}
    elif p['method'] in OFFSET_CONDORS:
        c['strategy_type']+=f" · {p['offset']} + {p['width']}"
    return c


def explain_capacity(report,m,c,stage):
    """Break down the existing combined limit without changing approval."""
    cap,used=m.get('cap'),m.get('risk')
    left=max(0,cap-used) if cap is not None and used is not None else None
    monthly=m.get('hc_monthly_left')
    report['capacity']=dict(portfolio=cap,used=used,remaining=left,monthly=monthly,funds=m.get('funds'))
    notes=report['guidance']
    if left is not None and stage>left:
        notes.insert(0,f"Shared NIFTY + BANKNIFTY risk ₹{used:,.2f} of ₹{cap:,.2f} including reservations. "
                     f"Stage needs ₹{stage-left:,.2f} more capacity. Check open positions and reservations or select a lower-stage basket.")
    if monthly is not None and stage>monthly:
        notes.insert(0,f"Monthly loss allowance left ₹{monthly:,.2f}. Stage shortfall ₹{stage-monthly:,.2f}.")
    if m.get('funds') is not None and stage>m['funds']:
        notes.insert(0,f"Usable Kite funds ₹{m['funds']:,.2f} below stage requirement.")
    if 'Trend conflict or insufficient confirmation' in c['blocks']:
        notes.append('Market regime '+str(m.get('regime') or 'unverified')+
                     ' · refresh market after the next completed candle. Risk settings cannot resolve this check.')


def risk_summary(c,p,net,loss,stage,sides,remaining=None,funds=None,*,live=False):
    """Display only. A good ratio cannot authorize a trade or replace live checks."""
    cap=min(p.get('stage',50000),c['stage_cap'],p['loss']*p['lots'])
    if remaining is not None:
        cap=min(cap,max(0,remaining))
    guidance=[]
    unavailable=False
    if live:
        for label,value,action in (
            ('Portfolio / monthly risk capacity',remaining,'Reconcile positions and pending orders and check monthly limits.'),
            ('Usable Kite funds',funds,'Refresh Kite funds and margin.')):
            if value is None or value<=0:
                unavailable |= value is None
                status='unverified' if value is None else 'exhausted'
                guidance.append(f'{label} {status}. {action}')
        configured=c.get('configured_stage_cap',c['stage_cap'])
        if configured>cap or unavailable:
            guidance.append(f'Stage ceiling before account checks ₹{configured:,.2f}.')
    checks=[] if unavailable else [('Worst stage',stage,cap)]
    for side in ('PE','CE'):
        limit=min(p[side.lower()],c['budget']['sides'][side]['limit'])
        checks.append((side+' standalone',sides[side],limit))
    checks.append(('Expiry loss',loss,min(p['loss']*p['lots'],c['budget']['basket_limit'])))
    ratio=net*p['target']/(loss*p['stop']) if loss>0 else None
    # Diagnostics refer to the same conservative values used by qualify().
    # A stricter shared ceiling is never attributed to a passing page field.
    issues=[]
    def issue(keys,reason):
        issues.append(dict(fields=keys,reason=reason))
    def maximum(key,name,value,limit,unit='₹'):
        if value>limit:
            issue([key],f'{name} {unit}{value:,.2f} exceeds {unit}{limit:,.2f} by {unit}{value-limit:,.2f}')
    lots=p['lots']
    credit=p['credit']*lots
    if net<credit:
        issue(['credit'],f'Net ₹{net:,.2f} below ₹{credit:,.2f} for {lots} lot(s) by ₹{credit-net:,.2f}')
    if p['method'] in OFFSET_CONDORS and net<7000*lots:
        issue([],f'Fixed condor minimum ₹{7000*lots:,.2f} · net ₹{net:,.2f}')
    required=loss*p['stop']/100*p['ratio']*100/p['target']
    if ratio is not None and net<required:
        issue(['ratio','target','stop'],f'Target ₹{net*p["target"]/100:,.2f} / stop ₹{loss*p["stop"]/100:,.2f} = {ratio:.3f} · minimum {p["ratio"]:g} · requires net ₹{required:,.2f}')
    for name,value in [('Worst stage',stage),('Expiry loss',loss)]:
        maximum('loss',name,value,p['loss']*lots)
    maximum('stage','Worst stage',stage,p.get('stage',50000))
    for side,value in sides.items():
        maximum(side.lower(),side+' standalone',value,p[side.lower()])
    if c.get('margin') and funds is not None:
        maximum('allocation',f'Peak funding vs {p["allocation"]:g}% of ₹{funds:,.2f}',c['margin'],funds*p['allocation']/100)
    if c.get('equilibrium') and c['equilibrium']['imbalance']>p['acceptable']:
        issue(['acceptable'],f'Premium imbalance {c["equilibrium"]["imbalance"]:.2f}% exceeds {p["acceptable"]:g}%')
    limits=[('Stage',stage,configured if unavailable else c['stage_cap']),('Expiry',loss,c['budget']['basket_limit'])]
    limits.extend((side,sides[side],c['budget']['sides'][side]['limit']) for side in sides)
    for name,value,limit in limits:
        if value>limit:
            issue([],f'{name} ₹{value:,.2f} exceeds effective account or hard limit ₹{limit:,.2f}')
    if remaining is not None and stage>remaining and remaining<c['stage_cap']:
        issue([],f'Stage ₹{stage:,.2f} exceeds remaining portfolio capacity ₹{remaining:,.2f}')
    if any(value>limit for _,value,limit in checks[:-1]) or stage>cap:
        guidance.append('Use Smart Optimize to compare lower-risk baskets. Both wings and every execution stage must pass.')
    return dict(issues=issues,ratio=ratio,minimum=p['ratio'],stage_cap=cap,
                side_caps={k:min(p[k.lower()],v['limit']) for k,v in c['budget']['sides'].items()},
                stage_unavailable=unavailable,guidance=guidance,
                excess=[f'{name} ₹{value:,.2f} exceeds ₹{limit:,.2f} by ₹{value-limit:,.2f}'
                        for name,value,limit in checks if value>limit+1e-7])


def historical_fly(m,p,policy,rows):
    # This path produces display data only. Never create an order payload or
    # invent market depth from a prior session's last traded price.
    from nifty_options_engine.directional_trend import timestamp
    day=m['session']['last_trading_date']
    def same_session(value):
        try:
            return timestamp(str(value)).date().isoformat()==day
        except (ValueError,TypeError,OverflowError):
            return False
    safe=p['method']==SAFE_CONDOR
    if not same_session(m.get('spot_time') if safe else m['future_fly'].get('at')):
        return None
    if not all(l.get('tradingsymbol') and l.get('last_price') and same_session(l.get('last_trade')) for l in rows):
        return None
    chain={l['tradingsymbol']:dict(l,mark=l['last_price'],source='LTP') for l in rows}
    return indicative_payoff(m,p,policy,chain)


def deep_hedge_estimate(m,p,policy,rows,book):
    # A stale ask is a display estimate only. Keep the exchange timestamp
    # and the live chain untouched. Never relax the short-side checks.
    chain={}
    delayed=[]
    for i,row in enumerate(rows):
        symbol=row.get('tradingsymbol')
        if not symbol:
            return None
        leg=dict(row)
        age=row.get('age')
        if age is None or age>15:
            if i not in (0,2):
                return None
            raw=book.get('NFO:'+symbol) or {}
            try:
                ask=raw['depth']['sell'][0]
                bid=raw['depth']['buy'][0]
                if not (isfinite(ask['price']) and 0<bid['price']<=ask['price']
                        and isfinite(ask['quantity']) and ask['quantity']>1000):
                    return None
            except (TypeError,KeyError,IndexError):
                return None
            leg.update(ask=ask['price'],bid=bid['price'])
            delayed.append(symbol)
        elif hedge_quote_issue(row,i in (0,2)):
            return None
        chain[symbol]=dict(leg,mark=leg['ask' if i%2==0 else 'bid'],source='Last depth')
    if not delayed:
        return None
    result=indicative_payoff(m,p,policy,chain)
    result.update(delayed=delayed)
    return result


def indicative_payoff(m,p,policy,chain):
    c=evaluate(dict(m,chain=chain,research=True,live_entry=False,quick=False),list(chain),dict(policy,hcredit=p))
    sides={k:v['loss'] for k,v in c['budget']['sides'].items()}
    widths=wing_widths(c['legs'])
    return dict(readiness=risk_summary(c,p,c['profit'],c['loss'],c['stage_loss'],sides),
                units=c['legs'][0]['quantity'],width=max(widths),wing_widths=widths,exposure=max(widths)*c['legs'][0]['quantity'],
                credit=c['credit'],net=c['profit'],risk=c['loss'],costs=c['costs'],stage=c['stage_loss'],
                target=c['profit']*p['target']/100,stop=c['loss']*p['stop']/100,
                roots=c['roots'],sides=sides,prices=[l['price'] for l in c['legs']])


def index_levels(m,book):
    """Exchange-session ranges and simple averages of completed daily closes."""
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    from .market import SPOT
    from nifty_options_engine.directional_trend import timestamp
    result=dict(ranges={},dma={})
    zone=ZoneInfo('Asia/Kolkata')
    try:
        day=timestamp(m.get('spot_time') or m['asof']).astimezone(zone).date()
    except (KeyError,TypeError,ValueError,OverflowError):
        return result
    bars=m.get('frames',{}).get('day',{}).get('bars',[])
    history={datetime.fromtimestamp(b['time'],zone).date():b for b in bars}
    days=sorted(d for d in history if d<=day)
    for size in (10,20,50):
        if len(days)>=size:
            result['dma'][str(size)]=sum(history[d]['close'] for d in days[-size:])/size
    quote=(book.get(SPOT) or {}).get('ohlc') or {}
    def valid(row):
        return all(type(row.get(k)) in (int,float) and isfinite(row[k]) and row[k]>0 for k in ('low','high')) and row['low']<=row['high']
    current=quote if valid(quote) else history.get(day,{})
    if not valid(current):
        return result
    result['day']=day.isoformat()
    for name,start in [('Day',day),('Week',day-timedelta(days=day.weekday())),('Month',day.replace(day=1))]:
        if start<day and (not days or days[0]>start):
            continue
        rows=[history[d] for d in days if start<=d<day]+[current]
        result['ranges'][name]=dict(low=min(m['spot'],min(b['low'] for b in rows)),
                                    high=max(m['spot'],max(b['high'] for b in rows)))
    return result


def discover(m,p,policy,price,book,master,options,kite):
    levels=index_levels(m,book)
    engine=PremiumBalanceStrikeEngine(m,p)
    from copy import deepcopy
    candidates=[]
    checked={}
    def priced(cfg,comparison=False):
        market=m
        if cfg['method']==FUTURE_FLY and cfg['hourly']!=p['hourly']:
            require(m.get('alternate_future'),engine.future.get('issue') or 'Future unavailable')
            market=dict(m,future_fly=dict(engine.future,**m['alternate_future']))
        symbols=engine.legs(cfg,market['future_fly'])
        key=(tuple(symbols),cfg.get('smart',False))
        if key not in checked:
            candidate=evaluate(m,symbols,dict(policy,hcredit=cfg,serial=cfg['smart']))
            if comparison:
                # Extra widths are indicative only. Clicking one repeats staged
                # checks for the selected width. Never approve a single estimate.
                from .summary import indicative_margin
                candidate.update(margin=indicative_margin(kite,candidate),eligible=False)
                candidate['blocks'].append('Select this width for staged checks')
            else:
                candidate=price(candidate)
            checked[key]=candidate
        c=deepcopy(checked[key])
        c['policy']['hcredit']=cfg
        return qualify(c,market,cfg)
    for i,name in enumerate(LIVE_METHODS):
        cfg=dict(p,method=i,smart=p['smart'] and i==FUTURE_CONDOR,centre=0 if i in (FUTURE_FLY,*OFFSET_CONDORS) else p['centre'])
        try:
            c=priced(cfg)
            c['curves']=curves(c,m,levels['dma'])
            candidates.append(c)
        except ValueError as exc:
            no_trade=dict(strategy_type=name,eligible=False,blocks=[str(exc)])
            if i==SAFE_CONDOR:
                no_trade['indicative']=[dict(engine.index.get(key,{}),strike=key[0],kind=key[1],
                    side='BUY' if j%2==0 else 'SELL') for j,key in enumerate(safe_condor_keys(m['spot']))]
                if cfg.get('cmp') and not m.get('research') and m.get('quality')=='LIVE':
                    try:
                        estimate=deep_hedge_estimate(m,cfg,policy,no_trade['indicative'],book)
                        if estimate:
                            no_trade.update(past=estimate,blocks=['Indicative BUY depth · refresh before LIVE entry: '+', '.join(estimate['delayed'])])
                    except ValueError as problem:
                        no_trade['blocks'].append(str(problem))
                if m.get('research'):
                    try:
                        no_trade['past']=historical_fly(m,cfg,policy,no_trade['indicative'])
                    except ValueError as problem:
                        no_trade['blocks'].append(str(problem))
            if i in (FUTURE_FLY,FUTURE_CONDOR):
                ref=condor_future(engine.future) if i==FUTURE_CONDOR else engine.future
                no_trade['future_fly']=ref
                strike=ref.get('strike')
                if strike:
                    w=p['width']
                    offset=p['offset'] if i==FUTURE_CONDOR else 0
                    keys=wing_keys(strike-offset,strike+offset,w)
                    no_trade['indicative']=[dict(engine.index.get(key,{}),strike=key[0],kind=key[1],
                        side='BUY' if j%2==0 else 'SELL') for j,key in enumerate(keys)]
                    if m.get('research'):
                        try:
                            no_trade['past']=historical_fly(m,cfg,policy,no_trade['indicative'])
                        except ValueError as problem:
                            no_trade['blocks'].append(str(problem))
            candidates.append(no_trade)
    # One quote snapshot. Reuse staged funding checks for identical contracts.
    alternatives={}
    for key,method,hourly in [('hourly',FUTURE_FLY,True),('4',FUTURE_FLY,False),('1',1,False)]:
        if method==FUTURE_FLY and hourly==p['hourly'] or method==1 and not p['centre']:
            continue
        try:
            alt=priced(dict(p,method=method,hourly=hourly,centre=0,smart=False))
            alternatives[key]={k:alt.get(k) for k in ('legs','conservative','margin','pop','eligible','blocks')}
        except ValueError as exc:
            alternatives[key]=dict(eligible=False,blocks=[str(exc)])
    widths=[]
    for width in (() if p['method']==SAFE_CONDOR else (300,400,500,600) if p['smart'] else range(500,1001,100)):
        try:
            c=priced(dict(p,method=p['method'] if p['method'] in (FUTURE_FLY,*OFFSET_CONDORS) else 1,width=width),comparison=True)
            widths.append(dict(width=width,financial=c['conservative'],pop=c.get('pop'),margin=c['margin'],
                               issues=c['blocks']))
        except ValueError as exc:
            widths.append(dict(width=width,issues=[str(exc)]))
    options=sorted(options,key=lambda e:e['expiry']!=m['expiry'])
    future=engine.future.get('price')
    calls=sum(l.get('oi') or 0 for l in m['chain'].values() if l['instrument_type']=='CE')
    puts=sum(l.get('oi') or 0 for l in m['chain'].values() if l['instrument_type']=='PE')
    bars=(m['frames'].get('5minute') or {}).get('bars',[])[-75:]
    frames={k:dict(direction=frame_direction(f),week=f.get('week',[]),bars=f['bars'],values={n:f['values'].get(n) for n in
            ('adx14','plus_di','minus_di','RSI14','ATR14')}) for k,f in m['frames'].items()}
    if future and engine.best:
        engine.report['basis_gap']=future-engine.best['strike']
        if engine.report['implied'] and abs(engine.report['implied']-future)>p['tolerance']:
            engine.report['warning']=True
    return dict(levels=levels,alternatives=alternatives,widths=widths,frames=frames,vwap=(m.get('futures_metrics') or {}).get('vwap'),candidates=candidates,options=options,balance=engine.report,spot=m['spot'],expiry=m['expiry'],
                future_fly=engine.future,future=future,asof=m['asof'],quality=m['quality'],iv=m['iv'],vix=m.get('vix'),bars=bars,
                pcr=puts/calls if calls and puts else None,regime=m['regime'])




def simulate(path,account,body,kite,master,config,cache,clock):
    from .service import dispatch
    from .dry_broker import KiteReads
    reads=KiteReads(kite)
    require(reads.profile().get('user_id'),'Kite session unavailable.')
    data=dispatch(path,account,'preview',dict(body,mode='PAPER'),reads,master,config,cache,clock,hcredit=True)
    if body.get('ivx_sized') is True:
        lots=data['ivx']['reference_lots']
        require(lots>0,'No whole TEST lots under the iVX reference. No orders submitted.')
        if lots!=data['selected']['lots']:
            reduced=dict(body['settings'],lots=lots)
            data=dispatch(path,account,'preview',dict(body,mode='PAPER',settings=reduced),reads,master,config,cache,clock,hcredit=True)
            require(int(data['ivx']['size']*body['settings']['lots']/100)==lots,'iVX band changed. Refresh the basket.')
        require(data['selected']['eligible'],'TEST blocked · '+' · '.join(data['selected']['blocks']))
    return rehearse(data['selected'])


def rehearse(c):
    import logging
    from uuid import uuid4
    from .dry_broker import DryRunAdapter
    logs=[]
    def log(event,payload,**extra):
        logs.append(dict(event=event,payload=payload,**extra))
        if event.endswith('PREPARED'):
            logging.getLogger(__name__).info('HC TEST ONLY %s %s x%s LIMIT %s',payload['transaction_type'],
                                            payload['tradingsymbol'],payload['quantity'],payload['price'])
    run=dict(test_run_id='TEST-'+uuid4().hex,orders={},contracts={l['tradingsymbol']:l for l in c['legs']})
    broker=DryRunAdapter(run,log)
    entry=list(c['order_payloads'])
    if c['hcredit'].get('smart'):
        entry.sort(key=lambda l:c['sequence']['symbols'].index(l['tradingsymbol']))
    for i,payload in enumerate(entry):
        key=broker.place_order(dict(payload,tag='TEST'+str(i)))['order_id']
        if i==0:
            broker.modify_order(key,round(payload['price']+run['contracts'][payload['tradingsymbol']]['tick_size'],8))
        broker.fill(run['orders'][key])
    broker.closing=True
    for i,payload in enumerate(reversed(c['order_payloads'])):
        side='BUY' if payload['transaction_type']=='SELL' else 'SELL'
        key=broker.place_order(dict(payload,transaction_type=side,tag='CLOSE'+str(i)))['order_id']
        broker.fill(run['orders'][key])
    require(not broker.get_positions()['net'],'Test position still open.')
    return dict(selected=c,logs=logs,simulated=len(c['order_payloads']),closed=len(run['orders'])//2,writes=0)


def exit_limit(c,symbol,q,now):
    from app_time import get_quote_age_seconds
    from .quick import limit
    from nifty_options_engine.directional_trend import timestamp
    leg=next(l for l in c['legs'] if l['tradingsymbol']==symbol)
    age=get_quote_age_seconds(q,now)
    at=q.get('last_trade_time') or q.get('timestamp')
    require(age is not None and -1<=age<=15 and at and -1<=(now-timestamp(str(at))).total_seconds()<=15,
            'Refresh closing LTP.')
    return limit(dict(leg,last_price=q.get('last_price')),True)


def position(row,book,now,entry,complete,net,spot,prices):
    c=row['preview']
    p=c['hcredit']
    limits={}
    for symbol in prices:
        try:
            limits[symbol]=exit_limit(c,symbol,book['NFO:'+symbol],now)
        except (ValueError,KeyError,TypeError):
            limits={}
            break
    profit=entry-c['costs'] if complete else None
    loss=p['width']*c['legs'][0]['quantity']-profit if complete else None
    captured=100*net/profit if profit and profit>0 and net is not None else None
    loss_trigger=loss*p["stop"]/100 if loss and loss>0 else None
    consumed=100*max(0,-net)/loss if loss and loss>0 and net is not None else None
    opened=date.fromisoformat((row.get('basket_consent') or row['reviewed_at'])[:10])
    bank=c.get('underlying')!='NIFTY'
    held=sessions(opened,now.date().isoformat(),bank)
    remaining=sessions(now.date(),c['expiry'],bank)
    shorts={l['option_type']:l['strike'] for l in c['legs'] if l['transaction_type']=='SELL'}
    offset=profit/c['legs'][0]['quantity'] if profit else 0
    distance=min((spot-k if side=='PE' else k-spot)+offset for side,k in shorts.items()) if spot and complete else None
    side_pnl={}
    ltp_mtm=None
    if row['state']=='OPEN' and complete and len(prices)==len(c['legs']):
        from .engine import liquidation
        ltp_mtm=0
        for leg in row['legs']:
            order=leg['payload']
            symbol=order['tradingsymbol']
            signed=leg['filled']*(1 if order['transaction_type']=='BUY' else -1)
            q=book['NFO:'+symbol]
            cash=liquidation(q,signed,now)
            side=symbol[-2:]
            if cash is not None:
                side_pnl[side]=side_pnl.get(side,-c['costs']/len(shorts))+cash-signed*leg['average']
            if symbol in limits and ltp_mtm is not None:
                ltp_mtm+=signed*(q['last_price']-leg['average'])
            else:
                ltp_mtm=None
    breached=next((s for s,v in side_pnl.items() if v<=-min(p[s.lower()],c['budget']['sides'][s]['limit'])),None)
    action=('Reconcile fills' if not complete else 'Expiry exit due' if (date.fromisoformat(c['expiry'])-now.date()).days<=8
            else breached+' standalone loss reached' if breached
            else 'Holding period complete' if held is not None and held>=p['days']
            else 'Check quotes' if captured is None or consumed is None else 'Loss limit reached' if net<=-loss_trigger
            else 'Profit target reached' if captured>=p['target'] else 'Breakeven threatened' if distance is not None and distance<=0
            else 'Hold')
    from .hcredit_monitor import observed
    evidence=observed(row,book,now,prices,net,profit)
    if row['state']=='CLOSED':
        action='Closed'
    elif evidence['exiting']:
        action='Exit partial' if any(l.get('filled') for l in row.get('exit_legs',[])) else 'Exit in progress'
    return dict(**evidence,hcredit=p,side_pnl=side_pnl,ltp_mtm=ltp_mtm,hc_limits=limits,locked_profit=profit,locked_loss=loss,loss_trigger=loss_trigger,captured=captured,consumed=consumed,
                held=held,sessions=remaining,distance=distance,action=action,
                ltps={s:book['NFO:'+s].get('last_price') for s in prices})


def render(navigation,account,desk,**kwargs):
    from pathlib import Path
    from .ui import refresh_script, candle_script
    from desk_theme import render_hcredit_page
    page = Path(__file__).with_suffix('.html').read_text(encoding='utf8')
    page = page.replace('@LOSS_MAX@', str(MAX_LOSS_PER_LOT))
    page = page.replace('/* candle range */', candle_script())
    import json
    from .hcredit_expectancy import DEFAULT as comparison_defaults
    comparison = Path(__file__).with_name('hcredit_expectancy.js').read_text(encoding='utf8')
    page = page.replace('/* expectancy */', comparison.replace('/* comparison defaults */null', json.dumps(comparison_defaults)))
    page = page.replace('/* session refresh */', refresh_script())
    return render_hcredit_page(page, account, navigation, 'bnf-hcredit')




def curves(c,m,dma=None):
    """Sticky leg IVs, same time to expiry and constant proportional basis."""
    from nifty3.options_analytics import price
    legs=c['legs']
    w=c['hcredit']['width']
    start=min(l['strike'] for l in legs)-w/2
    end=max(l['strike'] for l in legs)+w/2
    if dma:
        start=min(start,min(dma.values())-w*.1)
        end=max(end,max(dma.values())+w*.1)
    t=m['dte']/365
    basis=(m.get('forward') or {}).get('price')
    ready=basis and all(l.get('iv') for l in legs)
    result=[]
    for s in sorted({start+(end-start)*i/80 for i in range(81)}|{l['strike'] for l in legs}|{m['spot']}):
        def value(l,today):
            if today:
                return price(s*basis/m['spot'],l['strike'],t,RATE,l['iv']/100,l['option_type'])
            return max(0,(s-l['strike'])*(1 if l['option_type']=='CE' else -1))
        def pnl(today):
            return c['conservative']['net']+sum(l['quantity']*value(l,today)*(1 if i%2==0 else -1)
                                              for i,l in enumerate(legs))
        result.append([s,pnl(False),pnl(True) if ready else None])
    return result

