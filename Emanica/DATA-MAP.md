# Database table inventory

## Version 2

See [MARKETS.md](MARKETS.md) for dates, record types and linked price definitions. The counts below describe the supplied release.

| Table or view | Rows |
| --- | ---: |
| `appraisals` | 19,693 |
| `search_catalog` | 19,693 |
| `coverage_by_agency` | 8 |
| `coverage_by_type` | 10 |
| `appraisal_catalog` | 16,897 |
| `aemps_appraisals` | 841 |
| `ministry_appraisals` | 1,568 |
| `spain_funding` | 89 |
| `spain_proposals` | 1,479 |
| `aifa_appraisals` | 356 |
| `zin_appraisals` | 402 |
| `inami_riziv_records` | 1,322 |
| `be_access_decisions` | 5 |
| `be_prices` | 25,574 |
| `be_reimbursement` | 25,574 |
| `documents` | 48,855 |

The remaining workbook and detailed economics counts describe the original import. New agency views include the columns of `appraisals` and `record_date`. The `spain_funding`, `spain_proposals` and `be_access_decisions` views use that layout. The `appraisal_catalog` view has the same fields as `search_catalog`.

## Additional fields and views

### `be_prices`

`row_id` · `source_row` · `appraisal_id` · `chapter` · `paragraph` · `inami_code` · `brand_name` · `presentation` · `generic_name` · `atc_code` · `manufacturer` · `delivery_code` · `category` · `refund_group` · `code_r` · `tariff_quantity` · `tariff_unit` · `pack_fr` · `public_eur` · `base_eur` · `r_base_eur` · `supplement_eur` · `price_date` · `cnk` · `admission_date` · `source_url`

### `be_reimbursement`

`row_id` · `source_row` · `appraisal_id` · `chapter` · `paragraph` · `inami_code` · `brand_name` · `presentation` · `generic_name` · `atc_code` · `manufacturer` · `delivery_code` · `category` · `refund_group` · `code_r` · `tariff_quantity` · `tariff_unit` · `pack_fr` · `public_eur` · `base_eur` · `r_base_eur` · `supplement_eur` · `price_date` · `cnk` · `admission_date` · `source_url` · `paragraph_preview` · `conditions_url` · `register_date` · `setting`

### `coverage_by_type`

`agency` · `record_kind` · `records` · `earliest` · `latest` · `source_links`

## Workbook data

| Sheet | Table | Rows |
| --- | --- | ---: |
| Sheet1 | `appraisals` | 1,442 |
| HAS_Recent | `appraisals` | 12,370 |
| G-BA_Recent | `appraisals` | 1,392 |
| Enrichment_Log | `enrichment_log` | 32 |
| Tag_Vocabulary | `tag_vocabulary` | 138 |
| Appraisal_Documents | `documents` | 41,890 |
| GBA_Subgroups | `gba_subgroups` | 1,752 |
| HAS_Ratings | `has_ratings` | 17,214 |
| HAS_Public_Prices | `has_public_prices` | 7,973 |
| HAS_Price_Links | `has_price_links` | 16,734 |
| Economic_Findings | `economic_findings` | 5,803 |
| HAS_Economic_Pages | `has_economic_pages` | 2,586 |
| GBA_Treatment_Costs | `gba_treatment_costs` | 15,731 |
| GBA_Decision_Passages | `gba_decision_passages` | 4,062 |
| Coverage | `coverage` | 34 |

## Detailed economics

| Agency | Table | Rows |
| --- | --- | ---: |
| G-BA | `gba_detail_annual` | 12,520 |
| G-BA | `gba_detail_consumption` | 1,002 |
| G-BA | `gba_detail_header` | 896 |
| G-BA | `gba_detail_packs` | 777 |
| G-BA | `gba_detail_populations` | 1,529 |
| G-BA | `gba_detail_preparation` | 2,488 |
| G-BA | `gba_detail_review` | 1,978 |
| G-BA | `gba_detail_services` | 1,037 |
| G-BA | `gba_detail_sources` | 901 |
| HAS | `has_detail_annual_cost` | 224 |
| HAS | `has_detail_budget_impact` | 1,559 |
| HAS | `has_detail_care_cost` | 3,952 |
| HAS | `has_detail_cost_by_arm` | 1,019 |
| HAS | `has_detail_cost_range` | 998 |
| HAS | `has_detail_dispensing_fee` | 87 |
| HAS | `has_detail_header` | 141 |
| HAS | `has_detail_icer` | 193 |
| HAS | `has_detail_model_result` | 1,178 |
| HAS | `has_detail_opinion` | 141 |
| HAS | `has_detail_pack_price` | 865 |
| HAS | `has_detail_pricing_review` | 2,464 |
| HAS | `has_detail_probability` | 349 |
| HAS | `has_detail_review` | 253 |
| HAS | `has_detail_scenario` | 4,607 |
| HAS | `has_detail_treatment_input` | 1,169 |

