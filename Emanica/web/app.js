'use strict';
const $=(sel,ctx=document)=>ctx.querySelector(sel);
const $$=(sel,ctx=document)=>Array.from(ctx.querySelectorAll(sel));
const esc=s=>String(s??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
const ico=(n,s=18,fill=false)=>`<svg aria-hidden="true" class="ico" width="${s}" height="${s}" viewBox="0 0 24 24" fill="${fill?'currentColor':'none'}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${glyphs[n]||''}</svg>`;
const countries={'G-BA':['de','Germany','G-BA'],HAS:['fr','France','HAS'],AEMPS:['es','Spain','AEMPS'],'MoH-ES':['es','Spain','Ministry of Health'],AIFA:['it','Italy','AIFA'],ZIN:['nl','Netherlands','Zorginstituut Nederland'],'INAMI-RIZIV':['be','Belgium','INAMI-RIZIV'],AOTMiT:['pl','Poland','AOTMiT'],INFARMED:['pt','Portugal','INFARMED'],'Medicinrådet':['dk','Denmark','Medicinrådet'],NICE:['uk','England','NICE']};
// The agencies with records here, in order; on the public site the newer ones stay
// locked (vault.js) until pilot access is unlocked in this browser.
const agencyList=()=>Object.keys(countries).filter(a=>a!=='NICE'&&(meta[a]||vault.counts[a]));
const shortName=a=>a==='MoH-ES'?'Ministry ES':a;
const recordType=r=>r.kind||(r.de?'Benefit assessment':'HAS opinion');
const dateLabel=r=>r.day?(r.international?r.dateBasis+' · ':'')+fmtDate(r.day):'Undated';
const flag=a=>`<span aria-hidden="true" class="flag ${countries[a]?.[0]||''}"></span>`;
const agency=r=>`<span class="agency" title="${esc(countries[r.agency]?.[2])} · ${esc(countries[r.agency]?.[1])}">${flag(r.agency)}${esc(r.agency)}</span>`;
const tag=(r,short=false)=>`<span class="tag ${tone(r.outcome)}" title="${esc(r.outcome)}">${esc(short?shortOutcome(r.outcome):r.outcome)}</span>`;
const nbtn=(act,icon,label,value='',cls='',size=18)=>`<button type="button" class="iconbtn ${cls}" data-act="${act}" data-val="${esc(value)}" title="${esc(label)}" aria-label="${esc(label)}">${ico(icon,size,cls==='marked')}</button>`;
const btn=(act,icon,label,cls='outline',val='')=>`<button type="button" class="btn ${cls}" aria-label="${esc(label)}" title="${esc(label)}" data-act="${act}" data-val="${esc(val)}">${icon?ico(icon,17):''}${esc(label)}</button>`;
const safeLink=u=>/^https:\/\/(www\.)?(bip\.aotm\.gov\.pl|infarmed\.pt|medicinraadet\.dk|filer\.medicinraadet\.dk|g-ba\.de|has-sante\.fr|aemps\.gob\.es|sanidad\.gob\.es|dana\.sanidad\.gob\.es|aifa\.gov\.it|zorginstituutnederland\.nl|inami\.fgov\.be|riziv\.fgov\.be|webappsa\.riziv-inami\.fgov\.be)\//i.test(u||'')?esc(u):'';
const link=(u,label,cls='textlink',icon='ExternalLink')=>safeLink(u)?`<a class="${cls}" href="${safeLink(u)}" target="_blank" rel="noopener noreferrer">${icon?ico(icon,16):''}${esc(label)}</a>`:'';
const pageLink=(u,page,label)=>link(u&&page?u.split('#')[0]+'#page='+Number(page):u, label||(page?'p. '+page:'Open source'),'pagelink','FileText');
const read=(k,v)=>{try{return JSON.parse(localStorage.getItem('emanica.'+k))??v}catch{return v}};
const save=(k,v)=>{try{localStorage.setItem('emanica.'+k,JSON.stringify(v))}catch{toast('Browser storage is unavailable. Changes will last for this session.')}};
const emptyFilters=()=>({from:'',to:'',kind:[],procedure:[],outcome:[],evidence:[],econ:false,clin:false});
const pages={precedents:'Search explorer',record:'Full appraisal',ceesp:'HAS economics',history:'Cost history',explore:'Appraisal explorer',compare:'Compare appraisals',pico:'PICO screening',saved:'Saved items',coverage:'Data coverage'};
let all=[],byId=new Map(),meta={},asof='',marketsDate='',matches=[],visible=[],sort='Relevance',page=1,perPage=10,view='explore',query='Breast cancer',body='All',filter=emptyFilters(),selected='',section='Overview',wide=false,detailVersion=0,viewVersion=0,noticeTimer,savedTab='Appraisals',savedQ='',compareFocus='Verdict reasons';
let saved=read('saved',[]),queries=read('searches',[]),check=read('compare',[]),compact=read('compact',false),collapse=read('collapse',false),pico={p:'',i:'',c:'',o:'',list:[],hits:null,decisions:{},lookup:'All',page:1};
const mobile=()=>matchMedia('(max-width:1050px)').matches;
const phone=()=>matchMedia('(max-width:760px)').matches;
const countFilters=()=>Number(!!(filter.from||filter.to))+(filter.kind?.length||0)+filter.procedure.length+filter.evidence.length+filter.outcome.length+Number(!!filter.econ)+Number(!!filter.clin);
const advCount=()=>filter.procedure.length+filter.evidence.length+filter.outcome.length;
const pickEv={econ:false,clin:false};
// Two quick switches beside the agency tabs and on PICO screening: only records with
// economic evidence, only records with clinical evidence.
const EVIDENCE={econ:['Economic evidence','Only records with a CEESP economic evaluation, an ICER or G-BA annual therapy costs'],clin:['Clinical evidence','Only records with extracted endpoint results or G-BA subgroup findings']};
const evToggles=(state,act)=>`<div class="evtoggles" role="group" aria-label="Show only records with">${Object.entries(EVIDENCE).map(([k,[label,tip]])=>`<button type="button" class="evtoggle ${state[k]?'on':''}" role="switch" aria-checked="${!!state[k]}" data-act="${act}" data-val="${k}" title="${tip}"><span class="track" aria-hidden="true"></span>${label}</button>`).join('')}</div>`;
const showList=(arr,limit)=>arr.slice(0,limit).map(esc).join(', ');
function toast(text){clearTimeout(noticeTimer);const el=$('#toast');el.textContent=text;el.classList.add('show');noticeTimer=setTimeout(()=>{el.classList.remove('show');el.textContent=''},3200)}
function logo(){return `<span class="logomark"><img src="assets/brand.svg" width="35" height="35" alt=""><span>Emanica<span class="brandline">ACCESS</span></span></span>`}
function wave(){
 let paths='';
 for(let i=0;i<38;i++){
  const n=i/37;
  paths+=`<path d="M-20 ${59+n*81} C45 ${15+n*105} 67 ${206-n*170} 148 ${105-n*42} S221 ${24+145*n} 281 ${42+75*n}" opacity="${.35+(.5*Math.sin(n*Math.PI))}"/>`;
 }
 return `<svg class="waves" viewBox="0 0 245 185" aria-hidden="true" fill="none" stroke="url(#fg)" stroke-width=".85"><defs><linearGradient id="fg" x1="0%" y1="14%" x2="90%" y2="95%"><stop stop-color="#24476a"/><stop offset=".56" stop-color="#1bb6ac"/><stop offset="1" stop-color="#146490"/></linearGradient></defs>${paths}</svg>`;
}
function sidebar(){
 document.body.classList.toggle('collapsed',collapse);document.body.classList.toggle('compact',compact);
 let nav=(v,icon,name,count)=>`<button type="button" title="${name}" class="navitem ${view===v?'current':''}" data-act="nav" data-val="${v}" ${view===v?'aria-current="page"':''}>${ico(icon,20)}<span>${name}</span>${count?`<b>${count}</b>`:''}</button>`;
 $('#side').innerHTML=`<div class="sidebrand"><button class="brand" data-act="nav" data-val="explore" aria-label="Emanica Access home">${logo()}</button>${nbtn('menu','X','Close menu','','mobonly')}</div>
  <nav><div class="sidegroup">Workspace</div>
   ${nav('explore','Compass','Appraisals')}
   ${nav('precedents','Search','Search explorer')}
   ${nav('compare','Columns2','Compare',check.length)}
   ${nav('ceesp','ChartNoAxesCombined','HAS economics')}
   ${nav('history','History','Cost history')}
   ${nav('pico','ScanSearch','PICO screening')}
   ${nav('saved','Bookmark','Saved',saved.length+queries.length)}
   ${STATIC?'':`<a class="navitem" style="text-decoration:none" href="/" title="Database">${ico('Database',20)}<span>Database</span></a>`}
   <div class="quick"><div class="sidegroup">Quick searches</div>
   ${['Breast cancer','NSCLC','Multiple myeloma','Rheumatoid arthritis'].map(q=>`<button data-act="quick" data-val="${q}">${ico('Search',16)}${q}</button>`).join('')}</div>
  </nav><div class="sideart">${wave()}</div>
  <div class="sidefoot">${nav('coverage','Database','Data coverage')}
  <button class="navitem" title="Help and guide" data-act="help">${ico('CircleHelp',20)}<span>Help & guide</span></button></div>
  <button class="person" data-act="prefs" aria-label="Workspace preferences">${person()}${ico('Settings',18)}</button>`;
 $('#mobile').innerHTML=`<button class="brand" data-act="nav" data-val="explore" aria-label="Emanica home">${logo()}</button>${nbtn('menu','Menu','Open menu','','',24)}`;
}
function person(){
 // The public site names the signed-in visitor; the local app is the owner's workspace.
 if(!STATIC)return `<span class="avatar">AM</span><span class="persontext"><b>Abdulrahman M.</b><small>Personal workspace</small></span>`;
 const v=window.emanicaGate?.visitor?.();
 const words=String(v?.name||'').trim().split(/\s+/).filter(Boolean);
 const initials=words.length?(words[0][0]+(words.length>1?words[words.length-1][0]:'')).toUpperCase():'G';
 const short=words.length?words[0]+(words.length>1?' '+words[words.length-1][0]+'.':''):'Guest';
 return `<span class="avatar">${esc(initials)}</span><span class="persontext"><b>${esc(short)}</b><small>${esc(v?.organisation||'Workspace in this browser')}</small><small class="quotaline" title="${esc(quota.detail())}">${esc(quota.line())}</small></span>`;
}
function toggleMenu(){document.body.classList.toggle('menuopen');$('#side').inert=phone()&&!document.body.classList.contains('menuopen')}
function pageHead(desc,actions=''){
 return `<div class="pagehead ${view==='explore'?'exploreHead':''}"><div><h1>${pages[view]}</h1><p>${desc}</p></div><div class="actions">${actions}</div></div>`;
}
function calc(){
 if(view==='saved'){
  matches=saved.map(k=>byId.get(k)).filter(r=>r&&(!savedQ||matchScore(r,norm(savedQ),qParts(savedQ))));
  visible=matches;
 }else if(view==='explore'){
  matches=search(all,query,filter,sort);
  visible=body==='All'?matches:matches.filter(x=>x.agency===body);
 }
 if(['explore','saved'].includes(view)){
  page=Math.min(Math.max(1,page),Math.max(1,Math.ceil(visible.length/perPage)));
  if(!visible.slice((page-1)*perPage,page*perPage).some(r=>r.id===selected))selected=visible[(page-1)*perPage]?.id||'';
 }
}
function main(reset=false,restore=null){
 const version=++viewVersion;
 if(reset){page=1;selected='';section='Overview'}
 closeTray();sidebar();calc();
 document.title=pages[view]+' · Emanica Access';
 const el=$('#main');
 if(view==='explore'){
  el.innerHTML=pageHead(`Search ${num(all.length)} records from ${agencyList().filter(a=>!vault.locked(a)).length} sources <span class="asof">· <button class="textlink" data-act="coverage">Coverage and dates</button></span>`,btn('savequery','BookmarkPlus','Save search')+btn('export','Download','Export','outline exportbtn'))+
  `<form id="searchform" class="searchbar">
     <div class="inputarea">${ico('Search',22)}<input type="search" id="query" spellcheck="false" autocomplete="off" aria-label="Find appraisals" placeholder="Search a medicine, indication or appraisal ID" value="${esc(query)}">${nbtn('clear','X','Clear search','','clear',17)}</div>
     <div class="sbar-actions"><button type="button" class="flat years" data-act="years">${ico('CalendarDays',17)}${filter.from||filter.to?esc((filter.from||'Any')+' – '+(filter.to||'Now')):'All years'}${ico('ChevronDown',15)}</button>
      <button type="button" class="flat filters" data-act="filters">${ico('SlidersHorizontal',17)}Filters${advCount()?`<span class="count">${advCount()}</span>`:''}</button>
      <button type="submit" class="btn primary">Search</button></div>
    </form>
    ${countFilters()?filterChips():''}
    <div class="switchrow market-switch"><div class="switches">
     ${['All',...agencyList()].map(a=>vault.locked(a)?`<button class="aswitch locked" data-act="pilot" data-val="${a}" title="${esc(countries[a][2]+' · '+countries[a][1])} · pilot access">${flag(a)}${shortName(a)} ${ico('LockKeyhole',14)}</button>`:`<button class="aswitch ${a===body?'active':''}" aria-pressed="${a===body}" data-act="agency" title="${a==='All'?'All records':esc(countries[a][2]+' · '+countries[a][1])}" data-val="${a}">${a==='All'?'<span>All<span class="resultsword"> results</span></span>':flag(a)+shortName(a)}<span class="badge">${num(a==='All'?matches.length:matches.filter(r=>r.agency===a).length)}</span></button>`).join('')}
     <button aria-label="NICE locked" data-act="nice" class="aswitch locked" title="NICE is locked in this workspace">${flag('NICE')}NICE ${ico('LockKeyhole',14)}</button>
    </div>
    ${evToggles(filter,'evswitch')}
    <label class="sort">${ico('ArrowDownWideNarrow',17)}<select aria-label="Sort appraisals" id="sort">${['Relevance','Newest first','Oldest first','Medicine A–Z'].map(s=>`<option ${sort===s?'selected':''}>${s}</option>`).join('')}</select>${ico('ChevronDown',15)}</label></div>
    <div class="ap-hint"><span>${ico('Maximize2',14)}Double-click an appraisal for the full page.</span><button class="textlink" type="button" data-act="pcfromsearch">${ico('Search',15)}Find similar appraisals</button></div><div id="results"></div>`;
  $('#query').addEventListener('input',()=>{$('.clear').hidden=!$('#query').value});
  $('.clear').hidden=!query;
  renderTable();
 }else if(view==='record')appraisal.render(version);
 else if(view==='precedents')precedents.render(version,restore!==null).then(()=>{if(restore!==null&&version===viewVersion)window.scrollTo(0,restore)});
 else if(view==='compare')renderCompare(version);
 else if(view==='ceesp')studyView(version);
 else if(view==='history')historyView(version);
 else if(view==='coverage')coverageView();
 else if(view==='saved')savedView();
 else if(view==='pico')picoView();
 if(reset)window.scrollTo(0,0);else if(restore!==null&&view!=='precedents')window.scrollTo(0,restore);
}
function filterChips(){
 let arr=Object.entries(filter).flatMap(([k,values])=>Array.isArray(values)?values.map(v=>[k,v]):[]);
 if(filter.from||filter.to)arr.unshift(['years',(filter.from||'Any')+' – '+(filter.to||'Now')]);
 return `<div class="chips">${arr.map(([k,v])=>`<button data-act="unfilter" data-key="${k}" data-val="${esc(v)}">${esc(v)} ${ico('X',14)}</button>`).join('')}<button class="textlink" data-act="resetfilters">Reset filters</button></div>`;
}
function empty(icon,title,copy,act,text){
 return `<div class="empty card"><div class="emptyicon">${ico(icon,28)}</div><h2>${esc(title)}</h2><p>${esc(copy)}</p>${act?btn(act,'',text,'primary'):''}</div>`;
}
function pager(total,p,limit,act='page'){
 const max=Math.ceil(total/limit);
 const from=Math.min(Math.max(1,p-1),Math.max(1,max-2));
 let nums=Array.from(new Set([1,...[from,from+1,from+2].filter(n=>n<=max),max]));
 return `<div class="pager"><span>${num((p-1)*limit+1)}–${num(Math.min(total,p*limit))} of ${num(total)}</span><div>
  <button data-act="${act}" aria-label="Previous page" data-val="${p-1}" ${p===1?'disabled':''}>${ico('ChevronLeft',17)}</button>
  ${nums.map((n,i)=>(i&&n-nums[i-1]>1?'<span>…</span>':'')+`<button data-act="${act}" class="${n===p?'active':''}" aria-label="Page ${n}" ${n===p?'aria-current="page"':''} data-val="${n}">${n}</button>`).join('')}
  <button data-act="${act}" aria-label="Next page" data-val="${p+1}" ${p===max?'disabled':''}>${ico('ChevronRight',17)}</button>
 </div></div>`;
}
function box(r){
 return `<input class="tick" type="checkbox" title="Add to comparison" data-pick="${esc(r.id)}" aria-label="Compare ${esc(r.brand)} ${esc(r.ref)}" ${check.includes(r.id)?'checked':''}>`;
}
function row(r){
 const active=selected===r.id&&!mobile();
 return `<tr data-row="${esc(r.id)}" class="${active?'chosen':''}">
 <td class="checkcell">${box(r)}</td><td><button class="medicine" data-act="select" data-val="${esc(r.id)}" aria-expanded="${active}">
  <b title="${esc(r.brand)}">${esc(shortBrand(r.brand))}</b>
  <small>${esc(innLabel(r.inn)&&r.inn!==r.brand?innLabel(r.inn):r.procedure)}</small></button></td>
 <td><div class="agencycell">${agency(r)}<small>${esc(r.ref)}</small></div></td>
 <td class="outcell">${tag(r,true)}<small class="smalldate">${esc(dateLabel(r))}</small></td>
 <td class="daycell">${fmtDate(r.day)}${r.international&&r.day?'<small>'+esc(r.dateBasis)+'</small>':''}</td>
 <td class="markcell">${mark(r)}</td>
 </tr>`;
}
function mark(r){
 return nbtn('bookmark','Bookmark',(saved.includes(r.id)?'Remove from saved':'Save appraisal')+' · '+r.ref,r.id,saved.includes(r.id)?'marked':'',18);
}
function renderTable(){
 const el=$('#results');if(!el)return;
 if(!visible.length){el.innerHTML=empty('SearchX','No appraisals found','Try another medicine or indication, or widen the filters.',view==='saved'?'savedclear':'reset','Clear search');return}
 const records=visible.slice((page-1)*perPage,page*perPage);
 el.innerHTML=`<div class="split ${selected?'':'single'}">
 <section class="card listing" aria-label="Appraisal results"><div id="selectionbar"></div>
 <table class="data"><colgroup><col class="cc"><col class="cm"><col class="ca"><col class="co"><col class="cd"><col class="cb"></colgroup>
  <thead><tr><th class="checkcell"><span class="checkhint" title="Tick up to four rows to compare" aria-label="Compare up to four records">${ico('Columns2',16)}</span></th><th>Medicine</th><th>Agency</th><th>Outcome</th><th class="daycell">Record date</th><th class="markcell"><span class="sr">Saved</span></th></tr></thead>
  <tbody>${records.map(row).join('')}</tbody></table>
  ${pager(visible.length,page,perPage)}</section>
  <section class="card detail" id="detail" aria-label="Appraisal details" ${selected?'':'hidden'}></section></div>`;
 selectionBar();if(selected&&!mobile())drawDetail();
}
function selectionBar(){
 let el=$('#selectionbar');if(!el)return;
 el.innerHTML=check.length?`<div class="selectionbar"><b>${check.length} of 4 selected</b><button data-act="clearcompare" class="textlink">Clear</button><button class="btn primary small" data-act="nav" data-val="compare">${ico('Columns2',16)}Compare</button></div>`:'';
}
function selectRecord(id){
 if(!byId.has(id))return;
 selected=id;section='Overview';
 if(mobile()||!$('#detail')){openTray();return}
 $('#detail').hidden=false;$('.split').classList.remove('single');
 $$('[data-row]').forEach(el=>{el.classList.toggle('chosen',el.dataset.row===id);$('.medicine',el)?.setAttribute('aria-expanded',el.dataset.row===id)});
 drawDetail();
}
function openTray(){
 wide=true;
 $('#detailtray').innerHTML=`<div class="trayback" data-act="closetray"></div><section id="largeDetail" aria-label="Appraisal details" role="dialog" aria-modal="true" class="detail large card"></section>`;
 $('.app').inert=true;document.body.classList.add('trayOpen');
 drawDetail();$('#largeDetail [data-act="closedetail"]')?.focus({preventScroll:true});
}
function closeTray(){
 if(!wide)return;
 wide=false;$('#detailtray').innerHTML='';document.body.classList.remove('trayOpen');$('.app').inert=false;
}
function showPanel(r){
 return `<div class="detailhead"><div class="detailmeta">
   <span>${agency(r)}<span class="midsep">·</span>${esc(r.ref)}</span>
   <div>${wide?mark(r):nbtn('expand','PanelRightOpen','Expand preview','','',17)}${wide?btn('apopen','Maximize2','Full page','ghost small',r.id):nbtn('apopen','Maximize2','Open full page',r.id,'',17)}${nbtn('closedetail','X','Close appraisal','','',20)}</div></div>
   <div class="detailname"><h2 title="${esc(r.brand)}">${esc(shortBrand(r.brand))}</h2><div>${esc(innLabel(r.inn)&&r.inn!==r.brand?innLabel(r.inn):r.procedure)}</div></div>
   <div class="detailstamp">${ico('CalendarDays',15)} ${r.international?esc(recordType(r)+' · '+dateLabel(r)):r.day?(!r.de&&r.detailed?'Clinical opinion · ':'Decided ')+fmtDate(r.day):'Decision date unavailable'}</div></div>
 <div class="detailtabs">${['Overview','Clinical','Economics','Sources'].map(n=>`<button class="${n===section?'active':''}" data-act="section" data-val="${n}" aria-pressed="${n===section}">${n==='Overview'?'Summary':r.international&&n==='Clinical'?'Evidence':r.international&&n==='Economics'?(r.price?'Prices':r.econ?'Economics':'Funding'):n}</button>`).join('')}</div>
 <div class="detailbody"><div class="loading">Opening record…</div></div>
 <div class="detailfoot">${link(r.url,'Official source','btn outline','ExternalLink')}<button class="btn ${check.includes(r.id)?'included':'primary'}" data-act="compareone" data-val="${esc(r.id)}">${ico(check.includes(r.id)?'Check':'Plus',16)}${check.includes(r.id)?'In comparison':'Compare'}</button></div>`;
}
async function drawDetail(){
 const r=byId.get(selected);if(!r)return;
 const el=$(wide?'#largeDetail':'#detail');if(!el)return;
 const token=++detailVersion;
 el.innerHTML=showPanel(r);el.scrollTop=0;
 try{
  const summaryTab=section==='Overview';
  let failed=false;
  const [d,data]=await Promise.all([detail(r),summaryTab?facts.lookup(r).catch(()=>{failed=true;return null}):null]);
  if(token!==detailVersion||!el.isConnected||selected!==r.id)return;
  const warn=d.warning?`<div class="warning">${esc(d.warning)}</div>`:'';
  $('.detailbody',el).innerHTML=warn+langBar(r,d)+(summaryTab?facts.body(r,d,data,failed):({Clinical:clinical,Economics:economics,Sources:sources}[section])(r,d));
 }catch(e){if(token===detailVersion&&el.isConnected){console.error(e);$('.detailbody',el).innerHTML=failure('retrydetail')}}
}
function langBar(r,d){
 // Original or English for this agency's records, with what the English is.
 if(!r.en)return '';
 const on=inEnglish(r),lang=sourceLanguage(r);
 const note=!on?'Show '+esc(r.agency)+' records in English, a machine translation for reading.':d&&d._english?'Machine translation for reading. The '+lang+' original is the record: quotes, exports and page links use it.':'No reliable English for this record yet, so it stays in the original.';
 return `<div class="langbar"><span class="langicon">${ico('Languages',17)}</span><div class="langseg" role="group" aria-label="${esc(r.agency)} records: original or English"><button type="button" data-act="lang" data-val="${esc(r.agency)}|Original" aria-pressed="${!on}">${lang}</button><button type="button" data-act="lang" data-val="${esc(r.agency)}|English" aria-pressed="${on}">English</button></div><small>${note}</small></div>`;
}
function failure(action){return `<div class="empty"><h3>This record could not be loaded.</h3>${btn(action,'RotateCcw','Try again')}</div>`}
function excerpt(text,limit=260){
 let s=String(text||'').trim();
 if(s.length<=limit)return esc(s);
 return `<span class="short">${esc(s.slice(0,limit).replace(/\s\S*$/,''))}…</span><span class="long" hidden>${esc(s)}</span> <button class="textlink" data-act="more">Read more</button>`;
}
function field(label,text,anchor='',limit=270){return text?`<div class="field"><div class="fieldtitle">${esc(label)}${anchor}</div><p>${excerpt(text,limit)}</p></div>`:''}
function info(text){return `<div class="info">${ico('Info',16)}<span>${esc(text)}</span></div>`}
function folded(label,inside,open=false){
 return `<details ${open?'open':''}><summary>${label}${ico('ChevronDown',17)}</summary><div class="foldcontent">${inside}</div></details>`;
}
// The sources added in database versions 2 and 3: their own fields, no G-BA or HAS structure.
function marketRecord(r,d){
 return '<h3>'+esc(r.fullName)+' · '+esc(r.kind)+'</h3>'+info(d.methodology_note||'Check the original source for details.')+
  field('Indication or scope',summary(r,d),'',530)+field('Population',d.patient_population)+field('Comparator',d.comparator)+
  field('Assessment',d.decision_reasoning)+field('Therapeutic need',d.therapeutic_need)+field('Added therapeutic value',d.added_benefit_assessment)+field('Quality of evidence',d.evidence_grade)+
  field('Source excerpt',d.decision_raw,d.source_excerpt_page?pageLink(r.url,d.source_excerpt_page):'',550)+
  field('Report title',d.source_title)+field('Reference',r.locator)+field('ATC',d.atc_codes)+field('Manufacturer',d.manufacturer)+
  link(r.url,'Open official record');
}
// Evidence read from the record's own PDFs (tools/import_evidence.py, d.evidence): each item
// quotes the page it came from, in the document's language, beside a short English rendering.
// s is how it was checked: v, the quote was found on that page with every figure in it;
// a, a check flagged it and a second, AI review kept it; c, that review corrected it.
const EV_LABELS={decision:'Decision',indication:'Indication',population:'Population',comparator:'Comparator',trial:'Trials',efficacy:'Efficacy',
 safety:'Safety',quality_of_life:'Quality of life',benefit_rating:'Benefit rating',evidence_quality:'Quality of evidence',icer:'Cost-effectiveness',
 threshold:'Threshold',budget_impact:'Budget impact',price:'Price',treatment_cost:'Treatment cost',risk_sharing:'Agreements and risk sharing',
 condition:'Conditions',uncertainty:'Uncertainties',other:'Other findings'};
const EV_CLINICAL=['indication','population','comparator','trial','efficacy','safety','quality_of_life','benefit_rating','evidence_quality'];
const EV_ECONOMIC=['icer','threshold','budget_impact','price','treatment_cost','risk_sharing'];
const EV_NOTES=['condition','uncertainty','other'];
const EV_LANG={AEMPS:'es','MoH-ES':'es',AIFA:'it',ZIN:'nl',AOTMiT:'pl',INFARMED:'pt','Medicinrådet':'da'};
const evItems=(d,fields)=>(d.evidence?.items||[]).filter(v=>fields.includes(v.f));
const evSource=(d,v)=>d.evidence?.docs?.[v.d]||[];
const evFigure=v=>[[v.v,v.u].filter(Boolean).join(' '),v.c&&'('+v.c+')'].filter(Boolean).join(' ');
const evCheck=v=>v.s==='c'?'Corrected in review':v.s==='a'?'Kept after review':'';
// What the item says in English; for a corrected item, the reviewer's note, since its quote
// is the one first read and may not support the corrected value.
const evSays=v=>v.s==='c'?v.r||'':v.e||'';
function evItem(r,d,v){
 const [url,type]=evSource(d,v),fig=evFigure(v),check=evCheck(v),fixed=v.s==='c',says=evSays(v);
 const arm=v.a&&v.m?v.a+' vs '+v.m:v.a||(v.m?'vs '+v.m:'');
 const meta=[v.p,arm,v.t,v.w==='applicant'?'Applicant’s figure':v.w==='other'?'Other source':''].filter(Boolean);
 return `<div class="costitem evitem">${meta.length?`<small>${meta.map(esc).join(' · ')}</small>`:''}<b>${esc(v.n||EV_LABELS[v.f]||'Finding')}</b>${fig?`<strong>${esc(fig)}</strong>`:''}${says?`<p>${esc(says)}</p>`:''}
 <div class="evsource">${pageLink(url,v.g,v.g?(type?type+' · p. '+v.g:'p. '+v.g):type||'Source document')}${check?`<span class="evcheck${fixed?' fixed':''}">${esc(check)}</span>`:''}</div>
 ${v.q?`<details class="evquote"><summary>${fixed?'Wording first quoted':'Original wording'}</summary>${fixed&&v.e?`<p class="muted">${esc(v.e)}</p>`:''}<blockquote lang="${EV_LANG[r.agency]||''}" dir="auto">${esc(v.q)}</blockquote></details>`:''}</div>`;
}
function evGroups(r,d,fields,open=1){
 return fields.map(f=>[f,evItems(d,[f])]).filter(x=>x[1].length)
  .map(([f,list],i)=>folded(`<span>${esc(EV_LABELS[f])}<small class="evcount">${num(list.length)}</small></span>`,list.map(v=>evItem(r,d,v)).join(''),i<open)).join('');
}
const evNote=()=>info('From the agency’s own documents. Each quote was found on the page given, with every figure in it, unless marked as kept or corrected after an AI review. Check the page before relying on a figure.');
// The decisions the documents state, one per outcome and document type; the same decision in
// further documents of that type (a position per pack size, say) folded beneath it.
function evDecision(r,d){
 const list=evItems(d,['decision']),groups=new Map();
 for(const v of list){const k=(v.v||'')+'|'+(evSource(d,v)[1]||'');if(!groups.has(k))groups.set(k,[]);groups.get(k).push(v)}
 return list.length?'<div class="fieldtitle">Decision in the documents</div>'+[...groups.values()].map(g=>evItem(r,d,g[0])+
  (g.length>1?folded('Same decision in '+num(g.length-1)+' more document'+(g.length>2?'s':''),g.slice(1).map(v=>evItem(r,d,v)).join('')):'')).join(''):'';
}
// Summary tab: the record's own fields, the decision from its documents, a way to the rest.
function marketOverview(r,d){
 const n=d.evidence?.items?.length||0;
 return (n?evDecision(r,d)+`<button class="subjump" data-act="section" data-val="Clinical">${ico('FileText',18)}${num(n)} evidence item${n===1?'':'s'} from the documents${ico('ChevronRight',16)}</button>`:'')+marketRecord(r,d);
}
// Evidence tab: what the documents say, then the record's own fields.
function marketEvidence(r,d){
 const clin=evItems(d,[...EV_CLINICAL,...EV_NOTES]).length,econ=evItems(d,EV_ECONOMIC).length;
 if(!clin&&!econ&&!evItems(d,['decision']).length)return marketRecord(r,d);
 return `<div class="costbar"><b>Evidence from the documents · ${num(d.evidence.items.length)}</b>${btn('evexport','Download','CSV','ghost',r.id)}</div>`+evNote()+
  evDecision(r,d)+evGroups(r,d,EV_CLINICAL,2)+evGroups(r,d,EV_NOTES,0)+
  (econ?`<button class="subjump" data-act="section" data-val="Economics">${ico('Euro',18)}${num(econ)} economic item${econ===1?'':'s'}${ico('ChevronRight',16)}</button>`:'')+
  folded('Record details',marketRecord(r,d));
}
// The full page: the record's fields, then every clinical finding from the documents.
function marketEvidenceFull(r,d){
 const n=evItems(d,[...EV_CLINICAL,...EV_NOTES]).length;
 return marketRecord(r,d)+(n?`<div class="costbar evhead"><b>From the documents · ${num(n)} findings</b>${btn('evexport','Download','CSV','ghost',r.id)}</div>`+evNote()+evGroups(r,d,EV_CLINICAL,3)+evGroups(r,d,EV_NOTES,1):'');
}
function marketEconomics(r,d){
 const econ=evItems(d,EV_ECONOMIC);
 const ev=econ.length?`<div class="costbar"><b>Economic evidence · ${num(econ.length)}</b>${btn('evexport','Download','CSV','ghost',r.id)}</div>`+evNote()+evGroups(r,d,EV_ECONOMIC,2):'';
 if(!d.prices?.length)return (ev||info('No economic figures were read from this record’s documents. Check the official evidence for any pricing or funding conditions.'))+field('Funding context',d.decision_reasoning)+link(r.url,'Official source');
 const list=d.prices;
 return ev+'<h3>'+num(list.length)+' register lines</h3>'+info('INAMI-RIZIV rates depend on the presentation and care setting. Prices are in euros per listed unit. Check the full paragraph for eligibility.')+
 field('Register date',fmtDate(d.price_snapshot_date))+field('Price basis',d.price_basis)+
 link(list[0].source_url,'Open register')+btn('lineexport','Download','Download lines','outline small',r.id)+
 list.map(v=>folded(esc(v.brand_name+' · '+v.setting+' · '+euro(v.public_eur,2)),field('INAMI code',v.inami_code)+field('Presentation',v.pack_fr||v.presentation)+field('Category',v.category)+field('Public price',euro(v.public_eur,2,6))+field('Reimbursement base',euro(v.base_eur,2,6))+field('Price date',fmtDate(v.price_date)),list.length<=4)).join('');
}
function overview(r,d){
 if(r.international)return marketOverview(r,d);
 let pass=d.passages?.find(p=>p[0].startsWith('Decision'));
 let ref=pass?pageLink(pass[3],pass[1]):'';
 const decision=r.de?'Added benefit':r.procedure==='Early access'?'Access decision':'Committee opinion';
 const rate=!r.de&&r.smr?`<div class="minirow"><span>SMR <strong>${esc(r.smr)}</strong></span>${r.asmr?`<span>ASMR <strong>${esc(r.asmr)}</strong></span>`:''}</div>`:'';
 return `<div class="statusline"><b>${decision}</b>${tag(r)}</div>${rate}
 ${field('Indication',summary(r,d),'',250)}
 ${field('Comparator',comparator(r,d),'',185)}
 ${field(r.de?'Decision summary':'Committee findings',verdict(r,d),ref,220)}
 ${r.groups?`<button class="subjump" data-act="section" data-val="Clinical">${ico('Users',18)}View ${r.groups} patient subgroup${r.groups>1?'s':''}${ico('ChevronRight',16)}</button>`:''}
 ${folded('Record details',field('Procedure',d.assessment_type)+field('Manufacturer',d.manufacturer)+field('Published',r.publication&&fmtDate(r.publication))+field('Original indication',(d._original||d).indication)+field('Original substance field',d.generic_name)+field('Decision as recorded',d.decision_simple)+field('Source note',d.data_quality_note))}
 `;
}


function clinical(r,d){
 if(r.international)return marketEvidence(r,d);
 if(r.de){
  const groups=d.groups||[];
  const pg=d.passages?.find(p=>p[0].startsWith('Decision'));
  return `<h3>${groups.length?num(groups.length)+' patient subgroup'+(groups.length===1?'':'s'):'Clinical evidence'}</h3>
  ${pg?pageLink(pg[3],pg[1],'Resolution · p. '+pg[1]):''}
  ${groups.length?groups.map((s,i)=>{
   const titles={mortality:'Mortality',morbidity:'Morbidity',quality_of_life:'Quality of life',adverse_events:'Adverse events'};
   const title=deGroup[s.subgroup_id]||'Subgroup '+(i+1)+' · '+(s.benefit_extent||s.subgroup_id),o=s._original||s;
   return folded(esc(title),field('Patient subgroup',s.patient_subgroup)+field('Added benefit',s.benefit_extent)+field('Certainty',s.certainty_raw)+field('Comparator',s.benefit_comparator||s.comparator_therapy)+
    (s.benefit_comparator&&s.comparator_therapy?field('Specified comparator therapy',s.comparator_therapy):'')+
    Object.entries(titles).map(([k,l])=>field(l,translateFinding[s[k]]||s[k])).join('')+
    folded('Original wording',(s._original?field('Patient subgroup',o.patient_subgroup)+field('Comparator',o.benefit_comparator||o.comparator_therapy)+(o.benefit_comparator&&o.comparator_therapy?field('Specified comparator therapy',o.comparator_therapy):''):'')+field('Conclusion',o.benefit_conclusion)+Object.entries(titles).map(([k,l])=>field(l,o[k])).join('')),i===0);
  }).join(''):info('No structured subgroup findings are available for this record. Check the source documents.')}
  ${field('Committee reasoning',d.decision_reasoning,citeAnchor(d,['f','decision_reasoning'],d.decision_reasoning,r.agency),320)}`;
 }
 const ratings=d.ratings||[];
 return `<h3>Clinical benefit</h3>
 ${info('SMR describes clinical benefit. ASMR describes improvement over the relevant comparator. A lower ASMR number indicates greater improvement.')}
 ${ratings.length?ratings.map((o,i)=>folded(esc(o.rating_type)+' · '+esc(o.rating),field('Committee reasoning',o.reasoning||'See the original opinion.',o.reasoning?citeAnchor(d,['r',i],o.reasoning,r.agency):'',440),i<2)).join(''):field('Committee findings',d.decision_reasoning||d.indication||'No structured rating in this snapshot.',d.decision_reasoning?citeAnchor(d,['f','decision_reasoning'],d.decision_reasoning,r.agency):'')}
 ${d.cite?.o!=null?link(d.cite.d[d.cite.o][0],'Read the Transparency Committee opinion (PDF)','textlink','FileText'):link(r.url,'HAS record page')}`;
}
function economics(r,d){
 if(r.international)return marketEconomics(r,d);
 const c=d.costs||[],e=d.econ||[],x=ceesp[r.id];
 if(r.de){
 const pages=[...new Set(c.map(x=>x[4]))];const block=d.passages?.find(v=>v[0]==='Treatment costs');
 return `<h3>Annual treatment costs</h3>${econJump(r)}${info('Amounts are per patient per year. Check the treatment arm, period and components on the cited page before combining costs.')}
 ${c.length?`<div class="costbar"><b>${c.length} cost lines</b>${btn('lineexport','Download','CSV','ghost',r.id)}</div>`+pages.map((p,i)=>{
  const lines=c.filter(v=>v[4]===p);
  return folded('Page '+esc(p)+' · '+lines.length+' line'+(lines.length>1?'s':''),pageLink(lines[0][9],p,'Resolution · p. '+p)+
   lines.map(v=>`<div class="costitem"><small>${esc(v[1])} · Table ${esc(v[7])}</small><b>${esc(v[0]||'See original line')}</b><strong>${euro(v[2],2)}${v[3]!=null&&v[2]!==v[3]?' – '+euro(v[3],2):''}</strong>${v[6]?`<div class="muted">${esc(v[6])}</div>`:''}</div>`).join(''),i===0);
 }).join(''):`<p>No annual cost lines were extracted. Check the resolution for the published breakdown.</p>${block?pageLink(block[3],block[1]):''}`}`;
 }
 const price=d.public_pack_price_min_EUR;
 return `<h3>Economic evidence</h3>${econJump(r)}
 ${x?`<div class="highlight"><small>CEESP · ${fmtDate(x[2])}</small><h2>${euro(x[0])} <small>per QALY</small></h2><p>Compared with ${esc(x[3])}</p>${link(econSource(x),'Economic opinion · p. '+x[1],'pagelink','FileText')}</div>`:''}
 ${price!=null?`<div class="field"><div class="fieldtitle">Public pack price</div><h3>${euro(price,2)}${d.public_pack_price_max_EUR!=null&&d.public_pack_price_max_EUR!==price?' – '+euro(d.public_pack_price_max_EUR,2):''}</h3><small>${d.price_snapshot_date?fmtDate(d.price_snapshot_date)+' · ':''}${esc(d.price_basis)}</small></div>`:''}
 ${e.length?info('These are extracted passages. Several can describe the same figure, a sensitivity analysis or a threshold. Check the original context.')+`<div class="costbar"><b>${e.length} passages</b>${btn('lineexport','Download','CSV','ghost',r.id)}</div>`+
 e.map(v=>folded(`<span>${esc(v[0])}<small>${v[1]!=null?euro(v[1])+' · '+esc(v[2])+' · ':''}p. ${esc(v[3])}</small></span>`,pageLink(v[7],v[3])+field('Section',v[4])+field('Source text',v[5],'',420))).join(''):''}
 ${!x&&!e.length&&price==null?info('No economic figures were extracted for this record. The official documents may contain additional information.'):''}
 ${link(r.url,'Check the HAS record')}`;
}
function sources(r,d){
 const list=d.docs||[];
 return `<h3>Official documents</h3>
 ${link(r.url,(r.fullName||r.agency)+' source','btn outline','Landmark')}
 ${d.passages?.length?`<div class="fieldtitle">Cited passages</div>`+d.passages.map(p=>folded(esc(p[0])+' · p. '+esc(p[1]),pageLink(p[3],p[1])+field('Source text',p[2],'',640))).join(''):''}
 ${ceesp[r.id]?`<div class="field">${link(econSource(ceesp[r.id]),'CEESP economic opinion · p. '+ceesp[r.id][1],'textlink','FileText')}</div>`:''}
 <div class="fieldtitle">Document index · ${list.length}</div>
 ${list.map(doc=>`<a class="docrow" href="${safeLink(doc[2])}" target="_blank" rel="noopener noreferrer">${ico('FileText',19)}<span>${esc(doc[0])}<small>${esc(doc[1])}</small><small>${[doc[3],doc[4]?fmtDate(doc[4]):''].filter(Boolean).map(esc).join(' · ')}</small></span>${ico('ExternalLink',15)}</a>`).join('')}
 ${!list.length?info('Use the agency page above to check the source documents.'):''}`;
}
function savedView(){
 $('#main').innerHTML=pageHead('Your bookmarks and searches are saved in this browser.',savedTab==='Appraisals'&&visible.length?btn('export','Download','Export'):'')+
 `<div class="switchrow"><div class="switches">${['Appraisals','Searches'].map((n,i)=>`<button class="aswitch ${savedTab===n?'active':''}" data-act="savedtab" data-val="${n}">${n}<span class="badge">${i?queries.length:saved.length}</span></button>`).join('')}</div></div>
 <div class="ap-hint"><span>${ico('Maximize2',14)}Double-click an appraisal for the full page.</span><button class="textlink" type="button" data-act="pcfromsearch">${ico('Search',15)}Find similar appraisals</button></div><div id="results"></div>`;
 let el=$('#results');
 if(savedTab==='Appraisals'){
   if(!saved.length)el.innerHTML=empty('Bookmark','No saved appraisals yet','Use the bookmark next to any medicine to keep its appraisal here.','explorer','Find appraisals');
   else renderTable();
 }else{
  el.innerHTML=queries.length?`<div class="card savedlist">${queries.map((q,i)=>`<div><button data-act="opensaved" data-val="${i}">${ico('Search',20)}<span><b>${esc(q.label)}</b><small>${esc(q.q||'All appraisals')} · ${q.body==='All'?'Both agencies':esc(q.body)} · ${esc(q.sort)}</small></span></button>${nbtn('deletequery','Trash2','Remove saved search',i)}</div>`).join('')}</div>`:empty('BookmarkPlus','No saved searches','Save your search terms, agency and filters from the explorer.','explorer','Open explorer');
 }
}
// How much evidence was read from the open pilot records' documents, and how it was checked.
function evidenceCoverage(open){
 const rows=all.filter(r=>r.ev&&open.includes(r.agency));
 if(!rows.length)return '';
 const items=rows.reduce((n,r)=>n+r.ev,0),by=open.filter(a=>rows.some(r=>r.agency===a));
 return `<p>Evidence from the documents: ${num(items)} items read from the PDFs of ${num(rows.length)} records (${by.map(a=>esc(countries[a][2])).join(', ')}). Each quotes the page it comes from, in the document’s language, with a short English rendering. An automatic check confirms that the quote is on that page and that every figure is in the quote; the items it flagged went to a second AI review, which kept, corrected or removed them. Records without a PDF of their own have no items.</p>`;
}
function coverageView(){
 const shown=agencyList(),open=shown.filter(a=>!vault.locked(a)),markets=shown.some(a=>countries[a][0]!=='de'&&countries[a][0]!=='fr'&&!vault.locked(a));
 $('#main').innerHTML=(STATIC?pageHead('Published snapshot · G-BA and HAS '+fmtDate(asof)+(marketsDate?' · additional sources compiled '+fmtDate(marketsDate):'')+'.'):pageHead('G-BA and HAS snapshot · '+fmtDate(asof)+(marketsDate?' · additional sources compiled · '+fmtDate(marketsDate):'')+'. This local view reads your SQLite database.','<a href="/" class="btn outline">Database</a>'))+
 `<div class="stack"><div class="card prose"><h2>Agency coverage</h2>
  ${[...shown,'NICE'].map(a=>`<div class="covrow"><b>${flag(a)} ${esc(countries[a][2])}</b><span>${countries[a][1]}</span><span>${a==='NICE'?'Access locked':vault.locked(a)?`<button class="textlink" data-act="pilot" data-val="${a}">${ico('LockKeyhole',14)} Pilot access · ${num(vault.counts[a])} records</button>`:num(meta[a])+' records'}</span></div>`).join('')}
  <p>${num(meta.docs)} document links are indexed across the ${open.length} accessible sources. NICE is excluded from search, comparison, screening and exports.</p></div>
  <div class="card prose"><h2>What the numbers mean</h2>
  <p>The snapshot contains ${num(meta.groups)} G-BA subgroup entries and ${num(meta.costs)} annual cost lines. HAS includes ${num(meta.ratings)} rating entries and ${num(meta.icer)} opinions with numeric ICER passages in the database.</p>
  <p>Each agency has its own remit: G-BA rates added benefit, HAS gives reimbursement opinions, and the newer sources hold clinical reports, funding decisions and proposals, innovation assessments, advice and reimbursement listings. Compare the populations, comparators, dates and stage of review before drawing conclusions.</p>
  <p>These figures measure coverage. Extraction accuracy has not been independently assessed here. Currency amounts, ranges, translations and treatment arms should be checked against the cited page.</p></div>
  <div class="card prose"><h2>Sources and limitations</h2>
  ${markets?`<p>AEMPS records identify clinical reports. The Spanish Ministry publishes funding reports and provisional CIPM agreements. AIFA entries concern innovation. ZIN records give advice to the Dutch minister. Belgian records include ${num(meta.listings||0)} reimbursement paragraphs and selected access decisions. The full Belgian committee archive is unavailable here.${shown.includes('AOTMiT')?' Polish entries cover AOTMiT recommendations, which are advisory.':''}${shown.includes('INFARMED')?' Portuguese entries show the INFARMED funding status.':''}${shown.includes('Medicinrådet')?' Denmark uses the Medicinrådet status, including partial recommendations and direct placement. Check restrictions in the linked report.':''} Record dates have different meanings across sources.</p>${evidenceCoverage(open)}`:shown.some(a=>vault.locked(a))?`<p>${vault.places()} (${num(vault.total())} records from ${vault.present().length} agencies, compiled ${fmtDate(marketsDate)}) are available with pilot access, with the evidence read from their documents.</p>`:''}
  <p>The Explorer uses G-BA and HAS records from ${STATIC?'a published snapshot of the database':'the local database'}. The English summaries for selected records are shortened descriptions. See Record details and Sources for the original wording.</p>
  ${econCoverage()}
  <p>${all.filter(r=>r.agency==='HAS'&&r.flagged).length} HAS entries list iohexol without corresponding title support. The Explorer flags them, uses the ingredient in the title when available and hides questionable pack prices.</p>
  <p>Emanica Access is independent of the agencies shown here. This is a research prototype. <a class="textlink" href="assets/licences.txt" target="_blank" rel="noopener">Asset licences</a></p></div></div>`;
}
// Records unlocked with pilot access join the index (vault.js); counts follow.
function addRecords(rows,redraw=true){
 const fresh=rows.filter(r=>!byId.has(r.id)).map(prepare);
 for(const r of fresh){meta[r.agency]=(meta[r.agency]||0)+1;meta.docs=(meta.docs||0)+(r.docCount||0);if(r.kind==='Reimbursement listing')meta.listings=(meta.listings||0)+1}
 all=all.concat(fresh);byId=new Map(all.map(r=>[r.id,r]));
 picoSearch.reset();
 if(redraw){sidebar();main(true)}
}
async function renderCompare(version){
 const rows=check.map(id=>byId.get(id)).filter(Boolean);
 $('#main').innerHTML=pageHead('Review up to four appraisals side by side.',btn('addrecord','Plus','Add appraisal','outline')+(rows.length?btn('export','Download','Export','primary'):''))+'<div id="comparison"></div>';
 const el=$('#comparison');
 if(!rows.length){el.innerHTML=sampleCompare();return}
 el.innerHTML='<div class="loading">Opening evidence…</div>';
 let details;
 try{details=await Promise.all(rows.map(detail))}catch{el.innerHTML=failure('compareload');return}
 if(version!==viewVersion)return;
 const cmpRow=(label,cb)=>`<tr><th scope="row">${label}</th>${rows.map((r,i)=>`<td>${cb(r,details[i])||'<span class="muted">Not captured</span>'}</td>`).join('')}</tr>`;
 const header=`<div class="switchrow compareNav"><div class="switches">${['Verdict reasons','Overview','Clinical','Economics'].map(n=>`<button class="aswitch ${n===compareFocus?'active':''}" data-act="comparetab" data-val="${n}">${n}</button>`).join('')}</div><button data-act="clearcompare" class="textlink">Clear all</button></div>`;
 if(compareFocus==='Verdict reasons'){el.innerHTML=header+reasoningView(rows,details);return}
 const bases=rows.map(r=>econ.opinions[r.id]?.base);
 const econDiff=compareFocus==='Economics'&&bases.filter(Boolean).length>1?`<div class="card contrast"><h3>Base-case ICER differences</h3>${rows.flatMap((r,i)=>rows.map((s,j)=>i<j&&bases[i]&&bases[j]?`<p>${esc(s.ref)} is ${money(Math.abs(bases[j].icer-bases[i].icer))} per QALY ${bases[i].icer===bases[j].icer?'apart from':bases[j].icer>bases[i].icer?'higher than':'lower than'} ${esc(r.ref)}. The comparators are ${esc(bases[j].comparator)} and ${esc(bases[i].comparator)}, respectively.</p>`:'')).join('')}<small>These are arithmetic differences between economic opinions. Patient populations, time horizons and price assumptions can differ.</small></div>`:'';
 el.innerHTML=header+econDiff+`<div class="card cmpscroll"><table class="cmp" style="--n:${rows.length}"><thead><tr><th>${rows.length} selected</th>${rows.map(r=>`<th><div class="cmpname">${agency(r)}${nbtn('removecompare','X','Remove '+r.ref,r.id)}</div><button data-act="openrecord" data-val="${esc(r.id)}" class="textlink">${esc(shortBrand(r.brand))}</button><small>${esc([innLabel(r.inn),r.ref].filter(Boolean).join(' · '))}</small></th>`).join('')}</tr></thead><tbody>
 ${cmpRow('Record type',r=>esc(recordType(r)))}
 ${cmpRow('Record date',r=>esc(dateLabel(r)))}
 ${cmpRow('Outcome',r=>tag(r))}
 ${compareFocus==='Overview'?cmpRow('Procedure',r=>esc(r.procedure))+cmpRow('Indication',(r,d)=>excerpt(summary(r,d)))+cmpRow('Comparator',(r,d)=>excerpt(reviewedReasons[r.id]?.comparator||comparator(r,d)))+cmpRow('Findings',(r,d)=>excerpt(verdict(r,d))):''}
 ${compareFocus==='Clinical'?cmpRow('Population',(r,d)=>excerpt(d.patient_population||summary(r,d)))+cmpRow('Comparator',(r,d)=>excerpt(reviewedReasons[r.id]?.comparator||d.comparator_therapy||d.comparator))+cmpRow('Assessment',(r,d)=>r.international?excerpt(d.decision_raw||d.decision_reasoning||d.methodology_note):r.de?(d.groups||[]).map((g,i)=>folded('Group '+(i+1)+' · '+esc(g.benefit_extent||'See record'),field('Population',g.patient_subgroup)+field('Comparator',g.comparator_therapy)+field('Mortality',g.mortality)+field('Morbidity',g.morbidity)+field('Quality of life',g.quality_of_life)+field('Adverse events',g.adverse_events)+field('Certainty',g.certainty_raw))).join(''):(d.ratings||[]).map((x,i)=>folded(esc(x.rating_type+' · '+x.rating),excerpt(x.reasoning)+'<div class="lineinfo">'+citeAnchor(d,['r',i],x.reasoning,r.agency)+'</div>')).join('')):''}
 ${compareFocus==='Economics'?cmpRow('Annual costs',(r,d)=>r.de?(d.costs||[]).filter(v=>v[1]==='Assessed medicine').slice(0,3).map(v=>`<div class="entry">${esc(v[0])} · ${euro(v[2],2)}${v[3]!=null&&v[2]!==v[3]?' – '+euro(v[3],2):''} ${pageLink(v[9],v[4])}</div>`).join(''):'')+cmpRow('ICER',(r,d)=>ceesp[r.id]?link(econSource(ceesp[r.id]),euro(ceesp[r.id][0])+' per QALY'):(r.icer?'See economic passages':''))+cmpRow('ICER comparator',r=>esc(econ.opinions[r.id]?.base?.comparator))+cmpRow('Cost evidence',r=>econJump(r)+((r.cost||r.econ||r.price||econ.opinions[r.id])?btn('openecon','ReceiptEuro','View economics','outline small',r.id):'')):''}
 ${cmpRow('Source',r=>link(r.url,'Agency record'))}
 </tbody></table></div>
 ${info(compareFocus==='Economics'?'Annual costs show up to three assessed treatment lines per record. Check regimen, year and subgroup in the full economic evidence.':'Each agency has its own remit. Check the indication and the stage of review before comparing outcomes.') }`;
}
function modal(title,inner,wide=false){
 const m=$('#modal');
 m.classList.toggle('wider',wide);m.innerHTML=`<div class="modalhead"><h2 id="modaltitle">${esc(title)}</h2>${nbtn('dismiss','X','Close dialog','','',21)}</div><div class="modalbody">${inner}</div>`;
 if(!m.open)m.showModal();
}
const footer=(primary,secondary='Cancel',action='dismiss')=>`<div class="modalfoot">${btn(action,'',secondary,'ghost')}<button type="submit" class="btn primary">${primary}</button></div>`;
function filterDialog(years=false){
 let types=[...new Set(all.filter(r=>body==='All'||r.agency===body||filter.procedure.includes(r.procedure)).map(r=>r.procedure))].sort();
 let kinds=[...new Set(all.map(r=>r.kind||'Original appraisal'))].sort();
 let outcomes=[...new Set(all.filter(r=>body==='All'||r.agency===body||filter.outcome.includes(r.outcome)).map(r=>r.outcome))].sort();
 const chips=(l,k,opts)=>`<fieldset><legend>${l}</legend><div class="optionlist">${opts.map(o=>`<label><input type="checkbox" name="${k}" value="${esc(o)}" ${filter[k].includes(o)?'checked':''}><span>${esc(o)}</span></label>`).join('')}</div></fieldset>`;
 let yrs=[...new Set(all.map(r=>r.year).filter(Boolean))].sort().reverse();
 const year=(l,k)=>`<label>${l}<select name="${k}"><option value="">Any year</option>${yrs.map(y=>`<option ${filter[k]===y?'selected':''}>${y}</option>`).join('')}</select></label>`;
 modal(years?'Record year':'Filter appraisals',`<form id="filterform" data-mode="${years?'years':'all'}">
  <div class="formrow">${year('From','from')}${year('To','to')}</div>
  ${years?'':(kinds.length>1?chips('Record type','kind',kinds):'')+chips('Must include','evidence',['Detailed economics','Subgroups','SMR / ASMR','Annual costs','ICER','Pack prices','Source documents',...(all.some(r=>r.ev)?['Document evidence']:[])])+chips('Procedure','procedure',types)+folded('Outcome'+(filter.outcome.length?' · '+filter.outcome.length:''),chips('Match any selected outcome','outcome',outcomes),!!filter.outcome.length)}
  <p role="alert" id="formerr"></p>${footer('Apply filters','Reset','resetdialog')}</form>`,!years);
}
function picker(){
 if(check.length>=4){toast('Remove an appraisal to make space for another.');return}
 modal('Add to comparison',`<input id="pickq" aria-label="Search for an appraisal" type="search" placeholder="Medicine, indication or appraisal ID" autocomplete="off" autofocus><div id="pickev">${evToggles(pickEv,'pickev')}</div><div id="picklist"></div>`);
 const draw=()=>{
   const q=$('#pickq').value.trim();
   const rs=(q?search(all,q,emptyFilters(),'Relevance'):visible.length?visible:all).filter(r=>!check.includes(r.id)&&(!pickEv.econ||r.hasEcon)&&(!pickEv.clin||r.hasClin)).slice(0,35);
   $('#picklist').innerHTML=rs.map(r=>`<button class="pickrow" data-act="addpick" data-val="${esc(r.id)}"><span>${agency(r)}<small>${esc(r.ref)}</small></span><span><b>${esc(shortBrand(r.brand))}</b><small>${[esc(innLabel(r.inn)),fmtDate(r.day)].filter(Boolean).join(' · ')}</small></span>${ico('Plus',18)}</button>`).join('')||'<p>No matching appraisals.</p>';
 };draw();$('#pickq').oninput=debounce(draw,110);
 picker.redraw=()=>{if(!$('#pickq'))return;$('#pickev').innerHTML=evToggles(pickEv,'pickev');draw()};
}
function debounce(fn,ms){let t;return ()=>{clearTimeout(t);t=setTimeout(()=>{if($('#pickq'))fn()},ms)}}


function refreshChecks(){
 save('compare',check);sidebar();selectionBar();
 $$('[data-pick]').forEach(el=>el.checked=check.includes(el.dataset.pick));
 $$('[data-act=compareone]').forEach(el=>{
   const yes=check.includes(el.dataset.val);
   el.className='btn '+(yes?'included':'primary');
   el.innerHTML=ico(yes?'Check':'Plus',16)+(yes?'In comparison':'Compare');
 });
}
function toggleCheck(id){
 resetReasons();
 if(check.includes(id)){check=check.filter(v=>v!==id)}
 else if(check.length>=4){toast('You can compare four appraisals at a time.');refreshChecks();return}
 else check.push(id);
 refreshChecks();
 if(view==='compare'&&!wide)main();
}
function saveRecord(id){
 const was=saved.includes(id);
 saved=was?saved.filter(x=>x!==id):[id,...saved];save('saved',saved);
 sidebar();$$('[data-act=bookmark]').forEach(el=>{if(el.dataset.val===id)el.outerHTML=mark(byId.get(id))});
 toast(was?'Appraisal removed from Saved':'Appraisal saved in this browser');
 if(view==='saved'&&!wide)main();
}
// The visitor's last search, shown again (it was counted when it first ran, so this is free).
function showLast(){
 const l=quota.last();if(!l)return;
 if(l.feature==='explore'){doSearch(String(l.value||''));return}
 if(l.feature==='precedents'){precedents.state.form={...precedents.defaults(),...(l.value||{})};precedents.state.page=1;navigate('precedents');return}
 const v=l.value||{},fd=new FormData();
 pico={...pico,p:v.p||'',i:v.i||'',c:v.c||'',o:v.o||'',list:String(v.batch||'').split('\n').filter(Boolean)};
 navigate('pico');
 for(const k of ['p','i','c','o','batch'])fd.set(k,v[k]||'');
 if(v.strict)fd.set('strict','on');
 screen(fd);
}
function navigate(v){
 if(v==='precedents'||/^#(?:appraisal|precedents)(?:\/|$)/.test(location.hash))window.history.replaceState(null,'',location.pathname+location.search+(v==='precedents'?'#precedents':''));
 if(v==='compare'){compareFocus='Verdict reasons';resetReasons()}
 document.body.classList.remove('menuopen');view=v;section='Overview';savedQ='';
 main(true);$('#side').inert=phone();
}
function doSearch(q,reset=false){
 if(q.trim()&&q.trim()!==query&&!quota.take('explore',q.trim())){if($('#query'))$('#query').value=query;return}
 query=q.trim();if(reset){body='All';filter=emptyFilters();sort='Relevance'}
 
 navigate('explore');
}
function exitPanel(){
 if(wide){
  closeTray();
  if(view==='saved'){main()}else if(view==='explore'){calc();renderTable()}
  if(view==='compare')main();
 }else{
  selected='';$('#detail').hidden=true;$('.split').classList.add('single');
  $$('.chosen').forEach(el=>el.classList.remove('chosen'));
  $$('[data-row] .medicine').forEach(el=>el.setAttribute('aria-expanded','false'));
 }
}
function help(){
 modal('Explorer guide',`<p><b>Search by medicine, brand, indication or ID.</b> Try D-1313, CT-19944, NSCLC or breast cancer. The search recognises selected English, German and French synonyms. Use the original term for a more precise match.</p>
 <p>Relevance prioritises exact ID and name matches, then topic matches. English summaries and evidence coverage raise a record’s rank. For a chronological list, choose Newest first.</p>
 <p><b>Summary</b> opens with the appraisal summary. Select <b>Detailed economics</b> in Filters for structured records. Choose a patient group and priced regimen for G-BA or a model analysis for HAS. Use the search icon to find a field or amount. Excel exports the full selected summary, including collapsed sections and source pages. A dash means no value is indexed for that field. Masked and bundled items remain labelled.</p>
 <p>Double-click a row or choose Full page to see the verdict, source wording, side-by-side model, endpoints and prices. Search explorer matches indications, medicines, populations, comparators and indirect comparison methods. Choose a pattern to review all contributing decisions and original excerpts. Each agency has its own definition of a positive decision.</p>
 <p>Open a row to review its population and evidence. Use the checkboxes to compare up to four appraisals. Select a bookmark to keep the record on this device.</p>
 <p><b>HAS economics</b> opens structured opinions. Select a point for its figures and cited page. <b>Cost history</b> searches a medicine across G-BA decisions. Use <b>Verdict reasons</b> in Compare to filter original excerpts by topic or wording.</p>
 <p>Press <b>/</b> to focus search and <b>Esc</b> to dismiss a panel. Use the profile settings to compact the rows or sidebar.</p>
 <p>G-BA and HAS · ${fmtDate(asof)}.${marketsDate?' Five additional sources compiled · '+fmtDate(marketsDate)+'.':''} Excerpts keep their source language.</p>${btn('coverage','','View data coverage')}`);
}
const commands={
 ...economicsCommands,...historyCommands,...whyCommands,...facts.commands,...precedents.commands,...appraisal.commands,
 nav:navigate,explorer:()=>navigate('explore'),help,menu:toggleMenu,
 nice:()=>modal('NICE access is locked','<p>The current app excludes NICE records pending licensing. This preview also excludes them from search, comparison, screening and exports.</p>'+btn('dismiss','','Got it','primary')),
 prefs:()=>modal('Workspace preferences',`<p>Bookmarks, saved searches and comparison choices stay in this browser.</p>
 <label class="opt"><input type="checkbox" id="compact" ${compact?'checked':''}>Compact table rows</label>
 <label class="opt"><input type="checkbox" id="collapse" ${collapse?'checked':''}>Collapse the desktop sidebar</label>
 ${vault.unlocked?'<p class="info">Pilot access is unlocked in this browser.</p>'+btn('pilotlock','LockKeyhole','Lock pilot access','outline small'):''}
 <p><small>G-BA and HAS snapshot · ${fmtDate(asof)}${marketsDate?' · Additional sources · '+fmtDate(marketsDate):''}</small></p>${btn('dismiss','Check','Done','primary')}`),
 pilot:a=>vault.offer(a),pilotpassword:()=>vault.passwordForm(),pilotdemo:a=>vault.requestDemo(a),pilotlock:()=>vault.lock(),
 coverage:()=>{$('#modal').close();navigate('coverage')},
 quick:q=>doSearch(q,true),reset:()=>doSearch('',true),
 clear:()=>{if(query)doSearch('');else{$('#query').value='';$('.clear').hidden=true}$('#query').focus()},
 agency:v=>{body=v;main(true)},filters:()=>filterDialog(),years:()=>filterDialog(true),
 resetdialog:()=>{for(const el of $$('#filterform input'))el.checked=false;for(const el of $$('#filterform select'))el.value='';$('#formerr').textContent=''},
 resetfilters:()=>{filter=emptyFilters();main(true)},
 evswitch:v=>{filter[v]=!filter[v];page=1;main(true)},
 picoev:v=>{pico[v]=!pico[v];pico.page=1;drawReviews()},
 pickev:v=>{pickEv[v]=!pickEv[v];picker.redraw?.()},
 unfilter:(v,el)=>{const k=el.dataset.key;if(k==='years'){filter.from='';filter.to=''}else filter[k]=filter[k].filter(x=>x!==v);main(true)},
 page:v=>{page=+v;selected='';section='Overview';calc();renderTable();window.scrollTo({top:Math.max(0,$('#results').getBoundingClientRect().top+window.scrollY-83),behavior:'auto'})},
 select:selectRecord,expand:openTray,closedetail:exitPanel,closetray:exitPanel,retrydetail:drawDetail,
 lang:v=>{
  const [agency,value]=String(v).split('|');setLanguage(agency,value);
  if(value==='English')loadEnglishSummaries().then(()=>{if(view==='precedents')main()});
  if(view==='explore'){if(selected)drawDetail()}else main();
  toast(agency+' records in '+(value==='English'?'English (machine translation)':'the original '+(agency==='G-BA'?'German':'French')));
 },
 section:v=>{section=v;drawDetail()},more:(v,el)=>{
   const block=el.previousElementSibling;block.hidden=!block.hidden;block.previousElementSibling.hidden=!block.hidden;el.textContent=block.hidden?'Read more':'Show less';
 },
 bookmark:saveRecord,compareone:v=>{toggleCheck(v);if(check.includes(v))toast('Added to Compare · '+check.length+' of 4')},
 removecompare:toggleCheck,
 clearcompare:()=>{check=[];resetReasons();compareFocus='Verdict reasons';refreshChecks();if(view==='compare')main()},
 comparetab:v=>{compareFocus=v;main()},compareload:()=>main(),addrecord:picker,
 addpick:v=>{$('#modal').close();toggleCheck(v)},
 openrecord:v=>appraisal.open(v),
 openecon:v=>{selected=v;section='Economics';openTray()},
 savequery:()=>modal('Save search',`<form id="saveform"><label>Search name<input type="text" name="title" autofocus required maxlength="90" value="${esc(query||'All appraisals')}"></label><p class="info">${num(visible.length)} records · ${body==='All'?'Both agencies':body} · ${countFilters()} filters</p>${footer('Save search')}</form>`),
 savedtab:v=>{savedTab=v;main(true)},savedclear:()=>{savedQ='';main(true)},
 opensaved:v=>{const it=queries[+v];if(it.q.trim()&&it.q.trim()!==query&&!quota.take('explore',it.q.trim()))return;query=it.q;body=vault.locked(it.body)?'All':it.body;sort=it.sort;filter={...emptyFilters(),...structuredClone(it.filter)};navigate('explore')},
 deletequery:v=>{queries.splice(+v,1);save('searches',queries);main()},
 dismiss:()=>$('#modal').close(),
 quotago:v=>{$('#modal').close();navigate(quota.viewOf(v))},
 quotalast:()=>{$('#modal').close();showLast()},export:()=>exportDialog(),
 lineexport:id=>lineExport(byId.get(id)),evexport:id=>evidenceExport(byId.get(id)),
 picoexample:()=>{pico={...pico,p:'EGFR-mutated NSCLC, first line, vs platinum-based chemotherapy',i:'',c:'',o:'',list:[],hits:null,match:null,read:null,decisions:{},level:'All',lookup:'All',page:1};picoView()},
 picoreset:()=>{pico={p:'',i:'',c:'',o:'',list:[],hits:null,match:null,read:null,decisions:{},level:'All',lookup:'All',page:1};picoView()},
 picopage:v=>{pico.page=+v;drawReviews();$('#reviews').scrollIntoView({block:'start'})},
 picoexport:()=>picoExport(),
 clearmolecules:()=>{pico.list=[];pico.rows=[];$('#batchtext').value='';$('#batchfile').value='';$('#filemsg').textContent=''},
 listreport:()=>listReport()
};
document.addEventListener('dblclick',ev=>{
 const tr=ev.target.closest('[data-row]');
 if(tr&&!ev.target.closest('a,input,.checkcell,.markcell')){ev.preventDefault();appraisal.open(tr.dataset.row)}
});
document.addEventListener('click',ev=>{
 if(ev.target===$('#modal')){
  const t=ev.target.getBoundingClientRect();if(ev.clientX<t.left||ev.clientX>t.right||ev.clientY<t.top||ev.clientY>t.bottom)ev.target.close();return
 }
 const el=ev.target.closest('[data-act]');
 if(el){const fn=commands[el.dataset.act];if(fn)fn(el.dataset.val,el);return}
 if(ev.target.closest('button,a,input,select,summary,details,label,.checkcell'))return;
 const tr=ev.target.closest('[data-row]');if(tr)selectRecord(tr.dataset.row);
});
document.addEventListener('input',ev=>{
 if(ev.target.closest('#pcform'))$('.pc-change').hidden=false;
});
document.addEventListener('change',async ev=>{
 if(ev.target.matches('#pcform [name=strict],#pcform [name=years]')){precedents.submit(new FormData($('#pcform')));return}
 const el=ev.target;
 if(el.dataset.appick){appraisal.change(el);return}
 if(el.dataset.pick){toggleCheck(el.dataset.pick);return}
 if(el.dataset.review){pico.decisions[el.dataset.review]=el.value;updateReviewCounts();if(pico.lookup!=='All')drawReviews();return}
 if(el.id==='sort'){sort=el.value;main(true)}
 if(el.id==='compact'){compact=el.checked;save('compact',compact);sidebar()}
 if(el.id==='collapse'){collapse=el.checked;save('collapse',collapse);sidebar()}
 if(el.id==='reviewfilter'){pico.lookup=el.value;pico.page=1;drawReviews()}
 if(el.id==='levelfilter'){pico.level=el.value;pico.page=1;drawReviews()}
 if(el.id==='batchfile'&&el.files?.length)await importList(el.files[0]);
});
document.addEventListener('submit',ev=>{
 ev.preventDefault();const form=ev.target,data=new FormData(form);
 if(form.id==='pcform'){precedents.submit(data);return}
 if(form.id==='searchform')doSearch($('#query').value);
 if(form.id==='saveform'){
  const label=data.get('title').trim();if(!label)return;
  queries.unshift({label,q:query,sort,filter:structuredClone(filter),body});save('searches',queries);$('#modal').close();sidebar();toast('Search saved');
 }
 if(form.id==='filterform'){
  const from=data.get('from'),to=data.get('to');
  if(from&&to&&from>to){$('#formerr').textContent='The start year must be earlier than or equal to the end year.';return}
  filter.from=from;filter.to=to;
  if(form.dataset.mode!=='years')for(const k of ['kind','procedure','evidence','outcome'])filter[k]=data.getAll(k);
  $('#modal').close();doSearch($('#query').value);
 }
 if(form.id==='exportform'){const fmt=data.get('format'),scope=data.get('scope');$('#modal').close();downloadResults(fmt,scope)}
 if(form.id==='picoform')screen(data);
 if(form.id==='pilotform'){
  const button=$('button[type=submit]',form);button.disabled=true;$('#piloterr').textContent='Checking…';
  vault.unlock(data.get('password')||'',!!data.get('remember')).then(rows=>{$('#modal').close();addRecords(rows);toast('Pilot access unlocked: '+num(rows.length)+' more records')})
   .catch(e=>{button.disabled=false;$('#piloterr').textContent=e.message||'That password does not open pilot access.'});
 }
 if(form.id==='demoform')vault.requestDemo(form.dataset.agency,(data.get('email')||'').trim());
});
document.addEventListener('keydown',ev=>{
 if($('#modal').open)return;
 if(ev.key==='Escape'){
   if(wide)exitPanel();else if(document.body.classList.contains('menuopen'))toggleMenu();else if(view==='record')appraisal.back();else if($('#detail')&&!mobile()&&selected)exitPanel();
 }
 if(ev.key==='/'&&!ev.ctrlKey&&!ev.metaKey&&!wide&&!ev.target.closest('input,select,textarea')&&$('#query')){ev.preventDefault();$('#query').focus();$('#query').select()}
});
matchMedia('(max-width:1050px)').addEventListener('change',()=>{if($('#results')&&!wide&&!(view==='saved'&&savedTab!=='Appraisals')){calc();renderTable()}});
matchMedia('(max-width:760px)').addEventListener('change',()=>{document.body.classList.remove('menuopen');$('#side').inert=phone()});
async function start(){
 try{
  // The data loads while a first-time visitor signs in (public site only).
  const [catalog]=await Promise.all([unpack('catalog'),loadEconomics().catch(e=>console.warn('Economics unavailable',e)),window.emanicaGate?.ready]);meta=catalog.stats;asof=catalog.asof;marketsDate=catalog.marketsDate||'';
  if(Object.values(languages).includes('English'))loadEnglishSummaries();
  all=catalog.rows.map(prepare);byId=new Map(all.map(r=>[r.id,r]));
  addRecords(await vault.setup(catalog).catch(e=>{console.warn('Pilot access unavailable',e);return []}),false);
  check=check.filter(k=>byId.has(k)).slice(0,4);saved=saved.filter(k=>byId.has(k));$('#side').inert=phone();
  routeFromLink();
 }catch(e){
  console.error(e);
  $('#main').innerHTML=empty('Database','The index could not be opened',STATIC?'Refresh the page in a current browser to try again.':'Refresh in a current browser to load the local database.','reload','Reload');
  commands.reload=()=>location.reload();
 }
}
function routeFromLink(){
 const [dest,...ids]=location.hash.slice(1).split('/');
 if(view==='record'&&appraisal.hasPrev()&&dest!=='appraisal')return appraisal.back(true);
 if(dest==='precedents'){view='precedents';main(true);return}
 if(dest==='meaning-check'){main();meaningCheck();return}
 if(dest==='appraisal'&&ids[0]){try{ids[0]=decodeURIComponent(ids[0])}catch{}}
 if(dest==='appraisal'&&byId.has(ids[0])){
  return appraisal.open(ids[0],null,false,true)
 }
 if(dest==='ceesp'&&econ.opinions[ids[0]])return showStudy(ids[0]);
 if(dest==='history'&&ids[0]){try{return selectHistory(decodeURIComponent(ids[0]).slice(0,100))}catch{}}
 if(dest==='compare'&&ids.length&&ids.every(id=>byId.has(id))){
  check=[...new Set(ids)].slice(0,4);navigate('compare');return
 }
 main();
}
window.addEventListener('hashchange',routeFromLink);
// Enter sends the PICO question; Shift+Enter starts a new line.
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.target.matches?.('#picoform textarea[name=p]')){e.preventDefault();e.target.form.requestSubmit()}});
start();

