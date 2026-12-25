// Demo requests from the pilot offer (emanica/web/vault.js): a visitor who opens a locked
// agency can book a 20-minute demo.
//   GET    {url}: DEMO_URL if set, a booking page (for example a Calendly link) that the
//          button then opens; without it the button sends the request below instead
//   POST   {name, organisation, email, interest, via}: kept in VISITORS (keys d:) and sent
//          to VISITOR_WEBHOOK if set. The visitor list (/api/visitors?key=ADMIN_KEY) shows
//          them above the sign-ins.
const EMAIL = /^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/;
const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: {'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store'}});
const clean = (v, n) => String(v ?? '').replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, n);

export async function onRequestGet({env}) {
  const url = String(env.DEMO_URL || '').trim();
  return json({url: /^https:\/\/[^\s"'<>]+$/.test(url) ? url : ''});
}

export async function onRequestPost(context) {
  const {request, env} = context;
  const origin = request.headers.get('origin');
  if (!origin || origin !== new URL(request.url).origin) return json({error: 'Forbidden'}, 403);
  if (+(request.headers.get('content-length') || 0) > 4000) return json({error: 'Too large'}, 413);
  let body;
  try { body = await request.json(); } catch { return json({error: 'Bad request'}, 400); }
  const row = {
    at: new Date().toISOString(), name: clean(body?.name, 120), organisation: clean(body?.organisation, 160),
    email: clean(body?.email, 200).toLowerCase(), interest: clean(body?.interest, 40),
    via: body?.via === 'link' ? 'booking link' : 'request', country: clean(request.cf?.country, 2),
  };
  if (row.via === 'request' && !EMAIL.test(row.email)) return json({error: 'Enter a valid email address.'}, 400);
  if (!row.email && !row.name) return json({ok: true, stored: false});   // an anonymous link click: nothing to keep
  const text = JSON.stringify(row);
  if (env.VISITOR_WEBHOOK) {
    context.waitUntil(fetch(env.VISITOR_WEBHOOK, {method: 'POST', headers: {'content-type': 'application/json'},
      body: JSON.stringify({type: 'demo request', ...row})}).catch(() => {}));
  }
  if (!env.VISITORS) return json({ok: true, stored: false});
  await env.VISITORS.put(`d:${row.at}:${crypto.randomUUID().slice(0, 8)}`, text, {metadata: row});
  return json({ok: true, stored: true});
}
