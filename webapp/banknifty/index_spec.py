"""Server-selected desk identity. Never derive ownership from a request payload."""
from dataclasses import dataclass


@dataclass(frozen=True)
class IndexDesk:
    symbol: str
    spot: str
    origin: str
    title: str
    route: str
    gaps: tuple
    gap: int

    @property
    def paper(self):
        return self.origin+'/PAPER/'


BANK=IndexDesk('BANKNIFTY','NSE:NIFTY BANK','BANKNIFTY','BANKNIFTY','banknifty',tuple(range(100,901,100)),600)
PLUS=IndexDesk('NIFTY','NSE:NIFTY 50','NIFTY_PLUS','NIFTY+','nifty-plus',(100,150,200,250,300,400,500),200)


NHC=IndexDesk("NIFTY",PLUS.spot,"NIFTY_HCREDIT","NIFTY-HCredit","nifty-hcredit",PLUS.gaps+(600,),300)


def spec(market):
    return PLUS if market.get('underlying')=='NIFTY' else BANK

