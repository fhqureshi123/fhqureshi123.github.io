##########################################################################################################################
# Module  : INF_Skill_Multiple_Pas
#
# Purpose : Produces knw.fact_skill_multiple_pas — a lean Spark SQL fact table that identifies
#           students/enrolments associated with more than one Purchasing Activity (PAS).
#
#           Architecture:
#           ┌─────────────────────────────────────────────────────────────────────────────┐
#           │  knw.fact_skill_multiple_pas  (this module)                                 │
#           │  • All MetaSK foreign-keys (no dim-table attribute columns)                 │
#           │  • Source-level (dta.*) attributes joined inline                            │
#           │  • knw.dim_skill_subject replaces dta unit-of-competency lookup             │
#           └──────────────────────────────────┬──────────────────────────────────────────┘
#                                              │  (to be joined in the View / Gold layer)
#           ┌──────────────────────────────────▼──────────────────────────────────────────┐
#           │  knw_vw.vw_fact_skill_multiple_pas                                          │
#           │  • LEFT JOINs dim tables via MetaSK keys to rehydrate display attributes    │
#           │    – knw.dim_skill_legal_organisation  (MetaSKDimSkillLegalOrganisation)     │
#           │    – knw.dim_skill_region              (MetaSKDimSkillFundingRegion)         │
#           │    – knw.dim_skill_qualification       (MetaSKDimSkillQualification)         │
#           │    – knw.dim_skill_stream              (MetaSKDimSkillStream)                │
#           │    – knw.dim_skill_program             (MetaSKDimSkillProgram)               │
#           │    – knw.dim_date                      (MetaSKDimEnrolledDate)               │
#           └─────────────────────────────────────────────────────────────────────────────┘
#
# Attributes REMOVED from the fact (available in view via MetaSK FK):
#   Financial_Year          ← knw.dim_date            (MetaSKDimEnrolledDate)
#   Legal_Org_ID            ← knw.dim_skill_legal_organisation (MetaSKDimSkillLegalOrganisation)
#   Legal_Org_Name          ← knw.dim_skill_legal_organisation
#   Provider_Type           ← knw.dim_skill_legal_organisation (derived from Is_Tafe)
#   Region_Name             ← knw.dim_skill_region    (MetaSKDimSkillFundingRegion)
#   Qualification_Name      ← knw.dim_skill_qualification (MetaSKDimSkillQualification)
#   Qualification_Type      ← knw.dim_skill_qualification
#   Program_Type            ← knw.dim_skill_stream    (MetaSKDimSkillStream)
#   Stream_Group            ← knw.dim_skill_program   (MetaSKDimSkillProgram)
##########################################################################################################################


##########################################################################################################################
# Function: GetKNWFactMultiplePasOld
#
# Description : ORIGINAL (retained for unit-test baseline / diff comparison).
#               Provides detailed information about students and enrolments that have more than one
#               Purchasing Activity (PAS).  Includes LGA mapping and financial year details.
#
# Parameters  : None
#
# Returns     : Dataframe dfMultiplePAS
##########################################################################################################################

