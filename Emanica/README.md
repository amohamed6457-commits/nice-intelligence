# Emanica Access database

## In the nice-intelligence repo

Emanica replaces the Streamlit app in two parts:

| Folder | What it is | Who sees it |
| --- | --- | --- |
| `emanica/` | The database manager (edit records, change history, SQL queries, backups) and the local Explorer, run with `run.py` | You, on your computer |
| `site/` | The public Explorer: static files in `site/public`, plus the sign-in functions in `site/functions`, deployed by Cloudflare Pages | Anyone with the link, after signing in |

**The database stays out of the repo and out of OneDrive.** `emanica.db` is 163 MB (over GitHub's 100 MB limit), holds the locked NICE rows, and a synced folder can corrupt an open SQLite file. Keep `emanica.db` and `clinical.sqlite` together in `C:\Users\<you>\Emanica-data`. The launchers use that folder when it exists; `.gitignore` keeps database files out of git either way.

Everyday commands, run from the repo folder (on Windows `py -3`; elsewhere `python3`):

```powershell
emanica\Start-Windows.bat                     # open the manager and local Explorer
py -3 emanica\tools\sync_has_econ.py --db "$HOME\Emanica-data\emanica.db" --out "$HOME\Emanica-data\emanica-synced.db"
py -3 emanica\tools\publish_site.py           # rebuild site\public from the database
py -3 emanica\tools\build_vocabulary.py       # after changing app3_features\shared_helpers\hta_search_terms.py
```

- **`sync_has_econ.py`** brings the HAS CEESP economics in the database up to date with `has_econ_handcoded.json` and `has_econ_platform.json.gz`, using the Streamlit panel's rules: hand-coded opinions first, confirmed records in the tables, unconfirmed ones under review, repeats shown once. It writes a new file and never touches the working database. Stop the server, rename the old file (keep it as a backup) and rename the new one to `emanica.db`. If you have edited HAS economic records in the manager, it lists them and stops unless you pass `--force`.
- **`locate_committee_quotes.py`** finds, for every sentence of committee wording the Explorer quotes (the HAS SMR and ASMR reasoning and opinion summary, the G-BA's grounds), the page of the committee's own PDF it stands on: the Transparency Committee opinion from has-sante.fr, the Tragende Gründe from g-ba.de (never an IQWiG report, a transcript, a summary or an English version). The wording comes from the agencies' web pages; a reader who checks a quote should land on the page of the document that says it. Matching ignores layout (line breaks, hyphenation, ligatures), finds sentences that run over a page break or carry a footnote number from their first and last words, and places nothing on a page it was not found on. A sentence worded slightly differently from the PDF is placed only when nearly all of it stands on the page in its own order and close together, with every number and every drug or product name it contains; a page with a similar sentence about another population, dose or medicine is not taken. The same goes for a verdict: a quote's level of benefit (important, modéré, insuffisant, ASMR I to V; gering, beträchtlich, kein Zusatznutzen), its certainty (Anhaltspunkt, Hinweis, Beleg) and favourable or not must stand in the stretch found or within a few words of it, and a stretch that adds "kein", "ohne", "défavorable" or "pas de progrès" where the quote has none of them is not taken. Words that decide who a quote is about must stand in the stretch itself, not just near it: ohne or mit, nicht, kein; Wildtyp or Mutation; positif or négatif; éligibles, inéligibles or non éligibles; adjuvant or néoadjuvant; première or deuxième ligne, Erstlinie; hebdomadaire or quotidienne. A page about the opposite group is not taken, even when it is worded closer to the quote than the right one. Letters leave out signs, so the page text kept also records where a bound (<, ≤, >, ≥) stands before a number and where a + or − closes a marker's name (HER2−, RH+, Ph+): a quote about a TPS < 50 % is not placed on the page about TPS ≥ 50 %, nor HR+ on HR−. A quote with such a sign that stands on more than one page goes to a page that shows the same sign; if none does (the sign could not be read), it is left without a page rather than risk the wrong group. An early-access quote (granted, renewed, refused, withdrawn) is not placed beside a different decision ("withdrawn" never lands on the Collège's "est octroyée"), and goes first to a page that states its decision (the Collège's article, the Commission's opinion), to a "considérant" only when no such page has it. Headings and notes the agency's web page adds to its summary ("L'essentiel", "Quel progrès ?", "Quelle place dans la stratégie thérapeutique ?", links, early-access status) are not committee wording: they are neither looked for nor shown as quotes. ANSM opinions and summary files are never used as the source. It also places the method excerpts the Search explorer shows (indirect comparisons, MAIC, NMA) that the trial supplement could not tie to a named document, searching the CEESP economic opinion last; an excerpt it cannot place keeps no link rather than the record page. Every page number comes from the document at the address the Explorer links, downloaded afresh, never from an older saved copy. Results go into the tables `quote_pages` and `quote_documents`; page text is kept, letters and those signs only, in `quote_cache` beside the database, and the PDFs are deleted after reading. Page text kept by an earlier version has no signs: a document is read again when a quote with a sign stands on more than one of its pages. It can be stopped and run again; finished records are skipped. Try `--ids CT-21546,D-1227` first, then `--since 2015`, then everything (about 11,500 records; downloads are paced, so allow an evening). Install PyMuPDF first for speed (`py -3 -m pip install pymupdf`); pypdf or pdfplumber also work. `quote_locator_report.csv` beside the database lists every sentence still not placed, from every run so far, with the reason (not on any page; no PDF indexed; or the document could not be read, and why, for example `HTTP 403`), the page holding most of it and how much. File names with accents or spaces are requested as a browser would, and a record that hits an unforeseen error is skipped and tried again on the next run rather than stopping it. To read records again after a change, add `--recheck`: it uses the page text already saved and downloads only what is missing, or a document whose signs it needs. `--sample 200` writes `quote_check_sample.csv`: random placements made across a page break or with wording differences, each with the page text around it (its signs shown where they stand: tpsvon≥50), for checking by eye. Accuracy, reviewed row by row against the page text: five random samples of 200 placements made with wording differences or across a page break (where mistakes are likeliest; word-for-word placements were not sampled) were compared with the page text. The share on a wrong page fell from about 4% in the first sample to 0.5% (1 of 200) in each of the last two. The last error was a quote about one patient group placed on the page about a group described in the same words apart from a sign (TPS < 50 % against TPS ≥ 50 %). This version keeps those signs (see above); placements made by an earlier version keep that risk until the locator is run again with `--recheck`. Publish again afterwards: each quote then links "Opinion, p. 12" (or "Tragende Gründe, p. 3"), opening the PDF at that page; a sentence not found links the document with "page not located"; a record page is never given as the source of a quote.
- **`import_evidence.py`** loads the evidence read from the pilot sources' own PDFs (the Emanica-Europe engine's Claude batch step, `Emanica-evidence-final.csv`) into the table `market_evidence`: see "Evidence from the documents" below.
- **`publish_site.py`** writes the public Explorer: the Explorer's page, scripts and styles, marked as the static public version, and the G-BA and HAS data snapshot. The newer sources, with their evidence, go out only encrypted, for pilot access (`site_access.py`). An encrypted file whose content has not changed comes out byte for byte the same, so a publish adds to the repository only the parts that changed. NICE and the database manager stay out. It refuses to publish if the catalogue holds anything but G-BA and HAS, or if the data links to IQWiG or NICE. Commit `site/public` and push; Cloudflare Pages deploys it. See `site/README.md`.
- **`build_vocabulary.py`** copies the Streamlit app's condition vocabulary (English, German and French wording for 93 conditions) into `web/vocabulary.js`, so an English search finds the French and German records.
- `tools/connect_streamlit.py` predates the split of `app3.py` and no longer applies to it.

