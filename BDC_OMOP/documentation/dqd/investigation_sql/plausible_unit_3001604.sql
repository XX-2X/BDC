/*********
CONCEPT LEVEL check:
PLAUSIBLE_UNIT_CONCEPT_IDS - find any MEASUREMENT records that are associated with an incorrect UNIT_CONCEPT_ID
Parameters used in this template:
cdmDatabaseSchema = omop
cdmTableName = MEASUREMENT
cdmFieldName = MEASUREMENT_CONCEPT_ID
conceptId = 3001604
plausibleUnitConceptIds = 8848,8961,9444
**********/
SELECT 
  num_violated_rows, 
	CASE 
		WHEN denominator.num_rows = 0 THEN 0 
		ELSE 1.0*num_violated_rows/denominator.num_rows 
	END AS pct_violated_rows, 
	denominator.num_rows AS num_denominator_rows
FROM
(
	SELECT 
	  COUNT(*) AS num_violated_rows
	FROM
	(
		/*violatedRowsBegin*/
		SELECT 
		  m.* 
		FROM omop.MEASUREMENT m
		WHERE m.MEASUREMENT_CONCEPT_ID = 3001604
			AND m.unit_concept_id IS NOT NULL
			/* '-1' stands for the cases when the only plausible unit_concept_id is no unit; 0 prevents flagging rows with a unit_concept_id of 0, which are checked in standardConceptRecordCompleteness */
		  	AND (
				('8848,8961,9444' = '-1' AND m.unit_concept_id != 0) 
    			OR m.unit_concept_id NOT IN (8848,8961,9444, 0)
			)
		/*violatedRowsEnd*/
	) violated_rows
) violated_row_count,
( 
	SELECT 
	  COUNT(*) AS num_rows
	FROM omop.MEASUREMENT m
	WHERE m.MEASUREMENT_CONCEPT_ID = 3001604
	AND (unit_concept_id != 0 OR unit_concept_id IS NULL)
) denominator
;
