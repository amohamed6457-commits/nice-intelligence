'use strict';
// Full pages and the preview use the same arm, source, status and subgroup logic.
const appraisal=(()=>{
 let prev,current,focusEconomics=false;
 const here=()=>location.pathname+location.search;
 function open(id,model,focus=false,direct=false){
  if(!byId.has(id))return;
  if(!direct){
   prev={view,page,section,selected,scroll:window.scrollY,url:location.href};
   window.history.pushState(null,'','#appraisal/'+encodeURIComponent(id));
  }else prev=null;
  current={r:byId.get(id),state:Number.isInteger(model)?{model}:{}};
  view='record';selected=id;focusEconomics=focus;main();window.scrollTo(0,0);
 }
 function back(popped=false){
  const target=prev;prev=null;
  if(!target){
   window.history.replaceState(null,'',here());doSearch(byId.get(selected)?.ref||query,true);return;
  }
  if(!popped)window.history.replaceState(null,'',target.url);
  view=target.view;page=target.page;section=target.section;selected=target.selected;
  main(false,target.scroll);
 }
 const rowRef=l=>l?[facts.srcLink(l.src,true),facts.srcLink(l.second)].filter((x,i,a)=>x&&a.indexOf(x)===i).join(' '):'';
 const shown=i=>i?esc(facts.format(i)):'—';
 const dash='<span class="ap-na">—</span>';
 const cell=(v,extra='')=>'<td'+extra+'>'+(v||dash)+'</td>';
 const joint=(name,value,source)=>'<tr><th scope="row">'+name+'</th>'+cell(value,' colspan="3" class="ap-joint"')+cell(source)+'</tr>';
 const getGroup=(model,name)=>model.groups.find(g=>g.name===name);
 function pairTable({r,d,model,o,s,data}){
  const de=r.de,main=getGroup(model,de?'Drug costs and difference':'Model results and ICER');
  const lines=main?.lines||[],info=getGroup(model,'Conclusion and time horizon')?.lines||[];
  const arm=k=>lines.find(l=>l.title?.startsWith(k)),a=arm('Assessed'),b=arm('Comparator'),diff=arm('Difference');
  const A=de?a?.title.replace(/^Assessed · /,''):main?.intro?.[0]?.body;
  const B=de?b?.title.replace(/^Comparator · /,''):main?.intro?.[1]?.body;
  const titles=[A||innLabel(r.inn)||r.brand,B||o.comparatorText||comparator(r,d)||'Not indexed'];
  const span=(a,b)=>a===b?a:[a,b].join(' – ');
  const cost=x=>x?span(...x.items.map(shown)):'';
  const prices=[a,b].map(l=>rowRef(l)).filter((v,i,ar)=>ar.indexOf(v)===i).join(' ');
  const icer=lines.find(l=>l.title==='Printed ICER'),time=info[1];
  const ratio=icer?.items.filter(x=>valid(x.value)).map(x=>shown(x)+(x.unit==='€/LY'?' / LY':' / QALY')).join(' &nbsp; · &nbsp; ');
  const compare=(label,k,unit)=>{
   const line=lines.find(l=>l.title===k),[aa,bb,delta]=line?.items||[];
   return `<tr><th scope="row">${label}</th>${cell(shown(aa))}${cell(shown(bb))}${cell(delta?shown(delta)+' '+unit+'<small>'+esc(delta.label.replace(' Δ',''))+'</small>':'',' class="ap-delta"')}${cell(rowRef(line))}</tr>`;
  };
  const period=time?.items[0];
  const conflict=lines.filter(l=>['QALYs','Life years'].includes(l.title)&&l.items.length>2&&l.items.slice(0,3).every(i=>valid(i.value))&&Math.abs(l.items[0].value-l.items[1].value-l.items[2].value)>.015);
  const invalid=lines[1]?.title==='QALYs'&&lines[2]?.title==='Life years'&&[0,1].some(i=>valid(lines[1].items[i].value)&&valid(lines[2].items[i].value)&&lines[1].items[i].value>lines[2].items[i].value);
  const scope=main?.suffix||model.scope;
  const choose=model.groups.flatMap(g=>g.pickers||[]).map(p=>facts.selector(p).replace('data-factpick','data-appick')).join('');
  const population=getGroup(model,'Benefit and population');
  const pop=population?.lines.filter(l=>['Population','Decision comparator','Added benefit'].includes(l.title)).map(l=>`<p><b>${esc(l.title)}</b> ${excerpt(l.items[0].value,260)} ${rowRef(l)}</p>`).join('');
  const drugCost=de?`<tr><th scope="row">Drug costs <small>${esc(main?.suffix||'Per patient')}</small></th>${cell(cost(a))}${cell(cost(b))}${cell(diff?diff.items.map(i=>shown(i)+(i.label?'<small>'+esc(i.label)+'</small>':'')).join(' '):'',' class="ap-delta"')}${cell(prices)}</tr>`:compare('Total cost','Total cost','');
  const ratioRow=joint('ICER',ratio||'Not indexed for this comparison',rowRef(icer));
  const horizon=joint('Model time horizon',period&&!cmissing(period.value)?shown(period)+(period.unit?' years':''):'Not indexed',rowRef(time));
  return `<div class="ap-head"><h2>${ico('GitCompareArrows',21)}Treatment comparison</h2>${model.full?econJump(r):''}</div>
   <div class="ap-context">${esc([model.badge,model.full&&fmtDate(model.date),model.origin,scope].filter(Boolean).join(' · '))} ${link(model.url,model.sourceName,'textlink','FileText')}</div>
   ${precedents.excludedReason(data)?'<p class="pc-exclusion"><b>Excluded from economic patterns.</b> '+esc(precedents.excludedReason(data))+'</p>':''}
   ${choose?'<div class="ap-pickers">'+choose+'</div>':''}${pop?'<div class="ap-pop">'+pop+'</div>':''}
   ${model.notice?'<p class="pc-note">'+esc(model.notice)+'</p>':''}
   ${info[0]?`<div class="ap-retained">CEESP · ${info[0].items[0].value==='Yes'?'Numerical ICER retained':info[0].items[0].value==='No'?'No retained numerical ICER':esc(info[0].items[0].value)} ${rowRef(info[0])} ${esc(info[0].note)}</div>`:''}
   <div class="ap-scroll" tabindex="0" aria-label="Treatment arms"><table class="ap-table"><thead><tr><th>Measure</th><th>Assessed drug<b>${excerpt(titles[0],105)}</b></th><th>Comparator<b>${excerpt(titles[1],105)}</b></th><th>Difference<b>Assessed − comparator</b></th><th>Source</th></tr></thead>
   <tbody>${de?drugCost:''}${ratioRow}${compare('QALYs','QALYs','QALY')}${compare('Life years','Life years','LY')}${horizon}${de?'':drugCost}</tbody></table></div>
   <p class="pc-note">${de?'Differences use the corresponding low and high regimen costs in the selected period. Cost periods do not establish a model time horizon.':'The ICER applies to the pair. Incremental QALYs and life years use reported differences where available. Calculated differences use the displayed arm totals.'} A dash means no figure is indexed.</p>
   ${conflict.length?'<p class="pc-exclusion">The reported increment differs from the displayed arm subtraction for '+conflict.map(l=>l.title).join(', ')+'. Check the source before using it.</p>':''}
   ${invalid?'<p class="pc-exclusion">The extracted QALYs exceed life years. Check the column order in the source. These arm differences are excluded from the patterns.</p>':''}
   ${icer?.note?'<p class="pc-note">'+esc(icer.note)+'</p>':''}
   ${diff?.note?'<p class="pc-note">'+esc(diff.note)+'</p>':''}
   ${s?.ceesp?'<details class="pc-more pc-economic" '+(precedents.excludedReason(data)?'open':'')+'><summary>What CEESP said about the economics</summary>'+quoted(s.ceesp)+'</details>':''}
   ${time?'<p class="pc-note">'+esc([time.note,valid(time.items[1].value)?'Discount rate '+shown(time.items[1]):''].filter(Boolean).join(' · '))+'</p>':''}
   ${info[2]?'<p class="pc-note">'+esc(info[2].items[0].value)+' '+rowRef(info[2])+'</p>':''}`;
 }
 function priceBlocks({r,model}){
  const order=['Pack and vial prices','Pack prices and rebates','Pack prices, rebates and use','Pack prices','Consumption and pack size','Dispensing fees','Methodological concerns','Treatment and care inputs','Drug components','Extracted treatment costs'];
  const groups=model.groups.filter(g=>!['Model results and ICER','Conclusion and time horizon','Drug costs and difference','Clinical decision'].includes(g.name));
  const rank=g=>order.includes(g.name)?order.indexOf(g.name):99;
  groups.sort((a,b)=>rank(a)-rank(b));
  const names={'Methodological concerns':'CEESP concerns and pricing checks','Treatment and care inputs':'Acquisition, administration and care costs'};
  const hasReview=groups.some(g=>g.name==='Methodological concerns');
  return `<div class="ap-head"><h2>${ico('PillBottle',21)}Prices and costs</h2>${btn('apexport','FileSpreadsheet','Export economics','outline small')}</div>
   ${!r.de&&!hasReview?'<p class="pc-note">No separate CEESP concern entries indexed. Check the economic opinion for reservations.</p>':''}
   <div class="ap-blocks">${groups.map((g,i)=>facts.blockHtml({...g,closed:i!==0||!g.lines.length,name:names[g.name]||g.name},i)).join('')}</div>`;
 }
 function clinicalUrl(r,d){
  if(r.de)return d.passages?.find(x=>x[3])?.[3]||'';
  const docs=(d.docs||[]).filter(x=>x[0]==='Committee opinion / associated paper'&&/\.pdf(?:$|#)/i.test(x[2]));
  const identified=docs.filter(x=>key(x[1]).includes(key(r.id))&&/avis/i.test(x[1]));
  return identified.length===1?identified[0][2]:docs.length===1?docs[0][2]:'';
 }
 function hasTable(r,d,ev){
  const u=clinicalUrl(r,d);
  const groups=new Map();
  for(const x of ev){
   const id=[x.study,x.section,x.page,x.page_end].join('|');
   if(!groups.has(id))groups.set(id,[]);groups.get(id).push(x);
  }
  return Array.from(groups.values(),(group,i)=>{
   const x=group[0],pp=x.page?''+x.page+(x.page_end&&x.page_end!==x.page?'–'+x.page_end:''):'';
   const ref=u?link(withPage(u,x.page),pp?'Section pp. '+pp:'Source document','pagelink','FileText'):link(r.url,'HAS record');
   return `<details class="ap-study" ${i===0?'open':''}><summary>${esc([x.study||'Clinical evidence',x.section&&'Section '+x.section,group.length+' findings'].filter(Boolean).join(' · '))}</summary>
    ${ref}<div class="ap-scroll" tabindex="0"><table class="ap-results"><thead><tr><th>Endpoint</th><th>Comparator</th><th>Extracted result</th></tr></thead><tbody>
    ${group.map(t=>`<tr><th scope="row">${esc(t.endpoint_en||t.endpoint)}<small>${esc([t.primary?'Primary':'',t.category,t.endpoint_en&&t.endpoint].filter(Boolean).join(' · '))}</small></th>
     <td>${esc(t.comparator||'—')}</td><td>${esc(t.result||'No numerical result indexed')}${t.quote?'<details><summary>Source excerpt</summary><p>'+esc(t.quote)+'</p></details>':''}</td></tr>`).join('')}</tbody></table></div></details>`;
  }).join('');
 }
 function deTable(r,d,ev){
  const url=clinicalUrl(r,d);
  return ev.map((x,i)=>`<details class="ap-study" ${i===0?'open':''}><summary>Resolution table ${i+1} · p. ${esc(x.page)} · ${x.rows.length} rows</summary>
   ${url?refLink(url,x.page):link(r.url,'G-BA record')}<div class="ap-scroll" tabindex="0"><table class="ap-results"><thead><tr>${x.header.map(y=>'<th>'+esc(y)+'</th>').join('')}</tr></thead>
   <tbody>${x.rows.map(row=>'<tr>'+row.map(y=>'<td>'+esc(y)+'</td>').join('')+'</tr>').join('')}</tbody></table></div>
   ${x.notes?.length?'<p class="pc-note">'+esc(Array.isArray(x.notes)?x.notes.join(' '):x.notes)+'</p>':''}</details>`).join('');
 }
 function clinicalFindings(r,d,ratings){
  const patterns=[
   ['Progression-free survival',/survie sans progression|\bSSP\b/i],['Overall survival',/survie globale|\bSG\b/i],
   ['Event-free survival',/survie sans [ée]v[ée]nement|\bEFS\b/i],['Disease-free survival',/survie sans maladie|\bDFS\b/i],
   ['Response',/r[ée]ponse (?:pathologique|objective|compl[èe]te)|taux de r[ée]ponse|\bpCR\b/i],
   ['Mortality',/mortalit[ée]|d[ée]c[èe]s/i],['Quality of life',/qualit[ée] de vie|EQ[- ]?5D|EORTC/i],
   ['Safety',/tol[ée]rance|effets? ind[ée]sirables?|[ée]v[ée]nements? ind[ée]sirables?|toxicit[ée]/i]];
  const lines=[];
  for(const x of ratings){
   const seen=new Set();
   for(const value of x.reasoning.split(/\n|(?<=[.!?])\s+(?=[A-ZÀ-Ý])/)){
    if(value.length<30)continue;
    const found=patterns.filter(([,rx])=>rx.test(value)).map(e=>e[0]);
    const label=found.join(' · ');
    if(!label||seen.has(label))continue;
    seen.add(label);
    const cite=committeeCite(d,['r',d.ratings.indexOf(x)],x.reasoning,value.trim());
    lines.push(`<tr><th scope="row">${esc(label)}<small>ASMR ${esc(String(x.rating).toUpperCase())}</small></th><td>${excerpt(value.trim(),620)}<div class="lineinfo">${citeLink(cite,r.agency)}</div></td></tr>`);
   }
  }
  if(!lines.length)return '';
  return `<p class="pc-note">Clinical findings grouped by endpoint from the original HAS rating text. Each row links the page of the Transparency Committee opinion it was found on.</p>
   <div class="ap-scroll" tabindex="0"><table class="ap-results ap-finding"><thead><tr><th>Topic</th><th>Committee wording</th></tr></thead><tbody>${lines.join('')}</tbody></table></div>`;
 }
 function endpoints({r,d,s,ev,failed}){
  const outcomes=r.de?[]:(d.ratings||[]).filter(t=>t.rating_type==='ASMR'&&t.reasoning&&/survie|patients|étude|efficacit|qualité de vie|mortalit|comparaison|critère|tolérance/i.test(t.reasoning));
  const findings=clinicalFindings(r,d,outcomes)||outcomes.slice(0,3).map(t=>`<div class="ap-outcome">${quoted({text:t.reasoning,type:'ASMR '+String(t.rating).toUpperCase()+' · clinical findings',agency:r.agency,cite:committeeCite(d,['r',d.ratings.indexOf(t)],t.reasoning,'',true)})}</div>`).join('');
  return `<div class="ap-head"><h2>${ico('HeartPulse',21)}Endpoint findings</h2>${link(clinicalUrl(r,d)||r.url,'Clinical source')}</div>
   ${failed?'<p class="pc-note">The endpoint index could not load. '+btn('compareload','RotateCcw','Retry','ghost small')+'</p>':''}
   ${findings}
   ${ev.length?'<p class="pc-note">Extracted tables can contain alignment errors. Check arm assignments and uncertainty in the '+(r.de?'resolution.':'opinion. Page ranges cover the source section.')+'</p>'+(r.de?deTable(r,d,ev):hasTable(r,d,ev)):''}
   ${(!findings&&!ev.length&&!r.de?'<p class="pc-note">No structured endpoints or numerical findings indexed. Check the clinical source.</p>':'')}
   <div class="ap-clinical">${folded(r.de?'Patient groups and clinical outcomes':'Committee ratings and reasoning',clinical(r,d),!!r.de&&!ev.length)}</div>
   ${failed?'':s.methods?'<div class="ap-methods"><p class="pc-note">These excerpts identify discussion of indirect comparisons. Check how the method was assessed.</p>'+precedents.itc(s)+'</div>':'<p class="pc-note">No indirect comparison identified in the indexed extracts.</p>'}`;
 }
 function layout(t){
  const {r,d,o}=t,reason=o.excerpts.length?highlights(o):r.brief[2]||'';
  const meta=[r.ref,fmtDate(r.day),r.procedure].filter(Boolean).map(esc).join(' · ');
  const tool=btn('pcsimilar','Search','Find similar','outline small',r.id);
  return `<article class="ap">
   <div class="ap-bar"><button class="textlink" data-act="apback">${ico('ChevronLeft',17)}Back to ${esc(prev?pages[prev.view].toLowerCase():'explorer')}</button>
   <div>${mark(r)}${tool}${btn('compareone',check.includes(r.id)?'Check':'Plus',check.includes(r.id)?'In comparison':'Compare',check.includes(r.id)?'included':'primary',r.id)}</div></div>
   <header class="ap-title"><div>${agency(r)} <span>${meta}</span></div>
    <h1>${esc(shortBrand(r.brand))} ${innLabel(r.inn)&&norm(r.brand)!==norm(r.inn)?'<span>'+esc(innLabel(r.inn))+'</span>':''}</h1>
    <p>${excerpt(summary(r,d),440)}</p>
    ${d.warning?'<div class="warning">'+esc(d.warning)+'</div>':''}
    ${langBar(r,d)}
   </header>
   <nav class="ap-nav" aria-label="Appraisal sections">${[['verdict','Verdict'],['comparison','Treatment comparison'],['endpoints','Endpoints & ITC'],['pricing','Prices & costs'],['sources','Sources']].map(([id,n])=>`<button data-act="apjump" data-val="${id}">${n}</button>`).join('')}</nav>
   <section class="card ap-verdict" id="ap-verdict"><div class="ap-head"><h2>${ico('Landmark',21)}Verdict and reasoning</h2>${link(o.doc,'Official source')}</div>
    <div class="ap-verdictline">${tag(r)} ${r.smr?pill('SMR '+r.smr,'blue'):''} ${r.asmr?pill('ASMR '+r.asmr,'blue'):''} ${r.de&&d.groups?.length>1?'<span>'+esc(decisionText(o))+'</span>':''}</div>
    ${reason?'<p>'+esc(reason)+'</p>':''}${precedents.rationale(o)}
   </section>
   <section class="card" id="ap-comparison">${pairTable(t)}</section>
   <section class="card" id="ap-endpoints">${endpoints(t)}</section>
   <section class="card" id="ap-pricing">${priceBlocks(t)}</section>
   <section class="card ap-clinical" id="ap-sources">${folded('Sources and evidence · '+(d.docs||[]).length+' documents',sources(r,d))}</section>
   <div class="ap-bar">${btn('apback','ChevronLeft','Back to results','ghost small')}${btn('aptop','ChevronUp','Back to top','outline small')}</div>
  </article>`;
 }
 // The sources of database versions 2 and 3: status, evidence from the documents, prices or economics, sources.
 function marketLayout(t){
  const {r,d}=t,prices=d.prices?.length,econ=evItems(d,EV_ECONOMIC).length;
  const meta=[r.ref,recordType(r),dateLabel(r)].filter(Boolean).map(esc).join(' · ');
  const nav=[['verdict','Status'],['evidence','Evidence'],...(prices||econ?[['pricing',prices?'Prices':'Economics']]:[]),['sources','Sources']];
  return `<article class="ap">
   <div class="ap-bar"><button class="textlink" data-act="apback">${ico('ChevronLeft',17)}Back to ${esc(prev?pages[prev.view].toLowerCase():'explorer')}</button>
   <div>${mark(r)}${btn('compareone',check.includes(r.id)?'Check':'Plus',check.includes(r.id)?'In comparison':'Compare',check.includes(r.id)?'included':'primary',r.id)}</div></div>
   <header class="ap-title"><div>${agency(r)} <span>${meta}</span></div>
    <h1>${esc(shortBrand(r.brand))} ${innLabel(r.inn)&&norm(r.brand)!==norm(r.inn)?'<span>'+esc(innLabel(r.inn))+'</span>':''}</h1>
    <p>${excerpt(summary(r,d),440)}</p>
    ${d.warning?'<div class="warning">'+esc(d.warning)+'</div>':''}
   </header>
   <nav class="ap-nav" aria-label="Record sections">${nav.map(([id,n])=>`<button data-act="apjump" data-val="${id}">${n}</button>`).join('')}</nav>
   <section class="card ap-verdict" id="ap-verdict"><div class="ap-head"><h2>${ico('Landmark',21)}${esc(r.fullName)} · ${esc(r.kind)}</h2>${link(r.url,'Official source')}</div>
    <div class="ap-verdictline">${tag(r)}<span>${esc(r.procedure)}</span></div>
    ${d.decision_reasoning?'<p>'+esc(d.decision_reasoning)+'</p>'+(r.international?'':'<div class="lineinfo">'+citeAnchor(d,['f','decision_reasoning'],d.decision_reasoning,r.agency)+'</div>'):''}
    ${evDecision(r,d)}
   </section>
   <section class="card" id="ap-evidence">${marketEvidenceFull(r,d)}</section>
   ${prices||econ?`<section class="card" id="ap-pricing">${marketEconomics(r,d)}</section>`:''}
   <section class="card ap-clinical" id="ap-sources">${folded('Sources · '+(d.docs||[]).length+' documents',sources(r,d),true)}</section>
   <div class="ap-bar">${btn('apback','ChevronLeft','Back to results','ghost small')}${btn('aptop','ChevronUp','Back to top','outline small')}</div>
  </article>`;
 }
 async function render(version){
  const t=current,r=t.r;
  document.title=r.brand+' · '+r.ref+' · Emanica Access';
  $('#main').innerHTML='<div class="loading">Opening full appraisal…</div>';
  try{
   if(r.international){
    const d=await detail(r);if(viewVersion!==version)return;
    Object.assign(t,{d});$('#main').innerHTML=marketLayout(t);activeSection();return;
   }
   const extra=precedents.signals().then(async idx=>{
    const s=idx[r.id]||{},ev=s.part==null?[]:(await unpack('evidence'+s.part))[r.id]||[];
    return {s,ev};
   }).catch(()=>({s:{},ev:[],failed:true}));
   const [d,data,add]=await Promise.all([detail(r),facts.lookup(r),extra]);if(viewVersion!==version)return;
   Object.assign(t,{d,data,o:assess(r,d),model:facts.make(r,d,data,t.state)},add);
   $('#main').innerHTML=layout(t);
   activeSection();
   if(focusEconomics){focusEconomics=false;jump('comparison')}
  }catch(e){if(viewVersion===version){console.error(e);$('#main').innerHTML=btn('apback','ChevronLeft','Back to results')+failure('compareload')}}
 }
 function activeSection(){
  const nav=$('.ap-nav');if(!nav)return;
  let id='verdict';
  for(const block of $$('.ap > section'))if(block.getBoundingClientRect().top<100)id=block.id.slice(3);
  for(const button of $$('button',nav))button.classList.toggle('active',button.dataset.val===id);
 }
 window.addEventListener('scroll',()=>{if(view==='record')activeSection()},{passive:true});
 function jump(k){
  const el=$('#ap-'+k);if(!el)return;
  if(k==='sources')$('details',el).open=true;
  el.scrollIntoView({block:'start'});
 }
 function change(el){
  if(view!=='record')return;
  const state=current.state,key=el.dataset.appick,sort=['decision','pop','period','left','right'];
  if(sort.includes(key))for(const k of sort.slice(sort.indexOf(key)+1))delete state[k];
  state[key]=Number(el.value);
  const {r,d,data}=current;
  current.model=facts.make(r,d,data,state);
  $('#ap-comparison').innerHTML=pairTable(current);
  $('#ap-pricing').innerHTML=priceBlocks(current);
  $('[data-appick="'+key+'"]')?.focus({preventScroll:true});
 }
 function exportModel(){xlsx(facts.sheet(current.r,current.model),'Emanica_'+current.r.ref+'_economics')}
 const commands={apopen:id=>open(id||selected),apback:()=>back(),aptop:()=>window.scrollTo(0,0),apjump:jump,apexport:exportModel};
 return {open,commands,render,change,layout,pairTable,endpoints,back,hasPrev:()=>!!prev};
})();
