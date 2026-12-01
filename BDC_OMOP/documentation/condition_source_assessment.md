# CONDITION_OCCURRENCE source assessment

Exploration only. No CONDITION_OCCURRENCE sheet was added to the STTM, no concept IDs were assigned, and no Athena vocabulary was downloaded. Codes were read as text.

Official field list used as a reference, not as a mapping: [OMOP CDM v5.4 CONDITION_OCCURRENCE](https://ohdsi.github.io/CommonDataModel/cdm54.html#condition_occurrence).

The three diagnosis files do not share a column layout. A diagnosis code in these files is not assumed to belong to the OMOP Condition domain. History, status, injury, and procedure-like codes are present, and Athena has to confirm the domain of each code.

## 1. Columns and volume

| Hospital | File | Rows | Patients | Episodes | Columns |
| --- | --- | --- | ---: | ---: | --- |
| Hospital 1 | diagnosticos_hospital1.csv | 5,328 | 100 | 590 | NHC, idEpisodi, Codificacion, Codigo_diagnostico, Descripcion_diagnostico, NumDiag, FechaDiag, HoraDiag, Tipo_diagnostico |
| Hospital 2 | diagnosticos_hospital2.csv | 3,843 | 100 | 511 | paciente_id, episodio_id, terminologia, codigo, text_diagnostico, fecha_hora_diagnostico |
| Hospital 3 | diagnosticos_hospital3.csv | 4,244 | 99 | 478 | id_dx, id_px, id_epi, catalogo, codi_dx, fecha_dx |
| Total |  | 13,415 |  |  |  |

All source cells were read as text. There is no data dictionary in the project for `NumDiag`, `Tipo_diagnostico`, or `id_dx`.

Hospital 3 has one patient with no diagnosis row. Visits already built that have no diagnosis row: Hospital 1 has 675 visits and 590 diagnosis episodes (85 without a diagnosis), Hospital 2 has 591 and 511 (80), Hospital 3 has 559 and 478 (81). Every diagnosis episode is present in `VISIT_OCCURRENCE`, and the patient on the diagnosis row is the patient on that visit. No diagnosis `person_id` is missing from PERSON.

## 2. Terminologies and codes

No terminology value is missing. No code is missing. No code string is used under two different terminology names. 644 distinct code strings appear in more than one hospital, always under the same terminology name.

| Hospital | Terminology | Rows | Distinct codes | Code shape | Length |
| --- | --- | ---: | ---: | --- | --- |
| 1 | ICD-10-CM | 3,096 | 789 | letter plus digits | 3–8 |
| 1 | ICD-9-CM | 2,232 | 578 | digits, digits with a dot, or a letter plus digits | 3–6 |
| 2 | SNOMED CT | 3,372 | 813 | digits | 7–16 |
| 2 | ICD-10-CM | 342 | 78 | letter plus digits | 5–8 |
| 2 | ICD-9-CM | 129 | 34 | letter plus digits | 5–6 |
| 3 | ICD-10-CM | 2,731 | 711 | letter plus digits | 3–8 |
| 3 | ICD-9-CM | 1,513 | 534 | digits, digits with a dot, or a letter plus digits | 3–6 |

ICD-9-CM codes that start with zero: 20 distinct codes in Hospital 1 and 23 in Hospital 3. Examples from Hospital 1 include `009.3` and `V42.0`. Dropping the text type would change the code.

Hospital 1 ICD-9-CM is not one pattern: 1,489 rows have digits and a dot, 654 have a letter, and 89 are digits only. That mix is reported, not classified as invalid.

Most Hospital 2 SNOMED CT codes have 7, 8, or 9 digits (126, 1,629, and 1,586 rows). Thirty-one rows use 14 codes of 10–16 digits, including `131531000119103` and `1078289006`. They stay as text for Athena. They were not marked invalid from length alone.

## 3. Descriptions

| Hospital | Description column | Missing | Max length | Codes with more than one description | Descriptions with more than one code |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Descripcion_diagnostico | 627 | 40, and 1,427 texts have length 40 | 0 | 25 |
| 2 | text_diagnostico | 347 | 159 | 171 of 925 codes | 10 |
| 3 | none | no column |  |  |  |

Hospital 1 descriptions are capped at 40 characters. Different ICD-10-CM codes share one truncated text. One example is `Antecedents personals de neoplasia malig`, shared by `Z85.05`, `Z85.3`, `Z85.42`, `Z85.43`, `Z85.46`, `Z85.51`, `Z85.850`, and `Z85.89`. The truncated text cannot separate those codes.

Hospital 2 has the opposite problem. One SNOMED CT code is stored with unrelated texts. Code `21107000` has eight descriptions, including dialysis-catheter placement, renal-dialysis status, an allergy history, and cardiac-surgery history. Code `127348004` has colostomy status, ileostomy status, a urinary problem, and a person who lives alone. The code and the description cannot both be treated as confirmed until Athena and a source rule say which one is authoritative.

There are no exact duplicate rows in any diagnosis file. Hospital 2 has 35 pairs that share patient, episode, terminology, code, and timestamp, and differ in the description.

## 4. Fields that exist in only one hospital

`Tipo_diagnostico` (Hospital 1 only): `S` 4,733 rows, `P` 595 rows. Of 590 episodes, 583 have one `P`, 6 have two, and 1 has none. Eighty-one episodes have no `S`. No file documents these two letters. They are not mapped to `condition_type_concept_id` or `condition_status_concept_id`.

`NumDiag` (Hospital 1 only): 135 distinct integers, from 1 to 153. The value `1` occurs 3 times, `2` occurs 40 times, and `3` occurs 80 times. In 587 of 590 episodes the smallest `NumDiag` is not 1, and the values are not the range 1..n. Twenty-five episodes repeat a number. Episode `1000357876` uses 3, 7, 6, 4, 8, 5. `NumDiag` is not a within-episode rank and is not mapped.

`id_dx` (Hospital 3 only): the integers 1 through 4,244, one distinct value per row. Hospitals 1 and 2 have no diagnosis identifier. `id_dx` cannot be the `condition_occurrence_id` of the three hospitals by itself. Those integers also overlap the 1–300 `person_id` range, so reusing them unchanged would be ambiguous across tables.

## 5. Dates and referential checks

| Check | Hospital 1 | Hospital 2 | Hospital 3 |
| --- | ---: | ---: | ---: |
| Missing or unparseable date/time | 0 | 0 | 0 |
| Rows with a clock time | 5,328 | 3,843 | 0 |
| Date before birth | 0 | 0 | 0 |
| Date after the recorded death | 641 | 247 | 491 |
| Person missing from PERSON | 0 | 0 | 0 |
| Episode missing from VISIT_OCCURRENCE | 0 | 0 | 0 |
| Diagnosis patient differs from the visit patient | 0 | 0 | 0 |

After-death uses the same rule as the visit warnings: both clocks are compared only when the diagnosis and the death have a time; otherwise the dates are compared. Hospital 3 has no diagnosis time. These 1,379 rows are source inconsistencies, not a reason to drop or rewrite the date.

No diagnosis file has an end date. `condition_end_date` and `condition_end_datetime` have no source.

## 6. Granularity and interoperability

- The same clinical idea is coded as ICD-9-CM, ICD-10-CM, or SNOMED CT depending on the hospital and the row. Hospital 2 mixes all three in one file.
- ICD-10-CM and ICD-9-CM strings are comparable across hospitals. SNOMED CT codes are not ICD codes and need their own vocabulary.
- Hospital 1 loses specificity in the text because of the 40-character cap, while the code keeps the full ICD string.
- Hospital 2 loses agreement between code and text. A mapping made from the description alone would assign several different clinical meanings to one code.
- Z codes, V codes, and some SNOMED rows describe history, device status, body-mass index, or a procedure rather than a current disease. Domain is a per-code Athena result, not a property of the file name.
- Hospitals do not share a diagnosis primary-key field, a diagnosis type, or a description column.

## 7. Vocabulary proposals

Not downloaded, and the optional domain is not selected.

Required for the diagnosis files, whichever optional domain is chosen:

- ICD9CM, for the `ICD-9-CM` rows.
- ICD10CM, for the `ICD-10-CM` rows.
- SNOMED, for the `SNOMED CT` rows and as the usual Condition standard vocabulary. Athena still has to confirm each code's domain.
- LOINC, because Hospital 2 laboratory rows are already coded with LOINC (97 codes, each with one text, for example `6690-2`).
- A unit vocabulary, practically UCUM, for laboratory units such as `10^9/L`, `mg/dL`, `U/L`, and `mEq/L`. Units are missing on 143, 104, and 123 laboratory rows.
- No standard vocabulary covers Hospital 1 `codigo_local_lab` (119 local codes, 21 of them with more than one description) or Hospital 3 `idreflab_local` (142 local codes, including values with a leading zero such as `023300`). Those source values can be kept. Their standard concept is unresolved.

### Option A — required vocabularies plus medications

| Hospital | Drug identity | Other coded fields |
| --- | --- | --- |
| 1 | `code_ATC`, 3,275 rows, 260 distinct, no missing. Most codes have length 7 (`N02BE01`, `B01AB05`). Also `Local_Drugname` (605 distinct, no missing) and a free-text name. | `idViaAdm` is a 3-digit local code (19 values). `FrecUso` is local text (`C/8H`, `DE-0-0`); 42 missing. |
| 2 | `codigo_atc`, 3,064 rows, 224 distinct, no missing. | `via_administracion` and `frecuencia_farmaco` are Spanish text, not a standard code. |
| 3 | `codi_snomed`, 1,795 rows, 173 distinct 9-digit codes, each with one `nom_drug`. | `frec_snomed` (18 codes) and `route_snomed` (12 codes) are also numeric SNOMED-like identifiers. |

ATC is present for Hospitals 1 and 2. One local drug name never points at two ATC codes; 136 ATC codes point at more than one local name, so the local name is finer than ATC. Hospital 3 drug, route, and frequency identifiers need SNOMED.

`DiaSumMin` and `DiaSumMax` are not dose amounts in the observed data. Both have 904 missing values, and the filled values are dates such as `2020-03-26`. They are not usable as a dose without a documented rule.

OMOP usually standardizes the Drug domain to RxNorm. Athena can relate ATC and SNOMED products to that standard, and those relationships are often many-to-many. This assessment does not choose RxNorm concept IDs.

Difficulty: every hospital has a standard code for the product, plus a name. The extra work is route, frequency, the Hospital 1 local drug code, and the absence of a reliable dose. The volume is hundreds of products, not seven concepts.

### Option B — required vocabularies plus vital signs

Each hospital has seven distinct vital-sign identifiers and no unit column.

| Hospital | Identifier | Rows | What the file shows |
| --- | --- | ---: | --- |
| 1 | `codigo_nebraska_sv` | 3,832 | Seven 7-digit numbers, for example `3150728` (1,372) and `3162060` (1,323). No name and no legend in the project. |
| 2 | `signo_vital_local` | 3,783 | Seven readable local names: `PRESN_DIA` 1,436, `FREC_RESP` 1,103, `PRESN_SIS` 628, `PULSIOX` 367, `TEMP_AXI` 134, `PESO` 112, `TALLA` 3. |
| 3 | `snomed_sv` | 3,566 | Seven numeric identifiers, five of 9 digits and two of 8 (`27113001`, `56907001`). |

Values are mostly integers. Without a unit, a number such as 20 can be a respiratory rate, a weight, or a temperature. Hospital 1 cannot be mapped from the project files alone. The row counts do not line up with Hospital 2, so the seven numbers are not paired with the seven names by frequency. LOINC is the usual Measurement standard for vital signs; the Hospital 3 identifiers still need an Athena domain check, and the Hospital 2 names would need a manual map.

Difficulty: the concept count is small. The block is documentation, not volume. Hospital 1 has no legend, and none of the three files has a unit. A mapped vital sign without a unit does not keep its clinical meaning.

### Comparison

Medication identity is coded in all three hospitals, with ATC or SNOMED and a product name. The hard parts are local route and frequency, a many-to-many step toward the OMOP drug standard, and dose fields that currently contain dates.

Vital signs are only seven concepts per hospital, and Hospital 2 names are readable. Hospital 1 is an undocumented number list, and the missing unit affects every row of every hospital. A small map can still change the meaning of the result if the unit or the Hospital 1 legend is guessed.

Neither option is selected.

## 8. Decisions that need review

1. How to build `condition_occurrence_id` so that it is unique across hospitals. `id_dx` exists only in Hospital 3.
2. Whether Hospital 2 rows with the same code and different descriptions are kept as separate records or held for review.
3. Which value wins when a SNOMED CT code and its description disagree. This assessment does not choose.
4. Whether `P` and `S` may be used at all, given that no dictionary defines them.
5. Leaving `NumDiag` unmapped, because it is not a 1..n rank.
6. Leaving `condition_end_date` empty, because the diagnosis files have no end date.
7. Not dropping the 1,379 diagnosis rows dated after death.
8. Waiting for Athena before any `condition_concept_id` or `condition_source_concept_id`, including codes that may fall outside the Condition domain.
9. Which optional domain to implement, after the vocabulary files are actually available.