The public Explorer differs from the local one in four ways: it asks visitors who they are before opening (`web/gate.js`, the counterpart of `visitor_gate.py`); it reads record details from the published snapshot instead of the database; it names the signed-in visitor rather than your workspace; and it has no link to the database manager.

### The pilot sources

Database version 2 adds 4,489 records from Spain (AEMPS clinical reports; Ministry of Health funding reports and provisional CIPM agreements), Italy (AIFA innovation assessments), the Netherlands (ZIN advice) and Belgium (INAMI-RIZIV access decisions and reimbursement paragraphs, with 25,574 price lines). `MARKETS.md` describes each source, its dates and its limits; `DATA-MAP.md` the tables and views.

**Upgrade your database once.** Close the Emanica window, then from the repo folder, with the Emanica-Europe package's zip wherever you saved it:

```powershell
py -3 Emanica\tools\upgrade_database.py --europe "$HOME\Downloads\Emanica-Europe.zip"
```

It only reads your current database. It writes an upgraded copy, with the new records added by the package's own `expand.py` (every edit and all 15,204 original rows are kept) and the HAS economics brought up to date (`sync_has_econ.py`), and puts it at `Emanica-data\emanica.db` in your home folder, outside OneDrive, where `Start-Windows.bat` looks first. An older database there is kept beside it as `emanica-v1-backup-<date>.db`; one elsewhere (such as the repo folder) is left as it was. If Windows will not let go of the old file at that last step, the copy waits as `emanica-v2-ready.db`: restart, then run the same tool with `--finish`. The package's records (`tools/markets.json.gz`) stay out of git: they are for pilot access only. This code needs version 2 or 3: `run.py` says so if it finds the old one.

