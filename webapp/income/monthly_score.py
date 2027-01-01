"""INCOME research only. All percentage inputs are percentage points."""
from dataclasses import dataclass, asdict
from calendar import monthrange
from datetime import timedelta
from math import isfinite
from statistics import stdev
from chart_data import technical
from nifty_options_engine.directional_trend import daily_indicators, DTV_CONFIG


@dataclass(frozen=True)
class Criteria:
    month_full_pct: float = 5
    year_full_pct: float = 15
    correction: tuple = (10,15,20,25,30)
    market_cap: float = 500
    sales: float = 15
    earnings: float = 20
    roce: float = 18
    roe: float = 15
    leverage: float = .5
    conversion: float = 80
    neff: float = 1.5
    irr: float = 15
    growth_cap: float = 25
    safety: float = 15
    minimum: int = 65
    observation: int = 5
    confidence: int = 80
    sample: int = 30
    atr_limit: float = 6
    rate: float = .065
    roa: float = 1
    gnpa: float = 3
    nnpa: float = 1
    credit_cost: float = 2
    capital: float = 15
    min_delta: float = .15
    max_delta: float = .20
    min_otm: float = 8
    min_days: int = 25
    target_days: int = 30
    max_strikes: int = 8
    rsi_min: float = 40
    adx_min: float = 25
    max_market_drop: float = 2


RULES=Criteria()
MOAT=dict(brand=2,advantage=3,management=3,allocation=2)
FUTURE=dict(industry=3,opportunity=3,readiness=2,competitive_position=2)
CORE="""market_cap_cr sales_5y earnings_5y quarterly_sales quarterly_profit ttm_sales ttm_profit
consistent_guidance profit roe_5y pledge governance_clear hard_risk thesis correction_reason
adjusted_history lender normalized_eps sustainable_growth dividend_yield median_pe peer_pe
bear_growth bear_pe base_growth base_pe bull_growth bull_pe dilution""".split()+list(MOAT)+list(FUTURE)
LENDER='roa gnpa_pct nnpa_pct credit_cost_pct capital_adequacy_pct alm_clear funding_stable loan_growth'.split()
INDUSTRIAL='roce_5y debt_equity cfo_pat operating_cash_flow'.split()
EVENTS='events_clear events_through fno_allowed'.split()
THESIS=('INTACT','TEMPORARILY_WEAK','DETERIORATING','BROKEN')
CAUSE=('Market-driven correction','Valuation correction','Temporary slowdown','Structural deterioration')


@dataclass(frozen=True)
class Scores:
    correction:int
    movement:float
    growth:int
    financial:int
    valuation:int
    moat:float
    future:float


def correction_points(drawdown, rules=RULES):
    return 5*sum(drawdown>=x for x in rules.correction)


def movement_points(price,rules=RULES):
    """Reserve five of the original 25 price points for positive returns."""
    result=0
    for key,weight,full in (('month_pct',2,rules.month_full_pct),('year_pct',3,rules.year_full_pct)):
        value=price.get(key)
        if value is None or not isfinite(value):
            raise ValueError('Missing calendar return · '+key)
        result+=weight*max(0,min(1,value/full))
    return round(result,2)


def calendar_returns(bars,day,cmp):
    result={}
    for label,months in (('month',1),('year',12)):
        year,month=divmod(day.year*12+day.month-1-months,12)
        anchor=day.replace(year=year,month=month+1,day=min(day.day,monthrange(year,month+1)[1]))
        # Use the last completed close on or before the anniversary, including holidays.
        ref=next((b for b in reversed(bars) if b['date'].date()<=anchor),None)
        if ref and anchor-ref['date'].date()<=timedelta(days=7) and ref['close']>0:
            result[label+'_pct']=100*(cmp/ref['close']-1)
            result[label+'_date']=ref['date'].date().isoformat()
    return result


