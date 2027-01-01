"""Replay frozen point-in-time option snapshots. Never used for trading approval."""
from datetime import date
from statistics import mean
from nifty_options_engine.directional_trend import timestamp
from nifty3.performance import summary
from .engine import liquidation
from .hcredit import PremiumBalanceStrikeEngine,settings,METHODS,LIVE_METHODS,OFFSET_CONDORS,SAFE_CONDOR,SPOT_CONDOR,require,wing_widths


def frozen(sample,p):
    decision=timestamp(sample['decision'])
    expiry=sample['expiry']
    chain=sample['chain']
    require(len(chain)<=1000 and (date.fromisoformat(expiry)-decision.date()).days>=p['minimum'],
            'Missing or invalid expiry.')
    for symbol,l in chain.items():
        age=(decision-timestamp(l['asof'])).total_seconds()
        require(symbol==l['tradingsymbol'] and l['expiry']==expiry and 0<=age<=15,
                'Future, stale or mismatched entry evidence.')
    market=dict(chain={s:dict(l,age=(decision-timestamp(l['asof'])).total_seconds()) for s,l in chain.items()},
                expiry=expiry,spot=sample['spot'],spread_limit=sample['spread_limit'],
                dte=(date.fromisoformat(expiry)-decision.date()).days)
    return PremiumBalanceStrikeEngine(market,p)