## Fields by table

Mixed columns preserve both text and numbers. Use double quotes for identifiers such as "group", "check" and "table".

### `appraisals`

`row_id` · `source_row` · `agency` · `appraisal_id` · `drug_name` · `generic_name` · `brand_name` · `indication` · `therapeutic_area` · `decision_raw` · `decision_simple` · `year` · `icer_lower` · `icer_upper` · `comparator` · `cancer_drugs_fund` · `rejection_reason` · `rejection_reasoning` · `rejection_patterns` · `appraisal_type` · `url` · `decision_reason_source_basis` · `committee_material_or_source_url` · `reasoning_verification` · `current_guidance_status` · `primary_reason_category` · `secondary_factors` · `detailed_reasoning` · `original_nice_comment` · `line_of_therapy` · `mechanism_of_action` · `biomarker` · `orphan_status` · `patient_population_size` · `comparator_type` · `tag_source_indication` · `tag_basis` · `restriction_type` · `restriction_note` · `high_cost_signal` · `high_cost_note` · `economic_evidence_source` · `economic_source_document_type` · `icer_evidence_note` · `brand_name_source` · `year_start` · `year_label` · `search_blob` · `evidence_terms_matched` · `evidence_match_sources` · `decision_date` · `publication_date` · `assessment_type` · `patient_population` · `smr_rating` · `asmr_rating` · `icer_lower_eur_per_qaly` · `icer_upper_eur_per_qaly` · `icer_status` · `decision_reasoning` · `current_status` · `official_source_url` · `public_document_count` · `methodology_note` · `publication_id` · `dossier_id` · `source_title` · `source_generic_name` · `title_generic_name` · `manufacturer` · `atc_codes` · `cip_codes` · `data_quality_note` · `public_pack_price_min_eur` · `public_pack_price_max_eur` · `priced_presentation_count` · `price_snapshot_date` · `price_basis` · `reported_icer_values_eur_qaly` · `economic_finding_count` · `economic_opinion_date` · `icer_source_url` · `icer_source_page` · `icer_time_horizon_years` · `proposed_price_status` · `open_source` · `comparator_therapy` · `added_benefit_assessment` · `icer_eur_per_qaly` · `procedure_id` · `dossier_number` · `procedure_status` · `procedure_start_date` · `scheduled_resolution` · `subgroup_count` · `ais_snapshot_date` · `source_detail_status` · `annual_cost_status` · `annual_treatment_cost_eur` · `assessed_annual_cost_rows` · `annual_cost_basis` · `resolution_source_url` · `patient_number_source_text` · `annual_cost_row_count` · `record_kind` · `date_basis` · `source_locator` · `therapeutic_need` · `evidence_grade` · `valid_until` · `source_excerpt_page`

### `ceesp_results`

`name`, `date`, `url`, `hand`, `row_id`, `source_row`, `appraisal_id`, `page`, `table`, `use`, `analysis`, `treatment_a`, `comparator_b`, `cost_a`, `cost_b`, `qaly_a`, `qaly_b`, `ly_a`, `ly_b`, `icer_qaly`, `notes`, `check`, `delta_cost`, `delta_qaly`, `delta_ly`, `icer_ly`, `quote`

### `coverage`

`row_id`, `source_row`, `topic`, `details`

### `coverage_by_agency`

`agency` · `rows` · `guidance_ids` · `detailed_rows` · `listings` · `provisional`

### `documents`

`row_id`, `source_row`, `institution`, `appraisal_id`, `document_type`, `document_title`, `date`, `source_url`, `notes`, `extraction_status`, `language`, `appraisal_date`, `open_source`

### `economic_findings`

`row_id`, `source_row`, `appraisal_id`, `institution`, `finding_type`, `value`, `unit`, `document_page`, `section`, `source_context`, `source_url`, `verification`, `open_source`

### `enrichment_log`

`row_id`, `source_row`, `area`, `change`, `before`, `after`, `source_rule`, `notes`

### `gba_appraisals`

