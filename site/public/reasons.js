'use strict';
const reviewedReasons={
 'D-1313':{
  url:'https://www.g-ba.de/downloads/40-268-12907/2026-09-03_AM-RL-XII_Imlunestrant_D-1313_TrG.pdf',
  comparator:'Fulvestrant or exemestane for the EMBER-3 comparison. The specified alternatives differ in other subgroups.',
  summary:'After endocrine therapy for advanced disease, women showed a survival advantage. Other outcomes were too limited to quantify the added benefit. The remaining three groups had no proven added benefit.',
  evidence:[
   [26,'Women treated for advanced disease','Es liegen lediglich für den Endpunkt Gesamtüberleben verwertbare Ergebnisse vor','Overall survival was the only usable outcome in this group.'],
   [27,'Extent of benefit','aufgrund der vorliegenden, insgesamt stark eingeschränkten Datenlage','The limited evidence prevented G-BA from quantifying the benefit.']
  ]},
 'D-1222':{
  url:'https://www.g-ba.de/downloads/40-268-12356/2026-02-19_AM-RL-XII-XIIa_Inavolisib_D-1222_TrG.pdf',
  comparator:'Palbociclib plus fulvestrant for women without prior adjuvant or neoadjuvant CDK4/6 inhibitor treatment.',
  summary:'A clear survival advantage led to considerable added benefit in women without prior perioperative CDK4/6 inhibitor treatment. G-BA found no proven added benefit in the other two groups.',
  evidence:[
   [17,'Overall survival','aufgrund des deutlichen Vorteils im Gesamtüberleben','The survival difference drove the assessment for women without prior CDK4/6 inhibitor treatment.'],
   [18,'Prior CDK4/6 exposure','Die Studienpopulation der Studie INAVO120 umfasst nur 3 Patientinnen und Patienten','Only three participants had previous adjuvant or neoadjuvant CDK4/6 exposure.']
  ]},
 'CT-21527':{
  url:'https://www.has-sante.fr/upload/docs/evamed/CT-21527_ITOVEBI_PIC_INS_AvisDef_CT21527.pdf',
  comparator:'Palbociclib plus fulvestrant. HAS questioned whether palbociclib was the most appropriate choice.',
  summary:'HAS recognised gains in progression-free and overall survival. It questioned the comparator choice and highlighted toxicity and the absence of a demonstrated quality-of-life gain. It assigned ASMR IV.',
  evidence:[
   [21,'Comparator choice','le choix du palbobiclib dans le groupe comparateur est aujourd’hui discutable','HAS questioned palbociclib given the evidence for other CDK4/6 inhibitors. The spelling is as published.'],
   [21,'Quality of life','l’absence de gain démontré sur la qualité de vie','The committee found no demonstrated gain in quality of life.']
  ]},
 'D-1190':{
  url:'https://www.g-ba.de/downloads/40-268-11975/2025-10-16_AM-RL-XII_Trastuzumab-deruxtecan_D-1190_TrG.pdf',
  comparator:'Physician’s choice of capecitabine, paclitaxel or nab-paclitaxel in DESTINY-Breast06.',
  summary:'G-BA found advantages in overall survival and morbidity. Differences by age and uncertainty about prior therapy limited confidence in the minor added benefit.',
  evidence:[
   [11,'Overall balance','den Vorteilen im Gesamtüberleben und in der Morbidität keine Nachteile gegenüber','The committee saw no overall disadvantage to offset survival and morbidity gains.'],
   [12,'Subgroup uncertainty','Effektmodifikation durch das Merkmal „Alter“','G-BA highlighted age as a modifier of the survival effect.']
  ]},
 'CT-21622':{
  url:'https://www.has-sante.fr/upload/docs/application/pdf/2026-10/dir2/enhertu_pic_ins_avisdef_ct21622.pdf',
  comparator:'Paclitaxel, nab-paclitaxel or capecitabine monotherapy.',
  summary:'HAS considered the progression-free survival effect modest. It found no demonstrated overall survival benefit at the second interim analysis and cited toxicity, uncertain quality of life and limited evidence in HER2-ultralow disease.',
  evidence:[
   [24,'Progression-free survival','une quantité d’effet jugée modeste','The magnitude of benefit on progression-free survival was judged modest.'],
   [25,'Overall survival','l’absence de démonstration d’un bénéfice sur la survie globale','HAS found no demonstrated survival benefit at the cited analysis.']
  ]},
 'CT-19944':{
  url:'https://www.has-sante.fr/upload/docs/evamed/CT-19944_ENHERTU_PIC_EI_AvisDef_CT19944.pdf',
  comparator:'Trastuzumab emtansine (Kadcyla) in DESTINY-Breast03.',
  summary:'In HER2-positive disease, HAS recognised progression-free and overall survival gains over trastuzumab emtansine. It assigned ASMR III while highlighting toxicity and the need for longer follow-up.',
  evidence:[
   [19,'Overall survival','survie globale (critère de jugement secondaire hiérarchisé)','Overall survival was a hierarchically tested secondary endpoint.'],
   [19,'Safety and follow-up','un surcroit de toxicité','HAS highlighted more adverse-event discontinuations and a risk of interstitial lung disease.'],
   [19,'Follow-up','la durée de suivi limitée','Longer follow-up was needed to confirm the benefit.']
  ]},

 'D-1303':{
  url:'https://www.g-ba.de/downloads/40-268-12870/2026-08-20_AM-RL-XII_Abemaciclib_D-1303_TrG.pdf',
  comparator:'Endocrine therapy alone in the comparison supporting the decision.',
  summary:'G-BA found minor added benefit before menopause. After menopause it found no significant survival difference, and side effects put the recurrence advantage in doubt.',
  evidence:[
   [13,'Premenopausal women','Verbesserung im Gesamtüberleben und dem relevanten, aber nicht mehr als geringen Vorteil hinsichtlich der Vermeidung von Rezidiven','G-BA weighed survival and recurrence gains against adverse effects.'],
   [19,'Postmenopausal women','bedeutsame Nachteile bei den Nebenwirkungen','Toxicity and uncertainty limited the case for benefit after menopause.']
  ]},
 'CT-21699':{
  url:'https://www.has-sante.fr/upload/docs/evamed/CT-21699_VERZENIOS_PIC_REEV_AvisDef_CT21699.pdf',
  comparator:'Standard endocrine therapy alone.',
  summary:'HAS supported reimbursement in high-risk, node-positive disease. It judged the invasive disease-free survival effect modest and cited the small overall survival difference and adverse effects in its ASMR V rationale.',
  evidence:[
   [22,'Five-year overall survival','une différence modeste du taux de survie globale à 5 ans de 1,1 point','The five-year overall survival difference was 1.1 percentage points.'],
   [22,'Tolerability','des troubles gastro-intestinaux, des événements thromboemboliques et des infections','The committee also cited gastrointestinal effects, thromboembolic events and infections.']
  ]},
 'D-1137':{
  url:'https://www.g-ba.de/downloads/40-268-11537/2025-06-05_AM-RL-XII_Ribociclib_D-1137_TrG.pdf',
  comparator:'Endocrine options vary by menopausal status, nodal status and BRCA mutations. See Clinical for each group.',
  summary:'For women, G-BA weighed recurrence outcomes against side effects and limited confidence in follow-up. The company submitted no data for the male subgroup. Added benefit was unproven in all three groups.',
  evidence:[
   [14,'Premenopausal women','bedeutsame Nachteile bei den Nebenwirkungen','Side effects called the apparent benefits in survival and recurrence into question.'],
   [16,'Postmenopausal women','die Aussagekraft der vorliegenden Ergebnisse zu Rezidiven limitiert ist','Early and continuing censoring limited confidence in the recurrence findings.']
  ]},
 'CT-21717':{
  url:'https://www.has-sante.fr/upload/docs/evamed/CT-21717_KISQALI_PIC_INS_AvisDef_CT21717.pdf',
  comparator:'Standard endocrine therapy alone.',
  summary:'HAS judged the invasive disease-free survival gain modest. It did not accept that endpoint as a substitute for overall survival and cited additional toxicity. It considered clinical benefit insufficient for reimbursement.',
  evidence:[
   [21,'Survival evidence','l’absence de données robustes sur la survie globale','HAS found no robust overall survival evidence.'],
   [21,'Tolerability','du profil de tolérance marqué par un surcroit de toxicité','The committee noted greater toxicity in the adjuvant setting.']
  ]},
 'D-1227':{
  url:'https://www.g-ba.de/downloads/40-268-12280/2026-01-22_AM-RL-XII_Durvalumab_D-1227_TrG.pdf',
  comparator:'Neoadjuvant gemcitabine and cisplatin, then observation after radical cystectomy.',
  summary:'G-BA found a survival advantage, fewer failures of curative treatment and a benefit on patient-rated health status. It questioned whether subsequent treatments in NIAGARA reflected current care.',
  evidence:[
   [12,'Overall survival','ein relevanter Vorteil im Gesamtüberleben','G-BA regarded the improvement in overall survival as relevant.'],
   [12,'Subsequent treatment','die Folgetherapien in der Studie NIAGARA den aktuellen Versorgungsstandard somit nur unzureichend abbilden','Later therapy in the trial did not fully reflect the current standard of care.']
  ]},
 'CT-21546':{
  url:'https://www.has-sante.fr/upload/docs/evamed/CT-21546_IMFINZI_Vessie_PIC_EI_AvisDef_CT21546.pdf',
  comparator:'Neoadjuvant gemcitabine and cisplatin alone. HAS also discussed the absence of a comparison with adjuvant nivolumab.',
  summary:'HAS recognised event-free and overall survival gains. It raised uncertainty about durability, the lack of comparative data against nivolumab and additional toxicity. It assigned ASMR IV.',
  evidence:[
   [20,'Durability of survival benefit','il existe une incertitude','HAS questioned how long the overall survival benefit would persist.'],
   [20,'Comparator gap','l’absence de données disponibles versus nivolumab recommandé en traitement adjuvant','HAS highlighted missing data against adjuvant nivolumab for eligible patients.'],
   [20,'Safety','un surcroit de toxicité dans le groupe IMFINZI','HAS also highlighted higher toxicity in the Imfinzi arm.']
  ]}
};
const reviewedPairs={
 'CT-21622|D-1190':'Both appraisals cover HER2-low or HER2-ultralow disease and cite DESTINY-Breast06. G-BA reported an overall survival advantage with uncertainty by age. HAS found no demonstrated overall survival benefit at the second interim analysis and highlighted toxicity. Check the analyses and data cut-offs before attributing the difference to agency policy.',
 'CT-19944|CT-21622':'These are separate indications. In HER2-positive disease, HAS recognised survival gains against trastuzumab emtansine and assigned ASMR III. In HER2-low or ultralow disease, it found no demonstrated overall survival advantage at the cited analysis against chemotherapy and assigned ASMR V.',
 'CT-19944|D-1190':'These decisions cover different populations and trials. HAS evaluated HER2-positive disease against trastuzumab emtansine in DESTINY-Breast03. G-BA considered HER2-low or ultralow disease against chemotherapy in DESTINY-Breast06. The ratings cannot establish disagreement on a shared indication.',
 'CT-21527|D-1222':'Both committees recognised an overall survival benefit with inavolisib. G-BA differentiated patients by prior CDK4/6 exposure and sex. HAS explicitly questioned the palbociclib comparator, alongside toxicity and the lack of a demonstrated quality-of-life gain.',
 'CT-21699|D-1303':'The clearest difference is how the agencies divided the population. G-BA identified a small added benefit specifically before menopause. HAS considered the high-risk, node-positive population together and found no added clinical improvement over endocrine therapy alone, despite supporting reimbursement.',
 'CT-21717|D-1137':'Both committees cited adverse effects. G-BA questioned how much confidence to place in recurrence findings after censoring. HAS stressed the limits of invasive disease-free survival as a substitute for overall survival. The German verdict concerns added benefit, while the French verdict concerns reimbursement.',
 'CT-21546|D-1227':'Both recognised a survival benefit. They highlighted different gaps in NIAGARA. G-BA focused on treatment after relapse and whether it reflected current practice. HAS also questioned long-term survival and the absence of an adjuvant nivolumab comparison. The two agencies use separate benefit scales.',
 'CT-21699|CT-21717':'HAS judged both invasive disease-free survival effects modest. For abemaciclib it recognised a small overall survival advantage. For ribociclib it cited the lack of robust overall survival evidence and additional toxicity. The populations and trials differ, so this does not establish a head-to-head advantage.',
 'D-1137|D-1303':'G-BA considered toxicity in both appraisals. For premenopausal women, the survival and recurrence gains with abemaciclib supported a minor added benefit. For ribociclib, side effects and uncertainty from censoring called the advantages into question. The studies were separate.'
};
const themes=[
 ['Survival',/gesamtuberleben|survie globale|survival|mortalit|uberlebenszeit|\bos\b/],
 ['Progression or relapse',/rezidiv|progression|rechute|recidiv|survie sans|ereignisfrei|recurrence|\b(?:pfs|efs|dfs|idfs)\b/],
 ['Safety',/nebenwirkung|unerwunscht|abbruch wegen|sicherheitsprofil|toxicite|tolerance|tolerability|effets? indesirable|evenements? indesirable|adverse events?|toxicity|safety|side effects/],
 ['Morbidity',/morbidit|symptomatik|symptomes/],
 ['Quality of life',/lebensqualitat|qualite de vie|quality of life|hrqol|qol\b/],
 ['Evidence gaps',/unsicher|aussagekraft|keine (?:geeigneten |verwertbaren |bewertbaren |auswertbaren |relevanten )?daten|nicht verwertbar|verzerrung|limitiert|zensierung|absence de|incertitude|ne permet|pas (?:ete |de )?demontre|immatur|fragilit|non significati|kein(?:en)? statistisch signifikan|no (?:suitable |assessable |usable )?data|lack of|uncertain|limited evidence/],
 ['Comparison method',/indirekt|vergleichstherapie|direkte[rn]? vergleich|comparaison|comparateur|versus|par rapport|indirect comparison|comparator|meta analys/],
 ['Study design',/randomis|doppelblind|double aveugle|monobras|einarmig|ohne kontroll|single.arm|verblind|offene studie|etude ouverte|etude de phase/],
 ['Subgroups',/subgruppe|teilpopulation|patientengruppe|sous groupe|sous population|subgroup|menopausal/]
];
const reasonCues=/gesamtbetrachtung|gesamtschau|abwagungsentscheidung|abw[a]gung|zusammenfassend|massgeblich|berucksichtigt|vor dem hintergrund|aufgrund|mangels|vorteil|nachteil|keine .*daten|wird abgeleitet|compte tenu|prenant en compte|en raison|au regard|demonstration|superiorite|considerant|tenant compte|absence|incertitude|modeste|faible ampleur|ne permet|justifi|surcroit|pas etabli|insuffisance|aucune difference/;
// In English (a machine translation, d._english) the same evidence is found with English cues.
const englishCues=/overall assessment|in summary|on balance|weigh|taking into account|in view of|in the light of|on the basis of|due to|owing to|because of|in the absence of|absence of|lack of|advantage|disadvantage|no (?:suitable |usable |assessable |relevant )?data|is derived|considering|demonstrat|superiority|uncertain|modest|small (?:effect|magnitude)|does not allow|not established|insufficien|no (?:statistically significant )?differences?|justif|excess (?:toxicity|adverse)/;
const englishProse=/\b(?:the|of|and|was|were|is|are|with|for|in|to|no|not|than|this)\b/;
// Headings and notes HAS's web page adds to its summary (and their machine translation):
// not the committee's words, so never shown as a quote.
const webOnly=/^(?:l essentiel )?(?:quel progres|quelle place dans la strategie therapeutique|what progress|what (?:is the )?place in the (?:therapeutic|treatment) strategy|which place in the (?:therapeutic|treatment) strategy)$|^(?:accedez a la notice|pour en savoir plus|telechargez la synthese|ce medicament n entre plus dans le dispositif|ce medicament a une amm dans cette indication et fait toujours|ce medicament a fait l objet d un renouvellement tacite|access the (?:package )?(?:leaflet|notice)|to (?:find out|learn) more|download the summary|this (?:medicine|medicinal product|drug) (?:is )?no longer (?:part of|included in|in) the early access|this (?:medicine|medicinal product|drug) has (?:a|an) (?:ma|marketing authori[sz]ation) (?:in|for) this indication and is still|this (?:medicine|medicinal product|drug) has (?:been )?(?:the subject of |subject to )?(?:a )?tacit renewal)/;
const reasonsState={data:[]};
function resetReasons(){Object.assign(reasonsState,{text:'',topic:'All evidence',i:0,j:1})}
resetReasons();
const topicNames=s=>themes.filter(t=>t[1].test(norm(s))).map(t=>t[0]);
const clinicalSource=(r,d)=>reviewedReasons[r.id]?.url||d.docs?.find(x=>r.de?/tragende grunde/i.test(norm(x[0]))&&!/_en\.pdf/i.test(x[2]):/committee opinion/i.test(x[0])&&/avis/i.test(x[1]))?.[2]||r.url;
function sourceSnippets(r,d){
 if(r.international){
  const out=d.decision_raw?[{text:d.decision_raw,type:'Source excerpt',url:r.url,page:d.source_excerpt_page||null,explain:'',checked:false,tags:topicNames(d.decision_raw),score:10,agency:r.agency}]:[];
  // The decision and the reasons given for it, quoted from the page of the record's own
  // documents (d.evidence); checked only where the quote was found on that page. Items a
  // review corrected are left out: their quote may not support the corrected reading.
  const items=d.evidence?.items||[],take=[['decision',2,30],['benefit_rating',1,24],['uncertainty',2,22],['condition',1,18]];
  for(const [f,n,score] of take)for(const v of items.filter(x=>x.f===f&&x.q&&x.s!=='c').slice(0,n)){
   const [url,type]=d.evidence.docs[v.d]||[];
   out.push({text:v.q,type:(EV_LABELS[f]||f)+(type?' · '+type:''),url,page:v.g||null,explain:v.e||'',checked:v.s==='v',
    tags:topicNames([v.e,v.n].filter(Boolean).join(' ')),score,agency:r.agency});
  }
  return out.sort((a,b)=>b.score-a.score);
 }
 const curated=reviewedReasons[r.id],items=[],seen=new Set(),o=d._original||d;
 const mt=(shown,original)=>d._english&&shown&&shown!==original?' · English machine translation':'';
 // cite: where the quote stands in the committee's own document (committeeCite), or a
 // resolution passage's page; a quote is never sourced to the record page
 function push(text,type,url,page,rank,explain='',checked=false,cite=null){
  const clean=(text||'').replace(/\s+/g,' ').trim(),s=norm(clean);
  const dedupe=type.startsWith('Group ')?type+' '+s:s;
  if(clean.length<18||seen.has(dedupe)||!/[a-z]/.test(s))return;
  const tags=topicNames(clean+' '+explain+' '+type),signals=reasonCues.test(s)||!!(d._english&&englishCues.test(s));
  if(!checked&&!tags.length&&!signals)return;
  if(!checked&&!signals&&tags.length===1&&tags.includes('Comparison method')&&/apporte pas d amelioration|ne presente pas d amelioration/.test(s))return;
  if(!checked&&/^(?:bei der vorliegenden bewertung|das hier bewertete anwendungsgebiet|die vorliegende nutzenbewertung|avis (?:de)?favorable au remboursement|l essentiel avis |als zweckmassige vergleichstherapie|g ba concluded|the resolution|the committee|this assessment|no structured|zusatznutzen des arzneimittels)/.test(s))return;
  if(!checked&&r.de&&/keine daten vorgelegt.*somit belegt/.test(s))return;
  seen.add(dedupe);items.push({text:clean,type,url,page,explain,checked,tags,cite,agency:r.agency,score:rank+(cite?.page||checked?6:0)+Math.min(tags.length,4)*3+(signals?8:0)+(/gesamtbetrachtung|abwagungsentscheidung|compte tenu|prenant en compte|surcroit de toxicite|incertitude|aussagekraft|keine geeigneten daten/.test(s)?7:0)+(clean.length>60&&clean.length<560?3:0)});
 }
 if(curated)curated.evidence.forEach(([pg,type,quote,explain],i)=>push(quote,type,curated.url,pg,200-i*25,explain,true));
 function passage(text,type,where,rank){
  if(!text)return;
  const chunks=String(text).replace(/\s+/g,' ').split(/(?<=[.!?])\s+(?=[A-ZÀ-Ý„«])|(?<=,)\s+(?=(?:de |du |des |d[’']|mais |en l[’']|le profil ).{65})/g);
  for(const sentence of chunks){
   const t=sentence.trim(),s=norm(t);
   if(t.length<32||webOnly.test(s)||/^(\d+ ){3,}|^seite \d|^copyright|^courtesy|^table /.test(s))continue;
   const english=d._english&&englishProse.test(s);
   if(r.de&&!english&&!/\b(der|von|fur|die|dem|zu|auf|mit|ein|im|ist|des|keine|den|wurden|zeigt|vor|sind)\b/.test(s))continue;
   if(!r.de&&!english&&!/\b(le|la|de|du|des|pour|en|au|les|par|aux|dans|un|une|sur|au|absence|a)\b/.test(s))continue;
   const cited=part=>{const c=committeeCite(d,where,text,part);return [c?.url||'',c?.page||null,c]};
   if(t.length<=720){const c=cited(t);push(t,type,c[0],c[1],rank,'',false,c[2])}
   else for(const sub of t.split(/\s+(?=[•➔‒–] )|(?<=;)\s+|(?<=,)\s+(?=(?:die |dass |insbesondere |eine |da |la |le |les |une |un |et |avec ))/g))if(sub.length>=42){const c=cited(sub);push(sub,type,c[0],c[1],rank-1,'',false,c[2])}
  }
 }
 if(r.de){
  passage(d.decision_reasoning,'G-BA reasoning'+mt(d.decision_reasoning,o.decision_reasoning),['f','decision_reasoning'],20);
  for(const [i,g] of (d.groups||[]).entries()){
   for(const [k,label] of Object.entries({mortality:'Mortality',morbidity:'Morbidity',quality_of_life:'Quality of life',adverse_events:'Safety'})){
    const t=g[k];if(!t||/^(?:-|k\. A\.|n\. ?a\.)$/i.test(t))continue;
    const pg=d.passages?.find(p=>p[0].startsWith('Decision')&&norm(p[2]).includes(norm(t))&&t.length>50);
    // the German resolution (Beschlusstext) the finding is worded in; the English one otherwise
    const res=(d.docs||[]).find(x=>/^beschlusstext/i.test(x[0]||'')&&!/_en\.pdf/i.test(x[2]||''))?.[2]||d.pdf||d.passages?.find(p=>p[3])?.[3]||'';
    push(t,'Group '+(i+1)+' · '+label+mt(t,(g._original||g)[k]),pg?.[3]||'',pg?.[1],4,translateFinding[t]||'',false,
     pg?{url:pg[3],page:pg[1],what:'Resolution'}:res?{doc:{url:res},what:'Resolution'}:null);
   }
  }
  // A decision passage can include multiple pages and endpoint tables. Only use short finding sentences.
  if(!items.length)for(const p of (d.passages||[]))if(p[0].startsWith('Decision'))for(const t of p[2].split(/\n|(?<=[.!?])\s+/)){
   if(t.length<270&&/^(?:There (?:are|were) no |No (?:assessable|usable|suitable) data|Es liegen keine |Kein für die Nutzenbewertung)/i.test(t.trim()))push(t,'Decision finding',p[3],p[1],3,'',false,{url:p[3],page:p[1],what:'Resolution'});
  }
 }else{
  for(const [i,z] of (d.ratings||[]).entries())passage(z.reasoning,z.rating_type+' · '+z.rating+mt(z.reasoning,(z._original||z).reasoning),['r',i],z.rating_type==='ASMR'?20:14);
  passage(d.decision_reasoning,'HAS committee findings'+mt(d.decision_reasoning,o.decision_reasoning),['f','decision_reasoning'],17);
 }
 return items.sort((a,b)=>b.score-a.score);
}
function assess(r,d){
 const excerpts=sourceSnippets(r,d),doc=clinicalSource(r,d);
 const tags=themes.map(t=>t[0]).filter(t=>excerpts.some(s=>s.tags.includes(t)));
 const comparatorText=reviewedReasons[r.id]?.comparator||d.comparator_therapy||d.comparator||(r.de?r.brief[1]:'')||'';
 return {r,d,excerpts,tags,doc,comparatorText};
}
function decisionText({r,d}){
 if(r.de&&d.groups?.length>1){
  const cats={};for(const g of d.groups){const k=g.benefit_extent||'Unspecified';cats[k]=(cats[k]||0)+1}
  return Object.entries(cats).map(([k,v])=>k+' ('+v+'/'+d.groups.length+' groups)').join(' · ');
 }
 return [r.outcome,r.smr&&'SMR '+r.smr,r.asmr&&'ASMR '+r.asmr].filter(Boolean).join(' · ');
}
function highlights(o){
 if(o.r.international)return [o.d.decision_reasoning,o.d.methodology_note].filter(Boolean).join(' ')||o.r.kind;
 if(reviewedReasons[o.r.id])return reviewedReasons[o.r.id].summary;
 const signals=[
 [/keine (?:geeigneten |verwertbaren |bewertbaren |auswertbaren )?daten (?:vorgelegt|vor|zur)|no (?:suitable|usable|assessable) data/,'Missing or unusable evidence for at least one outcome or population'],
 [/absence de (?:donnees (?:robustes? )?|demonstration |preuve )?.{0,40}survie globale|kein(?:en)? statistisch signifikante[rn]? unterschied.{0,55}gesamtuberleben|gesamtuberleben.{0,46}kein statistisch signifikant/,'Limitations in the overall survival evidence'],
 [/surcroit de toxicite|nachteile? bei den nebenwirkungen|surcroit d evenements indesirables/,'Adverse effects highlighted'],
 [/absence de comparaison directe|keine direkt vergleichende|pas de comparaison directe/,'Missing direct comparison'],
 [/comparaison indirecte|indirekten? vergleich/,'Indirect comparison discussed'],
 [/aussagekraft.{0,95}limitiert|incertitudes? sur|incertitudes? concernant|immaturite des donnees/,'Uncertainty about the evidence'],
 [/quantite d effet (?:jugee )?modeste|faible quantite d effet/,'Effect size judged modest']
 ];
 if(o.d?._english)signals.push(
  [/no data (?:were |was )?(?:submitted|available|presented)|no (?:suitable|usable|assessable|relevant) data/,'Missing or unusable evidence for at least one outcome or population'],
  [/(?:absence of|no|lack of) (?:statistically significant )?(?:difference|demonstration|data|evidence).{0,55}overall survival|overall survival.{0,46}no statistically significant/,'Limitations in the overall survival evidence'],
  [/excess (?:toxicity|adverse)|disadvantages? (?:in|for|regarding) (?:side effects|adverse events)/,'Adverse effects highlighted'],
  [/(?:absence of|no|lack of) (?:a )?direct(?:ly)? compar/,'Missing direct comparison'],
  [/indirect comparison/,'Indirect comparison discussed'],
  [/(?:validity|informative value|meaningfulness).{0,95}limited|uncertaint(?:y|ies) (?:about|regarding|concerning|on|surrounding)|immatur(?:e|ity of the) data/,'Uncertainty about the evidence'],
  [/modest (?:effect|quantity of effect|treatment effect)|effect (?:size )?(?:judged|considered|deemed) modest/,'Effect size judged modest']);
 const findings=[...new Set(signals.filter(([rx])=>o.excerpts.some(x=>rx.test(norm(x.text)))).map(x=>x[1]))];
 if(findings.length)return findings.slice(0,3).join(' · ');
 if(o.excerpts.length)return o.tags.length?'Topics in the extracted record include '+o.tags.slice(0,4).join(', ').toLowerCase()+'.':'See the extracted wording below for the committee’s assessment.';
 return 'No explanatory passage was identified in the indexed evidence. Check the official document for the rationale.';
}
function pairContrast(a,b){
 if(a.r.international||b.r.international){
  const describe=o=>o.r.agency+' · '+recordType(o.r)+' ('+dateLabel(o.r)+') · '+decisionText(o)+'.';
  return [describe(a),describe(b),'Check indication, population and review stage before comparing these records.'].join(' ');
 }
 const ref=[a.r.id,b.r.id].sort().join('|');
 if(reviewedPairs[ref])return reviewedPairs[ref];
 const same=a.r.molecule&&a.r.molecule===b.r.molecule;
 const points=[a.r.ref+' — '+decisionText(a)+'. '+b.r.ref+' — '+decisionText(b)+'.'];
 if(a.r.de!==b.r.de)points.push('G-BA assesses added benefit against a specified comparator. HAS considers clinical benefit (SMR) and added improvement (ASMR) separately.');
 const onlyA=a.tags.filter(k=>!b.tags.includes(k)),onlyB=b.tags.filter(k=>!a.tags.includes(k));
 if(a.tags.length&&b.tags.length)for(const [ob,tags] of [[a,onlyA],[b,onlyB]])if(tags.length)points.push('Only the '+ob.r.ref+' excerpts mention '+tags.slice(0,3).join(', ').toLowerCase()+'.');
 if(!same)points.push('Check population and treatment differences before comparing outcomes.');
 return points.join(' ');
}

