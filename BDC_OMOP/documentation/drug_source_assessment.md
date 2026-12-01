# Evaluación de fuentes para DRUG_EXPOSURE

Exploración de las tres tablas de prescripciones. El mapeo usado por el ETL está en `documentation/mappings/drug_product_mapping.csv` y `drug_route_mapping.csv`. Este informe conserva la evaluación de las fuentes. Un código con más de un destino estándar no se reduce a un solo ingrediente salvo las 19 combinaciones ATC revisadas.

Referencia: OMOP CDM v5.4, tabla DRUG_EXPOSURE, https://ohdsi.github.io/CommonDataModel/cdm54.html#drug_exposure.

`drug_exposure_end_date` es la fecha en la que termina la exposición. Si la fuente no la trae, el CDM permite inferirla a partir del inicio y de una duración, pero esta exploración no infiere ninguna. `verbatim_end_date` es la fecha de fin tal como aparece en la fuente, o queda vacía si no aparece. `days_supply` es el suministro registrado en la prescripción o la dispensación. No se calcula a partir de otras columnas. Una duración de tratamiento, un suministro, una cantidad dispensada, una dosis, una frecuencia y una vía no son el mismo dato.

Las fechas de fin de prescripción no entraron en VISIT_OCCURRENCE. Que una prescripción termine después de la visita derivada no se trata como un error y no se recorta.

## Estructura

| Hospital | Archivo | Filas | Columnas | Nombres |
| --- | --- | --- | --- | --- |
| Hospital 1 | farmacos_hospital1.csv | 3275 | 15 | NHC, idEpisodi, idPrec, Descripcion_farmaco, FrecUso, IniDiaPres, FinDiaPres, IniHourPres, FinHourPres, idViaAdm, Local_Drugname, code_ATC, DiaSumMin, DiaSumMax, dias_tratamiento |
| Hospital 2 | farmacos_hospital2.csv | 3064 | 9 | paciente_id, episodio_id, prescripcion_id, text_farmaco, codigo_atc, frecuencia_farmaco, via_administracion, fecha_hora_inicio, fecha_hora_fin |
| Hospital 3 | farmacos_hospital3.csv | 1795 | 9 | id_drugp, id_px, id_epi, codi_snomed, nom_drug, frec_snomed, route_snomed, fecha_inicio, fecha_fin |

## Valores ausentes

| Hospital | Columna | Ausentes | Filas |
| --- | --- | --- | --- |
| Hospital 1 | FrecUso | 42 | 3275 |
| Hospital 1 | DiaSumMin | 904 | 3275 |
| Hospital 1 | DiaSumMax | 904 | 3275 |
| Hospital 1 | dias_tratamiento | 904 | 3275 |

## Identificadores

| Hospital | Filas | Identificadores de prescripción | Pacientes | Episodios | Códigos |
| --- | --- | --- | --- | --- | --- |
| Hospital 1 | 3275 | 3042 | 89 | 181 | 260 |
| Hospital 2 | 3064 | 2724 | 81 | 168 | 224 |
| Hospital 3 | 1795 | 1795 | 78 | 158 | 173 |

Grupos duplicados exactos, comparando todas las columnas: 0 grupos y 0 filas.
Grupos con el mismo paciente, episodio, código, descripción, fechas, frecuencia y vía: 80 grupos y 177 filas. No se eliminan.
Identificadores de prescripción que aparecen en más de una fila: 416. Una prescripción puede contener más de un medicamento. No se parte una fila en varias exposiciones.

## Fechas

| Hospital | Filas | invalid_start | invalid_end | missing_end | end_before_start | start_before_birth | start_after_death | end_after_death | end_after_derived_visit | start_outside_derived_visit | episode_not_in_visit | episode_person_mismatch | person_not_in_person |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Hospital 1 | 3275 | 0 | 0 | 0 | 0 | 0 | 552 | 552 | 297 | 0 | 0 | 0 | 0 |
| Hospital 2 | 3064 | 0 | 0 | 0 | 0 | 0 | 398 | 403 | 243 | 0 | 0 | 0 | 0 |
| Hospital 3 | 1795 | 0 | 0 | 0 | 0 | 0 | 425 | 425 | 114 | 0 | 0 | 0 | 0 |

