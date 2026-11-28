"""Compact server-rendered research status; never an order authorization."""
from html import escape
import json
from agentic_dhan_smart_entry import settings


def monitor(config, snapshot):
    e=lambda v:escape(str(v),quote=True)
    cfg=settings(config)
    try: data=json.loads((snapshot or {}).get('detail') or '{}')
    except (ValueError,TypeError):data={}
    evidence=data.get('evidence') or {}
    from smart_reversal import compact_html
    reversal_panel=compact_html(evidence.get('smart_reversal'))
    values=[('Candidate',data.get('symbol')),('Sector',data.get('sector')),('Spread',data.get('option_type')),
            ('Decision',data.get('decision','WAIT')),('Research score',data.get('score')),('Daily DTV',evidence.get('dtv')),
            ('VWAP confirmation',evidence.get('vwap_confirmed')),('ADX14',evidence.get('adx14')),
            ('+DI / −DI',f"{evidence.get('plus_di','?')} / {evidence.get('minus_di','?')}"),
            ('Breadth',evidence.get('breadth')),('Coverage',evidence.get('breadth_coverage')),
            ('Opening range',evidence.get('opening_range_confirmed')),('Potential net credit ₹',evidence.get('potential_net_credit')),
            ('Maximum loss ₹',evidence.get('max_loss')),('Margin ₹',evidence.get('required_margin')),
            ('Credit / risk',evidence.get('credit_risk_ratio')),('ER5 / ER10',f"{evidence.get('er5','?')} / {evidence.get('er10','?')}"),
            ('Holding days',cfg['smart_entry_holding_days']),('Target % capital',cfg['smart_entry_target_pct']),
            ('Planned exit date',evidence.get('holding_end')),('Volatility check',evidence.get('volatility_ok')),
            ('VWAP source',evidence.get('vwap_source','Equity traded volume')),
            ('Market data',evidence.get('market_at')),('Next evaluation',data.get('next_evaluation'))]
    def cells(rows):
        return ''.join(f'<div><small>{e(label)}</small><b>{e(value if value is not None else "UNVERIFIED")}</b></div>' for label,value in rows)
    cards=cells(values[:5])
    indicator_details='<details><summary>All market, liquidity and risk metrics</summary><div class="grid">'+cells(values[5:])+'</div></details>'
    reasons=''.join('<li>'+e(reason)+'</li>' for reason in data.get('reasons',[]))
    sre=evidence.get('sre') or {}
    sre_panel='<p><b>Hourly SRE: '+e(sre.get('status','Not enabled'))+'</b> · Score '+e(sre.get('score','—'))+'/100 (research)</p>'
    sre_panel+='<ul>'+''.join('<li>'+e(reason)+'</li>' for reason in sre.get('reasons',[]))+'</ul>'
    from smart_reversal_charts import render as reversal_charts
    sre_panel+=reversal_charts(evidence.get('smart_reversal'),sre,sre.get('five_history'))
    chart=reversal_panel+sre_panel+chart_markup(evidence)
    return f'<section><h2>Smart Entry Monitor · DRY RUN</h2><p>{"ENABLED" if cfg["smart_entry_enabled"] else "DISABLED"} · {e(cfg["smart_entry_start"])}–{e(cfg["smart_entry_end"])} IST · every 5 minutes. No automatic entry orders are sent.</p><div class="grid">{cards}</div><ul>{reasons}</ul>{indicator_details}{chart}<p>Score is a research ranking, not a win probability. Portfolio/event checks, closing handoff and historical validation must be completed before order activation.</p></section>'


def chart_markup(evidence):
    if not evidence.get('chart'):
        return '<p>Intraday chart: completed price and volume data not yet verified.</p>'
    data=json.dumps({k:evidence.get(k) for k in ('chart','opening_high','opening_low','signal_at')},allow_nan=False).replace('<','\\u003c')
    # Reuse the same Lightweight Charts version/API as directional_ui.py.
    return '<div id="smart-entry-chart" style="height:240px" aria-label="Completed five-minute price and VWAP chart"></div><small>IST · price / VWAP · opening range. Research signal marker is not an executed entry.</small><script type="application/json" id="smart-entry-chart-data">'+data+'</script>'+CHART_SCRIPT


CHART_SCRIPT='''<script>(async()=>{
 const box=document.getElementById('smart-entry-chart');
 try{
 if(!window.LightweightCharts)await new Promise((resolve,reject)=>{const s=document.createElement('script');s.src='https://cdn.jsdelivr.net/npm/lightweight-charts@5.0.9/dist/lightweight-charts.standalone.production.js';s.onload=resolve;s.onerror=reject;document.head.appendChild(s);});
 const data=JSON.parse(document.getElementById('smart-entry-chart-data').textContent),LC=window.LightweightCharts;
 const chart=LC.createChart(box,{autoSize:true,layout:{background:{type:'solid',color:'#ffffff'},textColor:'#334155'},timeScale:{timeVisible:true},localization:{timeFormatter:t=>new Date(t*1000).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'})}});
 let price;
 for(const [key,color] of [['close','#168eab'],['vwap','#d68d21']]){const series=chart.addSeries(LC.LineSeries,{color,lineWidth:2,title:key});series.setData(data.chart.map(p=>({time:Date.parse(p.at)/1000,value:p[key]})));if(key==='close')price=series;}
 for(const key of ['opening_high','opening_low'])if(Number.isFinite(data[key]))price.createPriceLine({price:data[key],color:'#8994a3',lineWidth:1,lineStyle:LC.LineStyle.Dotted,axisLabelVisible:true,title:key});
 if(data.signal_at)LC.createSeriesMarkers(price,[{time:Date.parse(data.signal_at)/1000,position:'aboveBar',color:'#986324',shape:'circle',text:'Research setup'}]);
 chart.timeScale().fitContent();
 }catch(e){box.textContent='Chart unavailable; server decisions remain visible above.';}
})();</script>'''


def configuration(config):
    cfg=settings(config)
    fields=''
    for key,label,kind in [('smart_entry_start','First evaluation','time'),('smart_entry_end','Last evaluation','time'),
                           ('smart_entry_min_score','Minimum research score','number'),('smart_entry_holding_days','Planned holding days (1–5)','number'),
                           ('smart_entry_target_pct','Smart strategy capital target (%)','number')]:
        fields+=f'<label>{label}<input name="agentic_{key}" id="agentic-{key}" type="{kind}" step="{300 if kind=="time" else ".01"}" value="{escape(str(cfg[key]))}"></label>'
    return f'<fieldset><legend>Smart Entry research · orders disabled</legend><label><input type="checkbox" name="agentic_smart_reversal_enabled" id="agentic-smart-reversal-enabled" value="yes" {"checked" if cfg["smart_reversal_enabled"] else ""}> Require hourly RSI/Williams reversal and five-minute confirmation (research only)</label><label><input name="agentic_smart_entry_enabled" id="agentic-smart-entry-enabled" type="checkbox" value="yes" {"checked" if cfg["smart_entry_enabled"] else ""}> Enable five-minute dry-run evaluations</label>{fields}<p>Replaces fixed 10:00 submission. Existing positions retain their saved execution workflow. New Smart Entry target defaults to 10% of capital; unreachable targets block readiness.</p></fieldset>'
