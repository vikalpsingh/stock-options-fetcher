"""Profile-bound TRADE adapter. All callbacks are existing server services.

Does not place orders or alter process-wide Kite credentials. Cost estimator is
mandatory: unknown charges cannot silently become zero in an automatic target.
"""
from copy import deepcopy


class TradeAgentAdapter:
    def __init__(self, account, client, state_factory, scan, watchlist, load_state,
                 build_review, approve_short, estimate_costs, smart_risk_context=None):
        self.account,self.client=account,client
        self.state_factory,self.scan,self.watchlist=state_factory,scan,watchlist
        self.load_state,self.build_review=load_state,build_review
        self.approve_short,self.estimate_costs=approve_short,estimate_costs
        self.smart_risk_context=smart_risk_context

    def candidates(self):
        rows=self.scan(self.account,self.watchlist(self.account),kite_client=self.client)['rows']
        return [row for row in rows if row.get('eligible') is True and row.get('side')=='SELL']

    def state(self, preview):
        state=self.state_factory()
        state.kite_profile=self.account
        state._agent_kite_client=self.client
        state.trade_symbol=preview['symbol']
        state.trade_contract_symbol=preview.get('short_symbol') or preview['contract']
        state.trade_hedge_symbol=preview.get('hedge_symbol','')
        state.trade_side,state.trade_product='SELL','NRML'
        state.trade_mode='PAPER' # LIVE still requires separate completed activation boundary
        state.trade_lots=preview.get('lots',1)
        state.trade_limit_price=0
        return state

    def review(self, row):
        state=self.state(row)
        self.load_state(state)
        preview,checks=self.build_review(state)
        preview=deepcopy(preview)
        preview['estimated_fees']=self.estimate_costs(preview)
        return preview,checks

    def renew_short(self, record):
        return self.approve_short(self.state(record['preview']),record)

    def risk_evidence(self, preview, now):
        from agentic_dhan_smart_risk import evaluate
        if self.smart_risk_context is None:
            return dict(gates={},gate_reasons={'integration':'Profile risk context unavailable'})
        context=self.smart_risk_context(self.account,now)
        symbols=[preview.get('short_symbol'),preview.get('hedge_symbol')]
        master=self.client.instruments('NFO');orders=self.client.orders()
        result=evaluate(self.account,preview,instruments=master,
                        quotes=self.client.quote(['NFO:'+s for s in symbols if s]),
                        orders=orders,config=context['config'],monthly=context['monthly'],now=now)
        from agentic_dhan_entry_context import event_check,portfolio_check,sector_mapping
        from agentic_dhan_smart_entry import settings
        cfg=settings(context['config'])
        event=event_check(preview['symbol'],preview['expiry'],now,cfg['smart_entry_holding_days'],
                          context.get('event_evidence',{}).get(preview['symbol'],{}))
        result['gates']['events']=event['passed'];result['gate_reasons']['events']=event['reason']
        result['holding_end']=event['holding_end']
        try:
            portfolio=portfolio_check(self.account,preview['symbol'],self.client.positions()['net'],
                                      context.get('allocations',[]),orders,master,sector_mapping())
        except Exception:
            portfolio=dict(passed=False,reason='Portfolio source unavailable')
        from agentic_dhan_entry_context import portfolio_scope_check
        scope=portfolio_scope_check(preview['symbol'],context.get('portfolio_scope') or {},now,sector_mapping())
        result['gates']['correlation']=portfolio['passed'] and scope['passed']
        result['gate_reasons']['correlation']=portfolio['reason'] if not portfolio['passed'] else scope['reason']
        result['portfolio_scope']=scope
        result['portfolio']=portfolio
        return result
