'use strict'
const $=s=>document.querySelector(s), el=id=>document.getElementById(id)
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const icon=(k,n=18)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${glyphs[k]||''}</svg>`
const n=v=>Number(v).toLocaleString('en-GB',{maximumFractionDigits:8})
const date=v=>String(v||'').includes('\n')?String(v).trim().split(/\s+/).map(date).join(' / '):/^\d{4}-\d\d-\d\d$/.test(v||'')?new Date(v+'T12:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}):v||'—'
const opt=(v,label,sel)=>`<option value="${esc(v)}" ${sel===v?'selected':''}>${esc(label)}</option>`
const button=(a,i,t,css='',v='')=>`<button type="button" class="${css}" data-do="${a}" data-v="${esc(v)}" ${t?'':'aria-label="'+esc(a)+'"'}>${i?icon(i):''}${esc(t)}</button>`
const labels={be_prices:'INAMI-RIZIV prices',inami_code:'INAMI code',record_kind:'Record type',decision_raw:'Source text',date_basis:'Date basis',appraisals:'Records',documents:'Source documents',has_detail_header:'HAS economic opinions',gba_detail_header:'G-BA cost records',gba_detail_annual:'G-BA annual cost lines',has_detail_model_result:'HAS model results',has_detail_icer:'HAS ICERs',gba_detail_packs:'G-BA pack prices and rebates',has_detail_cost_by_arm:'HAS costs by arm',gba_detail_sources:'G-BA cost sources',has_public_prices:'HAS public pack prices',has_price_links:'HAS appraisal to pack links',gba_detail_populations:'G-BA populations',gba_subgroups:'G-BA subgroups',has_ratings:'HAS ratings',gba_treatment_costs:'G-BA treatment costs',has_economic_pages:'HAS economic pages',gba_decision_passages:'G-BA decision passages',source_url:'Source URL',document_page:'PDF page',appraisal_id:'Appraisal ID',generic_name:'Generic name',decision_simple:'Outcome or status',brand_name:'Brand name',decision_date:'Decision date',hand:'Hand-coded (1 or 0)',rebate_130:'Pharmacy rebate (§130)',rebate_130a:'Manufacturer rebate (§130a)',before:'Before rebates',after:'After rebates',qaly_a:'QALYs, treatment',qaly_b:'QALYs, comparator',ly_a:'Life years, treatment',ly_b:'Life years, comparator',use:'Analysis role',check:'Verification',table:'Source table',source_row:'Original row',price_id:'Price ID',price_date:'Price date'}
const title=k=>labels[k]||k.replace(/_detail_/g,'_').replaceAll('_',' ').replace(/^\w/,c=>c.toUpperCase()).replace(/\b(gba|has|smr|asmr|icer|qaly|cip13|cis|url|id|eur|atc|ht|ttc|ly)\b/gi,t=>t.toLowerCase()==='gba'?'G-BA':t.toUpperCase())
const drawer=el('drawer'),main=el('main'),notice=el('notice')
const tabs=[['home','Database','Appraisals'],['tables','Table2','Tables'],['sql','ListFilter','SQL queries'],['log','History','Change history'],['backup','Archive','Backups']]
let meta,view='home',table='appraisals',filter={},page=1,selected,editing,dirty=false,serial=0,searchTimer,busy=false
const templates=[
 ['Records by agency',`SELECT agency, rows, guidance_ids, detailed_rows, listings, provisional
FROM coverage_by_agency
ORDER BY rows DESC`],
 ['Find a medicine across agencies',`SELECT agency, appraisal_id, medicine, generic_name,
       record_kind, record_date, date_basis, decision_simple, source_url
FROM search_catalog
WHERE row_id IN (
  SELECT rowid FROM appraisals_fts
  WHERE appraisals_fts MATCH 'abemaciclib*'
)
ORDER BY record_date DESC, agency`],
 ['Coverage by record type',`SELECT agency, record_kind, records, earliest, latest
FROM coverage_by_type
ORDER BY agency, record_kind`],
 ['Enhertu across sources',`SELECT agency, appraisal_id, record_kind, medicine,
       record_date, date_basis, decision_simple, source_url
