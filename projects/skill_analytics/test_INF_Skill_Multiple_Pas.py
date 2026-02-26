##########################################################################################################################
# Module  : test_INF_Skill_Multiple_Pas
#
# Purpose : Unit / regression tests that compare the OLD (GetKNWFactMultiplePasOld)
#           and NEW (GetKNWFactMultiplePas) implementations of knw.fact_skill_multiple_pas.
#
#           Test categories
#           ───────────────
#           1. Schema tests      – verify expected columns exist / absent in each dataframe.
#           2. Granularity tests – confirm row-level grain is preserved (no fan-out / loss).
#           3. Filter tests      – confirm same business filter logic applies to both.
#           4. FK integrity      – confirm MetaSK FK columns are present & non-null in new df.
#           5. Value parity      – for overlapping columns, assert values match between old/new.
#
#           How to run (Azure Databricks notebook / Synapse Spark pool):
#               %run ./test_INF_Skill_Multiple_Pas
#           OR call run_all_tests() explicitly after %run ./INF_Skill_Multiple_Pas
#
#           Prerequisites: `spark` session is available and the Hive metastore tables
#           (knw.*, dta.*) are accessible in the target environment.
##########################################################################################################################

from functools import reduce

import pyspark.sql.functions as F
from pyspark.sql import DataFrame


# ─── helpers ─────────────────────────────────────────────────────────────────

def _assert(condition: bool, test_name: str, message: str = ""):
    status = "PASS" if condition else "FAIL"
    indicator = "✓" if condition else "✗"
    print(f"  {indicator} [{status}] {test_name}" + (f" — {message}" if message else ""))
    if not condition:
        raise AssertionError(f"Test FAILED: {test_name}. {message}")


def _dataframes() -> tuple:
    """Execute both functions and return (df_old, df_new)."""
    print("Executing GetKNWFactMultiplePasOld() …")
    df_old = GetKNWFactMultiplePasOld()
    print("Executing GetKNWFactMultiplePas() …")
    df_new = GetKNWFactMultiplePas()
    return df_old, df_new


# ─── 1. Schema tests ─────────────────────────────────────────────────────────

# Columns that must be present in the OLD dataframe (baseline)
OLD_REQUIRED_COLUMNS = {
    "USI", "Financial_Year", "Calendar_Year", "Person_ID", "Pas_ID",
    "Enrolment_Reference_ID", "CID_Created_Date", "Enrolment_Start_Date",
    "Meta_SK_Enrolled_Date", "Enrolment_Status_ID", "Enrolment_Status",
    "Cid_Outcome", "Subject_Identifier", "Competency_Name", "Outcome_ID",
    "Outcome_Description", "Rank_ID",
    "Legal_Org_ID", "Legal_Org_Name", "Meta_SK_Dim_Skill_Legal_Organisation",
    "Provider_Type", "Region_Name", "National_Code",
    "Qualification_Name", "Qualification_Type",
    "Stream_Group_ID", "Stream_Group", "Stream_ID", "Program_Type",
    "Date_Commencement_From", "SK_Date_Commence_From", "Date_Commencement_To",
    "Target_Group_ID", "Target_Group", "Target_Industry_ID", "Target_Industry",
    "Delivery_Suburb", "Delivery_Postcode", "Delivery_LGA",
}

# Columns that must be present in the NEW dataframe
NEW_REQUIRED_COLUMNS = {
    "USI", "Calendar_Year", "Person_ID", "Pas_ID",
    "Enrolment_Reference_ID", "CID_Created_Date", "Enrolment_Start_Date",
    "Meta_SK_Enrolled_Date", "Enrolment_Status_ID", "Enrolment_Status",
    "Cid_Outcome", "Subject_Identifier", "Competency_Name", "Outcome_ID",
    "Outcome_Description", "Rank_ID",
    # MetaSK FK columns (replaces removed dim-table attribute columns)
    "Meta_SK_Dim_Skill_Legal_Organisation",
    "Meta_SK_Dim_Skill_Funding_Region",
    "Meta_SK_Dim_Skill_Qualification",
    "Meta_SK_Dim_Skill_Stream",
    "Meta_SK_Dim_Skill_Program",
    "National_Code",
    "Stream_Group_ID", "Stream_ID",
    "Date_Commencement_From", "SK_Date_Commence_From", "Date_Commencement_To",
    "Target_Group_ID", "Target_Group", "Target_Industry_ID", "Target_Industry",
    "Delivery_Suburb", "Delivery_Postcode", "Delivery_LGA",
}

