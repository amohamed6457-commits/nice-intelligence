// Agency terminology stays separate. EN briefs cover a small set of prominent examples.
// The original indication, rating, and evidence are kept alongside the briefs.
const briefs={
 'D-1313': ['Adults with ER-positive, HER2-negative, locally advanced or metastatic breast cancer with an activating ESR1 mutation after endocrine therapy.',
 'Endocrine monotherapy or endocrine therapy with a CDK4/6 inhibitor, depending on prior treatment.',
 'One of four subgroups showed a hint of non-quantifiable added benefit. Added benefit was not proven for the other three.'],
 'CT-21699':['Adults with HR-positive, HER2-negative, node-positive early breast cancer at high risk of recurrence. The opinion covers adjuvant abemaciclib with endocrine therapy.','','HAS supported reimbursement and rated the added clinical benefit ASMR V.'],
 'D-1303':['Pre- and postmenopausal women with HR-positive, HER2-negative, node-positive early breast cancer at high risk of recurrence.','Endocrine options vary by subgroup and prior treatment. Check the subgroup criteria under Clinical.','The G-BA found minor added benefit for one subgroup. Added benefit was not proven for the other subgroup.'],
 'CT-21717':['Patients with high-risk HR-positive, HER2-negative early breast cancer. The request concerned adjuvant ribociclib with an aromatase inhibitor.','','HAS considered the clinical benefit insufficient to support reimbursement in this indication.'],
 'CT-21622':['Unresectable or metastatic HR-positive, HER2-low or HER2-ultralow breast cancer after endocrine therapy in the metastatic setting, when further endocrine therapy is unsuitable.','','HAS supported reimbursement and assigned an ASMR V rating.'],
 'D-1222':['Adults with PIK3CA-mutated, ER-positive, HER2-negative advanced or metastatic breast cancer that recurred during or within 12 months of adjuvant endocrine therapy.','The appropriate comparator depends on the subgroup and prior therapy.','One subgroup showed considerable added benefit. Added benefit was not proven in the other two.'],
 'CT-21527':['Locally advanced or metastatic ER-positive, HER2-negative breast cancer with a PIK3CA mutation, recurring during or within 12 months of adjuvant endocrine therapy.','','HAS supported reimbursement of inavolisib with palbociclib and fulvestrant in the assessed population.'],
 'D-1190':['Adults with inoperable or metastatic HR-positive, HER2-low or HER2-ultralow breast cancer who received endocrine therapy in the metastatic setting and are unsuitable for more endocrine therapy.','Chemotherapy options depend on prior treatment and eligibility. See the full comparator list under Clinical.'],
 'D-1137':['Patients with HR-positive, HER2-negative early breast cancer at high risk of recurrence. The assessment covers adjuvant ribociclib with an aromatase inhibitor.'],
 'CT-19944':['Adults with unresectable or metastatic HER2-positive breast cancer who have received at least one prior line of anti-HER2 therapy.','Trastuzumab emtansine in the CEESP economic analysis.','HAS issued a favourable reimbursement opinion. See Economics for the separate CEESP opinion.'],
 'D-837':['Adults with unresectable or metastatic HER2-positive breast cancer after at least two prior anti-HER2 regimens.','Physician’s choice from the specified regimens. See Clinical for the full list.'],
 'D-899':['Postmenopausal women with HR-positive, HER2-negative locally advanced or metastatic breast cancer receiving first-line endocrine treatment.'],
 'D-905':['Adults with inoperable or metastatic HER2-low breast cancer after chemotherapy in the metastatic setting, or recurrence during or within six months of adjuvant chemotherapy.'],
 'D-363':['Early breast cancer at high risk of recurrence. Pertuzumab was assessed as adjuvant treatment with trastuzumab and chemotherapy.'],
 'CT-14927':['People with cystic fibrosis aged 12 years or older who are homozygous for the F508del mutation.','Standard symptomatic therapy in the CEESP economic analysis.']
};
const ceesp={
 'CT-19944':[339880,7,'2023-05-23','Trastuzumab emtansine','enhertu_23052023_avis_economique','2023-07'],
 'CT-14927':[574390,9,'2016-05-10','Standard symptomatic therapy','orkambi_10052016_avis_efficience','2018-02'],
 'CT-19172':[298148,6,'2021-07-06','Trastuzumab emtansine','tukysa_06072021_avis_economique','2021-09'],
 'CT-13453':[191661,5,'2014-03-11','Lapatinib and capecitabine','kadcyla_11032014_avis_efficience','2014-12'],
 'CT-19932':[33110,6,'2022-12-13','Active surveillance','keytruda_13122022_avis_economique','2023-02'],
 'CT-21546':[38086,5,'2026-04-07','Gemcitabine and cisplatin','dir1/imfinzi_07042026_avis_economique_ceesp_906','2026-06']
};
const econSource=x=>x[6]?withPage(x[6],x[1]):'https://www.has-sante.fr/upload/docs/application/pdf/'+x[5]+'/'+x[4]+'.pdf#page='+x[1];
const terms={
 'breast cancer':['cancer de mama','carcinoma de mama','neoplasia mammaria','carcinoma mammario','tumore della mammella','carcinoma della mammella','borstkanker','mammacarcinoom','mammakarzinom','brustkrebs','brustdrusenkrebs','cancer du sein','cancer mammaire','breast carcinoma'],
 'lung cancer':['cancer de pulmon','cancer pulmonar','carcinoma polmonare','tumore del polmone','longkanker','longcarcinoom','cancer de pulmo','lungenkarzinom','bronchialkarzinom','cancer du poumon','cancer bronchique','nsclc','cbnpc','bronchopulmonaire'],
 'nsclc':['cpnm','cpncp','no microcitico','celulas no pequenas','non a piccole cellule','niet kleincellig','nicht kleinzellig','nichtkleinzellig','non small cell lung','bronchique non a petites cellules','cbnpc','poumon non a petites cellules'],
 'multiple myeloma':['mieloma multiple','mieloma multiplo','multipel myeloom','ziekte van kahler','multiples myelom','multiplen myelom','multiplem myelom','myelome multiple','plasmozytom'],
 'myeloma':['mieloma','myeloom','myelom','myelome'],
 'melanoma':['melanoom','melanom','melanome'],
 'rheumatoid arthritis':['artritis reumatoide','artrite reumatoide','reumatoide artritis','polyarthrite rhumatoide','rheumatoide arthritis','rheumatoiden arthritis'],
 'prostate cancer':['cancer de prostata','carcinoma prostatico','prostaatkanker','prostatakarzinom','cancer de la prostate','prostatakrebs'],
 'cystic fibrosis':['fibrosis quistica','fibrosi cistica','taaislijmziekte','zystische fibrose','zystischer fibrose','mucoviscidose','mukoviszidose'],
 'diabetes':['diabete','diabetes mellitus'],
 'lymphoma':['linfoma','lymfoom','lymphom','lymphome'],
 'bladder cancer':['tumeur de la vessie','cancer de la vessie','urothelkarzinom','blasenkarzinom'],
 'leukaemia':['leucemia','leukemie','leukemia','leukamie','leucemie'],
 'ovarian cancer':['cancer de ovario','carcinoma ovarico','eierstokkanker','cancer de l ovaire','cancer ovarien','ovarialkarzinom'],
 'colorectal cancer':['cancer colorectal','kolorektal','darmkrebs'],
 'multiple sclerosis':['esclerosis multiple','sclerosi multipla','multiple sclerose','multiple sklerose','multipler sklerose','sclerose en plaques'],
 'ulcerative colitis':['colitis ulcerosa','rectocolite hemorragique'],
 'asthma':['asma','astma','asthme'],'migraine':['migrane'],'psoriasis':['schuppenflechte'],
 'crohn':['morbus crohn','maladie de crohn'],'rare disease':['maladie rare','seltene erkrankung']
};
const alias={'non small cell lung cancer':'nsclc','non small cell lung carcinoma':'nsclc','breast':'breast cancer','lung':'lung cancer','ra':'rheumatoid arthritis','crc':'colorectal cancer','mm':'multiple myeloma','ms':'multiple sclerosis','cf':'cystic fibrosis'};
const norm=v=>String(v??'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/ß/g,'ss').replace(/œ/g,'oe').replace(/[^a-z0-9+]+/g,' ').trim();
const key=v=>norm(v).replace(/\s/g,'');
const num=n=>Number(n).toLocaleString('en-GB');
const euro=(n,f=0,precision=2)=>n!=null&&n!==''&&Number.isFinite(+n)?'€'+Number(n).toLocaleString('en-GB',{minimumFractionDigits:f,maximumFractionDigits:Math.max(f,precision)}):'—';
const dates=new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
function fmtDate(day){return day&&isFinite(Date.parse(day))?dates.format(new Date(day)):'Undated'}
const qParts=q=>{
 const s=norm(q),term=alias[s]||s;
 if(terms[term])return [term,...terms[term]];
 // A known condition inside a longer phrase ('moderate to severe atopic dermatitis')
 // brings its German and French wording too: the longest one named wins.
 const padded=' '+s+' ';let best='';
 for(const k in terms)if(k.length>best.length&&k.length>=4&&padded.includes(' '+k+' '))best=k;
 return best?[term,best,...terms[best]]:[term];
};
const datasets=new Map();
// The public site is static: publish_site.py marks its page data-mode="static" and
// writes each record's detail into numbered part files beside the catalogue.
// Locally, run.py serves the details from the database instead.
const STATIC=document.documentElement.dataset.mode==='static';
const detailParts=new Map();
async function unpack(file){
 const res=await fetch('data/'+file+'.bin');
 if(!res.ok)throw new Error('Data request failed');
 const data=new Uint8Array(await res.arrayBuffer());
 if(data[0]!==31)return JSON.parse(new TextDecoder().decode(data));
 const stream=new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'));
 return await new Response(stream).json();
}
function originalDetail(r){
 if(!datasets.has(r.id)){
   if(datasets.size>=128)datasets.delete(datasets.keys().next().value);
   let req;
   if(STATIC&&r.vault)req=vault.detail(r);
   else if(STATIC){
     const part=String(r.part);
     if(!detailParts.has(part)){
       if(detailParts.size>=12)detailParts.delete(detailParts.keys().next().value);
       detailParts.set(part,unpack(part).catch(e=>{detailParts.delete(part);throw e}));
     }
     req=detailParts.get(part).then(chunk=>{if(!chunk[r.id])throw Error('Record not in this snapshot');return chunk[r.id]});
   }else req=fetch('/api/detail?id='+encodeURIComponent(r.id)).then(res=>{if(!res.ok)throw Error('Data request failed');return res.json()});
   datasets.set(r.id,req.catch(e=>{datasets.delete(r.id);throw e}));
 }
 return datasets.get(r.id);
}
// ── English: a machine translation for reading ───────────────────────────────
// One switch per agency (German G-BA, French HAS), remembered in this browser, as
// in the Streamlit sidebar. The original stays the record: exports, quotes and
// page links use it, and only translations that passed explorer.reliable() exist.
const LANGUAGE_KEY='emanica.language';
let languages=(()=>{try{return JSON.parse(localStorage.getItem(LANGUAGE_KEY)||'{}')||{}}catch{return {}}})();
const inEnglish=r=>!!(r&&r.en&&languages[r.agency]==='English');
const sourceLanguage=r=>r&&r.agency==='G-BA'?'German':'French';
function setLanguage(agency,value){
 languages={...languages,[agency]:value==='English'?'English':'Original'};
 try{localStorage.setItem(LANGUAGE_KEY,JSON.stringify(languages))}catch{}
}
const englishParts=new Map(),englishDetails=new Map();
function englishFor(r){
 if(!STATIC)return fetch('/api/english?id='+encodeURIComponent(r.id)).then(res=>{if(!res.ok)throw Error('Data request failed');return res.json()});
 const part='en'+r.part;
 if(!englishParts.has(part)){
  if(englishParts.size>=12)englishParts.delete(englishParts.keys().next().value);
  englishParts.set(part,unpack(part).catch(e=>{englishParts.delete(part);throw e}));
 }
 return englishParts.get(part).then(chunk=>chunk[r.id]||{});
}
function translated(d,en){
 if(!en||!Object.keys(en).length)return d;
 const out={...d,_original:d,_english:true};
 for(const [k,v] of Object.entries(en.f||{}))out[k]=v;
 if(en.g)out.groups=(d.groups||[]).map((g,i)=>en.g[i]?{...g,...en.g[i],_original:g}:g);
 if(en.r)out.ratings=(d.ratings||[]).map((o,i)=>en.r[i]?{...o,reasoning:en.r[i],_original:o}:o);
 if(en.c)out.citeEn=en.c;
 const swap=(rows,i,at,text)=>{const y=[...rows[i]];y[at]=text;return y};
 if(en.e)out.econ=(d.econ||[]).map((x,i,all)=>en.e[i]?swap(all,i,5,en.e[i]):x);
 if(en.p)out.passages=(d.passages||[]).map((x,i,all)=>en.p[i]?swap(all,i,2,en.p[i]):x);
 return out;
}
// ── Where a committee quote stands in the committee's own document ─────────────────────
// d.cite (from tools/locate_committee_quotes.py, through publish_site.py) maps each
// sentence of the HAS reasoning and opinion summary, and of the G-BA grounds, to the
// page of the opinion or the Tragende Gründe it was found on; d.citeEn does the same
// for the English. where is ['r', index of the rating] or ['f', field name]; shown is
// the text as displayed; part the quoted stretch of it (all of it when empty).
// Returns {url, name, page, pageEnd, doc} when at least 90% of the stretch was found on
// those pages, else {doc} (the document alone: its page is not known), or null when no
// document is indexed. With whole (a full text, not one quoted sentence), half of it found
// is enough, marked partial. A record page is never offered as the source of a quote.
function committeeCite(d,where,shown,part,whole=false){
 const c=d?.cite;if(!c||!c.d?.length)return null;
 const [kind,at]=where;
 const rating=kind==='r'?d.ratings?.[at]:null;
 const original=kind==='r'?(rating?._original||rating)?.reasoning:(d._original||d)[at];
 const maps=shown===original?c:d.citeEn;
 const segs=kind==='r'?maps?.r?.[at]:maps?.f?.[at];
 const own=c.o!=null?c.d[c.o]:null,doc=own?{url:own[0],name:own[1]}:null;
 if(!segs?.length)return {doc};
 const flat=String(shown||'').replace(/\s+/g,' '),piece=String(part||'').replace(/\s+/g,' ').trim();
 const from=piece?flat.indexOf(piece):0;
 if(from<0)return {doc};
 const to=piece?from+piece.length:flat.length;
 let lo=Infinity,hi=-Infinity,k=-1,covered=0;
 for(let i=0;i+4<segs.length;i+=5){
  const [s,e,p,q,di]=segs.slice(i,i+5);
  if(s<to&&e>from){covered+=Math.min(e,to)-Math.max(s,from);lo=Math.min(lo,p);hi=Math.max(hi,q);if(k<0)k=di}
 }
 const share=covered/Math.max(1,to-from);
 if(k<0||!c.d[k]||share<(whole?0.5:0.9))return {doc};
 return {url:c.d[k][0],name:c.d[k][1],page:lo,pageEnd:hi,doc,partial:share<0.9};
}
// The link beside a quote: the document and page, the document alone, or a plain note.
function citeLink(cite,agency){
 const what=agency==='G-BA'?'Tragende Gründe':'Opinion';
 if(cite?.page){
  const pages=cite.pageEnd&&cite.pageEnd!==cite.page?'pp. '+cite.page+'–'+cite.pageEnd:'p. '+cite.page;
  return `<span class="citation" title="${esc((cite.name||what)+' · '+pages+(cite.partial?' · part of this text was found on these pages, the rest was not located':' · the wording was found on '+(cite.pageEnd&&cite.pageEnd!==cite.page?'these pages':'this page')))}">${link(withPage(cite.url,cite.page),what+', '+pages+(cite.partial?' · part located':''),'pagelink','FileText')}</span>`;
 }
 if(cite?.doc)return `<span class="citation" title="${esc((cite.doc.name||what)+' · this wording was not found on a page of the document')}">${link(cite.doc.url,what+' PDF · page not located','pagelink','FileText')}</span>`;
 return '<small class="citation">No source document indexed</small>';
}
// A citation beside a full committee text (a field title's anchor), or nothing.
function citeAnchor(d,where,text,agency){
 if(!text)return '';
 const c=committeeCite(d,where,text,'',true);
 return c?' '+citeLink(c,agency):'';
}
// What every view shows: the record in the reader's chosen language. If the English
// cannot be loaded, the original is shown rather than nothing.
function detail(r){
 const original=originalDetail(r);
 if(!inEnglish(r))return original;
 if(!englishDetails.has(r.id)){
  if(englishDetails.size>=128)englishDetails.delete(englishDetails.keys().next().value);
  englishDetails.set(r.id,original.then(d=>englishFor(r).then(en=>translated(d,en),e=>{console.warn('English unavailable',e);englishDetails.delete(r.id);return d})));
 }
 return englishDetails.get(r.id);
}
// The Search explorer's cards show each record's indication; its English loads once.
let englishSummaries=null;
function loadEnglishSummaries(){
 if(!englishSummaries)englishSummaries=unpack('english').then(m=>summariesReady=m||{}).catch(e=>{console.warn('English summaries unavailable',e);englishSummaries=null;return {}});
 return englishSummaries;
}
let summariesReady={};
const englishSummary=r=>inEnglish(r)?summariesReady[r.id]:null;
function prepare(r){
 r.brief=briefs[r.id]||[];
 r.de=r.agency==='G-BA';
 r.icer=r.icer||!!ceesp[r.id]||!!econ.opinions[r.id]?.hasIcer;
 r.detailed=r.de?econ.de.includes(r.id):!!econ.opinions[r.id];
 // The two quick switches: any economic evaluation or cost data; any clinical results.
 r.hasEcon=!!(r.detailed||r.econ||r.icer||r.cost);
 r.hasClin=!!(r.clin||r.groups);
 r.evidence=[r.detailed&&'Detailed economics',r.groups&&'Subgroups',r.ratings&&'SMR / ASMR',r.cost&&'Annual costs',r.icer&&'ICER',r.price&&'Pack prices',r.docCount&&'Source documents',r.ev&&'Document evidence'].filter(Boolean);
 r.molecule=norm(r.inn); r.product=norm(r.brand); r.names=r.product+' '+r.molecule+' '+norm((r.aliases||[]).join(' '));
 r.tags=norm(r.topic);
 r.hay=norm([r.brand,r.inn,r.topic,r.terms,r.brief[0],r.ref,r.kind,r.agency,r.outcome].join(' '));
 r.code=key(r.ref);
 r.year=(r.day||'').substring(0,4);
 r.quality=Number(!!r.brief[0])*8+Number(!!(r.groups||r.ratings))*2+Number(!!ceesp[r.id])+Number(!!(r.brief[1]&&r.brief[2]))*0.25+Number(!!r.docCount);
 return r;
}
function matchScore(r,q,parts){
 if(!q)return 1;
 if(r.code===key(q))return 200;
 if(/^(?:ct(?:ap|eval)?|d)\d+$/.test(key(q))){
  return r.ref.split(/[&,/]/).some(a=>key(a)===key(q))?195:0;
 }
 if(r.molecule===q||r.product===q)return 145;
 if(r.names.includes(q))return 115;
 if(parts.some(t=>r.tags.includes(t)))return 85;
 if(parts.some(t=>r.hay.includes(t)))return 68;
 if(q.length>2&&r.code.includes(key(q)))return 65;
 if(q.includes(' ')&&q.split(' ').every(t=>r.hay.includes(t)))return 45;
 return 0;
}
function filterMatches(r,f){
 return (!f.kind?.length||f.kind.includes(r.kind||'Original appraisal'))&&(!f.from||r.year>=f.from)&&(!f.to||(r.year&&r.year<=f.to))&&(!f.evidence.length||f.evidence.every(v=>r.evidence.includes(v)))&&(!f.econ||r.hasEcon)&&(!f.clin||r.hasClin)&&(!f.procedure.length||f.procedure.includes(r.procedure))&&(!f.outcome.length||f.outcome.includes(r.outcome));
}
function search(rows,query,f,sort){
 const q=norm(query), parts=qParts(q), hits=[];
 for(const r of rows){
  if(!filterMatches(r,f))continue;
  let rank=matchScore(r,q,parts);
  if(rank)hits.push([r,(q?rank+r.quality:1)]);
 }
 hits.sort(([a,x],[b,y])=>{
   if(sort==='Relevance'&&(a.kind==='Reimbursement listing')!==(b.kind==='Reimbursement listing')&&(!q||Math.floor(x/10)===Math.floor(y/10)))return a.kind==='Reimbursement listing'?1:-1;
   if(sort==='Relevance'&&x!==y)return y-x;
   if(sort==='Medicine A–Z')return a.brand.localeCompare(b.brand,'en');
   if(sort==='Oldest first')return (a.day||'9999').localeCompare(b.day||'9999');
   return b.day.localeCompare(a.day)||a.brand.localeCompare(b.brand,'en');
 });
 return hits.map(a=>a[0]);
}
function shortOutcome(o){
 return ({'Innovation recognised':'Innovative','Innovation declined':'Innovation declined','Non-reimbursed entry':'Non-reimbursed','Archived assessment':'Archived','Conditional innovation':'Conditional','Early access framework':'Early access','Rapid access framework':'Rapid access','No added benefit proven':'Not proven','Non-quantifiable':'Non-quantifiable','Mixed by subgroup':'Mixed','Considerable added benefit':'Considerable','Major added benefit':'Major benefit','Minor added benefit':'Minor benefit','Extent unspecified':'Unspecified'})[o]||o;
}
function tone(o){
 if(/^(Innovation recognised|Advises coverage|Favourable|Considerable|Major |Access granted|Access renewed|ASMR I{1,3}$|Recommended(?: ·|$)|Granted|Advice in favour)/.test(o))return 'green';
 if(/^(Innovation declined|Advises against|Unfavourable|Access refused|Lesser benefit|SMR insufficient|Not recommended|Refused|Advice against)/.test(o))return 'rose';
 if(/^(Mixed|Conditional|Price |Positive proposal|Negative proposal|Partly recommended)/.test(o))return 'amber';
 if(/^(Minor |Non-quant|ASMR IV|SMR substantial)/.test(o))return 'blue';
 return 'grey';
}
// Some HAS records give a vaccine's every serotype or strain, or a nutrition product's
// every ingredient, as its substance (Prevenar 20 runs to 1,600 characters). Those are
// left out of headings and lists; search and the exports still have them.
const innLabel=t=>{t=String(t||'').replace(/\s+/g,' ').trim();return t.length>80?'':t};
// A HAS brand that runs on with its pharmaceutical form is cut at the first comma.
function shortBrand(t,max=48){
 t=String(t||'').replace(/\s+/g,' ').trim();
 if(t.length<=max)return t;
 const c=t.indexOf(', ');
 if(c>=3&&c<=max)return t.slice(0,c);
 const s=t.slice(0,max);return s.slice(0,Math.max(s.lastIndexOf(' '),max-15))+'…';
}
function summary(r,d){
 return r.brief[0]||d.indication||d.patient_population||d.source_title||r.topic||'No indication recorded in this snapshot.';
}
function comparator(r,d){
 return r.brief[1]||(ceesp[r.id]?ceesp[r.id][3]+' (economic analysis)':null)||d.comparator_therapy||d.comparator||'';
}
function verdict(r,d){
 if(r.international)return d.decision_reasoning||d.decision_raw||d.methodology_note||r.outcome;
 return r.brief[2]||d.added_benefit_assessment||d.decision_reasoning||d.decision_raw||d.decision_simple||r.outcome;
}
const deGroup={'2389':'Women after (neo)adjuvant endocrine therapy','2390':'Men after (neo)adjuvant endocrine therapy','2391':'Women after endocrine therapy for advanced disease','2392':'Men after endocrine therapy for advanced disease'};
const translateFinding={'Es liegen keine bewertbaren Daten vor.':'No assessable data.','Es liegen keine Daten vor.':'No data available.','Kein für die Nutzenbewertung relevanter Unterschied.':'No difference relevant to the assessment.','Vorteil im Gesamtüberleben.':'Overall survival advantage.','Keine für die Nutzenbewertung relevanten Unterschiede.':'No differences relevant to the assessment.'};

