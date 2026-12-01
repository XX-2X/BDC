# Evaluación semántica con el paquete Athena

Evaluación corregida. No se ha creado CONDITION_OCCURRENCE.csv ni MEASUREMENT, y no se ha implementado su ETL. La hoja CONDITION_OCCURRENCE del STTM se escribe en esta misma ejecución. El dominio opcional recomendado es DRUG_EXPOSURE; no se implementa.

Un código con varios destinos Condition vigentes conserva todos. No se ha tomado el primero. En un código de dominio mixto se conservan los destinos Condition y el resto queda en el registro auxiliar. Un destino que no es Condition no se fuerza a CONDITION_OCCURRENCE. `Maps to value` no se usa como condition_concept_id.

La regla de cada concepto es: si tiene relaciones `Maps to` vigentes, los destinos estándar vigentes de esas relaciones son los candidatos. Si no tiene ninguna `Maps to` vigente y el concepto fuente es estándar vigente, el candidato es el propio concepto. `Maps to value` se registra aparte y no se usa como concepto de condición. Si el concepto vigente no aporta destino y un concepto histórico del mismo código sí tiene un `Maps to` vigente hacia un estándar actual, se conserva ese mapa histórico.

Filas de diagnóstico leídas: 13415. Códigos distintos con vocabulario reconocido: 2827.

## Cobertura por hospital

| Hospital | Filas | Códigos distintos | Filas con un solo destino Condition | % filas |
| --- | --- | --- | --- | --- |
| Hospital 1 | 5328 | 1367 | 3893 | 73.1 |
| Hospital 2 | 3843 | 925 | 2970 | 77.3 |
| Hospital 3 | 4244 | 1245 | 3024 | 71.3 |

## Disposición de las filas

| Disposición | Filas | % filas | Códigos |
| --- | --- | --- | --- |
| SINGLE_CONDITION_TARGET | 9887 | 73.7 | 2282 |
| MULTIPLE_CONDITION_TARGETS | 285 | 2.1 | 101 |
| NON_FOCUS_ONLY | 1802 | 13.4 | 250 |
| MIXED_DOMAIN | 22 | 0.2 | 6 |
| NO_VALID_STANDARD_TARGET | 1417 | 10.6 | 187 |
| NOT_FOUND | 2 | 0.0 | 1 |

`NON_FOCUS_ONLY` significa que todos los destinos estándar vigentes están fuera de Condition y la fila no entra en CONDITION_OCCURRENCE. `MIXED_DOMAIN` significa que hay al menos un destino Condition y otro de otro dominio: los destinos Condition sí entran y los demás se documentan aparte. `Maps to value` no se usa como concepto de condición.

Códigos sin destino `Maps to` estándar y con al menos un `Maps to value` vigente: 159.

| Vocabulario | Código | Filas | Nombre fuente |
| --- | --- | --- | --- |
| ICD9CM | V45.82 | 49 | Percutaneous transluminal coronary angioplasty status |
| ICD10CM | Z95.0 | 47 | Presence of cardiac pacemaker |
| ICD10CM | Z87.440 | 43 | Personal history of urinary (tract) infections |
| ICD10CM | Z86.73 | 39 | Personal history of transient ischemic attack (TIA), and cerebral infarction wit |
| ICD10CM | Z86.718 | 38 | Personal history of other venous thrombosis and embolism |
| ICD9CM | V13.02 | 36 | Personal history, urinary (tract) infection |
| ICD10CM | Z92.89 | 34 | Personal history of other medical treatment |
| ICD10CM | Z86.19 | 33 | Personal history of other infectious and parasitic diseases |

## Grupos solapados

Un código puede estar en más de un grupo. Los recuentos de esta tabla no se suman.

| Grupo | Códigos | Filas |
| --- | --- | --- |
| not_found | 1 | 2 |
| standard_focus_domain | 700 | 2736 |
| nonstandard_with_focus_map | 1689 | 7458 |
| other_domain | 256 | 1824 |
| multiple_valid_targets | 107 | 307 |
| has_maps_to_value | 174 | 1373 |
| deprecated_or_invalid | 27 | 136 |
| no_valid_mapping | 187 | 1417 |
| historical_only | 27 | 136 |
| official_one_to_many | 101 | 285 |

## Filas por hospital y dominio de destino

Una fila con varios dominios se cuenta en cada dominio.