# Columns intentionally REMOVED from new (should NOT be in new df)
REMOVED_COLUMNS = {
    "Financial_Year",       # dim_date   — join in view via Meta_SK_Enrolled_Date
    "Legal_Org_ID",         # dim_skill_legal_organisation
    "Legal_Org_Name",       # dim_skill_legal_organisation
    "Provider_Type",        # dim_skill_legal_organisation (Is_Tafe derivation)
    "Region_Name",          # dim_skill_region
    "Qualification_Name",   # dim_skill_qualification
    "Qualification_Type",   # dim_skill_qualification
    "Program_Type",         # dim_skill_stream
    "Stream_Group",         # dim_skill_program (Program_Description)
}


def test_old_schema(df_old: DataFrame):
    print("\n── 1a. OLD schema: required columns present ──────────────────────────")
    cols = set(df_old.columns)
    for col in sorted(OLD_REQUIRED_COLUMNS):
        _assert(col in cols, f"OLD has column '{col}'")


def test_new_schema_required(df_new: DataFrame):
    print("\n── 1b. NEW schema: required columns present ──────────────────────────")
    cols = set(df_new.columns)
    for col in sorted(NEW_REQUIRED_COLUMNS):
        _assert(col in cols, f"NEW has column '{col}'")


def test_new_schema_removed(df_new: DataFrame):
    print("\n── 1c. NEW schema: removed columns absent ────────────────────────────")
    cols = set(df_new.columns)
    for col in sorted(REMOVED_COLUMNS):
        _assert(col not in cols, f"NEW does NOT have column '{col}' (moved to view layer)")


def test_new_has_metask_fks(df_new: DataFrame):
    print("\n── 1d. NEW schema: MetaSK FK columns present ─────────────────────────")
    metask_cols = {
        "Meta_SK_Dim_Skill_Legal_Organisation",
        "Meta_SK_Dim_Skill_Funding_Region",
        "Meta_SK_Dim_Skill_Qualification",
        "Meta_SK_Dim_Skill_Stream",
        "Meta_SK_Dim_Skill_Program",
        "Meta_SK_Enrolled_Date",
    }
    cols = set(df_new.columns)
    for col in sorted(metask_cols):
        _assert(col in cols, f"NEW has MetaSK FK column '{col}'")


# ─── 2. Granularity tests ────────────────────────────────────────────────────

def test_granularity_row_count(df_old: DataFrame, df_new: DataFrame):
    """Total row counts must be equal (no fan-out from new joins / no row loss)."""
    print("\n── 2a. Granularity: total row count parity ───────────────────────────")
    cnt_old = df_old.count()
    cnt_new = df_new.count()
    _assert(
        cnt_old == cnt_new,
        "Total row count OLD == NEW",
        f"OLD={cnt_old:,}  NEW={cnt_new:,}",
    )


def test_granularity_distinct_persons(df_old: DataFrame, df_new: DataFrame):
    """Distinct Person_ID counts must be equal."""
    print("\n── 2b. Granularity: distinct Person_ID count parity ─────────────────")
    cnt_old = df_old.select("Person_ID").distinct().count()
    cnt_new = df_new.select("Person_ID").distinct().count()
    _assert(
        cnt_old == cnt_new,
        "Distinct Person_ID OLD == NEW",
        f"OLD={cnt_old:,}  NEW={cnt_new:,}",
    )


def test_granularity_distinct_pas(df_old: DataFrame, df_new: DataFrame):
    """Distinct Pas_ID counts must be equal."""
    print("\n── 2c. Granularity: distinct Pas_ID count parity ────────────────────")
    cnt_old = df_old.select("Pas_ID").distinct().count()
    cnt_new = df_new.select("Pas_ID").distinct().count()
    _assert(
        cnt_old == cnt_new,
        "Distinct Pas_ID OLD == NEW",
        f"OLD={cnt_old:,}  NEW={cnt_new:,}",
    )


