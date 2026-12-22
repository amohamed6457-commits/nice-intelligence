// Sign-in gate for the public Explorer: GET issues a timing token, POST records a
// visitor. The counterpart of visitor_gate.py in the Streamlit app, with the same
// checks, run again here so a script cannot skip the form.
//
// Settings (Cloudflare Pages > the project > Settings):
//   VISITORS         KV namespace binding where sign-ins are kept (required to record them)
//   ADMIN_KEY        secret: opens /api/visitors and signs the timing token
//   VISITOR_WEBHOOK  optional: a URL that also receives each sign-in as JSON
const MIN_MS = 2000;                        // a person takes at least this long
const MAX_AGE_MS = 24 * 60 * 60 * 1000;     // a form left open longer gets a fresh token
const EMAIL = /^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/;
const FREE_MAIL = new Set(['gmail.com', 'yahoo.com', 'hotmail.com', 'outlook.com', 'icloud.com', 'aol.com',
  'proton.me', 'protonmail.com', 'live.com', 'msn.com', 'gmx.com', 'mail.com']);
const GENERIC = 'Something went wrong with that submission. Please try again.';
const encoder = new TextEncoder();

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status, headers: {'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store'},
  });
}

const hex = bytes => [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, '0')).join('');

async function sign(secret, text) {
  const key = await crypto.subtle.importKey('raw', encoder.encode(secret), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  return hex(await crypto.subtle.sign('HMAC', key, encoder.encode(text)));
}

function same(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

// visitor_gate._looks_like_a_person, minus the trap and timing checks made below.
function problem(name, org, email) {
  if (name.split(/\s+/).filter(Boolean).length < 2 || name.length < 4 || !/[A-Za-zÀ-ÿ]/.test(name)) return 'Please give your full name.';
  if (email && !EMAIL.test(email)) return 'That email address does not look right.';
  if (!org && !email) return 'Please add either your organisation or your email.';
  if (email && !org && FREE_MAIL.has(email.split('@').pop().toLowerCase())) return 'Please add your organisation as well as a personal email address.';
  return '';
}

export async function onRequestGet({env}) {
  // 'storage' and 'key' say whether the project is set up; no value is ever shown.
  const setup = {storage: Boolean(env.VISITORS), key: Boolean(env.ADMIN_KEY)};
  if (!env.ADMIN_KEY) return json({token: null, ...setup});
  const issued = Date.now().toString(36);
  return json({token: `${issued}.${await sign(env.ADMIN_KEY, 'gate:' + issued)}`, ...setup});
}

export async function onRequestPost(context) {
  const {request, env} = context;
  if (!(request.headers.get('content-type') || '').toLowerCase().startsWith('application/json')) return json({error: GENERIC}, 400);
  let body;
  try {
    const raw = await request.text();
    if (raw.length > 4000) return json({error: GENERIC}, 400);
    body = JSON.parse(raw);
  } catch {
    return json({error: GENERIC}, 400);
  }
  if (!body || typeof body !== 'object') return json({error: GENERIC}, 400);
  const clip = (v, n) => String(v ?? '').replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, n);
  const name = clip(body.name, 120), org = clip(body.organisation, 160), email = clip(body.email, 200);
  // Bot signs never turn a visitor away (a browser's autofill can fill the hidden field);
  // they are noted on the record instead, for the visitor list.
  const flags = [];
  if (clip(body.trap, 200) || clip(body.website, 200)) flags.push('hidden field filled');
  // How long the form was open: from the signed token issued when it opened, else the browser's count.
  let elapsed = Number(body.elapsed), checked = false;
  if (env.ADMIN_KEY) {
    const [issued, mac] = String(body.token || '').split('.');
    const valid = Boolean(issued && mac) && same(mac, await sign(env.ADMIN_KEY, 'gate:' + issued));
    const age = valid ? Date.now() - parseInt(issued, 36) : NaN;
    if (age >= 0 && age <= MAX_AGE_MS) { elapsed = age; checked = true; }
  }
  if (!(elapsed >= MIN_MS)) flags.push('sent in under 2 seconds');
  if (env.ADMIN_KEY && !checked) flags.push('timing not verified');
  const message = problem(name, org, email);
  if (message) return json({error: message}, 400);

  const ip = request.headers.get('CF-Connecting-IP') || '';
  const record = {
    at: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
    name, organisation: org, email,
    client: ip ? hex(await crypto.subtle.digest('SHA-256', encoder.encode(ip))).slice(0, 16) : '',
    country: (request.cf && request.cf.country) || '',
    app: 'Emanica Explorer',
    flags: flags.join('; '),
  };
  const text = JSON.stringify(record);
  const send = () => env.VISITOR_WEBHOOK && context.waitUntil(fetch(env.VISITOR_WEBHOOK,
    {method: 'POST', headers: {'content-type': 'application/json'}, body: text}).catch(() => {}));
  // Without the KV namespace the visitor still gets in; the record goes to the webhook only, if any.
  if (!env.VISITORS) { send(); return json({ok: true, stored: false}); }
  // Kept as the value, and as metadata when small enough, so the admin list needs one read.
  await env.VISITORS.put(`v:${record.at}:${crypto.randomUUID().slice(0, 8)}`, text,
    encoder.encode(text).length <= 1000 ? {metadata: record} : {});
  send();
  return json({ok: true, stored: true});
}
