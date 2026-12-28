// The server supplies exchange-session windows as epoch milliseconds.
function sessionRefresh(selects, changed, windows=/* session windows */[]){
 const choices=[[0,'No refresh'],[30,'30 seconds'],[60,'1 minute'],[300,'5 minutes'],[600,'10 minutes']];
 let selected=60, current, seconds=0;
 function apply(){
  const now=Date.now();
  const active=windows.find(([open,close])=>open<=now&&now<close);
  const next=active?selected:0;
  if(current===active&&seconds===next&&initialized)return;
  current=active;seconds=next;initialized=true;
  for(const select of selects){
   select.value=String(seconds);
   for(const option of select.options)option.disabled=!active&&option.value!=='0';
   select.title=active?'Refresh this page during trading hours':'No refresh outside verified trading hours';
  }
  changed(seconds);
 }
 let initialized=false;
 for(const select of selects){
  select.innerHTML=choices.map(([n,label])=>'<option value="'+n+'">'+label+'</option>').join('');
  select.addEventListener('change',e=>{
   e.stopPropagation();
   selected=Number(select.value);
   apply();
  });
 }
 apply();
 return apply;
}