| Hospital | Dominio de destino | Filas |
| --- | --- | --- |
| Hospital 1 | Condition | 4039 |
| Hospital 1 | Measurement | 35 |
| Hospital 1 | Observation | 626 |
| Hospital 1 | Procedure | 10 |
| Hospital 2 | Condition | 2981 |
| Hospital 2 | Measurement | 17 |
| Hospital 2 | Observation | 492 |
| Hospital 2 | Procedure | 5 |
| Hospital 3 | Condition | 3174 |
| Hospital 3 | Measurement | 35 |
| Hospital 3 | Observation | 598 |
| Hospital 3 | Procedure | 6 |

## Códigos no encontrados (1 códigos)

| Vocabulario | Código | Filas |
| --- | --- | --- |
| SNOMED | 1104821000000100 | 2 |

## Códigos con varios destinos Condition (101 códigos)

| Vocabulario | Código | Filas | Destinos |
| --- | --- | --- | --- |
| ICD9CM | E878.0 | 29 | 201461 Disorder affecting transplanted structure; 434814 Late effect of medical and surgical care complication |
| ICD10CM | J69.0 | 12 | 4110180 Pneumonitis caused by inhalation of vomitus; 4112839 Pneumonitis caused by inhalation of regurgitated food |
| ICD9CM | E878.1 | 12 | 434814 Late effect of medical and surgical care complication; 435149 Complication of internal device |
| ICD10CM | E11.42 | 9 | 37017432 Polyneuropathy due to type 2 diabetes mellitus; 201826 Type 2 diabetes mellitus |
| ICD10CM | Z90.49 | 9 | 4201745 Disorder of digestive system; 42537748 Acquired absence of organ |
| ICD9CM | 715.36 | 9 | 72990 Localized osteoarthrosis uncertain if primary OR secondary; 4324765 Arthropathy of knee joint |
| ICD10CM | E11.22 | 8 | 43531578 Chronic kidney disease due to type 2 diabetes mellitus; 201826 Type 2 diabetes mellitus |
| ICD10CM | E11.65 | 8 | 37016349 Hyperglycemia due to type 2 diabetes mellitus; 201826 Type 2 diabetes mellitus |
| ICD10CM | J10.1 | 8 | 46273463 Upper respiratory tract infection caused by influenza virus; 36714388 Influenza caused by seasonal influenza virus |
| ICD9CM | 440.21 | 8 | 315558 Atherosclerosis of arteries of the extremities; 442774 Intermittent claudication |
| ICD10CM | E11.319 | 7 | 443733 Disorder of eye due to type 2 diabetes mellitus; 201826 Type 2 diabetes mellitus |
| ICD9CM | 715.35 | 7 | 72990 Localized osteoarthrosis uncertain if primary OR secondary; 444206 Arthropathy of pelvis |
| ICD10CM | C83.39 | 6 | 440058 Malignant lymphoma of extranodal AND/OR solid organ site; 432574 Diffuse large B-cell lymphoma |
| ICD10CM | E11.51 | 6 | 443729 Peripheral circulatory disorder due to type 2 diabetes mellitus; 201826 Type 2 diabetes mellitus |
| ICD10CM | I50.20 | 6 | 319835 Congestive heart failure; 443580 Systolic heart failure |

## Descripciones del Hospital 2

La comparación usa el nombre oficial y los sinónimos Athena del código, en cualquier idioma presente en `CONCEPT_SYNONYM`. Una descripción distinta no se marca como contradicción por el cambio de idioma, una abreviatura o un sinónimo.

Compatible: el texto normalizado coincide con el nombre o un sinónimo, está contenido de forma estrecha, o todos sus tokens de contenido están en el nombre oficial o en un sinónimo. Similitud léxica: el texto es casi el mismo que el nombre oficial, aunque coincida exactamente con el nombre de otro concepto; eso no se trata como contradicción. Posible desajuste semántico: el texto coincide exactamente con otro concepto indexado y no se parece al nombre de este código. Incierto: el texto difiere y no hay evidencia suficiente. Una descripción vacía se cuenta como ausente. Ninguna clase verifica clínicamente la fila y ninguna cambia el código fuente.

Grupos del Hospital 2 con el mismo paciente, episodio, terminología, código y fecha, y con descripciones distintas: 35. Filas en esos grupos: 70. Se conservan todas.

Códigos del Hospital 2 con más de una descripción, contando el texto vacío como un valor: 171.