**Version 3: Poland, Portugal and Denmark.** Database version 3 adds 2,506 records: AOTMiT recommendations and Transparency Council positions (Poland, 1,003; advisory), INFARMED funding decisions (Portugal, 1,054) and Medicinrådet recommendations (Denmark, 449). The Emanica-Europe package's `tools/add_three_markets.py` writes them into a new copy of a version 2 database and keeps everything else (`NEW-MARKETS.md` in the package describes them). Its bundle (`tools/markets-2026-12-30.json.gz`) stays out of git, like the version 2 records.

### Evidence from the documents

The Emanica-Europe engine (`Engine/claude_batch.py`, see `CLAUDE-BATCH.md` in the package) has Claude read each pilot record's own PDFs through the Message Batches API and return the decision and the evidence: populations, comparators, trials, efficacy and safety results, ratings, ICERs, thresholds, budget impact, prices, agreements, conditions and uncertainties. Every item quotes the page it comes from, in the document's language, with a short English rendering. An automatic check keeps an item only if its quote stands on the cited page (or is moved to the page it stands on) and every figure it reports is in the quote, with the right sign and currency; the items it flags go to review, with those Claude marked as unsure and different values for the same thing in one document. The final CSV marks each row verified by the checks, accepted, corrected or removed in review, or a gap (something the document was expected to hold but did not).

```powershell
py -3 Emanica\tools\import_evidence.py --db "$HOME\Emanica-data\emanica.db" --csv "$HOME\Emanica-data\Emanica-evidence-final.csv"
py -3 Emanica\tools\publish_site.py --db "$HOME\Emanica-data\emanica.db"
```

`import_evidence.py` keeps the usable rows (verified, accepted, corrected) of the pilot agencies' records the database holds, with documents on the agency's own site only, and replaces what an earlier import put there; it refuses NICE. A corrected row keeps the reviewer's note, which the Explorer shows first, since its quote is the one first read. Locally the Explorer then shows the evidence at once; on the public site it travels inside the encrypted pilot files. Each pilot record shows the decision the documents state, then its evidence by field, each item with its page (the PDF opens there), how it was checked, and the original wording; its Economics tab the ICERs, thresholds, budget impact, prices and agreements; each list downloads as CSV. The reasons view quotes the decision, benefit rating, uncertainties and conditions; the **Document evidence** filter and the economic and clinical evidence switches find records by what their documents hold; and the English populations and indications make an English search find Polish, Portuguese and Danish records. PICO screening does not use this evidence yet.

Locally, nothing changes for NICE (still locked in the Explorer), and the new sources are open everywhere: the agency switches, a **Record type** filter, record dates with their basis (advice, publication, register date and so on), evidence and source tabs, Belgian prices (with a CSV of the lines), compare, exports, PICO screening and Screen a list. The database manager edits them too. Claude and meaning search never receive them: only G-BA and HAS text goes there.

On the public site they are for **pilot access**: see `site/README.md`.