En Hospital 1, DiaSumMin y DiaSumMax contienen fechas. De 2371 filas con alguno de esos campos, 1960 tienen DiaSumMin igual al inicio y 1711 tienen DiaSumMax igual al fin. No se leen como dosis.
`dias_tratamiento` se comparó con las fechas en 2371 filas. Coincide con el recuento inclusivo en 900, con la diferencia sin contar el día final en 207, y con otra cifra en 1264. No se copia a `days_supply`.

Si una fecha de fin falta, las opciones compatibles con el CDM quedan abiertas y no se aplican: dejar `verbatim_end_date` vacío; no calcular `days_supply`; no igualar el fin al inicio salvo que una revisión diga que la fuente documenta una administración única. `drug_exposure_end_date` es obligatorio, así que el ETL posterior necesita una regla explícita antes de cargar esas filas.

## Mapeo de medicamentos

Los concept_id salen del paquete Athena evaluado el 2026-11-29. Un concepto ATC con `standard_concept` C es clasificación y no se propone como `drug_concept_id`. No se inventa concentración, forma, principio activo ni dosis para elegir un RxNorm.

| Hospital | Códigos | Filas | Encontrados | Con destino Drug | Un destino | Varios destinos | Sin destino Drug | Fuente ATC clasificación | Con algún RxNorm | Con algún RxNorm Extension | Filas con destino | Filas con un destino | Filas con varios destinos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Hospital 1 | 260 | 3275 | 251 | 238 | 227 | 11 | 22 | 245 | 238 | 0 | 2994 | 2910 | 84 |
| Hospital 2 | 224 | 3064 | 217 | 207 | 194 | 13 | 17 | 213 | 207 | 0 | 2693 | 2610 | 83 |
| Hospital 3 | 173 | 1795 | 173 | 168 | 168 | 0 | 5 | 0 | 166 | 2 | 1702 | 1702 | 0 |

ATC distinto, uniendo Hospital 1 y Hospital 2: 320 códigos, 311 encontrados, 305 con concepto fuente Drug de clasificación, 296 con al menos un destino estándar Drug, 296 con algún destino RxNorm, 0 con algún destino RxNorm Extension, 19 con más de un destino y 24 sin destino estándar Drug. Destinos ausentes de CONCEPT.csv: 0.

Una fila con un solo destino Drug es una propuesta, no un mapeo aprobado. Una fila con varios destinos no genera una exposición por destino.

Clases de los destinos estándar Drug, contadas por código y hospital:

| Hospital | concept_class_id | Códigos |
| --- | --- | --- |
| Hospital 1 | Ingredient | 249 |
| Hospital 2 | Ingredient | 220 |
| Hospital 3 | Clinical Drug | 136 |
| Hospital 3 | Clinical Drug Form | 1 |
| Hospital 3 | Quant Clinical Drug | 31 |

Pares de hospital y código con varios destinos Drug: 24. Corresponden a los 19 códigos ATC distintos ya contados arriba. 24 de esos pares tienen solo destinos de clase Ingredient. Es una hipótesis de combinación, no una decisión: la descripción puede nombrar un producto y no cada principio activo. No se elige un destino y no se crea una exposición por destino.

Hospital 1 tiene 605 códigos locales y 19 identificadores de vía. No son códigos Athena. Una coincidencia numérica con RxNorm, ICD9CM u otro vocabulario no es un mapeo y no se usa.

## Vía y frecuencia

Hospital 1 guarda la frecuencia como texto y la vía como un identificador numérico local. Hospital 2 guarda las dos como texto. Hospital 3 guarda códigos SNOMED. No hay un diccionario local de esos identificadores en los archivos fuente.

