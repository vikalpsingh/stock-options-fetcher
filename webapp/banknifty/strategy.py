"""Profile preferences and additional limits. Never raise platform ceilings."""
import json
from decimal import Decimal
from itertools import product
from nifty3.capital import finite
from .index_spec import BANK, PLUS, spec
from .market import require

DEFAULTS=dict(otm=5,gap=600,pe=15000,ce=15000,basket=25000,per_lot=10000,exit_debit=None)
GAPS=BANK.gaps


def bank_auto_width(desk, cfg):
    return desk == BANK and cfg.get('optimizer') == 'BALANCED' and cfg.get('width_mode', 'AUTO') == 'AUTO'


def validate(raw,desk=BANK):
    extra=dict(selection='OTM',delta_min=.10,delta_max=.18) if desk==PLUS else {}
    if isinstance(raw,dict) and 'optimizer' in raw:
        extra.update(optimizer='BALANCED',imbalance=.05,pe_otm=0,ce_otm=0,pe_gap=0,ce_gap=0)
        if desk==BANK:
            extra['width_mode']='AUTO'
        if desk==PLUS:
            extra.update(width_mode='FIXED',exit_minutes=20,exit_days=7,min_credit=0,capture=60,cons_min=.08,cons_max=.14,
                         high_min=.18,high_max=.25)
    require(isinstance(raw,dict) and set(raw)<=set(DEFAULTS)|set(extra),'Invalid '+desk.title+' configuration.')
    cfg={**DEFAULTS,'otm':4 if desk==PLUS else 5,'gap':desk.gap,**extra,**raw}
    if 'optimizer' in raw:
        from .condor import BANDS
        require(isinstance(cfg['optimizer'],str) and cfg['optimizer'] in BANDS,'Invalid optimizer')
        require(cfg['width_mode'] in ('AUTO','FIXED'),'Invalid width mode')
        imbalance=finite(cfg['imbalance'])
        require(imbalance is not None and 0<=imbalance<=1,'Invalid delta imbalance')
        cfg['imbalance']=imbalance
        for k in ('pe','ce'):
            for key,allowed in [('otm',range(3,9)),('gap',desk.gaps)]:
                value=cfg[k+'_'+key]
                require(type(value) is int and (value==0 or value in allowed),'Invalid wing preference')
    if desk==PLUS:
        if 'optimizer' in cfg:
            for key,allowed in [('exit_minutes',(20,30,45,60)),('exit_days',(7,10,14))]:
                require(type(cfg[key]) is int and cfg[key] in allowed,'Invalid exit time')
            for field in ('capture','min_credit','cons_min','cons_max','high_min','high_max'):
                cfg[field]=finite(cfg[field])
                require(cfg[field] is not None,'Invalid '+field)
            require(0<cfg['capture']<=100 and cfg['min_credit']>=0,'Check credit and capture preferences')
            for prefix in ('cons','high'):
                require(0<cfg[prefix+'_min']<=cfg[prefix+'_max']<1,'Check profile delta preference')
        lo,hi=finite(cfg['delta_min']),finite(cfg['delta_max'])
        require(cfg['selection'] in ('OTM','DELTA','PERCENTILE') and lo and hi and 0<lo<=hi<1,'Check short delta range.')
        cfg.update(delta_min=lo,delta_max=hi)
    for k,allowed in [('otm',range(3,9)),('gap',desk.gaps)]:
        require(type(cfg[k]) is int and cfg[k] in allowed,'Invalid '+k+' selection.')
    for k in ('pe','ce','basket','per_lot','exit_debit'):
        if k=='exit_debit' and cfg[k] is None:
            continue
        x=finite(cfg[k])
        require(x is not None and 0<=x<=100000000 and (k=='exit_debit' or x>0),
                'Invalid amount for '+k)
        cfg[k]=x
    return cfg