| Clase | Descripciones distintas | Filas |
| --- | --- | --- |
| compatible | 198 | 659 |
| lexical_similarity | 45 | 109 |
| missing | 130 | 347 |
| possible_semantic_mismatch | 1 | 1 |
| uncertain | 774 | 2725 |
| code_not_found | 1 | 2 |

Descripciones con posible desajuste semántico: 1. No se confirman como contradicción clínica. Muestra de hasta 15, ordenadas por filas:

| Vocabulario | Código | Nombre oficial | Descripción fuente | Filas | Motivo |
| --- | --- | --- | --- | --- | --- |
| SNOMED | 123979008 | Abnormal body temperature | FIEBRE | 1 | description equals another indexed concept and is not lexically close to this code: SNOMED 386661006 |

Los códigos SNOMED 21107000 y 127348004 se inspeccionan como ejemplos de inconsistencia probable en la fuente. El mapeo reproducible sigue siendo el concepto oficial del código. No se cambia el código a partir de la descripción y no se presenta la comparación como validación clínica.

SNOMED 21107000. Nombre oficial: Passenger in vehicular AND/OR traffic accident.

| Descripción fuente | Filas | Clase |
| --- | --- | --- |
| COLOCAC.Y AJUSTE DE CATETER DE DIALISIS | 1 | uncertain |
| ESTADO DE DIALISIS RENAL | 4 | uncertain |
| HIST PERSONAL DE ALERGIA A OTRO AGENTE A | 9 | uncertain |
| HIST PERSONAL DE CIRUGIA CARDIACA Y DE L | 2 | uncertain |
| HIST PERSONAL DE LESION | 2 | uncertain |
| PERSONA QUE VIVE EN RESIDENCIA | 1 | uncertain |
| SUSTITUCION DE ARTICULACION DE CADERA | 3 | uncertain |
| SUSTITUCION DE CRISTALINO | 3 | uncertain |

SNOMED 127348004. Nombre oficial: Motor vehicle accident victim.

| Descripción fuente | Filas | Clase |
| --- | --- | --- |
| ESTADO COLOSTOMIA | 2 | uncertain |
| ESTADO ILEOSTOMIA | 3 | uncertain |
| OTROS PROBLEMAS URINARIOS | 1 | uncertain |
| PERSONA QUE VIVE SOLA | 6 | uncertain |
| SUSTITUCION DE VALVULA CARDIACA | 1 | uncertain |


## Signos vitales

No se asigna ninguna unidad a partir del valor numérico. Los archivos de signos no traen columna de unidad. La búsqueda por `concept_code` es la consulta principal. En el Hospital 1, 0 de 7 valores existen como `concept_code` de Nebraska Lexicon. 6 coinciden con un `concept_id` de Nebraska Lexicon. Esa coincidencia se documenta aparte y no se aprueba como mapeo: el campo se ha leído como código, no como identificador OMOP.

| Hospital | Valor fuente | Filas | Hallazgos por código | Dominio | invalid_reason | Disposición | Dominios destino |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hospital 1 | 1036717 | 3 | 0 |  |  | NOT_FOUND |  |
| Hospital 1 | 3150728 | 1372 | 0 |  |  | NOT_FOUND |  |
| Hospital 1 | 3155693 | 340 | 0 |  |  | NOT_FOUND |  |
| Hospital 1 | 3162060 | 1323 | 0 |  |  | NOT_FOUND |  |
| Hospital 1 | 3325484 | 83 | 0 |  |  | NOT_FOUND |  |
| Hospital 1 | 3423210 | 174 | 0 |  |  | NOT_FOUND |  |
| Hospital 1 | 3437887 | 537 | 0 |  |  | NOT_FOUND |  |
| Hospital 2 | FREC_RESP | 1103 | 0 |  |  |  |  |
| Hospital 2 | PESO | 112 | 0 |  |  |  |  |
| Hospital 2 | PRESN_DIA | 1436 | 0 |  |  |  |  |
| Hospital 2 | PRESN_SIS | 628 | 0 |  |  |  |  |
| Hospital 2 | PULSIOX | 367 | 0 |  |  |  |  |
| Hospital 2 | TALLA | 3 | 0 |  |  |  |  |
| Hospital 2 | TEMP_AXI | 134 | 0 |  |  |  |  |
| Hospital 3 | 104847001 | 299 | 1 | Measurement |  | SINGLE_MEASUREMENT_TARGET | Measurement |
| Hospital 3 | 162913005 | 1241 | 1 | Measurement | D | NO_VALID_STANDARD_TARGET |  |
| Hospital 3 | 174255007 | 1223 | 1 | Measurement |  | SINGLE_MEASUREMENT_TARGET | Measurement |
| Hospital 3 | 251070002 | 575 | 1 | Measurement |  | SINGLE_MEASUREMENT_TARGET | Measurement |
| Hospital 3 | 27113001 | 33 | 1 | Measurement |  | SINGLE_MEASUREMENT_TARGET | Measurement |
| Hospital 3 | 415882003 | 193 | 1 | Measurement |  | SINGLE_MEASUREMENT_TARGET | Measurement |
| Hospital 3 | 56907001 | 2 | 1 | Observation |  | NON_FOCUS_ONLY | Observation |

