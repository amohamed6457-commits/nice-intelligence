# European source guide

> From the Emanica-Europe package (compiled 23 December 2026). In this repository you upgrade your own
> database instead of using the package's: see README.md, "The pilot sources" (Poland, Portugal and Denmark: the package's NEW-MARKETS.md). Counts below are the
> package's and can differ slightly from an upgraded copy of your own database.

This release was compiled on 23 December 2026. Search the supplied `emanica.db` immediately after extraction. The original NICE, G-BA and HAS data retain the 7 November 2026 snapshot date.

## What the counts mean

| Source and SQL code | Included records | Record date | Scope |
| --- | ---: | --- | --- |
| Spain · AEMPS · `AEMPS` | 841 | Publication | 839 IPT and 2 IECC clinical reports |
| Spain · Ministry of Health · `MoH-ES` | 89 | Publication | Public reports on funding decisions |
| Spain · Ministry of Health · `MoH-ES` | 1,479 | Committee meeting | Selected provisional items from 73 CIPM meetings |
| Italy · AIFA · `AIFA` | 356 | Innovation start or Gazette | Innovation register by indication |
| Netherlands · Zorginstituut Nederland · `ZIN` | 402 | Dated advice | 154 specialist medicines (sluis) and 248 GVS entries |
| Belgium · INAMI-RIZIV · `INAMI-RIZIV` | 5 | Effective date | One early access, three rapid access and one cohort decision |
| Belgium · INAMI-RIZIV · `INAMI-RIZIV` | 1,317 | Register snapshot | Chapter IV and VIII reimbursement paragraphs |

The expansion adds **4,489 records**, **6,965 document references** and **25,574 linked Belgian price lines**. All 15,204 original appraisal rows remain. A document reference may be a report, a register, a specific page or a link repeated for several products. Counts of references, unique documents, appraisals and products differ.

## How to search

Search **Enhertu** in the database manager. Use the agency and record type selectors. The same medicine can have several indications, publication dates and stages of review. Click a row for its source details, linked documents or prices. Select **Open appraisal** to inspect it in Explorer. Use **Compare** with up to four records.

- Try `AEMPS-260401-B4C9C1` for a Spanish clinical report or `CIPM-275-07` for an example of a provisional proposal. Both concern Enhertu. Check their populations independently.
- Try `AIFA-14F51708E` and `ZIN-260922-D757A` to see the difference between a decision on innovation and Dutch advice on coverage.
- Try `BE-VIII-430208` for a Belgian paragraph. Under **Prices**, the outpatient and inpatient lines use different rates. Use the official PDF to review the full conditions.
- Choose **INAMI-RIZIV** and **Access decision** for temporary access records. Choose **Reimbursement listing** for conditions.
- The database manager includes all eight sources. The local Explorer shows 18,251 records and retains the NICE lock for search, comparisons, screening and exports. The lock concerns the Explorer interface. The local owner can read NICE in SQLite and the manager.

## What each source provides

### Spain

