# The public Emanica Explorer on Cloudflare Pages

`public/` is the whole site: the Explorer and its G-BA and HAS data snapshot. It is written by `emanica/tools/publish_site.py`; do not edit it by hand. `functions/` holds the small server functions: the sign-in gate, and the optional Claude and meaning-search helpers for PICO screening.

## One-time setup

1. **Create the project.** In the Cloudflare dashboard open Workers & Pages, create an application, choose Pages and connect to Git. Pick the `nice-intelligence` repository and use these build settings:
   - Production branch: `main`
   - Framework preset: None
   - Build command: leave empty
   - Build output directory: `public`
   - Root directory (advanced): `site`

   The project name sets the address, for example `emanica` gives `emanica.pages.dev`.
2. **Somewhere to keep sign-ins.** Under Workers & Pages, open KV and create a namespace, for example `emanica-visitors`. In the Pages project's settings, add a binding: type KV namespace, variable name `VISITORS`, the namespace you created.
3. **The admin key.** In the project's settings, under variables and secrets, add a secret named `ADMIN_KEY` with a long random value (in PowerShell, `[guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')`). It opens the sign-in list and signs the gate's timing token. Optionally add `VISITOR_WEBHOOK` with the same URL as in the Streamlit secrets, to receive each sign-in there too.
4. **Redeploy** the latest deployment so the binding and secret take effect.

## Who has signed in

Open `https://<your-project>.pages.dev/api/visitors?key=<ADMIN_KEY>` for a table, or add `&format=csv` for a file you can open in Excel. A wrong key answers "Not found". Sign-ins are kept in KV, so unlike the Streamlit log they survive every deploy.

## Search allowance

Each visitor gets 8 searches every 8 hours: 2 each in Appraisals, Search explorer, PICO screening and Screen a list, so a first visit tries all four. The 8 hours run from the first search. A visitor sees how many are left under their name in the sidebar; when a feature's 2 are used, a pop-up points to the features with searches left, and when all 8 are used, it says when they renew. Repeating a search already made in those 8 hours is free, and "Show my last search" brings the last results back, also after a reload. Filters, record pages and exports are not searches.

The numbers are at the top of `emanica/web/quota.js` (`FEATURES` and `HOURS`). The count is kept in the visitor's browser, so it is a fair-use limit, not a lock: clearing the browser's data resets it, and also signs the visitor out. The local Explorer on your PC has no limit.

## Claude in PICO screening (optional)

PICO screening works without this: the Explorer reads the question, expands it into German and French, checks each record's eligibility and gives every tier on its own. With a key, Claude is asked only for what the rules cannot settle (`functions/api/pico.js`): it reads a question whose condition the rules cannot place, and it checks **unresolved** records only, at most 10 a search. It answers from the record text it is given, quoting that text; a quote not found in the text is dropped and the record stays unresolved, and Claude never rates a record Exact. The review list and the export say whether Claude is set up, what it did, any error, and the calls and tokens it used. If Claude is not set up, unavailable or over its limit, the rules' tiers stand and unresolved records stay unresolved.

To switch it on: in the Pages project, **Settings > Variables and secrets > Add**, type **Secret**, name `ANTHROPIC_API_KEY`, value a new key from the Anthropic Console (not one that has been shared before). Redeploy. To switch it off, delete the secret and redeploy.

Optional variables: `PICO_MODEL` (default `claude-haiku-5-5`), `PICO_AI_PER_DAY` (Claude calls a day for the whole site, default 400) and `PICO_AI_PER_IP` (a day from one address, default 40). Most searches make no Claude call; a search with unresolved records makes one, of a few thousand input tokens. Answers are cached for 30 days in the `VISITORS` namespace (keys `pico:`, with the prompt version, so a changed prompt is asked afresh), with the daily counts (keys `ai:`); a repeated question costs nothing. Only G-BA and HAS text from the public site is sent; pilot records never are.

## Pilot access: Spain, Italy, the Netherlands, Belgium, Poland, Portugal and Denmark

The sources added in database versions 2 and 3 (AEMPS and the Spanish Ministry of Health, AIFA, ZIN, INAMI-RIZIV; AOTMiT, INFARMED, Medicinrådet; see `emanica/README.md`), with the evidence read from their own documents, are for pilot clients and annual subscribers. Visitors see them as locked agencies beside NICE. Opening one shows the offer: for pilot access and annual subscribers only, what it brings (all EU core markets, cost-effectiveness and clinical-effectiveness documents, influence over what is built next, tailoring to their needs) and **Book a 20-minute demo**.

The records are published only encrypted (AES-256-GCM, `public/data/vault-*.bin`). Your access password unwraps the key in the browser (`emanica/web/vault.js`); without a password the files cannot be read. The site never sees the password, and Cloudflare holds no copy of it.

**Set your own password** (once; needs `py -3 -m pip install cryptography`):

```powershell
py -3 emanica\tools\site_access.py add owner
py -3 emanica\tools\publish_site.py
git add -- Emanica site
git commit -m "Pilot access"
git push
```

