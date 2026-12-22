# The public Emanica Explorer on Cloudflare Pages

`public/` is the whole site: the Explorer and its G-BA and HAS data snapshot. It is written by `emanica/tools/publish_site.py`; do not edit it by hand. `functions/` holds the two small server functions behind the sign-in gate.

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

PICO screening works without this: the Explorer reads the question, expands it into German and French, ranks and explains the results on its own. With a key, Claude also reads each question and checks the top 30 results, adding a one-line reason to each (`functions/api/pico.js`). Claude can lower a record's match level but never raise it, and if Claude is unavailable or over its limit, the Explorer's own result stands.

To switch it on: in the Pages project, **Settings > Variables and secrets > Add**, type **Secret**, name `ANTHROPIC_API_KEY`, value a new key from the Anthropic Console (not one that has been shared before). Redeploy. To switch it off, delete the secret and redeploy.

Optional variables: `PICO_MODEL` (default `claude-haiku-5-5`), `PICO_AI_PER_DAY` (Claude calls a day for the whole site, default 400) and `PICO_AI_PER_IP` (a day from one address, default 40). A search makes two calls, of about 1,000 and 6,000 input tokens. Answers are cached for 30 days in the `VISITORS` namespace (keys `pico:`), with the daily counts (keys `ai:`), so a repeated question costs nothing. Only G-BA and HAS text from the public site is sent.

## Updating the site

```powershell
py -3 emanica\tools\publish_site.py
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