The [AEMPS index](https://www.aemps.gob.es/medicamentos-de-uso-humano/evaluacion-de-tecnologias-sanitarias/informes-de-posicionamiento-terapeutico/) supplies clinical report metadata, indications, version and source links. Four general guidance entries were excluded. For 308 records, a separate link points to a conclusion page listed in the table of contents. Check printed pagination. A clinical report alone does not establish reimbursement.

The Ministry publishes [public funding reports](https://www.sanidad.gob.es/areas/farmacia/precios/comisionInteministerial/informesPublicos/home.htm) and [CIPM meeting agreements](https://www.sanidad.gob.es/areas/farmacia/precios/comisionInteministerial/acuerdosNotasInformativas/). Use `spain_funding` for the 89 reports in this release. Their indication previews can omit restrictions. Check the original wording. Use `spain_proposals` for provisional items on new medicines, new indications and representations. A positive, mixed or negative proposal describes the meeting item. Confirm any later resolution before reporting a funding outcome. The same product can reappear.

CIPM coverage is selective. The import excludes supply changes, uncertain table boundaries and blocks where direction could not be reconciled. Meeting 222 was excluded because its headings did not consistently align with the medicine tables. The index stores topic and pricing signals where detected. A keyword can occur in a caveat. The heading, numbered page and linked document are the basis for manual review.

### Italy

The [AIFA register of 30 November 2026](https://www.aifa.gov.it/documents/20142/3329101/Farmaci_innovativi_30.11.2026.ods) supplies 59 positive entries including eight labelled conditional, 155 negative innovation assessments, 14 entries from the non-reimbursed sheet and 128 archived entries. A declined innovation designation alone does not establish a refusal of reimbursement. Archived status describes the register sheet. For two entries with incomplete dates the record date remains blank.

The import includes 166 short source excerpts. Where the overall judgement was identifiable, the extraction captures therapeutic need, added value and evidence quality in Italian. There are 48 candidate comparator fields. Check the exact GRADE question and indication before use. The source locator includes the register sheet and row. For entries without a confirmed direct report, the main link opens the register and the documents table can include the original report link.

### Netherlands

ZIN advises the Dutch minister. The indexed set combines the [specialist medicines overview](https://www.zorginstituutnederland.nl/wat-wij-doen/programmas-en-samenwerkingsverbanden/horizonscan-geneesmiddelen/sluis-voor-dure-geneesmiddelen/overzicht-sluismiddelen-waarover-het-zorginstituut-heeft-geadviseerd) with selected GVS advice pages. Every row links to its own page. Advice labels are extracted from the title or introductory text. “See advice” leaves the direction open. Later updates and ministerial decisions can differ. Some records have only a brief indication or a product name. See the linked page for complete wording.

### Belgium

All Belgian evidence comes from INAMI-RIZIV. The [unmet medical need index](https://www.inami.fgov.be/fr/themes/soins-de-sante-cout-et-remboursement/les-prestations-de-sante-que-vous-rembourse-votre-mutualite/medicaments/remboursement-d-un-medicament/besoin-medical-non-rencontre-unmet-medical-need) supplies five access decisions. The [CRM/CTG publications portal](https://webappsa.riziv-inami.fgov.be/ssp/Publications) blocked retrieval during compilation, so this release lacks the full committee appraisal archive. No KCE records were used.

The [1 December 2026 reimbursement file](https://www.inami.fgov.be/SiteCollectionDocuments/liste_specialites_20261201.xlsx) is linked by chapter and paragraph to [IV part 1](https://www.inami.fgov.be/SiteCollectionDocuments/liste_specialites_chapter4part1_20261201.pdf), [IV part 2](https://www.inami.fgov.be/SiteCollectionDocuments/liste_specialites_chapter4part2_20261201.pdf) and [VIII](https://www.inami.fgov.be/SiteCollectionDocuments/liste_specialites_chapter8b_20261201.pdf). The 1,201 IV and 116 VIII paragraphs describe conditions in force in that register. A paragraph can cover multiple brands, substances and presentations. French previews are partial. Five unmatched or removed references were excluded. Three bilingual paragraph-number conflicts are flagged.

The `be_reimbursement` view joins `be_prices` to conditions. It contains 3,363 distinct INAMI codes across 25,574 lines. Preserve leading zeroes when importing codes from CSV. Keep `appraisal_id`, `inami_code` and `delivery_code` together. Settings are public pharmacy (1), outpatient (2), inpatient (3) and care home (5). `public_eur`, `base_eur` and `r_base_eur` retain separate source fields. Amounts depend on the tariff unit, presentation and setting. Avoid interpreting them as annual treatment costs, net negotiated prices or patient copayments. The register date, price date and admission date have different meanings. Ingredient labels may use a unique ATC match where a direct code match was unavailable.

## Query and maintain

The **SQL queries** tab has 17 examples. The same queries are in `queries.sql`. Use `search_catalog` for all 19,693 records or `appraisal_catalog` for 16,897 records after removing provisional proposals and register listings. The latter still includes advice, access decisions and clinical publications. Neither view assigns a common benefit scale. For selected sources use `aemps_appraisals`, `ministry_appraisals`, `aifa_appraisals`, `zin_appraisals`, `inami_riziv_records` and `be_access_decisions`.

```sql
SELECT agency, record_kind, records, earliest, latest
FROM coverage_by_type
ORDER BY agency, record_kind;
```

Use `record_date` with `date_basis` for cross-source sorting. For new records enter the relevant underlying field.

| Date basis | Stored field |
| --- | --- |
| Advice or Decision | `decision_date` |
| Publication or Gazette | `publication_date` |
| Effective from, Meeting or Innovation starts | `procedure_start_date` |
| Register date | `price_snapshot_date` |

Use a unique ID beginning with `AEMPS-`, `MOH-`, `CIPM-`, `AIFA-`, `ZIN-` or `BE-`. The prefixed IDs are local identifiers. Use `source_locator`, published references and official URLs for citations. Provide the record type and the official HTTPS link. Belgian sources are restricted to INAMI-RIZIV domains in the manager. Use a parent of the form `BE-IV-30101` or `BE-VIII-430208` when adding a linked reimbursement line. The packaged import is a snapshot. New agency publications require a separate update.

## Bring forward edits from version 1

Skip this section when the uploaded copy is your latest version. The supplied database is ready to open.

If your existing local copy has additional edits, close both apps. Make a backup and extract the new ZIP into a fresh folder. Open a terminal inside the new Emanica folder. Replace the Windows source path below with the old file’s actual location.

```bat
py -3 tools\expand.py "C:\path\to\old\Emanica\emanica.db" "updated.db"
```

On macOS or Linux use `python3 tools/expand.py "/path/to/old/Emanica/emanica.db" "updated.db"`. The command reads the old database, copies it, applies the packaged records and writes a new version 2 database. It refuses to overwrite an existing destination. Allow approximately 500 MB of free space. No spreadsheet or network connection is needed.

After success, rename the newly extracted folder’s supplied `emanica.db` to `bundled.db` and rename `updated.db` to `emanica.db`. Keep your version 1 folder intact. Run the launcher and confirm a known edit under **Change history**. If you use `EMANICA_DB`, point it at the upgraded file.

## Verification and limits

`python3 tools/check.py` checks core searches, queries, edit history and backups. `python3 tools/check_markets.py` checks the release counts, new agency links, Belgian price joins, duplicate rejection and NICE exclusion. On Windows use `py -3` in place of `python3`. These tests use disposable copies for edits and assume the bundled snapshot counts.

A local check confirms database structure, reference integrity and approved hostnames. It cannot confirm that every remote document remains available. Source text, extracted dates, labels and topic matches have not been independently validated record by record. Check the linked original before relying on an interpretation. The full economic workups in this release remain specific to G-BA and HAS.