Coincidencias del valor del Hospital 1 con `concept_id`, sin aprobar el mapeo:

| Valor | Filas | concept_id | concept_code | Nombre | Dominio | invalid_reason | Destinos estándar vigentes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3150728 | 1372 | 3150728 | 364063000 | Rate of respiration | Observation | D | 4313591 Respiratory rate [Measurement] |
| 3155693 | 340 | 3155693 | 393077003 | Pulse oximetry monitoring | Procedure | D |  |
| 3162060 | 1323 | 3162060 | 67726005 | Diastolic arterial pressure | Observation | D | 4154790 Diastolic blood pressure [Measurement] |
| 3325484 | 83 | 3325484 | 27113001 | Body weight | Observation | D | 4099154 Body weight [Measurement] |
| 3423210 | 174 | 3423210 | 415882003 | Core body temperature measured in axillary region | Observation | D | 4188706 Axillary temperature [Measurement] |
| 3437887 | 537 | 3437887 | 271649006 | SAP - Systolic arterial pressure | Measurement | D | 4152194 Systolic blood pressure [Measurement] |

Valores del Hospital 1 que no coinciden ni con un concept_code ni con un concept_id: 1036717.

Para los siete nombres locales del Hospital 2 se ha buscado el texto exacto, ya normalizado en minúsculas, como nombre o sinónimo de un concepto estándar vigente de LOINC o SNOMED. El resultado es una búsqueda, no un mapeo aprobado.

| Nombre local | Texto buscado | vocabulary_id | concept_id | Código | Nombre | Dominio |
| --- | --- | --- | --- | --- | --- | --- |
| PRESN_DIA | diastolic blood pressure | LOINC | 3012888 | 8462-4 | Diastolic blood pressure | Measurement |
| PRESN_DIA | diastolic blood pressure | SNOMED | 4154790 | 271650006 | Diastolic blood pressure | Measurement |
| PRESN_SIS | systolic blood pressure | LOINC | 3004249 | 8480-6 | Systolic blood pressure | Measurement |
| PRESN_SIS | systolic blood pressure | SNOMED | 4152194 | 271649006 | Systolic blood pressure | Measurement |
| FREC_RESP | respiratory rate | LOINC | 3024171 | 9279-1 | Respiratory rate | Measurement |
| FREC_RESP | respiratory rate | SNOMED | 4313591 | 86290005 | Respiratory rate | Measurement |
| TEMP_AXI | axillary temperature | LOINC | 3025085 | 8328-7 | Axillary temperature | Measurement |
| TEMP_AXI | axillary temperature | SNOMED | 4188706 | 415882003 | Axillary temperature | Measurement |
| PESO | body weight | LOINC | 3025315 | 29463-7 | Body weight | Measurement |
| PESO | body weight | SNOMED | 4099154 | 27113001 | Body weight | Measurement |
| TALLA | body height | SNOMED | 607590 | 1153637007 | Body height | Measurement |
| TALLA | body height | LOINC | 3036277 | 8302-2 | Body height | Measurement |

Búsquedas exactas sin coincidencia: PULSIOX / oxygen saturation; TEMP_AXI / temperature of axilla.

## Medicamentos

| Hospital | Vocabulario | Códigos | Filas | Códigos encontrados | Con destino Drug | Con más de un destino | Con destino ausente del paquete |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hospital 1 | ATC | 260 | 3275 | 251 | 238 | 11 | 0 |
| Hospital 2 | ATC | 224 | 3064 | 217 | 207 | 13 | 0 |
| Hospital 3 | SNOMED | 173 | 1795 | 173 | 168 | 0 | 0 |