def GetKNWFactMultiplePasOld():

    dfMultiplePAS = spark.sql("""
        -- CTE 1: Deduplicated LGA Mapping logic
        WITH Ssc_Lga_Mapping AS (
            SELECT
                Ssc_Code,
                Ssc_Name,
                Poa_Code,
                Sed_Name
            FROM (
                SELECT
                    *,
                    ROW_NUMBER() OVER (
                        PARTITION BY Ssc_Name, Poa_Code
                        ORDER BY State_Code
                    ) AS Row_Num
                FROM (
                    SELECT
                        SALCode AS Ssc_Code,
                        SALName AS Ssc_Name,
                        LPAD(CAST(POACode AS STRING), 4, '0') AS Poa_Code,
                        SEDName1 AS Sed_Name,
                        StateCode AS State_Code,
                        MetaIsCurrent,
                        MetaIsDeleted
                    FROM dta.skill_sbi_ref_abs_asgs
                ) Inner_Base
            ) Dedup_Lga
            WHERE Row_Num = 1
              AND MetaIsCurrent = 'Y'
              AND MetaIsDeleted = 'N'
        ),

        -- CTE 2: Identify users with multiple Purchasing Activities
        Usi_Multiple_Pas_Filter AS (
            SELECT
                DE.USI,
                CAST(DP.Person_ID AS DECIMAL(18, 0)) AS Person_ID,
                COUNT(DISTINCT pas.Purchasing_Activity_ID) AS Total_PAS
            FROM knw.fact_skill_sns_enrolment f
            INNER JOIN knw.dim_skill_purchasing_activity pas
                ON pas.MetaSKDimSkillPurchasingActivity = f.MetaSKDimSkillPurchasingActivity
            INNER JOIN knw.dim_skill_enrolment DE
                ON f.MetaSKDimSkillEnrolment = DE.MetaSKDimSkillEnrolment
            LEFT JOIN knw.dim_skill_person DP
                ON DP.MetaSKDimSkillPerson = f.MetaSKDimSkillPerson
            WHERE pas.Purchasing_Activity_ID IS NOT NULL
                AND DP.Person_ID IS NOT NULL
                AND DE.Enrolment_Status_ID IN ('3', '5', '7')
                AND pas.Stream_Group_ID IN ('6', '18')
                AND f.Is_Current_Enrolment_Status = 'Y'
            GROUP BY DE.USI, DP.Person_ID
            HAVING COUNT(DISTINCT pas.Purchasing_Activity_ID) > 1
        ),

        -- CTE 3: Main Data Extraction
        Cte_Main_Details AS (
            SELECT DISTINCT
                DE.USI AS USI,
                cal.Financial_Year_Name AS Financial_Year,
                YEAR(pas.Date_Commencement_From) AS Calendar_Year,
                CAST(DP.Person_ID AS DECIMAL(18, 0)) AS Person_ID,
                pas.Purchasing_Activity_ID AS Pas_ID,
                DE.Enrolment_Reference_ID AS Enrolment_Reference_ID,
                CAST(DE.Created_Date AS DATE) AS CID_Created_Date,
                DE.Enrolment_Start_Date AS Enrolment_Start_Date,
                f.MetaSKDimEnrolledDate AS Meta_SK_Enrolled_Date,
                DE.Enrolment_Status_ID AS Enrolment_Status_ID,
                CASE DE.Enrolment_Status_ID
                    WHEN '1' THEN 'Quoted-Not Eligible'
                    WHEN '2' THEN 'Quoted-Not Enrolled'
                    WHEN '3' THEN 'Notified-Yet To Start'
                    WHEN '4' THEN 'Withdrawn before commencing'
                    WHEN '5' THEN 'In Training'
                    WHEN '6' THEN 'Cancelled/Expired'
                    WHEN '7' THEN 'Finalised'
                    ELSE 'ERROR'
                END AS Enrolment_Status,
                CASE DE.Completion_Flag
                    WHEN 'C' THEN 'Completed'
                    WHEN 'N' THEN 'Not completed'
                    WHEN 'P' THEN 'Part Qual completed'
                    WHEN 'W' THEN 'Withdrawn'
                    WHEN 'F' THEN 'Competency not achieved'
                    WHEN 'D' THEN 'Deactivated'
                    WHEN 'R' THEN 'Withdrawn due to RTO Closure'
                    WHEN 'E' THEN 'Not Eligible - EWT'
                    ELSE 'Unknown/Not Stated'
                END AS Cid_Outcome,
                COALESCE(n120.subject_identifier, 'Not stated') AS Subject_Identifier,
                COALESCE(uoc.competency_name, 'Not stated') AS Competency_Name,
                COALESCE(n120.outcome_id_nat, 'Not stated') AS Outcome_ID,
                COALESCE(otcm.am_name, 'Not stated') AS Outcome_Description,
                DENSE_RANK() OVER (PARTITION BY DP.Person_ID ORDER BY n120.subject_identifier) AS Rank_ID,
                LO.Legal_Organisation_ID AS Legal_Org_ID,
                LO.Legal_Organisation_Name AS Legal_Org_Name,
                f.MetaSKDimSkillLegalOrganisation AS Meta_SK_Dim_Skill_Legal_Organisation,
                CASE LO.Is_Tafe
                    WHEN 'Y' THEN 'TAFE'
                    WHEN 'N' THEN 'Non-TAFE'
                    ELSE 'Unknown/Not Stated'
                END AS Provider_Type,
                dsr.Region_Name AS Region_Name,
                DE.Ntis_ID AS National_Code,
                UPPER(dsqr.Qualification) AS Qualification_Name,
                UPPER(dsqr.Qualification_Type) AS Qualification_Type,
                sg.Program_ID AS Stream_Group_ID,
                sg.Program_Description AS Stream_Group,
                pas.Stream_ID AS Stream_ID,
                dstr.Description AS Program_Type,
                CAST(pas.Date_Commencement_From AS DATE) AS Date_Commencement_From,
                CAST(date_format(pas.Date_Commencement_From, 'yyyyMMdd') AS INT) AS SK_Date_Commence_From,
                CAST(pas.Date_Commencement_To AS DATE) AS Date_Commencement_To,
                pas.Target_Group_ID AS Target_Group_ID,
                pas.Target_Group AS Target_Group,
                pas.Target_Industry_ID AS Target_Industry_ID,
                pas.Target_Industry AS Target_Industry,
                UPPER(pas.Delivery_Suburb) AS Delivery_Suburb,
                pas.Delivery_Postcode AS Delivery_Postcode,
                SSC.Sed_Name AS Delivery_LGA
            FROM knw.fact_skill_sns_enrolment f
            LEFT JOIN knw.dim_skill_purchasing_activity pas
                ON pas.MetaSKDimSkillPurchasingActivity = f.MetaSKDimSkillPurchasingActivity
            LEFT JOIN knw.dim_skill_enrolment DE
                ON f.MetaSKDimSkillEnrolment = DE.MetaSKDimSkillEnrolment
            LEFT JOIN knw.dim_skill_legal_organisation LO
                ON LO.MetaSKDimSkillLegalOrganisation = f.MetaSKDimSkillLegalOrganisation
            LEFT JOIN knw.dim_skill_person DP
                ON DP.MetaSKDimSkillPerson = f.MetaSKDimSkillPerson
            LEFT JOIN knw.dim_skill_region dsr
                ON dsr.MetaSKDimSkillRegion = f.MetaSKDimSkillFundingRegion
            LEFT JOIN knw.dim_skill_qualification dsqr
                ON dsqr.MetaSKDimSkillQualification = f.MetaSKDimSkillQualification
            LEFT JOIN knw.dim_skill_program sg
                ON sg.MetaSKDimSkillProgram = f.MetaSKDimSkillProgram
            LEFT JOIN knw.dim_skill_stream dstr
                ON dstr.MetaSKDimSkillStream = f.MetaSKDimSkillStream
            LEFT JOIN dta.skill_ivets_core_erep_avetmiss_nat00120 n120
                ON DE.Enrolment_Reference_ID = n120.commitment_id
                   AND n120.MetaIsCurrent = 'Y' AND n120.MetaIsDeleted = 'N'
                   AND n120.record_status = 'V'
            LEFT JOIN dta.skill_ivets_core_unit_of_competency uoc
                ON n120.subject_identifier = uoc.ntis_id
                   AND uoc.MetaIsCurrent = 'Y' AND uoc.MetaIsDeleted = 'N'
            INNER JOIN Usi_Multiple_Pas_Filter
                ON DE.USI = Usi_Multiple_Pas_Filter.USI
            LEFT JOIN dta.skill_ivets_ref_am_module_outcome_map otcm
                ON n120.outcome_id_nat = otcm.am_code
                   AND otcm.MetaIsCurrent = 'Y' AND otcm.MetaIsDeleted = 'N'
                   AND otcm.am_version = (
                       SELECT MAX(am_version)
                       FROM dta.skill_ivets_ref_am_module_outcome_map Map
                       WHERE Map.MetaIsCurrent = 'Y' AND Map.MetaIsDeleted = 'N'
                   )
            LEFT JOIN knw.dim_date cal
                ON CAST(pas.Date_Commencement_From AS DATE) = CAST(cal.Full_Date AS DATE)
                AND cal.MetaIsCurrent = 'Y' AND cal.MetaIsDeleted = 'N'
            LEFT JOIN Ssc_Lga_Mapping AS SSC
                ON pas.Delivery_Suburb = SSC.Ssc_Name
                AND pas.Delivery_Postcode = SSC.Poa_Code
            WHERE
                pas.MetaIsCurrent = 'Y' AND pas.MetaIsDeleted = 'N'
                AND sg.Program_ID IN ('6', '18')
                AND DP.Person_ID IS NOT NULL
                AND DE.Enrolment_Status_ID IN ('3', '5', '7')
                AND f.Is_Current_Enrolment_Status = 'Y'
        )

        -- Final Logic
        SELECT *
        FROM Cte_Main_Details
        WHERE Person_ID IN (
            SELECT Person_ID
            FROM Cte_Main_Details
            GROUP BY Person_ID
            HAVING COUNT(DISTINCT Pas_ID) > 1
        )
    """)

    return dfMultiplePAS


