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
// Exact: every criterion the question names is confirmed. Direct: the same medicine,
// with a criterion unknown or different. Contextual: another medicine for the same
// population. Excluded: the unit contradicts the question. Unresolved: too little text
// to tell. Review flags (restrictions, missing comparators) sit beside the tier.
const screening=(()=>{
 const TIERS=['Exact match','Direct candidate','Contextual','Unresolved','Excluded'];
 const VERSION='screening-2026-12-26';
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

 // ── The question's disease, said as the indication ───────────────────────────────
 // 'ohne symptomatische chronische Herzinsuffizienz', 'heart failure as a comorbidity' and
 // 'risk factors such as heart failure' name the disease without making it the indication.
 const NEG_NEAR=/\b(?:ohne|without|sans|keine?r?n?|kein|absence of|free of|no)(?: \S+){0,3} $/;
 const SIDE_NEAR=/\b(?:risk factors?|risikofaktor\w*|facteurs? de risque|comorbidit\w*|komorbidit\w*|begleiterkrank\w*|such as|wie z b|notamment)\b/;
 const SIDE_AFTER=/^ (?:\S+ ){0,3}(?:als komorbiditat|as (?:a )?comorbidity|comme comorbidite)/;
 function diseaseHere(ctx,t){
  for(const c of ctx.disease){
   if(!c.test(t))continue;
   const ws=c.words.filter(w=>!w.startsWith('re:')).map(w=>w.replace(/^\*/,''));
   let any=false;
   for(const w of ws){
    let at=t.indexOf(' '+w);
    while(at>=0){
     any=true;
     const before=t.slice(Math.max(0,at-70),at+1),after=t.slice(at+1+w.length,at+70);
     if(!NEG_NEAR.test(t.slice(Math.max(0,at-40),at+1))&&!SIDE_NEAR.test(before)&&!SIDE_AFTER.test(after))return true;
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

 // ── Eligibility units ─────────────────────────────────────────────────────────
 function sentences(raw){
  return String(raw||'').replace(/\s+/g,' ').split(/(?<=[.;!?»])\s+(?=[A-ZÀ-ÝÄÖÜ«"(0-9•▪–-])|\s[•▪◦]\s|\s(?=[-–]\s[A-ZÀ-ÝÄÖÜ])/).map(s=>s.trim()).filter(s=>s.length>2);
 }
 function unitsOf(d,ctx){
  const r=d.r,p=d.px,groups=p?p[2]||[]:[],units=[];
  const recCmpRaw=p?(p[1]||p[0]||''):'';
  if(groups.length){
   const OR=/;\s*(?:or|oder|ou)\s+/i;
   for(const g of groups){
    const cmpRaw=g[4]||g[3]||recCmpRaw,cmpText=N((g[3]||'')+' '+(g[4]||'')+' '+(g[3]||g[4]?'':recCmpRaw+' '+(p?p[0]:'')));
    const en=String(g[2]||'').split(OR),de=String(g[1]||'').split(OR);
    const parts=en.length>1||de.length>1?(en.length===de.length?en.map((e,i)=>[e,de[i]]):g[2]?en.map(e=>[e,'']):de.map(x=>['',x])):[[g[2]||'',g[1]||'']];
    parts.forEach(([e,x],k)=>units.push({id:(g[0]||'')+(parts.length>1?String.fromCharCode(97+k):''),kind:'subgroup',raw:e||x,text:N(x+' '+e),cmpRaw,cmpText,all:[e,x].filter(Boolean).join(' · ')}));
   }
   return {units,context:N([r.summary,d.en,(r.brief||[])[0]].join(' '))};
  }
  const own=new Set(ctx.related);
  const isMine=t=>diseaseHere(ctx,t);
  const isOther=t=>!isMine(t)&&ctx.conditions.some(c=>!own.has(c.label)&&c.c.test(t));
  const cmpText=p?N((p[0]||'')+' '+(p[1]||'')):'';
  for(const [lang,raw] of [['en',[d.en,...(r.brief||[]).slice(0,1)].filter(Boolean).join(' ')],['orig',r.summary||r.terms||'']]){
   if(!raw)continue;
   let cur=null,pre='';
   const add=(s,mine)=>{cur={id:'',kind:lang==='en'?'indication (English)':'indication',raw:(pre?pre+' ':'')+s,text:N((pre?pre+' ':'')+s),onTopic:mine,cmpRaw:recCmpRaw,cmpText};units.push(cur)};
   for(const s of sentences(raw)){
    const t=N(s);
    if(ctx.disease.length&&isMine(t)){if(cur&&cur.onTopic===true){cur.raw+=' '+s;cur.text+=t}else add(s,true)}
    else if(ctx.disease.length&&isOther(t))add(s,false);
    else if(cur){cur.raw+=' '+s;cur.text+=t}
    else pre+=(pre?' ':'')+s;
   }
   if(!cur&&pre)units.push({id:'',kind:lang==='en'?'indication (English)':'indication',raw:pre,text:N(pre),onTopic:ctx.disease.length?null:true,cmpRaw:recCmpRaw,cmpText});
  }
  return {units,context:N([r.summary,d.en].join(' '))};
 }

 // ── The question's criteria, once per search ─────────────────────────────────────
 function prepareQuestion(q,raw,fields){
  const text=[raw,fields.i?'intervention '+fields.i:'',fields.c?'versus '+fields.c:''].join(' ');
  q.ef=efRanges(raw);
  q.age=ages(raw);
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
 const S={match:'✓',mismatch:'✗',unknown:'?',differs:'≠',assumed:'·'};
 function judgeUnit(q,d,u,regs,ctx,rec){
  const crit=[],flags=[];
  const t=u.text;
  const C=(key,labelText,status,note,blocking=true)=>crit.push({key,label:labelText,status,note:note||'',blocking});
  // disease
  if(ctx.disease.length){
   const on=u.onTopic===false?false:u.onTopic===true||diseaseHere(ctx,t)||(u.kind!=='subgroup'||!ctx.disease.some(c=>c.test(t)))&&diseaseHere(ctx,rec.context);
   C('disease',ctx.diseaseLabel,on?(ctx.broader?'differs':'match'):u.onTopic===null?'unknown':'mismatch',on?(ctx.broader?'broader disease area':''):'indication not stated');
  }
  // subtype by LVEF
  if(q.ef.length){
   const ef=efRanges(u.raw+' '+(u.all||''));
   const asked=showRange(q.ef);
   if(!ef.length)C('ef','LVEF '+asked,'unknown','ejection fraction not stated');
   else if(!overlaps(q.ef,ef))C('ef','LVEF '+asked,'mismatch','covers LVEF '+showRange(ef));
   else if(within(q.ef,ef)||within(ef,q.ef))C('ef','LVEF '+asked,'match',within(ef,q.ef)&&!within(q.ef,ef)?'narrower: LVEF '+showRange(ef):'');
   else C('ef','LVEF '+asked,'differs','covers LVEF '+showRange(ef));
  }
  // biomarkers
  for(const b of q.biomarker){
   if(b.test(t))C('bio:'+b.id,b.label,'match');
   else if(ctx.opposite(b,t))C('bio:'+b.id,b.label,'mismatch',ctx.opposite(b,t));
   else C('bio:'+b.id,b.label,'unknown','not stated');
  }
  // line of therapy
  for(const l of q.line){
   if(l.id==='2L'&&q.priors.length)continue;           // the named prior treatment says it more exactly
   const first=ctx.isFirst(t),later=ctx.isLater(t);
   if(l.id==='1L')C('line',l.label,first&&!later?'match':later&&!first?'mismatch':'unknown',later&&!first?'covers previously treated patients':'');
   else if(l.id==='2L')C('line',l.label,later?'match':first?'mismatch':'unknown',first&&!later?'covers untreated patients':'');
   else C('line',l.label,l.test(t)?'match':'unknown');
  }
  // prior treatment the question names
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
  // restrictions the unit adds: prior treatment the question does not establish
  for(const p of PRIORS){
   if(p.id==='OST'||p.id==='DMARD'&&PRIORS.some(x=>x.id!=='DMARD'&&satisfies(x.id,'DMARD')&&priorStatus(t,x)==='prior'))continue;
   if(priorStatus(t,p)!=='prior')continue;
   if(q.priors.some(id=>satisfies(id,p.id)))continue;
   if(q.naive.includes(p.id)){C('restrict:'+p.id,'no prior '+p.label,'mismatch','record requires prior '+p.label);continue}
   C('restrict:'+p.id,'record: after '+p.label,'differs','the unit is limited to patients after '+p.label);
  }
  // stage
  const stg=id=>q.stage.some(s=>s.id===id);
  if(q.stage.length){
   const met=/ (?:metasta|metastatic|metastatique)/.test(t),adv=met||/ (?:advanced|fortgeschritten|avance|unresectable|nicht resezierbar|inoperab|non resecable)/.test(t);
   const early=/ (?:early|fruh|precoce|adjuvant|neoadjuvant|operable|resectable|resezierbar)/.test(t)&&!adv;
   const asked=q.stage.map(s=>s.label).join(', ');
   if((stg('MET')||stg('ADV')||stg('LA')||stg('UNRES'))&&early)C('stage',asked,'mismatch','covers early disease');
   else if(stg('EARLY')&&adv&&!/ (?:early|fruh|precoce)/.test(t))C('stage',asked,'mismatch','covers advanced disease');
   else if((stg('MET')&&met)||((stg('ADV')||stg('LA')||stg('UNRES'))&&adv)||(stg('EARLY')&&/ (?:early|fruh|precoce)/.test(t))||(stg('MODSEV')&&q.stage.find(s=>s.id==='MODSEV').test(t)))C('stage',asked,'match');
   else C('stage',asked,'unknown','stage not stated',false);
  }
  // population and age
  for(const pop of q.population){
   const adult=/ (?:adult|erwachsen)/.test(t),child=/ (?:child|paediatric|pediatric|kinder|kind |padiatr|enfant|pediatrique|infant|saugling|nourrisson)/.test(t),adol=/ (?:adolescent|jugendlich)/.test(t);
   if(pop.id==='ADULT')C('pop',pop.label,adult?'match':(child||adol)?'mismatch':'assumed',adult?'':(child||adol)?'covers children or adolescents only':'age not stated',false);
   else if(pop.id==='CHILD')C('pop',pop.label,child?'match':adult&&!child?'mismatch':'unknown',adult&&!child?'covers adults':'');
   else if(pop.id==='ADOL')C('pop',pop.label,adol||child?'match':adult?'mismatch':'unknown');
   else C('pop',pop.label,pop.test(t)?'match':'assumed','',false);
  }
  if(q.age.length){
   const a=ages(u.raw);
   if(a.length)C('age','age '+q.age.map(([x,y])=>y>=120?'≥ '+x:x+'–'+y).join(' or '),overlaps(q.age,a)?'match':'mismatch',overlaps(q.age,a)?'':'record: age '+a.map(([x,y])=>y>=120?'≥ '+x:'< '+(y+1)).join(' or '));
  }
  // background therapy the unit requires ('en ajout d'un traitement standard optimisé')
  const am=t.match(ADDON);
  if(am&&mentions(t.slice(am.index,am.index+90),priorById.get('OST')).length){
   flags.push('Add-on to optimised standard therapy');
   if(q.background.includes('OST'))C('background','add-on to optimised standard therapy','match');
  }else if(q.background.includes('OST'))C('background','add-on to optimised standard therapy','unknown','not stated',false);
  // intervention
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
  // comparator: the agency's, kept apart from the trial's
  let cmp=null;
  if(q.cmpText){
   const has=u.cmpText&&u.cmpText.trim(),eco=econComparator(d.r);
   if(has)cmp=comparatorMatch(q,u.cmpText)||{status:'mismatch',note:'agency comparator: '+cut(u.cmpRaw,90)};
   else if(eco){const m=comparatorMatch(q,N(eco));cmp=m?{...m,note:'CEESP economic comparator: '+m.note}:{status:'mismatch',note:'CEESP economic comparator: '+cut(eco,90)}}
   else cmp={status:'unknown',note:'agency comparator not recorded'};
   C('cmp','vs '+q.comparatorLabel,cmp.status,cmp.note);
  }
  return {crit,flags,inter,cmp};
 }
 function tierOf(q,j,u){
  const c=j.crit,by=s=>c.filter(x=>x.status===s);
  const core=c.filter(x=>x.key!=='inter'&&x.key!=='cmp');
  const contradict=core.some(x=>x.status==='mismatch'&&x.blocking!==false&&x.key!=='disease');
  const offTopic=c.some(x=>x.key==='disease'&&x.status==='mismatch');
  const blockingUnknown=c.some(x=>x.status==='unknown'&&x.blocking!==false);
  const differs=c.some(x=>x.status==='differs');
  const diseaseUnknown=c.some(x=>x.key==='disease'&&x.status==='unknown');
  const asked=!!j.inter;
  const same=asked&&j.inter.status==='same',sameDrug=asked&&(j.inter.status==='same'||j.inter.status==='regimen');
  if(offTopic)return 9;                                // another indication: not this question's precedent
  if(diseaseUnknown&&!core.some(x=>x.status==='match'&&x.key!=='disease'))return 3;   // too little text to tell
  const cmpOk=!j.cmp||j.cmp.status==='match';   // 'differs' (a candidate equivalent) and 'unknown' keep a record from Exact
  if(asked){
   if(sameDrug)return same&&!contradict&&!blockingUnknown&&!differs&&cmpOk&&!diseaseUnknown?0:1;
   return contradict?4:2;
  }
  if(!contradict&&!blockingUnknown&&!differs&&cmpOk&&!diseaseUnknown&&by('match').length>=1)return 0;
  return contradict?4:2;
 }
 const better=(a,b)=>{for(let i=0;i<a.length;i++)if(a[i]!==b[i])return a[i]<b[i];return false};
 function assess(q,d,ctx){
  const r=d.r;
  const own=assessed(r);
  const rec={assessed:own,partners:[],context:''};
  const {units,context}=unitsOf(d,ctx);
  rec.context=context;
  rec.partners=partnersIn(context,own);
  const regs=q.regimens||[];
  let best=null;
  const list=units.length?units:[{id:'',kind:'record',raw:r.summary||r.brand||'',text:N([r.summary,d.en,r.topic].join(' ')),onTopic:null,cmpRaw:d.comparator||'',cmpText:d.cmp||''}];
  for(const u of list){
   if(u.onTopic===false&&list.some(x=>x.onTopic!==false))continue;
   const j=judgeUnit(q,d,u,regs,ctx,rec);
   const tier=tierOf(q,j,u);
   const score=[tier,j.crit.filter(x=>x.status==='mismatch').length,j.crit.filter(x=>x.status==='differs').length,-j.crit.filter(x=>x.status==='match').length,j.crit.filter(x=>x.status==='unknown').length];
   if(!best||better(score,best.score))best={u,j,tier,score};
  }
  // restrictions anywhere in the record's own text (a HAS opinion's 'uniquement', a
  // reassessment's 'dont au moins un anti-TNF') travel with the record
  const restrict=restrictions(r,d,ctx);
  const flags=uniq([...(best?.j.flags||[]),...restrict.flags]);
  return {...best,restrictions:restrict.lines,flags,assessed:own,partners:rec.partners,units:list.length};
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
   }
  }
  return {lines:uniq(lines).slice(0,3),flags:uniq(flags)};
 }

 // ── Reasons, one line and in full ───────────────────────────────────────────────
 function why(q,a,meaning){
  if(!a)return '';
  if(meaning)return 'Close in meaning to the question; the wording differs, so check the indication';
  const c=a.j.crit;
  const got=c.filter(x=>x.status==='match').map(x=>x.label+(x.note?' ('+x.note+')':''));
  const bad=c.filter(x=>x.status==='mismatch'||x.status==='differs').map(x=>x.label+': '+(x.note||'differs'));
  const unk=c.filter(x=>x.status==='unknown'&&x.blocking!==false).map(x=>x.label+': '+(x.note||'not stated'));
  const parts=[];
  if(got.length)parts.push('Matches '+got.join(' + '));
  if(bad.length)parts.push(bad.join('; '));
  if(unk.length)parts.push('Not stated: '+unk.map(x=>x.split(':')[0]).join(', '));
  return parts.join('. ')||'Matches words of the question';
 }
 function criteriaLine(a){
  if(!a)return '';
  return a.j.crit.map(x=>S[x.status]+' '+x.label+(x.note?' ('+x.note+')':'')).join('; ');
 }
 function unitLabel(a,r){
  if(!a?.u)return '';
  const u=a.u;
  return (u.kind==='subgroup'?'Subgroup'+(u.id?' '+u.id:'')+': ':u.kind==='record'?'Record: ':'Indication: ')+cut(u.raw,260);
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
 const endpointLine=x=>[x.primary?'Primary: ':'',x.name,x.study?' ('+x.study+')':'',x.result?': '+cut(x.result,80):'',x.page!=null?' · p. '+x.page:''].join('');

 // ── Agency comparator, with a reason when it is missing ────────────────────────────
 function agencyComparator(a,d){
  const r=d.r,u=a?.u;
  const text=(u&&u.cmpRaw)||d.comparator||'';
  const eco=econComparator(r);
  const economic=eco?{text:cut(eco,300),role:'CEESP economic evaluation comparator'}:{text:'',role:''};
  if(text)return {text:cut(text,400),role:r.agency==='G-BA'?'Agency: G-BA appropriate comparator therapy'+(u?.kind==='subgroup'&&u.id?' (subgroup '+u.id+')':''):'Agency: '+r.agency+' comparator',reason:'',economic};
  let reason;
  if(r.international)reason='Comparators are not indexed for this source';
  else if(r.agency==='G-BA')reason='No appropriate comparator therapy in the index for this resolution';
  else if(/renewal|renouvellement|re inscription|reinscription/i.test(r.procedure||''))reason='HAS renewal opinion: no comparator section';
  else if(!String(r.summary||'').trim()||String(r.summary||'').length<40)reason='HAS opinion without indexed indication text';
  else reason='HAS clinically relevant comparators not extracted for this opinion';
  if(eco)reason+='; the CEESP economic evaluation names one';
  return {text:'',role:'',reason,economic};
 }

 return {TIERS,VERSION,econComparator,N,prenorm,regimens,assessed,partnersIn,efRanges,ages,prepareQuestion,assess,why,criteriaLine,unitLabel,evidence,outcomeStatus,endpointLine,agencyComparator,drugs,drugsIn,classOf,PRIORS,cut};
})();