RxNorm está en el paquete. De 320 códigos ATC distintos, 311 se han encontrado. 305 tienen un concepto fuente de dominio Drug con `standard_concept` C, así que el código ATC no se usa como concepto estándar de la fila. 296 tienen al menos un destino estándar vigente en dominio Drug: 296 incluyen algún destino RxNorm y 0 algún destino RxNorm Extension. 19 tienen más de un destino estándar vigente; no se elige uno. 24 no tienen destino estándar vigente verificable. 0 tienen algún concept_id de destino que no está en `CONCEPT.csv`. No se ha inventado ningún concepto.

## Laboratorio

Códigos LOINC distintos del Hospital 2: 97. Filas: 4050. Encontrados en LOINC: 97. Con un solo destino estándar Measurement, o siendo ya ese concepto: 97.

| Hospital | Resultado UCUM | Textos distintos | Filas |
| --- | --- | --- | --- |
| Hospital 1 | exact | 9 | 2206 |
| Hospital 1 | case_differs_not_used | 2 | 216 |
| Hospital 1 | not_found | 10 | 1727 |
| Hospital 1 | missing | 1 | 143 |
| Hospital 2 | exact | 9 | 2078 |
| Hospital 2 | case_differs_not_used | 3 | 208 |
| Hospital 2 | not_found | 10 | 1660 |
| Hospital 2 | missing | 1 | 104 |
| Hospital 3 | exact | 11 | 1995 |
| Hospital 3 | case_differs_not_used | 3 | 197 |
| Hospital 3 | not_found | 12 | 1561 |
| Hospital 3 | missing | 1 | 123 |

La coincidencia UCUM es exacta, respetando mayúsculas. Una variante que solo cambia las mayúsculas se anota y no se usa como mapa. No se ha traducido el texto de la unidad.

Los códigos locales de laboratorio del Hospital 1 y del Hospital 3 se han buscado como `concept_code` en todos los vocabularios del paquete. Una coincidencia de cadena no es un mapeo.

Códigos locales distintos: 261. Códigos cuya cadena aparece en algún vocabulario del paquete: 0.

## Filas previstas de CONDITION_OCCURRENCE

El recuento aplica la política de mapeo y no escribe la tabla clínica. Un destino Condition vigente cuenta como una fila de salida. Un código de varios destinos Condition conserva todos. Un código mixto conserva solo los destinos Condition. Un código cuyo dominio fuente vigente es Condition y no tiene destino estándar cuenta como una fila con condition_concept_id 0. Un código de otro dominio no entra. Un código no encontrado, un destino ausente del paquete o una ambigüedad entre conceptos fuente queda en revisión y no suma filas.

Filas de origen: 13415. Filas previstas de CONDITION_OCCURRENCE: 10580. Filas de origen dejadas en revisión: 2.

| Ruta | Filas de origen | Filas CONDITION_OCCURRENCE | Filas posibles si se aceptara la ambigüedad |
| --- | --- | --- | --- |
| auxiliary_non_condition | 1802 | 0 | 0 |
| auxiliary_source_domain_not_condition | 1324 | 0 | 0 |
| condition_targets | 10172 | 10465 | 10465 |
| condition_targets_mixed_domain | 22 | 22 | 22 |
| review_code_not_found | 2 | 0 | 0 |
| unmapped_condition_concept_0 | 93 | 93 | 93 |

La ambigüedad de concepto fuente no se convierte en filas. El uno-a-muchos oficial, cuando sale de un solo concepto fuente, sí se conserva entero.

## Maps to value sin Maps to estándar

Códigos con `Maps to value` vigente y sin destino estándar de `Maps to`: 159. `Maps to value` no se convierte en condition_concept_id.

| Motivo principal | Códigos |
| --- | --- |
| no_maps_to_relationship | 159 |

Relaciones `Maps to` almacenadas para los conceptos consultados: 3343. Vigentes: 3343. Con `invalid_reason`: 0. Caducadas por `valid_end_date`: 0. Con `valid_start_date` posterior a la fecha de validez: 0. Vigentes cuyo concepto de destino no está en CONCEPT.csv: 1. Una relación vigente con destino ausente se cuenta como destino no resuelto y no como destino estándar.