`appraisal_id`, `drug_name`, `generic_name`, `brand_name`, `indication`, `therapeutic_area`, `decision_raw`, `decision_simple`, `decision_date`, `publication_date`, `assessment_type`, `comparator_therapy`, `added_benefit_assessment`, `patient_population`, `ICER_EUR_per_QALY`, `ICER_status`, `decision_reasoning`, `official_source_url`, `public_document_count`, `methodology_note`, `procedure_id`, `dossier_number`, `procedure_status`, `procedure_start_date`, `scheduled_resolution`, `manufacturer`, `orphan_status`, `subgroup_count`, `AIS_snapshot_date`, `source_detail_status`, `annual_cost_status`, `annual_treatment_cost_EUR`, `assessed_annual_cost_rows`, `annual_cost_basis`, `resolution_source_url`, `patient_number_source_text`, `annual_cost_row_count`, `Open_source`, `evidence_terms_matched`, `evidence_match_sources`

### `gba_decision_passages`

`row_id`, `source_row`, `appraisal_id`, `section`, `part`, `document_page`, `source_text`, `resolution_date`, `source_url`, `open_source`

### `gba_detail_annual`

`row_id`, `source_row`, `appraisal_id`, `page`, `group`, `arm`, `option`, `period`, `line_type`, `item`, `low`, `high`, `status`, `note`, `resolution`, `line_id`, `quote`, `check`

### `gba_detail_consumption`

`row_id`, `source_row`, `appraisal_id`, `page`, `group`, `arm`, `treatment`, `period`, `dose`, `frequency`, `days_low`, `days_high`, `qty_low`, `qty_high`, `unit`, `note`, `resolution`, `quote`, `check`

### `gba_detail_header`

`row_id`, `source_row`, `appraisal_id`, `medicine`, `price_date`, `decision_date`, `hand`

### `gba_detail_packs`

`row_id`, `source_row`, `appraisal_id`, `page`, `group`, `arm`, `product`, `presentation`, `basis`, `before`, `note`, `resolution`, `rebate_130`, `after`, `check`, `rebate_130a`, `quote`

### `gba_detail_populations`

`row_id`, `source_row`, `appraisal_id`, `page`, `group`, `population`, `patients_low`, `patients_high`, `count_basis`, `comparator`, `benefit`, `decision_page`, `resolution`, `certainty`, `note`, `quote`, `check`

### `gba_detail_preparation`

`row_id`, `source_row`, `appraisal_id`, `page`, `group`, `arm`, `phase`, `drug`, `service`, `unit_price`, `per_cycle`, `count_low`, `count_high`, `low`, `high`, `resolution`, `note`, `quote`, `check`

### `gba_detail_review`

`row_id`, `source_row`, `appraisal_id`, `page`, `area`, `finding`, `use`, `resolution`, `check`, `quote`

### `gba_detail_services`

`row_id`, `source_row`, `appraisal_id`, `page`, `group`, `arm`, `therapy`, `service`, `frequency`, `qty_low`, `qty_high`, `note`, `resolution`, `code`, `unit_price`, `low`, `high`, `quote`, `check`

### `gba_detail_sources`

`row_id`, `source_row`, `appraisal_id`, `page`, `link_type`, `role`, `resolution`, `language`, `pages`, `cost_pages`, `patient_page`, `price_date`, `price_basis`, `note`, `url`

### `gba_subgroups`

`row_id`, `source_row`, `appraisal_id`, `subgroup_id`, `generic_name`, `brand_name`, `decision_date`, `expiry_date`, `licensed_indication`, `appraised_indication`, `patient_subgroup`, `comparator_therapy`, `benefit_comparator`, `benefit_extent_raw`, `benefit_extent`, `certainty_raw`, `benefit_conclusion`, `mortality`, `morbidity`, `quality_of_life`, `adverse_events`, `committee_reasoning`, `quality_assured_use`, `additional_data_requirement`, `combination_therapy`, `atc_codes`, `pzn_codes`, `icd_codes`, `orphan_status`, `dossier_number`, `official_source_url`, `ais_snapshot_date`

### `gba_treatment_costs`

`row_id`, `source_row`, `appraisal_id`, `table_block`, `therapy_role`, `therapy_label`, `annual_cost_lower_eur`, `annual_cost_upper_eur`, `unit`, `document_page`, `resolution_date`, `source_line`, `source_context`, `source_url`, `verification`, `open_source`

### `german_annual_costs`

`medicine`, `hand`, `row_id`, `source_row`, `appraisal_id`, `page`, `group`, `arm`, `option`, `period`, `line_type`, `item`, `low`, `high`, `status`, `note`, `resolution`, `line_id`, `quote`, `check`

