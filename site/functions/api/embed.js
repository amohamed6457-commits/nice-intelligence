// Meaning search for PICO screening (emanica/web/pico.js): turns text into a vector with
// Cloudflare Workers AI, so a question can match records on meaning as well as wording.
// Off until the project has a Workers AI binding named AI (Settings > Bindings > Add >
// Workers AI) and tools/build_vectors.py has embedded the records; the Explorer's
// keyword and concept tracks work without it.
//
//   GET                           {ai: true|false, model}
//   POST {text}                   one question (at most 600 characters) -> {vector, model}
//   POST {texts} + x-admin-key    up to 50 record texts, for tools/build_vectors.py -> {vectors, model}
//
// Records and questions go through the same model and pooling, so their vectors compare.
// A question costs about 30 tokens: the free daily Workers AI allowance covers well over
// 100,000 of them, so there is no cache or counter here (KV writes are the scarcer quota).

const NAME = '@cf/baai/bge-small-en-v1.5';
const MODEL = NAME + ':cls';   // emanica/meaning.py writes the same into data/vectors.bin
// BGE's advice for short questions searched against longer passages
const ASK = 'Represent this sentence for searching relevant passages: ';
const encoder = new TextEncoder();
const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: {'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store'}});

// Constant-time comparison, so the admin key cannot be guessed one character at a time.
function same(a, b) {
  const x = encoder.encode(String(a)), y = encoder.encode(String(b));
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] || 0) ^ (y[i] || 0);
  return diff === 0;
}
const round = v => Array.from(v, x => Math.round(x * 1e5) / 1e5);

async function embed(env, texts) {
  const out = await env.AI.run(NAME, {text: texts, pooling: 'cls'});
  const data = out && out.data;
  if (!Array.isArray(data) || data.length !== texts.length || data.some(v => !v || v.length !== 384)) throw new Error('no vectors');
  return data;
}

export async function onRequestGet({env}) {
  return json({ai: Boolean(env.AI), model: MODEL});
}

export async function onRequestPost({request, env}) {
  if (!env.AI) return json({error: 'Meaning search is not set up for this site'}, 404);
  if (+(request.headers.get('content-length') || 0) > 200000) return json({error: 'Too large'}, 413);
  const origin = request.headers.get('origin');
  if (origin && origin !== new URL(request.url).origin) return json({error: 'Forbidden'}, 403);
  let body;
  try { body = await request.json(); } catch { return json({error: 'Bad request'}, 400); }

  // The record index: the owner's tool, with the admin key
  if (Array.isArray(body?.texts)) {
    const key = request.headers.get('x-admin-key') || '';
    if (!env.ADMIN_KEY || !same(key, env.ADMIN_KEY)) return json({error: 'Not found'}, 404);
    const texts = body.texts.slice(0, 50).map(t => String(t || '').slice(0, 2000));
    if (!texts.length || texts.some(t => !t.trim())) return json({error: 'Empty text'}, 400);
    try { return json({vectors: (await embed(env, texts)).map(round), model: MODEL}); }
    catch { return json({error: 'The model did not answer'}, 502); }
  }

  // One question, from the Explorer's own page
  if (!origin) return json({error: 'Forbidden'}, 403);
  const text = String(body?.text || '').replace(/\s+/g, ' ').trim().slice(0, 600);
  if (!text) return json({error: 'Empty question'}, 400);
  try { return json({vector: round((await embed(env, [ASK + text]))[0]), model: MODEL}); }
  catch { return json({error: 'The model did not answer'}, 502); }
}
