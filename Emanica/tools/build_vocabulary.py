"""Write web/vocabulary.js from the Streamlit app's condition vocabulary.

hta_search_terms.CONDITION_TERMS lists, for each condition, the English phrases a
user types and the English, German and French wording the records use. The
Explorer's own list is shorter, so this adds the rest: an English search then
finds 'dermatite atopique' and 'atopische Dermatitis' as Streamlit does. The
list is read as data (no import), so Streamlit need not be installed.

    py -3 emanica/tools/build_vocabulary.py
"""
import ast, json, pathlib, re, sys, unicodedata

HERE = pathlib.Path(__file__).resolve()
SOURCE = HERE.parents[2] / "app3_features" / "shared_helpers" / "hta_search_terms.py"
TARGET = HERE.parents[1] / "web" / "vocabulary.js"


def norm(value):
    """records.js norm(): lower case, no accents, ß as ss, œ as oe, other marks as spaces."""
    s = unicodedata.normalize("NFD", str(value).lower())
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("ß", "ss").replace("œ", "oe")
    return re.sub(r"[^a-z0-9+]+", " ", s).strip()


def condition_terms(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "CONDITION_TERMS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit(f"CONDITION_TERMS not found in {path}")


def main():
    source = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE
    entries = condition_terms(source)
    vocabulary = {}
    for entry in entries:
        # Regex terms (re:...) tell 'small cell' from 'non-small cell'; plain substring
        # matching cannot, so they are left to the Explorer's own entries. Very short
        # terms would match inside unrelated words.
        words = [norm(t) for lang in ("en", "de", "fr") for t in entry.get(lang, []) if not t.startswith("re:")]
        words = [w for w in dict.fromkeys(words) if len(w) >= 4]
        for trigger in entry.get("triggers", []):
            key = norm(trigger)
            if len(key) >= 3 and words:
                vocabulary.setdefault(key, [])
                vocabulary[key] = list(dict.fromkeys(vocabulary[key] + [w for w in words if w != key]))
    body = ",\n".join(f" {json.dumps(k, ensure_ascii=False)}:{json.dumps(v, ensure_ascii=False)}" for k, v in sorted(vocabulary.items()))
    # Whole conditions for PICO screening (web/pico.js): label, query triggers and record
    # wording in English, German and French. Short words are kept (pico.js matches them
    # as whole words) and regex terms keep their 're:' prefix.
    groups = []
    for entry in entries:
        words = [t if t.startswith("re:") else norm(t) for lang in ("en", "de", "fr") for t in entry.get(lang, [])]
        groups.append([entry["label"], list(dict.fromkeys(norm(t) for t in entry.get("triggers", []))), list(dict.fromkeys(w for w in words if w))])
    groups_body = ",\n".join(" " + json.dumps(g, ensure_ascii=False) for g in groups)
    TARGET.write_text(f"""'use strict';
// Condition vocabulary from the Streamlit app's hta_search_terms.py ({len(entries)} conditions,
// {len(vocabulary)} search phrases): an English search also finds the German and French
// wording of the records. Written by tools/build_vocabulary.py; do not edit by hand.
const conditionGroups=[
{groups_body}
];
(()=>{{
 const extra={{
{body}
 }};
 for(const [k,v] of Object.entries(extra))terms[k]=[...new Set([...(terms[k]||[]),...v])];
}})();
""", encoding="utf-8", newline="\n")
    print(f"Wrote {TARGET}: {len(vocabulary)} search phrases from {len(entries)} conditions.")


if __name__ == "__main__":
    main()