Ese destino ausente es el concept_id 4155650. La relación sale del concepto Nebraska Lexicon 393077003 (concept_id 3155693, dominio Procedure, `invalid_reason` D, nombre de oxímetría). El código de origen del Hospital 1 coincide con ese concept_id y no está aprobado como mapeo. El concepto no tiene otro destino `Maps to` vigente, así que no hay un destino válido que conservar junto al ausente. Ningún código de diagnóstico del proyecto tiene un destino `Maps to` ausente junto a destinos válidos.

Detalle de los códigos pedidos. Cada fila es una relación del paquete, vigente o no.

ICD9CM V45.82: Percutaneous transluminal coronary angioplasty status. Motivo: no_maps_to_relationship. Filas de origen: 49.

| Relación | Vigente | Destino | Encontrado | Nombre | Dominio | Estándar | invalid_reason destino |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Maps to value | yes | 4184832 | yes | Imaging guided percutaneous transluminal angioplasty of coronary arter | Procedure | S |  |

ICD10CM Z95.0: Presence of cardiac pacemaker. Motivo: no_maps_to_relationship. Filas de origen: 47.

| Relación | Vigente | Destino | Encontrado | Nombre | Dominio | Estándar | invalid_reason destino |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Maps to value | yes | 4040722 | yes | Implantation to cardiovascular system | Procedure | S |  |

ICD10CM Z87.440: Personal history of urinary (tract) infections. Motivo: no_maps_to_relationship. Filas de origen: 43.

| Relación | Vigente | Destino | Encontrado | Nombre | Dominio | Estándar | invalid_reason destino |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Maps to value | yes | 81902 | yes | Urinary tract infectious disease | Condition | S |  |

ICD10CM Z86.73: Personal history of transient ischemic attack (TIA), and cerebral infarction without residual deficits. Motivo: no_maps_to_relationship. Filas de origen: 39.

| Relación | Vigente | Destino | Encontrado | Nombre | Dominio | Estándar | invalid_reason destino |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Maps to value | yes | 373503 | yes | Transient cerebral ischemia | Condition | S |  |

## Conceptos de tipo

Los archivos de origen no dicen si el dato procede de una historia clínica electrónica, de una reclamación o de un registro. `condition_type_concept_id` es obligatorio, así que se guarda 0. No se asigna EHR, claim ni registry. La tabla siguiente reúne los conceptos estándar vigentes cuyo nombre contiene una de esas procedencias. La lista completa está en `data/exploration/type_concepts.csv`.

| Vocabulario | concept_id | Nombre | Dominio | Estándar | Vigente |
| --- | --- | --- | --- | --- | --- |
| Type Concept | 32810 | Claim | Type Concept | yes | yes |
| Type Concept | 32811 | Claim authorization | Type Concept | yes | yes |
| Type Concept | 32812 | Claim discharge record | Type Concept | yes | yes |
| Type Concept | 32813 | Claim enrolment record | Type Concept | yes | yes |
| Type Concept | 32815 | Death Certificate | Type Concept | yes | yes |
| Type Concept | 32816 | Dental claim | Type Concept | yes | yes |
| Type Concept | 32817 | EHR | Type Concept | yes | yes |
| Type Concept | 32818 | EHR administration record | Type Concept | yes | yes |
| Type Concept | 32819 | EHR admission note | Type Concept | yes | yes |
| Type Concept | 32820 | EHR ancillary report | Type Concept | yes | yes |
| Type Concept | 32821 | EHR billing record | Type Concept | yes | yes |
| Type Concept | 32822 | EHR chief complaint | Type Concept | yes | yes |
| Type Concept | 32823 | EHR discharge record | Type Concept | yes | yes |
| Type Concept | 32824 | EHR discharge summary | Type Concept | yes | yes |
| Type Concept | 32825 | EHR dispensing record | Type Concept | yes | yes |
| Type Concept | 32826 | EHR emergency room note | Type Concept | yes | yes |
| Type Concept | 32827 | EHR encounter record | Type Concept | yes | yes |
| Type Concept | 32828 | EHR episode record | Type Concept | yes | yes |
| Type Concept | 32829 | EHR inpatient note | Type Concept | yes | yes |
| Type Concept | 32830 | EHR medication list | Type Concept | yes | yes |
| Type Concept | 32831 | EHR note | Type Concept | yes | yes |
| Type Concept | 32832 | EHR nursing report | Type Concept | yes | yes |
| Type Concept | 32833 | EHR order | Type Concept | yes | yes |
| Type Concept | 32834 | EHR outpatient note | Type Concept | yes | yes |
| Type Concept | 32835 | EHR Pathology report | Type Concept | yes | yes |
| Type Concept | 32836 | EHR physical examination | Type Concept | yes | yes |
| Type Concept | 32837 | EHR planned dispensing record | Type Concept | yes | yes |
| Type Concept | 32838 | EHR prescription | Type Concept | yes | yes |
| Type Concept | 32839 | EHR prescription issue record | Type Concept | yes | yes |
| Type Concept | 32840 | EHR problem list | Type Concept | yes | yes |
| Type Concept | 32841 | EHR radiology report | Type Concept | yes | yes |
| Type Concept | 32842 | EHR referral record | Type Concept | yes | yes |
| Type Concept | 32844 | Facility claim | Type Concept | yes | yes |
| Type Concept | 32845 | Facility claim detail | Type Concept | yes | yes |
| Type Concept | 32846 | Facility claim header | Type Concept | yes | yes |
| Type Concept | 32853 | Inpatient claim | Type Concept | yes | yes |
| Type Concept | 32854 | Inpatient claim detail | Type Concept | yes | yes |
| Type Concept | 32855 | Inpatient claim header | Type Concept | yes | yes |
| Type Concept | 32859 | Outpatient claim | Type Concept | yes | yes |
| Type Concept | 32860 | Outpatient claim detail | Type Concept | yes | yes |
| Type Concept | 32861 | Outpatient claim header | Type Concept | yes | yes |
| Type Concept | 32869 | Pharmacy claim | Type Concept | yes | yes |
| Type Concept | 32871 | Professional claim | Type Concept | yes | yes |
| Type Concept | 32872 | Professional claim detail | Type Concept | yes | yes |
| Type Concept | 32873 | Professional claim header | Type Concept | yes | yes |
| Type Concept | 32879 | Registry | Type Concept | yes | yes |
| Type Concept | 32881 | Standard algorithm from claims | Type Concept | yes | yes |
| Type Concept | 32882 | Standard algorithm from EHR | Type Concept | yes | yes |
| Type Concept | 32886 | Vision claim | Type Concept | yes | yes |

