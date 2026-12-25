'use strict';
// Search allowance on the public site: 8 searches every 8 hours, 2 in each of the four
// search features, so a visit tries them all. The 8 hours run from the first search of a
// block. Repeating a search already made in the block is free, so a visitor who has used
// everything can still go back to their last results. The owner's local copy has no limit.
const quota=(()=>{
 const HOURS=8,KEY='emanica.quota';
 // feature: [name, searches per block, view it lives on]
 const FEATURES={explore:['Appraisals',2,'explore'],precedents:['Search explorer',2,'precedents'],pico:['PICO screening',2,'pico'],list:['Screen a list',2,'pico']};
 const TOTAL=Object.values(FEATURES).reduce((n,f)=>n+f[1],0);
 // No allowance locally, nor once pilot access is unlocked in this browser (vault.js).
 const on=()=>STATIC&&!(typeof vault!=='undefined'&&vault.unlocked);
 const fresh=()=>({start:0,used:{},last:null});
 function load(){
  let s=null;
  try{s=JSON.parse(localStorage.getItem(KEY)||'null')}catch{}
  if(!s||typeof s!=='object'||typeof s.used!=='object'||!s.used||(s.start&&Date.now()>=s.start+HOURS*36e5))return fresh();
  return s;
 }
 const save=s=>{try{localStorage.setItem(KEY,JSON.stringify(s))}catch{}};
 const used=(s,f)=>(Array.isArray(s.used[f])?s.used[f]:[]).length;
 const total=s=>Object.keys(FEATURES).reduce((n,f)=>n+used(s,f),0);
 const left=(s,f)=>Math.max(0,FEATURES[f][1]-used(s,f));
 const sig=v=>norm(typeof v==='string'?v:JSON.stringify(v)).slice(0,400);
 function when(ms){
  const d=new Date(ms),t=d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
  if(d.toDateString()===new Date().toDateString())return 'today at '+t;
  if(d.toDateString()===new Date(Date.now()+864e5).toDateString())return 'tomorrow at '+t;
  return d.toLocaleDateString([],{weekday:'long'})+' at '+t;
 }
 const renews=s=>when(s.start+HOURS*36e5);

 // One search in a feature: true if it may run. 'value' is what the search was for; the
 // same value again in this block is free. 'last' is what is needed to show it again.
 function take(feature,value,last){
  if(!on()||!FEATURES[feature])return true;
  const s=load(),key=sig(value);
  if(!key.trim())return true;
  const list=s.used[feature]=Array.isArray(s.used[feature])?s.used[feature]:[];
  if(list.includes(key)){s.last={feature,value:last??value};save(s);return true}
  if(total(s)>=TOTAL){popup('total',feature);return false}
  if(!left(s,feature)){popup('feature',feature);return false}
  if(!s.start)s.start=Date.now();
  list.push(key);s.last={feature,value:last??value};
  save(s);refresh();
  if(total(s)>=TOTAL)setTimeout(()=>popup('total',feature),1400);
  else if(!left(s,feature))toast('That was your last search in '+FEATURES[feature][0]+' for now. You have '+(TOTAL-total(s))+' left in the other features.');
  return true;
 }
 function popup(kind,feature){
  const s=load(),name=FEATURES[feature][0],others=Object.keys(FEATURES).filter(f=>f!==feature&&left(s,f));
  const back=s.last?`<button type="button" class="btn primary" data-act="quotalast">Show my last search</button>`:'';
  if(kind==='total'||!others.length){
   modal('You have used your '+TOTAL+' searches',`<p>Your searches renew <b>${esc(renews(s))}</b>, ${HOURS} hours after your first search.</p>
    <p>Until then you can still look at the results of your last search, open its records, and repeat any search you made in this block.</p>
    <div class="modalfoot">${btn('dismiss','','Close','ghost')}${back}</div>`);
  }else{
   modal('You have used your '+FEATURES[feature][1]+' searches in '+name,`<p>Each feature has ${FEATURES[feature][1]} searches, so you can try them all. Your searches in ${esc(name)} renew <b>${esc(renews(s))}</b>.</p>
    <p>You still have searches in:</p><div class="quotago">${others.map(f=>`<button type="button" class="btn ghost" data-act="quotago" data-val="${f}">${esc(FEATURES[f][0])}<small>${left(s,f)} left</small></button>`).join('')}</div>
    <div class="modalfoot">${btn('dismiss','','Close','ghost')}${back}</div>`);
  }
 }
 // The line under the visitor's name in the sidebar.
 function line(){
  if(!on())return STATIC?'Pilot access · unlimited searches':'';
  const s=load(),n=TOTAL-total(s);
  return !s.start?TOTAL+' searches every '+HOURS+' hours':n?n+' of '+TOTAL+' searches left · renew '+renews(s):'Searches renew '+renews(s);
 }
 function detail(){
  const s=load();
  return Object.keys(FEATURES).map(f=>FEATURES[f][0]+': '+left(s,f)+' of '+FEATURES[f][1]+' left').join('\n');
 }
 function refresh(){for(const el of document.querySelectorAll('.quotaline')){el.textContent=line();el.title=detail()}}
 const last=()=>load().last;
 const viewOf=f=>FEATURES[f]?.[2];
 return {take,line,detail,refresh,last,viewOf,TOTAL,HOURS};
})();