const pairExamples=[
 ['Imfinzi','D-1227','CT-21546','Survival and subsequent treatment'],
 ['Verzenios','D-1303','CT-21699','Benefit by menopausal status'],
 ['Kisqali','D-1137','CT-21717','Recurrence, toxicity and uncertainty'],
 ['Enhertu','D-1190','CT-21622','Different readings of survival data'],
 ['Itovebi','D-1222','CT-21527','Prior treatment and comparator choice'],
 ['Enhertu','CT-19944','CT-21622','Two indications assessed by HAS']
];
function sampleCompare(){
 const choices=pairExamples.filter(([,a,b])=>byId.has(a)&&byId.has(b));
 return `<div class="comparestart"><div class="card launch"><div class="emptyicon">${ico('Columns2',26)}</div><h2>What drove the verdicts?</h2><p>Choose two to four appraisals to compare clinical evidence, populations, costs and the committees’ own words.</p>${btn('addrecord','Plus','Select appraisal','primary')}</div>
 ${choices.length?`<h3>Explore a comparison</h3><div class="examples">${choices.map(([name,a,b,why])=>`<button class="card" data-act="example" data-val="${a},${b}"><span class="lineinfo">${flag(byId.get(a).agency)} ${a} ${flag(byId.get(b).agency)} ${b}</span><strong>${esc(name)} ${ico('GitCompare',18)}</strong><p>${esc(why)}</p></button>`).join('')}</div>`:''}</div>`;
}
// The source beside a quote: a checked page, the committee document and page it was found
// on, or that document alone when the page is not known. Never the record page.
function quoteSource(x){
 if(x.checked)return refLink(x.url,x.page);
 if(x.cite)return x.cite.what?(x.cite.page?link(withPage(x.cite.url,x.cite.page),x.cite.what+', p. '+x.cite.page,'pagelink','FileText'):x.cite.doc?.url?link(x.cite.doc.url,x.cite.what+' PDF · page not located','pagelink','FileText'):''):citeLink(x.cite,x.agency);
 if(x.page&&x.url)return link(withPage(x.url,x.page),x.page_end&&x.page_end!==x.page?'pp. '+x.page+'–'+x.page_end:'p. '+x.page,'pagelink','FileText');
 if(x.unconfirmed)return '<small class="citation">Source document not confirmed</small>';
 if(x.unlocated&&x.url)return link(x.url,'Opinion PDF · page not located','pagelink','FileText');
 if(x.agency&&x.agency!=='HAS'&&x.agency!=='G-BA'&&x.url)return link(x.url,'Source document','pagelink','FileText');
 if(x.url&&/\.pdf(?:$|#)/i.test(x.url))return link(x.url,'Source PDF · page not given','pagelink','FileText');
 return citeLink(null,x.agency);
}
function quoted(x){
 return `<div class="evidenceQuote"><div class="lineinfo"><b>${esc(x.type)}</b>${x.checked?'<small>Page checked</small>':''}${quoteSource(x)}</div>
 ${x.explain?`<p>${esc(x.explain)}</p>`:''}<blockquote class="equote" dir="auto">${excerpt(x.text,390)}</blockquote></div>`;
}
function rankedExcerpts(o){
 const t=reasonsState.topic,q=norm(reasonsState.text);
 return o.excerpts.filter(x=>(t==='All evidence'||x.tags.includes(t))&&(!q||norm([x.text,x.type,x.explain,...x.tags].join(' ')).includes(q)));
}
function evidenceQuotes(o){
 const found=rankedExcerpts(o);
 if(!found.length)return `<p class="noquote">${o.excerpts.length?'No passage matches this filter. Clear it to see available excerpts.':'No matched rationale. The recorded decision alone cannot establish why it was reached.'}</p>`;
 const n=found.filter(x=>x.checked).length||2;
 return found.slice(0,n).map(quoted).join('')+(found.length>n?folded('More excerpts ('+(found.length-n)+')',found.slice(n).map(quoted).join('')):'');
}
function reasonCard(o,index){
 const {r,d,doc}=o;
 return `<section class="card reasoncard"><div class="reasonintro">
 <div class="cmpname">${agency(r)}<small>${esc(r.ref)} · ${fmtDate(r.day)}</small>${nbtn('removecompare','X','Remove '+r.ref,r.id)}</div>
 <div class="namesline"><button data-act="openrecord" data-val="${esc(r.id)}">${esc(r.brand)}</button>${tag(r)}</div>
 <div class="verdictmeta">${r.international?esc(r.kind+' · '+r.dateBasis)+' · ':''}${[esc(innLabel(r.inn)),...(r.de?(d.groups?.length?[d.groups.length+' patient group'+(d.groups.length===1?'':'s')]:[]):[r.smr&&'SMR '+r.smr,r.asmr&&'ASMR '+r.asmr].filter(Boolean).map(esc))].filter(Boolean).join(' · ')}</div>
 <p>${esc(highlights(o))}</p>
 ${folded('Population and comparator',field('Population',summary(r,d),'',350)+field('Clinical comparator',o.comparatorText||'No structured clinical comparator. Check the committee record.')+(r.de?(d.groups||[]).map((g,i)=>field('Group '+(i+1)+' · '+(g.benefit_extent||'No recorded rating'),g.patient_subgroup)).join(''):''))}
 </div><div class="quotearea"><div class="micro">${ico('BookOpen',15)} Evidence excerpts</div>
 <div data-excerpts="${index}">${evidenceQuotes(o)}</div>
 ${folded('Full recorded reasoning',field(r.international?'Record notes':'Committee findings',d.decision_reasoning||'No narrative captured.',r.international?'':citeAnchor(d,['f','decision_reasoning'],d.decision_reasoning,r.agency),900)+(!r.de?(d.ratings||[]).map((x,i)=>field(x.rating_type+' · '+x.rating,x.reasoning,citeAnchor(d,['r',i],x.reasoning,r.agency),670)).join(''):''))}
 </div><div class="footlinks">${link(doc,r.agency+' source','textlink','FileText')}${btn('openrecord','PanelRightOpen','Full appraisal','outline small',r.id)}</div></section>`;
}
function reasoningView(rows,ds){
 const state=reasonsState;
 state.data=rows.map((r,i)=>assess(r,ds[i]));
 if(rows.length===1){
  const r=rows[0],other=pairExamples.find(a=>a.slice(1,3).includes(r.id))?.slice(1,3).find(id=>id!==r.id);
  const rs=[...new Set([byId.get(other),...all.filter(v=>r.molecule&&r.molecule===v.molecule&&v.agency!==r.agency),...all.filter(v=>r.molecule&&r.molecule===v.molecule&&r!==v)].filter(Boolean))].slice(0,5);
  return `<div class="reasonpair">${reasonCard(state.data[0],0)}<div class="card analytic nextrecord"><h3>Choose another appraisal</h3><p>Check that the populations and lines of treatment match.</p>
  ${rs.map(v=>`<button class="pickrow" data-act="addpick" data-val="${esc(v.id)}"><span>${agency(v)}<small>${esc(v.ref)}</small></span><span><b>${esc(v.brand)}</b><small>${fmtDate(v.day)} · ${esc(ell(v.brief[0]||v.summary||v.inn,110))}</small></span>${ico('Plus',18)}</button>`).join('')}
  ${btn('addrecord','Search','Find another appraisal','outline')}</div></div>`;
 }
 if(state.j>=rows.length||state.i>=rows.length||state.i===state.j){state.i=0;state.j=1}
 const a=state.data[state.i],b=state.data[state.j],topics=themes.map(t=>t[0]).filter(k=>a.tags.includes(k)||b.tags.includes(k));
 if(!topics.includes(state.topic))state.topic='All evidence';
 const pairs=rows.flatMap((u,i)=>rows.map((v,j)=>j>i?`<option value="${i},${j}" ${i===state.i&&j===state.j?'selected':''}>${esc(u.ref)} vs ${esc(v.ref)}</option>`:'')).join('');
 const common=a.tags.filter(t=>b.tags.includes(t));
 return `<div class="card contrast"><div class="gridtop"><h3>${ico('GitCompareArrows',21)} What differed?</h3>${rows.length>2?`<label>Compare pair <select id="pairchoice">${pairs}</select></label>`:''}</div>
 <p>${esc(pairContrast(a,b))}</p>
 ${common.length?`<div class="shared"><b>Topics in both records</b> ${esc(common.join(' · '))}</div>`:''}</div>
 <div class="themefilter"><div><h3>Evidence behind each verdict</h3><small>Filter the available excerpts across both appraisals.</small></div><div class="tools">
 <select id="themetopic" aria-label="Evidence topic">${['All evidence',...topics].map(t=>`<option ${state.topic===t?'selected':''}>${esc(t)}</option>`).join('')}</select>
 <label class="gridsearch">${ico('Search',16)}<input type="search" id="reasonq" value="${esc(state.text)}" aria-label="Find in excerpts" placeholder="Find wording"></label>${nbtn('clearwhy','RotateCcw','Clear evidence filters')}</div></div>
 <div class="reasonpair">${reasonCard(a,state.i)}${reasonCard(b,state.j)}</div>
 <div class="analyticnote">${ico('Info',16)}<span>English notes summarise the evidence. Indented text preserves the source language. Topic matches come from indexed excerpts and may miss relevant evidence. Page links appear only where a source page is available. Clinical ratings, innovation assessments, proposals and listings have distinct meanings.</span></div>`;
}
function redrawQuotes(){for(const c of $$('[data-excerpts]'))c.innerHTML=evidenceQuotes(reasonsState.data[c.dataset.excerpts])}
const whyCommands={
 example:v=>{check=v.split(',').filter(id=>byId.has(id));resetReasons();compareFocus='Verdict reasons';refreshChecks();main(true)},
 clearwhy:()=>{reasonsState.text='';reasonsState.topic='All evidence';$('#themetopic').value='All evidence';$('#reasonq').value='';redrawQuotes()}
};
document.addEventListener('change',ev=>{
 if(ev.target.id==='pairchoice'){resetReasons();[reasonsState.i,reasonsState.j]=ev.target.value.split(',').map(Number);main()}
 if(ev.target.id==='themetopic'){reasonsState.topic=ev.target.value;redrawQuotes()}
});
document.addEventListener('input',ev=>{if(ev.target.id==='reasonq'){reasonsState.text=ev.target.value;redrawQuotes()}});
function explainForExport(data,assessments){
 data[0].push('Clinical comparator','Recorded outcome','Evidence summary','Original excerpt 1','Source 1','Original excerpt 2','Source 2','Original excerpt 3','Source 3','Differences vs selected records');
 assessments.forEach((o,i)=>{
   const cols=Array.from({length:3},(_,j)=>{const x=o.excerpts[j];return x?[x.text,withPage(x.url,x.page)]:['','']}).flat();
   data[i+1].push(o.comparatorText,decisionText(o),highlights(o),...cols,assessments.filter(x=>x!==o).map(x=>x.r.ref+' · '+pairContrast(o,x)).join('\n'));
 });
}