def test_granularity_distinct_enrolments(df_old: DataFrame, df_new: DataFrame):
    """Distinct Enrolment_Reference_ID counts must be equal."""
    print("\n── 2d. Granularity: distinct Enrolment_Reference_ID count parity ────")
    cnt_old = df_old.select("Enrolment_Reference_ID").distinct().count()
    cnt_new = df_new.select("Enrolment_Reference_ID").distinct().count()
    _assert(
        cnt_old == cnt_new,
        "Distinct Enrolment_Reference_ID OLD == NEW",
        f"OLD={cnt_old:,}  NEW={cnt_new:,}",
    )


def test_granularity_grain_key(df_old: DataFrame, df_new: DataFrame):
    """
    The composite grain key (Person_ID, Pas_ID, Enrolment_Reference_ID,
    Subject_Identifier) should produce the same distinct count in both.
    """
    print("\n── 2e. Granularity: composite grain key count parity ─────────────────")
    grain = ["Person_ID", "Pas_ID", "Enrolment_Reference_ID", "Subject_Identifier"]
    cnt_old = df_old.select(*grain).distinct().count()
    cnt_new = df_new.select(*grain).distinct().count()
    _assert(
        cnt_old == cnt_new,
        "Distinct composite grain key OLD == NEW",
        f"OLD={cnt_old:,}  NEW={cnt_new:,}",
    )


# ─── 3. Filter tests ─────────────────────────────────────────────────────────

def test_filter_enrolment_status(df_old: DataFrame, df_new: DataFrame):
    """Both datasets must only contain allowed Enrolment_Status_ID values (3, 5, 7)."""
    print("\n── 3a. Filter: Enrolment_Status_ID IN ('3','5','7') ──────────────────")
    allowed = {"3", "5", "7"}
    for label, df in [("OLD", df_old), ("NEW", df_new)]:
        violating = (
            df.filter(~F.col("Enrolment_Status_ID").isin(list(allowed))).count()
        )
        _assert(
            violating == 0,
            f"{label}: no rows with Enrolment_Status_ID outside {allowed}",
            f"Violating rows: {violating}",
        )


def test_filter_stream_group_id(df_old: DataFrame, df_new: DataFrame):
    """Both datasets must only contain Stream_Group_ID values 6 and 18."""
    print("\n── 3b. Filter: Stream_Group_ID IN ('6','18') ─────────────────────────")
    allowed = {"6", "18"}
    for label, df in [("OLD", df_old), ("NEW", df_new)]:
        violating = (
            df.filter(~F.col("Stream_Group_ID").isin(list(allowed))).count()
        )
        _assert(
            violating == 0,
            f"{label}: no rows with Stream_Group_ID outside {allowed}",
            f"Violating rows: {violating}",
        )


def test_filter_multiple_pas_per_person(df_old: DataFrame, df_new: DataFrame):
    """Every Person_ID must have >= 2 distinct Pas_IDs."""
    print("\n── 3c. Filter: every Person_ID has >= 2 distinct Pas_IDs ─────────────")
    for label, df in [("OLD", df_old), ("NEW", df_new)]:
        single_pas_persons = (
            df.groupBy("Person_ID")
              .agg(F.countDistinct("Pas_ID").alias("pas_cnt"))
              .filter(F.col("pas_cnt") < 2)
              .count()
        )
        _assert(
            single_pas_persons == 0,
            f"{label}: no Person_ID with < 2 distinct Pas_IDs",
            f"Persons with single PAS: {single_pas_persons}",
        )


# ─── 4. FK integrity tests ───────────────────────────────────────────────────

def test_fk_non_null_legal_org(df_new: DataFrame):
    """Meta_SK_Dim_Skill_Legal_Organisation should have minimal nulls (same as old LO join)."""
    print("\n── 4a. FK integrity: Meta_SK_Dim_Skill_Legal_Organisation ────────────")
    null_cnt = df_new.filter(F.col("Meta_SK_Dim_Skill_Legal_Organisation").isNull()).count()
    total = df_new.count()
    pct = null_cnt / total * 100 if total > 0 else 0
    _assert(
        pct < 5,
        "NEW Meta_SK_Dim_Skill_Legal_Organisation null rate < 5%",
        f"Nulls={null_cnt:,} / {total:,} ({pct:.1f}%)",
    )


