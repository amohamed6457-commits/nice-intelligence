'use strict';
// PICO eligibility (PICO remediation roadmap, P0.2 to P1). pico.js finds the candidates;
// this file decides how each one answers the question. For every candidate it
//  1. reads the assessed medicine(s) from the record's substance field, and the
//     combination partners its indication names, so a partner cannot stand in for the
//     medicine asked about (alpelisib + fulvestrant is not inavolisib + fulvestrant);
//  2. splits the record into eligibility units: G-BA patient subgroups, or each
//     indication of a record that lists several, so one indication's population
//     cannot leak into another's;
//  3. checks each criterion of the question against each unit: match, mismatch (the
//     unit says otherwise) or unknown (the unit does not say), keeping a missing detail
//     apart from a contradiction, and keeping the unit's own restrictions;
//  4. gives the record the tier of its best unit, with its reasons.
// PICO precision guide (27 Dec): merged conditions are read as leaves (plaque psoriasis is
// not psoriatic arthritis), ages as intervals, severity as a range, and a contradiction
// of the population excludes a unit whatever its medicine (hard gates, step 5). Every
// criterion carries a rule ID (R1 to R13) and the source words it rests on.
// Excluded: the unit contradicts the question. Unresolved: the indication is not stated.
// Exact: the same regimen with every criterion and the comparator confirmed. Direct: the
// same medicine, with a criterion unknown or narrower. Contextual: another medicine for
// the same population. Review flags (restrictions, presentation changes, missing
// comparators) sit beside the tier.
const screening=(()=>{
 const TIERS=['Exact match','Direct candidate','Contextual','Unresolved','Excluded'];
 const VERSION='screening-2026-12-27';
 const pad=t=>' '+t+' ';
 // '+'/'-' notation becomes words before norm(): 'RH+/HER2-' reads as hormone receptor
 // positive, HER2 negative; norm() would otherwise drop the minus.
 const prenorm=t=>String(t??'')
  .replace(/±|\+\s*\/\s*[-−–]/g,' plusminus ')
  .replace(/\b(HER2|HER-2|ERBB2)\s*(?:\+{1,3}|pos\b)/gi,'$1 positive ')
  .replace(/\b(HER2|HER-2|ERBB2)\s*[-−–](?![A-Za-z0-9])/gi,'$1 negative ')
  .replace(/\b(HR|RH|ER|RE|RO|PR|RP|PgR)\s*\+/g,'$1 positive ')
  .replace(/\b(HR|RH|ER|RE|RO|PR|RP|PgR)\s*[-−–](?![A-Za-z0-9])/g,'$1 negative ');
 const N=t=>pad(norm(prenorm(t)));
 const cut=(t,n)=>{t=String(t||'').replace(/\s+/g,' ').trim();if(t.length<=n)return t;const s=t.slice(0,n);return s.slice(0,Math.max(s.lastIndexOf(' '),n-12)).replace(/[,;:(]$/,'')+'…'};
 const uniq=a=>[...new Set(a.filter(Boolean))];

 // ── Medicine identity ─────────────────────────────────────────────────────────
 // Salts, hydrates and dosage-form words are not the medicine; French and German INNs
 // differ from English by a final e (dapagliflozine, Methotrexat): both lose it.
 const SALT=new Set(('hydrochloride hydrochlorid chlorhydrate hydrochlorure dihydrochloride dichlorhydrate hydrobromide bromhydrate sodium sodique natrium '+
  'disodium disodique monosodique potassium potassique kalium dipotassique calcium calcique magnesium mesylate mesilate mesilat dimesilate maleate maleat '+
  'hydrogenomaleate fumarate fumarat hemifumarate tartrate tartrat bitartrate succinate succinat citrate citrat acetate acetat phosphate phosphat diphosphate '+
  'sulfate sulfat sulphate hydrogenosulfate besylate besilate besilat tosylate tosilate tosilat monohydrate monohydrat hemihydrate hemihydrat dihydrate dihydrat '+
  'trihydrate trihydrat sesquihydrate pentahydrate hydrate hydrat anhydre anhydrous wasserfrei propanediol propandiol dimethylsulfoxide meglumine trometamol '+
  'tromethamine olamine diolamine lysinate arginate base equivalent salt sel').split(' '));
 const FORM=new Set(('comprime comprimes gelule gelules solution solutions injectable injectables poudre suspension film pellicule pellicules tablet tablets capsule '+
  'capsules injection infusion perfusion pour buvable orale oral sachet sachets boite flacon flacons seringue seringues stylo stylos rempli remplie preremplie prefilled '+
  'pen tabletten filmtabletten kapseln ampulle durchstechflasche fertigspritze secable microgrammes micronise dose doses enfant adulte').split(' '));
 const GENERIC=new Set(('human sodium potassium calcium magnesium acid acide hydrochloride factor facteur virus vaccine vaccin vaccins toxin toxine alfa beta gamma pegol '+
  'recombinant conjugate conjugated conjugue surface antigen antibody antibodies anticorps immunoglobulin immunoglobuline influenza hepatitis tetanus pertussis '+
  'diphtheria pneumococcal meningococcal combination extract allergen pollen fixed cells cell autologous allogeneic modified purified inactivated live attenuated strain').split(' '));
 const SUFFIX=/(?:mab|tinib|rafenib|ciclib|parib|lisib|platin|taxel|tecan|rubicin|gliflozin|gliptin|glutid|glutide|formin|previr|asvir|buvir|tegravir|navir|virine|cept|degib|zomib|limus|lukast|sartan|olol|dipine|vastatin|xaban|gatran|lutamid|lutamide|relix|mustin|fosfamid|fosfamide|leucel|mycin|cillin|floxacin|conazol|prazol|setron|triptan|gepant|stim|kinra|siran|nersen|citinib|sertib|lisib)$/;
 const NOT_DRUG=new Set('concept exception perception reception inception interception'.split(' '));
 const ABBR={mtx:'methotrexat',tdxd:'trastuzumab deruxtecan',tdm1:'trastuzumab emtansin',ldac:'cytarabin',ast:'osimertinib'};
 const canon=w=>w.length>=7&&w.endsWith('e')?w.slice(0,-1):w;
 const ingKey=name=>norm(name).split(' ').filter(w=>w.length>=3&&!SALT.has(w)&&!FORM.has(w)&&!/^\d/.test(w)).map(canon).join(' ');
 const splitInn=inn=>{const s=String(inn||'');return s.length>160?[]:uniq(s.split(/\s*(?:\/|,|;|\+|\s(?:and|et|und|plus)\s)\s*/i).map(ingKey))};
 // Classes, for 'same class, other medicine' and for prior treatment.
 const DRUG_CLASS={
  'PI3K inhibitor':['alpelisib','inavolisib','idelalisib','copanlisib','duvelisib','umbralisib'],
  'CDK4/6 inhibitor':['palbociclib','ribociclib','abemaciclib'],
  'JAK inhibitor':['tofacitinib','baricitinib','upadacitinib','filgotinib','ruxolitinib','fedratinib','pacritinib','momelotinib','abrocitinib','ritlecitinib'],
  'SGLT2 inhibitor':['dapagliflozin','empagliflozin','canagliflozin','ertugliflozin','sotagliflozin'],
  'TNF inhibitor':['adalimumab','etanercept','infliximab','certolizumab','golimumab'],
  'IL-6 inhibitor':['tocilizumab','sarilumab','satralizumab'],
  'ARNI':['sacubitril'],
  'aromatase inhibitor':['letrozol','anastrozol','exemestan'],
  'oestrogen receptor degrader':['fulvestrant','elacestrant','camizestrant','imlunestrant','giredestrant'],
  'AKT inhibitor':['capivasertib'],
  'PD-1 or PD-L1 inhibitor':['pembrolizumab','nivolumab','atezolizumab','durvalumab','cemiplimab','tislelizumab','dostarlimab','avelumab'],
  'EGFR tyrosine kinase inhibitor':['gefitinib','erlotinib','afatinib','osimertinib','dacomitinib','lazertinib'],
  'GLP-1 receptor agonist':['semaglutid','liraglutid','dulaglutid','exenatid','lixisenatid','tirzepatid'],
  'DPP-4 inhibitor':['sitagliptin','saxagliptin','linagliptin','vildagliptin','alogliptin']
 };
 const classOf=k=>Object.keys(DRUG_CLASS).find(c=>DRUG_CLASS[c].some(m=>k===m||k.startsWith(m+' ')))||(/gliflozin$/.test(k)?'SGLT2 inhibitor':/ciclib$/.test(k)?'CDK4/6 inhibitor':/lisib$/.test(k)?'PI3K inhibitor':'');

 let dict=null;
 function drugs(){
  if(dict&&dict.n===all.length)return dict;
  const words=new Map(),multi=new Map(),labels=new Map(),brandSets=new Map();
  const ingsOf=new Map();
  for(const r of all){
   const ings=splitInn(r.inn);ingsOf.set(r.id,ings);
   for(const k of ings){
    const ws=k.split(' ');
    if(!labels.has(k))labels.set(k,String(r.inn||'').length<60?k:k);
    if(ws.length===1){if(ws[0].length>=5&&!GENERIC.has(ws[0]))words.set(ws[0],k)}
    else if(!GENERIC.has(ws[0])&&ws[0].length>=5){const m=multi.get(ws[0])||[];if(!m.includes(k))m.push(k);multi.set(ws[0],m)}
   }
  }
  for(const r of all){
   const ings=ingsOf.get(r.id);if(!ings.length||ings.length>4)continue;
   for(const b of uniq([norm(r.brand).split(' ')[0],key(r.brand)])){
    if(!b||b.length<4||words.has(canon(b))||multi.has(canon(b))||GENERIC.has(b)||FORM.has(b))continue;
    const m=brandSets.get(b)||new Map(),s=ings.join('|');m.set(s,(m.get(s)||0)+1);brandSets.set(b,m);
   }
  }
  const brands=new Map();
  for(const [b,m] of brandSets){const top=[...m].sort((a,b2)=>b2[1]-a[1]);if(top.length===1||top[0][1]>=2*top[1][1])brands.set(b,top[0][0].split('|'))}
  for(const [a,k] of Object.entries(ABBR))if(!words.has(a))brands.set(a,[k]);
  dict={n:all.length,words,multi,brands,ingsOf};
  return dict;
 }
 const tailOfKnown=(d,c)=>{if(!d.tails){d.tails=new Set();for(const k of d.words.keys())for(let i=1;i<k.length-4;i++)d.tails.add(k.slice(i))}return d.tails.has(c)};
 // Medicines named in normalised text, with their word positions.
 function drugsIn(text){
  const d=drugs(),ws=text.trim().split(' '),out=[];
  for(let i=0;i<ws.length;i++){
   const w=ws[i],c=canon(w);
   if(!w)continue;
   const mm=d.multi.get(c);
   if(mm){
    const hit=mm.find(k=>k.split(' ').every((x,j)=>canon(ws[i+j]||'')===x));
    if(hit){const n=hit.split(' ').length;out.push({key:hit,at:i,len:n});i+=n-1;continue}
   }
   if(d.words.has(c)){out.push({key:d.words.get(c),at:i,len:1});continue}
   if(d.brands.has(w)){for(const k of d.brands.get(w))out.push({key:k,at:i,len:1,brand:w});continue}
   // an unknown name with a medicine's ending, unless it is the tail of a known one ('bociclib')
   if(c.length>=6&&SUFFIX.test(c)&&!NOT_DRUG.has(c)&&!tailOfKnown(d,c))out.push({key:c,at:i,len:1,unknown:true});
  }
  return out;
 }
 const label=k=>k.replace(/(?:^|\s)\S/g,s=>s.toUpperCase()).replace(/^\s/,'');
 const show=k=>k.charAt(0).toUpperCase()+k.slice(1);

 // ── The intervention asked about: regimens of required and optional medicines ──
 // 'A + B', 'A plus B', 'A and B', 'A with B', 'A/B' (two medicines) are one regimen that
 // needs both; 'A ± B', 'A with or without B' make B optional; 'A or B' are alternatives.
 // A brand and its INN ('Rinvoq/upadacitinib') are one medicine.
 const OPTIONAL_BEFORE=/(?:plusminus|with or without|alone or (?:in combination )?with|as monotherapy or (?:in combination )?with|monotherapy or (?:in )?combination with|mono or combination|als monotherapie oder in kombination mit|seul ou en association (?:avec|a)|en monotherapie ou en association (?:avec|a))\s*$/;
 const ALTERNATIVE=/^(?:or|oder|ou|either|alternatively)$/;
 function regimens(raw){
  const t=N(raw),found=drugsIn(t);
  if(!found.length)return [];
  const ws=t.trim().split(' '),regs=[{required:[],optional:[]}];
  let prevEnd=null;
  for(const f of found){
   const between=prevEnd==null?'':ws.slice(prevEnd,f.at).join(' ');
   const ing={key:f.key,label:show(f.key),brand:f.brand||''};
   let slot='required';
   if(prevEnd!=null){
    if(OPTIONAL_BEFORE.test(' '+between))slot='optional';
    else if(ALTERNATIVE.test(between.trim()))regs.push({required:[],optional:[]});
   }
   const reg=regs[regs.length-1];
   if(!reg.required.some(x=>x.key===ing.key)&&!reg.optional.some(x=>x.key===ing.key))reg[slot].push(ing);
   prevEnd=f.at+f.len;
  }
  return regs.filter(r=>r.required.length).map(r=>({...r,label:[r.required.map(x=>x.label).join(' + '),r.optional.length?'± '+r.optional.map(x=>x.label).join(' ± '):''].filter(Boolean).join(' ')}));
 }

 // ── What a record assesses ───────────────────────────────────────────────────
 const COMBO_PHRASE=/ (?:in combination with|in combination to|combined with|together with|in kombination mit|zusammen mit|kombiniert mit|en association (?:avec|a|au|aux)|associe (?:a|au|aux)|in combinazione con|plus) /g;
 const MONO_AFTER=/^ (?:\S+ ){0,2}(?:as|als|en|in) monothera|^ monothera/;
 // is the assessed medicine itself given alone in this text ('upadacitinib als Monotherapie')?
 function monoFor(text,own,brand){
  const names=uniq([...own.map(k=>k.split(' ')[0]),...own.map(k=>k.split(' ')[0]+'e'),norm(brand).split(' ')[0]]).filter(w=>w&&w.length>=4);
  for(const w of names){let at=text.indexOf(' '+w);while(at>=0){let end=at+1+w.length;while(end<text.length&&text[end]!==' ')end++;if(MONO_AFTER.test(text.slice(end,end+40)))return true;at=text.indexOf(' '+w,at+1)}}
  return false;
 }
 // Medicines usually given as the backbone of a combination; the other medicine of a
 // regimen is the one asked about ('upadacitinib + methotrexate' asks about upadacitinib).
 const BACKBONE=new Set(('methotrexat fulvestrant letrozol anastrozol exemestan tamoxifen dexamethason prednison prednisolon carboplatin cisplatin oxaliplatin '+
  'paclitaxel docetaxel pemetrexed capecitabin fluorouracil gemcitabin irinotecan metformin insulin bortezomib lenalidomid rituximab cyclophosphamid').split(' '));
 const primaryOf=reg=>reg.required.find(i=>!BACKBONE.has(i.key))||reg.required[0];
 function partnersIn(text,assessed){
  const out=[];
  for(const m of text.matchAll(COMBO_PHRASE)){
   const after=text.slice(m.index+m[0].length-1,m.index+m[0].length+90);
   for(const f of drugsIn(pad(after.trim())))if(!assessed.includes(f.key)&&!out.includes(f.key))out.push(f.key);
  }
  return out;
 }
 function assessed(r){
  const d=drugs();let ings=d.ingsOf.get(r.id)||splitInn(r.inn);
  if(!ings.length){const b=norm(r.brand).split(' ')[0];if(d.brands.has(b))ings=d.brands.get(b)}
  if(!ings.length)ings=drugsIn(pad(r.molecule||'')).map(f=>f.key);
  return ings;
 }

 // ── Numbers: LVEF / FEVG ranges and ages ────────────────────────────────────────
 // Ranges are [low, high] in whole units; a text's ranges are kept as a union.
 const EF_WORDS=[
  [/\bhfref\b|(?<!mildly |moderately |slightly |mild )reduced ejection fraction|(?<!geringgradig |leichtgradig |leicht )reduzierte[rnms]? (?:linksventrikul\w* )?ejektionsfraktion|fraction d.ejection (?:ventriculaire gauche )?(?:reduite|alteree|diminuee)|fevg (?:reduite|alteree|diminuee)|\bicfer\b|\bic fer\b/,[0,40]],
  [/\bhfmref\b|\bhfmref\b|mildly reduced|mid.range|geringgradig eingeschrankte[rnms]? ejektionsfraktion|(?:moderement|legerement) (?:reduite|alteree)/,[41,49]],
  [/\bhfpef\b|preserved ejection fraction|erhaltene[rnms]? ejektionsfraktion|fraction d.ejection (?:ventriculaire gauche )?(?:preservee|conservee)|fevg (?:preservee|conservee)/,[50,100]]
 ];
 const EF_LABEL=/(?:lvef|fevg|fe vg|\bef\b|ejection fraction|ejektionsfraktion|fraction d.ejection(?: ventriculaire gauche)?)/;
 function efRanges(raw){
  const t=String(raw||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[’']/g,' ');
  const out=[];
  for(const [rx,range] of EF_WORDS)if(rx.test(t))out.push(range);
  const num='(\\d{2})\\s*%?';
  const rx1=new RegExp(EF_LABEL.source+'[^0-9<>≤≥=]{0,14}(≤|<=|=<|<|≥|>=|=>|>|=|of|von|de)?\\s*'+num+'(?:\\s*(?:to|bis|a|-|–|and|und|et)\\s*'+num+')?(?:\\s*(or less|or lower|and below|or below|ou moins|oder weniger|or more|or higher|and above|or above|et plus|oder mehr|ou plus))?','g');
  for(const m of t.matchAll(rx1)){
   const op=m[1]||'',a=+m[2],b=m[3]?+m[3]:null,tail=m[4]||'';
   if(!(a>=5&&a<=90))continue;
   if(b!=null&&b>a){out.push([/>|gt/.test(op)&&!/=/.test(op)?a+1:a,b]);continue}
   if(/or less|or lower|below|ou moins|weniger/.test(tail)||op==='≤'||op==='<='||op==='=<')out.push([0,a]);
   else if(op==='<')out.push([0,a-1]);
   else if(/or more|higher|above|et plus|mehr|ou plus/.test(tail)||op==='≥'||op==='>='||op==='=>')out.push([a,100]);
   else if(op==='>')out.push([a+1,100]);
  }
  return merge(out);
 }
 function merge(list){
  const s=list.map(x=>[...x]).sort((a,b)=>a[0]-b[0]),out=[];
  for(const r of s){const last=out[out.length-1];if(last&&r[0]<=last[1]+1)last[1]=Math.max(last[1],r[1]);else out.push(r)}
  return out;
 }
 const within=(inner,outer)=>inner.every(([a,b])=>outer.some(([c,d])=>a>=c&&b<=d));
 const overlaps=(x,y)=>x.some(([a,b])=>y.some(([c,d])=>a<=d&&c<=b));
 const showRange=list=>list.map(([a,b])=>a<=0?'≤ '+b+'%':b>=100?'≥ '+a+'%':a+'–'+b+'%').join(' or ');
 function ages(raw){
  const t=String(raw||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  const out=[];
  for(const m of t.matchAll(/(?:aged|age|from|ab|a partir de|des|des l age de|im alter (?:von|ab)|ages? de)\s*(\d{1,2})\s*(?:years?|jahren?|ans?)(?:\s*(?:and older|and over|or older|und alter|et plus))?/g))out.push([+m[1],120]);
  for(const m of t.matchAll(/(\d{1,2})\s*(?:years?|jahren?|ans?)\s*(?:and older|and over|or older|und alter|und darüber|et plus)/g))out.push([+m[1],120]);
  for(const m of t.matchAll(/(?:≥|>=|>)\s*(\d{1,2})\s*(?:years?|jahre|ans)/g))out.push([+m[1],120]);
  for(const m of t.matchAll(/(?:<|under|unter|moins de)\s*(\d{1,2})\s*(?:years?|jahren?|ans?)/g))out.push([0,+m[1]-1]);
  return merge(out);
 }

 // ── Prior treatment, in the words a population uses ──────────────────────────────
 // Each kind lists its words; 'within' says which kinds it belongs to, so a question's
 // csDMARD meets a record's 'one or more DMARDs', and anti-TNF meets 'a bDMARD'.
 const P=(id,label,words,within=[])=>({id,label,words:words.map(w=>norm(w)),within});
 const PRIORS=[
  P('ENDO','endocrine therapy',['endocrine','endokrin','hormonotherapie','hormone therapy','hormonal therapy','antihormon','aromatase','letrozol','anastrozol','exemestan','tamoxifen','fulvestrant','traitement hormonal']),
  P('CDK46','a CDK4/6 inhibitor',['cdk4 6','cdk 4 6','cdk4','palbociclib','ribociclib','abemaciclib']),
  P('TNF','an anti-TNF',['anti tnf','tnf inhibitor','tnf hemmer','tnf alpha','tnf blocker','tnf','adalimumab','etanercept','infliximab','certolizumab','golimumab'],['BDMARD','DMARD']),
  P('CSDMARD','a conventional DMARD',['csdmard','conventional dmard','conventional synthetic','klassische dmard','klassischen dmard','konventionelle dmard','konventionellen','dmard conventionnel','traitement de fond conventionnel','methotrexat','leflunomid','sulfasalazin','hydroxychloroquin'],['DMARD']),
  P('BDMARD','a biologic or targeted DMARD',['bdmard','tsdmard','biologic dmard','biological dmard','biotechnologisch','biologique','biotherapie','biotherapy','targeted synthetic','jak inhibitor','anti jak','jak hemmer','inhibiteur de jak','abatacept','tocilizumab','sarilumab','rituximab','baricitinib','tofacitinib','upadacitinib','filgotinib'],['DMARD']),
  P('DMARD','a DMARD',['dmard','dmards','disease modifying','antirheumatic drug','antirheumatika','antirheumatikum','krankheitsmodifizierend','traitement de fond','traitements de fond']),
  P('OST','optimised standard therapy',['optimised standard','optimized standard','optimierte standardtherapie','optimierten standardtherapie','traitement standard optimise','standard therapy','standardtherapie','traitement standard']),
  P('PLAT','platinum-based chemotherapy',['platinum','platin','cisplatin','carboplatin','oxaliplatin','sels de platine'],['CHEMO']),
  P('CHEMO','chemotherapy',['chemotherapy','chemotherapie','chimiotherapie','cytotoxic']),
  P('IO','a PD-1 or PD-L1 inhibitor',['pd 1','pd1','pd l1 inhibitor','checkpoint','immunotherapy','immuntherapie','immunotherapie','pembrolizumab','nivolumab','atezolizumab','durvalumab','cemiplimab']),
  P('EGFRTKI','an EGFR tyrosine kinase inhibitor',['egfr tki','egfr tyrosine kinase','egfr tyrosinkinase','gefitinib','erlotinib','afatinib','osimertinib']),
  P('METFORMIN','metformin',['metformin']),
  P('INSULIN','insulin',['insulin','insuline'])
 ];
 const priorById=new Map(PRIORS.map(p=>[p.id,p]));
 const satisfies=(have,need)=>have===need||priorById.get(have)?.within.includes(need);
 // Words that put a treatment in the past: 'after failure of', 'nach Versagen',
 // 'réponse inadéquate à', 'dont au moins un'.
 const PRIOR_CUE=/\b(?:after|following|post|failure|failing|failed|progress\w*|inadequate(?:ly)?|insufficient\w*|intoleran\w*|not tolerated|did not tolerate|previously treated|pretreated|pre treated|refractory|resistant|exposed|despite|including at least|at least one|nach|versagen|vorbehandl\w*|vorherig\w*|vorangegangen\w*|vorausgegangen\w*|unzureichend|nicht ausreichend|nicht vertragen|unvertraglich\w*|trotz|mindestens|im anschluss an|apres|echec|inadequate|intolerance|deja traite\w*|pretraite\w*|dont au moins|malgre|au moins un|en recours|refractaire)\b/;
 const NAIVE_CUE=/\b(?:naive|naif|naifs|therapienaiv\w*|no prior|without prior|not previously treated|not received|never received|have not received|had not received|keine vorherige|keine vorbehandlung|nicht vorbehandelt|ohne vorherige|kein\w* vorherig\w*|die keine|n ayant pas recu|non pretraite\w*|sans traitement anterieur|jamais traite)\b/;
 function mentions(text,p){
  const hits=[];
  for(const w of p.words){let at=text.indexOf(' '+w);while(at>=0){let end=at+1+w.length;if(w.length>4||text[end]===' '){while(end<text.length&&text[end]!==' ')end++;hits.push([at,end])}at=text.indexOf(' '+w,at+1)}}
  return hits;
 }
 // 'prior': the unit requires the treatment before; 'naive': it requires none of it.
 function priorStatus(text,p){
  let prior=false,naive=false;
  for(const [at,end] of mentions(text,p)){
   const before=text.slice(Math.max(0,at-90),at+1),after=text.slice(end,end+40);
   if(NAIVE_CUE.test(before.slice(-70))||/^ ?(?:\S+ ){0,2}(?:naive|naif|naifs|therapienaiv)/.test(after))naive=true;
   else if(PRIOR_CUE.test(before)||/^ ?(?:\S+ ){0,2}(?:experienced|ir|inadequate|refractory|failure|failed|pretreated|vorbehandelt|resistant)\b/.test(after))prior=true;
  }
  return naive&&!prior?'naive':prior?'prior':null;
 }
 const ADDON=/(?:en ajout (?:a |au |aux |d un |d une |de )?|in addition to|added to|add on to|on top of|zusatzlich zu|zusatzlich zur|in kombination mit einer|associe a un|en association a un)\s*/;

 // ── Comparators ─────────────────────────────────────────────────────────────────
 // Standard of care and optimised standard therapy are candidate equivalents in all
 // three languages; the regimen and population are still checked.
 const SOC=['standard of care','standard care','soc','standard therapy','standard treatment','usual care','optimised standard','optimized standard','optimal medical therapy',
  'guideline directed medical therapy','gdmt','background therapy','best standard','optimierte standardtherapie','optimierten standardtherapie','standardtherapie','leitliniengerecht',
  'traitement standard','traitement standard optimise','traitement conventionnel','prise en charge standard','traitement usuel','soins courants'].map(w=>norm(w));
 const TPC=['physician s choice','physicians choice','investigator s choice','treatment of physician s choice','nach massgabe des arztes','arztlicher massgabe','patientenindividuell','choix du medecin','choix de l investigateur'].map(w=>norm(w));
 const hasAny=(t,ws)=>ws.some(w=>w.length<=4?t.includes(' '+w+' '):t.includes(' '+w));
 function comparatorMatch(q,text){
  const askSOC=hasAny(q.cmpText,SOC),askTPC=hasAny(q.cmpText,TPC);
  const qd=uniq(drugsIn(N(q.comparatorLabel||'')).map(f=>f.key)),td=new Set(drugsIn(text).map(f=>f.key));
  const listed=qd.filter(k=>td.has(k));
  if(listed.length)return {status:'match',note:listed.map(show).join(', ')+' listed'};
  if(askSOC&&hasAny(text,SOC)){
   const same=/optimi[sz]ed standard|optimierte|standard optimise/.test(q.cmpText)&&/optimi[sz]ed|optimiert|optimise/.test(text);
   return same?{status:'match',note:'same wording'}:{status:'differs',note:'candidate equivalent: standard of care ≈ optimised standard therapy; verify the regimen'};
  }
  if(askTPC&&hasAny(text,TPC))return {status:'match',note:"physician's choice"};
  const cls=q.comparator.filter(c=>c.kind==='class'&&c.test(text));
  if(cls.length)return qd.length?{status:'differs',note:'same class ('+cls.map(c=>c.label).join(', ')+'); '+qd.map(show).join(', ')+' not listed'}:{status:'match',note:cls.map(c=>c.label).join(', ')};
  if(!qd.length&&!askSOC&&!askTPC){const m=q.comparator.filter(c=>c.kind!=='class'&&c.test(text));if(m.length)return {status:'match',note:m.map(c=>c.label).join(', ')}}
  return null;
 }

 // ── Leaf indications (PICO precision guide, step 2) ───────────────────────────────
 // The condition vocabulary keeps families for retrieval ('Psoriasis / psoriatic
 // arthritis'); eligibility needs the leaf. Aliases are versioned data in the languages
 // of the records; complete phrases are read before generic ones, and a generic mention
 // ('psoriasis') is never proof of a leaf ('plaque psoriasis').
 const LEAVES_VERSION='leaves-2026-12-27';
 const LEAF_DATA={
  'Psoriasis / psoriatic arthritis':{generic:['psoriasis','schuppenflechte','psoriasi'],genericLabel:'psoriasis (subtype not stated)',covers:['plaque_psoriasis','pustular_psoriasis'],leaves:[
   ['plaque_psoriasis','plaque psoriasis',['plaque psoriasis','plaque type psoriasis','plaque typ psoriasis','psoriasis vom plaque typ','chronic plaque psoriasis','psoriasis vulgaris','psoriasis en plaques','psoriasis en plaque','psoriasis a plaques','psoriasis de placas','psoriasis en placas','psoriasi a placche','psoriasi a placca','plaque psoriasis','nail psoriasis','nagelpsoriasis','scalp psoriasis','psoriasis du cuir chevelu','psoriasis ungueal','kopfhautpsoriasis']],
   ['psoriatic_arthritis','psoriatic arthritis',['psoriatic arthritis','psoriatic arthropathy','psoriasis arthritis','psoriasisarthritis','psoriatische arthritis','psoriatischen arthritis','arthritis psoriatica','rhumatisme psoriasique','arthrite psoriasique','arthropathie psoriasique','artritis psoriasica','artritis psoriatica','artrite psoriasica','psoriatische artritis','psa']],
   ['pustular_psoriasis','generalised pustular psoriasis',['generalized pustular psoriasis','generalised pustular psoriasis','generalisierte pustulose psoriasis','generalisierten pustulosen psoriasis','generalisierter pustuloser psoriasis','pustulose psoriasis','pustulosen psoriasis','pustuloser psoriasis','psoriasis pustulosa','psoriasis pustuleux generalise','psoriasis pustuleux','psoriasis pustuleuse','psoriasis pustular generalizada','psoriasis pustulosa generalizada','psoriasi pustolosa generalizzata','psoriasi pustolosa','gpp','ppg','pustular psoriasis','palmoplantar pustulosis','pustulose palmoplantaire']]
  ]},
  'Gastric / oesophageal cancer':{generic:[],genericLabel:'',covers:[],leaves:[
   ['gastric_cancer','gastric cancer',['gastric cancer','gastric adenocarcinoma','stomach cancer','magenkarzinom','magenkrebs','adenokarzinom des magens','karzinom des magens','cancer de l estomac','cancer gastrique','adenocarcinome gastrique','cancer gastrico','adenocarcinoma gastrico','cancro gastrico','maagkanker','gastric','stomach','magen','magens','estomac','gastrique','gastrico','gastrica']],
   ['oesophageal_cancer','oesophageal cancer',['oesophageal cancer','esophageal cancer','oesophageal squamous','esophageal squamous','oesophageal carcinoma','esophageal carcinoma','osophaguskarzinom','karzinom des osophagus','plattenepithelkarzinom des osophagus','cancer de l oesophage','carcinome epidermoide de l oesophage','cancer de esofago','cancro esofageo','slokdarmkanker','oesophageal','esophageal','oesophagus','esophagus','osophagus','osophagealen','oesophage','oesophagien','esofago','esofageo']],
   ['gej','gastro-oesophageal junction cancer',['gastroesophageal junction','gastro oesophageal junction','gastrooesophageal junction','gastro esophageal junction','gej','gastroosophagealen ubergangs','gastroosophagealen ubergang','jonction oesogastrique','jonction oeso gastrique','union gastroesofagica','giunzione gastroesofagea'],{bridge:['gastric_cancer','oesophageal_cancer']}]
  ]},
  'Sarcoma / GIST':{generic:['sarcoma','sarkom','sarcome','sarcomi'],genericLabel:'sarcoma (subtype not stated)',covers:['gist','soft_tissue_sarcoma','bone_sarcoma'],leaves:[
   ['gist','GIST',['gist','gastrointestinal stromal','gastrointestinale stromatumor','gastrointestinalen stromatumoren','tumeurs stromales gastro intestinales','tumeur stromale gastro intestinale','tumores del estroma gastrointestinal','tumori stromali gastrointestinali']],
   ['soft_tissue_sarcoma','soft tissue sarcoma',['soft tissue sarcoma','weichteilsarkom','weichteilsarkome','sarcome des tissus mous','sarcomes des tissus mous','liposarcoma','leiomyosarcoma','liposarkom','leiomyosarkom','liposarcome','leiomyosarcome','sarcoma de tejidos blandos','sarcoma dei tessuti molli']],
   ['bone_sarcoma','bone sarcoma',['osteosarcoma','osteosarkom','osteosarcome','ewing']]
  ]},
  'Hepatitis B / D':{generic:[],genericLabel:'',covers:[],leaves:[
   ['hepatitis_b','hepatitis B',['hepatitis b','chronic hepatitis b','hbv','hepatite b','vhb','chronische hepatitis b','hepatitis b cronica','epatite b']],
   ['hepatitis_d','hepatitis D (delta)',['hepatitis d','hepatitis delta','hdv','hepatite d','hepatite delta','vhd','epatite delta']]
  ]},
  "Alzheimer's / dementia":{generic:['dementia','demenz','demence','demencia','demenza','dementie'],genericLabel:'dementia (type not stated)',covers:['alzheimers','other_dementia'],leaves:[
   ['alzheimers',"Alzheimer's disease",['alzheimer','alzheimer s','alzheimer disease','alzheimer krankheit','alzheimer demenz','morbus alzheimer','maladie d alzheimer','enfermedad de alzheimer','malattia di alzheimer','ziekte van alzheimer']],
   ['other_dementia','another dementia',['lewy','parkinson s disease dementia','parkinson demenz','vascular dementia','vaskulare demenz','frontotemporal','demence a corps de lewy','demence vasculaire']]
  ]},
  'Atrial fibrillation / stroke':{generic:['stroke','schlaganfall','avc','accident vasculaire cerebral','ictus'],genericLabel:'stroke (type not stated)',covers:[],leaves:[
   ['atrial_fibrillation','atrial fibrillation',['atrial fibrillation','vorhofflimmern','fibrillation atriale','fibrillation auriculaire','fibrilacion auricular','fibrillazione atriale','boezemfibrilleren','nvaf']],
   ['acute_stroke','acute ischaemic stroke',['acute ischaemic stroke','acute ischemic stroke','akuter ischamischer schlaganfall','akuten ischamischen schlaganfalls','avc ischemique aigu','accident vasculaire cerebral ischemique aigu','ictus isquemico agudo','ictus ischemico acuto']]
  ]},
  'Sickle cell / thalassaemia':{generic:[],genericLabel:'',covers:[],leaves:[
   ['sickle_cell','sickle cell disease',['sickle cell','sichelzell','drepanocytose','drepanocytaire','anemia falciforme','anemia drepanocitica','sikkelcel']],
   ['thalassaemia','thalassaemia',['thalassaemia','thalassemia','thalassamie','thalassemie','talasemia','beta thalass']]
  ]},
  'Macular degeneration / oedema':{generic:['macular','makula','maculaire','macula','maculare'],genericLabel:'macular disease (type not stated)',covers:[],leaves:[
   ['namd','neovascular AMD',['neovascular age related macular degeneration','neovascular amd','namd','wet amd','age related macular degeneration','amd','altersabhangige makuladegeneration','altersabhangigen makuladegeneration','feuchte amd','dmla','degenerescence maculaire liee a l age','degeneracion macular asociada a la edad','degenerazione maculare legata all eta','maculadegeneratie']],
   ['dme','diabetic macular oedema',['diabetic macular oedema','diabetic macular edema','dme','diabetisches makulaodem','diabetischen makulaodems','diabetischem makulaodem','oedeme maculaire diabetique','edema macular diabetico','edema maculare diabetico']],
   ['rvo','macular oedema after retinal vein occlusion',['retinal vein occlusion','branch retinal vein','central retinal vein','retinal branch vein','rvo','brvo','crvo','rbvo','venenverschluss','venenverschlusses','venenastverschluss','venenastverschlusses','zentralvenenverschluss','zentralvenenverschlusses','retinaler venenverschluss','occlusion veineuse retinienne','occlusion de branche veineuse','branche veineuse retinienne','veine centrale de la retine','obvr','ovcr','ovr','oclusion venosa retiniana','occlusione venosa retinica']],
   ['myopic_cnv','myopic choroidal neovascularisation',['myopic choroidal neovascular','myopic cnv','pathologischen myopie','pathologischer myopie','myopie forte','pathologic myopia','pathological myopia']],
   ['geographic_atrophy','geographic atrophy',['geographic atrophy','geografische atrophie','atrophie geographique']]
  ]},
  'Insomnia / sleep':{generic:['sleep disorder','troubles du sommeil','schlafstorung'],genericLabel:'sleep disorder (type not stated)',covers:[],leaves:[
   ['insomnia','insomnia',['insomnia','insomnie','insomnio','insonnia','schlafstorungen','slapeloosheid','ein und durchschlafstorung']],
   ['narcolepsy','narcolepsy',['narcolepsy','narkolepsie','narcolepsie','narcolepsia']],
   ['sleep_apnoea','obstructive sleep apnoea',['obstructive sleep apnoea','obstructive sleep apnea','schlafapnoe','apnee obstructive du sommeil','apnees obstructives du sommeil','apnea obstructiva del sueno','apnea ostruttiva']]
  ]},
  'Multiple sclerosis':{generic:['multiple sclerosis','multiple sklerose','multipler sklerose','sclerose en plaques','esclerosis multiple','sclerosi multipla','multiple sclerose'],genericLabel:'multiple sclerosis (form not stated)',covers:['relapsing_ms','ppms','spms'],leaves:[
   ['relapsing_ms','relapsing multiple sclerosis',['relapsing multiple sclerosis','relapsing forms of multiple sclerosis','relapsing remitting','rrms','rms','schubformig','schubformige','schubformigen','schubformiger','remittierend','remittierende','formes recurrentes','forme recurrente','sep rr','sclerose en plaques recurrente','esclerosis multiple recurrente','sclerosi multipla recidivante']],
   ['ppms','primary progressive multiple sclerosis',['primary progressive','primar progrediente','primar progredienten','ppms','progressive primaire','sep pp','primaria progresiva','primariamente progressiva']],
   ['spms','secondary progressive multiple sclerosis',['secondary progressive','sekundar progrediente','sekundar progredienten','spms','secondaire progressive','sep sp','secundaria progresiva','secondariamente progressiva']]
  ]}
 };
 const LEAF_FAMILIES=(()=>{
  const out={};
  for(const [label,f] of Object.entries(LEAF_DATA)){
   const byId={},specific=[];
   for(const [id,name,aliases,extra={}] of f.leaves){byId[id]={id,label:name,...extra};for(const a of aliases){const k=norm(a);if(k)specific.push([k,byId[id]])}}
   specific.sort((a,b)=>b[0].length-a[0].length);
   out[label]={label,byId,specific,generic:f.generic.map(norm).filter(Boolean),genericLabel:f.genericLabel,covers:f.covers};
  }
  return out;
 })();
 // A mention negated, given as a comorbidity, risk factor or past history, or said of an
 // excluded group, is not the assessed indication.
 const NEG_NEAR=/\b(?:ohne|without|sans|keine?r?n?|kein|absence of|free of|no|not including|excluding|except|ausser|ausgenommen|a l exclusion d\w*|hors|pas de|pas d)(?: \S+){0,3} $/;
 const SIDE_NEAR=/\b(?:risk factors?|risikofaktor\w*|facteurs? de risque|comorbidit\w*|komorbidit\w*|begleiterkrank\w*|history of|anamnes\w*|antecedents?|vorgeschichte)\b/;
 const SIDE_CLOSE=/\b(?:such as|wie z b|z b|e g|notamment|insbesondere)(?: \S+){0,3} $/;
 const SIDE_AFTER=/^ (?:\S+ ){0,3}(?:als komorbiditat|as (?:a )?comorbidity|comme comorbidite|were excluded|was excluded|are excluded|ausgeschlossen|exclus|exclues|excluded)\b/;
 const incidental=(t,at,end)=>NEG_NEAR.test(t.slice(Math.max(0,at-40),at+1))||SIDE_NEAR.test(t.slice(Math.max(0,at-70),at+1))||SIDE_CLOSE.test(t.slice(Math.max(0,at-40),at+1))||SIDE_AFTER.test(t.slice(end,end+40));
 const COORD=/^\s*(?:,|;|and|et|und|or|ou|oder|y|e|o|sowie|as well as|ainsi que|bzw|respectively)\s*(?:(?:of|de|du|des|der|die|das|la|le|les|l|d|in|im|dans)\s+){0,2}$/;
 const LEAF_AFTER_COORD=/\b(?:and|et|und|sowie|ainsi que|as well as|y|e|or|ou|oder|bzw)(?: \S+){0,2} $/;
 const COMORBID_BEFORE=/\b(?:with|mit|atteints?|atteintes?|ayant|having|bei|in patients|chez les patients|con|affetti da)(?: \S+){0,2} $/;
 function leavesIn(fam,t){
  const spans=[],found=new Map();
  for(const [alias,leaf] of fam.specific){
   let at=t.indexOf(' '+alias+' ');
   while(at>=0){
    const s=at+1,e=s+alias.length;
    if(!spans.some(([a,b])=>s<b&&e>a)){spans.push([s,e,leaf.id]);if(!incidental(t,at,e)&&!found.has(leaf.id))found.set(leaf.id,[s,e])}
    at=t.indexOf(' '+alias+' ',at+1);
   }
  }
  const live=spans.filter(([s,,id])=>found.get(id)?.[0]===s||found.has(id));
  let generic=false,coord=false;
  for(const alias of fam.generic){
   let at=t.indexOf(' '+alias);
   while(at>=0){
    const tail=t.slice(at+1+alias.length).match(/^(?:s|e|es|en|n|i)? /);
    if(!tail){at=t.indexOf(' '+alias,at+1);continue}
    const s=at+1,e=s+alias.length+tail[0].length-1;
    if(!spans.some(([a,b])=>s>=a&&s<b)&&!incidental(t,at,e)){
     generic=true;
     // listed as its own indication: 'psoriasis …, and psoriatic arthritis' (a coordinator just
     // before the leaf), or 'psoriatic arthritis and psoriasis'; not 'patients with psoriasis and PsA'
     const withBefore=COMORBID_BEFORE.test(t.slice(Math.max(0,s-32),s));
     if(live.some(([a,b])=>(a>=e&&a-e<=260&&!withBefore&&LEAF_AFTER_COORD.test(t.slice(Math.max(e,a-34),a)))||(s>=b&&s-b<=40&&COORD.test(t.slice(b,s)))))coord=true;
    }
    at=t.indexOf(' '+alias,at+1);
   }
  }
  return {leaves:found,generic,coord};
 }
 const leafNames=(fam,ids)=>[...ids].map(id=>fam.byId[id]?.label||id).join(', ');

 // ── The question's disease, said as the indication ───────────────────────────────
 // 'ohne symptomatische chronische Herzinsuffizienz', 'heart failure as a comorbidity' and
 // 'risk factors such as heart failure' name the disease without making it the indication.
 function diseaseHere(ctx,t){
  for(const c of ctx.disease){
   if(!c.test(t))continue;
   const ws=c.words.filter(w=>!w.startsWith('re:')).map(w=>w.replace(/^\*/,''));
   let any=false;
   for(const w of ws){
    let at=t.indexOf(' '+w);
    while(at>=0){
     any=true;
     if(!incidental(t,at,at+1+w.length))return true;
     at=t.indexOf(' '+w,at+1);
    }
   }
   if(!any)return true;                  // a concept written as a pattern: trust its own test
  }
  return false;
 }
 // The comparator of the CEESP economic evaluation (the manufacturer's model as CEESP
 // assessed it): not the Transparency Committee's comparator, and not a trial arm.
 const econComparator=r=>String((typeof ceesp!=='undefined'&&ceesp[r.id]?.[3])||(typeof econ!=='undefined'&&econ?.opinions?.[r.id]?.base?.comparator)||'').trim();
 // The Transparency Committee's ASMR comparison, from the HAS ratings (publish_site writes
 // it into data/pico.bin): an agency statement. 'Par rapport à la présentation déjà
 // inscrite' marks a presentation change; 'dans la stratégie' names no comparator.
 function asmrOf(d){
  const x=d.px&&d.px[3];if(!x||!x.asmr?.length)return null;
  const named=x.asmr.filter(a=>!/strat[ée]gie|no named comparator/i.test(a.c)&&!/pr[ée]sentation|dosage|conditionnement|gamme|forme pharmaceutique/i.test(a.c));
  const presentation=x.asmr.some(a=>/pr[ée]sentation|dosage|conditionnement|gamme|forme pharmaceutique/i.test(a.c));
  const strategy=x.asmr.some(a=>/strat[ée]gie|no named comparator/i.test(a.c));
  return {named,presentation,strategy,all:x.asmr,cand:x.cand||[],
   text:named.map(a=>'ASMR '+a.r+' vs '+a.c).join('; '),quote:(named[0]||x.asmr[0]).q||''};
 }

 // ── Ages as intervals (step 4): [low, high) in years, the high end exclusive ───────
 // Numbers come before labels: 'Kinder und Jugendliche von 6 bis < 18 Jahren' is [6,18),
 // whatever 'Kinder' alone would say. A label is added only for an age group the numbers
 // leave out ('adults and children from 6 years': [6,∞)). Durations ('for up to 2 years')
 // are not ages. Text that names an age the patterns cannot read is flagged.
 const AGE_UNIT='(?:years?|yrs?|jahre?n?|lebensjahr\\w*|ans?|anos|anni|jaar)\\b';
 const AGE_OPEN=200;
 const DURATION_BEFORE=/(?:\bfor|\bduring|\bover|\bwithin|\bpendant|\bdurant|\bwahrend|\buber|\bfollow up|\bsuivi|\bduration|\bduree|\bdauer|\bnach)\s*(?:up to |bis zu |jusqu a |\S+ ){0,2}$/;
 const DURATION_AFTER=/^\s*(?:of|de|d|der|des|du)\s+(?:treatment|traitement|follow|suivi|therapy|therapie|behandlung|exposure|exposition)/;
 const AGE_LABELS=[
  ['adults',18,AGE_OPEN,/\b(?:adults?|adulte?s?|erwachsen\w*|adultos?|adultas?|adulti|volwassen\w*)\b/],
  ['adolescents',12,18,/\b(?:adolescen\w*|jugendlich\w*|adolescenti|adolescenten)\b/],
  ['children',0,18,/\b(?:child|children|paediatric|pediatric|kinder|kindern|kindes|padiatrisch\w*|enfants?|pediatriques?|ninos?|ninas?|bambin\w*|kinderen|infants?|saugling\w*|nourrissons?)\b/],
  ['elderly',65,AGE_OPEN,/\b(?:elderly|older adults|personnes agees|sujets ages|ancianos|anziani|ouderen)\b/]
 ];
 function ageSpans(raw){
  const t=String(raw||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[’']/g,' ').replace(/\s+/g,' ');
  const spans=[],quotes=[],used=[];
  const free=(at,len)=>!used.some(([a,b])=>at<b&&at+len>a);
  const push=(lo,hi,m,at)=>{
   if(!(lo>=0&&hi<=AGE_OPEN&&lo<hi))return;
   if(DURATION_BEFORE.test(t.slice(Math.max(0,at-24),at))||DURATION_AFTER.test(t.slice(at+m.length,at+m.length+30)))return;
   spans.push([lo,hi]);quotes.push(m.trim());used.push([at,at+m.length]);
  };
  const n='(\\d{1,2})',U=AGE_UNIT;
  const each=(rx,f)=>{for(const m of t.matchAll(new RegExp(rx,'g')))if(free(m.index,m[0].length))f(m)};
  // '6 bis < 18 Jahre', '6 à moins de 18 ans', '6 to less than 18 years', 'de 6 a menos de 18 anos'
  each(n+'\\s*(?:'+U+'\\s*)?(?:bis|to|a|-|–|al|fino a|tot)\\s*(?:<|unter|under|moins de|less than|younger than|menos de|meno di|jonger dan|inferieur a|inferiore a)\\s*'+n+'\\s*'+U,m=>push(+m[1],+m[2],m[0],m.index));
  // '6 bis 17 Jahre', 'aged 6 to 17 years', '6–17 ans', 'between 6 and 17 years'
  each('(?:between |zwischen |entre |tra )?'+n+'\\s*(?:'+U+'\\s*)?(?:bis|to|a|-|–|and|und|et|y|e|al|tot)\\s*'+n+'\\s*'+U,m=>push(+m[1],+m[2]+1,m[0],m.index));
  // upper bounds, inclusive: '18 years or younger', '≤ 17 years', 'bis zu 17 Jahren'
  each(n+'\\s*'+U+'\\s*(?:or younger|and younger|or less|and under|und junger|ou moins|et moins|o menos|e meno)',m=>push(0,+m[1]+1,m[0],m.index));
  each('(?:≤|<=|=<|up to|bis zu|jusqu a|hasta|fino a)\\s*'+n+'\\s*'+U,m=>push(0,+m[1]+1,m[0],m.index));
  // lower bounds: 'aged 12 years and older', 'ab 12 Jahren', 'à partir de 12 ans', '≥ 12 years'
  each(n+'\\s*'+U+'\\s*(?:and older|and over|or older|or over|and above|und alter|und alteren?|und daruber|et plus|ou plus|o mas|y mayores|e oltre|e piu|en ouder)',m=>push(+m[1],AGE_OPEN,m[0],m.index));
  each('(?:aged|age)\\s*'+n+'\\s*(?:'+U+'\\s*)?(?:and older|and over|or older|\\+)',m=>push(+m[1],AGE_OPEN,m[0],m.index));
  each('(≥|>=|=>|>)\\s*'+n+'\\s*'+U,m=>push(m[1]==='>'?+m[2]+1:+m[2],AGE_OPEN,m[0],m.index));
  each('(?:pari o superiore a|uguale o superiore a|superiore a|superieur ou egal a|superieur a|igual o mayor de|mayores de|mayor de|older than|over the age of|alter als|ouder dan)\\s*'+n+'\\s*'+U,m=>push(+m[1],AGE_OPEN,m[0],m.index));
  each('(?:aged|age of|ab dem alter von|im alter von|im alter ab|alter von|ab|from|a partir de los|a partir de|des l age de|des|a partire dai|a partire da|vanaf|ages? de|agees? de|ages de)\\s*'+n+'\\s*'+U+'(?!\\s*(?:bis|to|-|–|a \\d|tot|or younger|and younger|or less|und junger|ou moins|et moins))',m=>push(+m[1],AGE_OPEN,m[0],m.index));
  // upper bounds, exclusive: 'under 18', 'unter 18 Jahren', 'moins de 18 ans', '< 18 years'
  each('(?:<|under|unter|moins de|less than|younger than|menos de|menores de|meno di|inferiore a|jonger dan)\\s*'+n+'\\s*'+U,m=>push(0,+m[1],m[0],m.index));
  // labels
  const labels=AGE_LABELS.filter(([,,,rx])=>rx.test(t));
  const numeric=mergeHalf(spans);
  const extra=labels.filter(([,lo,hi])=>!numeric.some(([a,b])=>lo<b&&a<hi));
  const all=mergeHalf([...numeric,...extra.map(([,lo,hi])=>[lo,hi])]);
  // an age written in a form the patterns did not read ('18 Jahre alt'): flag it
  const unread=[...t.matchAll(new RegExp('\\b\\d{1,2}\\s*'+U,'g'))].filter(m=>free(m.index,m[0].length)&&!DURATION_BEFORE.test(t.slice(Math.max(0,m.index-24),m.index))&&!DURATION_AFTER.test(t.slice(m.index+m[0].length,m.index+m[0].length+30)));
  return {spans:all,numeric,labels:labels.map(l=>l[0]),quote:quotes[0]||labels.map(l=>l[0]).join(', '),
   both:extra.length>0&&numeric.length>0,unread:unread.length?unread[0][0]:''};
 }
 function mergeHalf(list){
  const s=list.map(x=>[...x]).sort((a,b)=>a[0]-b[0]),out=[];
  for(const r of s){const last=out[out.length-1];if(last&&r[0]<=last[1])last[1]=Math.max(last[1],r[1]);else out.push(r)}
  return out;
 }
 const hOverlap=(x,y)=>x.some(([a,b])=>y.some(([c,d])=>a<d&&c<b));
 const hWithin=(inner,outer)=>inner.every(([a,b])=>outer.some(([c,d])=>a>=c&&b<=d));
 const showAge=list=>list.map(([a,b])=>b>=AGE_OPEN?a+'+ years':a<=0?'under '+b+' years':a+' to under '+b+' years').join(' or ');

 // ── Severity as a range (mild 1, moderate 2, severe 3): severe-only is narrower than
 // moderate-to-severe, not a contradiction ────────────────────────────────────────
 const SEV_LEVEL=w=>/^(?:mild|leicht|leger|legere|leve|lieve|licht)/.test(w)?1:/^(?:moderat|mittelschwer|mittelgradig|moder|matig)/.test(w)?2:3;
 function severity(t){
  const m=t.match(/\b(mild\w*|leicht\w*|leger\w*|leve|lieve|licht\w*|moderat\w*|mittelschwer\w*|mittelgradig\w*|moder\w*|matig\w*) (?:to|bis|a|tot|or|oder|ou|o) (moderat\w*|mittelschwer\w*|moder\w*|matig\w*|sever\w*|schwer\w*|grav\w*|ernstig\w*)\b/);
  if(m){const a=SEV_LEVEL(m[1]),b=SEV_LEVEL(m[2]);return {range:[Math.min(a,b),Math.max(a,b)],quote:m[0].trim()}}
  const lv=[],qs=[];
  const take=(rx,v)=>{const x=t.match(rx);if(x){lv.push(v);qs.push(x[0].trim())}};
  take(/\b(?:mild|mildly|leichte[nrs]?|leichtgradig\w*|legere?s?|leve|leves|lieve|lichte)\b/,1);
  take(/\b(?:moderate|moderately|mittelschwer\w*|mittelgradig\w*|moderee?s?|moderad[ao]s?|moderat[aoie]|matige?)\b/,2);
  take(/\b(?:severe|severely|schwere[nrs]?|schwer|schwergradig\w*|severes|grave|graves|severa|severas|severo|severi|ernstige?)\b/,3);
  return lv.length?{range:[Math.min(...lv),Math.max(...lv)],quote:qs.join(' · ')}:null;
 }
 const showSev=([a,b])=>a===b?['mild','moderate','severe'][a-1]:['mild','moderate','severe'][a-1]+' to '+['mild','moderate','severe'][b-1];

 // ── Candidates for systemic therapy ('für eine systemische Therapie in Frage kommen'),
 // or patients after it failed (narrower) ─────────────────────────────────────────
 const SYSTEMIC=/\b(?:systemic|systemische[nrms]?|systemique|systemiques|sistemic[ao]s?|sistemica)\b/;
 const SYS_AFTER=/\b(?:after|failure|failed|inadequate\w*|insufficient\w*|intoleran\w*|contraindicat\w*|contra indicat\w*|responded inadequately|did not tolerate|versagen|unzureichend\w*|nicht angesprochen|unvertraglich\w*|echec|reponse insuffisante|contre indication|intolerance)\b/;
 const SYS_CAND=/\b(?:candidates?|eligible|suitable|considered for|in frage|infrage|geeignet|candidats?|necessit\w*|require\w*|requiring|in need of|needs?|benotig\w*|initial|first|erstmalig\w*|erstlinie\w*|naive)\b/;
 // German puts the failure after the therapy ('die auf eine systemische Therapie unzureichend angesprochen haben')
 const SYS_AFTER_NEXT=/^(?: \S+){0,22}? (?:unzureichend\w*|nicht (?:ausreichend )?angesprochen|nicht vertragen|unvertraglich\w*|versagt\w*|kontraindiziert\w*|contre indique\w*|inadequately|failed|not tolerated|intolerant)\b/;
 function systemicStatus(t){
  let at=t.search(SYSTEMIC),seen=false,after=false,cand=false;
  while(at>=0){
   seen=true;
   const before=t.slice(Math.max(0,at-110),at),near=t.slice(Math.max(0,at-60),at+50);
   if(SYS_AFTER.test(before)||SYS_AFTER_NEXT.test(t.slice(at-1,at+170)))after=true;else if(SYS_CAND.test(near))cand=true;
   const next=t.slice(at+1).search(SYSTEMIC);at=next<0?-1:at+1+next;
  }
  return !seen?null:after?'after':cand?'candidate':'named';
 }

 // ── Eligibility units ─────────────────────────────────────────────────────────
 function sentences(raw){
  return String(raw||'').replace(/\s+/g,' ').split(/(?<=[.;!?»])\s+(?=[A-ZÀ-ÝÄÖÜ«"(0-9•▪–-])|\s[•▪◦]\s|\s(?=[-–]\s[A-ZÀ-ÝÄÖÜ])/).map(s=>s.trim()).filter(s=>s.length>2);
 }
 // the age group a sentence names, to keep an adult indication apart from a child one
 const ageSig=s=>{const a=ageSpans(s);if(!a.spans.length)return '';return a.spans.every(([lo])=>lo>=18)?'adult':a.spans.every(([,hi])=>hi<=18)?'child':'mixed'};
 // the record's own age reading, for a unit that states none: only when the record names one age group
 function recordAge(raw){
  const sigs=new Set(sentences(raw).map(ageSig).filter(Boolean));
  if(sigs.has('adult')&&sigs.has('child'))return null;
  const a=ageSpans(raw);return a.spans.length?a:null;
 }
 function unitsOf(d,ctx){
  const r=d.r,p=d.px,groups=p?p[2]||[]:[],units=[];
  const asmr=asmrOf(d);
  const recCmpRaw=p?(p[1]||p[0]||''):'';
  const contextRaw=[d.en||r.summary||'',(r.brief||[])[0]||''].join(' ');
  if(groups.length){
   const OR=/;\s*(?:or|oder|ou)\s+/i;
   for(const g of groups){
    const cmpRaw=g[4]||g[3]||recCmpRaw,cmpText=N((g[3]||'')+' '+(g[4]||'')+' '+(g[3]||g[4]?'':recCmpRaw+' '+(p?p[0]:'')));
    const en=String(g[2]||'').split(OR),de=String(g[1]||'').split(OR);
    const parts=en.length>1||de.length>1?(en.length===de.length?en.map((e,i)=>[e,de[i]]):g[2]?en.map(e=>[e,'']):de.map(x=>['',x])):[[g[2]||'',g[1]||'']];
    parts.forEach(([e,x],k)=>units.push({id:(g[0]||'')+(parts.length>1?String.fromCharCode(97+k):''),kind:'subgroup',raw:e||x,text:N(x+' '+e),cmpRaw,cmpText,
     cmpRole:cmpRaw?'G-BA appropriate comparator therapy':'',page:g[5]??null,all:[e,x].filter(Boolean).join(' · ')}));
   }
   return {units,context:N([r.summary,d.en,(r.brief||[])[0]].join(' ')),contextRaw};
  }
  const own=new Set(ctx.related);
  const isMine=t=>diseaseHere(ctx,t);
  const isOther=t=>!isMine(t)&&ctx.conditions.some(c=>!own.has(c.label)&&c.c.test(t));
  const fam=ctx.family;
  const recCmpText=p&&(p[0]||p[1])?N((p[0]||'')+' '+(p[1]||'')):'';
  // the comparator a unit carries: the record's own, else the ASMR comparisons that name
  // its leaf (or no leaf), so one indication's comparison does not travel to another's
  const cmpFor=sig=>{
   if(recCmpRaw||!asmr?.named.length)return {cmpRaw:recCmpRaw,cmpText:recCmpText,cmpRole:recCmpRaw?r.agency+' comparator':'',asmr:[]};
   const mine=asmr.named.filter(a=>{if(!fam||!sig?.leaves)return true;const L=[...leavesIn(fam,N(a.q||'')).leaves.keys()];return !L.length||L.some(id=>sig.leaves.split('+').includes(id))});
   const use=mine.length?mine:[];
   return use.length?{cmpRaw:use.map(a=>'ASMR '+a.r+' vs '+a.c).join('; '),cmpText:N(use.map(a=>a.c).join(' ')),cmpRole:'HAS ASMR comparison (Transparency Committee)',asmr:use}:{cmpRaw:'',cmpText:'',cmpRole:'',asmr:[]};
  };
  for(const [lang,raw] of [['en',[d.en,...(r.brief||[]).slice(0,1)].filter(Boolean).join(' ')],['orig',r.summary||r.terms||'']]){
   if(!raw)continue;
   let cur=null,pre='';
   const add=(s,mine,sig)=>{cur={id:'',kind:lang==='en'?'indication (English)':'indication',raw:(pre?pre+' ':'')+s,text:N((pre?pre+' ':'')+s),onTopic:mine,sig,...cmpFor(sig)};units.push(cur)};
   for(const s of sentences(raw)){
    const t=N(s);
    // a new unit where the leaf or the age group changes ('psoriasis en plaques de l'adulte' /
    // 'rhumatisme psoriasique'; adults / children 6 to under 18)
    const Ls=fam?leavesIn(fam,t):null,leaves=Ls?([...Ls.leaves.keys()].sort().join('+')||(Ls.generic?'generic':'')):'';
    const sig={leaves,age:ageSig(s)};
    if(ctx.disease.length&&isMine(t)){
     const same=cur&&cur.onTopic===true&&(!sig.leaves||!cur.sig.leaves||sig.leaves===cur.sig.leaves)&&(!sig.age||!cur.sig.age||sig.age===cur.sig.age);
     if(same){cur.raw+=' '+s;cur.text+=t;if(!cur.sig.leaves&&sig.leaves){cur.sig.leaves=sig.leaves;Object.assign(cur,cmpFor(cur.sig))}cur.sig.age=cur.sig.age||sig.age}else add(s,true,sig);
    }
    else if(ctx.disease.length&&isOther(t))add(s,false,sig);
    else if(cur){cur.raw+=' '+s;cur.text+=t}
    else pre+=(pre?' ':'')+s;
   }
   if(!cur&&pre)units.push({id:'',kind:lang==='en'?'indication (English)':'indication',raw:pre,text:N(pre),onTopic:ctx.disease.length?null:true,sig:{leaves:'',age:''},...cmpFor(null)});
  }
  return {units,context:N([r.summary,d.en].join(' ')),contextRaw};
 }

 // ── The question's criteria, once per search ─────────────────────────────────────
 function prepareQuestion(q,raw,fields){
  q.ef=efRanges(raw);
  const ag=ageSpans(raw);
  q.age=ag.spans;q.ageLabel=ag.spans.length?showAge(ag.spans):'';
  q.severity=severity(N(raw))?.range||null;
  q.systemic=/\b(?:candidates? for|eligible for|suitable for|in frage|infrage|candidats? a|candidatos? a|candidati a)\b[^.]{0,30}\b(?:systemic|systemische|systemique|sistemic)/.test(N(raw));
  // the leaf the question asks about, when its condition is one of the merged families
  q.family=null;q.leaves=new Set();q.leafGeneric=false;
  for(const c of q.indication||[]){const fam=LEAF_FAMILIES[c.label];if(fam){q.family=fam;const L=leavesIn(fam,N(raw));q.leaves=new Set(L.leaves.keys());q.leafGeneric=!L.leaves.size;break}}
  q.cmpText=N([fields.c||'',...q.comparator.map(c=>c.kind==='class'?c.words.slice(0,3).join(' '):c.id)].join(' '));
  if(!fields.c&&!q.comparator.length)q.cmpText='';
  // prior treatment the question names, and treatment it says the population has not had;
  // read before its comparator ('after endocrine therapy vs chemotherapy': chemotherapy is the comparator)
  const all=N(raw),cut=all.search(/ (?:vs|versus|compared (?:with|to)|against|comparator|gegenuber|im vergleich (?:zu|mit)|contre|par rapport (?:a|au|aux)) /);
  const head=cut>0?all.slice(0,cut)+' ':all;
  q.priors=[];q.naive=[];
  for(const p of PRIORS){const s=priorStatus(head,p);if(s==='prior')q.priors.push(p.id);else if(s==='naive')q.naive.push(p.id)}
  // a broad 'DMARD' beside a specific one adds nothing
  q.priors=q.priors.filter(id=>!q.priors.some(o=>o!==id&&satisfies(o,id)));
  const m=head.match(ADDON);
  q.background=m?PRIORS.filter(p=>p.id==='OST'&&mentions(head.slice(m.index,m.index+80),p).length).map(p=>p.id):[];
  q.outcomeText=N(fields.o||'');
  return q;
 }

 // ── One record against the question ──────────────────────────────────────────────
 // Every check has a rule ID, a status and, where the text supports it, a quote.
 const S={match:'✓',mismatch:'✗',unknown:'?',differs:'≠'};
 const RULE=key=>({disease:'R1',age:'R2',severity:'R3',ef:'R4',bio:'R5',line:'R6',prior:'R7',naive:'R7',restrict:'R8',stage:'R9',systemic:'R10',background:'R11',inter:'R12',cmp:'R13'})[key.split(':')[0]]||'R0';
 // contradictions on these exclude a record, whatever its medicine (step 5)
 const MANDATORY=key=>/^(?:disease|age|severity|ef|bio|line|prior|naive|restrict|stage)\b/.test(key);
 const quoteIn=(raw,test)=>{for(const s of sentences(raw)){if(test(N(s)))return cut(s,220)}return ''};
 function judgeUnit(q,d,u,regs,ctx,rec){
  const crit=[],flags=[];
  const t=u.text;
  const C=(key,labelText,status,note,blocking=true,quote='',extra={})=>crit.push({key,rule:RULE(key),label:labelText,status,note:note||'',blocking,quote,...extra});
  // R1 indication: the leaf when the condition is a merged family, else the condition.
  // A leaf the question did not ask for is a contradiction; a generic mention is not proof
  // of the leaf asked about (unknown, never confirmed).
  if(ctx.disease.length){
   const fam=ctx.family;
   if(fam&&(q.leaves.size||q.leafGeneric)){
    let L=leavesIn(fam,t),from='',raw=u.raw;
    if(!L.leaves.size&&!L.generic){const Lc=leavesIn(fam,rec.context);if(Lc.leaves.size||Lc.generic){L=Lc;from='from the record indication';raw=rec.contextRaw}}
    const asked=q.leaves.size?leafNames(fam,q.leaves):fam.genericLabel.replace(/ \(.*\)$/,'');
    const ids=[...L.leaves.keys()];
    const q1=quoteIn(raw,x=>{const y=leavesIn(fam,x);return ids.some(id=>y.leaves.has(id))||y.generic});
    const note=x=>[x,from].filter(Boolean).join('; ');
    if(q.leaves.size){
     const ok=ids.some(id=>q.leaves.has(id)||fam.byId[id].bridge?.some(b=>q.leaves.has(b))||[...q.leaves].some(l=>fam.byId[l]?.bridge?.includes(id)));
     if(ok)C('disease',asked,'match',note(''),true,q1);
     else if(ids.length&&!L.coord)C('disease',asked,'mismatch',note('record: '+leafNames(fam,ids)),true,q1);
     else if(L.generic)C('disease',asked,'unknown',note(fam.genericLabel+(ids.length?' and '+leafNames(fam,ids):'')+' named; '+asked+' not stated'),true,q1,{leafOnly:true});
     else C('disease',asked,u.onTopic===null?'unknown':'mismatch','indication not stated',true,'',{offTopic:u.onTopic!==null});
    }else{
     const inside=ids.filter(id=>fam.covers.includes(id)),outside=ids.filter(id=>!fam.covers.includes(id));
     if(ids.length&&!inside.length&&!L.coord)C('disease',asked,'mismatch',note('record: '+leafNames(fam,outside)),true,q1);
     else if(inside.length||L.generic)C('disease',asked,'match',note(inside.length&&!L.generic?'narrower: '+leafNames(fam,inside):''),true,q1);
     else C('disease',asked,u.onTopic===null?'unknown':'mismatch','indication not stated',true,'',{offTopic:u.onTopic!==null});
    }
   }else{
    const on=u.onTopic===false?false:u.onTopic===true||diseaseHere(ctx,t)||(u.kind!=='subgroup'||!ctx.disease.some(c=>c.test(t)))&&diseaseHere(ctx,rec.context);
    C('disease',ctx.diseaseLabel,on?(ctx.broader?'differs':'match'):u.onTopic===null?'unknown':'mismatch',on?(ctx.broader?'broader disease area':''):'indication not stated',true,'',{offTopic:!on&&u.onTopic!==null});
   }
  }
  // R2 age, as intervals; a unit that states no age is unknown, never assumed
  if(q.age.length){
   let a=ageSpans(u.raw+(u.all&&u.all!==u.raw?' '+u.all:'')),from='';
   if(!a.spans.length){const c=recordAge(rec.contextRaw);if(c){a=c;from='from the record indication'}}
   const asked=q.ageLabel,rec2=a.spans.length?showAge(a.spans):'';
   const aq=a.spans.length?quoteIn(from?rec.contextRaw:u.raw+(u.all&&u.all!==u.raw?' '+u.all:''),x=>ageSpans(x).spans.length>0)||a.quote:'';
   if(!a.spans.length)C('age',asked,'unknown',a.unread?'age wording not read: “'+a.unread+'”':'age not stated');
   else if(!hOverlap(q.age,a.spans))C('age',asked,'mismatch','record: '+rec2+(from?' ('+from+')':''),true,aq);
   else if(hWithin(q.age,a.spans))C('age',asked,'match',from,true,aq);
   else C('age',asked,'differs','record: '+rec2,true,aq);
   if(a.both)flags.push('Adults and children named together: check which group the decision covers');
   if(a.unread&&a.spans.length)flags.push('Age wording to check: “'+a.unread+'”');
  }
  // R3 severity
  if(q.severity){
   const s=severity(t),asked=showSev(q.severity),sq=s?quoteIn(u.raw+(u.all&&u.all!==u.raw?' '+u.all:''),x=>!!severity(x))||s.quote:'';
   if(!s)C('severity',asked,'unknown','severity not stated');
   else if(s.range[1]<q.severity[0]||s.range[0]>q.severity[1])C('severity',asked,'mismatch','record: '+showSev(s.range),true,sq);
   else if(s.range[0]<=q.severity[0]&&s.range[1]>=q.severity[1])C('severity',asked,'match','',true,sq);
   else C('severity',asked,'differs','narrower: '+showSev(s.range),true,sq);
  }
  // R4 subtype by LVEF
  if(q.ef.length){
   const ef=efRanges(u.raw+' '+(u.all||''));
   const asked='LVEF '+showRange(q.ef);
   const qt=quoteIn(u.raw,x=>/ (?:lvef|fevg|ejection|ejektion|hfref|hfpef|hfmref)/.test(x));
   if(!ef.length)C('ef',asked,'unknown','ejection fraction not stated');
   else if(!overlaps(q.ef,ef))C('ef',asked,'mismatch','covers LVEF '+showRange(ef),true,qt);
   else if(within(q.ef,ef)||within(ef,q.ef))C('ef',asked,'match',within(ef,q.ef)&&!within(q.ef,ef)?'narrower: LVEF '+showRange(ef):'',true,qt);
   else C('ef',asked,'differs','covers LVEF '+showRange(ef),true,qt);
  }
  // R5 biomarkers
  for(const b of q.biomarker){
   if(b.test(t))C('bio:'+b.id,b.label,'match');
   else if(ctx.opposite(b,t))C('bio:'+b.id,b.label,'mismatch',ctx.opposite(b,t),true,quoteIn(u.raw,x=>!!ctx.opposite(b,x)));
   else C('bio:'+b.id,b.label,'unknown','not stated');
  }
  // R6 line of therapy
  for(const l of q.line){
   if(l.id==='2L'&&q.priors.length)continue;           // the named prior treatment says it more exactly
   const first=ctx.isFirst(t),later=ctx.isLater(t);
   if(l.id==='1L')C('line',l.label,first&&!later?'match':later&&!first?'mismatch':'unknown',later&&!first?'covers previously treated patients':'');
   else if(l.id==='2L')C('line',l.label,later?'match':first?'mismatch':'unknown',first&&!later?'covers untreated patients':'');
   else C('line',l.label,l.test(t)?'match':'unknown');
  }
  // R7 prior treatment the question names
  for(const id of q.priors){
   const p=priorById.get(id);
   const have=PRIORS.filter(x=>satisfies(id,x.id)||satisfies(x.id,id)).map(x=>[x,priorStatus(t,x)]);
   const exact=have.find(([x,s])=>s==='prior'&&satisfies(id,x.id));
   const naive=have.find(([x,s])=>s==='naive'&&(x.id===id||satisfies(id,x.id)));
   const broader=have.find(([x,s])=>s==='prior'&&satisfies(x.id,id)&&x.id!==id);
   if(exact)C('prior:'+id,'after '+p.label,'match',exact[0].id!==id?'record: after '+exact[0].label:'');
   else if(naive)C('prior:'+id,'after '+p.label,'mismatch','record: no prior '+naive[0].label);
   else if(broader)C('prior:'+id,'after '+p.label,'unknown','record: after '+broader[0].label+'; '+p.label+' not stated');
   else C('prior:'+id,'after '+p.label,'unknown','prior treatment not stated');
  }
  for(const id of q.naive){
   const p=priorById.get(id),s=priorStatus(t,p);
   C('naive:'+id,'no prior '+p.label,s==='naive'?'match':s==='prior'?'mismatch':'unknown',s==='prior'?'record: after '+p.label:'');
  }
  // R8 restrictions the unit adds: prior treatment the question does not establish
  for(const p of PRIORS){
   if(p.id==='OST'||p.id==='DMARD'&&PRIORS.some(x=>x.id!=='DMARD'&&satisfies(x.id,'DMARD')&&priorStatus(t,x)==='prior'))continue;
   if(priorStatus(t,p)!=='prior')continue;
   if(q.priors.some(id=>satisfies(id,p.id)))continue;
   if(q.naive.includes(p.id)){C('restrict:'+p.id,'no prior '+p.label,'mismatch','record requires prior '+p.label);continue}
   if(q.line.some(l=>l.id==='1L')&&['PLAT','CHEMO','IO','EGFRTKI','CDK46','ENDO'].includes(p.id)&&!/ (?:adjuvant|neoadjuvant|perioperativ\w*|perioperatoire|nach (?:einer )?(?:operation|resektion))/.test(t)){C('restrict:'+p.id,'first line','mismatch','record: after '+p.label);continue}
   C('restrict:'+p.id,'record: after '+p.label,'differs','the unit is limited to patients after '+p.label);
  }
  // R9 stage (severity has its own rule)
  const stages=q.stage.filter(s=>s.id!=='MODSEV'),stg=id=>stages.some(s=>s.id===id);
  if(stages.length){
   const met=/ (?:metasta|metastatic|metastatique)/.test(t),adv=met||/ (?:advanced|fortgeschritten|avance|unresectable|nicht resezierbar|inoperab|non resecable)/.test(t);
   const early=/ (?:early|fruh|precoce|adjuvant|neoadjuvant|operable|resectable|resezierbar)/.test(t)&&!adv;
   const asked=stages.map(s=>s.label).join(', ');
   if((stg('MET')||stg('ADV')||stg('LA')||stg('UNRES'))&&early)C('stage',asked,'mismatch','covers early disease');
   else if(stg('EARLY')&&adv&&!/ (?:early|fruh|precoce)/.test(t))C('stage',asked,'mismatch','covers advanced disease');
   else if((stg('MET')&&met)||((stg('ADV')||stg('LA')||stg('UNRES'))&&adv)||(stg('EARLY')&&/ (?:early|fruh|precoce)/.test(t)))C('stage',asked,'match');
   else C('stage',asked,'unknown','stage not stated',false);
  }
  // R10 candidates for systemic therapy
  if(q.systemic){
   const s=systemicStatus(t),qt=quoteIn(u.raw,x=>SYSTEMIC.test(x));
   if(s==='candidate')C('systemic','candidates for systemic therapy','match','',true,qt);
   else if(s==='after')C('systemic','candidates for systemic therapy','differs','narrower: after systemic therapy failed or was not tolerated',true,qt);
   else C('systemic','candidates for systemic therapy','unknown',s==='named'?'systemic therapy named; candidacy not stated':'not stated');
  }
  // R11 background therapy the unit requires ('en ajout d'un traitement standard optimisé')
  const am=t.match(ADDON);
  if(am&&mentions(t.slice(am.index,am.index+90),priorById.get('OST')).length){
   flags.push('Add-on to optimised standard therapy');
   if(q.background.includes('OST'))C('background','add-on to optimised standard therapy','match');
  }else if(q.background.includes('OST'))C('background','add-on to optimised standard therapy','unknown','not stated',false);
  // R12 intervention
  let inter=null;
  if(regs.length){
   const own=rec.assessed,partners=uniq([...rec.partners,...partnersIn(t,own)]);
   const mono=monoFor(t,own,d.r.brand);
   let best=null;
   for(const reg of regs){
    const req=reg.required,main=primaryOf(reg);
    const inA=req.filter(i=>own.includes(i.key)),missing=req.filter(i=>!own.includes(i.key)&&!partners.includes(i.key));
    const inP=req.filter(i=>!own.includes(i.key)&&partners.includes(i.key));
    let s;
    if(own.includes(main.key)&&!missing.length)s=inP.length&&mono&&!partnersIn(t,own).length?{status:'regimen',note:'this unit gives '+show(main.key)+' alone; '+inP.map(i=>i.label).join(' + ')+' not with it'}:{status:'same'};
    else if(own.includes(main.key))s={status:'regimen',note:missing.map(i=>i.label).join(' + ')+' not named as a partner'};
    else if(inA.length)s={status:'partner',note:own.map(show).join(' + ')+' assessed: a partner in the asked regimen, not '+main.label};
    else{
     const cls=uniq(req.map(i=>classOf(i.key))).filter(c=>own.some(k=>classOf(k)===c));
     s=cls.length?{status:'class',note:'same class ('+cls.join(', ')+'), '+own.map(show).join(' + ')+' assessed'}:inP.length?{status:'partner',note:inP.map(i=>i.label).join(' + ')+' only as a combination partner; '+own.map(show).join(' + ')+' assessed'}:{status:'different',note:(own.length?own.map(show).join(' + '):'another medicine')+' assessed'};
    }
    const rank={same:0,regimen:1,class:2,partner:3,different:4}[s.status];
    if(!best||rank<best.rank)best={...s,rank,regimen:reg};
   }
   inter=best;
   C('inter',best.regimen.label,best.status==='same'?'match':best.status==='regimen'?'differs':'mismatch',best.note||'');
  }else if(q.intervention?.some(c=>c.kind==='medicine')){
   // a medicine the substance index cannot resolve (a vaccine, a new name): matched on the record's names
   const meds=q.intervention.filter(c=>c.kind==='medicine'),ok=meds.some(c=>c.test(d.nm||pad(d.r.names||'')));
   inter={status:ok?'same':'different',rank:ok?0:4,regimen:{label:meds.map(c=>c.label).join(' or ')}};
   C('inter',inter.regimen.label,ok?'match':'mismatch',ok?'matched on the record name':(rec.assessed.length?rec.assessed.map(show).join(' + ')+' assessed':'another medicine'));
  }else if(q.interClass?.length){
   const own=rec.assessed,ok=q.interClass.some(c=>own.some(k=>c.test(pad(k))||classOf(k)===c.label));
   inter={status:ok?'same':'different',rank:ok?0:4,regimen:{label:q.interClass.map(c=>c.label).join(' or ')}};
   C('inter',inter.regimen.label,ok?'match':'mismatch',ok?'':own.map(show).join(' + ')+' assessed');
  }
  // R13 comparator: the agency's (G-BA appropriate comparator therapy per subgroup, the
  // HAS Transparency Committee's ASMR comparison), else the CEESP economic comparator;
  // never a trial arm. A presentation change compares with the presentation already listed.
  let cmp=null;
  if(q.cmpText){
   const has=u.cmpText&&u.cmpText.trim(),eco=econComparator(d.r),asmr=u.kind==='subgroup'?null:asmrOf(d);
   const role=u.cmpRole||'agency comparator';
   let quote='';
   if(has){
    const m=comparatorMatch(q,u.cmpText);
    cmp=m?{...m,note:role+': '+m.note}:{status:'mismatch',note:role+': '+cut(u.cmpRaw,90)};
    quote=u.asmr?.[0]?.q||'';
   }
   else if(asmr?.presentation)cmp={status:'unknown',note:'presentation change: HAS compared it with the presentation already listed, not with a treatment'};
   else if(eco){const m=comparatorMatch(q,N(eco));cmp=m?{...m,note:'CEESP economic comparator: '+m.note}:{status:'mismatch',note:'CEESP economic comparator: '+cut(eco,90)}}
   else if(asmr?.strategy)cmp={status:'unknown',note:'HAS rated it within the treatment strategy: no named comparator'};
   else cmp={status:'unknown',note:'agency comparator not recorded'};
   C('cmp','vs '+q.comparatorLabel,cmp.status,cmp.note,true,quote);
  }
  return {crit,flags,inter,cmp};
 }
 // Step 5, hard gates. A contradiction of the population (indication leaf, age, severity,
 // LVEF, biomarker, line, prior treatment, stage) excludes the unit whatever its medicine.
 // Then: indication not stated → Unresolved; the same regimen → Exact when every criterion
 // and the comparator are confirmed, else Direct; another medicine → Contextual.
 function tierOf(q,j,u){
  const c=j.crit;
  if(c.some(x=>x.key==='disease'&&x.offTopic))return 9;          // another indication altogether: not shown
  const pop=c.filter(x=>x.key!=='inter'&&x.key!=='cmp');
  if(pop.some(x=>x.status==='mismatch'&&MANDATORY(x.key)))return 4;
  if(c.some(x=>x.key==='disease'&&x.status==='unknown'&&!x.leafOnly))return 3;
  const open=pop.some(x=>x.status==='unknown'&&x.blocking!==false)||pop.some(x=>x.status==='differs');
  const cmpOk=!j.cmp||j.cmp.status==='match';   // 'differs' (a candidate equivalent) and 'unknown' keep a record from Exact
  if(j.inter){
   const st=j.inter.status;
   if(st==='same'||st==='regimen')return st==='same'&&!open&&cmpOk?0:1;
   return 2;
  }
  return !open&&cmpOk&&pop.some(x=>x.status==='match')?0:2;
 }
 const better=(a,b)=>{for(let i=0;i<a.length;i++)if(a[i]!==b[i])return a[i]<b[i];return false};
 function assess(q,d,ctx){
  const r=d.r;
  if(!('family' in ctx))ctx.family=q.family||null;
  const own=assessed(r);
  const rec={assessed:own,partners:[],context:'',contextRaw:''};
  const {units,context,contextRaw}=unitsOf(d,ctx);
  rec.context=context;rec.contextRaw=contextRaw||'';
  rec.partners=partnersIn(context,own);
  const regs=q.regimens||[];
  const list=units.length?units:[{id:'',kind:'record',raw:r.summary||r.brand||'',text:N([r.summary,d.en,r.topic].join(' ')),onTopic:null,cmpRaw:d.comparator||'',cmpText:d.cmp||''}];
  const judged=list.filter(u=>!(u.onTopic===false&&list.some(x=>x.onTopic!==false))).map(u=>{const j=judgeUnit(q,d,u,regs,ctx,rec);return {u,j,tier:tierOf(q,j,u)}});
  // The English translation and the original are one indication text: a contradiction read
  // in every unit of one language is not undone by a unit of the other that merely does
  // not say (a wording the rules miss), only by one that confirms the criterion.
  const langOf=u=>u.kind==='indication (English)'?'en':u.kind==='indication'?'orig':'';
  const byLang=[judged.filter(x=>langOf(x.u)==='en'),judged.filter(x=>langOf(x.u)==='orig')];
  if(byLang[0].length&&byLang[1].length)for(const [A,B] of [[byLang[0],byLang[1]],[byLang[1],byLang[0]]]){
   if(!A.every(x=>x.tier===4)||!B.some(x=>x.tier<4))continue;
   const keys=uniq(A[0].j.crit.filter(c=>c.status==='mismatch'&&MANDATORY(c.key)).map(c=>c.key)).filter(k=>A.every(x=>x.j.crit.some(c=>c.key===k&&c.status==='mismatch')));
   for(const x of B){
    if(x.tier===4||x.tier===9)continue;
    const gaps=keys.filter(k=>x.j.crit.find(c=>c.key===k)?.status==='unknown');
    if(!gaps.length)continue;
    for(const k of gaps){const from=A[0].j.crit.find(c=>c.key===k),c=x.j.crit.find(c=>c.key===k);Object.assign(c,{status:'mismatch',note:from.note+(langOf(A[0].u)==='en'?' (read in the English text)':' (read in the original text)'),quote:from.quote,leafOnly:false})}
    x.tier=tierOf(q,x.j,x.u);
   }
  }
  let best=null;
  for(const x of judged){
   const n=st=>x.j.crit.filter(c=>c.status===st).length;
   const score=[x.tier,n('mismatch'),n('unknown'),n('differs'),-n('match')];
   if(!best||better(score,best.score))best={...x,score};
  }
  // restrictions anywhere in the record's own text (a HAS opinion's 'uniquement', a
  // reassessment's 'dont au moins un anti-TNF') travel with the record
  const restrict=restrictions(r,d,ctx);
  const asmr=asmrOf(d);
  const flags=uniq([...(best?.j.flags||[]),...restrict.flags]);
  if(asmr?.presentation&&!flags.some(f=>f.startsWith('Presentation change')))flags.push('Presentation change (new presentation or strength)');
  if(best?.u?.kind==='subgroup'&&d.px?.[2]?.length>1&&best.tier<4){
   const other=judged.filter(x=>x.u!==best.u&&x.tier===4);
   if(other.length)flags.push('Other subgroups excluded: '+other.map(x=>x.u.id||'?').join(', '));
  }
  return {...best,restrictions:restrict.lines,flags:uniq(flags),assessed:own,partners:rec.partners,units:list.length,asmr};
 }
 // 'Avis favorable au remboursement uniquement …', 'only in patients …', 'nur für …',
 // and 'défavorable dans les autres situations'.
 function restrictions(r,d,ctx){
  const lines=[],flags=[];
  for(const raw of [d.en,r.summary]){
   for(const s of sentences(raw)){
    const t=N(s);
    if(/ (?:uniquement|seulement|exclusivement|only|solely|restricted to|limited to|nur |ausschliesslich|lediglich)/.test(t)&&(ctx.disease.length===0||ctx.disease.some(c=>c.test(t))||/ (?:patient|patienten|patients|population|indication|traitement|treatment)/.test(t)))lines.push(cut(s,240));
    if(/ (?:defavorable|unfavourable|unfavorable|nicht empfohlen|negative opinion) /.test(t)&&/ (?:autres|other|andere|remaining|rest of)/.test(t))flags.push('Unfavourable outside the restricted population');
    if(/ (?:traitement de recours|en recours|second line treatment|en deuxieme intention|second intention)/.test(t))flags.push('Second-line (recours) restriction');
    if(/ (?:dont au moins un|including at least one|at least one) /.test(t)){
     for(const p of PRIORS)if(priorStatus(t,p)==='prior'&&p.id!=='DMARD')flags.push('Restricted to patients after '+p.label);
    }
    const am=t.match(ADDON);
    if(am&&mentions(t.slice(am.index,am.index+90),priorById.get('OST')).length)flags.push('Add-on to optimised standard therapy');
    if(/ (?:malgre|despite|trotz) /.test(t)&&/ (?:symptomati|symptom)/.test(t))flags.push('Symptomatic despite optimised treatment');
    if(/ (?:nouvelles? presentations?|complements? de gamme|new presentations?|neue darreichungsform\w*|neue packungsgro\w*|nouveau dosage|new strength)/.test(t))flags.push('Presentation change (new presentation or strength)');
    if(systemicStatus(t)==='after')flags.push('Restricted to patients after systemic therapy');
   }
  }
  return {lines:uniq(lines).slice(0,3),flags:uniq(flags)};
 }

 // ── Reasons, one line and in full ───────────────────────────────────────────────
 const POP_LABEL={inter:'intervention',cmp:'comparator',disease:'indication',age:'age',severity:'severity',ef:'LVEF',bio:'biomarker',line:'line',prior:'prior treatment',naive:'no prior treatment',restrict:'restriction',stage:'stage',systemic:'systemic therapy',background:'background therapy'};
 const popKind=k=>POP_LABEL[k.split(':')[0]]||k;
 function why(q,a,meaning){
  if(!a)return '';
  if(meaning)return 'Close in meaning to the question; the wording differs, so check the indication';
  const c=a.j.crit;
  const got=c.filter(x=>x.status==='match').map(x=>x.label+(x.note?' ('+x.note+')':''));
  const head=x=>{const k=popKind(x.key);return x.label.toLowerCase().startsWith(k.toLowerCase())||k==='biomarker'&&x.label.length<40?x.label:k+' '+x.label};
  const contra=c.filter(x=>x.status==='mismatch'&&MANDATORY(x.key)).map(x=>head(x)+': '+(x.note||'contradicted'));
  const bad=c.filter(x=>x.status==='mismatch'&&!MANDATORY(x.key)||x.status==='differs').map(x=>x.label+': '+(x.note||'differs'));
  const unk=c.filter(x=>x.status==='unknown'&&x.blocking!==false).map(x=>x.label+(x.leafOnly?' (only '+x.note.split(' named')[0]+' named)':''));
  const parts=[];
  if(contra.length)parts.push('Excluded: '+contra.join('; '));
  if(got.length)parts.push('Matches '+got.join(' + '));
  if(bad.length)parts.push(bad.join('; '));
  if(unk.length)parts.push('Not stated: '+unk.join(', '));
  return parts.join('. ')||'Matches words of the question';
 }
 function criteriaLine(a){
  if(!a)return '';
  return a.j.crit.map(x=>x.rule+' '+S[x.status]+' '+x.label+(x.note?' ('+x.note+')':'')).join('; ');
 }
 // Every rule, its status, its note and the source words it rests on (step 6).
 function ruleTrail(a){
  if(!a)return '';
  const page=a.u?.page!=null?' (p. '+a.u.page+')':'';
  return a.j.crit.map(x=>x.rule+' '+popKind(x.key)+' '+S[x.status]+' '+x.label+(x.note?' — '+x.note:'')+(x.quote?' — “'+cut(x.quote,180)+'”'+page:'')).join('\n');
 }
 // The population as one status, kept apart from the medicine and the comparator.
 function populationStatus(a){
  if(!a)return '';
  const pop=a.j.crit.filter(x=>x.key!=='inter'&&x.key!=='cmp');
  if(!pop.length)return 'No population criteria in the question';
  const of=xs=>uniq(xs.map(x=>popKind(x.key))).join(', ');
  const contra=pop.filter(x=>x.status==='mismatch'&&MANDATORY(x.key)),diff=pop.filter(x=>x.status==='differs'),unk=pop.filter(x=>x.status==='unknown'&&x.blocking!==false);
  if(contra.length)return 'Contradicted: '+of(contra);
  if(diff.length)return 'Narrower or different: '+of(diff)+(unk.length?'; not stated: '+of(unk):'');
  if(unk.length)return 'Not fully stated: '+of(unk);
  return 'Confirmed';
 }
 function unitLabel(a,r){
  if(!a?.u)return '';
  const u=a.u;
  return (u.kind==='subgroup'?'Subgroup'+(u.id?' '+u.id:'')+(u.page!=null?' (resolution p. '+u.page+')':'')+': ':u.kind==='record'?'Record: ':'Indication: ')+cut(u.raw,260);
 }

 // ── Evidence joins: endpoints, trial comparators, sources ──────────────────────────
 // The clinical supplement's endpoint tables (data/evidence<n>.bin, found through
 // data/signals.bin) give each endpoint, its study and control arm, its result and page.
 let signalIndex=null;
 const parts=new Map();
 const loadSignals=()=>signalIndex||(signalIndex=unpack('signals').catch(()=>({})));
 const loadPart=n=>{if(!parts.has(n))parts.set(n,unpack('evidence'+n).catch(()=>({})));return parts.get(n)};
 const evidenceCache=new Map();
 const ARM=/(?:\+|placebo|\bvs\b|versus|standard|control|comparator|best supportive|therapy|therapie|chemotherap)/i;
 const NOT_ARM=/\[|%|ratio|\bci\b|p.value|median|patients with|events?\b|difference|\bhr\b|\brr\b|\bor\b|\bn\b$|mean|change/i;
 function readTable(t){
  const out=[];
  const header=(t.header||[]).map(x=>String(x||''));
  const arms=uniq(header.slice(1).map(h=>h.replace(/\s+N$/,'').trim()).filter(h=>h.length>3&&ARM.test(h)&&!NOT_ARM.test(h)));
  for(const row of t.rows||[]){
   const name=String(row[0]||'').trim();
   if(!name||/^(?:subgroups?|effect modification|interaction|specific adverse|endpoint|$)/i.test(name)||row.slice(1).every(x=>!String(x||'').trim()))continue;
   out.push({name,result:String(row[row.length-1]||'').trim(),page:t.page??null,study:'',comparator:arms.slice(1).join(' / '),arms});
  }
  return {rows:out,arms};
 }
 async function evidence(r){
  if(evidenceCache.has(r.id))return evidenceCache.get(r.id);
  const job=(async()=>{
   if(r.international)return {status:'not indexed',endpoints:[],trial:[],note:'Endpoints are not indexed for this source'};
   const idx=await loadSignals(),s=idx[r.id];
   if(!s||s.part==null)return {status:'not indexed',endpoints:[],trial:[],note:'No endpoint tables indexed for this record'};
   const rows=(await loadPart(s.part))[r.id]||[];
   const endpoints=[],trial=[];
   for(const x of rows){
    if(x.header||x.rows){const t=readTable(x);endpoints.push(...t.rows);if(t.arms.length>1)trial.push({comparator:t.arms.slice(1).join(' / '),study:'',page:x.page??null})}
    else if(x.endpoint||x.endpoint_en){
     endpoints.push({name:x.endpoint_en||x.endpoint,original:x.endpoint||'',category:x.category||'',primary:!!x.primary,study:x.study||'',comparator:x.comparator||'',result:x.result||'',page:x.page??null,section:x.section||''});
     if(x.comparator)trial.push({comparator:x.comparator,study:x.study||'',page:x.page??null});
    }
   }
   const seen=new Set(),trials=trial.filter(t=>{const k=norm(t.comparator)+'|'+norm(t.study);if(seen.has(k))return false;seen.add(k);return true});
   return {status:endpoints.length?'indexed':'not indexed',endpoints,trial:trials,note:endpoints.length?'':'No endpoint rows indexed for this record'};
  })().catch(e=>({status:'not indexed',endpoints:[],trial:[],note:'Endpoint tables could not be read ('+e.message+')'}));
  evidenceCache.set(r.id,job);
  return job;
 }
 // Outcome wording in the three languages; anything else is matched word by word.
 const OUTCOME_SYNONYMS=[
  ['overall survival',['overall survival','os','mortality','all cause mortality','death from any cause','gesamtuberleben','gesamtmortalitat','mortalitat','survie globale','mortalite','deces']],
  ['progression-free survival',['progression free survival','pfs','progressionsfreies uberleben','survie sans progression','ssp']],
  ['cardiovascular death or heart failure events',['cardiovascular death','cv death','hospitalisation for heart failure','hospitalization for heart failure','heart failure hospitali','worsening heart failure','kardiovaskular','hospitalisierung','herzinsuffizienz','deces cardiovasculaire','insuffisance cardiaque','aggravation de l insuffisance cardiaque']],
  ['ACR response',['acr20','acr 20','acr50','acr 50','acr70','acr 70','acr response','american college of rheumatology']],
  ['DAS28 / remission',['das28','das 28','remission','cdai','sdai','low disease activity']],
  ['quality of life',['quality of life','qol','hrqol','lebensqualitat','qualite de vie','sf 36','eq 5d','kccq','haq']],
  ['adverse events',['adverse event','adverse events','safety','tolerability','nebenwirkung','unerwunschte ereignis','evenements indesirables','effets indesirables','tolerance']],
  ['HbA1c',['hba1c','glycated haemoglobin','glycated hemoglobin','hamoglobin a1c']]
 ];
 function outcomeTerms(o){
  const t=N(o);if(!t.trim())return [];
  const hit=OUTCOME_SYNONYMS.filter(([,ws])=>ws.some(w=>w.length<=4?t.includes(' '+w+' '):t.includes(' '+norm(w))));
  return hit.length?uniq(hit.flatMap(([,ws])=>ws.map(norm))):t.trim().split(' ').filter(w=>w.length>=4);
 }
 function outcomeStatus(ev,o){
  if(!String(o||'').trim())return null;
  if(ev.status!=='indexed')return {status:'not indexed',matches:[],note:ev.note||'No endpoint tables indexed'};
  const terms=outcomeTerms(o);
  const matches=ev.endpoints.filter(x=>{const t=N(x.name+' '+(x.original||''));return terms.some(w=>w.length<=4?t.includes(' '+w+' '):t.includes(' '+w))});
  return matches.length?{status:'available',matches}:{status:'not found',matches:[],note:ev.endpoints.length+' endpoint rows indexed, none on '+cut(o,40)};
 }
 // Step 6's endpoint labels: Matched, Indexed with no match, Not indexed.
 const endpointStatus=(ev,o)=>!ev?'':ev.status!=='indexed'?'Not indexed':!o?'Indexed ('+ev.endpoints.length+' rows)':o.status==='available'?'Matched':'Indexed, no match';
 const endpointLine=x=>[x.primary?'Primary: ':'',x.name,x.study?' ('+x.study+')':'',x.result?': '+cut(x.result,80):'',x.page!=null?' · p. '+x.page:''].join('');

 // ── Agency comparator, with a reason when it is missing ────────────────────────────
 // Agency: the G-BA appropriate comparator therapy of the subgroup, or the comparison the
 // HAS Transparency Committee rated the ASMR against. Other 'par rapport à' passages of
 // the HAS reasoning (often trial results) are candidates to verify, never the comparator.
 function agencyComparator(a,d){
  const r=d.r,u=a?.u,asmr=asmrOf(d);
  const text=(u&&u.cmpRaw)||d.comparator||'';
  const eco=econComparator(r);
  const economic=eco?{text:cut(eco,300),role:'CEESP economic evaluation comparator'}:{text:'',role:''};
  const candidates=(asmr?.cand||[]).map(c=>cut(c,160));
  if(text){
   const role=u?.cmpRole==='HAS ASMR comparison (Transparency Committee)'?'Agency: HAS Transparency Committee, ASMR comparison':r.agency==='G-BA'?'Agency: G-BA appropriate comparator therapy'+(u?.kind==='subgroup'&&u.id?' (subgroup '+u.id+')':''):'Agency: '+r.agency+' comparator';
   return {text:cut(text,400),role,reason:'',economic,quote:u?.asmr?.[0]?.q||'',page:u?.page??null,candidates,coverage:'agency'};
  }
  let reason;
  if(r.international)reason='Comparators are not indexed for this source';
  else if(r.agency==='G-BA')reason='No appropriate comparator therapy in the index for this resolution';
  else if(asmr?.presentation)reason='compared with the presentation already listed (a presentation change)';
  else if(asmr?.strategy)reason='HAS rated the ASMR within the treatment strategy, with no named comparator';
  else if(asmr?.named.length)reason='The HAS ASMR comparison names another indication than this unit';
  else if(/renewal|renouvellement|re inscription|reinscription/i.test(r.procedure||''))reason='HAS renewal opinion: no comparator section';
  else if(!String(r.summary||'').trim()||String(r.summary||'').length<40)reason='HAS opinion without indexed indication text';
  else reason='HAS comparator not stated in the indexed ASMR text';
  if(eco)reason+='; the CEESP economic evaluation names one';
  return {text:'',role:'',reason,economic,quote:asmr?.all?.[0]?.q||'',page:null,candidates,coverage:eco?'economic':candidates.length?'candidates':'none'};
 }

 return {TIERS,VERSION,LEAVES_VERSION,LEAF_FAMILIES,econComparator,N,prenorm,regimens,assessed,partnersIn,efRanges,ages,ageSpans,showAge,severity,systemicStatus,leavesIn,asmrOf,prepareQuestion,assess,why,criteriaLine,ruleTrail,populationStatus,unitLabel,evidence,outcomeStatus,endpointStatus,endpointLine,agencyComparator,drugs,drugsIn,classOf,PRIORS,cut,MANDATORY};
})();