def outcome(sample,p,engine):
    symbols=engine.legs(p)
    legs=[sample['chain'][s] for s in symbols]
    qty=legs[0]['lot_size']*p['lots']
    require(qty>0 and all(l['lot_size']*p['lots']==qty and
            100*(l['ask']/l['bid']-1)<=sample['spread_limit'] for l in legs),'Ineligible market.')
    signed=[qty,-qty,qty,-qty]
    require(all(l['ask_qty' if q>0 else 'bid_qty']>=qty for l,q in zip(legs,signed)),'Entry depth incomplete.')
    entry=[-q*l['ask' if q>0 else 'bid'] for l,q in zip(legs,signed)]
    fees=sample['charges']+sample['slippage']
    margins=sample['margin']
    if p['method']==SAFE_CONDOR:
        # Historical slot 5 was priced for different contracts.
        require(isinstance(margins,dict) and 'Safe' in margins and sample.get('safe_symbols')==symbols,
                'Provide SAFE margin and matching historical contracts.')
        margin=margins['Safe']
    else:
        margin=margins[str(p['method'])] if isinstance(margins,dict) else margins[p['method']]
    if p['method'] in OFFSET_CONDORS:
        require(sum(entry)-fees>=7000*p['lots'],'Minimum credit failed.')
    require(sample['charges']>0 and sample['slippage']>=0 and 0<margin<=sample['funds']*p['allocation']/100,
            'Costs or margin unavailable.')
    net=sum(entry)-fees
    widths=[w*qty for w in wing_widths(legs)]
    width=max(widths)
    loss=width-net
    from .hcredit_limits import hcredit_limits
    limits=hcredit_limits(p,p['lots'])
    cap=min(sample['remaining'],p['loss']*p['lots'],25000)
    peak=-entry[0]-entry[2]+fees+max(0,widths[0]-entry[1],widths[1]-entry[3])
    require(0<loss<=cap and peak<=min(sample['remaining'],limits['stage']) and net>=max(p['credit']*p['lots'],loss*p['stop']*p['ratio']/p['target'])
            and all(widths[i//2]-sum(entry[i:i+2])+fees/2<=min(sample['remaining'],limits[k]) for i,k in ((0,'pe'),(2,'ce'))),
            'Risk or target failed.')
    if p['method']==3:
        require(sample.get('prior_joint',0)>=70 and timestamp(sample['prior_asof'])<=timestamp(sample['decision']),
                'Missing prior no-touch study.')
    start=timestamp(sample['decision'])
    prev=start
    for frame in sample['observations']:
        at=timestamp(frame['asof'])
        require(prev<at and at.date()<date.fromisoformat(sample['expiry']),'Nonchronological exit evidence.')
        prev=at
        quotes=[frame['quotes'][s] for s in symbols]
        require(all(timestamp(q['timestamp'])<=at for q in quotes),'Future quote.')
        marks=[liquidation(q,size,at) for q,size in zip(quotes,signed)]
        if None in marks:
            continue
        gross=sum(entry)+sum(marks)
        pnl=gross-fees
        loss_hit=pnl<=-loss*p['stop']/100
        target=pnl>=net*p['target']/100
        due=frame['sessions']>=p['days'] or (date.fromisoformat(sample['expiry'])-at.date()).days<=8
        if loss_hit or target or due:
            return dict(net=pnl,gross=gross,fees=fees,margin=margin,holding_days=(at-start).days,
                        target=target,units=qty,regime=sample.get('regime','unknown'),start=start,end=at)
    raise ValueError('No executable exit before end of data.')


def replay(samples,raw):
    p=settings(dict(raw,centre=0))
    require(isinstance(samples,list) and 3<=len(samples)<=1000,'Use 3–1000 dated snapshots.')
    samples=sorted(samples,key=lambda r:timestamp(r['decision']))
    cutoff=timestamp(samples[len(samples)*2//3]['decision'])
    result=[]
    for i,name in enumerate(METHODS):
        cfg=dict(p,method=i)
        groups=[[],[]]
        rejected=0
        for sample in samples:
            try:
                if sample['sessions']!=p['horizon']:
                    continue
                trade=outcome(sample,cfg,frozen(sample,cfg))
                group=groups[int(trade['start']>=cutoff)]
                if (trade['start']<cutoff<=trade['end']) or (group and group[-1]['end']>=trade['start']):
                    rejected+=1
                    continue
                group.append(trade)
            except (KeyError,TypeError,ValueError,IndexError,ArithmeticError):
                rejected+=1
        def report(rows):
            if not rows:
                return None
            return dict(summary(rows),target_at_observation_pct=100*mean(r['target'] for r in rows),
                        return_on_margin_pct=100*mean(r['net']/r['margin'] for r in rows),
                        regimes={k:sum(r['net'] for r in rows if r['regime']==k) for k in {r['regime'] for r in rows}})
        result.append(dict(strategy=name,rejected_or_incomplete=rejected,calibration=report(groups[0]),held_out=report(groups[1])))
    if p['width']>=500 and 100<=p['offset']<=600:
        result.append(dict(matched_comparison=matched(samples,p,cutoff)))
    return result



def stress_pass(sample,p,engine):
    # The archive must supply contemporaneous P90, same-expiry forward and leg IVs.
    from .strategy_action_recommendation_service import stress
    try:
        legs=[]
        net=-sample['charges']-sample['slippage']
        for i,s in enumerate(engine.legs(p)):
            l=sample['chain'][s]
            qty=l['lot_size']*p['lots']
            net+=qty*(l['bid'] if i%2 else -l['ask'])
            legs.append(dict(l,option_type=l['instrument_type'],transaction_type='SELL' if i%2 else 'BUY',quantity=qty))
        width=max(wing_widths(legs))
        risk=width*qty-net
        a=dict(net=net,risk=risk,width=width,stop=risk*p['stop']/100,
               lower=legs[1]['strike']-net/qty,upper=legs[3]['strike']+net/qty)
        m=dict(spot=sample['spot'],forward=dict(price=sample['forward']),expiry=sample['expiry'],
               dte=(date.fromisoformat(sample['expiry'])-timestamp(sample['decision']).date()).days,
               session=dict(next_trading_date=sample['next_trading_date']))
        result=stress(dict(legs=legs,conservative=a),m,sample['p90_points'],2)
        if result.get('worst') is not None:
            return not result['breach'] and result['worst']>-a['stop']
    except (KeyError,ValueError,TypeError,ArithmeticError):
        pass
    return None


def matched(samples,p,cutoff):
    # Only common executable dates, identical quantities and non-overlapping holds.
    methods=(1,SAFE_CONDOR,SPOT_CONDOR)
    prepared=[]
    for sample in samples:
        try:
            if sample['sessions'] in (20,25):
                prepared.append((sample,frozen(sample,p)))
        except (KeyError,ValueError,TypeError,ArithmeticError):
            continue

    def stats(rows):
        if not rows:
            return None
        tests=[r['stress'] for r in rows if r['stress'] is not None]
        return dict(summary(rows),target_before_stop_observed_pct=100*mean(r['target'] for r in rows),
                    p90_samples=len(tests),p90_pass_pct=100*mean(tests) if tests else None,
                    regimes={k:summary([r for r in rows if r['regime']==k]) for k in {r['regime'] for r in rows}})

    results=[]
    for horizon in (20,25):
        for days in (5,7,10):
            for target in (25,50):
                groups=[[],[]]
                until=None
                for sample,engine in prepared:
                    if sample['sessions']!=horizon:
                        continue
                    try:
                        trades=[]
                        for method in methods:
                            cfg=dict(p,method=method,days=days,target=target,horizon=horizon)
                            trade=outcome(sample,cfg,engine)
                            trade['stress']=stress_pass(sample,cfg,engine)
                            trades.append(trade)
                        start=trades[0]['start']
                        end=max(t['end'] for t in trades)
                        if len({t['units'] for t in trades})!=1 or start<cutoff<=end or (until and start<=until):
                            continue
                        until=end
                        groups[int(start>=cutoff)].append(trades)
                    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError):
                        continue
                def compare(rows):
                    return {LIVE_METHODS[k]:stats([r[i] for r in rows]) for i,k in enumerate(methods)}
                results.append(dict(sessions=horizon,days=days,target=target,calibration=compare(groups[0]),
                                    held_out=compare(groups[1]),matched_dates=sum(map(len,groups)),
                                    held_out_stress_switch=stress_switch(groups[1])))
    return results


def stress_switch(rows):
    # Matched P90-only research rule. Selection must never inspect exit P&L.
    # No reconstructed IV or historical gap data when the archive lacks evidence.
    selected=[]
    baseline=[]
    switches=skips=0
    for group in rows:
        if any(r['stress'] is None for r in group):
            continue
        fly,equilibrium,spot=group
        baseline.append(fly)
        if fly['stress']:
            selected.append(fly)
        elif equilibrium['stress'] or spot['stress']:
            switches+=1
            selected.append(equilibrium if equilibrium['stress'] else spot)
        else:
            skips+=1
    if not baseline:
        return None
    return dict(matched=len(baseline),changed=switches,no_trade=skips,always_fly=summary(baseline),
                p90_selection=summary(selected) if selected else None,
                net_difference=sum(t['net'] for t in selected)-sum(t['net'] for t in baseline))