def preferences(repo,save=None):
    with repo.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS banknifty_preferences(
            owner TEXT PRIMARY KEY, revision INTEGER NOT NULL, settings TEXT NOT NULL)""")
        if save is not None:
            db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT revision,settings FROM banknifty_preferences WHERE owner=?',(repo.owner,)).fetchone()
        revision,settings=(row[0],json.loads(row[1])) if row else (0,{})
        if save is not None:
            require(save.get('revision')==revision,'Settings changed. Reload BANKNIFTY.')
            settings=dict(risk=validate(save.get('risk'),repo.desk),lots=save.get('lots'),side=save.get('side'),
                          basis=save.get('basis'),value=finite(save.get('value')),expiry=save.get('expiry'),
                          capital=finite(save.get('capital',0)),stop=finite(save.get('stop',3000)))
            require(type(settings['lots']) is int and 1<=settings['lots']<=4
                    and settings['side'] in ('PE','CE','BOTH') and settings['basis'] in
                    ('PCT_MAX_NET','PERCENT_GROSS_CREDIT_CAPTURED','MAX_NET_EXPIRY_PROFIT_TARGET','EARLY_EXIT_REALIZED_NET_PROFIT','PCT_CREDIT_CAPTURED','INR_PER_LOT','INR_NET_PROFIT','PCT_MARGIN_RETURN','PCT_ALLOCATED_CAPITAL')
                    and settings['value'] and settings['value']>0 and settings['stop'] and settings['stop']>0
                    and settings['capital'] is not None and settings['capital']>=0
                    and (settings['basis']!='PCT_ALLOCATED_CAPITAL' or settings['capital']>0),'Check strategy, lots and profit target.')
            if settings['basis']=='PCT_MAX_NET':
                require(repo.desk==PLUS and settings['value']<=100,'Check net capture percentage')
            if repo.desk==PLUS:
                settings.update(condor=save.get('positional') is True and settings['side']=='BOTH',
                                holding=save.get('holding','POSITIONAL'))
                require(settings['holding'] in ('POSITIONAL','INTRADAY'),'Invalid holding period')
            from datetime import date
            require(isinstance(settings['expiry'],str),'Choose an expiry.')
            date.fromisoformat(settings['expiry'])
            revision+=1
            db.execute('INSERT OR REPLACE INTO banknifty_preferences VALUES(?,?,?)',
                       (repo.owner,revision,json.dumps(settings,allow_nan=False)))
    return dict(revision=revision,settings=settings)


def budgets(m,legs,lots,cfg,loss,profit,*,hc_limits=None):
    """Equal fee allocation per wing. Each leg contributes its own slippage."""
    allowance=m.get('remaining')
    # Only server-selected NIFTY-HCredit can use a higher saved account cap.
    # Standalone and intermediate losses may exceed final basket loss. Each
    # stays bounded by the saved NIFTY limits, shared capital and 25k ceiling.
    nh=m.get('nhc_limits') if m.get('underlying')=='NIFTY' and m.get('hcredit') else None
    per_lot=min(cfg['per_lot'],nh['loss'] if nh else 10000)
    hard=per_lot*lots
    basket=min(cfg['basket'],hard,25000)
    if allowance is not None:
        basket=min(basket,allowance)
    sides={}
    blocks=[]
    for hedge,short in zip(legs[::2],legs[1::2]):
        kind=short['option_type']
        width=abs(short['strike']-hedge['strike'])
        qty=short['quantity']
        credit=(short['price']-hedge['price'])*qty
        fees=m['fees']*lots*2/len(legs)
        slip=2*qty*(short['tick_size']+hedge['tick_size'])
        net=credit-fees-slip
        require(net>0,kind+' spread credit must exceed allocated costs.')
        modeled=width*qty-net
        require(modeled>0,kind+' spread prices inconsistent with width.')
        requested=cfg[kind.lower()]
        limit=min(requested,basket)
        if nh:
            requested=min(requested,nh[kind.lower()]*lots)
            limit=min(requested,cfg['per_lot']*lots,cfg['basket'],25000)
            # Unknown capacity is blocked separately, never report a fictitious zero wing limit.
            if allowance is not None:
                limit=min(limit,allowance)
        if hc_limits:
            requested=hc_limits[kind.lower()]
            limit=min(requested,allowance) if allowance is not None else requested
        excess=max(0,modeled-limit)
        if excess>1e-7:
            blocks.append(f'{kind} RISK LIMIT EXCEEDED by ₹{excess:,.2f} (effective ₹{limit:,.2f})')
        sides[kind]=dict(short=short['strike'],hedge=hedge['strike'],width=width,credit=credit,fees=fees,
                         slippage=slip,net=net,loss=modeled,requested=requested,limit=limit,
                         excess=excess,otm=100*abs(short['strike']/m['spot']-1))
    if loss>basket+1e-7:
        blocks.append(f'Basket RISK LIMIT EXCEEDED by ₹{loss-basket:,.2f} (effective ₹{basket:,.2f})')
    debit=cfg['exit_debit']
    return dict(sides=sides,basket_limit=basket,requested=cfg,per_lot=per_lot,
                early_profit=None if debit is None else profit-debit*legs[0]['quantity'],
                feasible_7000=profit>=7000,blocks=blocks)


def delta_ok(cfg,row):
    value=finite(row.get('delta'))
    return value is not None and cfg['delta_min']<=value*(1 if row['instrument_type']=='CE' else -1)<=cfg['delta_max']


def configured(m,policy,side,search=False,spreads_only=False,*,stream_premium=False,income_search=False):
    """Search only outward and only at the selected exact hedge gap."""
    from .engine import evaluate, ranking_key
    require(side in ('PE','CE','BOTH'),'Select a strategy.')
    require(m.get('research') or m['quality']=='LIVE','Refresh '+spec(m).title+' spot before strike selection.')
    cfg=validate(policy.get('risk',{}),spec(m))
    chain=m['chain']
    result={'PE':[],'CE':[],'BOTH':[]}
    wings={}
    notes=[]
    optimized=policy.get('positional') and side=='BOTH'
    held={p['symbol'] for p in m['positions']} if search and m.get('separate_positions') else set()
    for kind,sign in [('PE',-1),('CE',1)]:
        otm=cfg.get(kind.lower()+'_otm') or cfg['otm']
        gap=cfg.get(kind.lower()+'_gap') or cfg['gap']
        if side not in (kind,'BOTH'):
            continue
        ref=Decimal(str(m['spot']))*(100+sign*otm)/100
        if cfg.get('selection')=='PERCENTILE':
            history=m.get('condor_history')
            if not history:
                wings[kind]=[]
                notes.append('Percentile selection requires historical movement data')
                continue
            ref=Decimal(str(m['spot']))*(100+sign*Decimal(str(history['down' if sign<0 else 'up'])))/100
        index={r['strike']:s for s,r in chain.items() if s not in held and r['instrument_type']==kind and
               r['expiry']==m['expiry'] and r.get('instrument_token') and r.get('tick_size',0)>0}
        strikes=sorted((k for k in index if sign*(Decimal(str(k))-ref)>=0),reverse=sign<0)
        if cfg.get('selection')=='DELTA':
            if optimized and spec(m)==PLUS:
                from .condor import delta_band
                lo,hi=delta_band(cfg,cfg['optimizer'])
                cfg=dict(cfg,delta_min=lo,delta_max=hi)
            midpoint=(cfg['delta_min']+cfg['delta_max'])/2
            strikes=[k for k in index if sign*(k-m['spot'])>0 and delta_ok(cfg,chain[index[k]])]
            strikes.sort(key=lambda k:(abs(abs(chain[index[k]]['delta'])-midpoint),sign*k))
            if not strikes:
                notes.append(kind+' · no verified OTM short in the selected delta range')
                wings[kind]=[]
                continue
        if not strikes:
            notes.append(f'{kind} · no listed short beyond {ref:,.2f}')
        pairs=[]
        for k in strikes if search else strikes[:1]:
            auto_width=bank_auto_width(spec(m),cfg) or (spec(m)==PLUS and cfg.get('width_mode')=='AUTO')
            if optimized and search and auto_width and not cfg.get(kind.lower()+'_gap'):
                for width in sorted(spec(m).gaps,key=lambda w:abs(w-gap)):
                    h=k+sign*width
                    if h in index and chain[index[h]]['lot_size']==chain[index[k]]['lot_size']:
                        pairs.append([index[h],index[k]])
                continue
            h=k+sign*gap
            if h not in index or chain[index[h]]['lot_size']!=chain[index[k]]['lot_size']:
                if k==strikes[0]:
                    alternatives=[str(k+sign*g) for g in spec(m).gaps if k+sign*g in index and
                                  chain[index[k+sign*g]]['lot_size']==chain[index[k]]['lot_size']]
                    notes.append(f'{kind} {k:g} · hedge {h:g} unavailable. Listed alternatives: '+(', '.join(alternatives) or 'none'))
                continue
            pairs.append([index[h],index[k]])
        wings[kind]=pairs
    if optimized and search:
        from .condor import premium_finalists, shortlist
        if bank_auto_width(spec(m),cfg) or income_search:
            from itertools import islice
            stream=premium_finalists(m,wings,policy,notes)
            result['BOTH']=stream if stream_premium else list(islice(stream,9))
        else:
            result['BOTH']=shortlist(m,wings,policy,notes)
        return result,notes
    if side=='BOTH' and not search:
        groups={side:[a+b for a,b in product(wings['PE'],wings['CE'])]}
    else:
        groups=wings
    def collect(key,choices):
        errors=[]
        for symbols in choices:
            try:
                result[key].append(evaluate(m,symbols,policy))
            except ValueError as exc:
                errors.append(str(exc))
        if not result[key] and errors:
            notes.append(key+' · '+errors[0])
        result[key]=sorted(result[key],key=lambda c:ranking_key(m,c))[:5]
    for key,choices in groups.items():
        collect(key,choices)
    if side=='BOTH' and search and not spreads_only:
        collect('BOTH',(p['symbols']+c['symbols'] for p,c in product(result['PE'],result['CE'])))
        # BANKNIFTY needs alternatives until the broker margin check has run.
        if spec(m)==PLUS or m.get('research'):
            result['BOTH']=result['BOTH'][:1]
    return result,notes


def exit_limits(candidate):
    if candidate.get("underlying")=="NIFTY" and candidate["policy"].get("nhc"):
        return 20,8
    # Authorised exits can be scheduled earlier, never later than the existing cutoffs.
    if candidate.get('underlying')=='NIFTY' and candidate['policy'].get('positional'):
        cfg=candidate['policy']['risk']
        return max(20,cfg.get('exit_minutes',20)),max(7,cfg.get('exit_days',7))
    return 20,7