### English

Each G-BA and HAS record has an Original | English switch, one setting per agency, remembered in the browser, like the language switches in the Streamlit sidebar. The English comes from `translations.json` at the repo root (set `EMANICA_TRANSLATIONS` to use another file); `publish_site.py` writes it beside each record part as `data/en<n>.bin`, so a visitor downloads it only after switching to English. The original stays the record: exports, list-screening reports and page links use it, the record's folds keep the original wording, and quotes shown in English are labelled as machine translation.

`explorer.reliable()` keeps a translation off screen when it is the original handed back, still German or French, contains the model's own remarks, is in another script, or is far shorter or longer than its source; that text then shows in the original. `explorer.STOCK` covers stock wording under 40 characters, which `translate_passages.py` never sends for translation.

### PICO screening

The PICO screening page takes a question in your own words ("EGFR-mutated NSCLC, first line, vs platinum-based chemotherapy", in English, German or French) and runs it through four steps in `web/pico.js`:

1. **Read and expand.** The question is split into condition, broader condition, biomarker, line of therapy or prior treatment, stage, population, intervention and comparator. Conditions come from the Streamlit vocabulary (`conditionGroups` in `web/vocabulary.js`, written by `tools/build_vocabulary.py`) with their German and French wording; the other parts from the lists at the top of `pico.js`. Biomarkers ruled out in a record ('ohne EGFR-Mutation') do not count.
2. **Rank on two tracks** (three on the public site, with meaning search). Keywords (BM25 over every word of the record, its English translation and its G-BA subgroups) and concepts (each part of the question counted once, weighted by rarity), merged by reciprocal rank fusion with k = 60. Comparators and subgroups come from `data/pico.bin` (`explorer.pico_index`, written by `publish_site.py`).
3. **Eligibility and tiers** (`web/screening.js`, after the PICO remediation roadmap and the PICO precision guide). For each candidate:
   - the **medicine** is read from the record's substance field, with salts, hydrates, accents and brand names resolved (Piqray, Alpélisib and alpelisib are one medicine), and the combination partners its indication names. A question's regimen needs every required medicine ('alpelisib + fulvestrant'); '±' or 'with or without' makes one optional; the regimen's main medicine must be the one assessed, so a partner cannot stand in for it (methotrexate alone is not upadacitinib + methotrexate);
   - the record is split into **eligibility units**: each G-BA patient subgroup (a subgroup joining two populations with '; or' is two), or each indication of a record that lists several, so one indication's population cannot leak into another's;
   - merged condition groups are read as **leaves** (`LEAF_DATA` in `screening.js`, versioned as `LEAVES_VERSION`): plaque psoriasis, psoriatic arthritis and generalised pustular psoriasis; gastric, oesophageal and junction cancer; GIST and other sarcomas; hepatitis B and D; Alzheimer's and other dementias; atrial fibrillation and acute stroke; sickle cell disease and thalassaemia; the macular diseases; insomnia, narcolepsy and sleep apnoea; the forms of multiple sclerosis. Aliases are in English, German, French, Spanish, Italian and Dutch; whole phrases are read before generic words, negated or incidental mentions ('without psoriatic arthritis', 'as a comorbidity') do not count, and a generic mention ('psoriasis') is never proof of the leaf asked about. Units are split where the leaf or the age group changes;
   - each criterion the question names is checked in each unit, with a rule ID: R1 indication leaf, R2 age as an interval ('adults' [18, ∞), '6 bis < 18 Jahre' and '6 à moins de 18 ans' [6, 18), 'aged 12 years and older' [12, ∞), in six languages; an unstated age is unknown, never assumed), R3 severity (severe-only is narrower than moderate-to-severe, mild-only contradicts it), R4 LVEF range (HFrEF ≤ 40%, HFmrEF 41–49%, HFpEF ≥ 50%, 'FEVG ≤ 40 %'), R5 biomarkers (with French and German notation: RH+/HER2-), R6 line, R7 prior treatment (after a CDK4/6 inhibitor, after an anti-TNF; 'CDK4/6-naive'), R8 restrictions in the unit, R9 stage, R10 candidates for systemic therapy (after failure of systemic therapy is narrower), R11 background therapy, R12 intervention and R13 the agency comparator. Each is **✓ confirmed, ✗ contradicted, ≠ different or narrower, ? not stated**, with the source words it rests on and, for G-BA subgroups, the resolution page;
   - **hard gates** decide the tier of each unit: a contradiction of the population (R1 to R9) excludes it whatever its medicine; an indication not stated leaves it **Unresolved**; the same regimen is an **Exact match** when every criterion and the comparator are confirmed, else a **Direct candidate**; another medicine is **Contextual**. The record takes its best unit, so one eligible subgroup keeps a record whose other subgroups are excluded (they are flagged), and a record is **Excluded** only when every unit contradicts the question (hidden in the review list, kept in the export with the reason). Review flags (restrictions, presentation changes, a missing comparator and why) sit beside the tier.
