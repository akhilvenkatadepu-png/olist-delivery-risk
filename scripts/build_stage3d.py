"""Olist Stage 3D. Save in scripts/. No additional packages or network required.
Build an offline training review from the two local aggregate reports.
The narrative and checks are specific to the validated 2018 Olist snapshot.
"""
from pathlib import Path
import json
import re

REPORTS = Path(__file__).resolve().parents[1] / 'reports'


def read_data(folder):
    s = (folder/'stage3c_statistics.txt').read_text(encoding='utf-8-sig')
    eda = (folder/'stage3b.txt').read_text(encoding='utf-8-sig')
    if 'PASS - cohort and contrast counts reconciled' not in s or 'PASS 17 / 17' not in eda:
        raise ValueError('Use the verified Stage 3B and 3C.2 reports.')
    windows = {}
    contrasts = {}
    for line in s.splitlines():
        r = line.split(' | ')
        if len(r) == 7 and r[0].startswith('2018-'):
            windows[r[0]] = [*map(int,r[1:5]), *map(float,re.findall(r'\d+\.\d+',r[5]))]
        if len(r)==9 and r[1].startswith('2018-'):
            a,n=map(int,r[2].split('/'))
            b,m=map(int,r[3].split('/'))
            contrasts.setdefault(r[0],{})[r[1]]=[a,n,b,m,int(r[5]),int(r[6]),float(r[7]),float(r[8])]
    months = {}
    for line in eda.splitlines():
        r = [x.strip() for x in line.split('|')]
        if r[0]=='month':
            months[r[1]]=list(map(int,r[2:5]))
        elif r[0]=='02 approval month':
            months[r[1]].append(int(r[3]))
    comparisons = ['All interstate / same state','Freight BRL 40+ / below 15','Weight 10+ kg / below 1 kg',
                   'Customer RJ / SP','Multiple sellers / single seller','Weekend / weekday']
    checks = {'2018-03-01':[57137,57099,38,3704], '2018-04-01':[64220,63998,222,4891],
              '2018-05-01':[70844,68277,2567,4947]}
    for k,expected in checks.items():
        counts = [sum(vals[i] for month,vals in months.items() if month<k[:7]) for i in range(4)]
        if counts!=expected or windows[k][:4]!=expected or len(windows[k])!=7:
            raise ValueError('Training window mismatch: '+k)
    if months.get('2018-04')!=[6624,4279,2345,56] or len(windows)!=3:
        raise ValueError('Unexpected April population or window count.')
    return dict(w=windows, c=[contrasts[k] for k in comparisons], m=months)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Olist | Delivery risk before May 2018</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f4ed;color:#142e37;font:16px/1.48 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1100px;margin:auto;padding:30px 24px}header,nav,.row,.legend,.head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}
