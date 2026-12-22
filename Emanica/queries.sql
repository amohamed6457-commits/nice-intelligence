-- Appraisals by agency
SELECT agency, rows, guidance_ids, detailed_rows
FROM coverage_by_agency
ORDER BY rows DESC;

-- Find a medicine across agencies
SELECT agency, appraisal_id, medicine, generic_name,
       decision_year, decision_simple, source_url
FROM search_catalog
WHERE row_id IN (
  SELECT rowid FROM appraisals_fts
  WHERE appraisals_fts MATCH 'abemaciclib*'
)
ORDER BY decision_year DESC, agency;

-- HAS model results and QALYs
SELECT appraisal_id, name, "use", analysis, treatment_a,
       comparator_b, cost_a, cost_b, qaly_a, qaly_b,
       delta_qaly, icer_qaly, page, "table", url
FROM ceesp_results
WHERE appraisal_id = 'CT-19944'
ORDER BY row_id;

-- German costs and comparators
SELECT appraisal_id, medicine, resolution, arm, "group",
       item, "option", period, low, high, page
FROM german_annual_costs
WHERE appraisal_id = 'D-490'
ORDER BY resolution, "group", arm, row_id;

-- Pack prices and statutory rebates
SELECT appraisal_id, resolution, arm, product, presentation,
       "before", rebate_130, rebate_130a, "after", page
FROM gba_detail_packs
WHERE appraisal_id = 'D-155'
ORDER BY page, arm, row_id;

-- HAS public prices by date
SELECT appraisal_id, medicine_name, pack_description,
       medicine_price_eur, public_price_including_fee_eur,
       dispensing_fee_eur, price_snapshot_date, price_timing,
       source_url
FROM pack_prices
WHERE appraisal_id = 'CT-392'
ORDER BY price_snapshot_date DESC;

-- Compare published decision passages
SELECT appraisal_id, section, document_page, source_text,
       source_url || '#page=' || document_page AS page_link
FROM gba_decision_passages
WHERE appraisal_id IN ('D-490','D-155')
ORDER BY appraisal_id, document_page, part;

-- Shared NICE references
SELECT appraisal_id, count(*) AS entries,
       group_concat(DISTINCT drug_name) AS medicines
FROM appraisals
WHERE agency = 'NICE'
GROUP BY appraisal_id
HAVING count(*) > 1
ORDER BY entries DESC;

-- Source-link exceptions
SELECT a.appraisal_id, a.brand_name, i.source_row, i.detail,
       a.official_source_url
FROM import_issues i
JOIN appraisals a ON a.source_row=i.source_row
WHERE a.agency='HAS' AND i.sheet='HAS_Recent'
ORDER BY i.source_row;
