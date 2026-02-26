# INF_Skill_Multiple_Pas

## Overview

Produces **`knw.fact_skill_multiple_pas`** — a Spark SQL fact table that identifies
students and enrolments associated with **more than one Purchasing Activity (PAS)**
within eligible programs (Stream Group ID 6 and 18).

---

## Files

| File | Purpose |
|------|---------|
| `INF_Skill_Multiple_Pas.py` | Main module — `GetKNWFactMultiplePasOld()` (baseline) + `GetKNWFactMultiplePas()` (new) |
| `test_INF_Skill_Multiple_Pas.py` | Regression/unit test suite comparing old vs new |

---

## Tech-lead requirement (INF_Skill_Multiple_Pas)

> Remove the `knw.dim` tables from LEFT JOIN and bring the MetaSK columns of those dims.
> Create the new fact table `knw.fact_skill_multiple_pas` with the above MetaSK columns
> + attributes from the `dta` tables.
> Replace `dta.skill_ivets_core_unit_of_competency` with `knw.dim_skill_subject`.

---

## What changed — `GetKNWFactMultiplePasOld` → `GetKNWFactMultiplePas`

### Dim-table LEFT JOINs removed

The following `knw.dim_*` tables were removed from the main CTE because they only
contributed **display/descriptive attributes**.  Their **MetaSK surrogate-key (FK)
columns are kept** in the SELECT list so the View / Gold layer can rehydrate them.

| Removed JOIN | MetaSK FK retained | Attributes removed (join in view) |
|----|----|----|
| `knw.dim_skill_legal_organisation LO` | `Meta_SK_Dim_Skill_Legal_Organisation` *(was already in SELECT)* | `Legal_Org_ID`, `Legal_Org_Name`, `Provider_Type` |
| `knw.dim_skill_region dsr` | `Meta_SK_Dim_Skill_Funding_Region` *(new in SELECT)* | `Region_Name` |
| `knw.dim_skill_qualification dsqr` | `Meta_SK_Dim_Skill_Qualification` *(new in SELECT)* | `Qualification_Name`, `Qualification_Type` |
| `knw.dim_skill_stream dstr` | `Meta_SK_Dim_Skill_Stream` *(new in SELECT)* | `Program_Type` |
| `knw.dim_skill_program sg` | `Meta_SK_Dim_Skill_Program` *(new in SELECT)* | `Stream_Group` (Program_Description) |
| `knw.dim_date cal` | `Meta_SK_Enrolled_Date` *(was already in SELECT)* | `Financial_Year` |

### Dim-table join replaced

| Old join | New join |
|----|----|
| `LEFT JOIN dta.skill_ivets_core_unit_of_competency uoc ON n120.subject_identifier = uoc.ntis_id AND uoc.MetaIsCurrent = 'Y' AND uoc.MetaIsDeleted = 'N'` | `LEFT JOIN knw.dim_skill_subject sub ON n120.subject_identifier = sub.UOC_Nat_Code` |
| `uoc.competency_name` → `Competency_Name` | `sub.Subject_Name` → `Competency_Name` — if this column is absent, run `DESCRIBE knw.dim_skill_subject` and substitute with the correct column (common alternatives: `sub.UOC_Description`, `sub.UOC_Name`) |

### Filter unchanged

`pas.Stream_Group_ID IN ('6', '18')` now reads directly from
`knw.dim_skill_purchasing_activity` (the same column that CTE 2 already uses),
so the `dim_skill_program sg` join can be dropped entirely without changing semantics.

### Granularity unchanged

The grain of the result set remains:  
**(Person_ID, Pas_ID, Enrolment_Reference_ID, Subject_Identifier)**

---

## Attributes removed from the fact (available in View via MetaSK FK)

These columns are **not** in `knw.fact_skill_multiple_pas`.  
Reconstruct them in `knw_vw.vw_fact_skill_multiple_pas` by joining the corresponding
dim table on the MetaSK FK column.

