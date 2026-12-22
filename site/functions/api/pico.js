// Optional Claude for PICO screening (emanica/web/pico.js): reads a question into PICO
// parts with German and French wording, and reranks the top 30 results with a one-line
// reason each. Off until ANTHROPIC_API_KEY is added as a secret on the Pages project;
// without it the Explorer's own rules do all of this, as they do when a call fails.
//
// Settings (Pages project > Settings > Variables and secrets), all optional but the key:
//   ANTHROPIC_API_KEY  secret; never sent to the browser
//   PICO_MODEL         default claude-haiku-5-5
//   PICO_AI_PER_DAY    Claude calls a day for the whole site, default 400
//   PICO_AI_PER_IP     Claude calls a day from one address, default 40
//   PICO_API_URL       only for testing against a stand-in for the Anthropic API
// Answers are cached for 30 days in the VISITORS KV namespace (keys 'pico:'), and the
// daily counts are kept there too (keys 'ai:'); visitor records use 'v:' and are untouched.

const MODEL = 'claude-haiku-5-5';
const API = 'https://api.anthropic.com/v1/messages';
const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: {'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store'}});

const list = description => ({type: 'array', items: {type: 'string'}, description});
const PARSE = {
  name: 'record_pico',
  description: 'Record the parts of a PICO question as search terms for German G-BA resolutions and French HAS opinions.',
  input_schema: {type: 'object', required: ['indication_en', 'indication_de', 'indication_fr', 'parent_area', 'biomarker_modifier', 'line_of_therapy', 'intervention', 'comparator'], properties: {
    indication_en: list('The condition in English: full name first, then common abbreviations.'),
    indication_de: list('The condition as G-BA resolutions write it in German.'),
    indication_fr: list('The condition as HAS opinions write it in French.'),
    parent_area: list('The broader disease, in English, German and French (lung cancer for NSCLC). Empty if the condition is already broad.'),
    biomarker_modifier: list('Biomarkers or genetic modifiers named in the question, e.g. EGFR, exon 19, HER2-negative. Empty if none.'),
    line_of_therapy: list('Line or setting named in the question, in English, German and French, e.g. first-line, previously untreated, Erstlinientherapie, première ligne. Empty if none.'),
    intervention: list('Medicines the question asks about, as INNs. Empty if none are named.'),
    comparator: list('Comparators the question names, as INNs or classes, with the INNs a named class covers (platinum-based chemotherapy: cisplatin, carboplatin). Empty if none.'),
  }},
};
const RANK = {
  name: 'rank_precedents',
  description: 'Rank candidate appraisals against the PICO question.',
  input_schema: {type: 'object', required: ['ranked'], properties: {ranked: {type: 'array', items: {type: 'object', required: ['id', 'tier', 'reason'], properties: {
    id: {type: 'string'},
    tier: {type: 'string', enum: ['Exact', 'Partial', 'Broad']},
    reason: {type: 'string', description: 'One factual line, at most 25 words, naming what matches and what differs, e.g. "Matches NSCLC + first-line; comparator was osimertinib rather than gefitinib".'},
  }}}}},
};
const SYSTEM_PARSE = 'You turn a health economist\'s PICO question into search terms for German G-BA resolutions and French HAS opinions. ' +
  'Expand abbreviations (1L, NSCLC, mCRC, T2D). Give the condition the way each agency writes it. Use only what the question says: leave a field empty when it says nothing about it, and never add a comparator, line or biomarker it does not name.';
const SYSTEM_RANK = 'You check candidate HTA appraisals against a PICO question, using only the text given for each candidate. ' +
  'Exact: the condition and every biomarker, line of therapy and comparator the question names match. Partial: the condition and biomarker match, but the line or comparator differs or is not stated. ' +
  'Broad: the same disease, with other details different. Return every candidate once, best first, each with one short factual reason. Never state a detail the candidate text does not give.';

async function sha256(text) {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
}
const strings = (v, n = 12, len = 120) => (Array.isArray(v) ? v : []).filter(x => typeof x === 'string' && x.trim()).slice(0, n).map(x => x.trim().slice(0, len));

async function claude(env, system, user, tool, maxTokens) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 22000);
  try {
    const res = await fetch(env.PICO_API_URL || API, {
      method: 'POST', signal: ctl.signal,
      headers: {'x-api-key': env.ANTHROPIC_API_KEY, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'},
      body: JSON.stringify({model: env.PICO_MODEL || MODEL, max_tokens: maxTokens, system, tools: [tool],
        tool_choice: {type: 'tool', name: tool.name}, messages: [{role: 'user', content: user}]}),
    });
    if (!res.ok) throw new Error('upstream ' + res.status);
    const out = await res.json();
    const use = (out.content || []).find(c => c.type === 'tool_use' && c.name === tool.name);
    if (!use || typeof use.input !== 'object') throw new Error('no answer');
    return use.input;
  } finally { clearTimeout(timer); }
}

