// Price bounds from visible candle wicks. Overlays never redefine the high or low.
function candleRange(bars,visible=null,extras=[]){
 let high=-Infinity,low=Infinity;
 for(const b of bars){
  if(visible&&(b.time<visible.from||b.time>visible.to))continue;
  if(!Number.isFinite(b.high)||!Number.isFinite(b.low)||b.high<b.low)continue;
  high=Math.max(high,b.high);low=Math.min(low,b.low);
 }
 if(!Number.isFinite(high))return null;
 let upper=high,lower=low;
 for(const price of extras)if(Number.isFinite(price)){
  upper=Math.max(upper,price);lower=Math.min(lower,price);
 }
 const pad=Math.max(1,(upper-lower)*.09);
 return {high,low,lo:lower-pad,hi:upper+pad};
}
function rangeMarks(range,y,left,right){
 const marks=range.high===range.low?[[range.high,'HIGH / LOW','#37556d']]:
  [[range.high,'HIGH','#007660'],[range.low,'LOW','#b12d44']];
 return marks.map(([price,name,color])=>{
  const text=name+' '+price.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
  const pos=y(price),ty=pos+(name==='LOW'?14:-5);
  return '<g data-extreme="'+name+'" pointer-events="none"><path d="M'+left+' '+pos+' H'+right+'" stroke="'+color+'" stroke-width="1.5" stroke-dasharray="6 4"/><text x="'+(left+5)+'" y="'+ty+'" font-size="13" font-weight="700" fill="'+color+'" stroke="white" stroke-width="4" paint-order="stroke">'+text+'</text></g>';
 }).join('');
}