def test_fk_non_null_region(df_new: DataFrame):
    """Meta_SK_Dim_Skill_Funding_Region should have minimal nulls."""
    print("\n── 4b. FK integrity: Meta_SK_Dim_Skill_Funding_Region ───────────────")
    null_cnt = df_new.filter(F.col("Meta_SK_Dim_Skill_Funding_Region").isNull()).count()
    total = df_new.count()
    pct = null_cnt / total * 100 if total > 0 else 0
    _assert(
        pct < 5,
        "NEW Meta_SK_Dim_Skill_Funding_Region null rate < 5%",
        f"Nulls={null_cnt:,} / {total:,} ({pct:.1f}%)",
    )


def test_fk_non_null_qualification(df_new: DataFrame):
    """Meta_SK_Dim_Skill_Qualification should have minimal nulls."""
    print("\n── 4c. FK integrity: Meta_SK_Dim_Skill_Qualification ────────────────")
    null_cnt = df_new.filter(F.col("Meta_SK_Dim_Skill_Qualification").isNull()).count()
    total = df_new.count()
    pct = null_cnt / total * 100 if total > 0 else 0
    _assert(
        pct < 5,
        "NEW Meta_SK_Dim_Skill_Qualification null rate < 5%",
        f"Nulls={null_cnt:,} / {total:,} ({pct:.1f}%)",
    )


def test_fk_non_null_stream(df_new: DataFrame):
    """Meta_SK_Dim_Skill_Stream should have minimal nulls."""
    print("\n── 4d. FK integrity: Meta_SK_Dim_Skill_Stream ───────────────────────")
    null_cnt = df_new.filter(F.col("Meta_SK_Dim_Skill_Stream").isNull()).count()
    total = df_new.count()
    pct = null_cnt / total * 100 if total > 0 else 0
    _assert(
        pct < 5,
        "NEW Meta_SK_Dim_Skill_Stream null rate < 5%",
        f"Nulls={null_cnt:,} / {total:,} ({pct:.1f}%)",
    )


def test_fk_non_null_program(df_new: DataFrame):
    """Meta_SK_Dim_Skill_Program should have minimal nulls."""
    print("\n── 4e. FK integrity: Meta_SK_Dim_Skill_Program ──────────────────────")
    null_cnt = df_new.filter(F.col("Meta_SK_Dim_Skill_Program").isNull()).count()
    total = df_new.count()
    pct = null_cnt / total * 100 if total > 0 else 0
    _assert(
        pct < 5,
        "NEW Meta_SK_Dim_Skill_Program null rate < 5%",
        f"Nulls={null_cnt:,} / {total:,} ({pct:.1f}%)",
    )


# ─── 5. Value-parity tests (overlapping columns) ─────────────────────────────

# Grain key used for joining old and new for cell-level comparison
_GRAIN = ["Person_ID", "Pas_ID", "Enrolment_Reference_ID", "Subject_Identifier"]

# Columns present in BOTH old and new; values must be identical
PARITY_COLUMNS = [
    "USI", "Calendar_Year", "Enrolment_Status_ID", "Enrolment_Status",
    "Cid_Outcome", "Subject_Identifier", "Outcome_ID", "Outcome_Description",
    "Rank_ID", "Meta_SK_Dim_Skill_Legal_Organisation", "Meta_SK_Enrolled_Date",
    "National_Code", "Stream_Group_ID", "Stream_ID",
    "Date_Commencement_From", "SK_Date_Commence_From", "Date_Commencement_To",
    "Target_Group_ID", "Target_Group", "Target_Industry_ID", "Target_Industry",
    "Delivery_Suburb", "Delivery_Postcode", "Delivery_LGA",
    "CID_Created_Date", "Enrolment_Start_Date",
]


