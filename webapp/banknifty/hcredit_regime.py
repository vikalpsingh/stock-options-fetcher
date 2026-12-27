"""HC only. Thresholds are paper hypotheses, not a probability of success."""
from datetime import datetime
from math import log, sqrt, isfinite
from statistics import stdev
from nifty_options_engine.directional_trend import timestamp
from .strategy_action_recommendation_service import percentile, IST

DEFAULTS=dict(strong=25,flat=20,persistence=2,compression=25,high=80,good=70,watch=60,
              holding='INTRADAY',event='UNKNOWN',far=False,capture=50)


def config(raw):
    p={**DEFAULTS,**raw}
    if (not set(p)<=set(DEFAULTS) or p['holding'] not in ('INTRADAY','POSITIONAL')
            or p['event'] not in ('UNKNOWN','CLEAR','MAJOR') or type(p['far']) is not bool
            or any(type(p[k]) is not int for k,v in DEFAULTS.items() if type(v) is int)
            or not (10<=p['flat']<p['strong']<=50 and 2<=p['persistence']<=5
                    and 10<=p['compression']<=40 and 0<p['watch']<p['good']<p['high']<=100
                    and p['capture'] in (50,55,60))):
        raise ValueError('Check regime thresholds and holding period.')
    return p


def compression(bars,day,minutes,rank):
    groups={}
    for b in bars:
        t=datetime.fromtimestamp(b['time'],IST)
        offset=t.hour*60+t.minute-555
        if t.date()<day and 0<=offset<minutes:
            groups.setdefault(t.date(),{})[offset]=b
    widths=[]
    for g in groups.values():
        if set(g)==set(range(0,minutes,5)):
            widths.append(max(x['high'] for x in g.values())-min(x['low'] for x in g.values()))
    return percentile(sorted(widths),rank) if len(widths)>=5 else None


def classify(m,info,p,now):
    out=dict(regime='UNCERTAIN',confidence='Unavailable',action='NO_TRADE',reasons=[],asof=m.get('asof'))
    def stop(reason,regime='UNCERTAIN',action='NO_TRADE'):
        return dict(out,regime=regime,action=action,reasons=[reason])
    if p['event']=='MAJOR':
        return stop('Major RBI or macro event flagged','EVENT_RISK')
    if p['event']!='CLEAR':
        return stop('Confirm today’s RBI and macro event status. No event feed is connected.')
    try:
        if not info or not info['live'] or m.get('research') or m['quality']!='LIVE':
            return stop('Fresh regular-session prices required')
        future=m['future_fly']
        if future.get('issue') or any(not -1<=(now-timestamp(at)).total_seconds()<=15
                for at in (m['spot_time'],future['at'],m['asof'])):
            return stop('Stale index or same-expiry future')
        gap=abs(info['percent'])
        levels=info['history']['levels']
        cfg=info['config']
        if gap>=levels[90] and (info.get('absorbed') is None or info['absorbed']<cfg['absorption']):
            return stop('P90 gap has not been absorbed',action='WAIT')
        change=info['iv'].get('m15')
        if change is None:
            return stop('Need 15 minutes of expiry IV observations')
        if change>=cfg['expansion']:
            return stop('IV expanding · wait for stabilisation','VOLATILE','WAIT')
        opening=info['range']
        status=opening['status']
        if status in ('Forming','Unavailable','Unconfirmed'):
            return stop('Opening range '+status,action='WAIT')
        fs=m['frames']
        v=fs['15minute']['values']
        adx,plus,minus,rsi=[v[k] for k in ('adx14','plus_di','minus_di','RSI14')]
        vwap=m['futures_metrics']['vwap']
        spot=m['spot']
        if not all(isfinite(x) and x>0 for x in (spot,future['price'],m['iv'],vwap,levels[95])) or not all(
                isfinite(x) and 0<=x<=100 for x in (adx,plus,minus,rsi)):
            return stop('Invalid trend or volatility inputs')
        n=p['persistence']
        directions=[]
        for frame,seconds in [('5minute',300),('15minute',900)]:
            bars=fs[frame]['bars']
            age=now.timestamp()-bars[-1]['time']
            if not seconds<=age<=2*seconds+60 or len(bars)<max(n+1,20):
                return stop('Stale or incomplete '+frame+' candles')
            for a,b in zip(bars[-n-1:-1],bars[-n:]):
                if b['time']-a['time']!=seconds:
                    return stop('Need consecutive completed candles',action='WAIT')
                changes=[b[k]-a[k] for k in ('close','high','low','e20','e50')]
                directions.append(1 if min(changes)>0 else -1 if max(changes)<0 else 0)
        daily=[b for b in fs['day']['bars'] if datetime.fromtimestamp(b['time'],IST).date()<now.date()]
        if len(daily)<61:
            return stop('Need 61 completed daily candles')
        returns=[log(b['close']/a['close']) for a,b in zip(daily[:-1],daily[1:])]
        rv=100*stdev(returns[-20:])*sqrt(252)
        horizon=1 if p['holding']=='INTRADAY' else min(20,m['dte'])
        moves=[b['close']/a['close']-1 for a,b in zip(daily,daily[horizon:])]
        em=spot*max(m['iv']/100*sqrt((1 if horizon==1 else m['dte'])/365),rv/100*sqrt(horizon/252))
        narrow= compression(fs['5minute'].get('week') or fs['5minute']['bars'],now.date(),
                            cfg['minutes'],p['compression'])
        out.update(expected=em,rv=rv,iv=m['iv'],change=change,adx=adx,rsi=rsi,vwap=vwap,
                   support=min(b['low'] for b in bars[-20:]),resistance=max(b['high'] for b in bars[-20:]),
                   down=max(0,-percentile(sorted(moves),10)*spot),up=max(0,percentile(sorted(moves),90)*spot),
                   gap90=levels[90]*spot/100,gap95=levels[95]*spot/100,compression=narrow)
        sign=1 if plus>minus else -1 if minus>plus else 0
        aligned=sign and all(d==sign for d in directions) and sign*(future['price']-vwap)>0
        if adx>p['flat'] and aligned and status in ('Inside range','Bullish breakout' if sign>0 else 'Bearish breakout'):
            regime=('STRONG_' if adx>=p['strong'] else 'MODERATE_')+('BULLISH' if sign>0 else 'BEARISH')
            reason=f'EMA slopes and structure agree across {n} completed bars on both frames'
        elif adx<=p['flat'] and status=='Inside range' and not aligned:
            width=opening['high']-opening['low']
            regime='NARROW_RANGE' if narrow is not None and width<=narrow else 'RANGE_BOUND'
            reason='Contained opening range and stable IV'
        elif adx<=p['strong'] and status=='Inside range' and rv>m['iv'] and not aligned:
            regime='VOLATILE'
            reason='Elevated realised volatility with contained prices'
        else:
            return stop('Mixed price structure, DMI or VWAP confirmation')
        return dict(out,regime=regime,confidence='High' if regime.startswith('STRONG') else 'Moderate',
                    action='EVALUATE',reasons=[reason,f'ADX {adx:.1f} · DI {plus:.1f}/{minus:.1f}',
                                               f'15m IV change {change:+.2f} pp'])
    except (KeyError,TypeError,ValueError,ArithmeticError,IndexError):
        return stop('Missing or invalid completed candle, VWAP, gap or IV evidence')
