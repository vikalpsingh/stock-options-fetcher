"""No broker dependency in DryRunAdapter. Only synthetic orders live here."""
from .market import require


class KiteReads:
    """Expose only the bound read methods needed by preview and MTM."""
    def __init__(self,kite):
        for key in ('profile','quote','positions','orders','margins','basket_order_margins','historical_data'):
            if hasattr(kite,key):
                setattr(self,key,getattr(kite,key))


class DryRunAdapter:
    dry_run=True
    paper_trading=False

    def __init__(self,run,log):
        self.run_id=run['test_run_id']
        self.orders=run['orders']
        self.log=log
        self.contracts=run['contracts']
        self.closing=False

    def get_orders(self):
        return list(self.orders.values())

    def get_order_trades(self,oid):
        return self.orders[oid]['trades']

    def get_positions(self):
        net={}
        for o in self.get_orders():
            symbol=o['tradingsymbol']
            net[symbol]=net.get(symbol,0)+o['filled_quantity']*(1 if o['transaction_type']=='BUY' else -1)
        return {'net':[dict(tradingsymbol=s,quantity=q,exchange='NFO',product='NRML') for s,q in net.items() if q]}

    def place_order(self,payload):
        symbol=payload['tradingsymbol']
        side=payload['transaction_type']
        contract=self.contracts[symbol]
        require(payload['order_type']=='LIMIT' and payload['quantity']>0 and payload['price']>0,
                'Invalid simulated LIMIT.')
        require(not any(o['tag']==payload['tag'] for o in self.get_orders()),'Duplicate test order.')
        if side=='SELL':
            if self.closing:
                require(all(p['quantity']>0 for p in self.get_positions()['net']),'Shorts remain.')
            else:
                hedges=[o for o in self.get_orders() if o['transaction_type']=='BUY']
                require(len(hedges)==len(self.contracts)//2 and all(
                    h['status']=='COMPLETE' and h['filled_quantity']==payload['quantity'] for h in hedges),
                    'Simulated hedge fills missing.')
        oid=f'TEST-ORDER-{len(self.orders)+1:04d}'
        phase=('SHORT_CLOSE' if side=='BUY' else 'HEDGE_CLOSE') if self.closing else side+'_ORDER'
        self.log(phase+'_PREPARED',payload,ltp=contract['last_price'],tick=contract['tick_size'])
        order=dict(payload,order_id=oid,status='OPEN',filled_quantity=0,pending_quantity=payload['quantity'],
                   phase=phase,trades=[])
        self.orders[oid]=order
        self.log(phase+'_SIMULATED',payload,order_id=oid,status='OPEN',pending=payload['quantity'])
        return {'order_id':oid}

    def fill(self,order,partial=False):
        require(order['status']=='OPEN','Order not pending.')
        qty=order['pending_quantity']
        if partial:
            qty//=2
            if not qty:
                return
        trade={k:order[k] for k in ('tradingsymbol','transaction_type','exchange','product','order_id')}
        order['trades'].append(dict(trade,average_price=order['price'],quantity=qty,
                                    trade_id=order['order_id']+'-'+str(len(order['trades'])+1)))
        order['filled_quantity']+=qty
        order['pending_quantity']-=qty
        if not order['pending_quantity']:
            order['status']='COMPLETE'
        self.log(order['phase']+('_PARTIAL_FILL' if partial else '_FILLED'),dict(trade,price=order['price'],quantity=qty),
                 pending=order['pending_quantity'],status=order['status'])

    def modify_order(self,oid,price):
        order=self.orders[oid]
        require(order['status']=='OPEN' and price>0,'Not modifiable.')
        order['price']=price
        self.log('ORDER_MODIFIED_SIMULATED',dict(order_id=oid,tradingsymbol=order['tradingsymbol'],
                 transaction_type=order['transaction_type'],quantity=order['pending_quantity'],price=price))
        return dict(order_id=oid,status='OPEN')

    def cancel_order(self,oid):
        order=self.orders[oid]
        require(order['status']=='OPEN','Not cancellable.')
        order.update(status='CANCELLED',pending_quantity=0)
        self.log('ORDER_CANCELLED_SIMULATED',dict(order_id=oid,tradingsymbol=order['tradingsymbol']))
        return dict(order_id=oid,status='CANCELLED')

