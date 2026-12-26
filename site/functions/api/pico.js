// Optional Claude for PICO screening (emanica/web/pico.js and screening.js). The rules
// decide every tier first; Claude is asked only for what they cannot settle:
//   parse       reads a question whose condition the rules cannot place;
//   adjudicate  checks unresolved candidates (at most 12 a call, 10 sent by the page)
//               against the record text it is given, quoting that text; it never
//               rates a record Exact, and a quote not found in the text is dropped;
//   rerank      the older top-30 reranking, kept for pages not yet updated.
// Off until ANTHROPIC_API_KEY is added as a secret on the Pages project; without it the
// Explorer's own rules do all of this, as they do when a call fails. Every answer
// reports the tokens it used ({usage}), or {cached: true} when it came from the cache.
//
// Settings (Pages project > Settings > Variables and secrets), all optional but the key:
//   ANTHROPIC_API_KEY  secret; never sent to the browser
//   PICO_MODEL         default claude-haiku-5-5
//   PICO_AI_PER_DAY    Claude calls a day for the whole site, default 400
//   PICO_AI_PER_IP     Claude calls a day from one address, default 40
//   PICO_API_URL       only for testing against a stand-in for the Anthropic API
// The page shows the calls and tokens of each search, and the export records them.
// Answers are cached for 30 days in the VISITORS KV namespace (keys 'pico:'), and the
// daily counts are kept there too (keys 'ai:'); visitor records use 'v:' and are untouched.

const MODEL = 'claude-haiku-5-5';
const PROMPT_VERSION = '2026-12-26';   // part of the cache key: a changed prompt is asked afresh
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
const JUDGE = {
  name: 'record_judgements',
  description: 'Record, for each unresolved candidate appraisal, how it answers the PICO question, from its own text only.',
  input_schema: {type: 'object', required: ['judged'], properties: {judged: {type: 'array', items: {type: 'object', required: ['id', 'tier', 'reason', 'quote'], properties: {
    id: {type: 'string'},
    tier: {type: 'string', enum: ['Direct', 'Contextual', 'Excluded', 'Unresolved']},
    reason: {type: 'string', description: 'One factual line, at most 25 words, naming the criterion that decides it.'},
    quote: {type: 'string', description: 'The words of the candidate text that support the tier, copied exactly (at most 30 words). Empty when the tier is Unresolved.'},
  }}}}},
};
const SYSTEM_JUDGE = 'You check unresolved candidate HTA appraisals against a PICO question. The built-in rules could not settle them. ' +
  'Use only the text given for each candidate, never outside knowledge. Direct: the candidate assesses the medicine the question asks about, for this condition, with a population difference or uncertainty. ' +
  'Contextual: another medicine for the same population. Excluded: the text contradicts the question (another condition, subtype, biomarker, line or age group). ' +
  'Unresolved: the text does not say enough. Never call a candidate Exact. Quote the exact words that support each tier; when nothing in the text supports a tier, answer Unresolved.';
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

async function claude(env, system, user, tool, maxTokens, withUsage) {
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
    const usage = {input_tokens: +out.usage?.input_tokens || 0, output_tokens: +out.usage?.output_tokens || 0};
    return withUsage ? {input: use.input, usage} : use.input;
  } finally { clearTimeout(timer); }
}

