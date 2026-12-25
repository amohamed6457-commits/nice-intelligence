"""Meaning search for PICO screening: the text of each record, and the vectors file.

The public site's /api/embed (site/functions/api/embed.js) turns text into vectors with
Cloudflare Workers AI. tools/build_vectors.py sends it each record's text once, built
here from the published data only (site/public/data), so nothing leaves your computer
that the public site does not already show. publish_site.py carries the vectors from
one publish to the next, and build_vectors.py fills in new or changed records.

Each record keeps two bits per dimension of its vector: which quarter of that
dimension's range it falls in, across all records. That is 96 bytes a record, about
1.3 MB for the whole site, and the Explorer scores a question's full vector against
it. In a test with another embedding model, the 20 records closest to a question were
nearly always (97%) still among the 50 closest after this compression.
"""
import base64, bisect, gzip, hashlib, json, re

MODEL = "@cf/baai/bge-small-en-v1.5:cls"   # embed.js reports the same; a mismatch switches meaning search off
DIMS = 384
LEVELS = 4                                 # two bits a dimension
MAX_CHARS = 1000                           # the model reads 512 tokens at most
FILE = "vectors.bin"


def _clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def record_texts(rows, english, pico):
    """{record id: text to embed}: the medicine, the therapy area, and the indication in
    English where a reliable translation exists (else as published), with G-BA's
    patient subgroups. The comparator is left out: PICO screening matches it by rule."""
    out = {}
    for r in rows:
        parts = [_clean(r.get("inn"))]
        topic = _clean(r.get("topic"))
        if topic:
            parts.append(topic)
        parts.append(_clean(english.get(r["id"]) or r.get("summary") or r.get("terms")))
        seen = set()
        for g in (pico.get(r["id"]) or [None, None, []])[2]:
            population = _clean(g[2] or g[1])
            if population and population.lower() not in seen:
                seen.add(population.lower())
                parts.append(population)
        text = ". ".join(p for p in parts if p)
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS].rsplit(" ", 1)[0]
        out[r["id"]] = text
    return out


def published(folder):
    """The record texts of a published site's data folder."""
    load = lambda name: json.loads(gzip.decompress((folder / f"{name}.bin").read_bytes()))
    return record_texts(load("catalog")["rows"], load("english"), load("pico"))


def key(text):
    """Short fingerprint of a record's text: a changed text needs a new vector."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def fit(vectors):
    """Per dimension, the three cut points between quarters of the records' values, and
    the mean value of each quarter (what its code stands for)."""
    if not vectors:
        raise ValueError("no vectors to fit")
    cuts, levels = [], []
    for d in range(DIMS):
        col = sorted(v[d] for v in vectors)
        n = len(col)
        c = [col[min(n - 1, n * q // LEVELS)] for q in range(1, LEVELS)]
        # a value goes to the quarter numbered by how many cut points lie below it
        edges = [0, *(bisect.bisect_right(col, t) for t in c), n]
        mean = []
        for lo, hi, t in zip(edges, edges[1:], [c[0], *c]):
            mean.append(round(sum(col[lo:hi]) / (hi - lo), 5) if hi > lo else round(t, 5))
        cuts.append([round(t, 6) for t in c])
        levels.append(mean)
    return cuts, levels


def encode(vector, cuts):
    """Two bits a dimension, four dimensions a byte, the first in the lowest bits."""
    if len(vector) != DIMS:
        raise ValueError(f"expected {DIMS} dimensions, got {len(vector)}")
    out = bytearray(DIMS // 4)
    for i, x in enumerate(vector):
        out[i >> 2] |= bisect.bisect_left(cuts[i], x) << ((i & 3) * 2)
    return bytes(out)


def read(path):
    """The vectors file as {'cuts', 'levels', 'records': {id: (text key, codes)}}, or None
    if there is none or it was made with another model."""
    try:
        obj = json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, ValueError):
        return None
    if obj.get("model") != MODEL or obj.get("dims") != DIMS or obj.get("bits") != 2:
        return None
    codes, step = base64.b64decode(obj["codes"]), DIMS // 4
    records = {i: (k, codes[n * step:(n + 1) * step]) for n, (i, k) in enumerate(zip(obj["ids"], obj["keys"]))}
    return {"cuts": obj["cuts"], "levels": obj["levels"], "records": records}


def write(path, cuts, levels, records, texts):
    """Write the vectors of the records in `texts` whose text has not changed since it was
    embedded, in `texts` order; returns how many records have one."""
    ids = [i for i in texts if i in records and records[i][0] == key(texts[i])]
    obj = {"model": MODEL, "dims": DIMS, "bits": 2, "cuts": cuts, "levels": levels,
           "ids": ids, "keys": [records[i][0] for i in ids],
           "codes": base64.b64encode(b"".join(records[i][1] for i in ids)).decode("ascii")}
    path.write_bytes(gzip.compress(json.dumps(obj, separators=(",", ":")).encode("utf-8"), mtime=0))
    return len(ids)
