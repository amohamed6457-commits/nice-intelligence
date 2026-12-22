// Who has signed in: the counterpart of the Streamlit admin view (?admin=KEY).
//   /api/visitors?key=ADMIN_KEY             a table in the browser
//   /api/visitors?key=ADMIN_KEY&format=csv  the same as a CSV file for Excel
// Without the right key it answers "Not found", as if it did not exist.

// Constant-time comparison, so the key cannot be guessed from response times.
function same(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

const COLUMNS = ['at', 'name', 'organisation', 'email', 'country', 'client', 'app', 'flags'];
const HEADINGS = ['Signed in (UTC)', 'Name', 'Organisation', 'Email', 'Country', 'Browser ID', 'App', 'Flags'];
const esc = s => String(s ?? '').replace(/[&<>"']/g, k => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[k]));
const PRIVATE = {'cache-control': 'no-store', 'x-robots-tag': 'noindex', 'referrer-policy': 'no-referrer'};

export async function onRequestGet({request, env}) {
  const url = new URL(request.url);
  const given = url.searchParams.get('key') || '';
  if (!env.ADMIN_KEY || !same(given, env.ADMIN_KEY)) return new Response('Not found', {status: 404, headers: PRIVATE});
  if (!env.VISITORS) {
    return new Response('Sign-in storage is not set up: bind a KV namespace to this project as VISITORS.',
      {status: 503, headers: {...PRIVATE, 'content-type': 'text/plain; charset=utf-8'}});
  }
  const rows = [];
  let cursor;
  do {
    const page = await env.VISITORS.list({prefix: 'v:', cursor});
    for (const key of page.keys) {
      let row = key.metadata && key.metadata.at ? key.metadata : null;
      if (!row) {
        try { row = JSON.parse(await env.VISITORS.get(key.name) || 'null'); } catch { row = null; }
      }
      if (row) rows.push(row);
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  rows.sort((a, b) => String(b.at).localeCompare(String(a.at)));

  if (url.searchParams.get('format') === 'csv') {
    // A leading = + - @ would make Excel run the cell as a formula.
    const cell = v => { let s = String(v ?? ''); if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; return '"' + s.replace(/"/g, '""') + '"'; };
    const csv = '\ufeff' + [HEADINGS, ...rows.map(r => COLUMNS.map(c => r[c]))].map(r => r.map(cell).join(',')).join('\r\n');
    return new Response(csv, {headers: {...PRIVATE, 'content-type': 'text/csv; charset=utf-8',
      'content-disposition': 'attachment; filename="emanica-visitors.csv"'}});
  }
  const organisations = new Set(rows.map(r => String(r.organisation || '').trim().toLowerCase()).filter(Boolean)).size;
  const html = `<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Who has opened Emanica</title><style>
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;color:#10253d;margin:28px;background:#f5f8fa}
h1{font-size:1.5rem;margin:0 0 6px}p{margin:0 0 16px;color:#2b4156}a{color:#007b74}
table{border-collapse:collapse;background:#fff;width:100%;font-size:.9rem}th,td{border:1px solid #dae3e9;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#eef3f6;font-weight:600}tr:nth-child(even) td{background:#fafcfd}
</style></head><body><h1>Who has opened the tool</h1>
<p>${rows.length} sign-in${rows.length === 1 ? '' : 's'} from ${organisations} organisation${organisations === 1 ? '' : 's'}, newest first.
Kept in Cloudflare KV, so they last across deploys. <a href="?key=${esc(encodeURIComponent(given))}&amp;format=csv">Download as CSV</a></p>
<table><thead><tr>${HEADINGS.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>
${rows.map(r => `<tr>${COLUMNS.map(c => `<td>${esc(r[c])}</td>`).join('')}</tr>`).join('\n')}
</tbody></table></body></html>`;
  return new Response(html, {headers: {...PRIVATE, 'content-type': 'text/html; charset=utf-8',
    'content-security-policy': "default-src 'none'; style-src 'unsafe-inline'"}});
}