def price_metrics(raw,now,cmp):
    report=technical(raw,now,'day',limit=1500)
    bars=report['candles']
    if len(bars)<220 or cmp<=0 or not isfinite(cmp):
        raise ValueError('Incomplete daily history')
    from datetime import datetime
    for b in bars:
        b['date']=datetime.fromtimestamp(b['time'],now.tzinfo)
    if (now.date()-bars[-1]['date'].date()).days>6 or (now.date()-bars[0]['date'].date()).days<360:
        raise ValueError('Stale or incomplete daily history')
    closes=[b['close'] for b in bars]
    d=daily_indicators(bars,DTV_CONFIG)[-1]
    window=[b for b in bars if (now.date()-b['date'].date()).days<=364]
    high=max(cmp,max(b['high'] for b in window))
    low=min(cmp,min(b['low'] for b in window))
    if low<=0 or min(closes)<=0:
        raise ValueError('Invalid history')
    ret=lambda n:100*(cmp/closes[-n]-1)
    vol=[b['value'] for b in report['volume'][-21:]]
    out=dict(cmp=cmp,high=high,low=low,correction=100*(high-cmp)/high,
             above_low=100*(cmp/low-1),asof=report['asof'],support=min(b['low'] for b in bars[-20:]),
             resistance=max(b['high'] for b in bars[-20:]),adx=d['adx14'],ema50=report['ema50'][-1]['value'],
             lower_high_low=all(bars[-1][k]<bars[-2][k]<bars[-3][k] for k in ('high','low')),
             volume_ratio=20*vol[-1]/sum(vol[:-1]) if len(vol)==21 and sum(vol[:-1]) else None,
             rv20=100*252**.5*stdev(closes[i]/closes[i-1]-1 for i in range(-20,0)),
             worst20=min(100*(closes[i]/closes[i-20]-1) for i in range(20,len(closes))),
             sessions=[b['date'].date().isoformat() for b in bars[-30:]],**report['indicators'])
    for n in (5,20,21,63,126,252):
        out[f'return_{n}']=ret(n) if len(closes)>=n else None
    out.update(calendar_returns(bars,now.date(),cmp))
    out['price_date']=now.date().isoformat()
    for years in (3,5):
        days=365*years
        if (now.date()-bars[0]['date'].date()).days>=days-6:
            peak=max(cmp,max(b['high'] for b in bars if (now.date()-b['date'].date()).days<=days))
            out[f'correction_{years}y']=100*(1-cmp/peak)
    out['stable']=bool(cmp>=out['support'] and cmp>=closes[-1] and closes[-1]>=closes[-2]
        and not out['lower_high_low'] and not (d['adx14']>=RULES.adx_min and d['minus_di']>d['plus_di'])
        and out['RSI14']>=RULES.rsi_min and out['ATR_percent']<=RULES.atr_limit)
    return out


def scenarios(f,cmp,rules):
    eps=f['normalized_eps']
    if min(cmp,eps,f['median_pe'],f['peer_pe'])<=0 or min(f['dilution'],f['dividend_yield'])<0:
        raise ValueError('Invalid valuation')
    result={}
    for case in ('bear','base','bull'):
        growth=min(rules.growth_cap,f[case+'_growth'])
        multiple=f[case+'_pe']
        if growth<=-100 or multiple<=0:
            raise ValueError('Invalid scenario')
        factor=(1+growth/100)/(1+f['dilution']/100)
        flows=[cmp*f['dividend_yield']/100*factor**i for i in range(1,6)]
        flows[-1]+=eps*multiple*factor**5
        def pv(rate):
            return sum(v/(1+rate)**i for i,v in enumerate(flows,1))
        lo,hi=-.99999,100
        for _ in range(64):
            mid=(lo+hi)/2
            if pv(mid)>cmp:lo=mid
            else:hi=mid
        result[case]=dict(irr=mid*100,growth=growth,terminal_pe=multiple,flows=flows,
                          value=pv(rules.irr/100))
    return result


