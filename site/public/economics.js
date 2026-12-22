'use strict';
const econ={opinions:{},de:[],schema:{},stop:[]};
const study={id:'CT-21546',tab:'figures',cache:new Map()};
let grids=[];
function resetPlots(){grids=[];points=[];drawings=[];clearTip()}
async function loadEconomics(){
 Object.assign(econ,await unpack('economics'));
 for(const op of Object.values(econ.opinions)){
  const b=op.base;
  if(b)ceesp[op.id]=[b.icer,b.page,op.date,b.comparator||'Comparator unspecified',null,null,op.url];
 }
}
function econJump(r){
 if(r.de)return btn('historyFor','History','View cost history','outline studyjump',r.id);
 return econ.opinions[r.id]?btn('study','ChartNoAxesCombined','Open CEESP analysis','outline studyjump',r.id):'';
}
function econCoverage(){
 const ops=Object.values(econ.opinions);
 return `<p>Detailed economic tables from ${fmtDate(econ.dates?.['HAS platform']||econ.dates?.['G-BA platform'])} include ${ops.length} HAS opinions (${ops.filter(o=>o.base).length} with a positive base-case cost per QALY) and ${num(econ.de.length)} G-BA appraisals. Cost history searches these detailed files. The Explorer also includes additional cost extracts.</p>
 <p>Hand-coded records take priority over platform extractions. A page match checks figures and wording only. Check the treatment, subgroup and interpretation in the source.</p>`;
}
function withPage(url,p){const pg=String(p||'').match(/\d+/)?.[0];return pg&&url?url.split('#')[0]+'#page='+pg:url||''}
function refLink(url,page,table=''){return link(withPage(url,page),[page?'p. '+page:'Source',table].filter(Boolean).join(' · '),'pagelink','FileText')}
const metric=(label,value,detail='')=>`<div class="metric"><small>${esc(label)}</small><strong>${esc(value)}</strong>${detail?'<small>'+esc(detail)+'</small>':''}</div>`;
const pill=(txt,style='grey')=>`<span class="tag ${style}">${esc(txt)}</span>`;
const cmissing=v=>v==null||v==='';
function checkPill(check){
 const good=/^(Hand-coded|Verified|Coded by hand)/.test(check||'');
 const bad=/^(Not found|Wording found)/.test(check||'');
 return `<span class="quality ${good?'ok':bad?'bad':'partial'}" title="${esc(check||'Check source')}">${esc(good?(check.startsWith('Verified')?'Matched':'Hand-coded'):bad?'Review':'Partial')}</span>`;
}
function formatDatum([k,,kind],v){
 if(cmissing(v))return '—';
 if(kind==='eur')return euro(v,Number(v)%1!==0?2:0,6);
 if(['probability','price_change'].includes(k)&&valid(v))return decimal(Math.abs(v)<=1?v*100:v,2)+'%';
 if(kind==='date')return fmtDate(v);
 return valid(v)?decimal(v,5):String(v);
}
function dataCell(f,r){
 const [k,,t]=f;
 if(t==='file')return refLink(r._url,r.page,r.table);
 if(t==='check')return checkPill(r.check);
 if(t==='id'&&byId.has(r[k]))return `<button class="textlink" data-act="openrecord" data-val="${esc(r[k])}">${esc(r[k])}</button>`;
 if(k==='arm')return pill(r.arm||'—',r.arm==='Assessed'?'blue':'amber');
 const value=formatDatum(f,r[k]);
 if(t==='text'&&value.length>130)return excerpt(value,120);
 return esc(value);
}
const sourceFields=[['check','Check','check'],['_url','Source','file']];
const gridFields=(fields,rs)=>fields.filter(([k,,t])=>t==='file'||t==='check'||rs.some(r=>!cmissing(r[k])));
function grid(title,rows,fields,caption='',pick=false){
 if(!rows.length)return '';
 const gid=grids.push({title,rows,fields:gridFields(fields,rows),q:'',sort:'',asc:true,pick})-1;
 return `<section class="card analytic gridbox" data-grid="${gid}"><div class="gridtop"><div><h3>${esc(title)} <span class="counter" id="count${gid}">${num(rows.length)}</span></h3>${caption?'<p>'+esc(caption)+'</p>':''}</div>
 <div class="tools">${rows.length>5?`<label class="gridsearch">${ico('Search',15)}<input type="search" placeholder="Find in table" aria-label="Filter ${esc(title)}" data-gridsearch="${gid}"></label>`:''}${btn('gridcsv','Download','CSV','outline small',gid)}</div></div>
 <div class="gridscroll" tabindex="0" aria-label="${esc(title)}"><table class="econtable">${gridMarkup(gid)}</table></div></section>`;
}
function getGridRows(g){
 const q=norm(g.q);
 const rs=g.rows.map((r,i)=>[r,i]).filter(([r])=>!q||norm(Object.values(r).join(' ')).includes(q));
 if(g.sort)rs.sort(([a],[b])=>{
   let x=a[g.sort],y=b[g.sort];if(cmissing(x)||cmissing(y))return +cmissing(x)- +cmissing(y);
   return (g.asc?1:-1)*(valid(x)&&valid(y)?x-y:String(x).localeCompare(String(y),'en',{numeric:true}));
 });
 return rs;
}
function gridMarkup(gid){
 const g=grids[gid],rs=getGridRows(g),numtype=t=>['eur','number'].includes(t)?'right':t;
 return `<thead><tr>${g.pick?'<th>Inputs</th>':''}<th>Details</th>${g.fields.map(([k,n,t])=>`<th scope="col" class="${numtype(t)}" ${g.sort===k?'aria-sort="'+(g.asc?'ascending':'descending')+'"':''}><button data-act="gridsort" data-val="${gid},${esc(k)}">${esc(n)}${g.sort===k?(g.asc?' ↑':' ↓'):''}</button></th>`).join('')}</tr></thead>
 <tbody>${rs.map(([r,i])=>`<tr>${g.pick?`<td><input type="checkbox" aria-label="Select model input ${i+1}" data-inputpick="${esc(r._uid)}" ${hist.picks.has(r._uid)?'checked':''}></td>`:''}<td>${nbtn('gridrow','Maximize2','View line '+(i+1),gid+','+i)}</td>${g.fields.map(f=>`<td class="${numtype(f[2])}">${dataCell(f,r)}</td>`).join('')}</tr>`).join('')||`<tr><td colspan="${g.fields.length+2}">No matching rows</td></tr>`}</tbody>`;
}
function refreshGrid(gid){
 const g=grids[gid],el=$('[data-grid="'+gid+'"]');
 $('table',el).innerHTML=gridMarkup(gid);
 $('#count'+gid).textContent=num(getGridRows(g).length)+(g.q?' / '+num(g.rows.length):'');
}
function openLine(title,fields,r,extra=''){
 const data=fields.filter(([k,,t])=>!['file','check'].includes(t)&&k!=='quote'&&!cmissing(r[k]));
 modal(title,`<div class="lineinfo">${checkPill(r.check)}<small>${esc(r.check)}</small>${refLink(r._url,r.page,r.table)}</div>
 <dl class="lineitems">${data.map(f=>`<div><dt>${esc(f[1])}</dt><dd>${esc(formatDatum(f,r[f[0]]))}</dd></div>`).join('')}</dl>
 ${r.quote?`<div class="fieldtitle">Wording recorded with the figure</div><blockquote class="equote">${esc(r.quote)}</blockquote>`:''}${extra}`,true);
}
function gridDownload(gid){
 const g=grids[gid],context=view==='history'?hist.query:study.id;
 const fs=g.fields.filter(([k])=>k!=='_url');
 const rs=getGridRows(g);
 if(!rs.length)return toast('No matching lines to export');
 csv([['Selection',...fs.map(f=>f[1]),'PDF page','Table','Source','Source wording'],...rs.map(([r])=>[context,...fs.map(f=>r[f[0]]??''),r.page,r.table,withPage(r._url,r.page),r.quote])],'Emanica_'+context+'_'+g.title.replace(/[^\w]+/g,'_'));
}
document.addEventListener('input',ev=>{
 const e=ev.target;
 if(e.dataset.gridsearch!=null){let i=e.dataset.gridsearch;grids[i].q=e.value;refreshGrid(i)}
});
function subnav(tabs,active,act){
 return `<div class="analyticsTabs" aria-label="Sections">${tabs.map(([id,name,n])=>`<button aria-pressed="${active===id}" data-act="${act}" data-val="${id}">${esc(name)}${n!=null?'<span>'+num(n)+'</span>':''}</button>`).join('')}</div>`;
}
function linkRow(r,url){return {...r,_url:url}}
const econTabs=[
 ['results','Results',['model_result','cost_by_arm']],
 ['prices','Prices and costs',['pack_price','annual_cost','treatment_input','dispensing_fee','care_cost']],
 ['uncertainty','Uncertainty',['scenario','probability','cost_range']],
 ['budget','Budget impact',['budget_impact']],
 ['concerns','CEESP concerns',['pricing_review']]
];
const econHints={
 model_result:'Conclusion marks the retained analysis. Supporting rows may concern other comparators or subgroups. LY means life-years.',
 cost_by_arm:'Modelled costs per patient. Differences are shown only where the opinion reports them.',
 pack_price:'HT excludes tax and TTC includes tax. Bundled means included in the hospital tariff. Masked means the published price was obscured.',
 scenario:'A price change of −50% represents half the claimed price. Each result keeps its original unit.',
 cost_range:'Sensitivity bounds for the model inputs and the corresponding ICERs.'
};
function partsGrid(k,g,op){
 const rs=g[k];if(!rs?.length)return '';
 const def=econ.schema[k],rows=rs.map(x=>linkRow(x,op.url));
 const fields=[...sourceFields,...def.fields];
 if(k==='pricing_review'){
  return `<section class="card analytic"><div class="gridtop"><h3>${esc(def.name)}</h3>${btn('reviewcsv','Download','CSV','outline small')}</div>
  <p class="caption">Source labels distinguish committee observations from price context and extraction checks. Findings and implications are summaries.</p>
  ${rows.map((r,i)=>`<article class="reviewcard"><div class="minirow">${pill(r.source_type||'Review',r.source_type==='CEESP'?'blue':'grey')}${checkPill(r.check)}${refLink(op.url,r.page,r.table)}</div>
  <h3>${esc(r.issue||'Review point '+(i+1))}</h3><p>${esc(r.finding)}</p>${r.implication?'<p><b>Implication</b> · '+esc(r.implication)+'</p>':''}
  ${r.quote?folded('Recorded wording',`<blockquote class="equote">${esc(r.quote)}</blockquote>`):''}</article>`).join('')}</section>`;
 }
 return grid(def.name,rows,fields,econHints[k]||'');
}
function opHeader(op,g){
 const head=g.opinion?.[0]||{},b=op.base,r=byId.get(op.id);
 const horizon=head.time_horizon?head.time_horizon+(/^[0-9.,]+$/.test(head.time_horizon)?' years':''):'';
 const model=[/semi.markov/i.test(head.notes)?'Semi-Markov':head.model_type,horizon].filter(x=>x&&x!=='Not stated');
 const additional=(g.icer||[]).filter(x=>JSON.stringify(x)!==JSON.stringify(b));
 return `<section class="card analytic topStudy"><div class="titles"><div>
 <div class="micro">${flag('HAS')} HAS · CEESP <i></i> ${esc(op.id)} <i></i> ${fmtDate(op.date)}</div>
 <h2>${esc(r?.brand||op.name)} <span>${esc(r?.inn&&r.inn!==r.brand?innLabel(r.inn):'')}</span></h2>
 <p>${excerpt(b?.population||r?.summary||op.name,240)}</p></div>
 <div class="metric heroMetric">${b?`<small>Base-case ICER</small><strong>${money(b.icer)} <span>/ QALY</span></strong>${refLink(op.url,b.page,b.table)}`:'<small>Base case</small><b>No confirmed €/QALY</b>'}</div></div>
 <div class="facetgrid">
 ${metric('Comparator',b?.comparator||g.icer?.[0]?.comparator||'See opinion')}
 ${metric('Model',model.join(' · ')||'Not stated',[head.discount_rate!=null?head.discount_rate+'% discount':'',head.perspective&&head.perspective!=='Other'?head.perspective:''].filter(Boolean).join(' · '))}
 ${metric('Highest reservation',head.reservation_level||'Not stated',head.icer_interpretable?'ICER interpretable · '+head.icer_interpretable:'')}
 ${metric('Pricing',head.price_used||'Not stated',op.hand?'Hand-coded opinion':'Platform extraction')}
 </div>
 <div class="studybottom"><div>${head.notes?`<p>${excerpt(head.notes,220)}</p>`:''}
 ${b?`<button class="textlink" data-act="readbase">${ico('BookText',16)} Base-case evidence</button>`:''}
 ${additional.length?`<button class="textlink" data-act="morebases">View all ICERs (${g.icer.length})</button>`:''}
 </div><div class="tools">${r?btn('openrecord','FileSearch','Appraisal summary','outline small',op.id):''}${link(op.url,'CEESP opinion','btn outline small')}</div></div>
 </section>`;
}
function studyPicker(){
 const choices=Object.values(econ.opinions).sort((a,b)=>a.name.localeCompare(b.name));
 modal('Choose a CEESP opinion',`<div class="searchbar picksearch">${ico('Search',19)}<input type="search" id="opq" placeholder="Medicine, indication or appraisal ID" aria-label="Find opinion" autofocus></div><div id="oplist"></div>`,true);
 const draw=()=>{
  const q=norm($('#opq').value);
  const filtered=choices.filter(o=>{const r=byId.get(o.id);return !q||norm([o.name,o.id,o.base?.population,o.base?.comparator].join(' ')).includes(q)||(r&&matchScore(r,q,qParts(q)))});
  $('#oplist').innerHTML=filtered.map(o=>`<button class="pickrow" data-act="study" data-val="${esc(o.id)}"><span><b>${esc(o.id)}</b><small>${fmtDate(o.date)}</small></span><span><b>${esc(o.name)}</b><small>${esc(ell(o.base?.population||byId.get(o.id)?.summary,95))}</small><small>${o.base?money(o.base.icer)+'/QALY':'See economic evidence'}</small></span>${ico('FileSearch',17)}</button>`).join('')||'<p>No matching structured opinion. Search the Explorer for other appraisals.</p>';
 };
 draw();$('#opq').oninput=draw;$('#opq').focus();
}
async function loadStudy(op){
 if(!study.cache.has(op.part))study.cache.set(op.part,unpack(op.part).catch(e=>{study.cache.delete(op.part);throw e}));
 return (await study.cache.get(op.part))[op.id];
}
function showStudy(id){
 $('#modal').close();
 if(!econ.opinions[id])return toast('This appraisal has no structured economic opinion.');
 Object.assign(study,{id,tab:'figures',showAll:false});navigate('ceesp');
}
async function studyView(version){
 const container=$('#main'),ops=Object.values(econ.opinions),op=econ.opinions[study.id]||ops[0];
 if(!op){container.innerHTML=empty('FileSearch','No structured opinions','Place the HAS economics files next to the workbook and rebuild the local index.','explorer','Back to Explorer');return}
 study.id=op.id;
 if(!study.cache.has(op.part))container.innerHTML='<div class="loading">Opening economic opinion…</div>';
 let g;try{g=await loadStudy(op)}catch{if(version===viewVersion)container.innerHTML=failure('compareload');return}
 if(viewVersion!==version)return;
 resetPlots();study.active=g;
 const plots=[logComparison(op),scenarioPlot(op,g),planePlot(op,g)].filter(Boolean);
 const tabs=[['figures','Figures',plots.length],...econTabs.map(([k,t,ts])=>[k,t,ts.reduce((s,n)=>s+(g[n]?.length||0),0)])].filter(t=>t[2]);
 if(!tabs.some(t=>t[0]===study.tab))study.tab=tabs[0]?.[0]||'';
 const selected=econTabs.find(a=>a[0]===study.tab);
 const inner=study.tab==='figures'?plots.join(''):selected?selected[2].map(t=>partsGrid(t,g,op)).join(''):info('No additional confirmed rows are available. See the published opinion.');
 let review='';
 if(g.review?.length){
  review=`<section class="card reviewfold">${folded(g.review.length+' unconfirmed lines · excluded from analysis',g.review.map(r=>`<div class="reviewcard">${pill(r.check,'amber')} ${refLink(op.url,r.page,r.table)}<h3>${esc(econ.schema[r.kind].name)}</h3><p>${esc(econ.schema[r.kind].fields.filter(f=>!cmissing(r[f[0]])).map(f=>f[1]+' · '+formatDatum(f,r[f[0]])).join(' / '))}</p></div>`).join(''))}</section>`;
 }
 container.innerHTML=`<div class="analytic-page">${pageHead('Review cost-effectiveness, model inputs and uncertainty across '+ops.length+' HAS economic opinions.',btn('opinions','Search','Change opinion','primary'))}
  ${opHeader(op,g)}${subnav(tabs,study.tab,'studytab')}<div class="analyticsStack">${inner}${review}</div>
  <div class="analyticnote">${ico('Info',17)}<span>${op.hand?'Hand-coded from the published opinion.':'Matched means the platform located the figures and wording. Partial means wording or scan verification is incomplete.'} A dash represents an unavailable value. Select a mark or expand a row for its source.</span></div></div>`;
 const active=$('.analyticsTabs [aria-pressed=true]');
 if(active)active.parentNode.scrollLeft=Math.max(0,active.offsetLeft-active.parentNode.offsetLeft-14);
}
function showBases(){
 const op=econ.opinions[study.id],rs=study.active.icer;
 modal('Base-case ICERs',rs.map(r=>`<article class="reviewcard">${refLink(op.url,r.page,r.table)}
 <h3>${money(r.icer)} / ${esc(r.outcome_unit||'QALY')}</h3><p>${esc(r.population)}</p><p>vs ${esc(r.comparator)}</p>
 ${r.range_lower!=null||r.range_upper!=null?`<p>Range · ${money(r.range_lower)} – ${money(r.range_upper)}</p>`:''}<p>${esc(r.notes)}</p>
 ${r.quote?`<blockquote class="equote">${esc(r.quote)}</blockquote>`:''}</article>`).join(''),true);
}
const economicsCommands={
 ...pointCommands,
 study:showStudy,opinions:studyPicker,studytab:v=>{study.tab=v;studyView(++viewVersion)},
 readbase:()=>{const op=econ.opinions[study.id];openLine('Base-case ICER',econ.schema.icer.fields,linkRow(op.base,op.url))},
 morebases:showBases,
 allscenarios:()=>{study.showAll=!study.showAll;studyView(++viewVersion)},
 reviewcsv:()=>{
  const op=econ.opinions[study.id];
  csv([['Appraisal','Issue','Type','Finding','Implication','Check','Source wording','Page'],...study.active.pricing_review.map(r=>[op.id,r.issue,r.source_type,r.finding,r.implication,r.check,r.quote,withPage(op.url,r.page)])],op.id+'_concerns');
 },
 gridrow:v=>{const [gid,i]=v.split(','),g=grids[gid],r=g.rows[i];openLine(g.title,g.fields,r,r._uid?relatedInputs(r):'')},
 gridsort:v=>{const [gid,k]=v.split(','),g=grids[gid];g.asc=g.sort===k?!g.asc:true;g.sort=k;refreshGrid(gid)},
 gridcsv:gridDownload
};