| Hospital | Campo | Valores distintos | Más frecuentes |
| --- | --- | --- | --- |
| Hospital 1 | frequency | 56 | DE-0-0 (495); C/24H (489); C/8H (445); C/12H (320); UNICA (252); DE-0-CE (231); 0-0-CE (188); C/24H(21H) (148) |
| Hospital 1 | route | 19 | 100 (1651); 150 (724); 350 (397); 140 (311); 221 (103); 205 (21); 400 (12); 226 (9) |
| Hospital 2 | frequency | 38 | Cada 24 horas (1198); Cada 8 horas (545); Cada 12 horas (332); Dosis unica (291); Dos veces al día: desayuno y cena (216); Administración Continuo (171); Cada 24 horas al acostarse (69); Cada 6 horas (56) |
| Hospital 2 | route | 15 | vía oral (1306); vía intravenosa (748); perfusión intravenosa (570); vía subcutánea (320); vía inhalatoria (59); nebulización (15); vía transdérmica (12); uso cutáneo (7) |
| Hospital 3 | frequency | 18 | 229797004 (531); 396125000 (363); 307469008 (279); 421589008 (165); 307486002 (143); 307470009 (115); 307468000 (56); 396146009 (43) |
| Hospital 3 | route | 12 | 26643006 (844); 47625008 (523); 34206005 (284); 447694001 (88); 445141005 (27); 14152002 (11); 54471007 (6); 37839007 (4) |

Códigos SNOMED de frecuencia o vía en Hospital 3: 30. Encontrados en Athena: 30. Con un destino estándar vigente: 30.
Dominios de los destinos de frecuencia: Meas Value 17, Observation 1. Son valores de frecuencia, no dosis.
Dominios de los destinos de vía: Procedure 2, Route 10. Solo un destino del dominio Route puede proponerse para `route_concept_id`. Los destinos Procedure no se usan como vía.

## Propuesta de campos

Una fila fuente produciría una fila. El identificador se asignaría después de ordenar por hospital y fila fuente, desde 1. `drug_type_concept_id` sería 0 porque la fuente no documenta si el registro es una prescripción escrita, una dispensación o una administración. No se asume que el medicamento se administró o se consumió.

| Campo | Propuesta |
| --- | --- |
| drug_exposure_id | Nuevo entero, ordenado por hospital y fila fuente. |
| person_id | El identificador original del paciente. |
| drug_concept_id | 0 hasta que una revisión apruebe un único destino Drug. Un ATC de clasificación no se usa. |
| drug_exposure_start_date | La fecha de inicio original. |
| drug_exposure_start_datetime | La fecha y la hora cuando hay hora, incluida 00:00:00 si consta. Vacío si no hay hora. |
| drug_exposure_end_date | La fecha de fin original cuando existe. Si falta, no se infiere en esta exploración. |
| drug_exposure_end_datetime | La fecha y la hora de fin cuando hay hora. Vacío si no hay hora. |
| verbatim_end_date | La fecha de fin de la fuente, sin hora. Vacío si la fuente no la trae. |
| drug_type_concept_id | 0. |
| stop_reason | Vacío. La fuente no trae un motivo de suspensión. |
| refills | Vacío. |
| quantity | Vacío. La descripción puede contener una cantidad, pero no se extrae. |
| days_supply | Vacío. `dias_tratamiento` no es un suministro dispensado. |
| sig | Vacío. La frecuencia queda en el linaje hasta que se apruebe un concepto. |
| route_concept_id | Vacío hasta que se apruebe el destino de la vía. El texto o el código queda en `route_source_value`. |
| lot_number | Vacío. |
| provider_id | Vacío. |
| visit_occurrence_id | El episodio, que ya es el identificador de la visita. |
| visit_detail_id | Vacío. |
| drug_source_value | El código ATC o SNOMED original. |
| drug_source_concept_id | El concepto fuente vigente cuando el código existe. 0 si no existe. |
| route_source_value | El texto o el código de vía original. |
| dose_unit_source_value | Vacío. No hay una unidad de dosis separada de la descripción. |

`drug_lineage.csv` conservaría el hospital, el archivo, la fila, el identificador de prescripción, la descripción, el código local, la terminología, el inicio y el fin con su hora, la vía, la frecuencia, `dias_tratamiento`, DiaSumMin, DiaSumMax, el concepto fuente, los destinos estándar sin elegir cuando hay varios, la evidencia y la limitación.

## Decisiones que necesitan revisión

- Aprobar o no cada código con un único destino Drug.
- No generar una exposición por cada destino de un código con varios destinos.
- Confirmar si los destinos que son solo Ingredient representan una combinación.
- Decidir la regla de `drug_exposure_end_date` cuando la fecha de fin falta, sin inventar una duración.
- Decidir si los códigos SNOMED de vía tienen un destino del dominio Route.
- Dejar la frecuencia, la dosis y `dias_tratamiento` fuera de los campos oficiales hasta esa revisión.
- Mantener `drug_type_concept_id` en 0.