def score(f,price,rules=RULES):
    lender=f.get('lender')==1
    required=CORE+(LENDER if lender else INDUSTRIAL)
    missing=[k for k in required if f.get(k) is None or not isfinite(f[k])]
    if missing:
        raise ValueError('Missing verified metrics · '+', '.join(missing))
    for key in ('adjusted_history','lender','hard_risk','governance_clear','consistent_guidance'):
        if f[key] not in (0,1):raise ValueError('Invalid flag '+key)
    if f['adjusted_history']!=1:raise ValueError('Verify corporate-action-adjusted history')
    if f['thesis'] not in range(4) or f['correction_reason'] not in range(4):
        raise ValueError('Invalid thesis or correction classification')
    for key,limit in {**MOAT,**FUTURE}.items():
        if not 0<=f[key]<=limit:raise ValueError('Invalid qualitative points · '+key)
    cmp=price['cmp']
    cases=scenarios(f,cmp,rules)
    pe=cmp/f['normalized_eps']
    neff=(min(rules.growth_cap,f['sustainable_growth'])+f['dividend_yield'])/pe
    growth=[f['sales_5y']>=rules.sales,f['earnings_5y']>=rules.earnings,
            min(f[k] for k in ('quarterly_sales','quarterly_profit','ttm_sales','ttm_profit'))>0,
            f['consistent_guidance']==1]
    quality=[f['roe_5y']>=rules.roe,f['pledge']==0 and f['governance_clear']==1]
    if lender:
        quality.extend([f['roa']>=rules.roa and f['loan_growth']>0,
                        0<=f['gnpa_pct']<=rules.gnpa and 0<=f['nnpa_pct']<=rules.nnpa and 0<=f['credit_cost_pct']<=rules.credit_cost,
                        f['capital_adequacy_pct']>=rules.capital and f['alm_clear']==f['funding_stable']==1])
    else:
        quality.extend([f['roce_5y']>=rules.roce,0<=f['debt_equity']<rules.leverage,
                        f['cfo_pat']>=rules.conversion and f['operating_cash_flow']>0])
    value=[neff>=rules.neff,pe<=min(f['median_pe'],f['peer_pe']),cases['base']['irr']>=rules.irr]
    parts=Scores(correction_points(price['correction'],rules)*4//5,movement_points(price,rules),5*sum(growth),4*sum(quality),
                 5*sum(value),sum(f[k] for k in MOAT),sum(f[k] for k in FUTURE))
    total=round(sum(asdict(parts).values()),2)
    hard=bool(f['hard_risk'] or f['thesis']>=2 or f['correction_reason']==3 or
              not f['governance_clear'] or f['profit']<=0)
    strict=not hard and f['thesis']==0 and f['market_cap_cr']>rules.market_cap and all(growth+quality+value)
    label=next(label for threshold,label in [(85,'Priority accumulation research'),(75,'Attractive on correction'),
        (65,'Selective / watch'),(50,'Wait'),(0,'Avoid fresh exposure')] if total>=threshold)
    fair=cases['base']['value']
    labels=['Five-year revenue growth','Five-year earnings growth','Quarterly and TTM growth','Consistent outlook',
            'Return on equity','Governance and pledge']
    labels+=['ROA and loans','Credit quality','Capital and funding'] if lender else ['ROCE','Leverage','Operating cash conversion']
    labels+=['Neff ratio','Peer and median valuation','Base IRR']
    tests=dict(zip(labels,growth+quality+value))
    risks=[k+' below criteria' for k,v in tests.items() if not v]
    if hard:risks.insert(0,'Thesis or business risk veto')
    if price['correction']>=25:risks.append('Large drawdown requires thesis review')
    if cases['bear']['irr']<0:risks.append('Negative return in bear case')
    if f['dilution']>0:risks.append('Share dilution')
    return dict(parts=asdict(parts),score=total,strict=strict,blocked=hard,thesis=THESIS[int(f['thesis'])],
                positives=[k for k,v in tests.items() if v][:3],risks=risks[:3],
                next_trigger='Verify business recovery' if not all(growth) else 'Recheck guidance and margins at next results',
                reason=CAUSE[int(f['correction_reason'])],decision='HARD BLOCK' if hard else label,
                cases=cases,pe=pe,neff=neff,fair=fair,maximum=fair,preferred=fair*(1-rules.safety/100),
                safety=100*(1-cmp/fair),signal='PRICE DOWN + EARNINGS UP' if price['return_63']<0
                and min(f['quarterly_profit'],f['ttm_profit'])>0 else '',
                checks=dict(growth=growth,quality=quality,valuation=value))