header{padding-bottom:17px;border-bottom:1px solid #a9b6b3;font-weight:700;letter-spacing:.12em;font-size:12px}
.logo{background:#0e6961;color:white;padding:6px 10px;border-radius:5px;margin-right:12px}
h1,h2,p{margin:0}h1{font:normal clamp(35px,5.2vw,58px)/1.13 Georgia,serif;letter-spacing:-.035em;margin:28px 0 12px}h2{font-size:23px;line-height:1.24;letter-spacing:-.03em}
.sub{font-size:17px;max-width:880px;color:#37515b}nav{margin:26px 0 14px}nav div{display:flex;gap:5px;flex-wrap:wrap}
button{font:inherit;font-size:14px;background:white;color:#17383f;font-weight:650;border:1px solid #b5c4bf;border-radius:6px;padding:10px 14px;cursor:pointer}button[aria-pressed=true]{color:white;background:#0e6961;border-color:#0e6961}
button:focus-visible,summary:focus-visible{outline:3px solid #ba6124;outline-offset:3px}button:hover{border-color:#0e6961}
.stats{display:grid;grid-template-columns:repeat(4,1fr);background:#143741;border-radius:12px;padding:22px 12px;color:white}
.stat{padding:0 18px;border-left:1px solid #42606a}.stat:first-child{border:0}.stat div{font-size:clamp(22px,3vw,34px);font-weight:650;letter-spacing:-.03em}
.stat small{color:#b8d9da}.stat span{font-size:13px;color:#e2f2f0}section{margin-top:18px;padding:25px 26px;background:#fff;border-radius:12px;border:1px solid #e1e4de}
.desc,footer,.legend,small{font-size:14px;color:#49616a}.desc{margin-top:9px}.legend{justify-content:flex-start;gap:18px;margin:12px 0}
i{display:inline-block;width:11px;height:11px;border-radius:50%;background:#087769;margin-right:6px}i.old{background:white;border:2px solid #687583}i.pen{border-radius:2px;background:#c66526}
.line{display:grid;align-items:center;grid-template-columns:235px 1fr 82px 83px;gap:13px;min-height:49px;border-bottom:1px solid #e5ebe8;font-size:14px}
.line div:nth-last-child(-n+2){text-align:right}.line strong{color:#056e62}.line.label{font-size:12px;font-weight:600;color:#486269;min-height:35px}
.axis,.track{position:relative;height:30px;margin:0 8px}.axis span{position:absolute;transform:translateX(-50%);top:6px}
.track{background:linear-gradient(to right,transparent 49.8%,#889698 49.8% 50.2%, transparent 50.2%)}
.track b{position:absolute;height:3px;top:14px;background:#87999d}.track i{position:absolute;top:9px;transform:translateX(-50%);width:12px;height:12px;margin:0}
.track i.old{width:16px;height:16px;top:7px}.track i:not(.old){border:1px solid white}
.note{background:#eff6f2;border-left:3px solid #138175;padding:13px 15px;font-size:14px;margin-top:18px}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;margin:14px 0;font-size:14px}th,td{text-align:right;padding:9px 10px;white-space:nowrap;border-bottom:1px solid #e1e8e5}th{font-size:12px;color:#46626a}th:first-child,td:first-child{text-align:left}tr.sel{background:#e4f4ed;font-weight:650}
.bar{background:#edf1ee;display:inline-block;width:100px;margin-left:12px;text-align:left;height:9px}.bar b{display:block;background:#c66526;height:100%}
summary{cursor:pointer;color:#086a60;font-weight:650;font-size:14px;margin-top:13px}footer{padding:22px 4px 32px}
@media(max-width:740px){main{padding:20px 12px}.stats{grid-template-columns:1fr 1fr;gap:13px;padding:16px 4px}.stat:nth-child(3){border:0}.stat{padding:0 10px}section{padding:17px 12px}.line{grid-template-columns:1fr 54px 60px;gap:6px;padding:5px 0;font-size:13px}.line>div:first-child{grid-column:1/-1;font-weight:650}.label>div:first-child{display:none}button{padding:9px 10px}.stat small{font-size:11px}.legend{font-size:12px}}
@media print{main{padding:0}body{background:white}section{break-inside:avoid}nav button[aria-pressed=false]{display:none}*{print-color-adjust:exact}}
</style></head>
<body><main>
<header><span><span class="logo">OLIST</span> DELIVERY RISK</span><span>TRAINING REVIEW &nbsp; / &nbsp; 01 MAY 2018</span></header>
<h1>Which orders were more likely to arrive late?</h1>
<p class="sub">Use approvals through March for the first model. April gives those orders time to arrive before the May 1 cutoff. Among April approvals, 35.4% still lacked a recorded delivery at that point.</p>
<nav aria-label="Last month included"><b>Include approvals through</b><div id="buttons"></div></nav>
<div id="stats" class="stats" aria-live="polite"></div>
<section><h2>How the comparisons change after adjustment</h2>
<p class="desc">The first group is compared with the second. A risk ratio of 2 means twice the late rate. Both dots use orders from groups represented on both sides of the comparison.</p>
<div class="legend"><span><i class="old"></i>Unadjusted</span><span><i></i>Adjusted</span><span>1× marks equal risk · logarithmic scale</span></div>
<div class="line label"><div>Comparison</div><div class="axis" id="axis"></div><div>Before</div><div>Adjusted</div></div>
<div id="plot"></div><p class="note" id="insight"></p>
<p class="desc">Mantel–Haenszel ratios compare orders within approval month. All except the interstate comparison also account for seller geography. The adjusted estimates have no reported confidence intervals.</p>
<details><summary>Inspect sample sizes and late counts</summary><div class="scroll"><table><thead><tr><th>Comparison</th><th>Late / first group</th><th>Late / second group</th><th>Shared orders</th><th>Shared strata</th></tr></thead><tbody id="sizes"></tbody></table></div><p class="desc">Counts in the first two columns cover all mature orders in each comparison. Only the shared subset contributes to the chart.</p></details>
</section>
<section><h2>Choosing a training window</h2>
<p class="desc">All windows start September 15, 2016. Outcomes are counted only for deliveries before May 1, 2018. The windows overlap and differ in seasonal mix.</p>
<div class="scroll"><table><thead><tr><th>Through</th><th>Eligible</th><th>Pending</th><th>Pending share</th><th>Observed late rate</th><th>Possible full rate</th></tr></thead><tbody id="periods"></tbody></table></div>
<p class="desc">The possible range assigns every pending order first to on time, then to late. It measures uncertainty from missing outcomes alone.</p>
<h2 style="margin-top:24px">Why April needs more follow-up</h2>
<div class="scroll"><table><thead><tr><th>Approval month</th><th>Eligible</th><th>Pending</th><th>Pending share</th><th>Late among delivered</th></tr></thead><tbody id="monthly"></tbody></table></div>
<p class="desc">April's 1.31% observed late rate covers only 4,279 delivered orders. Slower orders had less time to appear, so the apparent improvement may be misleading.</p></section>
<footer>Olist Brazilian e-commerce data · Stage 3B and 3C.2 aggregate reports · Delivery is late when its calendar date exceeds the promised date. Results apply to retrospectively eligible, eventually delivered orders. The comparisons are exploratory and cannot establish causality. Treating orders from the same buyer or seller as independent can make confidence intervals too narrow. No validation or test orders are shown.</footer>
</main><script>
const data=__DATA__;
const el=id=>document.getElementById(id);
const names=['Interstate vs same state','Freight ≥ R$40 vs < R$15','Weight ≥ 10 kg vs < 1 kg','Rio de Janeiro vs São Paulo','Multiple vs single seller','Weekend vs weekday'];
const dates=['2018-03-01','2018-04-01','2018-05-01'], labels=['February','March','April'];
const num=n=>n.toLocaleString('en-US'), pct=(a,b)=>(100*a/b).toFixed(2)+'%', pos=x=>50+20*Math.log2(x);
const row=(v,cls='')=>'<tr class="'+cls+'">'+v.map(x=>'<td>'+x+'</td>').join('')+'</tr>';
el('axis').innerHTML=[.25,.5,1,2,4].map(x=>'<span style="left:'+pos(x)+'%">'+x+'×</span>').join('');
dates.forEach((k,i)=>{let b=document.createElement('button');b.textContent=labels[i]+' 2018';b.onclick=()=>draw(i);el('buttons').appendChild(b)});
function draw(i){
 const key=dates[i], [all,n,p,l,rate,lo,hi]=data.w[key];
 Array.from(el('buttons').children).forEach((b,j)=>b.setAttribute('aria-pressed',i===j));
 el('stats').innerHTML=[['Eligible approvals',num(all),'Through '+labels[i]],['Delivered by cutoff',num(n),num(l)+' late'],['Pending outcomes',num(p),pct(p,all)+' of eligible'],['Observed late rate',rate.toFixed(2)+'%','95% CI '+lo.toFixed(2)+'–'+hi.toFixed(2)+'%']].map(a=>'<div class="stat"><span>'+a[0]+'</span><div>'+a[1]+'</div><small>'+a[2]+'</small></div>').join('');
 let lines='',samples='';
 data.c.forEach((s,j)=>{
 const [a,n,b,m,used,k,r,q]=s[key],x=pos(r),y=pos(q);
 lines+='<div class="line"><div>'+names[j]+'</div><div class="track"><b style="left:'+Math.min(x,y)+'%;width:'+Math.abs(x-y)+'%"></b><i class="old" style="left:'+x+'%"></i><i style="left:'+y+'%"></i></div><div>'+r.toFixed(3)+'</div><div><strong>'+q.toFixed(3)+'</strong></div></div>';
 samples+=row([names[j],num(a)+' / '+num(n),num(b)+' / '+num(m),num(used),k])
 });
 el('plot').innerHTML=lines;el('sizes').innerHTML=samples;
 const f=data.c[1][key],r=data.c[3][key];
 el('insight').textContent='The freight ratio falls from '+f[6].toFixed(2)+'× to '+f[7].toFixed(2)+'× after adjustment. Rio de Janeiro still has '+r[7].toFixed(2)+'× the late rate of São Paulo. Check which routes account for the gap before changing shipping policy.';
 el('periods').innerHTML=dates.map((d,j)=>{const [e,m,p,l]=data.w[d];return row([labels[j],num(e),num(p),pct(p,e),pct(l,m),pct(l,e)+' – '+pct(l+p,e)],j===i?'sel':'')}).join('');
}
el('monthly').innerHTML=Object.entries(data.m).slice(-6).map(([month,[e,m,p,l]])=>row([month,num(e),num(p),pct(p,e)+'<span class="bar"><b style="width:'+100*p/e+'%"></b></span>',pct(l,m)])).join('');
draw(1);
</script></body></html>"""


def build(folder=REPORTS):
    data=read_data(folder)
    output=folder/'olist_training_review.html'
    output.write_text(PAGE.replace('__DATA__',json.dumps(data).replace('<',r'\u003c')),encoding='utf-8')
    print('Saved',output)


if __name__=='__main__':
    build()
