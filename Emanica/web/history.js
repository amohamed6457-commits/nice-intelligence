'use strict';
const hist={query:'Crizotinib',tab:'annual',mode:'bars',limited:false,role:'All',source:null,picks:new Set()};
const annualFields=[['decision','Resolution','date'],['price','Prices as of','date'],['id','Appraisal','id'],['medicine','Assessed medicine','text'],['arm','Role','enum'],['option','Regimen','text'],['item','Medicine or component','text'],['line_type','Line','enum'],['period','Period','enum'],['low','Low (€)','eur'],['high','High (€)','eur'],['group','Group','enum'],['population','Population','text'],['status','Status','enum'],...sourceFields,['note','Notes','text']];
const packFields=[...annualFields.slice(0,5),['product','Product','text'],['presentation','Presentation','text'],['before','Before rebates (€)','eur'],['rebate_130','Rebate §130 (€)','eur'],['rebate_130a','Rebate §130a (€)','eur'],['after','After rebates (€)','eur'],['basis','Price basis','text'],...sourceFields,['note','Notes','text']];
function drugTokens(s){return [...new Set(norm(s).split(/[\s+]+/).filter(w=>w.length>=4&&!/^\d+$/.test(w)&&!econ.stop.includes(w)))].sort()}
function costSource(a,r){
 const source=a.sources?.find(s=>s.resolution===r.resolution&&s.url)||a.sources?.find(s=>s.link_type==='Sample link'&&s.url)||a.sources?.find(s=>s.url);
 const matched=source&&(!r.resolution||!source.resolution||source.resolution===r.resolution);
 return {_url:matched?source.url:'',decision:r.resolution||a.decision_date,price:matched&&source.price_date||a.price_date};
}
function historyRows(db,query,restrict,role){
 const want=drugTokens(query),annual=[],packs=[];
 if(!want.length)return {annual,packs};
 for(const [id,a] of Object.entries(db)){
  if(restrict&&!restrict.has(id))continue;
  const common={id,medicine:a.medicine},matchRole=r=>role==='All'||r.arm===role;
  const enrich=r=>({...common,...r,...costSource(a,r),check:r.check||(a.hand?'Hand-coded':'Check source')});
  a.annual.forEach((r,i)=>{
   if(!matchRole(r))return;
   if(want.length===1? !['Treatment','Component'].includes(r.line_type)||!drugTokens(r.item||r.option).includes(want[0])
           : !['Treatment','Regimen total'].includes(r.line_type)||drugTokens(r.option||r.item).join('|')!==want.join('|'))return;
   const group=String(r.group||'All'),pops=a.populations;
   const pop=pops.find(p=>String(p.group||'All').toLowerCase()===group.toLowerCase())||(pops.length===1?pops[0]:null);
   annual.push({...enrich(r),group,option:r.option||r.item,_uid:id+'_'+i,population:pop?.population});
  });
  const seen=new Set();
  for(const r of a.packs){
   if(!matchRole(r)||!drugTokens(r.product).some(w=>want.includes(w)))continue;
   const sig=[norm(r.product),norm(r.presentation),r.before,r.after].join('|');
   if(seen.has(sig))continue;seen.add(sig);
   packs.push(enrich(r));
  }
 }
 const byDate=(x,y)=>(x.decision||'').localeCompare(y.decision||'')||x.id.localeCompare(y.id);
 return {annual:annual.sort(byDate),packs:packs.sort(byDate)};
}
function groupCosts(rows){
 const groups=new Map();
 for(const row of rows){
  const k=[row.decision,row.id,row.arm].join('|'),low=row.low??row.high,high=row.high??row.low;
  if(!valid(low)||!valid(high))continue;
  if(!groups.has(k))groups.set(k,{id:row.id,decision:row.decision,arm:row.arm,low,high,rows:[]});
  const group=groups.get(k);
  group.rows.push(row);group.low=Math.min(group.low,low,high);group.high=Math.max(group.high,high,low);
 }
 return [...groups.values()];
}
function costSpan(r){
 const low=r.low??r.high,high=r.high??r.low;
 return valid(low)?euro(low,2)+(high!==low?' – '+euro(high,2):''):'Unpriced';
}
function showCostPoint(rows){
 if(rows.length===1)return openLine('Annual cost · '+rows[0].id,annualFields,rows[0],relatedInputs(rows[0]));
 modal(rows[0].id+' · '+rows.length+' cost lines',rows.map(r=>`<article class="reviewcard"><div class="minirow">${pill(r.arm,r.arm==='Assessed'?'blue':'amber')}${refLink(r._url,r.page)}</div><h3>${esc(r.option)}</h3><p>${costSpan(r)} · ${esc(r.period)} · Group ${esc(r.group)}</p><p>${esc(r.population)}</p><small>Price date · ${fmtDate(r.price)}</small></article>`).join(''),true);
}
function historyPlot(rows){
 const bars=hist.mode==='bars',groups=groupCosts(rows);
 if(!groups.length)return info('No numeric annual cost was published for these lines. Check the status and source in the table.');
 const spacing=Math.max(68,834/groups.length),width=Math.round(116+groups.length*spacing);
 const peak=Math.max(1,...groups.map(g=>g.high))*1.09, height=240,base=268;
 const Y=y=>base-y/peak*height;
 let s=svgText(19,151,'Annual cost per patient','middle','transform="rotate(-90 19 151)"');
 for(const t of ticks(0,peak))s+=line(88,Y(t),width-20,Y(t))+svgText(80,Y(t)+4,axisMoney(t),'end');
 groups.forEach((g,i)=>{
  const x=90+spacing*(i+.5),w=Math.min(55,spacing*.63),c=g.arm==='Assessed'?blue:orange;
  const label=(g.decision?fmtDate(g.decision).replace(/^\d+ /,'')+' · ':'')+g.id;
  s+=svgText(x,290,label,'end',`transform="rotate(-40 ${x} 290)" font-size="12"`);
  const intro=label+' · '+g.arm;
  if(bars){
   const h=Y(g.low)-Y(g.high),diff=h>.002;
   let shape=`<rect x="${x-w/2}" y="${Y(g.high)}" rx="4" width="${w}" height="${Math.max(1,base-Y(g.high))}" fill="${c}" opacity="${diff?.24:1}"/>`;
   if(diff)shape+=`<rect x="${x-w/2}" y="${Y(g.high)}" rx="2" width="${w}" height="${Math.max(h,3)}" fill="${c}"/>`;
   s+=markPoint(intro+'\n'+costSpan(g)+' · '+g.rows.length+' line'+(g.rows.length===1?'':'s')+'\nPrices as of '+fmtDate(g.rows[0].price),()=>showCostPoint(g.rows),shape);
  }else g.rows.forEach((r,j)=>{
   const xp=x+((j+.5)/g.rows.length-.5)*Math.min(56,spacing*.8),bottom=Y(r.low??r.high),top=Y(r.high??r.low);
   s+=markPoint(intro+'\n'+costSpan(r)+' · '+r.period+'\n'+r.option+' · group '+r.group+' · p. '+r.page,()=>showCostPoint([r]),
     line(xp,bottom,xp,top,c,3)+marker(xp,bottom,5.5,c)+(bottom!==top?marker(xp,top,5.5,c):''));
  });
 });
 const mode=`<div class="modes">${[['dots','Dots and ranges'],['bars','Bars']].map(([id,label])=>`<button data-act="chartmode" data-val="${id}" aria-pressed="${hist.mode===id}">${label}</button>`).join('')}</div>`;
 return plot('Annual treatment costs',[[blue,'Assessed medicine',bars?'block':''],[orange,'Comparator',bars?'block':'']],width,391,s,
  (bars?'Each bar groups lines by resolution and role. A solid cap above a pale base shows the lowest to highest reported costs.':'Each dot or vertical range represents a single treatment cost line.')+' Amounts use the published price dates, with no inflation adjustment. Select a mark to review populations and periods.',mode,Math.max(680,width-140));
}
function selectHistory(q,keep=false){
 hist.query=q.trim();hist.tab='annual';hist.picks.clear();
 if(!keep){hist.role='All';hist.limited=false}
 if(view==='history')historyView(++viewVersion);else navigate('history');
}
function historyFor(id){
 const r=byId.get(id);
 if(!r)return;
 closeTray();selectHistory(r.inn||r.brand);
}
function relatedInputs(r){
 const a=hist.source?.[r.id];if(!a)return '';
 const words=drugTokens(r.item||r.option),filter=v=>v.arm===r.arm&&(!v.group||v.group==='All'||r.group==='All'||String(v.group)===r.group)&&(!r.resolution||!v.resolution||v.resolution===r.resolution);
 const related=(a.consumption||[]).filter(v=>filter(v)&&drugTokens(v.treatment).some(t=>words.includes(t)));
 return related.length?folded('Related consumption lines ('+related.length+')',related.map(v=>`<div class="entry">${esc([v.treatment,v.period,v.dose,v.frequency,v.qty_low!=null?decimal(v.qty_low)+(v.qty_high!==v.qty_low&&v.qty_high!=null?'–'+decimal(v.qty_high):'')+' '+(v.unit||''):''].filter(Boolean).join(' · '))} ${refLink(costSource(a,v)._url,v.page)}</div>`).join('')):'';
}
async function historyView(version){
 const container=$('#main');
 if(!hist.source){
  container.innerHTML='<div class="loading">Opening G-BA cost records…</div>';
  try{
   hist.source=await unpack('history');
   const names=new Set();
   for(const a of Object.values(hist.source))for(const r of a.annual){
    for(const name of [r.item,r.option])if(name&&name.length<95&&drugTokens(name).length)names.add(name);
   }
   hist.names=Array.from(names).sort((a,b)=>a.localeCompare(b));
  }catch{if(version===viewVersion)container.innerHTML=failure('compareload');return}
 }
 if(version!==viewVersion)return;
 resetPlots();
 const restrict=hist.limited?new Set((body==='HAS'?[]:search(all,query,filter,sort)).filter(r=>r.de).flatMap(r=>[r.id,...(r.ref.match(/D-\d+/g)||[])])):null;
 const {annual,packs}=historyRows(hist.source,hist.query,restrict,hist.role);hist.results={annual,packs};
 hist.picks=new Set(annual.filter(r=>hist.picks.has(r._uid)).map(r=>r._uid));
 const both=[...annual,...packs],n=new Set(both.map(r=>r.id+'__'+r.decision)).size,dates=both.map(r=>r.decision).filter(Boolean).sort();
 const first=dates[0]?.slice(0,4),last=dates.at(-1)?.slice(0,4);
 const years=[...new Set([first,last])].join('–')||'—';
 const tools=`<form id="historyform" class="card analytic lookup"><div class="searchline"><label>Medicine (INN) or regimen<input type="search" id="drugq" list="drugs" placeholder="e.g. Crizotinib" value="${esc(hist.query)}" required autocomplete="off"></label>
 <label>Medicine role<select id="historyrole">${['All','Assessed','Comparator'].map(v=>`<option value="${v}" ${v===hist.role?'selected':''}>${v==='All'?'Both roles':v}</option>`).join('')}</select></label>
 <button class="btn primary" type="submit">${ico('Search',17)} Search costs</button></div>
 <datalist id="drugs"></datalist><label class="scope"><input type="checkbox" id="onlyresults" ${hist.limited?'checked':''}> Only decisions in Explorer results <small>${esc(query||'All medicines')} · ${body==='All'?'All agencies':body}${countFilters()?' · '+countFilters()+' filters':''}</small></label>
 </form>`;
 if(!annual.length&&packs.length)hist.tab='packs';if(!packs.length&&annual.length)hist.tab='annual';
 const contents=both.length?`<div class="historytitle"><h2>${esc(hist.query)}</h2><span>${num(n)} resolution${n!==1?'s':''} · ${years} · ${num(annual.length)} annual cost lines · ${num(packs.length)} pack price${packs.length===1?'':'s'}</span></div>`+
 (annual.length?historyPlot(annual):'')+subnav([['annual','Annual costs',annual.length],['packs','Pack prices',packs.length]],hist.tab,'historytab')+
 (hist.tab==='annual'?grid('Annual costs by patient group',annual,annualFields,'Select lines to export model inputs. Expand a row to inspect its source wording and any related consumption lines.',true)||info('No annual costs match these filters.'):
 grid('Pack prices and statutory rebates',packs,packFields,'Prices reflect the stated pack and price basis. Missing rebates are left blank.')||info('No pack prices match these filters.')):
 empty('SearchX','No matching cost lines','Check the INN or enter all active ingredients of a regimen. The detailed data covers '+econ.de.length+' G-BA appraisals.'+(hist.limited?' Your Explorer results are limiting this search.':''),'resetcost',hist.limited?'Search all decisions':'Try crizotinib');
 container.innerHTML=`<div class="analytic-page">${pageHead('Compare published G-BA costs by resolution, price date and patient group.',btn('inputs','FileSpreadsheet','Export inputs','outline'))}${tools}${contents}</div>`;
 const suggest=()=>{
  const q=norm($('#drugq').value);
  $('#drugs').innerHTML=hist.names.filter(s=>norm(s).includes(q)).slice(0,60).map(s=>`<option value="${esc(s)}"></option>`).join('');
 };
 $('#drugq').oninput=suggest;suggest();refreshInputCount();
}
function refreshInputCount(){
 const button=$('[data-act="inputs"]');if(!button)return;
 const n=hist.picks.size||(hist.results?.[hist.tab].length||0);
 button.disabled=!n;
 const label=(hist.picks.size?'Export selected':'Export inputs')+' ('+num(n)+')';
 button.innerHTML=ico('FileSpreadsheet',17)+label;button.setAttribute('aria-label',label);
}
function downloadInputs(){
 const selected=hist.picks.size,pack=!selected&&hist.tab==='packs',rs=selected?hist.results.annual.filter(r=>hist.picks.has(r._uid)):hist.results[hist.tab];
 const fs=(pack?packFields:annualFields).filter(f=>f[2]!=='file');
 if(!rs.length)return;
 const data=[[...fs.map(x=>x[1]),'Page','Source','As printed'],...rs.map(r=>[...fs.map(f=>r[f[0]]??''),r.page,withPage(r._url,r.page),r.quote])];
 xlsx(data,'G-BA_'+hist.query.replace(/[^\w-]+/g,'_')+(pack?'_packs':'_annual'));
}
const historyCommands={
 historyFor,chartmode:v=>{hist.mode=v;historyView(++viewVersion)},
 historytab:v=>{hist.tab=v;hist.picks.clear();historyView(++viewVersion)},
 resetcost:()=>selectHistory(hist.limited?hist.query:'Crizotinib'),inputs:downloadInputs
};
document.addEventListener('submit',ev=>{if(ev.target.id==='historyform'){ev.preventDefault();selectHistory($('#drugq').value,true)}});
document.addEventListener('change',ev=>{
 const e=ev.target;
 if(e.id==='onlyresults'||e.id==='historyrole'){
  hist.limited=$('#onlyresults').checked;hist.role=$('#historyrole').value;selectHistory($('#drugq').value||hist.query,true);
 }
 if(e.dataset.inputpick){hist.picks[e.checked?'add':'delete'](e.dataset.inputpick);refreshInputCount()}
});