It asks for the password twice (at least 12 characters; nothing is shown as you type) and keeps only a wrapped key, in `site-access.json` beside your database (never in the repo). On the site, open any locked agency, choose **Have an access password?**, enter it, and tick **Keep pilot access on this device** to stay unlocked there. Unlocked, the new sources join every view, and the search allowance no longer applies. **Lock pilot access** is under the workspace preferences (the cog beside your name).

**Pilot clients:** `site_access.py add "GMAS pilot"` gives a client their own password; publish and push. `site_access.py remove "GMAS pilot" --rotate` withdraws it at the next publish (`--rotate` also changes the data key, and asks for the passwords you keep). `site_access.py list` names them; `check` says whose a password is. A password is as strong as its length: use a passphrase of several words, and share it privately. Without any password, `publish_site.py` leaves the records out and the site shows only the locked agencies and the offer.

**Demo requests.** Without anything set, **Book a 20-minute demo** asks for the visitor's email (the sign-in gate does not keep it in the browser) and records the request: they appear at the top of `/api/visitors?key=<ADMIN_KEY>`, as CSV with `&format=csv&list=demo`, and go to `VISITOR_WEBHOOK` if set. To send people straight to a booking page instead, add a plain variable `DEMO_URL` (for example your Calendly link) under **Settings > Variables and secrets** and redeploy; clicks on it are recorded too.

## Meaning search in PICO screening (optional)

Without it, PICO screening matches a question on its words and on the conditions in its vocabulary. Meaning search adds a third ranking by meaning (`functions/api/embed.js`, Cloudflare Workers AI's `bge-small-en-v1.5`), so "hay fever" can find allergic rhinitis records and "shingles" can find herpes zoster vaccines. What it may do is limited:

- it reorders results, counting half as much as each of the other two rankings;
- when the condition is not in the vocabulary, up to 30 records closest in meaning to the condition's words come in as broader precedents, each marked "Close in meaning to the question … check the indication";
- it never makes a record an exact or partial match, and never removes one;
- it reads English questions only (German and French questions use the other two rankings, as before).

If it is not set up or does not answer, PICO screening works as before and says why.

To switch it on (about ten minutes, once):

1. In the Pages project, **Settings > Bindings > Add > Workers AI**, variable name `AI`. Save, then redeploy (Deployments, the latest one, **Retry deployment**).
2. On your PC, in the repository folder, embed the records. This sends each record's public text to your own site, 50 at a time, and takes a few minutes:
   ```powershell
   py -3 emanica\tools\build_vectors.py --site https://emanica.uk
   ```
   It needs the `ADMIN_KEY`, which Cloudflare never shows again. Unless you set it in the window first (`$env:ADMIN_KEY = "..."`), the tool looks in your browsers' history for the visitor-list address (`/api/visitors?key=...`), checks the key with the site and uses it without showing it. Add `--copy-key` to put it on the clipboard instead, for your password manager. If it finds none, it shows how to make a new one.
   It writes `public/data/vectors.bin` (about 1.3 MB, loaded only when someone uses PICO screening). If it stops part-way, run it again: it carries on.
3. Commit and push: `git add -- site`, commit, push.
4. Open `https://emanica.uk/#meaning-check`. It asks 16 questions twice, in the wording the rules know and in other words, and shows how much of the first result each rephrased question finds, with and without meaning search. These searches do not count towards the allowance.

After a later publish, `publish_site.py` keeps the vectors of records whose text has not changed and says how many are missing; run step 2 again to fill them in. Cost: embedding all 13,762 records is about one million tokens, under a fifth of Workers AI's free 10,000 daily neurons, and a question is about 30 tokens, so normal use stays within the free allowance. Only G-BA and HAS text already on the public site is sent, and Workers AI does not keep it.

To switch it off, delete the `AI` binding and redeploy.

## Updating the site

```powershell
py -3 emanica\tools\publish_site.py
py -3 emanica\tools\build_vectors.py --site https://emanica.uk   # only if meaning search is on and records were added
git add -- site\public
git commit -m "Publish the Explorer snapshot"
git push
```

Cloudflare Pages deploys each push to `main` within a minute or two.

## What the gate checks

A full name, and an organisation or an email (an organisation as well for a personal email), checked in the browser and again on the server. Only these stop a visitor, with a message saying what to add. A visitor is asked once per browser.

Signs of a bot never turn anyone away, because a password manager can fill the hidden field and autofill can send the form at once. They go in the **Flags** column of the visitor list instead: "hidden field filled", "sent in under 2 seconds" or "timing not verified". If the functions or the KV namespace are missing, the visitor is let in and the sign-in is not recorded.

To check the set-up, open `/api/visitor` on the site. It should show `"storage":true,"key":true`. If it shows `false` for storage, bind the KV namespace as `VISITORS`; for key, add the `ADMIN_KEY` secret; then redeploy. If the address shows the website instead, the project's root directory is not `site`.

The data files are public: anyone who finds `public/data` here or on the site can download them. The gate filters visitors to the tool; it does not protect the data. To keep the data private, make the GitHub repository private (Cloudflare Pages deploys from private repositories too).