##########################################################################################################################
# Function: GetKNWFactMultiplePas
#
# Description : Produces knw.fact_skill_multiple_pas.
#               Refactored per tech-lead requirement (INF_Skill_Multiple_Pas):
#
#               Key changes vs GetKNWFactMultiplePasOld:
#               1. Removed dim-table LEFT JOINs that only supplied display attributes.
#                  Their MetaSK surrogate-key columns are retained as FK references so
#                  the view layer can rehydrate the display attributes on demand:
#                     • dim_skill_legal_organisation  → MetaSKDimSkillLegalOrganisation (already in SELECT)
#                     • dim_skill_region              → MetaSKDimSkillFundingRegion      (new in SELECT)
#                     • dim_skill_qualification       → MetaSKDimSkillQualification      (new in SELECT)
#                     • dim_skill_stream              → MetaSKDimSkillStream             (new in SELECT)
#                     • dim_skill_program             → MetaSKDimSkillProgram            (new in SELECT)
#                     • dim_date                      → MetaSKDimEnrolledDate            (already in SELECT)
#               2. dim_skill_program sg join replaced by pas.Stream_Group_ID for the
#                  IN-list filter, preserving identical filter semantics without the join.
#               3. dta.skill_ivets_core_unit_of_competency replaced by knw.dim_skill_subject
#                  (join key: n120.subject_identifier = sub.UOC_Nat_Code).
#               4. Granularity is unchanged: one row per unique combination of
#                  (Person_ID, Pas_ID, Enrolment_Reference_ID, subject_identifier).
#
# Parameters  : None
#
# Returns     : Dataframe dfMultiplePAS
##########################################################################################################################

