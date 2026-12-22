'use strict';
// Sign-in gate for the public Explorer, the counterpart of visitor_gate.py in the
// Streamlit app. It asks who the visitor is before the tool opens and posts the
// answer to the site's /api/visitor function, which keeps it in Cloudflare KV.
// It only runs on the published site (data-mode="static"); the local app never
// shows it. A visitor who has signed in once in this browser is not asked again.
window.emanicaGate=(()=>{
 const isStatic=document.documentElement.dataset.mode==='static';
 const KEY='emanica.visitor';
 const remembered=()=>{try{const v=JSON.parse(localStorage.getItem(KEY)||'null');return v&&typeof v.name==='string'&&v.name.trim()?v:null}catch{return null}};
 let visitor=remembered();
 if(!isStatic||visitor)return {ready:Promise.resolve(visitor),visitor:()=>visitor};

 const MIN_MS=2000;
 const EMAIL=/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/;
 const FREE_MAIL=new Set(['gmail.com','yahoo.com','hotmail.com','outlook.com','icloud.com','aol.com','proton.me','protonmail.com','live.com','msn.com','gmx.com','mail.com']);
 const GENERIC='Something went wrong with that submission. Please try again.';
 const BLURB='This is a working tool I maintain on my own, shown to people in market access and HEOR. Telling me who you are keeps the bots out and lets me see which organisations find it useful.';
 const PRIVACY='Stored so I know who has used the tool, and to get back to you if you ask for access. Not shared with anyone, no marketing lists. Ask me and I will delete it.';
 const esc=s=>String(s??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));

 // The same rules as visitor_gate._looks_like_a_person; the server checks them again.
 function problem(name,org,email){
  if(name.split(/\s+/).filter(Boolean).length<2||name.length<4||!/[A-Za-zÀ-ÿ]/.test(name))return 'Please give your full name.';
  if(email&&!EMAIL.test(email))return 'That email address does not look right.';
  if(!org&&!email)return 'Please add either your organisation or your email.';
  if(email&&!org&&FREE_MAIL.has(email.split('@').pop().toLowerCase()))return 'Please add your organisation as well as a personal email address.';
  return '';
 }

 let finish;
 const ready=new Promise(resolve=>{finish=resolve});
 let shownAt=Date.now(),token=null,gate=null;
 // The server times the form from a signed token issued when it opens.
 const getToken=()=>fetch('/api/visitor',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(j=>{token=j&&j.token||null}).catch(()=>{});
 const wait=ms=>new Promise(r=>setTimeout(r,ms));
 getToken();

 function others(state){for(const el of document.body.children)if(el!==gate)el.inert=state}
 function open(){
  gate=document.createElement('div');
  gate.id='gate';gate.className='gate';gate.setAttribute('role','dialog');gate.setAttribute('aria-modal','true');gate.setAttribute('aria-labelledby','gatetitle');
  gate.innerHTML=`<form class="gatecard" id="gateform" novalidate>
   <div class="gatebrand"><img src="assets/brand.svg" width="34" height="34" alt=""><span>Emanica</span></div>
   <h1 id="gatetitle">Before you start</h1>
   <p>${esc(BLURB)}</p>
   <label>Your name<input name="name" autocomplete="name" placeholder="Jane Okafor" maxlength="120" required></label>
   <label>Organisation<input name="organisation" autocomplete="organization" placeholder="e.g. a consultancy, pharma, NHS, university" maxlength="160"></label>
   <label>Work email (optional)<input name="email" type="email" autocomplete="email" placeholder="jane@example.com" maxlength="200"></label>
   <div class="gatetrap" aria-hidden="true"><label>Leave this empty<input name="gate_extra" tabindex="-1" autocomplete="off" data-lpignore="true" data-1p-ignore data-form-type="other"></label></div>
   <p class="gateerr" role="alert"></p>
   <button class="btn primary" type="submit">Open the tool</button>
   <small>${esc(PRIVACY)}</small>
  </form>`;
  document.body.append(gate);
  others(true);
  shownAt=Date.now();
  gate.querySelector('form').addEventListener('submit',submit);
  setTimeout(()=>gate.querySelector('[name=name]').focus(),30);
 }
 function close(){others(false);gate.remove();gate=null}
 async function submit(ev){
  ev.preventDefault();ev.stopPropagation();
  const form=ev.currentTarget,data=new FormData(form),say=t=>{form.querySelector('.gateerr').textContent=t};
  const name=String(data.get('name')||'').trim(),org=String(data.get('organisation')||'').trim(),email=String(data.get('email')||'').trim(),trap=String(data.get('gate_extra')||'').trim();
  const message=problem(name,org,email);
  if(message){say(message);return}
  const button=form.querySelector('button[type=submit]');
  button.disabled=true;say('');button.textContent='Opening…';
  // A person who types fast or uses autofill is not turned away: the form waits out the 2 seconds.
  if(Date.now()-shownAt<MIN_MS)await wait(MIN_MS-(Date.now()-shownAt)+150);
  if(!token)await Promise.race([getToken(),wait(4000)]);
  const post=()=>{const ctl=new AbortController(),t=setTimeout(()=>ctl.abort(),8000);
   return fetch('/api/visitor',{method:'POST',headers:{'content-type':'application/json'},signal:ctl.signal,
    body:JSON.stringify({name,organisation:org,email,trap,token,elapsed:Date.now()-shownAt})}).catch(()=>null).finally(()=>clearTimeout(t))};
  let res=await post(),reply=res&&res.status===400?await res.json().catch(()=>({})):null;
  if(reply&&reply.retry){
   // A site still on the earlier function asks for a fresh token: get one and send again.
   await getToken();await wait(MIN_MS+200);
   res=await post();reply=res&&res.status===400?await res.json().catch(()=>({})):null;
  }
  // Only a problem the visitor can fix (their name, organisation or email) stops them here.
  if(reply&&reply.error&&reply.error!==GENERIC){say(reply.error);button.disabled=false;button.textContent='Open the tool';return}
  // Recording is best effort, as in Streamlit: a storage fault never locks a visitor out.
  if(!res||!res.ok)console.warn('The sign-in was not recorded',res&&res.status);
  else res.json().then(j=>{if(j&&j.stored===false)console.warn('Sign-in storage is not set up: bind the VISITORS KV namespace')}).catch(()=>{});
  visitor={name,organisation:org};
  try{localStorage.setItem(KEY,JSON.stringify(visitor))}catch{}
  close();finish(visitor);
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',open);else open();
 return {ready,visitor:()=>visitor};
})();