export async function onRequestGet({env}) {
  return json({ai: !!env.ANTHROPIC_API_KEY, model: env.ANTHROPIC_API_KEY ? (env.PICO_MODEL || MODEL) : '', cap: 12, prompt: PROMPT_VERSION});
}
const squash = t => String(t || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();

export async function onRequestPost({request, env}) {
  if (!env.ANTHROPIC_API_KEY) return json({error: 'Claude is not set up for this site'}, 404);
  const origin = request.headers.get('origin');
  if (origin && origin !== new URL(request.url).origin) return json({error: 'Forbidden'}, 403);
  if (+(request.headers.get('content-length') || 0) > 60000) return json({error: 'Too large'}, 413);
  let body;
  try { body = await request.json(); } catch { return json({error: 'Bad request'}, 400); }
  const mode = body?.mode, question = String(body?.question || '').slice(0, 600).trim();
  let user, tool, system, maxTokens, ids = null, texts = null;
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
  } else if (mode === 'adjudicate') {
    const cands = (Array.isArray(body.candidates) ? body.candidates : []).slice(0, 12)
      .filter(c => typeof c?.id === 'string' && c.id.length <= 120 && typeof c?.text === 'string')
      .map(c => ({id: c.id, text: c.text.slice(0, 1200), same: !!c.same}));
    if (!question || !cands.length) return json({error: 'Nothing to check'}, 400);
    ids = new Set(cands.map(c => c.id));
    texts = new Map(cands.map(c => [c.id, squash(c.text)]));
    user = 'PICO question: ' + question + '\n\nUnresolved candidates:\n\n' + cands.map(c => '[' + c.id + ']' + (c.same ? ' (assesses the asked medicine)' : '') + '\n' + c.text).join('\n\n');
    tool = JUDGE; system = SYSTEM_JUDGE; maxTokens = 2500;
  } else return json({error: 'Unknown mode'}, 400);

  const kv = env.VISITORS, model = env.PICO_MODEL || MODEL;
  const key = 'pico:' + await sha256(PROMPT_VERSION + '\n' + model + '\n' + mode + '\n' + user);
  const cached = kv && await kv.get(key, 'json');
  if (cached) return json({...cached, usage: {input_tokens: 0, output_tokens: 0}, cached: true});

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

  let answer, usage;
  try { ({input: answer, usage} = await claude(env, system, user, tool, maxTokens, true)); }
  catch (e) { return json({error: 'Claude did not answer' + (e?.message ? ' (' + e.message + ')' : '')}, 502); }

  let result;
  if (mode === 'parse') {
    const slots = {};
    for (const k of Object.keys(PARSE.input_schema.properties)) slots[k] = strings(answer[k]);
    result = {slots};
  } else if (mode === 'adjudicate') {
    // A tier needs the candidate's own words: a quote not found in its text is dropped,
    // and its tier falls back to Unresolved.
    const seen = new Set();
    const judged = (Array.isArray(answer.judged) ? answer.judged : []).filter(x => x && ids.has(x.id) && !seen.has(x.id) && seen.add(x.id))
      .map(x => {
        const quote = typeof x.quote === 'string' ? x.quote.replace(/\s+/g, ' ').trim().slice(0, 300) : '';
        const found = quote.length >= 8 && texts.get(x.id).includes(squash(quote));
        const tier = ['Direct', 'Contextual', 'Excluded', 'Unresolved'].includes(x.tier) ? x.tier : 'Unresolved';
        return {id: x.id, tier: found || tier === 'Unresolved' ? tier : 'Unresolved',
          reason: (typeof x.reason === 'string' ? x.reason.replace(/\s+/g, ' ').trim().slice(0, 240) : '') + (found || tier === 'Unresolved' ? '' : ' (quote not found in the record text; left unresolved)'),
          quote: found ? quote : ''};
      });
    result = {judged};
  } else {
    const seen = new Set();
    const ranked = (Array.isArray(answer.ranked) ? answer.ranked : []).filter(x => x && ids.has(x.id) && !seen.has(x.id) && seen.add(x.id))
      .map(x => ({id: x.id, tier: ['Exact', 'Partial', 'Broad'].includes(x.tier) ? x.tier : 'Broad',
        reason: typeof x.reason === 'string' ? x.reason.replace(/\s+/g, ' ').trim().slice(0, 240) : ''}));
    result = {ranked};
  }
  if (kv) await kv.put(key, JSON.stringify(result), {expirationTtl: 2592000});
  return json({...result, usage});
}
