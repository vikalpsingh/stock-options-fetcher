// BANKNIFTY only. Keep order supervision on its own timer.
let bankPageDue=Infinity, bankPageSeconds=0;
const checkPageSession=sessionRefresh([el('pageRefresh')],seconds=>{
 bankPageSeconds=seconds;
 bankPageDue=seconds?Date.now()+seconds*1000:Infinity;
});
function refreshBankPage(){
 checkPageSession();
 if(document.hidden||Date.now()<bankPageDue||!preferencesReady||pendingLoads.size||
    document.querySelector('dialog[open], input:focus, textarea:focus, select:focus:not(#pageRefresh)'))return;
 bankPageDue=Date.now()+bankPageSeconds*1000;
 refreshChecks();
 if(!el('bankPnl').hidden)el('bankCheck').click();
 else if(!el('bankMarket').hidden)el('mrRefresh').click();
 else if(!el('bankLogs').hidden)el('refreshLogs').click();
 else if(!el('bankHistory').hidden)monitor(true);
 else if(!el('bankTrading').hidden)el('refresh').click();
}
setInterval(refreshBankPage,1000);
