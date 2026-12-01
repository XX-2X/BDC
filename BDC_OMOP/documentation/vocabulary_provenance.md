# Procedencia del vocabulario Athena

Paquete local usado por la evaluación semántica. Los ficheros de vocabulario no se redistribuyen y no se adjuntan a la revisión.

- Archivo: `vocabulary_download_v5_{c45316fe-0f11-45ec-a48d-72f96ef73a1c}_1795984245698.zip`
- Tamaño: 640037901 bytes
- SHA-256: `c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248`
- Fecha de archivo en disco: 2026-11-29 21:31
- Fecha de validez usada al leer relaciones y conceptos: 2026-11-29
- Paquete anterior conservado y no usado en esta evaluación: `vocabulary_download_v5_{e8d9f6f0-b11b-4ea7-9ce5-535d9bf29228}_1795982757941.zip`.
- El nombre del archivo indica un paquete Athena `vocabulary_download_v5`. La fila CDM de `VOCABULARY.csv` tiene su propia etiqueta de versión y no cambia el CDM v5.4 del proyecto.
- UCUM, Visit y Type Concept no aparecen como casillas en la página de descarga. Athena los incluye en todos los paquetes. Su presencia se comprueba en `VOCABULARY.csv` y en el recuento de filas de `CONCEPT.csv`.
- Una relación o un concepto vigente tiene `invalid_reason` vacío, `valid_start_date` menor o igual que la fecha de validez y `valid_end_date` mayor o igual que esa fecha. Un destino estándar válido tiene además `standard_concept` = S y el concepto vigente.
- `concept_code` se conserva como texto. No se ha convertido ningún código a número.

## Vocabularios pedidos

| vocabulary_id | En el paquete | Versión | Filas en CONCEPT |
| --- | --- | --- | --- |
| SNOMED | sí | 2026-02-01 SNOMED CT International Edition; 2026-03-01 SNOMED CT US Edition; 2026-04-08 SNOMED CT UK Edition | 1106309 |
| ICD9CM | sí | ICD9CM v32 master descriptions | 17564 |
| ICD10CM | sí | ICD10CM FY2027 code descriptions | 100273 |
| LOINC | sí | LOINC 2.82 | 287814 |
| UCUM | sí | Version 1.8.2 | 1130 |
| Type Concept | sí | Type Concept 20260202 | 81 |
| Visit | sí | Visit 20211216 | 20 |
| ATC | sí | ATC 2026-02-01 | 7327 |
| RxNorm | sí | RxNorm 20260601 | 316330 |
| RxNorm Extension | sí | RxNorm Extension 2026-06-05 | 2171452 |
| Nebraska Lexicon | sí | Nebraska Lexicon 20190816 | 465801 |
| Gender | sí |  | 5 |
| Race | sí | Version 1.0 | 1409 |
| Ethnicity | sí | Ethnicity 20250807 | 150 |

RxNorm está en el paquete: RxNorm 20260601, 316330 filas en CONCEPT. Un destino `Maps to` cuyo concepto no está en `CONCEPT.csv` se conserva sin nombre y sin dominio. No se ha inventado el concepto de destino.

CPT4, NDC, HCPCS, ICD9Proc no están en `VOCABULARY.csv`.

## Todos los vocabularios del paquete

| vocabulary_id | Versión | Filas en CONCEPT |
| --- | --- | --- |
| ATC | ATC 2026-02-01 | 7327 |
| CDM | CDM v6.0.0 | 1109 |
| Cohort Type |  | 0 |
| Concept Class |  | 433 |
| Condition Status |  | 22 |
| Condition Type |  | 118 |
| Cost |  | 51 |
| Cost Type |  | 8 |
| Death Type |  | 14 |
| Device Type |  | 4 |
| Domain |  | 65 |
| Drug Type |  | 16 |
| Episode | Episode 20201014 | 20 |
| Ethnicity | Ethnicity 20250807 | 150 |
| Gender |  | 5 |
| ICD10CM | ICD10CM FY2027 code descriptions | 100273 |
| ICD9CM | ICD9CM v32 master descriptions | 17564 |
| Korean Revenue Code |  | 7 |
| LOINC | LOINC 2.82 | 287814 |
| Language | Language 20221030 | 1 |
| Meas Type |  | 12 |
| Metadata |  | 2 |
| Nebraska Lexicon | Nebraska Lexicon 20190816 | 465801 |
| None | v5.0 29-AUG-26 | 1 |
| Note Type |  | 10 |
| OSM | OSM Release 2019-02-21 | 203339 |
| Obs Period Type |  | 6 |
| Observation Type |  | 29 |
| Plan |  | 11 |
| Plan Stop Reason |  | 13 |
| Procedure Type |  | 97 |
| Race | Version 1.0 | 1409 |
| Relationship |  | 746 |
| RxNorm | RxNorm 20260601 | 316330 |
| RxNorm Extension | RxNorm Extension 2026-06-05 | 2171452 |
| SNOMED | 2026-02-01 SNOMED CT International Edition; 2026-03-01 SNOMED CT US Edition; 2026-04-08 SNOMED CT UK Edition | 1106309 |
| SOPT | SOPT Version 9.2 | 168 |
| Sponsor |  | 6 |
| Type Concept | Type Concept 20260202 | 81 |
| UB04 Point of Origin |  | 23 |
| UB04 Pri Typ of Adm |  | 6 |
| UB04 Pt dis status |  | 55 |
| UB04 Typ bill |  | 298 |
| UCUM | Version 1.8.2 | 1130 |
| US Census | US Census 2017 Release | 13 |
| Visit | Visit 20211216 | 20 |
| Visit Type |  | 18 |
| Vocabulary |  | 155 |

Las licencias de SNOMED CT, LOINC, RxNorm, RxNorm Extension y del resto de fuentes siguen siendo las de cada editor. El paquete se usa solo para esta evaluación local.

Filas mal formadas vistas durante la lectura: ninguna.