| Removed Attribute | Source dim table | Join key |
|----|----|----|
| `Financial_Year` | `knw.dim_date` | `Meta_SK_Enrolled_Date` |
| `Legal_Org_ID` | `knw.dim_skill_legal_organisation` | `Meta_SK_Dim_Skill_Legal_Organisation` |
| `Legal_Org_Name` | `knw.dim_skill_legal_organisation` | `Meta_SK_Dim_Skill_Legal_Organisation` |
| `Provider_Type` *(Is_Tafe derivation)* | `knw.dim_skill_legal_organisation` | `Meta_SK_Dim_Skill_Legal_Organisation` |
| `Region_Name` | `knw.dim_skill_region` | `Meta_SK_Dim_Skill_Funding_Region` |
| `Qualification_Name` | `knw.dim_skill_qualification` | `Meta_SK_Dim_Skill_Qualification` |
| `Qualification_Type` | `knw.dim_skill_qualification` | `Meta_SK_Dim_Skill_Qualification` |
| `Program_Type` *(stream description)* | `knw.dim_skill_stream` | `Meta_SK_Dim_Skill_Stream` |
| `Stream_Group` *(program description)* | `knw.dim_skill_program` | `Meta_SK_Dim_Skill_Program` |

---

## Skeleton view for the Gold layer

```sql
-- knw_vw.vw_fact_skill_multiple_pas
-- Rehydrates display attributes removed from the fact table.
CREATE OR REPLACE VIEW knw_vw.vw_fact_skill_multiple_pas AS
SELECT
    f.*,
    -- Financial year from dim_date
    cal.Financial_Year_Name              AS Financial_Year,
    -- Legal organisation attributes
    lo.Legal_Organisation_ID             AS Legal_Org_ID,
    lo.Legal_Organisation_Name           AS Legal_Org_Name,
    CASE lo.Is_Tafe
        WHEN 'Y' THEN 'TAFE'
        WHEN 'N' THEN 'Non-TAFE'
        ELSE 'Unknown/Not Stated'
    END                                  AS Provider_Type,
    -- Region
    dsr.Region_Name,
    -- Qualification
    UPPER(dsqr.Qualification)            AS Qualification_Name,
    UPPER(dsqr.Qualification_Type)       AS Qualification_Type,
    -- Program (stream group)
    sg.Program_Description               AS Stream_Group,
    -- Stream (program type)
    dstr.Description                     AS Program_Type
FROM knw.fact_skill_multiple_pas f
LEFT JOIN knw.dim_date cal
    ON f.Meta_SK_Enrolled_Date = cal.MetaSKDimDate
    AND cal.MetaIsCurrent = 'Y' AND cal.MetaIsDeleted = 'N'
LEFT JOIN knw.dim_skill_legal_organisation lo
    ON f.Meta_SK_Dim_Skill_Legal_Organisation = lo.MetaSKDimSkillLegalOrganisation
LEFT JOIN knw.dim_skill_region dsr
    ON f.Meta_SK_Dim_Skill_Funding_Region = dsr.MetaSKDimSkillRegion
LEFT JOIN knw.dim_skill_qualification dsqr
    ON f.Meta_SK_Dim_Skill_Qualification = dsqr.MetaSKDimSkillQualification
LEFT JOIN knw.dim_skill_program sg
    ON f.Meta_SK_Dim_Skill_Program = sg.MetaSKDimSkillProgram
LEFT JOIN knw.dim_skill_stream dstr
    ON f.Meta_SK_Dim_Skill_Stream = dstr.MetaSKDimSkillStream;
```

---

## Running the unit tests

In a Databricks notebook or Synapse Spark pool:

```python
# Step 1 — load the functions
%run ./INF_Skill_Multiple_Pas

# Step 2 — run the test suite
%run ./test_INF_Skill_Multiple_Pas
```

Or explicitly:

```python
%run ./INF_Skill_Multiple_Pas
%run ./test_INF_Skill_Multiple_Pas
# test suite auto-runs on import; or call:
# run_all_tests()
```

The test suite will:
1. Execute both functions against the live metastore.
2. Validate schema (required columns present / removed columns absent).
3. Compare row counts, distinct Person_ID, Pas_ID, and Enrolment_Reference_ID.
4. Assert composite grain-key row counts are identical.
5. Assert business filters (Enrolment_Status_ID, Stream_Group_ID, multi-PAS) hold.
6. Assert FK columns are non-null (< 5% null tolerance).
7. Assert cell-level value parity for all overlapping columns.
8. Print a column diff summary (added / removed / retained).