FROM search_catalog
WHERE row_id IN (SELECT rowid FROM appraisals_fts
                 WHERE appraisals_fts MATCH 'enhertu')
ORDER BY agency, record_date DESC`],
 ['Spain · clinical and funding reports',`SELECT agency, appraisal_id, record_date, medicine,
       record_kind, indication, source_url
FROM appraisal_catalog
WHERE agency IN ('AEMPS','MoH-ES')
ORDER BY record_date DESC LIMIT 100`],
 ['Spain · provisional CIPM items',`SELECT appraisal_id, record_date, brand_name, generic_name,
       decision_simple, source_locator, official_source_url
FROM spain_proposals
WHERE lower(brand_name) LIKE '%enhertu%'
ORDER BY record_date DESC`],
 ['Italy · innovation assessments',`SELECT appraisal_id, brand_name, indication, decision_simple,
       therapeutic_need, added_benefit_assessment, evidence_grade,
       record_date, date_basis, source_locator, official_source_url
FROM aifa_appraisals ORDER BY record_date DESC`],
 ['Netherlands · reimbursement advice',`SELECT appraisal_id, brand_name, generic_name, record_date,
       assessment_type, decision_simple, decision_raw,
       official_source_url
FROM zin_appraisals ORDER BY record_date DESC`],
 ['Poland · AOTMiT recommendations',`SELECT appraisal_id, drug_name, generic_name, record_date, date_basis, decision_simple, indication, resolution_source_url FROM aotmit_appraisals ORDER BY record_date DESC LIMIT 100`],
 ['Portugal · INFARMED funding decisions',`SELECT appraisal_id, brand_name, generic_name, decision_raw, record_date, indication, resolution_source_url FROM infarmed_appraisals ORDER BY record_date DESC LIMIT 100`],
 ['Denmark · Medicinrådet recommendations',`SELECT appraisal_id, drug_name, generic_name, decision_raw, record_date, indication, official_source_url FROM medicinraadet_appraisals ORDER BY record_date DESC LIMIT 100`],
 ['Pilot evidence · ICERs from the documents',`SELECT agency, appraisal_id, name, population, arm, comparator, value, unit, ci, view, page,
       document_type, document_url, state
FROM market_evidence WHERE field = 'icer' AND value <> ''
ORDER BY agency, appraisal_id, seq`],
 ['Belgium · INAMI-RIZIV access decisions',`SELECT appraisal_id, drug_name, record_date, indication,
       assessment_type, decision_simple, official_source_url
FROM be_access_decisions ORDER BY record_date DESC`],
 ['Belgium · prices and conditions',`SELECT appraisal_id, brand_name, inami_code, setting,
       pack_fr, public_eur, base_eur, price_date, register_date,
       paragraph_preview, conditions_url, source_url
FROM be_reimbursement
WHERE brand_name LIKE '%ENHERTU%'
ORDER BY appraisal_id, inami_code, delivery_code`],
 ['HAS model results and QALYs',`SELECT appraisal_id, name, "use", analysis, treatment_a,
       comparator_b, cost_a, cost_b, qaly_a, qaly_b,
       delta_qaly, icer_qaly, page, "table", url
FROM ceesp_results
WHERE appraisal_id = 'CT-19944'
ORDER BY row_id`],
 ['German costs and comparators',`SELECT appraisal_id, medicine, resolution, arm, "group",
       item, "option", period, low, high, page
FROM german_annual_costs
WHERE appraisal_id = 'D-490'
ORDER BY resolution, "group", arm, row_id`],
 ['Pack prices and statutory rebates',`SELECT appraisal_id, resolution, arm, product, presentation,
       "before", rebate_130, rebate_130a, "after", page
FROM gba_detail_packs
WHERE appraisal_id = 'D-155'
ORDER BY page, arm, row_id`],
 ['HAS public prices by date',`SELECT appraisal_id, medicine_name, pack_description,
       medicine_price_eur, public_price_including_fee_eur,
       dispensing_fee_eur, price_snapshot_date, price_timing,
       source_url
