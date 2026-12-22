'use strict';
const blue='#2574d5',orange='#d96b25',grey='#859ab1',turquoise='#00897f';
let points=[],drawings=[];
const valid=n=>typeof n==='number'&&Number.isFinite(n);
const money=n=>euro(n,Number(n)%1!==0?2:0);
const decimal=(v,d=3)=>valid(v)?v.toLocaleString('en-GB',{maximumFractionDigits:d}):'—';
const ell=(s,n=50)=>String(s||'').length>n?String(s).slice(0,n-1)+'…':String(s||'');
function svgText(x,y,txt,anchor='middle',etc=''){return `<text x="${x}" y="${y}" text-anchor="${anchor}" ${etc}>${esc(txt)}</text>`}
function line(x,y,x2,y2,c='#dce6ed',w=1,extra=''){return `<line x1="${x}" y1="${y}" x2="${x2}" y2="${y2}" stroke="${c}" stroke-width="${w}" ${extra}/>`}
const marker=(x,y,r,c)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="white" stroke-width="1.2"/>`;
function markPoint(title,show,svg){
 const i=points.push({title,show})-1;
 return `<g class="hit" tabindex="0" role="button" data-act="inspect" data-val="${i}" aria-label="${esc(title)}">${svg}</g>`;
}
function plot(name,legend,w,h,body,caption,controls='',min=620){
 const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="background:white;font:13px Inter,Arial,sans-serif;fill:#48627a;min-width:${min}px" aria-label="${esc(name)}" role="group"><title>${esc(name)}</title>${body}</svg>`;
 const key=`<div class="plotlegend">${legend.map(([c,t,k])=>`<span><i class="${k||''}" style="--c:${c}"></i>${esc(t)}</span>`).join('')}</div>`;
 const content=key+'<div class="plotframe">'+svg+'</div><p class="caption">'+esc(caption)+'</p>';
 const i=drawings.push({name,svg,content})-1;
 return `<section class="card analytic figure"><div class="gridtop"><h3>${esc(name)}</h3><div class="tools">${controls}${nbtn('saveplot','Download','Download chart as SVG',i)}${nbtn('zoomplot','Maximize2','Expand chart',i)}</div></div>${content}</section>`;
}
function clearTip(){$('#plotTip')?.remove()}
function pointTip(ev){
 const target=ev.target.closest?.('.hit');if(!target)return;
 clearTip();const p=points[+target.dataset.val];if(!p)return;
 const box=document.createElement('div');box.id='plotTip';box.textContent=p.title;
 (target.closest('dialog')||document.body).append(box);
 const b=target.getBoundingClientRect(),x=ev.clientX||b.x+b.width/2,y=ev.clientY||b.y;
 box.style.left=Math.max(8,Math.min(x+12,innerWidth-box.offsetWidth-12))+'px';
 box.style.top=Math.max(6,Math.min(y>box.offsetHeight+30?y-box.offsetHeight-12:y+15,innerHeight-box.offsetHeight-10))+'px';
}
document.addEventListener('pointerover',pointTip);
document.addEventListener('focusin',pointTip);
document.addEventListener('pointerout',clearTip);
document.addEventListener('focusout',clearTip);
document.addEventListener('scroll',clearTip,true);
document.addEventListener('keydown',ev=>{if(ev.target.closest('.hit')&&('Enter'===ev.key||ev.key===' ')){ev.preventDefault();ev.target.closest('.hit').dispatchEvent(new MouseEvent('click',{bubbles:true}))}});
const pointCommands={
 inspect:v=>{clearTip();points[v]?.show()},
 saveplot:v=>{const p=drawings[v];download(p.svg,p.name+'.svg','image/svg+xml')},
 zoomplot:v=>{const p=drawings[v];modal(p.name,`<div class="fullplot">${p.content}</div>`,true)}
};
const axisMoney=n=>'€'+(Math.abs(n)>=1e6?decimal(n/1e6,2)+'m':Math.abs(n)>=1000?decimal(n/1e3,2)+'k':decimal(n));
function ticks(lo,hi,n=5){
 const raw=(hi-lo||1)/n,m=10**Math.floor(Math.log10(raw)),step=[1,2,2.5,5,10].map(x=>x*m).find(x=>x>=raw)||raw;
 const arr=[];for(let i=Math.ceil(lo/step);i<=Math.floor(hi/step)&&arr.length<40;i++)arr.push(+(i*step).toPrecision(10));return arr;
}
function logComparison(op){
 if(!op.base)return '';
 const others=Object.values(econ.opinions).filter(x=>x.base&&x.id!==op.id).sort((a,b)=>a.base.icer-b.base.icer);
 if(!others.length)return '';
 const v=op.base.icer,prices=others.map(x=>x.base.icer),n=others.length;
 const median=(prices[Math.floor(n/2)]+prices[Math.floor((n-1)/2)])/2;
 const rank=Math.round(prices.filter(y=>y<v).length*100/n);
 const min=Math.log10(Math.min(1000,v,...prices))-.09,max=Math.log10(Math.max(3000000,v,...prices))+.09;
 const X=i=>45+(Math.log10(i)-min)/(max-min)*870;
 let parts=line(38,146,920,146);
 for(let k=Math.floor(min);k<=max;k++)for(let j of [1,3]){
  const val=j*10**k,x=X(val);
  if(x>33&&x<921)parts+=line(x,52,x,150,'#e8eff3')+svgText(x,169,axisMoney(val));
 }
 parts+=svgText(480,197,'Cost per QALY gained · logarithmic scale');
 const lanes=Array(7).fill(-100);
 for(const o of [...others,op]){
  const current=o===op,b=o.base,x=X(b.icer);
  const i=[3,2,4,1,5,0,6].find(i=>lanes[i]+10<x)??lanes.indexOf(Math.min(...lanes));
  lanes[i]=x;
  const y=current?39:66+i*11;
  const label=o.name+' · '+o.id+'\n'+money(b.icer)+'/QALY'+(b.comparator?'\nvs '+b.comparator:'')+' · p. '+b.page;
  const shape=current?line(x,y+9,x,146,blue,1,'stroke-dasharray="3 4"')+`<rect x="${x-7}" y="${y-7}" width="14" height="14" rx="1" transform="rotate(45 ${x} ${y})" fill="${blue}"/>`+svgText(Math.min(850,Math.max(110,x)),19,money(v),'middle','fill="'+blue+'" font-weight="650"'):marker(x,y,5.2,grey);
  parts+=markPoint(label,()=>openLine(o.name+' · '+o.id,econ.schema.icer.fields,linkRow(b,o.url),!current?btn('study','ChartNoAxesCombined','Open this opinion','primary',o.id):''),shape);
 }
 return plot('Base case across CEESP opinions',[[grey,'Other base cases ('+n+')'],[blue,op.id,'diamond']],960,211,parts,
  money(v)+' per QALY is higher than '+rank+'% of the other '+n+' estimates. Their median is '+money(median)+'. Each dot represents the first positive base-case QALY ratio in one opinion. Populations, comparators and price dates vary. Select a dot to see its source.');
}
function scenarios(op,g){
 const base=op.base?.icer||g.model_result?.find(x=>x.use==='Conclusion'&&x.icer_qaly>0)?.icer_qaly;
 const results=[],seen=new Set();
 function add(label,result,r){
  if(!(result>0))return;
  const key=label.toLowerCase().slice(0,60)+'_'+Math.round(result);
  if(!seen.has(key))results.push({label,result,r,delta:result-base});seen.add(key);
 }
 for(const r of g.scenario||[])if(r.result_unit==='€/QALY')add([r.variable,r.scenario].filter(Boolean).join(' · ')||'Scenario',r.result,r);
 for(const r of g.model_result||[])if(r.use==='HAS scenario')add('HAS reanalysis · '+(r.notes||r.analysis||''),r.icer_qaly,r);
 return {base,results:results.sort((a,b)=>Math.abs(b.delta)-Math.abs(a.delta))};
}
function scenarioPlot(op,g){
 const {base,results}=scenarios(op,g);
 if(!base||!results.length)return '';
 const rows=study.showAll?results:results.slice(0,15);
 const vals=[base,...rows.map(r=>r.result)],min=Math.min(...vals),max=Math.max(...vals),gap=(max-min||base)*.12;
 const X=v=>356+(v-min+gap)*540/(max-min+2*gap);
 const x=X(base),end=35+rows.length*31;
 let s='';
 for(const v of ticks(min-gap,max+gap,6))s+=line(X(v),27,X(v),end,'#e8eef4')+svgText(X(v),end+21,axisMoney(v));
 s+=svgText(x,16,'Base '+money(base),'middle','font-weight="650"')+svgText(633,end+46,'Cost per QALY gained');
 rows.forEach(({label,result,delta,r},i)=>{
  const xx=X(result),y=43+i*31,colour=delta<0?blue:orange,change=(delta>0?'+':'')+decimal(100*delta/base,Math.abs(delta/base)<.01?1:0)+'%';
  s+=markPoint(label+'\n'+money(result)+'/QALY ('+change+') · p. '+r.page,
    ()=>openLine('Sensitivity analysis',econ.schema[r.use?'model_result':'scenario'].fields,linkRow(r,op.url)),
    `<rect x="0" y="${y-14}" width="980" height="30" fill="transparent"/>`+svgText(342,y+5,ell(label,54),'end','font-size="12" textLength="'+Math.min(334,label.length*6.4)+'" lengthAdjust="spacingAndGlyphs"')+
    `<rect x="${Math.min(x,xx)}" y="${y-9}" width="${Math.max(1,Math.abs(xx-x))}" height="18" rx="3" fill="${colour}"/>`+svgText(xx+(delta<0?-6:6),y+5,change,delta<0?'end':'start','font-size="12.5" font-weight="600"'));
 });
 s+=line(x,25,x,end,'#455f77',1.5,'pointer-events="none"');
 return plot('How scenarios change the ICER',[[orange,'Higher cost per QALY','block'],[blue,'Lower cost per QALY','block']],980,end+60,s,
 'Changes are calculated from the base case of '+money(base)+' per QALY. Scenarios are ordered by absolute change. See Uncertainty for inputs and source pages.',results.length>15?btn('allscenarios','',study.showAll?'Top 15':'Show all '+results.length,'outline small'):'',790);
}
function calcPlane(g){
 const diff=(r,k)=>valid(r['delta_'+k])?r['delta_'+k]:valid(r[k+'_a'])&&valid(r[k+'_b'])?+(r[k+'_a']-r[k+'_b']).toFixed(8):null;
 return (g.model_result||[]).map(r=>({r,x:diff(r,'qaly'),y:diff(r,'cost')})).filter(p=>valid(p.x)&&valid(p.y));
}
function planePlot(op,g){
 const obs=calcPlane(g);if(!obs.length)return '';
 const bound=key=>{
  const values=obs.map(p=>p[key]),min=Math.min(...values,0),max=Math.max(...values,0),spread=(max-min||1);
  return [min-spread*.055,max+spread*.12];
 };
 const [xmin,xmax]=bound('x'),[ymin,ymax]=bound('y');
 const X=x=>106+(x-xmin)/(xmax-xmin)*815,Y=y=>271-(y-ymin)/(ymax-ymin)*251;
 let s='';
 for(const y of ticks(ymin,ymax))s+=line(106,Y(y),921,Y(y))+svgText(94,Y(y)+4,axisMoney(y),'end');
 for(const x of ticks(xmin,xmax,7))s+=line(X(x),20,X(x),271,'#e9eef3')+svgText(X(x),293,decimal(x,6));
 s+=line(106,Y(0),921,Y(0),grey,1.4)+line(X(0),20,X(0),271,grey,1.4)+svgText(518,323,'Incremental QALYs')+svgText(19,150,'Incremental cost','middle','transform="rotate(-90 19 150)"');
 const retained=obs.find(p=>p.r.use==='Conclusion'&&p.x!==0);
 const slope=retained&&(retained.r.icer_qaly??retained.y/retained.x);
 if(slope){
  const lo=Math.max(xmin,Math.min(ymin/slope,ymax/slope)),hi=Math.min(xmax,Math.max(ymin/slope,ymax/slope));
  s+=line(X(lo),Y(slope*lo),X(hi),Y(slope*hi),blue,1.5,'stroke-dasharray="5 5"');
 }
 const categories={'Conclusion':[blue,'Retained by CEESP'],'HAS scenario':[turquoise,'HAS reanalysis'],'Other':[grey,'Other analyses']};
 const legend=new Set();
 for(const {r,x,y} of [...obs].reverse()){
  const k=['Conclusion','HAS scenario'].includes(r.use)?r.use:'Other';legend.add(k);
  const title=[r.analysis||r.use,[r.treatment_a,r.comparator_b].join(' vs '),'Δ '+money(y)+' · Δ '+decimal(x,5)+' QALYs · p. '+r.page].join('\n');
  s+=markPoint(title,()=>openLine('Model result',econ.schema.model_result.fields,linkRow(r,op.url)),marker(X(x),Y(y),k==='Conclusion'?6.7:5.5,categories[k][0]));
 }
 return plot('Cost-effectiveness plane',Array.from(legend,k=>categories[k]),960,340,s,obs.length+(obs.length===1?' analysis. ':' analyses. ')+(slope?'The dotted line shows the first retained analysis at '+money(slope)+' per QALY. ':'')+'Reported increments take priority. Missing increments are calculated from arm A minus arm B. Check overlapping points in Results.');
}