4. **Evidence and reasons.** Each record gets a reason line, a population status and its rule trail. The agency comparator (the G-BA subgroup's appropriate comparator therapy, or the comparison the HAS Transparency Committee rated the ASMR against, read from `has_ratings` by `explorer.has_comparisons` with its source words), the CEESP economic comparator and the trial control arms (from the endpoint tables in `data/evidence*.bin`) are kept apart. Other 'par rapport à' passages of the HAS reasoning are listed as passages to verify, never used as the comparator; a presentation change ('par rapport à la présentation déjà inscrite') and an ASMR given within the treatment strategy are flagged, and every missing agency comparator gets a reason. Endpoints are reported as Matched, Indexed with no match or Not indexed; they never exclude a record. The workbook export has all of this, with "Reviewer override" columns, an "About this screening" sheet (the question as read, rules, tier counts, Claude calls and tokens, timing), a "Coverage" sheet (comparator and endpoint coverage per agency) and a "Missed records" sheet.

To benchmark the screening on your own checked questions, mark candidates Include or Exclude, list missed records, export each question, and run `py -3 Emanica\tools\score_pico_benchmark.py <folder>`: it reports exact-match precision, precision with direct candidates, recall (an Include on a contextual row counts as a relevant alternative, not a missed direct precedent, unless you override its tier), exclusion precision, contextual relevance, your tier overrides, false-positive criteria, the unresolved rate, citation availability, screening and review time and Claude tokens (and cost with `--price-in` and `--price-out`). That is your own check of the screening, not an external validation.

On the public site, two optional helpers join in (see `site/README.md`). Meaning search adds a third ranking by meaning, from vectors of each record's public text (`meaning.py`, `tools/build_vectors.py`); it reorders results and can bring in records close in meaning to a condition outside the vocabulary, as unresolved records only. Claude can read a question the rules cannot place, and check up to 10 unresolved records a search. The local Explorer uses the rules alone.

## The package as delivered

Open **START-HERE.txt** for the desktop launchers. The working file is `emanica.db`. The local database manager, local Explorer, SQL examples and backup command all use that file. The spreadsheet is no longer required at runtime.

## What was migrated

The supplied workbook is dated 7 November 2026. Its 15 sheets contributed 129,153 rows. This includes 15,204 appraisal rows, 41,890 document references, 15,731 German treatment cost rows, 17,214 HAS ratings and tables for prices, economic findings, passages, tags, coverage and other supporting information.

| Agency | Appraisal rows | Distinct IDs | Detailed economics |
| --- | ---: | ---: | ---: |
| NICE | 1,442 | 1,154 | 0 |
| G-BA | 1,392 | 1,392 | 896 |
| HAS | 12,370 | 12,370 | 141 |
| Total | 15,204 | 14,916 | 1,037 |

The existing Emanica Explorer also supplied 42,327 structured economic rows, including their headers, sources and review lines. The detailed tables retain the Explorer's selection of hand-coded and extracted data. Some overlap with the more general cost and evidence extracts. Do not add observations from different tables together without checking their meaning. A record in a review table requires review.

The database manager lets the owner maintain all three agencies. The local Explorer keeps the previous restriction on NICE. This package does not send appraisal data to an AI service. The public source links open external sites in your browser. The database contains links, page references and extracted text. It is not an archive of every original PDF.

## Daily maintenance

Use Appraisals to search by name, ID or indication. Narrow the results by agency, decision year and availability of detailed economics. Exact IDs take precedence over word matches. Ordinary words match prefixes across the indexed fields. Tables lets you search source titles, evidence passages, price records or individual cost tables. Some fields are in the originating language. Use the local Explorer for its English shortcuts, comparison tools, summaries, economic charts and screening.

Click a record and select the linked table for its supporting evidence. Use Edit to change fields. Record the source document and page in the reason. Add records from the relevant table. Create the parent appraisal first. A new pack link also requires an existing public price ID. To add a detailed economic assessment, create its HAS economic opinion or G-BA cost record header first. A new G-BA cost source should carry the resolution date used by its cost lines.

Stable keys are locked after insertion. A blank field means a missing value. Keep reported zeroes, price dates and published values intact. Store restrictions or redactions in the available status and note fields. The editor preserves reported figures and flags a reversed interval for review. A concurrent update to the same row is rejected until you reopen it. Change history records the before and after values for edits, a separate entry for additions and the reason given. To correct an edit, reopen the record and use its prior value with a fresh explanation.

Each table stores its own observations. Updating a reported pack price does not rewrite a historical model price, a separate published ICER, a source quote, an imported overview field or an editorial summary. Review related rows where appropriate. The database tracks these as separate data. The original Coverage, Enrichment log, import counts and snapshot dates describe the import. Use the live dashboard or the coverage_by_agency view for current totals.

## Querying and backup

The SQL queries tab runs a single read-only SELECT or WITH statement. Results display up to 500 rows, 3,000 characters per cell and a total size bound. Large queries time out. The supplied examples are also in queries.sql. A local SQLite client with FTS5 can open the same file for larger analyses. Enable foreign keys on every external connection. Normal additions and edits should go through the local manager. External changes may need a page refresh.

Use **Backups** to create a dated, checked copy. Store another copy on a separate protected drive. To restore, stop the server and all other database clients, preserve the current folder and then copy an intact backup into a fresh application folder as `emanica.db`. Run the launcher again. Never extract a fresh package over your working database.

The server listens only on the computer's loopback interface. It is intended for one trusted local user. Keep the working copy on a private local disk and avoid synchronising an open file. The database and backups are ordinary unencrypted SQLite files. Do not expose this local manager as a public server. Use a managed multi-user service if several people need simultaneous remote editing.

## Data structure

- `appraisal_refs` holds one ID per agency decision. `appraisals.row_id` distinguishes the individual drug and indication rows. The original sheet row is retained separately in `source_row`. Documents link once to the decision ID. Count documents before joining to multiple NICE rows.
- `search_catalog` unifies the identifying fields, decision, document count and economic coverage. `nice_appraisals`, `has_appraisals` and `gba_appraisals` keep the agency-specific columns.
- `has_public_prices` joins through `has_price_links`. Use `pack_prices` for the join, keeping the price date and timing alongside the amount.
- `ceesp_results` keeps model analyses and use labels with the opinion URL. `german_annual_costs` contains component rows as well as totals. Filter on the arm, resolution, population, period and line type before comparing.
- `import_log`, `section_map`, `metadata`, `import_issues` and `changes` describe provenance and corrections. See DATA-MAP.md for the table inventory.

The 154 cached Excel errors in the HAS Open_source column affect hyperlink labels. All 154 have underlying HTTPS URL values. Links use those fields. The migration checks their presence, not current website availability. Original formulas used for labels are represented by their cached values. Workbook formatting is not part of the database. The source record for D-256 carries two dates, which the database retains in one field. The manager's year filter matches either year. The Explorer keeps its existing first-date convention.

## Optional Streamlit integration

The included Explorer works without the old repository. To use the same database with your existing local Streamlit copy, place the extracted Emanica folder beside the nice-intelligence folder and run this from inside Emanica. On Windows, replace python3 with py -3.

```sh
python3 tools/connect_streamlit.py ../nice-intelligence/app3.py
cd ../nice-intelligence
python3 -m streamlit run app3_sqlite.py
```

The helper creates a separate entry point. It refuses to overwrite files and leaves the original app3.py alone. It expects the loading section in the inspected revision db94f00117674d67db1c10ae16c368e4461f3c69. The repository's existing dependencies, access controls and supplemental endpoint and panel files still apply. The adapter serves the 15 workbook datasets using SQLite. Independent JSON and Parquet specialist modules in the original Streamlit repository remain separate. Use the included local Explorer to see edits to the detailed economic tables directly. Set EMANICA_DB to an absolute path only if the database is moved. The original repository and hosted website have not been modified.

## Validation and optional deployment data

Run `python3 tools/check.py` on the delivered snapshot for local smoke tests. It creates a temporary database copy to test edits and needs roughly 170 MB of additional free space. It runs well-known fixture queries, so edited records can change expected results. All 15 sheets were checked against SQL readback by row, including the original row position, values and header mapping. The economic tables were compared against the existing Explorer. This checks migration fidelity, not the correctness of every agency extraction.

For a future refresh of the existing private Explorer, `python3 tools/build_snapshot.py ../private-data` writes a new data directory compatible with its static frontend. It excludes NICE. Review the generated information and source text before replacing the private deployment's data directory. The command never uploads data or changes the live site.

The one-time migration script is included for reproducibility. It needs openpyxl and the original private Explorer's economic index. It writes to a new database only. Do not rerun it for ongoing edits.

```sh
python3 tools/migrate.py SOURCE.xlsx ORIGINAL_INDEX_DIR NEW.db --asof 2026-11-07
```
## Full appraisal pages and Search explorer

Open Appraisals and double-click a row, or select Full page. For a worked example open CT-21546. Select a model to update the comparison, or select a German resolution, patient group, period and regimen. The comparison shows incremental costs, QALYs and life years alongside the treatment arms. It labels calculated differences and keeps ICERs as pair-level results. The endpoint section includes original-language findings and links. Table extraction and language matching can miss or misalign results. Check original documents before reuse.

Search explorer matches all filled fields. Leave them empty to start from the full three-year window ending on the snapshot date. Indication and population searches recognise selected English, German and French synonyms. Select a metric to see the contributing appraisals. Return to the list to inspect other cases or select records for Compare.

- HAS includes explicitly favourable reimbursement decisions only. A favourable reimbursement opinion does not imply that CEESP accepted the economic model. The retention filter is on by default. Turn it off to include unconfirmed extracted conclusions. Explicitly negative or invalidated cost-utility conclusions identified in the indexed notes stay outside the figures. Select Economic exclusions to investigate.
- G-BA counts established added benefit, including non-quantifiable and unspecified extent. Mixed decisions are in Other. The cost and endpoint counts describe evidence coverage. No German ICER or QALY is inferred from costs.
- ITC flags count appraisals that mention an indirect comparison. A mention may describe a limitation, rejection or method considered. Method counts overlap. A missing excerpt does not establish absence.
- Each metric uses a single unambiguous value per appraisal. The displayed ranges are historical observations. They do not define a committee rule or predict a future decision. The matching rules and coverage limitations are available under How matching and counts work.

### Files and upgrades

This release keeps the primary database schema unchanged. Preserve your working emanica.db if you have already made edits. Stop the old server, back it up, extract this release into a new folder, and replace only the fresh copy of emanica.db in the new folder with your prior working file. Keep clinical.sqlite from this release alongside it. Restart the new server. Refresh Explorer after changing the data.

The read-only clinical.sqlite supplement stores historical extracts from the project's G-BA and HAS endpoint files and method passage cache. The local server recalculates the other method mentions, comparator links, agency decisions, CEESP context and economics using emanica.db. The supplementary extraction snapshot is independent of manual corrections to the main database. Archive clinical.sqlite separately when moving to another device. SQL review can query clinical.endpoints and clinical.method_mentions. The latter contains only method extracts from the supplementary cache. German tables are preserved as JSON in payload. The full wording and field availability differ by document. The clinical index contains no NICE data.

Try the following local SQL query.

```sql
SELECT appraisal_id, document_page, endpoint, study, comparator, result
FROM clinical.endpoints
WHERE appraisal_id = 'CT-19944'
ORDER BY row_id
```