FROM pack_prices
WHERE appraisal_id = 'CT-392'
ORDER BY price_snapshot_date DESC`],
 ['Compare published decision passages',`SELECT appraisal_id, section, document_page, source_text,
       source_url || '#page=' || document_page AS page_link
FROM gba_decision_passages
WHERE appraisal_id IN ('D-490','D-155')
ORDER BY appraisal_id, document_page, part`],
 ['Shared NICE references',`SELECT appraisal_id, count(*) AS entries,
       group_concat(DISTINCT drug_name) AS medicines
FROM appraisals
WHERE agency = 'NICE'
GROUP BY appraisal_id
HAVING count(*) > 1
ORDER BY entries DESC`],
 ['Source-link exceptions',`SELECT a.appraisal_id, a.brand_name, i.source_row, i.detail,
       a.official_source_url
FROM import_issues i
JOIN appraisals a ON a.source_row=i.source_row
WHERE a.agency='HAS' AND i.sheet='HAS_Recent'
ORDER BY i.source_row`]
]
function status(message='',error=false){
 notice.hidden=!message;notice.className=error?'bad':'';notice.textContent=message
}
async function api(name,data=null){
 const reply=await fetch('/api/'+name,data?{method:'POST',headers:{'Content-Type':'application/json','X-Emanica':meta.token},body:JSON.stringify(data)}:{})
 const body=await reply.json()
 if(!reply.ok)throw Error(body.error||'Request failed')
 return body
}
const params=q=>new URLSearchParams(q).toString()
const agencyName=a=>meta.markets[a]?meta.markets[a][1]+' · '+meta.markets[a][0]:a
const agencyTag=a=>`<span class="badge ${a==='G-BA'?'de':a==='NICE'?'uk':''}">${esc(a)}</span>`
function intro(h,p,acts=''){return `<div class="intro row spread"><div><h1>${esc(h)}</h1><p>${esc(p)}</p></div><div class="actions">${acts}</div></div>`}
function stats(){
 const sum=k=>meta.counts.reduce((v,r)=>v+r[k],0)
 return '<div class="stats">'+[['Searchable records',sum('rows'),'Layers'],['Distinct IDs',sum('guidance_ids'),'FileCheck2'],['Document links',meta.tables.documents.count,'BookOpen'],['Detailed economics',sum('detailed_rows'),'ChartColumn']].map(([label,total,i])=>`<div class="card stat"><small>${label}</small><b>${n(total)}</b><i>${icon(i,19)}</i></div>`).join('')+'</div>'
}
function mount(){
 clearTimeout(searchTimer);++serial
 el('tools').innerHTML=tabs.map(([key,i,t])=>button('nav',i,t,key===view?'on':'',key)).join('')
 if(view==='sql')return workspace()
 if(view==='backup')return backups()
 if(view==='log'){
   main.innerHTML=intro('Change history','Every saved field change includes the previous value, new value and reason.')+'<div class="card" id="results"></div>'
 }else{
   const home=view==='home',ft=meta.tables[table]
   const text=home?'Search eight sources. Filter by record type to separate assessments, funding proposals and reimbursement listings.':'Inspect and update individual evidence records, cost lines and source links.'
   const linked=filter.appraisal_id||filter.price_id
   const picks=['documents','be_prices','gba_subgroups','has_ratings','gba_treatment_costs','gba_decision_passages','economic_findings','has_economic_pages','has_public_prices','has_price_links','has_detail_model_result','has_detail_icer','gba_detail_annual','gba_detail_packs']
   const available=[...new Set([...picks,...Object.keys(meta.tables)])].filter(a=>a!=='appraisals')
   const years=Array.from({length:Math.max(new Date().getFullYear(),Number(meta.asof.slice(0,4)))-1998},(_,i)=>String(Math.max(new Date().getFullYear(),Number(meta.asof.slice(0,4)))+1-i))
   main.innerHTML=intro(home?'Appraisal database':'Evidence tables',text,button('add','Plus',home?'Add appraisal':'Add row','primary'))+(home?stats():'')+`<div class="card">
   <form class="search" id="find">
    ${home?'':'<select id="table" aria-label="Table">'+available.map(t=>opt(t,title(t),table)).join('')+'</select>'}
    <div class="control">${icon('Search',19)}<input id="query" type="search" autocomplete="off" aria-label="Search records" placeholder="${home?'Medicine, indication or appraisal ID':ft.fts?'Search text or ID':'Search this table'}" value="${esc(filter.q)}"></div>
    ${home?`<select id="agency" aria-label="Agency">${opt('','All agencies',filter.agency)}${meta.counts.map(o=>opt(o.agency,agencyName(o.agency)+' ('+n(o.rows)+')',filter.agency)).join('')}</select>
    <select id="kind" aria-label="Record type">${opt('','All record types',filter.kind)}${meta.kinds.map(k=>opt(k,k,filter.kind)).join('')}</select>
    <select id="year" aria-label="Year">${opt('','All years',filter.year)}${years.map(y=>opt(y,y,filter.year)).join('')}</select>
    <label><input type="checkbox" id="detailed" ${filter.detailed?'checked':''}>Detailed economics</label>`:''}
    <button class="primary" type="submit">Search</button>
   </form>
   ${linked?`<div class="caption"><span>Linked to <strong>${esc(linked)}</strong></span>${button('unlink','X','Show full table','quiet')}</div>`:''}
   <div id="results"></div></div>`
   el('find').onsubmit=e=>{e.preventDefault();clearTimeout(searchTimer);find()}
   el('query').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(find,210)}
   for(const id of ['agency','kind','year','detailed'])if(el(id))el(id).onchange=find
   if(!home)el('table').onchange=e=>navigate('tables',e.target.value)
 }
 load()
}
function navigate(name,t='appraisals',f={}){
 status();view=name;table=name==='tables'&&t==='appraisals'?'documents':t;filter=f;page=1;mount();window.scrollTo(0,0)
}
function find(){
 filter.q=el('query').value.trim()
 if(view==='home'){filter.agency=el('agency').value;filter.kind=el('kind').value;filter.year=el('year').value;filter.detailed=el('detailed').checked?'1':''}
 page=1;load()
}
function pager(r){
 const start=(r.page-1)*r.size,end=Math.min(r.total,start+r.size)
 return `<div class="pagination"><span>${n(start+1)}–${n(end)} of ${n(r.total)}</span><div class="actions"><button data-do="prev" ${page<=1?'disabled':''}>${icon('ChevronLeft',16)} Previous</button><button data-do="next" ${end>=r.total?'disabled':''}>Next ${icon('ChevronRight',16)}</button></div></div>`
}
const empty=(head,body)=>`<div class="empty">${icon('FolderSearch',32)}<h2>${esc(head)}</h2><p>${esc(body)}</p></div>`
const source=v=>/^https?:\/\/[^\s]+$/i.test(v||'')?`<a href="${esc(v)}" target="_blank" rel="noopener noreferrer">Open source ${icon('ExternalLink',14)}</a>`:esc(v??'—')
function appraisalTable(rows){
 return `<div class="scroll"><table class="tablelist"><thead><tr><th>Medicine</th><th>Agency</th><th class="ind">Indication</th><th class="dec">Outcome / status</th><th class="smallcell date">Date</th><th class="statuscell">Sources</th><th class="arrow"></th></tr></thead><tbody>`+rows.map(r=>`<tr data-open="${r.row_id}"><td class="meds"><strong class="clamp">${esc(r.medicine||r.appraisal_id)}</strong><small class="clamp">${esc(r.generic_name||'')}</small></td>
 <td class="smallcell">${agencyTag(r.agency)}<br>${button('open','',r.appraisal_id,'open',r.row_id)}</td>
 <td class="ind"><span class="clamp">${esc(r.indication||'—')}</span></td><td class="dec"><span class="clamp">${esc(r.decision_simple||'—')}</span>${meta.markets[r.agency]?'<small>'+esc(r.record_kind)+'</small>':''}</td>
 <td class="smallcell date">${esc(date(r.record_date||r.decision_year))}${r.record_date&&meta.markets[r.agency]?'<small>'+esc(r.date_basis)+'</small>':''}</td>
 <td class="statuscell">${n(r.documents)}${r.detailed?'<small style="color:var(--teal)">Economics</small>':''}</td><td class="arrow">${icon('ChevronRight',16)}</td></tr>`).join('')+'</tbody></table></div>'
}
function raw(headers,rows,openable=false){
 return `<div class="scroll"><table class="raw"><thead><tr>${headers.map(k=>'<th>'+esc(openable?title(k):k)+'</th>').join('')}</tr></thead><tbody>`+rows.map(row=>`<tr ${openable?'data-open="'+row[0]+'"':''}>${row.map((v,i)=>`<td>${i===0&&openable?button('open','Pencil','#'+v,'open',v):`<div class="${String(v||'').length>30?'widecell':'narrowcell'} ${openable?'clamp':''}">${source(v)}</div>`}</td>`).join('')}</tr>`).join('')+'</tbody></table></div>'
}
function historyTable(rows){
 return '<div class="scroll"><table><thead><tr><th>When</th><th>Table and record</th><th>Field</th><th>Before</th><th>After</th><th>Reason</th></tr></thead><tbody>'+rows.map(r=>`<tr><td>${esc(new Date(r.changed_at).toLocaleString('en-GB'))}</td><td>${esc(title(r.table_name))}<br>${button('logged','',r.appraisal_id||'#'+r.row_id,'open',r.table_name+':'+r.row_id)}</td><td>${r.field_name?esc(title(r.field_name)):'New row'}</td><td><div class="clamp">${esc(r.before_value??'—')}</div></td><td><div class="clamp">${esc(r.after_value??'—')}</div></td><td>${esc(r.reason||'Direct database edit')}</td></tr>`).join('')+'</tbody></table></div>'
}
async function load(){
 const run=++serial,log=view==='log'
 try{
  const result=await api(log?'changes?page='+page:'browse?'+params({table,...filter,page}))
  if(run!==serial)return
  const r=result.rows
  const caption=`<div class="caption"><span><strong>${n(result.total)} ${log?'changes':result.total===1?'record':'records'}</strong>${log?'':view==='home'?' &nbsp; Select a row to view or edit.':' &nbsp; '+esc(table)}</span>${!log&&Object.values(filter).some(Boolean)?button('reset','RotateCcw','Clear filters','quiet'):''}</div>`
  el('results').innerHTML=(log?'':caption)+(r.length?(log?historyTable(r):view==='home'?appraisalTable(r):raw(Object.keys(r[0]),r.map(Object.values),true))+pager(result):log?empty('No edits yet','New records and changes will appear here.'):empty('No matches','Try a shorter search or clear the filters.'))
 }catch(e){if(run===serial)el('results').innerHTML=empty('Could not run the search',e.message)}
}
function workspace(){
 main.innerHTML=intro('SQL queries','Run a read-only query or start with an example. Stored records stay unchanged.')+`<div class="split">
 <div class="card pad stack">
 <label for="preset">Examples</label><select id="preset">${templates.map(([t],i)=>opt(i,t,0)).join('')}</select>
 <textarea id="sql" spellcheck="false" aria-label="SQL statement">${esc(templates[0][1])}</textarea>
 <div class="row spread"><small>Ctrl / ⌘ + Enter to run</small>${button('run','ListFilter','Run query','primary')}</div>
 </div>
 <div class="card fields"><h3 style="padding:16px 0 10px">Tables and views</h3><div class="schema">${Object.entries(meta.tables).map(([k,v])=>`<details><summary>${esc(k)}</summary>${Object.entries(v.fields).map(([key,type])=>`<span>${esc(key)} · ${type==='BLOB'?'Mixed':type.toLowerCase()}</span>`).join('')}</details>`).join('')}${[...meta.views,'changes','import_log','import_issues'].map(k=>`<details><summary>${esc(k)}</summary>${button('view','','Preview rows','quiet',k)}</details>`).join('')}</div></div></div><div id="result" class="card gap"></div>`
 el('preset').onchange=()=>{el('sql').value=templates[Number(el('preset').value)][1];runQuery()}
 el('sql').onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();runQuery()}}
 runQuery()
}
async function runQuery(){
 const run=++serial
 el('result').innerHTML='<div class="pad">Running query…</div>'
 try{
  const r=await api('query',{sql:el('sql').value})
  if(run!==serial)return
  el('result').innerHTML=`<div class="pad"><h3>${r.more?'First ':''}${n(r.rows.length)} ${r.rows.length===1?'row':'rows'}</h3><small>Results show up to 500 rows and 3,000 characters per cell.</small></div>`+raw(r.columns,r.rows)
 }catch(e){if(run===serial)el('result').innerHTML=empty('Check your query',e.message)}
}
function backups(){
 main.innerHTML=intro('Backups','Keep a recoverable copy before a major update.')+`<div class="card pad stack">
 <h2>Save a database snapshot</h2><p>Create a dated SQLite file in the backups folder beside the working database. Each backup includes linked evidence, prices and change history.</p>
 <div class="row">${button('copy','Archive','Create backup','primary')}</div>
 <div role="status" id="backed"></div>
 <h3>Restore a copy</h3><p>Close the server and any other program using the database. Keep the current file in a separate folder. Copy the chosen backup into the application folder as <b>emanica.db</b> and restart the app.</p>
 <div class="note"><b>Import record</b><p>The original snapshot dates to ${date(meta.asof)}. The first expansion was compiled on ${date(meta.markets_asof)}.${meta.three_markets_asof?' Poland, Portugal and Denmark were added on '+date(meta.three_markets_asof)+'.':''} ${n(meta.issues)} original Excel link labels showed errors. The source URLs are stored separately. See the source-link query for details.</p></div></div>`
}
function showDrawer(html){
 drawer.innerHTML=html
 if(!drawer.open)drawer.showModal()
 drawer.scrollTop=0
}
function panelTop(k,t,edit=false){
 return `<div class="top"><div class="row spread"><div><span class="tagline">${esc(k)}</span><h2 id="drawer-title">${esc(t)}</h2></div><div class="actions">${edit?'':button('edit','Pencil','Edit','primary')}${button('Close','X','','round')}</div></div></div>`
}
function closeDrawer(){
 if(busy||dirty&&!confirm('Discard unsaved edits?'))return
 dirty=false;drawer.close();editing=null
}
drawer.oncancel=e=>{e.preventDefault();closeDrawer()}
const fieldsFor=(t,a)=>t==='appraisals'?meta.agency[a]:Object.keys(meta.tables[t].fields)
const suppress=['row_id','source_row','open_source','search_blob']
const preferred=['agency','appraisal_id','drug_name','brand_name','generic_name','record_kind','assessment_type','indication','decision_simple','date_basis','decision_date','publication_date','procedure_start_date','source_locator','official_source_url','year','comparator_therapy','comparator','official_source_url','url','source_url','patient_population','therapeutic_area','smr_rating','asmr_rating']
const order=keys=>[...new Set([...preferred.filter(k=>keys.includes(k)),...keys])].filter(k=>!suppress.includes(k))
async function openItem(t,id){
 const data=await api('item?'+params({table:t,id}))
 selected={...data,table:t};editing=null;dirty=false
 const r=data.row,ref=r.appraisal_id
 const link=ref&&data.agency!=='NICE'?`<a class="button" href="/explorer#appraisal/${encodeURIComponent(ref)}">${icon('Compass')} Open appraisal</a>`:''
 const linked=Object.entries(data.links)
 const info=order(fieldsFor(t,data.agency)).filter(k=>r[k]!==null&&r[k]!=='')
 const caption=t==='appraisals'?String(r.brand_name||r.drug_name||ref).slice(0,100)+(String(r.brand_name||r.drug_name||ref).length>100?'…':''):title(t)
 const related=t!=='appraisals'&&ref?button('ref','Layers','Appraisal','',ref):''
 showDrawer(panelTop((data.agency||title(t))+'  /  '+(ref||'Row '+id),caption)+`<div class="section card">
 <div class="actions">${related}${link}${r.price_id&&t==='has_price_links'?button('price','ReceiptEuro','Pack price','',r.price_id):''}${t==='has_public_prices'?button('products','Layers','Linked appraisals','',r.price_id):''}
 <small>Row ${r.row_id}${r.source_row?' · Imported row '+r.source_row:''}</small></div>
 ${linked.length?`<div class="links">${linked.map(([name,num])=>`<button data-do="link" data-v="${name}">${esc(title(name))} <b>${n(num)}</b></button>`).join('')}</div>`:''}</div>
 <div class="section card"><dl>${info.map(k=>`<div class="kv"><dt>${esc(title(k))}</dt><dd>${source(r[k])}</dd></div>`).join('')}</dl></div>`)
}
function startEdit(add){
 const t=add?table:selected.table
 const base=add?{}:selected.row
 const a=add?(filter.agency||'G-BA'):selected.agency
 editing={add,table:t,base,agency:a}
 dirty=false
 showDrawer(panelTop(add?'New entry':('Row '+base.row_id+' / '+(base.appraisal_id||title(t))),add?(t==='appraisals'?'Add appraisal':'Add row'):'Edit '+(t==='appraisals'?'appraisal':title(t)),true)+`<form id="editForm" class="edit">
 <div class="card section stack"><p>${esc(title(t))}. Required fields are marked with an asterisk. A blank field stores a missing value.</p>
 ${add&&t==='appraisals'?'<label>Agency *<select name="agency" id="newAgency">'+Object.keys(meta.agency).map(z=>opt(z,agencyName(z),a)).join('')+'</select></label>':''}
 <div class="stack" id="inputs"></div><label>Source or reason for the change *<input id="reason" required maxlength="500" placeholder="For example, corrected against the opinion, p. 7"></label>
 </div>
 <div class="stick"><div hidden class="error" id="formError" role="alert"></div>
 <div class="row spread">${button('Close','','Cancel')}<button id="commit" type="submit" class="primary">${icon('Check')} ${add?'Add record':'Save changes'}</button></div></div>
 </form>`)
 drawInputs()
 if(el('newAgency'))el('newAgency').onchange=e=>{
   if(dirty&&Array.from(el('inputs').querySelectorAll('input,textarea')).some(x=>x.value)&&!confirm('Clear the current fields and switch agencies?')){e.target.value=editing.agency;return}
   editing.agency=e.target.value;drawInputs()
 }
 el('editForm').oninput=()=>{dirty=true}
 el('editForm').onsubmit=commit
}
function drawInputs(){
 const {table:t,add,base,agency}=editing,c=meta.tables[t]
 const market=t==='appraisals'&&meta.markets[agency]
 const names=order(fieldsFor(t,agency)).filter(k=>k!=='agency'&&(add||!['appraisal_id','institution','price_id'].includes(k)))
 function field(k){
  const type=c.fields[k],v=base[k]??(add?filter[k]??'':''),num=['REAL','INTEGER'].includes(type)
  const required=c.required.includes(k)||(market&&['official_source_url','record_kind'].includes(k))
  const props=`name="${k}" ${required?'required':''}`
  let box=''
  if(market&&k==='date_basis')box=`<select ${props}>${['','Decision','Advice','Publication','Gazette','Meeting','Register date','Effective from','Innovation starts','Year'].map(z=>opt(z,z||'Select date basis',v)).join('')}</select>`
  else if(market&&k==='record_kind')box=`<input ${props} list="kinds" value="${esc(v)}"><datalist id="kinds">${meta.kinds.filter(z=>z!=='Original appraisal').map(z=>opt(z,z,v)).join('')}</datalist>`
  else if(k==='institution')box=`<select ${props}>${Object.keys(meta.agency).map(a=>opt(a,a,t==='economic_findings'?'HAS':agency)).join('')}</select>`
  else if(!num&&(/indication|reason|quote|note|passage|population|context|source_text|source_line|decision_raw/.test(k)||String(v).length>100||String(v).includes('\n')))box=`<textarea ${props} rows="${String(v).length>200?5:3}">${esc(v)}</textarea>`
  else box=`<input ${props} type="${num?'number':'text'}" ${num?'step="'+(type==='INTEGER'?'1':'any')+'"':''} value="${esc(v)}">`
  return `<label>${esc(title(k))}${required?' <span class="req">*</span>':''}${box}</label>`
 }
 let primary=names.filter((k,i)=>c.required.includes(k)||i<(t==='appraisals'?12:9)||(!add&&base[k]!=null))
 const rest=names.filter(k=>!primary.includes(k))
 el('inputs').innerHTML=(market?'<p>Use an ID starting with '+esc(market[2])+' and an official agency link. See MARKETS.md for date fields.</p>':'')+primary.map(field).join('')+(rest.length?`<details><summary>More fields (${rest.length})</summary><div class="stack">${rest.map(field).join('')}</div></details>`:'')
}
async function commit(ev){
 ev.preventDefault()
 if(busy)return
 const form=ev.currentTarget,submit=el('commit'),err=el('formError')
 const {base,table:t,add}=editing
 const fields={}
 for(const [k,v] of new FormData(form)){
   if(!add&&form.elements.namedItem(k)?.value===form.elements.namedItem(k)?.defaultValue)continue
   const old=String(base[k]??'').replaceAll('\r\n','\n').replaceAll('\r','\n')
   if((add&&v!=='')||(!add&&v!==old))fields[k]=v||null
 }
 if(!Object.keys(fields).length){err.textContent='No fields have changed.';err.hidden=false;return}
 const reason=el('reason').value.trim()
 busy=true;submit.disabled=true
 let saved
 try{
   saved=await api('save',{table:t,row_id:base.row_id||null,fields,reason,version:add?0:selected.version})
 }catch(e){err.hidden=false;err.textContent=e.message;return}
 finally{busy=false;submit.disabled=false}
 dirty=false;drawer.close()
 status('Saved to the local database.')
 try{meta=await api('meta');mount();await openItem(t,saved.id)}catch(e){status('Your change was saved. Refresh to see the updated record.',true)}
}
document.addEventListener('click',async e=>{
 const target=e.target.closest('[data-do]'),row=e.target.closest('[data-open]')
 if(!target&&(!row||e.target.closest('a')))return
 const action=target?.dataset.do||'open',v=target?.dataset.v||row?.dataset.open
 try{
  switch(action){
    case 'nav':navigate(v);break
    case 'open':await openItem(table,v);break
    case 'logged':await openItem(...v.split(':'));break
    case 'link':closeDrawer();navigate('tables',v,{appraisal_id:selected.row.appraisal_id});break
    case 'ref':closeDrawer();navigate('home','appraisals',{appraisal_id:v});break
    case 'price':closeDrawer();navigate('tables','has_public_prices',{price_id:v});break
    case 'products':closeDrawer();navigate('tables','has_price_links',{price_id:v});break
    case 'unlink':case 'reset':navigate(view,table);break
    case 'Close':closeDrawer();break
    case 'prev':case 'next':page+=action==='prev'?-1:1;await load();el('results')?.scrollIntoView({block:'start'});break
    case 'edit':case 'add':startEdit(action==='add');break
    case 'run':runQuery();break
    case 'view':el('sql').value='SELECT * FROM "' + v + '" LIMIT 50';runQuery();break
    case 'copy':{
      const out=el('backed');target.disabled=true;out.textContent='Saving and checking the backup…'
      try{const r=await api('backup',{});out.textContent='Backup checked and saved to '+r.path;out.className='note';out.style.overflowWrap='anywhere'}finally{target.disabled=false}break
    }
  }
 }catch(e){status(e.message,true);window.scrollTo(0,0)}
})
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}})
async function init(){
 try{meta=await api('meta');mount()}catch(e){main.innerHTML=empty('Unable to open the database',e.message)}
}
init()
