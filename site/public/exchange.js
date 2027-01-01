// No file contents leave the browser. The xlsx writer uses inline text cells.
function download(bytes,name,mime){
 const a=document.createElement('a'),u=URL.createObjectURL(new Blob([bytes],{type:mime}));
 a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),30000);
}
function csv(rows,name){
 const cell=s=>{s=String(s??'');if(/^[\s]*[=+@-]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"'};
 download('\ufeff'+rows.map(r=>r.map(cell).join(',')).join('\r\n'),name+'.csv','text/csv;charset=utf-8;');
}
const utf8=new TextEncoder();
const crcTable=Uint32Array.from({length:256},(_,i)=>{for(let j=0;j<8;j++)i=(i>>>1)^((i&1)?0xedb88320:0);return i>>>0});
function makeZip(files){
 const chunks=[],center=[];let offset=0,cdSize=0;
 const le=(n,len)=>Array.from({length:len},(_,i)=>(n>>>(i*8))&255);
 for(const [name,value] of Object.entries(files)){
  const path=utf8.encode(name),d=utf8.encode(value);
  let crc=-1;for(const b of d)crc=crcTable[(crc^b)&255]^(crc>>>8);
  const core=[20,0,0,8,0,0,0,0,33,0,...le(crc^-1,4),...le(d.length,4),...le(d.length,4),...le(path.length,2),0,0];
  const header=new Uint8Array([80,75,3,4,...core,...path]);
  const central=new Uint8Array([80,75,1,2,20,0,...core,0,0,0,0,0,0,0,0,0,0,...le(offset,4),...path]);
  chunks.push(header,d);center.push(central);offset+=header.length+d.length;cdSize+=central.length;
 }
 return new Blob([...chunks,...center,new Uint8Array([80,75,5,6,0,0,0,0,...le(center.length,2),...le(center.length,2),...le(cdSize,4),...le(offset,4),0,0])]);
}
function xlsx(rows,name){
 const sheets=Array.isArray(rows[0])?[{name:'Emanica',rows}]:rows;
 const x='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main',rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships',pr='http://schemas.openxmlformats.org/package/2006/relationships';
 const sheetName=n=>esc(String(n).replace(/[\\/?*[\]:]/g,' ').slice(0,31));
 const files={
  '[Content_Types].xml':x+`<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>${sheets.map((s,i)=>`<Override PartName="/xl/worksheets/sheet${i+1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('')}<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>`,
  '_rels/.rels':x+`<Relationships xmlns="${pr}"><Relationship Id="rId1" Type="${rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>`,
  'xl/workbook.xml':x+`<workbook xmlns="${ns}" xmlns:r="${rel}"><sheets>${sheets.map((s,i)=>`<sheet name="${sheetName(s.name)}" sheetId="${i+1}" r:id="rId${i+1}"/>`).join('')}</sheets></workbook>`,
  'xl/_rels/workbook.xml.rels':x+`<Relationships xmlns="${pr}">${sheets.map((s,i)=>`<Relationship Id="rId${i+1}" Type="${rel}/worksheet" Target="worksheets/sheet${i+1}.xml"/>`).join('')}<Relationship Id="rId${sheets.length+1}" Type="${rel}/styles" Target="styles.xml"/></Relationships>`,
  'xl/styles.xml':x+`<styleSheet xmlns="${ns}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF0B625F"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf xfId="0" fontId="0" numFmtId="0" fillId="0" borderId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf><xf xfId="0" fontId="1" numFmtId="0" fillId="2" borderId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`
 };
 const letters=n=>{let label='';for(;n>0;n=Math.floor((n-1)/26))label=String.fromCharCode(65+(n-1)%26)+label;return label};
 sheets.forEach(({rows},k)=>{
 const range='A1:'+letters(rows[0].length)+rows.length;
 files['xl/worksheets/sheet'+(k+1)+'.xml']=x+`<worksheet xmlns="${ns}"><dimension ref="${range}"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>${rows[0].map((v,i)=>`<col min="${i+1}" max="${i+1}" width="${/Source|Evidence|Indication|Notes|Screening basis|omparator|Outcome|excerpt|Differences|Criteria|reason|flags|unit|Restriction|ndpoint|Value|regimen|status/.test(v)?45:Math.max(18,v.length+5)}" customWidth="1"/>`).join('')}</cols><sheetData>${rows.map((row,i)=>`<row r="${i+1}" ht="${i?(rows[0].length>26?96:56):25}" customHeight="1">${row.map((v,j)=>typeof v==="number"&&Number.isFinite(v)?`<c r="${letters(j+1)}${i+1}" s="0" t="n"><v>${v}</v></c>`:`<c r="${letters(j+1)}${i+1}" s="${i?0:1}" t="inlineStr"><is><t xml:space="preserve">${esc(String(v??'').replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g,'').slice(0,32000))}</t></is></c>`).join('')}</row>`).join('')}</sheetData><autoFilter ref="${range}"/></worksheet>`;
 });
 download(makeZip(files),name+'.xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
}
function exportDialog(){
 const available=view==='compare'?check.map(k=>byId.get(k)):visible;
 if(!available.length){toast('No records to export');return}
 modal('Export appraisals',`<form id="exportform"><label>Records<select name="scope"><option value="all">${view==='compare'?'Comparison':view==='saved'?'Saved records':'Filtered results'} (${num(available.length)})</option>${view!=='compare'&&check.length?`<option value="checked">Comparison (${check.length})</option>`:''}</select></label>
 <fieldset><legend>File type</legend><div class="optionlist"><label><input type="radio" name="format" value="xlsx" checked><span>Excel (.xlsx)</span></label><label><input type="radio" name="format" value="csv"><span>CSV (.csv)</span></label></div></fieldset>
 <p>Includes appraisal IDs, decisions, indications, evidence types and agency links. Comparisons include differences, original excerpts and sources.</p>${footer('Download')}</form>`);
}
async function downloadResults(fmt,scope){
 const available=view==='compare'||scope==='checked'?check.map(k=>byId.get(k)):visible;
 const compareItems=[];
 const data=[['Agency','Appraisal ID','Medicine','Active substance','Record date','Date basis','Record type','Outcome','SMR','ASMR','Indication','Procedure','Evidence','Source','Compilation date','Source reference','Notes']];
 let count=0;
 for(const r of available){
  const include=available.length<=50;
  let d=include?await originalDetail(r).catch(()=>null):null;
  if(view==='compare'||scope==='checked')compareItems.push(assess(r,d||{}));
  data.push([r.agency,r.ref,r.brand,r.inn,r.day,r.dateBasis||'Decision',recordType(r),r.outcome,r.smr,r.asmr,d?summary(r,d):r.brief[0]||r.summary||r.topic||'',r.procedure,r.evidence.join(', '),r.url,r.international?marketsDate:asof,r.locator||'',d?.warning||(r.international?(d?.methodology_note||'Check record type and official source.'):r.flagged?'Verify substance. The iohexol field conflicts with the title.':!d?'Index extract. Verify indication in source.':'Check source.')]);
  if(++count%4000===0)await new Promise(r=>setTimeout(r,0));
 }
 if(compareItems.length===available.length)explainForExport(data,compareItems);
 (fmt==='xlsx'?xlsx:csv)(data,'Emanica_'+(marketsDate||asof));toast(num(data.length-1)+' records exported');
}
async function lineExport(r){
 const d=await originalDetail(r);
 if(r.international&&d.prices?.length){
  const cols=Object.keys(d.prices[0]);
  csv([['appraisal_id','register_date','conditions_url',...cols],...d.prices.map(p=>[r.ref,d.price_snapshot_date,r.url,...cols.map(k=>p[k])])],'Emanica_'+r.ref+'_prices');
  return;
 }
 const table=r.de?[['ID','Therapy','Role','Annual minimum EUR','Annual maximum EUR','Page','Resolution','Source wording','Table','Verification','Source'],...(d.costs||[]).map(v=>[r.ref,...v])]:[['ID','Type','Figure','Unit','Page','Section','Context','Verification','Source'],...(d.econ||[]).map(v=>[r.ref,...v])];
 csv(table,'Emanica_'+r.ref.replace(/\W/g,'_')+'_economics');
}
// A pilot record's evidence from its documents, one row per item, with the page to check.
async function evidenceExport(r){
 const d=await originalDetail(r),items=d.evidence?.items||[];
 if(!items.length){toast('No evidence from the documents for this record.');return}
 const checks={v:'Quote and figures found on the cited page',a:'Kept after AI review',c:'Corrected in AI review'};
 const rows=[['Agency','Appraisal ID','Medicine','Field','Item','Population','Arm','Comparator','Value','Unit','CI','Time point','View',
  'Page','Document type','Document','Page link','Original wording','English','Check','Review note']];
 for(const v of items){
  const [url,type]=d.evidence.docs[v.d]||[];
  rows.push([r.agency,r.ref,r.brand,EV_LABELS[v.f]||v.f,v.n,v.p,v.a,v.m,v.v,v.u,v.c,v.t,v.w,v.g,type,url,url&&v.g?withPage(url,v.g):url,v.q,v.e,checks[v.s]||'',v.r||'']);
 }
 csv(rows,'Emanica_'+r.ref.replace(/\W/g,'_')+'_evidence');toast(num(items.length)+' evidence items exported');
}
async function readXlsx(file){
 const b=new Uint8Array(await file.arrayBuffer()),dv=new DataView(b.buffer);
 const int=p=>dv.getUint32(p,true),sh=p=>dv.getUint16(p,true),decode=d=>new TextDecoder().decode(d);
 let i=b.length-22;
 while(i>=0&&int(i)!==0x06054b50)i--;
 if(i<0||sh(i+10)>500)throw Error('Unsupported workbook');
 const files={};let pos=int(i+16);
 for(let n=0;n<sh(i+10);n++){
  if(int(pos)!==0x02014b50)throw Error('Invalid zip directory');
  let f=decode(b.slice(pos+46,pos+46+sh(pos+28)));
  if(/^xl\/(worksheets\/sheet\d+|sharedStrings)\.xml$/.test(f))files[f]=[int(pos+42),int(pos+20),sh(pos+10),int(pos+24)];
  pos+=46+sh(pos+28)+sh(pos+30)+sh(pos+32);
 }
 async function xml(ent){
  if(!ent)throw Error('No sheet');
  const [p,size,method,raw]=ent;if(raw>8000000)throw Error('Sheet too large');
  const start=p+30+sh(p+26)+sh(p+28),content=b.slice(start,start+size);
  let result=content;
  if(method===8){
   const reader=new Blob([content]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
   let offset=0;result=new Uint8Array(raw);
   while(true){let {done,value}=await reader.read();if(done)break;if(offset+value.length>raw){await reader.cancel();throw Error('Invalid length')}result.set(value,offset);offset+=value.length}
  }else if(method!==0)throw Error('Unsupported compression');
  const text=decode(result);if(/<!DOCTYPE/i.test(text))throw Error('Unsupported worksheet');
  return new DOMParser().parseFromString(text,'application/xml');
 }
 const shared=files['xl/sharedStrings.xml']?Array.from((await xml(files['xl/sharedStrings.xml'])).getElementsByTagName('si'),n=>n.textContent):[];
 const sheet=await xml(files['xl/worksheets/sheet1.xml']||files[Object.keys(files).find(s=>s.includes('worksheets/'))]);
 // Cells are placed by their reference (B2, C2…): a blank cell is not written,
 // so counting cells would shift the columns after it.
 const column=ref=>{const m=/^([A-Z]+)\d/.exec(ref||'');return m?[...m[1]].reduce((n,ch)=>n*26+ch.charCodeAt(0)-64,0)-1:-1};
 return Array.from(sheet.getElementsByTagName('row'),row=>{
   const out=[];
   for(const c of row.getElementsByTagName('c')){
     const text=c.getElementsByTagName('v')[0]?.textContent??c.textContent;
     const at=column(c.getAttribute('r'));
     if(at>16383)continue;
     out[at<0?out.length:at]=c.getAttribute('t')==='s'?shared[Number(text)]||'':text;
   }
   return Array.from(out,v=>v??'');
 });
}
// ── Screen a list ────────────────────────────────────────────────────────────
// Each row is a medicine, a medicine and an indication, or an appraisal ID: the
// list the Streamlit 'Screen a list' tool took. A medicine matches the decisions
// whose own active substance or brand it is, never a text that only mentions it;
// an indication narrows those with the search box's English, French and German
// terms. Everything happens in this browser.
const LIST_HEADS={
 id:['appraisal id','id','appraisal','reference','procedure','procedure id','dossier'],
 indication:['indication','condition','disease','population','therapeutic indication','therapy area','therapeutic area','anwendungsgebiet','pathologie'],
 drug:['molecule','drug','active substance','generic name','medicine','inn','intervention','drug name','molecule name','substance','product','brand','brand name','wirkstoff','medicament']
};
const SALTS=new Set('hydrochloride dihydrochloride mesylate mesilate maleate sodium potassium citrate tartrate besylate besilate fumarate hemifumarate succinate acetate phosphate sulfate sulphate bromide tosylate malate'.split(' '));
const DESCRIPTORS=new Set('monotherapy maintenance adjuvant neoadjuvant subcutaneous intravenous oral formulation tablet tablets capsule capsules injection infusion suspension solution prolonged immediate modified extended release high low dose doses first second third line therapy treatment regimen combination alone only originator biosimilar biosimilars an a the nd st rd th mg ml mcg ug g iu ui unit units vial vials'.split(' '));
const NOT_MOLECULES=new Set(['chemotherapy','chemoradiotherapy','radiotherapy','placebo','best supportive care','standard care','standard of care','endocrine','hormone','surgery','platinum','platinum based chemotherapy','platinum containing chemotherapy','taxane','aromatase inhibitor','sulphonylurea','sulfonylurea']);
const REGIMEN=/\s*(?:\bin combination with\b|\bcombined with\b|\bfollowed by\b|\bwith or without\b|\bwithout\b|\bwith\b|\bplus\b|\band\b|\bor\b|\bthen\b|\bund\b|\bet\b|\+|,|;|\/|&|\s-\s)\s*/;
const fold=v=>String(v??'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/ß/g,'ss').replace(/œ/g,'oe');
// German and French INNs differ from English by a final 'e': Enzalutamid, céfazoline.
const stem=k=>k.length>5&&k.endsWith('e')?k.slice(0,-1):k;
function substances(text){
 const keys=new Set();
 const s=fold(String(text??'').replace(/[–—]/g,';')).replace(/\([^)]*\)|\([^)]*$/g,' ').replace(/[\r\n]+/g,';');
 for(let part of s.split(REGIMEN)){
  part=part.split(/\b(?:for|as|in|to|after|before|versus|vs)\b/)[0];
  const words=(part.match(/[a-z]+/g)||[]).filter(w=>!SALTS.has(w)&&!DESCRIPTORS.has(w));
  const k=words.join('');
  if(k.length>=4&&!NOT_MOLECULES.has(words.join(' ')))keys.add(stem(k));
 }
 return keys;
}
const ID_SHAPE=/^(?:ct(?:[\s_-]*ap)?|d|ap|has|gba[\s_-]*proc|ta|hst|gid[\s_-]*ta)[\s_-]*\d+[a-z]*$/i;
const isId=v=>ID_SHAPE.test(String(v||'').trim());
const idKey=v=>key(v).replace(/^([a-z]+?)0+(?=\d)/,'$1');
let listIndex=null;
function listLookup(){
 if(listIndex&&listIndex.size===all.length)return listIndex;
 const bySub=new Map(),byBrand=new Map(),byId=new Map(),add=(m,k,r)=>{if(!k)return;if(!m.has(k))m.set(k,[]);m.get(k).push(r)};
 for(const r of all){
  for(const k of substances(r.inn))add(bySub,k,r);
  add(byBrand,key(r.brand),r);
  for(const a of r.aliases||[])if(key(a)!==key(r.brand))add(byBrand,key(a),r);
  for(const ref of String(r.ref).split(/[&,/]/))add(byId,idKey(ref),r);
 }
 return listIndex={bySub,byBrand,byId,size:all.length};
}
const newestFirst=(a,b)=>(b.day||'').localeCompare(a.day||'')||a.brand.localeCompare(b.brand,'en');
function matchRow(row,strict){
 const ix=listLookup();
 const ident=row.id||(isId(row.drug)?row.drug:'');
 if(ident){
  const hits=ix.byId.get(idKey(ident))||[];
  if(hits.length)return {hits,how:'Appraisal ID'};
  return {hits:[],how:/^(?:ta|hst|gidta)\d/.test(idKey(ident))?'NICE ID: NICE is locked':'ID not in this snapshot'};
 }
 const own=new Set();
 for(const k of substances(row.drug))for(const r of ix.bySub.get(k)||[])own.add(r);
 for(const r of ix.byBrand.get(key(row.drug))||[])own.add(r);
 let how='Medicine';
 if(!own.size){
  // Nothing by substance or brand: fall back to the name as written, as a whole word.
  const name=norm(row.drug);
  if(name.length>=4){const re=new RegExp('(^| )'+name.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'( |$)');for(const r of all)if(re.test(r.names))own.add(r)}
  how='Medicine (name match)';
 }
 if(!own.size)return {hits:[],how:'Not found'};
 const mine=[...own].sort(newestFirst);
 if(!row.indication)return {hits:mine,how};
 const narrowed=search(mine,row.indication,emptyFilters(),'Relevance');
 if(narrowed.length)return {hits:narrowed,how:how+' + indication'};
 return strict?{hits:[],how:'Medicine found, indication not matched'}:{hits:mine,how:how+' only: indication not matched'};
}
function splitDelimited(text,sep){
 // Quoted fields may hold the separator or a line break, as Excel writes them.
 const rows=[];let row=[],cell='',quoted=false;
 for(let i=0;i<text.length;i++){
  const ch=text[i];
  if(quoted){if(ch==='"'){if(text[i+1]==='"'){cell+='"';i++}else quoted=false}else cell+=ch;continue}
  if(ch==='"'&&!cell)quoted=true;
  else if(ch===sep){row.push(cell);cell=''}
  else if(ch==='\n'||ch==='\r'){if(ch==='\r'&&text[i+1]==='\n')i++;row.push(cell);rows.push(row);row=[];cell=''}
  else cell+=ch;
 }
 if(cell||row.length){row.push(cell);rows.push(row)}
 return rows.filter(r=>r.some(c=>String(c).trim()));
}
function headIndex(head,names){return head.findIndex(h=>names.some(n=>h===n||h.startsWith(n+' ')))}
function rowsFromGrid(grid){
 const head=(grid[0]||[]).map(norm);
 let d=headIndex(head,LIST_HEADS.drug),ind=headIndex(head,LIST_HEADS.indication),id=headIndex(head,LIST_HEADS.id);
 const header=d>=0||id>=0;
 if(!header){d=0;ind=grid.some(r=>String(r[1]??'').trim())?1:-1;id=-1}
 const cell=(r,i)=>i>=0?String(r[i]??'').trim():'';
 const rows=[],seen=new Set();
 for(const r of grid.slice(header?1:0)){
  let drug=cell(r,d),indication=cell(r,ind),ident=cell(r,id);
  if(!ident&&isId(drug)){ident=drug;drug=''}
  const k=[norm(drug),norm(indication),idKey(ident)].join('|');
  if((drug||ident)&&!seen.has(k)){seen.add(k);rows.push({drug,indication,id:ident})}
 }
 return rows;
}
// In the text box: one row per line, 'Medicine | indication' or an ID. Pasted
// spreadsheet cells (tab-separated) and CSV with a header row work too.
function parseList(text){
 text=String(text||'').replace(/^\ufeff/,'');
 const lines=text.split(/\r?\n/).filter(s=>s.trim());
 if(!lines.length)return [];
 const first=lines[0];
 if(first.includes('\t'))return rowsFromGrid(splitDelimited(text,'\t'));
 const sep=first.includes(';')?';':',';
 const head=splitDelimited(first,sep)[0]?.map(norm)||[];
 if(first.includes(sep)&&[LIST_HEADS.drug,LIST_HEADS.id].some(names=>headIndex(head,names)>=0))return rowsFromGrid(splitDelimited(text,sep));
 return rowsFromGrid(lines.map(l=>{const [a,...b]=l.split('|');return [a.trim(),b.join('|').trim()]}));
}
const rowLine=r=>r.id||(r.drug+(r.indication?' | '+r.indication:''));
async function importList(file){
 const msg=$('#filemsg');
 try{
  if(file.size>5000000)throw Error('Too large');
  const rows=/\.xlsx$/i.test(file.name)?rowsFromGrid(await readXlsx(file)):parseList(await file.text());
  if(!rows.length)throw Error('No values');
  if(rows.length>500){msg.textContent='Choose a shorter list of up to 500 rows.';return}
  $('#batchtext').value=rows.map(rowLine).join('\n');
  const parts=[rows.filter(r=>r.indication).length&&'indications',rows.filter(r=>r.id).length&&'IDs'].filter(Boolean);
  msg.textContent=rows.length+(rows.length===1?' row':' rows')+' read'+(parts.length?' with '+parts.join(' and '):'')+'. Review the list below before screening.';
 }catch{msg.textContent='Could not read the first sheet. Use a small XLSX or CSV, or paste one medicine per line.'}
}
function listReport(){
 const report=pico.report||[];
 if(!report.length){toast('Nothing to export');return}
 xlsx([['Row','Your medicine','Your indication','Your ID','Found','Matched on','Decisions'],...report.map(r=>[r.row,r.drug,r.indication,r.id,r.found,r.how,r.ids.join(', ')])],'Emanica_list_report_'+asof);
 toast('List report exported');
}
function picoView(){
 if(STATIC)picoSearch.meaningOn();   // meaning search's vectors download while the visitor types
 $('#main').innerHTML=pageHead('Find candidate precedents, review each record and export your decisions.',btn('picoexample','FileText','Load example'))+
 `<form class="card picoform" id="picoform">
  <label class="picoq">PICO question, population or medicine<textarea name="p" rows="2" placeholder="e.g. EGFR-mutated NSCLC, first line, vs platinum-based chemotherapy">${esc(pico.p)}</textarea></label>
  <p class="picohint">Write it as you would to a colleague, in English, German or French: the condition, biomarker, line of therapy, prior treatment and comparator are read separately, and each is also searched in the agencies' own language.</p>
  <div class="formrow picofields">
  <label>Intervention <span class="opt">optional</span><input name="i" placeholder="e.g. Osimertinib" value="${esc(pico.i)}"></label>
  <label>Comparator <span class="opt">optional</span><input name="c" placeholder="e.g. Docetaxel" value="${esc(pico.c)}"></label>
  <label>Outcome keyword <span class="opt">optional</span><input name="o" placeholder="e.g. Overall survival" value="${esc(pico.o)}"></label></div>
  ${folded('Screen a list of medicines',`<p>Choose a CSV or XLSX up to 5 MB, or paste up to 500 rows. The first sheet needs a medicine or appraisal ID column; an indication column is optional. A medicine finds the decisions on that active substance or brand, including combinations and German or French spellings. An indication narrows them. The file stays in this browser.</p>
  <label>Import list<input type="file" id="batchfile" accept=".xlsx,.csv,.txt,.tsv"></label>
  <p id="filemsg" role="status"></p><label>One row per line: a medicine, Medicine | indication, or an appraisal ID<textarea id="batchtext" name="batch" placeholder="Ribociclib&#10;Pembrolizumab | lung cancer&#10;CT-19944">${esc(pico.list.join('\n'))}</textarea></label>
  <label class="checkline"><input type="checkbox" name="strict" ${pico.strict?'checked':''}> Only decisions that match the indication as well</label>
  ${btn('clearmolecules','X','Clear list','ghost')}`,pico.list.length>0)}
  <p id="picoerr" role="alert"></p><div class="actions">${btn('picoreset','RotateCcw','Reset','ghost')}<button type="submit" class="btn primary">${ico('ScanSearch',17)}Find candidates</button></div>
 </form><div id="reviews" class="review"></div>${info('Screening reads the question into its PICO parts, adds the German and French wording for each, and ranks records on keyword and concept matches combined. The match level shows how much of the question a record meets; a part it does not meet lowers its level and never hides it. Confirm eligibility yourself in the source.') }`;
 drawReviews();
}
async function screen(data){
 let p=data.get('p').trim(),i=data.get('i').trim(),c=data.get('c').trim(),o=data.get('o').trim(),strict=data.get('strict')==='on',rows=parseList(data.get('batch'));
 if(!p&&!i&&!c&&!rows.length){$('#picoerr').textContent='Enter a question, population, medicine, appraisal ID or list.';return}
 $('#picoerr').textContent='';
 if(rows.length>500){$('#picoerr').textContent='Use a maximum of 500 rows.';return}
 const batch=String(data.get('batch')||'');
 if(!quota.take(rows.length?'list':'pico',rows.length?batch:[p,i,c,o].join(' | '),{p,i,c,o,strict,batch:batch.slice(0,20000)}))return;
 const keep=r=>!i||r.names.includes(norm(i))||r.code===key(i);
 let hits,report=[],match=null,read=null;
 if(rows.length){
  // The list decides which decisions, in its own order; population and intervention still narrow them.
  const ordered=new Map();
  rows.forEach((row,n)=>{
   const m=matchRow(row,strict);
   for(const r of m.hits)if(!ordered.has(r.id))ordered.set(r.id,r);
   report.push({row:n+1,drug:row.drug,indication:row.indication,id:row.id,found:m.hits.length,how:m.how,ids:m.hits.map(r=>r.ref)});
  });
  const inPopulation=p?new Set(search([...ordered.values()],p,emptyFilters(),'Relevance').map(r=>r.id)):null;
  hits=[...ordered.values()].filter(r=>(!inPopulation||inPopulation.has(r.id))&&keep(r));
 }else{
  // The PICO pipeline (pico.js): read the question, rank, sort into match levels, explain.
  const job=screen.job={},say=msg=>{if(screen.job===job&&$('#reviews'))$('#reviews').innerHTML='<div class="card loading" role="status">'+esc(msg)+'</div>'};
  say('Preparing the search…');
  try{
   const res=await picoSearch.run(p,{i,c,o},say);
   if(screen.job!==job)return;
   hits=res.rows.map(x=>x.r);
   match=new Map(res.rows.map(x=>[x.r.id,{level:x.level,label:x.label,why:x.why,claude:x.claude||'',criteria:x.criteria||'',rules:x.rules||'',population:x.population||'',unit:x.unit||'',flags:x.flags||[],restrictions:x.restrictions||[],
    regimen:x.regimen||'',inter:x.interStatus||'',cmp:x.agencyComparator||{text:'',role:'',reason:''},cmpStatus:x.cmpStatus||''}]));
   read={banner:res.banner,chips:picoSearch.chips(res.q),notes:res.q.notes,claude:!!res.q.claude,adjudicated:res.q.adjudicated||0,meaning:!!res.q.meaning,ai:res.q.ai||{},count:res.count,
    regimens:(res.q.regimens||[]).map(g=>g.label),when:new Date().toISOString(),ms:res.ms||0};
  }catch(e){console.error(e);if(screen.job===job)$('#reviews').innerHTML='';$('#picoerr').textContent='The search could not run. Reload the page and try again.';return}
 }
 pico={p,i,c,o,strict,list:rows.map(rowLine),rows,report,hits,match,read,level:'All',lookup:'All',page:1,decisions:{},econ:!!pico.econ,clin:!!pico.clin,
  miss:report.filter(r=>!r.found).map(r=>r.id||r.drug),notes:{}};
 drawReviews();$('#reviews').scrollIntoView({block:'start'});
}
// What the review list shows: review status, match level and the two evidence switches.
const shownInReview=r=>(pico.lookup==='All'||(pico.decisions[r.id]||'Review')===pico.lookup)&&(!pico.match||pico.level==='Everything'||(pico.level==='All'?pico.match.get(r.id)?.level!==4:pico.match.get(r.id)?.label===pico.level))&&(!pico.econ||r.hasEcon)&&(!pico.clin||r.hasClin);
function updateReviewCounts(){
 const shown=pico.hits.filter(shownInReview).length;
 if($('#reviewcount'))$('#reviewcount').textContent=(shown<pico.hits.length?shown+' of ':'')+pico.hits.length+(pico.hits.length===1?' candidate · ':' candidates · ')+pico.hits.filter(r=>pico.decisions[r.id]==='Include').length+' included · '+pico.hits.filter(r=>pico.decisions[r.id]==='Exclude').length+' excluded';
}
async function reviewNote(r){
 const cache=pico;if(cache.notes[r.id])return cache.notes[r.id];
 const d=await originalDetail(r);
 const cc=norm([comparator(r,d),...(d.groups||[]).map(g=>g.comparator_therapy)].join(' '));
 const oo=norm([verdict(r,d),...(d.ratings||[]).map(g=>g.reasoning),...(d.groups||[]).map(g=>[g.mortality,g.morbidity,g.quality_of_life,g.adverse_events].join(' '))].join(' '));
 const extra=[];
 if(cache.c)extra.push('Comparator '+(cc.includes(norm(cache.c))?'term found':'term not found'));
 if(cache.o){
  const lookup={mortality:['mortality','mortalite','mortalitat','overall survival','gesamtuberleben','survie globale'],'quality of life':['qualite de vie','lebensqualitat','quality of life'],safety:['safety','tolerance','nebenwirkungen']};
  extra.push('Outcome '+((lookup[norm(cache.o)]||[norm(cache.o)]).some(t=>oo.includes(t))?'term found':'term not found'));
 }
 return cache.notes[r.id]={brief:summary(r,d),basis:extra.join(' · ')||'Population or medicine match',outcome:extra.find(x=>x.startsWith('Outcome'))||'',comp:comparator(r,d)};
}
function listReportBlock(){
 // One line per row of the list: what it found and how, as in the Streamlit list report.
 const rep=pico.report||[];
 if(!rep.length)return '';
 const found=rep.filter(r=>r.found).length;
 return folded('List report · '+found+' of '+rep.length+(rep.length===1?' row':' rows')+' found',
  `<div class="listscroll"><table class="listreport"><thead><tr><th>Row</th><th>Your medicine</th><th>Your indication</th><th>Your ID</th><th>Found</th><th>Matched on</th><th>Decisions</th></tr></thead><tbody>${rep.map(r=>`<tr${r.found?'':' class="nomatch"'}><td>${r.row}</td><td>${esc(r.drug)}</td><td>${esc(r.indication)}</td><td>${esc(r.id)}</td><td>${r.found}</td><td>${esc(r.how)}</td><td>${esc(r.ids.slice(0,15).join(', '))}${r.ids.length>15?' …':''}</td></tr>`).join('')}</tbody></table></div>
  <div class="actions">${btn('listreport','Download','Download list report','outline small')}</div>`,found<rep.length);
}
function drawReviews(){
 if(!pico.hits||!$('#reviews'))return;
 const rows=pico.hits.filter(shownInReview);
 const m=r=>pico.match?.get(r.id),tone=['green','blue','amber','grey','rose'];
 const ai=pico.read?.ai||{};
 const aiLine=!pico.read?'':ai.status==='on'?'Claude: on'+(pico.read.adjudicated?', checked '+pico.read.adjudicated+' unresolved '+(pico.read.adjudicated===1?'record':'records'):'')+(ai.calls?' ('+ai.calls+(ai.calls===1?' call':' calls')+(ai.input_tokens?', '+num(ai.input_tokens+ai.output_tokens)+' tokens':'')+')':'')+(ai.errors?.length?'; errors: '+ai.errors.join('; '):'')+'.':'Claude: '+(ai.why||'off')+'.';
 const read=pico.read?`<div class="card picoread"><p class="picobanner">${esc(pico.read.banner)}</p>
  ${pico.read.chips.length?`<div class="chips">${pico.read.chips.map(([k,v,w])=>`<span class="chip"${w?` title="${esc(/^every|^reported|^leaf of|^records whose|^a narrower|^after failure/.test(w)?w:'Also searched as: '+w)}"`:''}><b>${esc(k)}</b>${esc(v)}</span>`).join('')}</div>`:''}
  <small>${pico.read.claude?'Read by Claude, with the built-in rules':'Read by the built-in rules'}${pico.read.meaning?', with meaning search':''}. ${esc(aiLine)}${pico.read.notes.filter(n=>!n.startsWith('Claude: ')).map(n=>' '+esc(n)).join('')}</small></div>`:'';
 const present=pico.match?[...new Set([...pico.match.values()].sort((a,b)=>a.level-b.level).map(x=>x.label))]:[];
 const levels=pico.match?`<select aria-label="Match tier" id="levelfilter">${['All',...present,...(present.includes('Excluded')?['Everything']:[])].map(s=>`<option value="${esc(s)}" ${pico.level===s?'selected':''}>${s==='All'?'All tiers but excluded':s==='Everything'?'All tiers, with excluded':esc(s)}</option>`).join('')}</select>`:'';
 pico.page=Math.max(1,Math.min(pico.page,Math.ceil(rows.length/10)));
 const portion=rows.slice((pico.page-1)*10,pico.page*10);
 $('#reviews').innerHTML=read+`<div class="costbar"><b id="reviewcount"></b><div class="actions">${evToggles(pico,'picoev')}${levels}<select aria-label="Review status" id="reviewfilter">${['All','Include','Review','Exclude'].map(s=>`<option ${pico.lookup===s?'selected':''}>${s}</option>`).join('')}</select>${btn('picoexport','Download','Export','outline')}</div></div>
 ${listReportBlock()||(pico.miss?.length?folded(pico.miss.length+(pico.miss.length===1?' term':' terms')+' without a match','<p>'+pico.miss.map(esc).join(', ')+'</p>',true):'')}
 <div class="card">${portion.length?portion.map(r=>`<div class="reviewitem"><div>${m(r)?`<span class="tag ${tone[m(r).level]||'grey'} level">${esc(m(r).label)}</span>`:''}<button class="textlink" data-act="openrecord" data-val="${esc(r.id)}">${esc(shortBrand(r.brand))}</button><small>${r.agency} · ${esc(r.ref)}${r.international?' · '+esc(recordType(r)):''} · ${esc(dateLabel(r))}</small></div><p>Opening evidence…</p><select data-review="${esc(r.id)}" aria-label="Decision for ${esc(r.ref)}">${['Review','Include','Exclude'].map(s=>`<option ${s===(pico.decisions[r.id]||'Review')?'selected':''}>${s}</option>`).join('')}</select></div>`).join('')+pager(rows.length,pico.page,10,'picopage'):'<div class="loading">No candidates in this view.</div>'}</div>`;
 updateReviewCounts();
 const items=$$('.reviewitem p');
 const why=r=>{
  const x=m(r);if(!x)return '';
  return '<small class="why">'+esc(x.why)+'</small>'+(x.population?'<small class="why">Population: '+esc(x.population)+'</small>':'')+(x.flags?.length?'<small class="why flags">'+x.flags.map(f=>'<span class="tag grey">'+esc(f)+'</span>').join(' ')+'</small>':'')+
   (x.unit?'<small class="why">'+esc(x.unit)+'</small>':'')+(x.claude?'<small class="why claude">Claude: '+esc(x.claude)+'</small>':'');
 };
 portion.forEach(async(r,i)=>{
  items[i].innerHTML='Opening evidence…'+why(r);
  try{
   const n=await reviewNote(r);
   let extra='';
   if(m(r)){
    const ev=await screening.evidence(r),o=screening.outcomeStatus(ev,pico.o);
    const c=m(r).cmp||{};
    extra=(c.text?'<small>'+esc(c.role)+': '+esc(c.text.slice(0,160))+'</small>':'<small>'+esc(c.reason||'No agency comparator')+'</small>')+
     (o?'<small>Outcome '+esc(pico.o)+': '+esc(screening.endpointStatus(ev,o))+(o.matches?.length?' · '+esc(o.matches.slice(0,2).map(screening.endpointLine).join(' | ')):'')+'</small>':ev.status==='indexed'?'<small>'+num(ev.endpoints.length)+' endpoint rows indexed'+(ev.trial.length?' · trial control: '+esc(ev.trial.slice(0,2).map(t=>t.comparator+(t.study?' ('+t.study+')':'')).join('; ')):'')+'</small>':'<small>Endpoints: not indexed for this record</small>');
   }
   items[i].innerHTML=excerpt(n.brief,135)+(m(r)?why(r)+extra:'<small>'+esc(n.basis)+'</small>');
  }catch{items[i].innerHTML='Review the official source.'+why(r)}
 });
}
async function picoExport(){
 const current=pico;
 if(!current.hits?.length&&!current.miss?.length){toast('Nothing to export');return}
 // Every tier is exported, excluded records included: the review list hides those, the
 // workbook keeps them with their reasons. Clinical endpoints, trial arms and the agency
 // verdict stay in separate columns; outcomes are reported, never used to exclude.
 const rows=[['Decision (yours)','Reviewer override (tier)','Override reason','Match tier','Tier reason','Population status','Criteria checked','Rule trail (rule · status · source words · page)','Review flags','Restrictions in the record','Matched unit','Claude',
  'Appraisal ID','Agency','Medicine','Active substance','Assessed regimen','Intervention status','Indication',
  'Agency comparator','Agency comparator role','Agency comparator source words','Comparator status','Missing comparator reason','Comparator passages to verify','CEESP economic comparator','Trial control arm(s)',
  'Endpoint status','Clinical endpoints indexed','Outcome query status','Matching endpoints (page)','Agency verdict','Source',
  'PICO question','Intervention query','Comparator query','Outcome query','Record type','Record date','Date basis']];
 toast('Preparing the screening workbook…');
 // read in part order (each part file loads once), written in screening order
 const notes=new Map(),evs=new Map();
 for(const r of [...current.hits].sort((a,b)=>a.part-b.part)){
  if(pico!==current)return;
  notes.set(r.id,await reviewNote(r).catch(()=>({brief:'Check original',comp:'',basis:'Source review required'})));
  if(current.match)evs.set(r.id,await screening.evidence(r));
 }
 for(const r of current.hits){
  const n=notes.get(r.id),m=current.match?.get(r.id),ev=evs.get(r.id),o=ev?screening.outcomeStatus(ev,current.o):null,c=m?.cmp||{};
  const flags=[...(m?.flags||[])];
  if(m&&m.level<=1&&ev&&ev.status!=='indexed')flags.push('No endpoint tables indexed');
  rows.push([current.decisions[r.id]||'Review','','',m?.label||'',m?.why||'',m?.population||'',m?.criteria||'',m?.rules||'',flags.join(' | '),(m?.restrictions||[]).join(' | '),m?.unit||'',m?.claude||'',
   r.ref,r.agency,r.brand,r.inn,m?.regimen||'',m?.inter||'',n.brief,
   c.text||'',c.role||'',c.quote||'',m?.cmpStatus||'',c.text?'':(c.reason||''),(c.candidates||[]).join(' | '),c.economic?.text||'',ev?ev.trial.map(t=>t.comparator+(t.study?' ('+t.study+')':'')+(t.page!=null?' p. '+t.page:'')).join(' | '):'',
   ev?screening.endpointStatus(ev,o):'',ev?(ev.status==='indexed'?ev.endpoints.length+' rows':'Not indexed'):'',o?o.status+(o.note?': '+o.note:''):'',o?.matches?.length?o.matches.slice(0,6).map(screening.endpointLine).join(' | '):'',
   r.outcome,r.url,current.p,current.i,current.c,current.o,recordType(r)+(r.procedure&&r.procedure!==recordType(r)?' · '+r.procedure:''),r.day,r.dateBasis||'Decision']);
 }
 for(const name of current.miss){const blank=rows[0].map(()=>'');blank[0]='Unmatched';blank[4]='No matching record under current criteria';blank[14]=name;blank.splice(33,4,current.p,current.i,current.c,current.o);rows.push(blank)}
 const read=current.read,ai=read?.ai||{};
 const about=[['Item','Value'],
  ['PICO question',current.p],['Intervention query',current.i],['Comparator query',current.c],['Outcome query',current.o],
  ...(read?[['Read as',read.chips.map(([k,v])=>k+': '+v).join(' · ')],['Intervention regimens',(read.regimens||[]).join(' or ')||'None named'],
   ['Result',read.banner],['Tier counts',(read.count||[]).map((v,i)=>picoSearch.LEVELS[i]+': '+v).join(' · ')],
   ['Claude',ai.status==='on'?'On'+(ai.model?' ('+ai.model+')':'')+'; '+(ai.calls||0)+' calls; '+(ai.input_tokens||0)+' input and '+(ai.output_tokens||0)+' output tokens'+(ai.cached?'; '+ai.cached+' answered from cache':'')+(ai.errors?.length?'; errors: '+ai.errors.join('; '):''):'Off: '+(ai.why||'not used')],
   ['Meaning search',read.meaning?'On':'Off'],['Screening time',(read.ms||0)+' ms in the browser'],['Screened at',read.when||''],['Notes',read.notes.join(' ')]]:[]),
  ['Engine',screening.VERSION],['Exported',new Date().toISOString()],
  ['Tier: Exact match','Every criterion the question names is confirmed in one eligibility unit of the record (a G-BA patient subgroup, or one indication of a record that lists several).'],
  ['Tier: Direct candidate','The same medicine, with a criterion not stated or narrower (never contradicted). Check the reasons.'],
  ['Tier: Contextual','Another medicine for this population, with nothing contradicted: a relevant alternative or comparator precedent.'],
  ['Tier: Unresolved','The indication is not stated in the indexed text (often renewals or listings). Claude may check up to 10 a search when it is set up.'],
  ['Tier: Excluded','Every eligibility unit of the record contradicts the question: another indication leaf (psoriatic arthritis for plaque psoriasis), a disjoint age range (6 to under 18 for adults), HER2-positive when HER2-negative was asked, LVEF outside the range, early when advanced disease was asked. Whatever the medicine. Hidden in the review list, kept here with the reason.'],
  ['Criteria symbols','✓ confirmed · ✗ contradicted · ≠ differs (narrower population or a candidate equivalent) · ? not stated (never assumed)'],
  ['Rules','R1 indication (leaf) · R2 age interval · R3 severity · R4 LVEF · R5 biomarker · R6 line · R7 prior treatment · R8 restriction in the unit · R9 stage · R10 candidates for systemic therapy · R11 background therapy · R12 intervention · R13 comparator. R1, R2, R3, R4, R5, R6, R7, R8 and R9 exclude on a contradiction; R13 only keeps a record from Exact.'],
  ['Indication leaves',screening.LEAVES_VERSION+': merged condition groups are split into leaves (for example plaque psoriasis, psoriatic arthritis, generalised pustular psoriasis). A generic mention (“psoriasis”) is not proof of a leaf: not stated, never confirmed.'],
  ['Reviewer override','Write a tier in “Reviewer override (tier)” and why in “Override reason” where you disagree with the rules; score_pico_benchmark.py reads them.'],
  ['Endpoint status','Matched: an indexed endpoint matches the outcome query. Indexed, no match: endpoint tables are indexed, none matches. Not indexed: no endpoint tables for this record. Never used to exclude.'],
  ['Comparators','Agency comparator: the G-BA appropriate comparator therapy of the matched subgroup, or the comparison the HAS Transparency Committee rated the ASMR against (with its source words). Comparator passages to verify: other “par rapport à” passages of the HAS reasoning, often trial results, never used as the agency comparator. CEESP economic comparator: the comparator of the economic evaluation. Trial control arm: from the endpoint tables. They are kept apart.'],
  ['Outcomes','Available: an indexed endpoint matches the outcome query. Not found: endpoint tables are indexed, none matches. Not indexed: no endpoint tables for this record. An appraisal is never excluded for a missing outcome.'],
  ['Agency verdict','The agency’s own conclusion (column “Agency verdict”), kept apart from clinical endpoints.'],
  ['Benchmarking','Mark each record Include or Exclude in “Decision (yours)” after checking it, list any eligible record the screening missed on the “Missed records” sheet, then score a folder of these workbooks with emanica/tools/score_pico_benchmark.py.']];
 const missed=[['Appraisal ID the screening should have found','Why it is eligible (your note)'],['','']];
 // what each agency's records carry, so a gap shows as a gap rather than a guess (step 7)
 const coverage=[['Agency','Records','Agency comparator','of which HAS ASMR comparison','No agency comparator: presentation change','No agency comparator: ASMR within the strategy','CEESP economic comparator','Comparator passages to verify','Trial control arm (endpoint tables)','Endpoint tables indexed','Outcome query matched']];
 for(const ag of [...new Set(current.hits.map(r=>r.agency))]){
  const rs=current.hits.filter(r=>r.agency===ag),M=r=>current.match?.get(r.id)?.cmp||{},E=r=>evs.get(r.id);
  const pct=k=>k+' ('+(rs.length?Math.round(100*k/rs.length):0)+'%)';
  coverage.push([ag,rs.length,pct(rs.filter(r=>M(r).text).length),pct(rs.filter(r=>/ASMR/.test(M(r).role||'')).length),
   pct(rs.filter(r=>/presentation/.test(M(r).reason||'')).length),pct(rs.filter(r=>/within the treatment strategy/.test(M(r).reason||'')).length),
   pct(rs.filter(r=>M(r).economic?.text).length),pct(rs.filter(r=>M(r).candidates?.length).length),pct(rs.filter(r=>E(r)?.trial?.length).length),
   pct(rs.filter(r=>E(r)?.status==='indexed').length),current.o?pct(rs.filter(r=>{const e=E(r);return e&&screening.outcomeStatus(e,current.o)?.status==='available'}).length):'No outcome query']);
 }
 xlsx([{name:'Screening',rows},{name:'About this screening',rows:about},{name:'Coverage',rows:coverage},{name:'Missed records',rows:missed}],'Emanica_screening_'+(marketsDate||asof));toast('Screening workbook exported');
}
// The meaning-search check (#meaning-check): paraphrased questions, without and with
// meaning search, against what their usual wording finds. Nothing here is saved.
async function meaningCheck(){
 const pct=v=>v===null?'—':Math.round(v*100)+'%';
 modal('Meaning search check','<p id="mcheck" role="status">Checking whether meaning search is set up…</p><div id="mtable"></div>',true);
 if(!await picoSearch.meaningOn()){
  $('#mcheck').textContent=STATIC?'Meaning search is not set up on this site yet: it needs the Workers AI binding and the vectors from tools/build_vectors.py (see site/README.md).':'Meaning search runs on the public site only.';
  return;
 }
 let res;
 try{res=await picoSearch.check((n,total)=>{if($('#mcheck'))$('#mcheck').textContent='Question '+Math.min(n+1,total)+' of '+total+'…'})}
 catch(e){console.error(e);if($('#mcheck'))$('#mcheck').textContent='The check could not run. Reload the page and try again.';return}
 if(!$('#mtable'))return;
 const scored=res.filter(x=>x.yardstick&&x.meaning);
 const mean=k=>scored.length?scored.reduce((n,x)=>n+x[k],0)/scored.length:null;
 const up=scored.filter(x=>x.with>x.without+.001).length,down=scored.filter(x=>x.with<x.without-.001).length;
 $('#mcheck').innerHTML=scored.length?`Asked in other words, a question found <b>${pct(mean('with'))}</b> of what its usual wording finds first with meaning search, and <b>${pct(mean('without'))}</b> without. Better for ${up}, worse for ${down}, the same for ${scored.length-up-down} of ${scored.length} questions.`:'Meaning search did not answer during the check: '+esc(res.find(x=>x.note)?.note||'no question was scored')+'.';
 $('#mtable').innerHTML=`<div class="listscroll"><table class="listreport"><thead><tr><th>Usual wording</th><th>Other wording</th><th>Rules read it as</th><th>Without meaning</th><th>With meaning</th></tr></thead><tbody>${res.map(x=>`<tr><td>${esc(x.usual)}</td><td>${esc(x.other)}</td><td>${esc(x.read||'nothing they know')}</td><td>${pct(x.without)}</td><td>${x.meaning?pct(x.with):'—'}</td></tr>`).join('')}</tbody></table></div>
 <p><small>For each pair, the yardstick is the first 20 results for the usual wording, by the rules alone; the columns give the share of them in the first 50 results for the other wording. Claude is left out, and these searches do not count towards the allowance.</small></p>`;
}