def test_value_parity(df_old: DataFrame, df_new: DataFrame):
    """
    Join old and new on grain key; for each overlapping column assert that
    mismatching rows (old_val != new_val) are zero.
    """
    print("\n── 5. Value parity: shared columns produce identical values ──────────")

    # Re-alias grain on old side for join
    old_sel = df_old.select(
        *[F.col(c).alias(f"old_{c}") for c in _GRAIN + PARITY_COLUMNS]
    )
    new_sel = df_new.select(
        *[F.col(c).alias(f"new_{c}") for c in _GRAIN + PARITY_COLUMNS]
    )

    join_cond = reduce(
        lambda a, b: a & b,
        [old_sel[f"old_{k}"] == new_sel[f"new_{k}"] for k in _GRAIN],
    )
    joined = old_sel.join(new_sel, on=join_cond, how="inner")

    for col in PARITY_COLUMNS:
        if col in _GRAIN:
            continue
        mismatches = joined.filter(
            F.col(f"old_{col}") != F.col(f"new_{col}")
        ).count()
        _assert(
            mismatches == 0,
            f"Value parity: '{col}'",
            f"Mismatching rows: {mismatches}",
        )


# ─── 5b. Summary: column-level diff ──────────────────────────────────────────

def print_column_diff(df_old: DataFrame, df_new: DataFrame):
    """Print a human-readable summary of added/removed columns between old and new."""
    print("\n══ Column Diff: OLD vs NEW ════════════════════════════════════════════")
    old_cols = set(df_old.columns)
    new_cols = set(df_new.columns)

    only_old = sorted(old_cols - new_cols)
    only_new = sorted(new_cols - old_cols)
    common   = sorted(old_cols & new_cols)

    print(f"\n  Columns REMOVED in NEW ({len(only_old)})  — join via MetaSK FK in view layer:")
    for c in only_old:
        print(f"    - {c}")

    print(f"\n  Columns ADDED in NEW ({len(only_new)})  — MetaSK FK references:")
    for c in only_new:
        print(f"    + {c}")

    print(f"\n  Columns RETAINED ({len(common)}):")
    for c in common:
        print(f"    = {c}")


# ─── runner ──────────────────────────────────────────────────────────────────

def run_all_tests():
    """Execute the full test suite and print a pass/fail summary."""
    print("=" * 70)
    print("  INF_Skill_Multiple_Pas — OLD vs NEW regression test suite")
    print("=" * 70)

    df_old, df_new = _dataframes()

    passed = 0
    failed = 0
    failures = []

    tests_single_df_old = [
        (test_old_schema, (df_old,)),
    ]
    tests_single_df_new = [
        (test_new_schema_required,    (df_new,)),
        (test_new_schema_removed,     (df_new,)),
        (test_new_has_metask_fks,     (df_new,)),
        (test_fk_non_null_legal_org,  (df_new,)),
        (test_fk_non_null_region,     (df_new,)),
        (test_fk_non_null_qualification, (df_new,)),
        (test_fk_non_null_stream,     (df_new,)),
        (test_fk_non_null_program,    (df_new,)),
    ]
    tests_both = [
        (test_granularity_row_count,         (df_old, df_new)),
        (test_granularity_distinct_persons,  (df_old, df_new)),
        (test_granularity_distinct_pas,      (df_old, df_new)),
        (test_granularity_distinct_enrolments, (df_old, df_new)),
        (test_granularity_grain_key,         (df_old, df_new)),
        (test_filter_enrolment_status,       (df_old, df_new)),
        (test_filter_stream_group_id,        (df_old, df_new)),
        (test_filter_multiple_pas_per_person,(df_old, df_new)),
        (test_value_parity,                  (df_old, df_new)),
    ]

    all_tests = tests_single_df_old + tests_single_df_new + tests_both

    for fn, args in all_tests:
        try:
            fn(*args)
            passed += 1
        except AssertionError as e:
            failed += 1
            failures.append(str(e))
        except Exception as e:
            failed += 1
            failures.append(f"{fn.__name__}: unexpected error — {e}")

    print_column_diff(df_old, df_new)

    print("\n" + "=" * 70)
    print(f"  Results: {passed} passed, {failed} failed")
    print("=" * 70)
    if failures:
        print("\n  Failed tests:")
        for f in failures:
            print(f"    • {f}")
    else:
        print("\n  All tests passed ✓")


# Auto-run when executed as a notebook cell or standalone script
run_all_tests()