### `has_appraisals`

`appraisal_id`, `drug_name`, `generic_name`, `brand_name`, `indication`, `therapeutic_area`, `decision_raw`, `decision_simple`, `decision_date`, `publication_date`, `assessment_type`, `comparator`, `patient_population`, `SMR_rating`, `ASMR_rating`, `ICER_lower_EUR_per_QALY`, `ICER_upper_EUR_per_QALY`, `ICER_status`, `decision_reasoning`, `current_status`, `official_source_url`, `public_document_count`, `methodology_note`, `publication_id`, `dossier_id`, `source_title`, `source_generic_name`, `title_generic_name`, `manufacturer`, `ATC_codes`, `CIP_codes`, `data_quality_note`, `public_pack_price_min_EUR`, `public_pack_price_max_EUR`, `priced_presentation_count`, `price_snapshot_date`, `price_basis`, `reported_ICER_values_EUR_QALY`, `economic_finding_count`, `economic_opinion_date`, `ICER_source_url`, `ICER_source_page`, `ICER_time_horizon_years`, `proposed_price_status`, `Open_source`, `evidence_terms_matched`, `evidence_match_sources`

### `has_detail_annual_cost`

`row_id`, `source_row`, `appraisal_id`, `page`, `treatment`, `cost_basis`, `status`, `notes`, `check`, `annual_eur`, `table`, `quote`

### `has_detail_budget_impact`

`row_id`, `source_row`, `appraisal_id`, `page`, `item`, `period`, `impact_eur`, `notes`, `check`, `without_eur`, `with_eur`, `table`, `quote`

### `has_detail_care_cost`

`row_id`, `source_row`, `appraisal_id`, `page`, `category`, `service`, `cost_basis`, `amount_eur`, `check`, `table`, `notes`, `quote`

### `has_detail_cost_by_arm`

`row_id`, `source_row`, `appraisal_id`, `page`, `table`, `category`, `treatment_a`, `comparator_b`, `notes`, `check`, `a_eur`, `b_eur`, `delta_eur`, `quote`

### `has_detail_cost_range`

`row_id`, `source_row`, `appraisal_id`, `page`, `item`, `input_basis`, `base_eur`, `low_eur`, `high_eur`, `icer_low`, `icer_high`, `notes`, `check`, `table`, `quote`

### `has_detail_dispensing_fee`

`row_id`, `source_row`, `appraisal_id`, `page`, `table`, `treatment`, `charge_basis`, `fee_1`, `fee_2`, `fee_3`, `total_eur`, `total_basis`, `notes`, `check`, `fee_4`, `quote`

### `has_detail_header`

`row_id`, `source_row`, `appraisal_id`, `name`, `date`, `url`, `hand`

### `has_detail_icer`

`row_id`, `source_row`, `appraisal_id`, `page`, `quote`, `population`, `comparator`, `icer`, `outcome_unit`, `notes`, `check`, `table`, `range_lower`, `range_upper`

### `has_detail_model_result`

`row_id`, `source_row`, `appraisal_id`, `page`, `table`, `use`, `analysis`, `treatment_a`, `comparator_b`, `cost_a`, `cost_b`, `qaly_a`, `qaly_b`, `ly_a`, `ly_b`, `icer_qaly`, `notes`, `check`, `delta_cost`, `delta_qaly`, `delta_ly`, `icer_ly`, `quote`

### `has_detail_opinion`

`row_id`, `source_row`, `appraisal_id`, `opinion_type`, `base_case_icers`, `reservation_level`, `icer_interpretable`, `price_used`, `model_type`, `time_horizon`, `perspective`, `discount_rate`, `notes`, `check`, `page`, `quote`

### `has_detail_pack_price`

`row_id`, `source_row`, `appraisal_id`, `page`, `treatment`, `presentation`, `ttc_eur`, `status`, `notes`, `check`, `table`, `with_fees_eur`, `ht_eur`, `quote`

### `has_detail_pricing_review`

`row_id`, `source_row`, `appraisal_id`, `page`, `issue`, `source_type`, `finding`, `implication`, `check`, `table`, `quote`

### `has_detail_probability`

`row_id`, `source_row`, `appraisal_id`, `page`, `strategy`, `statement`, `probability`, `threshold_eur`, `per_outcome`, `notes`, `check`, `quote`, `table`

### `has_detail_review`

