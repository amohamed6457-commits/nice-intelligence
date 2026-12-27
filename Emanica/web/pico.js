'use strict';
// PICO screening search, after the HTA PICO Search Pipeline guide:
//  1. read the question into PICO slots and expand each into English, German and French wording;
//  2. rank records on two tracks, keywords (BM25) and concepts, merged by reciprocal rank fusion (k = 60);
//     on the public site, once the records are embedded, a third track ranks them by meaning;
//  3. sort them into match levels, relaxing the question so a search never comes back empty;
//  4. give every result a one-line reason built from the slots it matched.
// When the public site's /api/pico is configured, Claude also reads the question and
// reranks the top 30; these rules always run first and stay the fallback.
const picoSearch=(()=>{
 const pad=t=>' '+t+' ';
 // Words of four letters or fewer must stand alone; longer ones may begin a longer word
 // (German compounds, plurals); '*' matches inside a word; 're:' is a regular expression.
 const compile=w=>{
  if(w.startsWith('re:')){try{const rx=new RegExp(w.slice(3));return t=>rx.test(t)}catch{return ()=>false}}
  if(w.startsWith('*')){const x=w.slice(1);return t=>t.includes(x)}
  return w.length<=4?t=>t.includes(' '+w+' '):t=>t.includes(' '+w);
 };
 const concept=(kind,id,label,words,test)=>{
  words=[...new Set(words.map(w=>w.startsWith('re:')||w.startsWith('*')?w:norm(w)).filter(Boolean))];
  const tests=words.map(compile);
  return {kind,id,label,words,test:test||(t=>tests.some(f=>f(t)))};
 };

 // ── Lexicon: everything here is matched on normalised text (lower case, no accents) ──
 const FIRST=['first line','1l','1st line','frontline','front line','previously untreated','not previously treated','treatment naive','therapy naive','untreated','no prior','erstlinie','nicht vorbehandelt','unbehandelt','therapienaiv','premiere ligne','1re ligne','1ere ligne','non pretraite','non traite','jamais traite','naive','naif','naifs'];
 const NEGATED=['not previously treated','nicht vorbehandelt','non pretraite','non pretraites','non traite','non traites','previously untreated','bisher unbehandelt'];
 const LATER=['second line','2l','2nd line','third line','3l','later line','subsequent line','previously treated','pretreated','pre treated','pretreatment','pre treatment','vorbehandlung','prealablement traite','after failure','failure of','after progression','progressed','progression on','progression after','disease progression','after prior','prior therapy','prior treatment','at least one prior','refractory','relapsed','inadequate response','inadequately controlled','not adequately controlled','intolerant','zweitlinie','vorbehandelt','nach versagen','versagen','nach progress','nach vorheriger','nach mindestens','rezidiviert','refraktar','unzureichend','nicht ausreichend','deuxieme ligne','2e ligne','2eme ligne','troisieme ligne','pretraite','apres echec','echec','apres progression','apres au moins','en rechute','refractaire','reponse insuffisante','insuffisamment controle'];
 const firstTests=FIRST.map(w=>compile(norm(w))),laterTests=LATER.map(w=>compile(norm(w)));
 const isFirst=t=>firstTests.some(f=>f(t));
 const isLater=t=>{for(const n of NEGATED)t=t.split(' '+n+' ').join(' erstlinie ');return laterTests.some(f=>f(t))};
 const LINES={
  '1L':concept('line','1L','first line',FIRST,isFirst),
  '2L':concept('line','2L','previously treated (second line or later)',LATER,isLater),
  maint:concept('line','maint','maintenance',['maintenance','erhaltungstherapie','erhaltung','entretien']),
  adj:concept('line','adj','adjuvant',['adjuvant','adjuvante']),
  neo:concept('line','neo','neoadjuvant or perioperative',['neoadjuvant','neo adjuvant','perioperativ','perioperatoire','perioperative'])
 };
 const lex=(kind,rows)=>rows.map(([id,label,words])=>concept(kind,id,label,words));
 // 'ohne sensitivierende EGFR-Mutation', 'without EGFR or ALK', 'EGFR wild-type': a biomarker
 // counts only where it is not ruled out within the few words before or after it.
 const NEG_BEFORE=/ (?:ohne|without|no|not|non|sans|pas|nicht|keine?n?|kein|absence|ausgenommen|except|excluding|ausser|hors|negative for|negativ fur|wild type) /;
 const NEG_AFTER=/^ ?(?:\S+ ){0,2}(?:wild|wt|negativ|negati|neg|nicht nachgewiesen|not detected|absent)/;
 function affirmed(words,polar){
  const ws=words.map(w=>norm(w)).filter(Boolean);
  return t=>{
   for(const w of ws){
    let at=t.indexOf(' '+w);
    while(at>=0){
     const end=at+1+w.length,before=t.slice(Math.max(0,at-48),at+1),after=t.slice(end,end+28);
     const whole=w.length>4||t[end]===' ';
     if(whole&&!NEG_BEFORE.test(before)&&(polar||!NEG_AFTER.test(after)))return true;
     at=t.indexOf(' '+w,at+1);
    }
   }
   return false;
  };
 }
 function denied(words){
  const ws=words.map(w=>norm(w)).filter(Boolean),yes=affirmed(words,false);
  return t=>{
   if(yes(t))return false;
   for(const w of ws){let at=t.indexOf(' '+w);while(at>=0){const end=at+1+w.length;if((w.length>4||t[end]===' ')&&(NEG_BEFORE.test(t.slice(Math.max(0,at-48),at+1))||NEG_AFTER.test(t.slice(end,end+28))))return true;at=t.indexOf(' '+w,at+1)}}
   return false;
  };
 }
 // Specific before general: 'HER2-positive' is read before 'HER2', 'KRAS G12C' before 'KRAS'.
 const BIOMARKERS=lex('biomarker',[
  ['HER2+','HER2-positive',['her2 positive','her2 positiv','her2 positif','her2+','her2 overexpress','her2 uberexprim','surexpression her2','her2 amplif']],
  ['HER2-','HER2-negative or HER2-low',['her2 negative','her2 negativ','her2 negatif','her2 low','her2 niedrig','her2 faible','her2 ultralow']],
  ['HER2','HER2',['her2','erbb2']],
  ['HR+','hormone receptor-positive',['hormone receptor positive','hormonrezeptor positiv','hormonrezeptorpositiv','hr positive','hr+','recepteurs hormonaux positifs','rh+','rh positive','estrogen receptor positive','oestrogen receptor positive','er+','er positive','re positive','ro positive','ostrogenrezeptor positiv','recepteurs aux oestrogenes positifs']],
  ['TN','triple-negative',['triple negative','triple negativ','triple negatif','tnbc']],
  ['KRASG12C','KRAS G12C',['kras g12c','g12c']],
  ['KRAS','KRAS',['kras']],
  ['T790M','EGFR T790M',['t790m']],
  ['EX19','EGFR exon 19 deletion',['exon 19','ex19del','del19']],
  ['L858R','EGFR L858R',['l858r']],
  ['EX20','EGFR exon 20 insertion',['exon 20']],
  ['EGFR','EGFR',['egfr','epidermal growth factor receptor','epidermalen wachstumsfaktor','facteur de croissance epidermique']],
  ['ALK','ALK',['alk','anaplastic lymphoma kinase','anaplastische lymphomkinase','kinase du lymphome anaplasique']],
  ['ROS1','ROS1',['ros1']],
  ['BRAF','BRAF V600',['braf','v600']],
  ['PDL1','PD-L1 expression',['pd l1 expression','pd l1 exprim','pd l1 positiv','pd l1 positive','pd l1 high','pd l1 50','pd l1 1','pd l1 tps','pd l1 cps','tps','cps']],
  ['BRCA','BRCA or HRD',['brca','hrd','homologous recombination','homologe rekombination','recombinaison homologue']],
  ['MSI','MSI-H or dMMR',['msi h','msi high','microsatellite instability','mikrosatelliteninstabilitat','instabilite microsatellitaire','dmmr','mismatch repair','mismatch reparatur']],
  ['FLT3','FLT3',['flt3']],['IDH1','IDH1',['idh1']],['IDH2','IDH2',['idh2']],['NTRK','NTRK fusion',['ntrk']],
  ['METEX14','MET exon 14',['met exon 14','metex14','exon 14 skipping']],
  ['RET','RET',['ret fusion','ret positive','ret positiv','ret mutated','ret mutiert','ret mutation','ret alteration','fusion du gene ret']],
  ['PIK3CA','PIK3CA',['pik3ca']],['ESR1','ESR1',['esr1']],
  ['F508DEL','CFTR F508del',['f508del','f508 del','delta f508','df508']],['GATING','CFTR gating mutation',['gating mutation','gating mutations','gating mutationen','mutation de gating','mutations de gating','g551d']],['FGFR','FGFR',['fgfr']],['BCMA','BCMA',['bcma']],
  ['CLDN18','Claudin 18.2',['cldn18','claudin 18','claudine 18']],['CD19','CD19',['cd19']],['CD20','CD20',['cd20']],['CD30','CD30',['cd30']],['CD38','CD38',['cd38']],
  ['PH+','Philadelphia chromosome or BCR-ABL',['philadelphia','ph+','bcr abl']],
  ['TP53','del(17p) or TP53',['17p','tp53']]
 ]).map(c=>({...c,test:affirmed(c.words,['HER2-','TN','HR+','HER2+'].includes(c.id)),denied:denied(c.words)}));
 const STAGES=lex('stage',[
  ['MET','metastatic',['metastas','metastatic','metastatique']],
  ['LA','locally advanced',['locally advanced','lokal fortgeschritten','localement avance']],
  ['ADV','advanced',['advanced','fortgeschritten','avance']],
  ['UNRES','unresectable',['unresectable','non resectable','non resecable','nicht resezierbar','irresektabel','inoperable','inoperabel','non operable']],
  ['EARLY','early stage',['early','fruhe','fruhen','precoce','localised','localized','lokalisiert']],
  ['MODSEV','moderate to severe',['moderate to severe','moderately to severely','mittelschwer','modere a severe','moderee a severe','moderees a severes']]
 ]);
 const POPULATIONS=lex('population',[
  ['ADULT','adults',['adult','erwachsen','adulte']],
  ['CHILD','children',['child','paediatric','pediatric','kinder','padiatr','enfant','pediatrique','infant','saugling','nourrisson']],
  ['ADOL','adolescents',['adolescent','jugendlich']],
  ['ELDER','older adults',['elderly','older patients','older adults','alteren','sujets ages','patients ages','65 years','65 jahr','65 ans']]
 ]);
 // Comparators and prior treatments named as a class; single medicines are read separately.
 const CLASSES=lex('class',[
  ['PLAT','platinum-based chemotherapy',['platinum','platin','cisplatin','carboplatin','oxaliplatin','sels de platine','doublet de platine']],
  ['CHEMO','chemotherapy',['chemotherapy','chemo','chemotherapie','chimiotherapie','cytotoxic','zytostatisch','cytotoxique']],
  ['BSC','best supportive care',['best supportive care','bsc','supportive care','soins de support','unterstutzende behandlung','palliative care']],
  ['WAIT','watchful waiting',['watchful waiting','beobachtendes abwarten','abwartend','active surveillance','surveillance active']],
  ['TPC',"physician's choice",['physician s choice','physicians choice','investigator s choice','treatment of physician','arztlicher massgabe','arztliche massgabe','patientenindividuell','choix du medecin','choix de l investigateur']],
  ['PBO','placebo',['placebo']],
  ['IO','PD-1 or PD-L1 inhibitor',['pd 1','pd1','pd l1 inhibitor','checkpoint','immunotherapy','immuntherapie','immunotherapie','pembrolizumab','nivolumab','atezolizumab','durvalumab','cemiplimab','tislelizumab']],
  ['EGFRTKI','EGFR tyrosine kinase inhibitor',['egfr tki','egfr tyrosine kinase','egfr tyrosinkinase','gefitinib','erlotinib','afatinib','osimertinib','dacomitinib']],
  ['TKI','tyrosine kinase inhibitor',['tyrosine kinase inhibitor','tki','tyrosinkinase','inhibiteur de tyrosine kinase','inhibiteurs de tyrosine kinase']],
  ['ENDO','endocrine therapy',['endocrine','endokrin','hormonotherapie','hormone therapy','antihormon','aromatase','letrozol','anastrozol','exemestan','tamoxifen','fulvestrant']],
  ['INSULIN','insulin',['insulin','insuline']],
  ['METFORMIN','metformin',['metformin']],
  ['SU','sulfonylurea',['sulfonylurea','sulfonylharnstoff','sulfamide','sulfonylure','glimepirid','glibenclamid','gliclazid']],
  ['DPP4','DPP-4 inhibitor',['dpp 4','dpp4','*gliptin']],
  ['SGLT2','SGLT2 inhibitor',['sglt2','sglt 2','*gliflozin']],
  ['GLP1','GLP-1 receptor agonist',['glp 1','glp1','*glutid']],
  ['TNF','TNF inhibitor',['tnf','anti tnf','adalimumab','etanercept','infliximab','certolizumab','golimumab']],
  ['JAK','JAK inhibitor',['jak inhibitor','anti jak','jak hemmer','januskinase','inhibiteur de jak','inhibiteurs de jak','tofacitinib','baricitinib','upadacitinib','filgotinib']],
  ['CDK46','CDK4/6 inhibitor',['cdk4 6','cdk 4 6','palbociclib','ribociclib','abemaciclib']],
  ['CSDMARD','conventional DMARD',['csdmard','conventional dmard','conventional synthetic dmard','klassische dmard','klassischen dmard','dmard conventionnel','leflunomid','sulfasalazin','hydroxychloroquin']],
  ['MTX','methotrexate',['methotrexat']],
  ['STEROID','corticosteroids',['corticosteroid','kortikosteroid','corticoide','glucocorticoid','glukokortikoid','prednison','prednisolon','dexamethason']],
  ['STATIN','statins',['statin','*vastatin']],
  ['VKA','vitamin K antagonists',['vitamin k antagonist','warfarin','phenprocoumon','acenocoumarol','avk']],
  ['VEGF','anti-VEGF therapy',['vegf','bevacizumab','ranibizumab','aflibercept','ramucirumab']],
  ['BTKI','BTK inhibitor',['btk','ibrutinib','acalabrutinib','zanubrutinib']],
  ['CD20AB','anti-CD20 antibody',['rituximab','obinutuzumab','ofatumumab','anti cd20']],
  ['HMA','hypomethylating agent',['azacitidin','decitabin','hypomethyl']],
  ['IFN','interferon',['interferon','peginterferon']]
 ]);
 // A broader condition for the last fallback ('Broader disease precedent').
 const PARENT={'Non-small cell lung cancer':'Lung cancer','Small cell lung cancer':'Lung cancer','Triple-negative breast cancer':'Breast cancer',
  'Type 1 diabetes':'Diabetes','Type 2 diabetes':'Diabetes','Chronic lymphocytic leukaemia':'Leukaemia','Acute myeloid leukaemia':'Leukaemia',
  'Chronic myeloid leukaemia':'Leukaemia','Acute lymphoblastic leukaemia':'Leukaemia','Diffuse large B-cell lymphoma':'Lymphoma',
  'Follicular lymphoma':'Lymphoma','Mantle cell lymphoma':'Lymphoma','Non-Hodgkin lymphoma':'Lymphoma','Hodgkin lymphoma':'Lymphoma',
  'Ulcerative colitis':'Inflammatory bowel disease',"Crohn's disease":'Inflammatory bowel disease'};
 const SHORT={'Non-small cell lung cancer':'NSCLC','Small cell lung cancer':'SCLC','Triple-negative breast cancer':'TNBC','Chronic lymphocytic leukaemia':'CLL',
  'Acute myeloid leukaemia':'AML','Chronic myeloid leukaemia':'CML','Acute lymphoblastic leukaemia':'ALL','Diffuse large B-cell lymphoma':'DLBCL'};
 const MARKER=/ (?:vs|versus|compared (?:with|to)|against|comparator|comparators|gegenuber|im vergleich (?:zu|mit)|vergleichstherapie|zvt|contre|par rapport (?:a|au|aux)|comparateur|comparateurs) /;
 const PRIOR=/ (?:after|following|post|failing|failure of|progression on|progressed on|controlled on|inadequate response to|inadequately controlled on|intolerant to|intolerant of|intolerance to|refractory to|resistant to|previously treated with|pretreated with|exposed to|despite|nach|versagen|unzureichend|apres|echec (?:de|du|des)|reponse inadequate a) /g;
 const STOP=new Set(('a an and or the of in on with for to by at from as is are be was were who which that this these those than not no without into over under per '+
  'patient patients people adult adults treatment treated therapy therapies disease diseases line lines plus combination drug drugs medicine medicines appraisal appraisals precedent precedents '+
  'der die das und oder mit von zu im in den dem des ein eine einer eines bei fur auf als nach nicht ist sind wird werden patienten patientinnen behandlung therapie '+
  'le la les des du de et ou en au aux pour par avec dans sur un une chez traitement therapie vs versus').split(' '));
 const SUFFIX=/(?:mab|tinib|rafenib|ciclib|parib|lisib|platin|taxel|tecan|rubicin|gliflozin|gliptin|glutid|glutide|formin|previr|asvir|buvir|tegravir|navir|virine|cept|degib|zomib|limus|lukast|sartan|olol|dipine|vastatin|xaban|gatran|lutamid|lutamide|relix|mustin|fosfamid|fosfamide|leucel|mycin|cillin|floxacin|conazol|prazol|setron|triptan|gepant|stim|kinra|siran|nersen)$/;
 // Words found in INNs that are not medicines on their own.
 const GENERIC=new Set('human sodium potassium calcium magnesium acid hydrochloride factor virus vaccine vaccines toxin alfa beta gamma pegol recombinant conjugate conjugated surface antigen antibody antibodies immunoglobulin influenza hepatitis tetanus pertussis diphtheria pneumococcal meningococcal combination extract allergen pollen fixed dose cells cell autologous allogeneic genetically modified purified inactivated live attenuated strain'.split(' '));
 const stem=w=>w.length>6?w.slice(0,6):w;
 const tokens=t=>t.split(' ').filter(w=>w&&(w.length>=3||/\d/.test(w))&&!STOP.has(w)).map(stem);
 const medicine=name=>{const ws=name.split(' ').filter(w=>w.length>=3&&!STOP.has(w)).map(stem);return concept('medicine',name,name,[name],t=>ws.length>0&&ws.every(w=>t.includes(' '+w)))};
 const covers=(cls,med)=>med.kind==='medicine'&&med.id.split(' ').some(w=>cls.words.some(x=>!x.startsWith('*')&&!x.includes(' ')&&stem(x)===stem(w)));

 // ── Index of every record, built once per page load ─────────────────────────────
 // reset() drops it when records join (pilot access unlocked); a build already under
 // way is then discarded rather than kept.
 let index=null,building=null,generation=0;
 function reset(){index=null;building=null;generation++}
 function prepare(){
  meaningOn();   // the vectors (public site only) download while the visitor types
  if(index)return Promise.resolve(index);
  if(building)return building;
  const g=generation;
  const build=Promise.all([unpack('pico').catch(()=>({})),loadEnglishSummaries()]).then(([px,en])=>{
   const docs=[],drugs=new Set();
   for(const r of all){
    const p=px[r.id],g=p?p[2]:[];
    const pn=t=>pad(norm(screening.prenorm(t)));
    const english=en?.[r.id]||summariesReady[r.id]||'';
    const ind=pn([r.summary,english,r.brief?.[0],r.terms,r.topic].join(' '));
    const sub=pn(g.map(x=>x[1]+' '+x[2]).join(' '));
    const cmp=pn(p?[p[0],p[1],...g.map(x=>x[3]+' '+x[4])].join(' '):'');
    const toks=tokens((r.names+ind+sub+cmp).trim());
    docs.push({r,ind,sub,cmp,nm:pad(r.names),toks,px:p||null,en:english,comparator:p?(p[1]||p[0]||g.map(x=>x[4]||x[3]).find(Boolean)||''):''});
    for(const w of r.molecule.split(' '))if(w.length>=5&&!STOP.has(w)&&!GENERIC.has(w))drugs.add(w);
    if(r.product.length>=5&&!r.product.includes(' ')&&!GENERIC.has(r.product))drugs.add(r.product);
   }
   const avg=docs.reduce((n,d)=>n+d.toks.length,0)/Math.max(1,docs.length);
   const conditions=(typeof conditionGroups==='undefined'?[]:conditionGroups).map(([label,triggers,words])=>({
    label,triggers,c:concept('indication',label,SHORT[label]||label,words)}));
   for(const k of conditions.flatMap(c=>[...c.triggers,...c.c.words]))drugs.delete(k);
   for(const c of [...BIOMARKERS,...STAGES,...POPULATIONS,...CLASSES,...Object.values(LINES)])for(const w of c.words)for(const x of w.split(' '))if(!SUFFIX.test(x))drugs.delete(x);
   for(const w of [...drugs])if(/^(?:[a-z]+(?:ive|ion|ity|ent|ant|ous|ung|ique|ite|eur|ale|aux|ing|ness|ment|lich|isch)|severe|chronic|acute|negatif|positif)$/.test(w)&&!SUFFIX.test(w))drugs.delete(w);
   const made={docs,avg,drugs,conditions,byLabel:new Map(conditions.map(c=>[c.label,c]))};
   if(g===generation)index=made;
   return made;
  }).finally(()=>{if(building===build)building=null});
  building=build;
  return build;
 }

 // ── Step 1: read the question into slots ──────────────────────────────────────────
 function parse(question,fields={}){
  const q={question,indication:[],parent:[],biomarker:[],line:[],stage:[],population:[],intervention:[],comparator:[],prior:[],free:[],notes:[]};
  let text=pad(norm(screening.prenorm(question)));
  const comp=pad(norm(fields.c||'')),inter=pad(norm(fields.i||''));
  // Medicines and classes after 'vs' are comparators; after 'after' or 'nach', prior treatment.
  let head=text,tail='';
  const m=text.match(MARKER);
  if(m){head=text.slice(0,m.index)+' ';tail=' '+text.slice(m.index+m[0].length)}
  const priorSpans=[];for(const p of head.matchAll(PRIOR))priorSpans.push(p.index+p[0].length);
  const inPrior=pos=>priorSpans.some(s=>pos>=s-1&&pos-s<40);
  let headNoPrior=head;for(const s of priorSpans)headNoPrior=headNoPrior.slice(0,s)+' '.repeat(Math.max(0,Math.min(40,headNoPrior.length-s)))+headNoPrior.slice(s+40);
  // Remove what a concept matched, as compile() matches it: words of four letters or fewer
  // whole, longer ones with whatever ends them ('child' takes 'children' too).
  const take=(t,re)=>{let out=t;for(const w of re){if(w.startsWith('re:')||w.startsWith('*'))continue;out=w.length<=4?out.split(' '+w+' ').join(' '):out.replace(new RegExp(' '+w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\S*','g'),' ')}return out};
  // conditions: longest trigger first, so 'non small cell lung cancer' is not read as SCLC
  const found=[];
  for(const c of index.conditions)for(const t of c.triggers)if(t.length>=2&&text.includes(' '+t+' '))found.push([t,c]);
  for(const c of index.conditions)if(!found.some(f=>f[1]===c)&&c.c.words.some(w=>!w.startsWith('re:')&&w.length>=6&&text.includes(' '+w)))found.push([c.c.words.find(w=>!w.startsWith('re:')&&w.length>=6&&text.includes(' '+w)),c]);
  found.sort((a,b)=>b[0].length-a[0].length);
  let rest=text;
  for(const [t,c] of found){
   if(!rest.includes(' '+t))continue;
   rest=rest.split(' '+t).join(' ');
   if(!q.indication.includes(c.c))q.indication.push(c.c);
  }
  // keep the most specific condition when one contains another ('NSCLC' over 'Lung cancer')
  q.indication=q.indication.filter(c=>!q.indication.some(o=>o!==c&&PARENT[o.id]===c.id));
  for(const c of q.indication){const p=index.byLabel.get(PARENT[c.id]);if(p&&!q.parent.includes(p.c))q.parent.push(p.c)}
  const pick=(list,slot,t)=>{for(const c of list)if(c.test(t)&&!q[slot].some(x=>x.id===c.id)){q[slot].push(c);t=take(t,c.words)}return t};
  // 'PD-L1 inhibitor' names a medicine class, not the biomarker
  rest=pick(BIOMARKERS,'biomarker',rest.replace(/ pd l?1 (?:inhibitors?|antibod(?:y|ies)|blockers?|hemmer|inhibiteurs?) /g,' '));
  if(q.biomarker.some(b=>b.id==='HER2+'||b.id==='HER2-'))q.biomarker=q.biomarker.filter(b=>b.id!=='HER2');
  if(q.biomarker.some(b=>['T790M','EX19','L858R','EX20'].includes(b.id))&&!q.biomarker.some(b=>b.id==='EGFR'))q.biomarker.unshift(BIOMARKERS.find(b=>b.id==='EGFR'));
  if(q.indication.some(c=>c.id==='Triple-negative breast cancer'))q.biomarker=q.biomarker.filter(b=>b.id!=='TN');
  for(const id of ['1L','2L','maint','adj','neo'])if(LINES[id].test(head+tail)){q.line.push(LINES[id]);rest=take(rest,LINES[id].words)}
  if(q.line.some(l=>l.id==='1L')&&q.line.some(l=>l.id==='2L')&&isFirst(head)&&!isLater(head))q.line=q.line.filter(l=>l.id!=='2L');
  rest=pick(STAGES,'stage',rest);
  if(q.stage.some(s=>s.id==='LA'))q.stage=q.stage.filter(s=>s.id!=='ADV');
  rest=pick(POPULATIONS,'population',rest);
  // medicines and classes, by position
  const drugAt=(t,i)=>{const w=t[i];return w&&rest.includes(' '+w+' ')&&(index.drugs.has(w)||(w.length>=6&&SUFFIX.test(w)))};
  const words=text.trim().split(' '),starts=[];
  {let p=1;for(const w of words){starts.push(p);p+=w.length+1}}
  for(let i=0;i<words.length;i++){
   const at=starts[i];
   if(!drugAt(words,i))continue;
   let j=i;while(drugAt(words,j+1))j++;
   const name=words.slice(i,j+1).join(' ');i=j;
   const c=medicine(name);
   const slot=m&&at>=head.length?'comparator':inPrior(at)?'prior':'intervention';
   if(!q[slot].some(x=>x.id===name))q[slot].push(c);
   rest=take(rest,[name]);
  }
  for(const c of CLASSES){
   const inHead=c.test(head),inTail=tail&&c.test(tail);
   if(inTail&&!q.comparator.some(x=>x.id===c.id||covers(c,x)))q.comparator.push(c);
   if(inHead){
    const at=c.words.map(w=>head.indexOf(' '+w)).filter(i=>i>=0).sort((a,b)=>a-b)[0]??-1;
    if(inPrior(at+1)&&!q.prior.some(x=>x.id===c.id||covers(c,x)))q.prior.push(c);
    else if(!q.intervention.length&&!q.comparator.length&&!q.prior.some(x=>x.id===c.id))q.free.push(...c.words.slice(0,2));
   }
   if(inHead||inTail)rest=take(rest,c.words);
  }
  // 'platinum-based chemotherapy' names one comparator, not chemotherapy in general
  if(q.comparator.some(c=>c.id==='PLAT'))q.comparator=q.comparator.filter(c=>c.id!=='CHEMO');
  // single medicines covered by a class already named stay inside that class
  q.comparator=q.comparator.filter(c=>c.kind!=='medicine'||!q.comparator.some(o=>o.kind==='class'&&o.words.includes(c.id)));
  q.intervention=q.intervention.filter(c=>!q.comparator.some(o=>o.id===c.id));
  if(q.prior.length&&!q.line.some(l=>l.id==='2L'))q.line.push(LINES['2L']);
  // the structured fields add to the question
  if(inter.trim())for(const n of inter.trim().split(/ (?:and|plus|und|et) /))if(n.trim()&&!q.intervention.some(x=>x.id===n.trim()))q.intervention.push(medicine(n.trim()));
  if(comp.trim()){
   const cls=CLASSES.filter(c=>c.test(comp));
   for(const c of cls)if(!q.comparator.some(x=>x.id===c.id))q.comparator.push(c);
   if(!cls.length&&!q.comparator.some(x=>x.id===comp.trim()))q.comparator.push(medicine(comp.trim()));
  }
  // the intervention as regimens of required and optional medicines (screening.js): the
  // Intervention box first; medicines in the question's own words that it leaves out join it
  const fromField=screening.regimens(fields.i||''),fromText=screening.regimens(headNoPrior);
  let regs=fromField.length?fromField:fromText;
  if(fromField.length&&fromText.length){
   const keys=new Set(fromField.flatMap(g=>[...g.required,...g.optional].map(x=>x.key)));
   const extra=fromText.flatMap(g=>g.required).filter(x=>!keys.has(x.key));
   if(extra.length)regs=fromField.map(g=>{const req=[...g.required,...extra];return {...g,required:req,label:req.map(x=>x.label).join(' + ')+(g.optional.length?' ± '+g.optional.map(x=>x.label).join(' ± '):'')}});
  }
  q.regimens=regs;
  q.interClass=!regs.length&&fields.i?CLASSES.filter(c=>c.test(pad(norm(fields.i)))):[];
  q.comparatorLabel=(fields.c||'').trim()||labelOf(q.comparator);
  // what is left: words that still narrow the search (a rare disease, a trial name)
  const left=rest.split(' ').filter(w=>w.length>=3&&!STOP.has(w)&&!/^(?:vs|versus|compared|against|after|following|nach|apres|gegenuber|contre|mutated|mutation|mutations|mutiert|positive|negative|chemo|based|basiert|containing|haltig|inhibitor|inhibitors|naive|untreated|stage|setting)$/.test(w));
  q.free.push(...left);
  if(!q.indication.length&&left.length){
   const ws=[...new Set(left.map(stem))];
   const need=Math.max(1,Math.ceil(ws.length*0.6));
   q.indication.push(concept('indication','words',left.join(' '),left,t=>{let n=0;for(const w of ws)if(t.includes(' '+w))n++;return n>=need}));
   q.notes.push('“'+left.join(' ')+'” is not in the condition vocabulary, so it is matched word by word.');
  }
  return screening.prepareQuestion(q,question,fields);
 }

 // ── Step 2: two tracks, merged by reciprocal rank fusion ─────────────────────────
 const lineText=d=>d.ind+d.sub;
 function slots(q,d){
  const has=c=>c.test(d.ind)||c.test(d.sub);
  const ind=q.indication.length?q.indication.some(has):null;
  const parent=q.parent.length?q.parent.some(has):null;
  const bio=q.biomarker.length?q.biomarker.every(has):null;
  const t=lineText(d);
  const priorHit=q.prior.some(c=>has(c)&&!c.test(d.nm));
  const line=q.line.length?(q.line.some(l=>l.test(t))||priorHit):null;
  const known=d.cmp.trim().length>0;
  const cmp=q.comparator.length?(known?q.comparator.some(c=>c.test(d.cmp)):false):null;
  const inter=q.intervention.length?q.intervention.some(c=>c.test(d.nm)):null;
  return {ind,parent,bio,line,cmp,inter,known,prior:priorHit,stage:q.stage.filter(has),pop:q.population.filter(has)};
 }
 const WEIGHT={indication:3,parent:1.5,biomarker:2.5,line:2,prior:1.5,comparator:2,intervention:3,stage:1,population:.7};
 function rank(q,docs,m){
  // Track A: BM25 over every word of the record, with the question's expanded wording
  const qt=new Set([...q.free,...['indication','biomarker','stage','population','intervention','comparator','prior'].flatMap(k=>q[k].flatMap(c=>c.words))]
   .filter(w=>!w.startsWith('re:')).map(w=>w.replace(/^\*/,'')).flatMap(w=>tokens(w)));
  const n=docs.length,tf=new Map(),df=new Map();
  docs.forEach((d,i)=>{
   let hit=null;
   for(const w of d.toks)if(qt.has(w)){hit??=new Map();hit.set(w,(hit.get(w)||0)+1)}
   if(hit){tf.set(i,hit);for(const w of hit.keys())df.set(w,(df.get(w)||0)+1)}
  });
  const bm=[];
  for(const [i,hit] of tf){
   const len=docs[i].toks.length;let s=0;
   for(const [w,f] of hit){const idf=Math.log(1+(n-df.get(w)+.5)/(df.get(w)+.5));s+=idf*f*2.2/(f+1.2*(.25+.75*len/index.avg))}
   bm.push([i,s]);
  }
  bm.sort((a,b)=>b[1]-a[1]);
  // Track B: the question's concepts, each counted once, weighted by how rare it is
  const cs=['indication','biomarker','line','prior','comparator','intervention','stage','population'].flatMap(k=>q[k].map(c=>[k,c]));
  if(!q.indication.length)cs.push(...q.parent.map(c=>['parent',c]));
  const hits=cs.map(([k,c])=>{
   const set=new Set();
   docs.forEach((d,i)=>{const ok=k==='comparator'?c.test(d.cmp):k==='intervention'?c.test(d.nm):k==='line'?c.test(lineText(d)):(c.test(d.ind)||c.test(d.sub));if(ok)set.add(i)});
   return [k,c,set];
  });
  const total=hits.reduce((s,[k,,set])=>s+WEIGHT[k]*Math.log(1+n/(1+set.size)),0)||1;
  const cscore=new Map();
  for(const [k,,set] of hits){const w=WEIGHT[k]*Math.log(1+n/(1+set.size));for(const i of set)cscore.set(i,(cscore.get(i)||0)+w/total)}
  const cv=[...cscore].sort((a,b)=>b[1]-a[1]);
  // RRF: 1/(60 + rank in each list); raw scores are on different scales
  const rrf=new Map();
  bm.forEach(([i],r)=>rrf.set(i,(rrf.get(i)||0)+1/(60+r+1)));
  cv.forEach(([i],r)=>rrf.set(i,(rrf.get(i)||0)+1/(60+r+1)));
  // Track C: meaning, when the question's vector is at hand. Its 300 closest records join
  // the fusion at half the weight of the other two, so it reorders and lifts records that
  // share no words with the question, without outvoting a strong keyword match.
  let near=null;
  if(m?.vector){
   closeness(m.data,m.vector,docs).sort((a,b)=>b[1]-a[1]).slice(0,300).forEach(([i],r)=>rrf.set(i,(rrf.get(i)||0)+.5/(60+r+1)));
  }
  // A condition the vocabulary does not know: its own vector (the condition's words alone,
  // so 'in children' cannot pull in other children's medicines) picks the closest records,
  // which levels() may let in as broader precedents.
  if(m?.condition){
   const mv=closeness(m.data,m.condition,docs).sort((a,b)=>b[1]-a[1]);
   let s1=0,s2=0;for(const [,s] of mv){s1+=s;s2+=s*s}
   const mu=s1/Math.max(1,mv.length),sd=Math.sqrt(Math.max(1e-12,s2/Math.max(1,mv.length)-mu*mu));
   near=new Map(mv.slice(0,NEAR).filter(([,s])=>(s-mu)/sd>=2.5).map(([i],r)=>[i,r]));
   mv.slice(0,NEAR).forEach(([i],r)=>rrf.set(i,(rrf.get(i)||0)+.5/(60+r+1)));
  }
  return {rrf,bm:new Map(bm),concept:cscore,qt,near};
 }

 // ── Step 3: tiers, from each record's best eligibility unit (screening.js) ─────────
 // Exact: every criterion confirmed. Direct: the same medicine, a criterion unknown or
 // different. Contextual: another medicine for this population. Unresolved: too little
 // text to tell. Excluded: the record contradicts the question; hidden by default and
 // kept in the export.
 const LEVELS=screening.TIERS;
 const HER2POS=/ her2 (?:positiv|positif|overexpress|uberexprim|amplif)| surexpression her2 /,HER2NEG=/ her2 (?:negativ|negatif|low|niedrig|faible|ultralow)/;
 const HRPOS=/ (?:hormone receptor positive|hormonrezeptor positiv|hormonrezeptorpositiv|hr positive|hr\+|rh positive|rh\+|er positive|er\+|recepteurs hormonaux positifs|estrogen receptor positive|oestrogen receptor positive)/;
 const HRNEG=/ (?:hormone receptor negative|hormonrezeptor negativ|hr negative|rh negative|er negative|recepteurs hormonaux negatifs|estrogen receptor negative|oestrogen receptor negative)/,TNX=/ (?:triple negativ|triple negatif|tnbc)/;
 function opposite(b,t){
  if(b.id==='HER2-')return HER2POS.test(t)&&!HER2NEG.test(t)?'covers HER2-positive disease':'';
  if(b.id==='HER2+')return (HER2NEG.test(t)||TNX.test(t))&&!HER2POS.test(t)?'covers HER2-negative disease':'';
  if(b.id==='HR+')return (TNX.test(t)||HRNEG.test(t))&&!HRPOS.test(t)?'covers hormone receptor-negative disease':'';
  if(b.id==='TN')return (HER2POS.test(t)||HRPOS.test(t))&&!TNX.test(t)?'covers receptor-positive disease':'';
  return b.denied&&b.denied(t)?'states '+b.label+' negative or wild type':'';
 }
 function contextFor(q,anyInd){
  const broader=q.indication.length>0&&!anyInd&&q.parent.length>0;
  const disease=broader?q.parent:q.indication.length?q.indication:q.parent;
  const related=new Set();
  for(const c of disease){related.add(c.id);if(PARENT[c.id])related.add(PARENT[c.id]);for(const [k,v] of Object.entries(PARENT))if(v===c.id)related.add(k)}
  return {disease,diseaseLabel:labelOf(disease),broader,related:[...related],conditions:index.conditions,isFirst,isLater,opposite,family:broader?null:q.family||null};
 }
 function levels(q,docs,ranked){
  const out=[],relaxed=[];
  // A condition outside the vocabulary is matched word by word; records close to the
  // question in meaning may come in beside those, but only ever as unresolved.
  const unknown=q.indication.length>0&&q.indication.every(c=>c.id==='words');
  const anyInd=q.indication.length?docs.some(d=>q.indication.some(c=>c.test(d.ind)||c.test(d.sub))):false;
  if(q.indication.length&&!anyInd&&q.parent.length)relaxed.push('No '+q.indication.map(c=>c.label).join(' or ')+' records — matched on '+q.parent.map(c=>c.label.toLowerCase()).join(' or ')+' instead.');
  const ctx=contextFor(q,anyInd);
  const noDisease=!q.indication.length&&!q.parent.length;
  for(const [i,score] of ranked.rrf){
   const d=docs[i],s=slots(q,d);
   let onTopic=q.indication.length?(s.ind||(!anyInd&&s.parent)):true,meaning=false;
   if(!onTopic&&unknown&&ranked.near?.has(i)){onTopic=true;meaning=true}
   if(!onTopic)continue;
   if(noDisease){
    const asked=[s.bio,s.line,s.cmp,s.inter].filter(x=>x!==null);
    if(!asked.length&&!ranked.bm.has(i))continue;
    if(asked.length&&!asked.some(Boolean)&&!(ranked.bm.get(i)>0))continue;
   }
   const a=screening.assess(q,d,ctx);
   let level=a?a.tier:3;
   if(level===9)continue;
   if(meaning)level=3;
   out.push({r:d.r,d,s,a,level,score,meaning});
  }
  const asked=q.regimens.length?q.regimens.map(g=>g.label).join(' or '):q.intervention.filter(c=>c.kind==='medicine').map(c=>c.label).join(' or ');
  if(asked&&!out.some(x=>x.a?.j?.inter?.status==='same'))relaxed.push('No appraisal of '+asked+' matched here — other medicines for this population are shown as contextual precedents.');
  const close=out.filter(x=>x.meaning).length;
  if(close)relaxed.push(close+(close===1?' record':' records')+' close in meaning to “'+labelOf(q.indication)+'” '+(close===1?'is':'are')+' shown as unresolved: '+(close===1?'its':'their')+' wording differs, so check each indication.');
  out.sort((a,b)=>a.level-b.level||b.score-a.score);
  return {rows:out,relaxed};
 }

 // ── Step 4: reasons from the criteria ──────────────────────────────────────────
 const cut=(t,n)=>{t=String(t||'').replace(/(^|\s)[•▪◦·–-]\s+/g,'$1').replace(/\s+/g,' ').trim();if(t.length<=n)return t;const s=t.slice(0,n);return s.slice(0,Math.max(s.lastIndexOf(' '),n-12)).replace(/[,;:(]$/,'')+'…'};
 const labelOf=list=>list.map(c=>c.label).join(' or ');
 function reason(q,x){return screening.why(q,x.a,x.meaning)}

 // ── Claude (optional, public site only) ─────────────────────────────────────────
 // The rules always decide first. Claude reads a question only when the rules cannot
 // place its condition, and adjudicates only unresolved candidates, at most AI_CAP a
 // search, from the record text given; it never raises a record to Exact. Its
 // set-up, errors, calls and tokens are reported with the results and in the export.
 const AI_CAP=10;
 let ai=null;
 const aiStatus=()=>{
  if(!STATIC)return Promise.resolve({ai:false,why:'Claude is only available on the public site'});
  if(!ai)ai=fetch('/api/pico',{headers:{accept:'application/json'}}).then(r=>r.ok?r.json():{ai:false,why:'the site did not answer ('+r.status+')'})
   .then(j=>({...j,ai:!!j.ai,why:j.ai?'':j.why||'not set up on this site (no ANTHROPIC_API_KEY secret)'}))
   .catch(e=>({ai:false,why:'the site could not be reached ('+e.message+')'}));
  return ai;
 };
 const aiOn=()=>aiStatus().then(j=>j.ai);
 const post=(body,ms)=>{
  const ctl=new AbortController(),t=setTimeout(()=>ctl.abort(),ms);
  return fetch('/api/pico',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body),signal:ctl.signal})
   .then(r=>r.ok?r.json():r.json().catch(()=>({})).then(j=>Promise.reject(Error(r.status===429?'the daily limit for Claude is reached':j.error?j.error+' ('+r.status+')':'Claude unavailable ('+r.status+')'))))
   .finally(()=>clearTimeout(t));
 };
 function addClaude(q,slots){
  const words=v=>(Array.isArray(v)?v:[]).filter(x=>typeof x==='string'&&x.trim()).slice(0,12);
  const add=(slot,list,kind)=>{
   const ws=words(list).map(norm).filter(w=>w.length>=2),phrases=ws.map(w=>tokens(w)).filter(t=>t.length);
   if(!phrases.length)return;
   q[slot].push(concept(kind,'claude-'+slot,cut(words(list)[0],60),ws,t=>phrases.some(ph=>ph.every(x=>t.includes(' '+x)))));
  };
  if(!q.indication.length||q.indication[0].id==='words'){
   q.indication=[];
   add('indication',[...words(slots.indication_en),...words(slots.indication_de),...words(slots.indication_fr)],'indication');
   if(q.indication.length)q.notes=q.notes.filter(n=>!n.includes('word by word'));
  }
  if(!q.parent.length)add('parent',words(slots.parent_area),'indication');
  for(const b of words(slots.biomarker_modifier)){
   const nb=norm(b),c=BIOMARKERS.find(x=>x.test(pad(nb)));
   if(c&&!q.biomarker.some(x=>x.id===c.id))q.biomarker.push(c);
  }
  if(q.biomarker.some(b=>b.id==='HER2+'||b.id==='HER2-'))q.biomarker=q.biomarker.filter(b=>b.id!=='HER2');
  for(const l of words(slots.line_of_therapy)){const t=pad(norm(l));for(const id of ['1L','2L','maint','adj','neo'])if(LINES[id].test(t)&&!q.line.includes(LINES[id]))q.line.push(LINES[id])}
  if(q.line.includes(LINES['1L'])&&q.line.includes(LINES['2L'])&&!q.prior.length&&!words(slots.line_of_therapy).some(l=>isLater(pad(norm(l)))&&!isFirst(pad(norm(l)))))q.line=q.line.filter(l=>l.id!=='2L');
  if(!q.comparator.length)add('comparator',slots.comparator,'class');
  if(!q.intervention.length)add('intervention',slots.intervention,'medicine');
  if(!q.regimens.length&&words(slots.intervention).length)q.regimens=screening.regimens(words(slots.intervention)[0]);
  q.claude=true;
  return q;
 }
 // ── Meaning (public site only, once tools/build_vectors.py has embedded the records) ─
 // Records are stored at two bits a dimension (emanica/meaning.py: the quarter of each
 // dimension's range a record falls in, and the mean value of each quarter). The
 // question's full vector from /api/embed is scored against them through one lookup
 // table per byte, so 13,000 records take a few milliseconds.
 const NEAR=30;
 let vectorData=null;
 const meaningOn=()=>{
  if(!STATIC)return Promise.resolve(null);
  if(!vectorData)vectorData=fetch('/api/embed',{headers:{accept:'application/json'}}).then(r=>r.ok?r.json():{})
   .then(j=>j.ai?unpack('vectors').then(v=>v&&v.model===j.model&&v.dims===384&&v.bits===2?vectorsFrom(v):null):null).catch(()=>null);
  return vectorData;
 };
 function vectorsFrom(v){
  const bin=atob(v.codes),codes=new Uint8Array(bin.length);
  for(let i=0;i<bin.length;i++)codes[i]=bin.charCodeAt(i);
  if(codes.length!==v.ids.length*96||v.levels.length!==384)return null;
  return {model:v.model,ids:v.ids,codes,levels:v.levels,row:null,rowsFor:null};
 }
 function closeness(m,qv,docs){
  if(m.rowsFor!==docs){
   const at=new Map(m.ids.map((id,n)=>[id,n]));
   m.row=Int32Array.from(docs,d=>at.has(d.r.id)?at.get(d.r.id):-1);m.rowsFor=docs;
  }
  // for each byte, what each of its 256 codes (four dimensions) adds to the score
  const T=new Float32Array(96*256);
  for(let p=0;p<96;p++)for(let c=0;c<256;c++){
   let s=0;for(let k=0;k<4;k++){const dim=p*4+k;s+=qv[dim]*m.levels[dim][(c>>(2*k))&3]}
   T[p*256+c]=s;
  }
  const out=[],codes=m.codes,row=m.row;
  for(let i=0;i<row.length;i++){
   const n=row[i];if(n<0)continue;
   let s=0;const o=n*96;
   for(let p=0;p<96;p++)s+=T[(p<<8)|codes[o+p]];
   out.push([i,s]);
  }
  return out;
 }
 // The model reads English: a question in German or French is left to the other tracks.
 const FOREIGN=new Set('der die das und mit fur bei nach von den dem nicht oder ein eine le la les des du et pour avec dans chez une sur sans apres'.split(' '));
 const ENGLISH=new Set('the and with for in of after before without who whose or to on vs versus patients adults children people treatment'.split(' '));
 const inEnglishWords=t=>{let f=0,e=0;for(const w of norm(t).split(' ')){if(FOREIGN.has(w))f++;if(ENGLISH.has(w))e++}return f<2||e>f};
 const questionVectors=new Map();
 function vectorOf(text,model){
  if(!questionVectors.has(text)){
   if(questionVectors.size>=50)questionVectors.delete(questionVectors.keys().next().value);
   const ctl=new AbortController(),t=setTimeout(()=>ctl.abort(),6000);
   questionVectors.set(text,fetch('/api/embed',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({text}),signal:ctl.signal})
    .then(r=>r.ok?r.json():Promise.reject(Error('status '+r.status)))
    .then(j=>{if(j.model!==model||!Array.isArray(j.vector)||j.vector.length!==384)throw Error('another model');return Float32Array.from(j.vector)})
    .catch(e=>{questionVectors.delete(text);throw e}).finally(()=>clearTimeout(t)));
  }
  return questionVectors.get(text);
 }
 // The question's vector, and the condition's own when the vocabulary does not know it.
 async function meaningFor(question,condition){
  // a slow connection may still be loading the vectors: this question goes ahead without them
  const data=await Promise.race([meaningOn(),new Promise(ok=>setTimeout(()=>ok('slow'),5000))]);
  if(data==='slow')return {off:'Meaning search was still loading, so this question was matched by keywords and concepts.'};
  if(!data)return null;
  const clip=t=>String(t||'').replace(/\s+/g,' ').trim().slice(0,600);
  const text=clip(question),cond=clip(condition);
  if(text.length<3)return null;
  if(!inEnglishWords(text))return {off:'Meaning search reads English questions only, so this one was matched by keywords and concepts.'};
  try{
   const [vector,c]=await Promise.all([vectorOf(text,data.model),cond.length>=3?vectorOf(cond,data.model):null]);
   return {data,vector,condition:c};
  }catch(e){return {off:'Meaning search did not answer ('+(e.name==='AbortError'?'timed out':e.message)+'), so this question was matched by keywords and concepts.'}}
 }
 // The text Claude sees for one candidate: its own indication, the unit the rules
 // judged, the agency comparator and the criteria the rules could not settle.
 function candidateText(x){
  const r=x.r,en=summariesReady[r.id],a=x.a;
  const open=a?.j?.crit?.filter(c=>c.status!=='match').map(c=>c.label+(c.note?' ('+c.note+')':'')).join('; ');
  return [r.agency+' '+r.ref+' · '+r.brand+' ('+r.inn+') · '+(r.day||''),
   'Indication: '+cut(en||r.brief?.[0]||r.summary,420),
   a?.u&&a.u.kind==='subgroup'?'Patient subgroup '+(a.u.id||'')+': '+cut(a.u.raw,300):'',
   x.d.comparator?'Agency comparator: '+cut(x.d.comparator,200):'',
   (a?.restrictions||[]).length?'Restriction: '+cut(a.restrictions[0],220):'',
   open?'Not settled by the rules: '+open:''].filter(Boolean).join('\n');
 }
 // Each row carries what the export and the review list show.
 function annotate(q,x){
  const a=x.a;
  x.label=LEVELS[x.level];x.tier=x.label;
  x.why=reason(q,x);
  x.criteria=screening.criteriaLine(a);
  x.rules=screening.ruleTrail(a);
  x.population=screening.populationStatus(a);
  x.unit=screening.unitLabel(a,x.r);
  x.flags=[...(a?.flags||[])];
  x.restrictions=a?.restrictions||[];
  x.regimen=a?.assessed?.length?a.assessed.map(k=>k.charAt(0).toUpperCase()+k.slice(1)).join(' + ')+(a.partners?.length?' (partners named: '+a.partners.join(', ')+')':''):'';
  x.interStatus=a?.j?.inter?({same:'Same regimen',regimen:'Same medicine, regimen differs',class:'Same class, other medicine',partner:'Asked medicine only as a partner',different:'Other medicine'})[a.j.inter.status]+(a.j.inter.note?': '+a.j.inter.note:''):'';
  x.agencyComparator=screening.agencyComparator(a,x.d);
  x.cmpStatus=a?.j?.cmp?({match:'Matches',mismatch:'Differs',differs:'Candidate, verify',unknown:'Not recorded'})[a.j.cmp.status]+(a.j.cmp.note?': '+a.j.cmp.note:''):'';
  if(!x.agencyComparator.text)x.flags.push('Agency comparator missing: '+x.agencyComparator.reason);
  if(x.agencyComparator.candidates?.length)x.flags.push('Comparator passages to verify in the HAS reasoning');
  if(a?.j?.crit?.some(c=>c.key.startsWith('restrict:')))x.flags.push('Narrower population than the question');
  if(x.meaning)x.flags.push('Found by meaning only');
  return x;
 }

 // ── The whole pipeline ──────────────────────────────────────────────────────────
 // opts.claude=false or opts.meaning=false leave that step out (the meaning check uses both).
 async function run(question,fields={},progress=()=>{},opts={}){
  const t0=performance.now();
  await prepare();
  const id=key(question);
  if(/^(?:ct(?:ap|eval)?|d|has)\w*\d/.test(id)){
   const hits=index.docs.filter(d=>d.r.code===id||d.r.ref.split(/[&,/]/).some(a=>key(a)===id));
   if(hits.length){
    const q=screening.prepareQuestion({question,indication:[],parent:[],biomarker:[],line:[],stage:[],population:[],intervention:[],comparator:[],prior:[],free:[],notes:[],regimens:[]},question,fields);
    const rows=hits.map(d=>annotate(q,{r:d.r,d,s:{},a:null,level:0,score:1}));
    for(const x of rows){x.label='Appraisal ID';x.why='Matches the appraisal ID'}
    q.ai={status:'not used',calls:0};
    return {q,rows,count:[rows.length,0,0,0,0],relaxed:[],banner:rows.length+(rows.length===1?' record':' records')+' with this appraisal ID.'};
   }
  }
  let q=parse(question,fields);
  q.ai={status:'off',calls:0,input_tokens:0,output_tokens:0,cached:0,errors:[]};
  // the question's vector is fetched while the rules (and, when needed, Claude) read it
  const meant=opts.meaning===false?Promise.resolve(null):meaningFor([question,fields.i,fields.c].filter(Boolean).join(' '),q.indication.length&&q.indication.every(c=>c.id==='words')?labelOf(q.indication):'');
  const info=opts.claude===false?{ai:false,why:'left out for this search'}:await aiStatus();
  q.ai.status=info.ai?'on':'off';q.ai.why=info.why||'';q.ai.model=info.model||'';
  const usage=j=>{if(j?.usage){q.ai.input_tokens+=j.usage.input_tokens||0;q.ai.output_tokens+=j.usage.output_tokens||0}if(j?.cached)q.ai.cached++};
  const unplaced=!q.indication.length||q.indication.every(c=>c.id==='words');
  if(info.ai&&unplaced&&(question.trim().length>=8||fields.c||fields.i)){
   progress('Claude is reading the question…');
   try{const j=await post({mode:'parse',question:question.slice(0,600),fields:{i:fields.i||'',c:fields.c||'',o:fields.o||''}},15000);q.ai.calls++;usage(j);if(j.slots){q=addClaude(q,j.slots);screening.prepareQuestion(q,question,fields)}}
   catch(e){q.ai.errors.push('parse: '+e.message);q.notes.push('Claude could not read the question ('+e.message+'); the rules read it instead.')}
  }
  const m=await meant;
  if(m?.off)q.notes.push(m.off);
  if(m?.vector){
   q.meaning=true;
   q.notes=q.notes.map(n=>n.replace('so it is matched word by word.','so it is matched word by word and by meaning.'));
  }
  const ranked=rank(q,index.docs,m);
  const {rows,relaxed}=levels(q,index.docs,ranked);
  for(const x of rows)annotate(q,x);
  // Claude adjudicates unresolved G-BA and HAS candidates only (pilot records never leave
  // the browser), at most AI_CAP a search; past the cap, they stay unresolved.
  const open=rows.filter(x=>x.level===3&&(x.r.agency==='G-BA'||x.r.agency==='HAS'));
  if(info.ai&&open.length){
   const batch=open.slice(0,AI_CAP);
   progress('Claude is checking '+batch.length+' unresolved '+(batch.length===1?'record':'records')+'…');
   try{
    const j=await post({mode:'adjudicate',question:[question,fields.i&&'Intervention: '+fields.i,fields.c&&'Comparator: '+fields.c].filter(Boolean).join(' · ').slice(0,600),
     candidates:batch.map(x=>({id:x.r.id,same:x.a?.j?.inter?.status==='same'||x.a?.j?.inter?.status==='regimen',text:candidateText(x)}))},25000);
    q.ai.calls++;usage(j);
    const byId=new Map(batch.map(x=>[x.r.id,x]));
    for(const v of Array.isArray(j.judged)?j.judged:[]){
     const x=byId.get(v.id);if(!x)continue;
     const lv={Direct:1,Contextual:2,Unresolved:3,Excluded:4}[v.tier];
     // the medicine decides between direct and contextual, as for the rules
     const same=x.a?.j?.inter?.status==='same'||x.a?.j?.inter?.status==='regimen';
     let level=lv===1&&!same&&q.regimens.length?2:lv===2&&same?1:lv;
     if(level!==undefined){x.level=level;x.label=LEVELS[level];x.tier=x.label}
     if(typeof v.reason==='string'&&v.reason.trim())x.claude=cut(v.reason,240)+(v.quote?' — “'+cut(v.quote,160)+'”':'');
    }
    q.adjudicated=batch.filter(x=>x.claude).length;
   }catch(e){q.ai.errors.push('adjudicate: '+e.message);q.notes.push('Claude could not check the unresolved records ('+e.message+'); they stay unresolved.')}
   if(open.length>AI_CAP)q.notes.push((open.length-AI_CAP)+' more unresolved '+(open.length-AI_CAP===1?'record was':'records were')+' left unresolved: Claude checks at most '+AI_CAP+' a search.');
   rows.sort((a,b)=>a.level-b.level||b.score-a.score);
  }else if(!info.ai&&opts.claude!==false)q.notes.push('Claude: '+(q.ai.why||'off')+'. The rules decided every tier; unresolved records stay unresolved.');
  const count=[0,1,2,3,4].map(l=>rows.filter(x=>x.level===l).length);
  return {q,rows,count,relaxed,banner:banner(q,count,relaxed),ms:Math.round(performance.now()-t0)};
 }
 function describe(q){
  const ef=q.ef?.length?'LVEF '+q.ef.map(([a,b])=>a<=0?'≤ '+b+'%':b>=100?'≥ '+a+'%':a+'–'+b+'%').join(' or '):'';
  const prior=q.priors?.length?'after '+q.priors.map(id=>screening.PRIORS.find(p=>p.id===id).label).join(' and '):q.prior.length?'after '+labelOf(q.prior):'';
  return [q.regimens?.length?q.regimens.map(g=>g.label).join(' or ')+' ·':'',labelOf(q.line.filter(l=>l.id!=='2L'||!(q.prior.length||q.priors?.length))),q.biomarker.map(c=>c.label).join(' '),(q.family&&q.leaves?.size?[...q.leaves].map(id=>q.family.byId[id].label).join(' or '):labelOf(q.indication)),ef,prior,q.comparatorLabel?'vs '+q.comparatorLabel:''].filter(Boolean).join(' ').trim();
 }
 function banner(q,count,relaxed){
  const what=describe(q)||'question';
  const names=[['exact match','exact matches'],['direct candidate','direct candidates'],['contextual precedent','contextual precedents'],['unresolved','unresolved']];
  const parts=names.map((n,i)=>count[i]?count[i]+' '+n[count[i]===1?0:1]:'').filter(Boolean);
  let text;
  if(!parts.length)text='No precedents found for this '+what+'. Try fewer details, or another wording.';
  else if(!count[0])text='No exact '+what+' match — '+parts.join(' · ')+'.';
  else text=parts.join(' · ')+'.';
  if(count[4])text+=' '+count[4]+' excluded '+(count[4]===1?'record contradicts':'records contradict')+' the question (hidden; in the export).';
  return [text,...relaxed].join(' ');
 }
 // The question as read, for the chips above the results.
 function chips(q){
  const out=[];
  const show=(name,list,more)=>{if(list.length)out.push([name,list.map(c=>c.label).join(' · '),more?more(list):''])};
  const lang=list=>{const ws=list.flatMap(c=>c.words).filter(w=>!w.startsWith('re:')&&!w.startsWith('*'));return ws.slice(0,8).join(', ')+(ws.length>8?'…':'')};
  if(q.family&&(q.leaves?.size||q.leafGeneric))out.push(['Indication',q.leaves.size?[...q.leaves].map(id=>q.family.byId[id].label).join(' · '):q.family.genericLabel,'leaf of “'+q.family.label+'” ('+screening.LEAVES_VERSION+'): records naming another leaf are excluded']);
  else show('Indication',q.indication,lang);
  if(q.parent.length)show('Broader',q.parent);
  show('Biomarker',q.biomarker);
  show('Line',q.line);
  if(!q.priors?.length)show('Prior treatment',q.prior);
  show('Stage',q.stage.filter(s=>s.id!=='MODSEV'||!q.severity));
  if(q.severity)out.push(['Severity',['mild','moderate','severe'][q.severity[0]-1]+(q.severity[1]!==q.severity[0]?' to '+['mild','moderate','severe'][q.severity[1]-1]:''),'a narrower severity is shown as differing, a disjoint one excludes']);
  if(q.age?.length)out.push(['Age',q.ageLabel,'records whose age range does not overlap are excluded; an unstated age is never assumed']);
  else show('Population',q.population);
  if(q.systemic)out.push(['Systemic therapy','candidates','after failure of systemic therapy is shown as narrower']);
  if(q.regimens?.length)out.push(['Intervention',q.regimens.map(g=>g.label).join(' or '),q.regimens.some(g=>g.required.length>1)?'every medicine in a regimen is required; ± marks an optional one':''])
  else show('Intervention',q.intervention);
  if(q.ef?.length)out.push(['LVEF',q.ef.map(([a,b])=>a<=0?'≤ '+b+'%':b>=100?'≥ '+a+'%':a+'–'+b+'%').join(' or '),'']);
  if(q.priors?.length)out.push(['Prior treatment',q.priors.map(id=>screening.PRIORS.find(p=>p.id===id).label).join(' · '),'']);
  if(q.naive?.length)out.push(['No prior',q.naive.map(id=>screening.PRIORS.find(p=>p.id===id).label).join(' · '),'']);
  if(q.comparatorLabel)out.push(['Comparator',q.comparatorLabel,lang(q.comparator)]);
  if(q.outcomeText?.trim())out.push(['Outcome',cut(q.outcomeText.trim(),60),'reported as matched, indexed with no match, or not indexed; never used to exclude']);
  return out;
 }
 // ── Checking meaning search on the live site (open the Explorer at #meaning-check) ──
 // Each pair asks for the same thing twice: in wording the rules know, then in other
 // words. The usual wording's first 20 results (rules only) are the yardstick; the check
 // counts how many of them the other wording finds in its first 50, without and with
 // meaning search. Claude is left out of both, and the searches do not count.
 const CHECK=[
  ['herpes zoster vaccine','shingles vaccine'],
  ['allergic rhinitis','hay fever'],
  ['smoking cessation','help to quit smoking'],
  ['onychomycosis','fungal nail infection'],
  ['hidradenitis suppurativa','acne inversa'],
  ['attention deficit hyperactivity disorder in children','ADHD in children'],
  ['relapsed multiple myeloma','plasma cell cancer that came back'],
  ['osteoporosis in postmenopausal women','brittle bones after the menopause'],
  ['glaucoma','raised pressure inside the eye'],
  ['growth hormone deficiency in children','short stature in children'],
  ['nocturnal enuresis','bed wetting'],
  ['gout','uric acid crystal arthritis'],
  ['erectile dysfunction','impotence'],
  ['hepatocellular carcinoma','primary liver tumour'],
  ['chronic obstructive pulmonary disease','emphysema and chronic bronchitis'],
  ['EGFR-mutated non-small cell lung cancer, first line','lung adenocarcinoma with an activating epidermal growth factor receptor alteration, previously untreated']
 ];
 async function check(progress=()=>{}){
  await prepare();
  const ids=res=>res.rows.map(x=>x.r.id);
  const out=[];
  for(const [usual,other] of CHECK){
   progress(out.length,CHECK.length);
   const yardstick=ids(await run(usual,{},()=>{},{claude:false,meaning:false})).slice(0,20);
   const off=await run(other,{},()=>{},{claude:false,meaning:false});
   const on=await run(other,{},()=>{},{claude:false});
   const found=res=>yardstick.length?ids(res).slice(0,50).filter(id=>yardstick.includes(id)).length/yardstick.length:null;
   out.push({usual,other,yardstick:yardstick.length,read:labelOf(off.q.indication)||'',without:found(off),with:found(on),meaning:!!on.q.meaning,note:on.q.notes.find(n=>n.startsWith('Meaning search'))||''});
  }
  progress(out.length,CHECK.length);
  return out;
 }
 return {run,parse:(t,f)=>prepare().then(()=>parse(t,f)),prepare,reset,chips,LEVELS,aiOn,aiStatus,meaningOn,check};
})();
