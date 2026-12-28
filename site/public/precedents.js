'use strict';
// Counts are appraisal counts. A positive clinical decision never establishes economic acceptance.
const precedents=(()=>{
 const added=['Minor added benefit','Considerable added benefit','Major added benefit','Non-quantifiable','Extent unspecified'];
 const positive=r=>r.de?added.includes(r.outcome):r.agency==='HAS'&&r.outcome==='Favourable';
 const agencies=['HAS','G-BA'];
 const defaults=()=>({topic:'',medicine:'',population:'',comparator:'',method:'',years:'3',strict:true});
 const state={form:defaults(),agency:'HAS',metric:'positive',page:1,econ:false,clin:false};
 const measures={icer:'ICER per QALY',qaly:'Incremental QALYs',ly:'Incremental life years'};
 const names={positive:'Positive decisions',other:'Other decisions',all:'All matches',itc:'ITC mentions',excluded:'Economic exclusions',pending:'Unconfirmed economic results',endpoints:'Endpoint tables',cost:'Annual cost evidence',quant:'Quantified added benefit',...measures};
 const populations={
  metastatic:['metastatic','metastasi','metastati','metastasierend','metastase'],
  advanced:['advanced','avance','fortgeschritten'],
  'first line':['first line','1l ','1re ligne','1ere ligne','premiere ligne','erstlinie','erst linie','erster linie'],
  'second line':['second line','2l ','2e ligne','2eme ligne','deuxieme ligne','zweitlinie','zweiter linie'],
  relapsed:['relapsed','rechute','rezidiv'],
  refractory:['refractory','refractaire','refraktar'],adults:['adults','adultes','erwachsene'],
  children:['children','paediatric','pediatric','enfant','kinder','pediatri']
 };
 let index,loading,cohorts,found,rowsToken=0;
 // The Economic and Clinical evidence switches narrow what was found; patterns and lists follow.
 const narrowed=()=>Object.fromEntries(Object.entries(found).map(([a,list])=>[a,list.filter(t=>(!state.econ||t.r.hasEcon)&&(!state.clin||t.r.hasClin))]));
 async function signals(){
  if(!loading)loading=unpack('signals').catch(e=>{loading=null;throw e});
  return index=await loading;
 }
 function metricValue(m,k){
  if(k==='icer')return m.icer_qaly>0&&valid(m.icer_qaly)?{value:m.icer_qaly}:null;
  if(/whole analysis population|entire cohort|population total|total population|whole cohort|per \d+[ ,]?\d{3}|qaly[s]? lost|individuals;|population entière/i.test([m.analysis,m.notes].join(' ')))return null;
  // Arm totals keep group-level deltas from being silently treated as patient-level outcomes.
  const a=m[k+'_a'],b=m[k+'_b'],delta=m['delta_'+k];
  if(!valid(a)||!valid(b))return null;
  if((valid(m.qaly_a)&&valid(m.ly_a)&&m.qaly_a>m.ly_a)||(valid(m.qaly_b)&&valid(m.ly_b)&&m.qaly_b>m.ly_b))return null;
  if(valid(delta))return {value:delta};
  return {value:Number((a-b).toFixed(8)),calc:true};
 }
 function excludedReason(g){
  const head=g?.opinion?.[0]||{};
  const note=head.notes||'';
  if(/unacceptable|inaccep-? ?table/i.test(note))return 'The ICER was judged unacceptable at the claimed price.';
  if(/QALY base case invalidated|only the life.year ICER is retained/i.test(note))return 'The cost-utility analysis was invalidated. Only a life-year result was retained.';
  if(head.icer_interpretable==='No'||/not retained|no base.case ICER|no ICER is retained|invalidates the cost|analysis was invalidated|not valid and subject|rejected both/i.test(note))return 'The model has no interpretable retained cost-utility result.';
  return '';
 }
 function account(op,g,strict,comparator=''){
  const head=g?.opinion?.[0]||{},verified=head.icer_interpretable==='Yes',facts={};
  if(!op||!g||excludedReason(g)||(strict&&!verified))return facts;
  const lines=(g.model_result||[]).filter(m=>m.use==='Conclusion'&&m.page&&safeLink(op.url)&&(!comparator||matched(norm(m.comparator_b),comparator)));
  for(const k of Object.keys(measures)){
   const eligible=lines.map((m,i)=>({m,...metricValue(m,k),verified})).filter(t=>valid(t.value));
   if(!eligible.length)continue;
   // Prefer printed increments where another table repeats the same arm totals rounded.
   const printed=eligible.filter(x=>!x.calc),pool=printed.length?printed:eligible;
   if(new Set(pool.map(x=>x.value)).size!==1)continue;
   const t=pool[0];
   facts[k]={...t,url:op.url,date:op.date,model:g.model_result.indexOf(t.m)};
  }
  return facts;
 }
 function dateFloor(end,years){
  if(!years||years==='all')return '';
  const dt=new Date(end+'T00:00:00Z');dt.setUTCFullYear(dt.getUTCFullYear()-Number(years));
  return dt.toISOString().slice(0,10);
 }
 function topicFor(r){
  const t=norm(r.topic),key=Object.keys(terms).find(k=>qParts(k).some(w=>t.includes(w)));
  if(key)return key;
  const disease=Object.keys(terms).find(k=>qParts(k).some(w=>r.hay.includes(w)));
  return disease||r.topic?.split('/').pop().split(' (')[0]||'';
 }
 const methods=s=>Object.keys(s?.methods||{});
 const matched=(text,query,options=[])=>{
  const q=norm(query);if(!q)return '';
  return [q,...options].find(k=>k&&(' '+text+' ').includes(k))||'';
 };
 function match(r,f,s,op,g){
  const why=[];
  if(f.topic){
   const t=matched(r.hay,f.topic,qParts(f.topic));
   if(!t)return null;
   why.push('Indication · '+t);
  }
  if(f.medicine){
   const m=matched(r.names,f.medicine);if(!m)return null;
   why.push('Medicine · '+m);
  }
  if(f.population){
   const q=norm(f.population),txt=norm([r.summary,r.terms,r.brief[0]].join(' '));
   const popKey=({'1l':'first line','2l':'second line','adult':'adults','pediatric':'children','paediatric':'children'})[q]||q;
   const p=matched(txt,popKey,populations[popKey]||[]);
   if(!p)return null;
   why.push('Population · '+f.population);
  }
  if(f.comparator){
   const comp=[...(s?.comparators||[]),r.brief[1],op?.base?.comparator,...(g?.model_result||[]).map(x=>x.comparator_b)].find(x=>x&&matched(norm(x),f.comparator));
   if(!comp)return null;
   why.push('Comparator · '+comp.slice(0,120));
  }
  if(f.method){
   if(f.method==='Any'? !methods(s).length:!methods(s).includes(f.method))return null;
   why.push(f.method==='Any'?'ITC mention':f.method);
  }
  return why;
 }
 async function build(f){
  const idx=await signals(),start=dateFloor(asof,f.years);
  const out={'HAS':[],'G-BA':[]};
  const ops=Object.values(econ.opinions);
  const studies=new Map(await Promise.all(ops.map(async o=>[o.id,await loadStudy(o)])));
  for(const r of all){
   if(!agencies.includes(r.agency)||!r.day||r.day>asof||r.day<=start)continue;
   const op=econ.opinions[r.id],g=studies.get(r.id),s=idx[r.id]||{},why=match(r,f,s,op,g);
   if(why===null)continue;
   const eligible=r.de?{}:account(op,g,false,f.comparator);
   const pending=Object.values(eligible).some(x=>!x.verified),rejected=excludedReason(g);
   out[r.agency].push({r,s,why,positive:positive(r),pending,rejected,metrics:pending&&f.strict?{}:eligible});
  }
  for(const records of Object.values(out))records.sort((a,b)=>b.r.day.localeCompare(a.r.day)||a.r.id.localeCompare(b.r.id));
  return out;
 }
 function contributors(rows,k){
  return rows.filter(t=>{
   if(k==='all')return true;
   if(k==='other')return !t.positive;
   if(!t.positive)return false;
   if(k==='positive')return true;
   if(k==='pending')return t.pending;
   if(k==='excluded')return !!t.rejected;
   if(k==='itc')return methods(t.s).length>0;
   if(k==='cost')return !!t.r.cost;
   if(k==='endpoints')return !!t.s.count;
   if(k==='quant')return added.slice(0,3).includes(t.r.outcome);
   if(k.startsWith('method-'))return methods(t.s).includes(k.slice(7));
   if(k.startsWith('out-'))return t.r.outcome===k.slice(4);
   return !!t.metrics[k];
  });
 }
 function stats(rows,k){
  const a=rows.map(t=>t.metrics[k].value).sort((a,b)=>a-b),n=a.length;
  return {n,min:a[0],max:a[n-1],median:n<3?null:(a[Math.floor((n-1)/2)]+a[Math.floor(n/2)])/2};
 }
 const pretty=(k,n)=>k==='icer'?euro(n,0,2):decimal(n,6);
 const ctrl=(k,label,hint)=>`<label><span>${label}</span><input name="${k}" value="${esc(state.form[k])}" placeholder="${hint}" maxlength="140" autocomplete="off"></label>`;
 const select=(k,label,opts)=>`<label><span>${label}</span><select name="${k}">${opts.map(([v,l])=>`<option value="${v}" ${v===state.form[k]?'selected':''}>${l}</option>`).join('')}</select></label>`;
 function form(){
  return `<form class="pc-form card" id="pcform">
   ${ctrl('topic','Indication','e.g. Breast cancer')}${ctrl('medicine','Assessed medicine','Brand or molecule')}${ctrl('population','Population or line','e.g. Metastatic')}
   ${ctrl('comparator','Comparator','e.g. Docetaxel')}${select('method','Evidence method',[['','All methods'],['Any','Any ITC mention'],['MAIC','MAIC'],['NMA','Network meta-analysis'],['STC','Simulated comparison'],['STAIC','Simulated time-adjusted comparison'],['Bucher','Bucher'],['Indirect comparison','Indirect comparison']])}
   ${select('years','Decision window',[['1','Last 12 months'],['3','Last 3 years'],['5','Last 5 years'],['all','All dated decisions']])}
   <div class="pc-actions"><label><input type="checkbox" name="strict" ${state.form.strict?'checked':''}> Only show economic figures flagged as retained by CEESP</label>
   <div>${btn('pcreset','RotateCcw','Reset','ghost small')}<button type="submit" class="btn primary">${ico('Search',17)}Find similar appraisals</button></div></div>
    <small class="pc-change" role="status" hidden>Inputs changed. Select Find similar appraisals to update the results below.</small>
  </form>`;
 }
 const selectLabel=k=>names[k]||k.replace(/^(method-|out-)/,'');
 function tile(k,label,value,hint,n){
  return `<button type="button" class="pc-tile" data-act="pcfilter" data-val="${esc(k)}" aria-pressed="${state.metric===k}" ${n?'':'disabled'}>
   <span>${label}${ico('ChevronRight',16)}</span><strong>${value}</strong><small>${hint}</small></button>`;
 }
 function countTile(rows,k){
  const n=contributors(rows,k).length;
  return tile(k,names[k],num(n),n&&rows.length?Math.round(100*n/rows.length)+'% of positive decisions':'No indexed matches',n);
 }
 function econTile(rows,k){
  const cases=contributors(rows,k),v=stats(cases,k),count=v.n+' of '+num(rows.length);
  return tile(k,measures[k],v.n>=3?pretty(k,v.median):v.n?[...new Set([v.min,v.max])].map(x=>pretty(k,x)).join(' · '):'—',v.n>=3?'Median · '+pretty(k,v.min)+' to '+pretty(k,v.max)+' · '+count:v.n?count+' · individual values':'No eligible figures',v.n);
 }
 const shortcut=(k,label,n)=>`<button type="button" data-act="pcfilter" data-val="${esc(k)}" aria-pressed="${state.metric===k}">${esc(label)} <b>${num(n)}</b></button>`;
 function panel(){
  const a=state.agency,fr=a==='HAS',matches=cohorts[a],good=contributors(matches,'positive'),n=good.length,tot=matches.length;
  const start=dateFloor(asof,state.form.years);
  const tabs=agencies.map(t=>`<button data-act="pcagency" data-val="${t}" class="aswitch ${t===a?'active':''}" aria-pressed="${t===a}">${flag(t)}${t} <span class="badge">${num(cohorts[t].length)}</span></button>`).join('');
  const methodsList=[...new Set(good.flatMap(t=>methods(t.s)))];
  const breakdown=(fr?[]:added).map(k=>['out-'+k,k]).concat(methodsList.map(k=>['method-'+k,k]));
  if(fr)breakdown.push(['pending','Unconfirmed economics'],['excluded','Economic exclusions']);
  const extra=breakdown.map(([k,label])=>{const n=contributors(good,k).length;return n?shortcut(k,label,n):''}).join('');
  const foot=fr?'A favourable reimbursement opinion and the CEESP economic conclusion are separate decisions. '+(state.form.strict?'Only conclusions flagged as retained are shown. Clear the CEESP checkbox to include unconfirmed results.':'Figures include extracted conclusions with unconfirmed retention. Use the checkbox above to restrict them.'):'G-BA benefit and cost findings stay separate from French economic opinions. This index has no G-BA ICER, QALY or life-year series.';
  return `<div class="pc-rail"><div class="switches">${tabs}<button class="aswitch locked" data-act="nice">${flag('NICE')}NICE ${ico('LockKeyhole',14)}</button></div>${evToggles(state,'pcev')}<small>${start?'After '+fmtDate(start):'All dates'} through ${fmtDate(asof)}</small></div>
   <section class="card pc-patterns"><div class="pc-heading"><h2>${ico('ChartNoAxesCombined',21)}Committee patterns</h2><span>${a} · ${fr?'Favourable reimbursement':'Added benefit'}</span></div>
   ${tot?`<div class="pc-tiles">
    ${tile('positive',fr?'Favourable opinions':'Added benefit',num(n)+' <em>/ '+num(tot)+'</em>',fr?'Excludes mixed opinions':'Excludes mixed findings',n)}
    ${countTile(good,'itc')}${fr?Object.keys(measures).map(k=>econTile(good,k)).join(''):['quant','endpoints','cost'].map(k=>countTile(good,k)).join('')}
   </div>${extra?'<div class="pc-filters">'+extra+'</div>':''}
   <p class="pc-note">${foot} These precedents do not define an acceptance threshold. ITC mentions can include criticism or rejection.</p>`:'<p class="pc-note">No matches for this agency. Clear a field or widen the decision window.</p>'}
   <details class="pc-rules"><summary>How matching and counts work</summary>
    <p>All filled fields must match in a single dated appraisal. Leave the fields blank to include all dated appraisals in this window. Text matches indexed phrases, including selected disease and population synonyms. A comparator can be from a clinical study, a subgroup or an economic model. Check that the patient groups and lines of therapy match your question.</p>
    <p>Dates refer to the clinical decision. HAS counts only explicitly favourable reimbursement opinions. ASMR or SMR alone, early access and mixed outcomes do not qualify. G-BA includes minor, considerable, major, non-quantifiable and unspecified established benefit. Each appraisal counts once. Mixed decisions stay in Other. Methods may overlap.</p>
    <p>Each economic measure uses one unambiguous value per positive appraisal from page-linked CEESP conclusion rows. Rejected, supporting, life-year-only and explicitly uninterpretable analyses are excluded. We exclude cases with an explicit negative or invalidated cost-utility conclusion in the indexed opinion notes. Positive reported ICERs use euros per QALY. QALY and life-year differences require both arm totals and omit rows where QALYs exceed life years. A comparator filter also restricts the eligible economic rows. We prioritise reported over calculated differences and exclude identified population totals. Fewer than three observations display individually. Values span different populations, prices and comparators.</p>
    <p>ITC means indirect treatment comparison. Searches cover indexed excerpts in English, German and French. Absence of a mention can reflect incomplete text coverage. The source link beside each extract shows the available level of detail.</p></details></section>
   <div id="pc-list"></div>`;
 }

 function itc(s,chosen='',short=false){
  const keys=methods(s).sort((a,b)=>Number(b===chosen)-Number(a===chosen));
  if(!keys.length)return '';
  const seen=new Set();
  const html=keys.map(k=>{
   const x=s.methods[k];if(seen.has(x.text))return '';seen.add(x.text);
   if(x.type==='Indexed decision text'&&!x.page)return `<p class="pc-note">Index summary · ${link(x.url,'Check agency wording')}</p><p>${esc(x.text)}</p>`;
   return quoted({...x,type:k+' · '+x.type});
  }).filter(Boolean);
  return `<div class="pc-itc"><h3>${keys.map(esc).join(' · ')}</h3>${html[0]}${!short&&html.length>1?'<details><summary>More method excerpts</summary>'+html.slice(1).join('')+'</details>':''}</div>`;
 }
 function rationale(o,short=false){
  const {r,d,excerpts}=o;
  if(excerpts.length){
   return quoted(excerpts[0])+(!short&&excerpts.length>1?`<details class="pc-more"><summary>${num(excerpts.length-1)} more evidence extracts</summary>${excerpts.slice(1).map(quoted).join('')}</details>`:'');
  }
  const finding=d.ratings?.find(t=>t.reasoning&&t.rating_type==='ASMR')||d.ratings?.find(t=>t.reasoning);
  const machine=' · English machine translation';
  if(finding)return quoted({text:finding.reasoning,type:'HAS · '+finding.rating_type+(finding._original?machine:''),agency:r.agency,cite:committeeCite(d,['r',d.ratings.indexOf(finding)],finding.reasoning,'',true)});
  const original=(d._original||d).decision_reasoning;
  if(!r.de&&original&&/\b(avis|favorable au|commission|service m.dical|traitement)\b/i.test(original))
   return quoted({text:d.decision_reasoning,type:'HAS · published decision'+(d.decision_reasoning!==original?machine:''),agency:r.agency,cite:committeeCite(d,['f','decision_reasoning'],d.decision_reasoning,'',true)});
  if(r.de){
   const p=d.passages?.find(p=>p[0].startsWith('Decision')&&p[2]);
   if(p){
    const raw=p[2].replace(/\s+/g,' ').trim(),m=raw.search(/(?:Anhaltspunkt|Hinweis|Beleg|Ein Zusatznutzen|Kein Zusatznutzen|(?:a |an )?(?:hint|indication|proof) of|an additional benefit|additional benefit (?:is|has)|no additional benefit)/i);
    const start=Math.max(0,m-90);
    const shown=p[2]!==(d._original?.passages||[])[d.passages.indexOf(p)]?.[2];
    if(m>=0)return quoted({text:(start?'…':'')+raw.slice(start,start+460)+(raw.length>start+460?'…':''),type:'Resolution · passage starts on p. '+p[1]+(d._original&&shown?' · English machine translation':''),url:p[3],page:p[1],agency:r.agency,cite:{url:p[3],page:p[1],what:'Resolution'}});
   }
  }
  return `<p class="pc-note">No attributable committee wording indexed. ${link(o.doc,'Check source')}</p>`;
 }
 function metricLine(t,k){
  const e=t.metrics[k];if(!e)return '';
  return `<span><small>${measures[k]}</small><b>${pretty(k,e.value)}</b> ${e.calc?'calculated · ':''}${refLink(e.url,e.m.page)}</span>`;
 }
 function item(t,i){
  const {r,s,why,metrics}=t,k=state.metric,entry=metrics[k]||Object.values(metrics)[0],method=k.startsWith('method-')?k.slice(7):state.form.method;
  return `<article class="card pc-result">
   <header><div class="pc-rowtitle">${box(r)}<button data-act="pcopen" data-val="${esc(r.id)}" title="${esc(r.brand)}">${esc(shortBrand(r.brand))} ${ico('ChevronRight',16)}</button>
   <small>${esc(r.ref)} · ${fmtDate(r.day)}</small>${tag(r)}${r.asmr?pill('ASMR '+r.asmr,'blue'):''}</div>
   <div>${mark(r)}${btn('pcopen','Maximize2','Full page','outline small',r.id)}</div></header>
   <p>${excerpt(r.brief[0]||englishSummary(r)||r.summary||r.topic,190)}</p>${why.length?'<p class="pc-why">'+why.map(esc).join(' &nbsp; · &nbsp; ')+'</p>':''}
   ${entry?`<div class="pc-figures">${Object.keys(measures).map(f=>metricLine(t,f)).join('')}</div>
    <small>${esc([entry.m.treatment_a,entry.m.comparator_b].filter(Boolean).join(' vs '))} · CEESP ${fmtDate(entry.date)} · ${entry.verified?'Retention recorded':'Extracted · confirm retention'} ${btn('pcmodel','FileSearch','Review analysis','ghost small',r.id)}</small>`:''}
   ${t.rejected?'<p class="pc-exclusion"><b>Excluded from economic patterns.</b> '+esc(t.rejected)+'</p>':t.pending&&!entry?'<p class="pc-note">Economic conclusion awaiting confirmation. Its figures are excluded by this filter.</p>':''}
   ${s.ceesp?'<details class="pc-more pc-economic" '+(t.rejected||measures[k]?'open':'')+'><summary>What CEESP said about the economics</summary>'+quoted(s.ceesp)+'</details>':''}
   <div class="pc-reasons"><div id="pcquote${i}"><small>Opening decision evidence…</small></div>${itc(s,method,true)}</div>
   <footer>${agency(r)} ${link(r.url,'Agency record')} </footer></article>`;
 }
 function scrollList(){document.getElementById('pc-list')?.scrollIntoView({block:'start'})}
 function list(scroll=false){
  const host=$('#pc-list');if(!host)return;
  const rows=cohorts[state.agency],items=contributors(rows,state.metric),limit=6,token=++rowsToken;
  const offset=(state.page-1)*limit,shown=items.slice(offset,offset+limit);
  host.innerHTML=`<div class="pc-listhead"><h2>${esc(selectLabel(state.metric))} <small>${num(items.length)}</small></h2>
   <div class="pc-filters">${['all','positive','other'].map(k=>shortcut(k,names[k],contributors(rows,k).length)).join('')}</div></div>
   ${shown.map(item).join('')||'<p class="pc-note">No decisions in this selection. Try All matches or change your inputs.</p>'}
   ${items.length>limit?pager(items.length,state.page,limit,'pcpage'):''}`;
  if(scroll)scrollList();
  shown.forEach(async (t,i)=>{
   const el=$('#pcquote'+i);
   try{
    const d=await detail(t.r);
    if(token!==rowsToken||!el.isConnected)return;
    const o=assess(t.r,d);
    el.innerHTML=`<h3>What the committee said</h3>${rationale(o,true)}`;
   }catch{if(token===rowsToken&&el.isConnected)el.innerHTML='<p>Excerpt unavailable. '+link(t.r.url,'Check source')+'</p>'}
  });
 }
 function draw(scroll=false){
  $('#pc-output').innerHTML=panel();list(scroll);
 }
 function choose(k){
  state.metric=k;state.page=1;
  draw(true);
 }
 async function render(version,restore=false){
  $('#main').innerHTML=pageHead('Find similar appraisals and inspect the decisions behind each pattern.',btn('nav','Columns2','Compare','outline','compare'))+
   `<div class="pc">${form()}<div id="pc-output"><div class="loading">Reading indexed evidence…</div></div></div>`;
  try{
   const out=await build(state.form);if(version!==viewVersion)return;
   found=out;cohorts=narrowed();
   if(!restore){
    if(!cohorts[state.agency].length&&cohorts[agencies.find(x=>x!==state.agency)].length)state.agency=agencies.find(x=>x!==state.agency);
    state.metric=cohorts[state.agency].some(t=>t.positive)?'positive':'all';state.page=1;
   }
   draw();
  }catch(err){
   if(version===viewVersion){console.error(err);$('#pc-output').innerHTML='<div class="card pc-result">Could not load the evidence index. '+btn('compareload','RotateCcw','Retry')+'</div>'}
  }
 }
 function submit(data){
  const f=defaults();for(const k of Object.keys(f))f[k]=k==='strict'?data.has(k):String(data.get(k)||'').trim();
  const what=[f.topic,f.medicine,f.population,f.comparator,f.method].join(' | ');
  if(what.replace(/[\s|]/g,'')&&!quota.take('precedents',what,{...f}))return;
  state.form=f;state.page=1;state.metric='positive';main(true);
 }
 function similar(id){
  const r=byId.get(id);if(!r)return;
  const topic=topicFor(r);
  const form={...defaults(),topic,medicine:topic?'':r.inn||r.brand};
  if(!quota.take('precedents',[form.topic,form.medicine,form.population,form.comparator,form.method].join(' | '),{...form}))return;
  state.form=form;state.agency=r.agency;
  navigate('precedents');
 }
 function fromSearch(){
  const raw=$('#query')?.value?.trim()||'';
  const record=all.find(r=>raw&&r.code===key(raw));if(record)return similar(record.id);
  const form=defaults(),name=norm(raw);
  form[all.some(r=>r.product===name||r.molecule===name)?'medicine':'topic']=raw;
  if(raw&&!quota.take('precedents',[form.topic,form.medicine,form.population,form.comparator,form.method].join(' | '),{...form}))return;
  state.form=form;
  state.agency=body==='G-BA'?'G-BA':'HAS';navigate('precedents');
 }
 const commands={pcfromsearch:fromSearch,
  pcreset:()=>{state.form=defaults();main(true)},
  pcagency:a=>{state.agency=a;state.page=1;state.metric=cohorts[a].some(t=>t.positive)?'positive':'all';draw()},
  pcev:v=>{if(!found)return;state[v]=!state[v];cohorts=narrowed();state.page=1;if(!cohorts[state.agency].some(t=>t.positive)&&state.metric==='positive')state.metric='all';draw()},
  pcfilter:choose,pcpage:p=>{state.page=Number(p);list(true)},
  pcmodel:id=>{const t=cohorts[state.agency].find(x=>x.r.id===id),e=t.metrics[state.metric]||Object.values(t.metrics)[0];appraisal.open(id,e.model,true)},
  pcopen:id=>appraisal.open(id),pcsimilar:similar
 };
 return {commands,render,submit,account,excludedReason,match,positive,stats,signals,itc,rationale,build,contributors,state,defaults,topicFor};
})();