`row_id`, `source_row`, `appraisal_id`, `kind`, `page`, `quote`, `issue`, `source_type`, `finding`, `implication`, `check`, `use`, `analysis`, `treatment_a`, `comparator_b`, `cost_b`, `delta_qaly`, `delta_ly`, `icer_qaly`, `icer_ly`, `notes`, `item`, `period`, `category`, `service`, `cost_basis`, `amount_eur`, `without_eur`, `with_eur`, `impact_eur`, `ly_a`, `ly_b`, `table`, `a_eur`, `cost_a`, `delta_cost`, `qaly_a`, `qaly_b`, `variable`, `scenario`, `result`, `result_unit`, `input_basis`, `icer_low`, `icer_high`, `low_eur`, `high_eur`, `base_eur`, `drug_or_regimen`, `unit_or_period`, `status`, `treatment`, `price_change`, `presentation`, `ht_eur`, `strategy`, `statement`, `probability`, `per_outcome`, `b_eur`, `annual_eur`, `delta_eur`

### `has_detail_scenario`

`row_id`, `source_row`, `appraisal_id`, `page`, `variable`, `scenario`, `result`, `result_unit`, `check`, `price_change`, `notes`, `table`, `quote`

### `has_detail_treatment_input`

`row_id`, `source_row`, `appraisal_id`, `page`, `table`, `drug_or_regimen`, `unit_or_period`, `amount_eur`, `status`, `notes`, `check`, `quote`

### `has_economic_pages`

`row_id`, `source_row`, `appraisal_id`, `document_page`, `section`, `source_text`, `source_url`, `extraction_note`, `open_source`

### `has_price_links`

`row_id`, `source_row`, `appraisal_id`, `price_id`, `cip13`, `match_basis`, `price_timing`

### `has_public_prices`

`row_id`, `source_row`, `price_id`, `cis`, `cip7`, `cip13`, `medicine_name`, `pack_description`, `administrative_status`, `marketing_status`, `hospital_approval`, `reimbursement_rate`, `medicine_price_eur`, `public_price_including_fee_eur`, `dispensing_fee_eur`, `reimbursement_details`, `price_snapshot_date`, `source_url`, `open_source`

### `has_ratings`

`row_id`, `source_row`, `appraisal_id`, `publication_id`, `rating_type`, `rating`, `reasoning`, `pairing_status`, `official_source_url`

### `nice_appraisals`

`appraisal_id`, `drug_name`, `generic_name`, `brand_name`, `indication`, `therapeutic_area`, `decision_raw`, `decision_simple`, `year`, `icer_lower`, `icer_upper`, `comparator`, `cancer_drugs_fund`, `rejection_reason`, `rejection_reasoning`, `rejection_patterns`, `appraisal_type`, `url`, `decision_reason_source_basis`, `committee_material_or_source_url`, `reasoning_verification`, `current_guidance_status`, `primary_reason_category`, `secondary_factors`, `detailed_reasoning`, `original_nice_comment`, `line_of_therapy`, `mechanism_of_action`, `biomarker`, `orphan_status`, `patient_population_size`, `comparator_type`, `tag_source_indication`, `tag_basis`, `restriction_type`, `restriction_note`, `high_cost_signal`, `high_cost_note`, `economic_evidence_source`, `economic_source_document_type`, `icer_evidence_note`, `brand_name_source`, `year_start`, `year_label`, `search_blob`, `evidence_terms_matched`, `evidence_match_sources`

### `pack_prices`

`appraisal_id`, `match_basis`, `price_timing`, `row_id`, `source_row`, `price_id`, `cis`, `cip7`, `cip13`, `medicine_name`, `pack_description`, `administrative_status`, `marketing_status`, `hospital_approval`, `reimbursement_rate`, `medicine_price_eur`, `public_price_including_fee_eur`, `dispensing_fee_eur`, `reimbursement_details`, `price_snapshot_date`, `source_url`, `open_source`

### `search_catalog`

`row_id` · `agency` · `appraisal_id` · `medicine` · `drug_name` · `brand_name` · `generic_name` · `indication` · `therapeutic_area` · `decision_simple` · `decision_date` · `decision_year` · `comparator` · `smr_rating` · `asmr_rating` · `source_url` · `documents` · `detailed` · `record_kind` · `assessment_type` · `publication_date` · `procedure_start_date` · `price_snapshot_date` · `date_basis` · `record_date` · `source_locator` · `atc_codes` · `procedure_id` · `dossier_id` · `publication_id` · `decision_reasoning` · `methodology_note` · `source_detail_status` · `data_quality_note`

### `tag_vocabulary`

`row_id`, `source_row`, `field`, `allowed_value`, `usage`, `notes`