| Vocabulario | Conceptos leídos | Estándar vigente |
| --- | --- | --- |
| Type Concept | 81 | 81 |
| Condition Type | 118 | 0 |
| Death Type | 14 | 0 |
| Drug Type | 16 | 0 |
| Meas Type | 12 | 0 |
| Visit Type | 18 | 0 |

## Dominio opcional

La recomendación es DRUG_EXPOSURE. No se implementa en esta ejecución. Los signos vitales se conservan como evidencia de la comparación y no se aprueban como mapeo.

| Criterio | Medicamentos | Signos vitales |
| --- | --- | --- |
| Filas de origen | 8134 | 11181 |
| Identificación por códigos oficiales | ATC, SNOMED y RxNorm están en el paquete | Parcial |
| Hospital 1 | 238/260 códigos ATC con destino Drug | 0/7 códigos Nebraska como concept_code |
| Hospital 2 | 207/224 códigos ATC con destino Drug | Nombres locales sin mapeo aprobado |
| Hospital 3 | 168/173 códigos SNOMED con destino Drug | 5 códigos con algún destino Measurement |
| Información ausente | Dosis, pauta y vía no se mapean | No hay unidades en la fuente |

De 320 códigos ATC distintos, 296 tienen destino estándar Drug y 19 tienen más de un destino. No se elige un destino. Las coincidencias de concept_id de Nebraska Lexicon no se aprueban como mapeo del Hospital 1.

## Archivos

- `documentation/vocabulary_provenance.md`
- `documentation/semantic_assessment.md`
- `documentation/STTM.xlsx` hoja CONDITION_OCCURRENCE
- `data/exploration/diagnosis_codes.csv`
- `data/exploration/diagnosis_targets.csv`
- `data/exploration/diagnosis_rows.csv`
- `data/exploration/maps_to_value_gap.csv`
- `data/exploration/maps_to_value_relationships.csv`
- `data/exploration/type_concepts.csv`
- `data/exploration/h2_description_comparison.csv`
- `data/exploration/h2_possible_duplicate_pairs.csv`
- `data/exploration/drug_codes.csv`
- `data/exploration/drug_targets.csv`
- `data/exploration/lab_loinc_codes.csv`
- `data/exploration/lab_units.csv`
- `data/exploration/lab_local_code_hits.csv`
- `data/exploration/vital_sign_lookup.csv`
- `data/exploration/h2_vital_name_search.csv`