export async function onRequestGet({env}) {
  return json({ai: !!env.ANTHROPIC_API_KEY});
}

export async function onRequestPost({request, env}) {
  if (!env.ANTHROPIC_API_KEY) return json({error: 'Claude is not set up for this site'}, 404);
  const origin = request.headers.get('origin');
  if (origin && origin !== new URL(request.url).origin) return json({error: 'Forbidden'}, 403);
  if (+(request.headers.get('content-length') || 0) > 60000) return json({error: 'Too large'}, 413);
  let body;
  try { body = await request.json(); } catch { return json({error: 'Bad request'}, 400); }
  const mode = body?.mode, question = String(body?.question || '').slice(0, 600).trim();
  let user, tool, system, maxTokens, ids = null;
  if (mode === 'parse') {
    const f = body.fields || {}, extra = [['Intervention', f.i], ['Comparator', f.c], ['Outcome', f.o]]
      .filter(([, v]) => typeof v === 'string' && v.trim()).map(([k, v]) => k + ': ' + v.slice(0, 120));
    if (!question && !extra.length) return json({error: 'Empty question'}, 400);
    user = 'PICO question: ' + (question || '(none)') + (extra.length ? '\n' + extra.join('\n') : '');
    tool = PARSE; system = SYSTEM_PARSE; maxTokens = 800;
  } else if (mode === 'rerank') {
    const cands = (Array.isArray(body.candidates) ? body.candidates : []).slice(0, 30)
      .filter(c => typeof c?.id === 'string' && c.id.length <= 120 && typeof c?.text === 'string')
      .map(c => ({id: c.id, text: c.text.slice(0, 900)}));
    if (!question || !cands.length) return json({error: 'Nothing to rank'}, 400);
    ids = new Set(cands.map(c => c.id));
    user = 'PICO question: ' + question + '\n\nCandidates:\n\n' + cands.map(c => '[' + c.id + ']\n' + c.text).join('\n\n');
    tool = RANK; system = SYSTEM_RANK; maxTokens = 3000;
  } else return json({error: 'Unknown mode'}, 400);

  const kv = env.VISITORS, model = env.PICO_MODEL || MODEL;
  const key = 'pico:' + await sha256(model + '\n' + mode + '\n' + user);
  const cached = kv && await kv.get(key, 'json');
  if (cached) return json(cached);

  // Daily limits, so an open site cannot run up the bill
  const day = new Date().toISOString().slice(0, 10), ip = request.headers.get('cf-connecting-ip') || 'unknown';
  const siteKey = 'ai:' + day, ipKey = 'ai:' + day + ':' + await sha256(ip);
  if (kv) {
    const [site, mine] = await Promise.all([kv.get(siteKey), kv.get(ipKey)]);
    if (+(site || 0) >= (+env.PICO_AI_PER_DAY || 400) || +(mine || 0) >= (+env.PICO_AI_PER_IP || 40))
      return json({error: 'Daily limit reached'}, 429);
    await Promise.all([kv.put(siteKey, String(+(site || 0) + 1), {expirationTtl: 172800}),
      kv.put(ipKey, String(+(mine || 0) + 1), {expirationTtl: 172800})]);
  }

  let answer;
  try { answer = await claude(env, system, user, tool, maxTokens); }
  catch { return json({error: 'Claude did not answer'}, 502); }

  let result;
  if (mode === 'parse') {
    const slots = {};
    for (const k of Object.keys(PARSE.input_schema.properties)) slots[k] = strings(answer[k]);
    result = {slots};
  } else {
    const seen = new Set();
    const ranked = (Array.isArray(answer.ranked) ? answer.ranked : []).filter(x => x && ids.has(x.id) && !seen.has(x.id) && seen.add(x.id))
      .map(x => ({id: x.id, tier: ['Exact', 'Partial', 'Broad'].includes(x.tier) ? x.tier : 'Broad',
        reason: typeof x.reason === 'string' ? x.reason.replace(/\s+/g, ' ').trim().slice(0, 240) : ''}));
    result = {ranked};
  }
  if (kv) await kv.put(key, JSON.stringify(result), {expirationTtl: 2592000});
  return json(result);
}
