'use strict';
// ── Pilot access (public site only) ──────────────────────────────────────────────
// The sources added in database version 2 (Spain's AEMPS and Ministry of Health, Italy's
// AIFA, the Netherlands' ZIN, Belgium's INAMI-RIZIV) and 3 (Poland's AOTMiT, Portugal's
// INFARMED, Denmark's Medicinrådet), with the evidence read from their documents, are published only
// encrypted: publish_site.py writes them with AES-GCM under a random data key, and
// keeps one copy of that key per access password (tools/site_access.py), each wrapped
// with a key derived from the password (PBKDF2-SHA256). The right password unwraps it
// here, in the browser; without one, the files are unreadable. Everyone else sees the
// locked agencies and the pilot offer. Locally (run.py) nothing is locked but NICE.
const vault=(()=>{
 const MARKETS=['AEMPS','MoH-ES','AIFA','ZIN','INAMI-RIZIV','AOTMiT','INFARMED','Medicinrådet'];
 const KEY='emanica.pilot',WRAP='emanica-pilot-key';
 let counts={},meta=null,key=null,raw=null,demoUrl=null,parts=new Map();
 const enc=new TextEncoder();
 const b64=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
 const to64=buf=>btoa(String.fromCharCode(...new Uint8Array(buf)));
 const storage=()=>{try{return sessionStorage.getItem(KEY)||localStorage.getItem(KEY)}catch{return null}};
 const forget=()=>{try{sessionStorage.removeItem(KEY);localStorage.removeItem(KEY)}catch{}};
 const total=()=>MARKETS.reduce((n,a)=>n+(counts[a]||0),0);
 // The agencies and countries the published snapshot holds, for the offer and coverage text.
 const present=()=>MARKETS.filter(a=>counts[a]);
 function places(){
  const names=[...new Set(present().map(a=>countries[a]?.[1]).filter(Boolean))].map(n=>n==='Netherlands'?'the Netherlands':n);
  return names.length>1?names.slice(0,-1).join(', ')+' and '+names.at(-1):names[0]||'';
 }
 const locked=a=>STATIC&&!key&&MARKETS.includes(a);

 // data/<file>.bin: a 12-byte IV, then the AES-GCM ciphertext of gzip'd JSON; the file's
 // own name is bound in as associated data, so files cannot be swapped.
 async function open(file){
  const res=await fetch('data/'+file+'.bin');
  if(!res.ok)throw Error('Data request failed');
  const buf=new Uint8Array(await res.arrayBuffer());
  const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:buf.subarray(0,12),additionalData:enc.encode(file)},key,buf.subarray(12));
  const stream=new Blob([plain]).stream().pipeThrough(new DecompressionStream('gzip'));
  return await new Response(stream).json();
 }
 async function useKey(bytes){
  key=await crypto.subtle.importKey('raw',bytes,{name:'AES-GCM'},false,['decrypt']);raw=bytes;
  const cat=await open('vault-catalog');
  return cat.rows.map(r=>({...r,vault:true}));
 }
 async function setup(catalog){
  counts=catalog.locked||{};
  if(!STATIC||!total())return [];
  try{const res=await fetch('data/vault.json');meta=res.ok?await res.json():null}catch{meta=null}
  const kept=storage();
  if(!meta||!kept)return [];
  try{return await useKey(b64(kept))}
  catch{forget();key=raw=null;return []}   // a new data key since: ask for the password again
 }
 async function unlock(password,remember){
  if(!meta?.slots?.length)throw Error('Pilot access is not published on this site yet.');
  const base=await crypto.subtle.importKey('raw',enc.encode(password.normalize('NFC')),'PBKDF2',false,['deriveKey']);
  for(const s of meta.slots){
   try{
    const kek=await crypto.subtle.deriveKey({name:'PBKDF2',salt:b64(s.salt),iterations:meta.iterations,hash:'SHA-256'},base,{name:'AES-GCM',length:256},false,['decrypt']);
    const bytes=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:b64(s.iv),additionalData:enc.encode(WRAP)},kek,b64(s.key)));
    const rows=await useKey(bytes);
    try{forget();(remember?localStorage:sessionStorage).setItem(KEY,to64(bytes))}catch{}
    return rows;
   }catch(e){if(key)throw e}   // a wrong password fails at the unwrap; try the next slot
  }
  throw Error('That password does not open pilot access.');
 }
 function detail(r){
  const part='vault-'+r.part;
  if(!parts.has(part)){
   if(parts.size>=12)parts.delete(parts.keys().next().value);
   parts.set(part,open(part).catch(e=>{parts.delete(part);throw e}));
  }
  return parts.get(part).then(chunk=>{if(!chunk[r.id])throw Error('Record not in this snapshot');return chunk[r.id]});
 }
 function lock(){forget();location.reload()}

 // ── The offer, from a locked agency ─────────────────────────────────────────────
 const BENEFITS=[
  ['Globe','Access to all EU core markets',()=>`${places()} beside Germany and France: ${num(total())} more records from ${present().length} agencies.`],
  ['FileText','Cost-effectiveness and clinical-effectiveness documents',()=>'Decisions, efficacy, ICERs, budget impact, prices and conditions read from the agencies’ own documents, each with the page it comes from.'],
  ['Users','Influence over what we build next',()=>'Pilot members choose the agencies, fields and features that come first.'],
  ['SlidersHorizontal','Unique tailoring to the information you need',()=>'Screens, exports and alerts set up around your projects.']
 ];
 const visitor=()=>{try{return JSON.parse(localStorage.getItem('emanica.visitor')||'null')||{}}catch{return {}}};
 function offer(agency){
  if(demoUrl===null)demoUrl=fetch('/api/demo').then(r=>r.ok?r.json():{}).then(j=>/^https:\/\//.test(j.url||'')?j.url:'').catch(()=>'');
  const c=countries[agency]||[];
  modal('For pilot access and annual subscribers only',`<div class="pilot">
   <p class="pilotlead">${flag(agency)} <b>${esc(c[2]||agency)}</b> (${esc(c[1]||'')}${counts[agency]?', '+num(counts[agency])+' records':''}) is part of the pilot programme.</p>
   <ul class="pilotlist">${BENEFITS.map(([i,t,d])=>`<li>${ico(i,19)}<div><b>${esc(t)}</b><span>${esc(d())}</span></div></li>`).join('')}</ul>
   <div id="pilotact"><button type="button" class="btn primary pilotdemo" data-act="pilotdemo" data-val="${esc(agency)}">${ico('CalendarDays',17)}Book a 20-minute demo</button></div>
   <p class="pilotpass"><button type="button" class="textlink" data-act="pilotpassword">Have an access password?</button></p></div>`);
  demoUrl.then(url=>{const b=$('.pilotdemo');if(url&&b)b.outerHTML=`<a class="btn primary pilotdemo" href="${esc(url)}" target="_blank" rel="noopener" data-demo="${esc(agency)}">${ico('CalendarDays',17)}Book a 20-minute demo</a>`});
 }
 function passwordForm(){
  $('.pilotpass').innerHTML=`<form id="pilotform" class="pilotform"><label>Access password<input type="password" name="password" autocomplete="current-password" required minlength="8" autofocus></label>
   <label class="opt"><input type="checkbox" name="remember">Keep pilot access on this device</label>
   <p role="alert" id="piloterr"></p><button type="submit" class="btn outline">${ico('KeyRound',16)}Unlock</button></form>`;
  $('#pilotform [name=password]').focus();
 }
 async function requestDemo(agency,email){
  const v=visitor(),mail=email||v.email||'';
  if(!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(mail)){
   $('#pilotact').innerHTML=`<form id="demoform" class="pilotform"><label>Where should we send the invitation?<input type="email" name="email" autocomplete="email" required placeholder="name@company.com" autofocus></label>
    <p role="alert" id="demoerr"></p><button type="submit" class="btn primary">${ico('CalendarDays',17)}Request the demo</button></form>`;
   $('#demoform').dataset.agency=agency;$('#demoform [name=email]').focus();return;
  }
  const act=$('#pilotact');if(act)act.innerHTML='<p class="pilotdone">Sending…</p>';
  try{
   const res=await fetch('/api/demo',{method:'POST',headers:{'content-type':'application/json'},
    body:JSON.stringify({name:v.name||'',organisation:v.organisation||'',email:mail,interest:agency})});
   const j=await res.json().catch(()=>({}));
   if(!res.ok)throw Error(j.error||'The request could not be sent.');
   if($('#pilotact'))$('#pilotact').innerHTML=`<p class="pilotdone">${ico('Check',18)} Thank you. We will email ${esc(mail)} to find a time for your 20-minute demo.</p>`;
  }catch(e){if($('#pilotact'))$('#pilotact').innerHTML=`<p class="pilotdone">${esc(e.message)} Please try again in a moment.</p><button type="button" class="btn primary" data-act="pilotdemo" data-val="${esc(agency)}">Try again</button>`}
 }
 document.addEventListener('click',ev=>{
  const a=ev.target.closest('a[data-demo]');if(!a)return;
  const v=visitor();
  try{navigator.sendBeacon('/api/demo',new Blob([JSON.stringify({name:v.name||'',organisation:v.organisation||'',email:v.email||'',interest:a.dataset.demo,via:'link'})],{type:'application/json'}))}catch{}
 });
 return {MARKETS,setup,unlock,detail,lock,offer,passwordForm,requestDemo,locked,
  get unlocked(){return !!key},get counts(){return counts},get published(){return !!meta?.slots?.length},total,places,present};
})();