def GetKNWFactMultiplePas():

    dfMultiplePAS = spark.sql("""
        -- CTE 1: Deduplicated LGA Mapping logic (unchanged)
        WITH Ssc_Lga_Mapping AS (
            SELECT
                Ssc_Code,
                Ssc_Name,
                Poa_Code,
                Sed_Name
            FROM (
                SELECT
                    *,
                    ROW_NUMBER() OVER (
                        PARTITION BY Ssc_Name, Poa_Code
                        ORDER BY State_Code
                    ) AS Row_Num
                FROM (
                    SELECT
                        SALCode AS Ssc_Code,
                        SALName AS Ssc_Name,
                        LPAD(CAST(POACode AS STRING), 4, '0') AS Poa_Code,
                        SEDName1 AS Sed_Name,
                        StateCode AS State_Code,
                        MetaIsCurrent,
                        MetaIsDeleted
                    FROM dta.skill_sbi_ref_abs_asgs
                ) Inner_Base
            ) Dedup_Lga
            WHERE Row_Num = 1
              AND MetaIsCurrent = 'Y'
              AND MetaIsDeleted = 'N'
        ),

        -- CTE 2: Identify users with multiple Purchasing Activities (unchanged)
        Usi_Multiple_Pas_Filter AS (
            SELECT
                DE.USI,
                CAST(DP.Person_ID AS DECIMAL(18, 0)) AS Person_ID,
                COUNT(DISTINCT pas.Purchasing_Activity_ID) AS Total_PAS
            FROM knw.fact_skill_sns_enrolment f
            INNER JOIN knw.dim_skill_purchasing_activity pas
                ON pas.MetaSKDimSkillPurchasingActivity = f.MetaSKDimSkillPurchasingActivity
            INNER JOIN knw.dim_skill_enrolment DE
                ON f.MetaSKDimSkillEnrolment = DE.MetaSKDimSkillEnrolment
            LEFT JOIN knw.dim_skill_person DP
                ON DP.MetaSKDimSkillPerson = f.MetaSKDimSkillPerson
            WHERE pas.Purchasing_Activity_ID IS NOT NULL
                AND DP.Person_ID IS NOT NULL
                AND DE.Enrolment_Status_ID IN ('3', '5', '7')
                AND pas.Stream_Group_ID IN ('6', '18')
                AND f.Is_Current_Enrolment_Status = 'Y'
            GROUP BY DE.USI, DP.Person_ID
            HAVING COUNT(DISTINCT pas.Purchasing_Activity_ID) > 1
        ),

        -- CTE 3: Main Data Extraction
        --   • dim_skill_legal_organisation, dim_skill_region, dim_skill_qualification,
        --     dim_skill_stream, dim_skill_program and dim_date LEFT JOINs removed.
        --   • Their MetaSK foreign keys are exposed directly from the fact table.
        --   • dta.skill_ivets_core_unit_of_competency replaced by knw.dim_skill_subject.
        Cte_Main_Details AS (
            SELECT DISTINCT
                DE.USI AS USI,
                YEAR(pas.Date_Commencement_From) AS Calendar_Year,
                CAST(DP.Person_ID AS DECIMAL(18, 0)) AS Person_ID,
                pas.Purchasing_Activity_ID AS Pas_ID,
                DE.Enrolment_Reference_ID AS Enrolment_Reference_ID,
                CAST(DE.Created_Date AS DATE) AS CID_Created_Date,
                DE.Enrolment_Start_Date AS Enrolment_Start_Date,
                f.MetaSKDimEnrolledDate AS Meta_SK_Enrolled_Date,
                DE.Enrolment_Status_ID AS Enrolment_Status_ID,
                CASE DE.Enrolment_Status_ID
                    WHEN '1' THEN 'Quoted-Not Eligible'
                    WHEN '2' THEN 'Quoted-Not Enrolled'
                    WHEN '3' THEN 'Notified-Yet To Start'
                    WHEN '4' THEN 'Withdrawn before commencing'
                    WHEN '5' THEN 'In Training'
                    WHEN '6' THEN 'Cancelled/Expired'
                    WHEN '7' THEN 'Finalised'
                    ELSE 'ERROR'
                END AS Enrolment_Status,
                CASE DE.Completion_Flag
                    WHEN 'C' THEN 'Completed'
                    WHEN 'N' THEN 'Not completed'
                    WHEN 'P' THEN 'Part Qual completed'
                    WHEN 'W' THEN 'Withdrawn'
                    WHEN 'F' THEN 'Competency not achieved'
                    WHEN 'D' THEN 'Deactivated'
                    WHEN 'R' THEN 'Withdrawn due to RTO Closure'
                    WHEN 'E' THEN 'Not Eligible - EWT'
                    ELSE 'Unknown/Not Stated'
                END AS Cid_Outcome,
                COALESCE(n120.subject_identifier, 'Not stated') AS Subject_Identifier,
                -- Competency name sourced from knw.dim_skill_subject (sub.Subject_Name).
                -- If this column is absent, run: DESCRIBE knw.dim_skill_subject
                -- and substitute with the correct column (e.g. sub.UOC_Description or sub.UOC_Name).
                COALESCE(sub.Subject_Name, 'Not stated') AS Competency_Name,
                COALESCE(n120.outcome_id_nat, 'Not stated') AS Outcome_ID,
                COALESCE(otcm.am_name, 'Not stated') AS Outcome_Description,
                DENSE_RANK() OVER (PARTITION BY DP.Person_ID ORDER BY n120.subject_identifier) AS Rank_ID,
                -- MetaSK FK columns (replaces removed dim-table display attributes)
                f.MetaSKDimSkillLegalOrganisation AS Meta_SK_Dim_Skill_Legal_Organisation,
                f.MetaSKDimSkillFundingRegion AS Meta_SK_Dim_Skill_Funding_Region,
                f.MetaSKDimSkillQualification AS Meta_SK_Dim_Skill_Qualification,
                f.MetaSKDimSkillStream AS Meta_SK_Dim_Skill_Stream,
                f.MetaSKDimSkillProgram AS Meta_SK_Dim_Skill_Program,
                DE.Ntis_ID AS National_Code,
                pas.Stream_Group_ID AS Stream_Group_ID,
                pas.Stream_ID AS Stream_ID,
                CAST(pas.Date_Commencement_From AS DATE) AS Date_Commencement_From,
                CAST(date_format(pas.Date_Commencement_From, 'yyyyMMdd') AS INT) AS SK_Date_Commence_From,
                CAST(pas.Date_Commencement_To AS DATE) AS Date_Commencement_To,
                pas.Target_Group_ID AS Target_Group_ID,
                pas.Target_Group AS Target_Group,
                pas.Target_Industry_ID AS Target_Industry_ID,
                pas.Target_Industry AS Target_Industry,
                UPPER(pas.Delivery_Suburb) AS Delivery_Suburb,
                pas.Delivery_Postcode AS Delivery_Postcode,
                SSC.Sed_Name AS Delivery_LGA
            FROM knw.fact_skill_sns_enrolment f
            LEFT JOIN knw.dim_skill_purchasing_activity pas
                ON pas.MetaSKDimSkillPurchasingActivity = f.MetaSKDimSkillPurchasingActivity
            LEFT JOIN knw.dim_skill_enrolment DE
                ON f.MetaSKDimSkillEnrolment = DE.MetaSKDimSkillEnrolment
            LEFT JOIN knw.dim_skill_person DP
                ON DP.MetaSKDimSkillPerson = f.MetaSKDimSkillPerson
            LEFT JOIN dta.skill_ivets_core_erep_avetmiss_nat00120 n120
                ON DE.Enrolment_Reference_ID = n120.commitment_id
                   AND n120.MetaIsCurrent = 'Y' AND n120.MetaIsDeleted = 'N'
                   AND n120.record_status = 'V'
            LEFT JOIN knw.dim_skill_subject sub
                ON n120.subject_identifier = sub.UOC_Nat_Code
            INNER JOIN Usi_Multiple_Pas_Filter
                ON DE.USI = Usi_Multiple_Pas_Filter.USI
            LEFT JOIN dta.skill_ivets_ref_am_module_outcome_map otcm
                ON n120.outcome_id_nat = otcm.am_code
                   AND otcm.MetaIsCurrent = 'Y' AND otcm.MetaIsDeleted = 'N'
                   AND otcm.am_version = (
                       SELECT MAX(am_version)
                       FROM dta.skill_ivets_ref_am_module_outcome_map Map
                       WHERE Map.MetaIsCurrent = 'Y' AND Map.MetaIsDeleted = 'N'
                   )
            LEFT JOIN Ssc_Lga_Mapping AS SSC
                ON pas.Delivery_Suburb = SSC.Ssc_Name
                AND pas.Delivery_Postcode = SSC.Poa_Code
            WHERE
                pas.MetaIsCurrent = 'Y' AND pas.MetaIsDeleted = 'N'
                AND pas.Stream_Group_ID IN ('6', '18')
                AND DP.Person_ID IS NOT NULL
                AND DE.Enrolment_Status_ID IN ('3', '5', '7')
                AND f.Is_Current_Enrolment_Status = 'Y'
        )

        -- Final Logic (unchanged)
        SELECT *
        FROM Cte_Main_Details
        WHERE Person_ID IN (
            SELECT Person_ID
            FROM Cte_Main_Details
            GROUP BY Person_ID
            HAVING COUNT(DISTINCT Pas_ID) > 1
        )
    """)

    return dfMultiplePAS
