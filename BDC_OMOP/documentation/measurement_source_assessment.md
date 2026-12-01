# Evaluación de fuentes para MEASUREMENT

Exploración de los tres archivos de laboratorio. No se ha creado `MEASUREMENT.csv`, no se ha añadido la hoja MEASUREMENT al STTM y no se ha aprobado ningún mapeo local. `measurement_concept_id` 0 queda como posibilidad posterior para un código sin significado verificable; no se asigna en esta exploración.

Referencia: OMOP CDM v5.4, tabla MEASUREMENT, https://ohdsi.github.io/CommonDataModel/cdm54.html#measurement.

El convenio del CDM dice que solo entran en MEASUREMENT los registros cuyo valor fuente mapea a un concepto del dominio Measurement. Un resultado ausente puede conservarse como evidencia de que la prueba se realizó. Esta exploración no decide todavía qué filas locales se cargarán.

## 1. Estructura

Registros leídos: 12218.

| Hospital | Archivo | Filas | Columnas |
| --- | --- | --- | --- |
| Hospital 1 | laboratorio_hospital1.csv | 4292 | NHC, Episodio, FechaExtraccion, HoraExtraccion, codigo_local_lab, descripcion_local_lab, resultado, Unidades, rangoMuestra, Normalidad, idPeticionClinica |
| Hospital 2 | laboratorio_hospital2.csv | 4050 | paciente_id, solicitud_lab_id, episodio_id, analitica_loinc, text_analitica, fecha_hora_extraccion, valor_laboratorio, unidad_lab |
| Hospital 3 | laboratorio_hospital3.csv | 3876 | id_lab, id_px, id_epi, idreflab_local, fecha_lab, hora_lab, res_lab, uni_lab, fuera_de_rango |

Identificadores observados:

| Hospital | Paciente | Episodio | Código | Petición |
| --- | --- | --- | --- | --- |
| Hospital 1 | NHC | Episodio | codigo_local_lab | idPeticionClinica, repetido en varias filas de la misma extracción |
| Hospital 2 | paciente_id | episodio_id | analitica_loinc | solicitud_lab_id, repetido en varias filas |
| Hospital 3 | id_px | id_epi | idreflab_local | id_lab, repetido en varias filas; no es un identificador de fila |

Integridad frente a PERSON, DEATH y VISIT_OCCURRENCE ya generados:

| Hospital | Sin fecha | Paciente ausente | Episodio ausente | Paciente distinto | Fecha fuera de la visita | Antes del nacimiento | Después de la muerte |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hospital 1 | 0 | 0 | 0 | 0 | 0 | 0 | 677 |
| Hospital 2 | 0 | 0 | 0 | 0 | 0 | 0 | 483 |
| Hospital 3 | 0 | 0 | 0 | 0 | 0 | 0 | 737 |

Una fecha fuera de la visita o posterior a la muerte se conserva en el recuento. No se elimina la fila.

Celdas vacías o con el texto NULL, por hospital y campo. Hospital 3 no tiene columna de descripción. Hospital 2 no tiene rango ni indicador de anormalidad.

| Hospital | Campo | Celdas vacías |
| --- | --- | --- |
| Hospital 1 | flag_text | 3090 |
| Hospital 1 | range_text | 273 |
| Hospital 1 | unit | 143 |
| Hospital 2 | unit | 104 |
| Hospital 3 | unit | 123 |

## 2. Duplicados exactos de Hospital 2

Grupos de filas idénticas en paciente, episodio, LOINC, descripción, fecha, hora, resultado, unidad y solicitud: 6. Filas implicadas: 12. No se ha eliminado ninguna.

| Grupo | Copias | Filas fuente | Paciente | Episodio | LOINC | Resultado | Unidad |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2 | 164; 194 | 106 | 1007057558 | 26444-0 | 0 | 10^9/L |
| 2 | 2 | 161; 196 | 106 | 1007057558 | 26449-9 | 0 | 10^9/L |
| 3 | 2 | 1476; 1509 | 136 | 1007719249 | 26449-9 | 0 | 10^9/L |
| 4 | 2 | 2021; 2051 | 149 | 1006738741 | 26444-0 | 0 | 10^9/L |
| 5 | 2 | 2018; 2053 | 149 | 1006738741 | 26449-9 | 0 | 10^9/L |
| 6 | 2 | 2258; 2292 | 155 | 1007064677 | 26449-9 | 0 | 10^9/L |

## 3. Formatos de resultado

Las categorías describen el texto. Un separador único no se interpreta como separador de miles. No se convierte una coma decimal ni un resultado cualitativo en número.

| Hospital | Categoría | Filas |
| --- | --- | --- |
| Hospital 1 | numeric_decimal_point | 2822 |
| Hospital 1 | numeric_integer | 1470 |
| Hospital 2 | numeric_decimal_point | 2609 |
| Hospital 2 | numeric_integer | 1441 |
| Hospital 3 | numeric_decimal_point | 2609 |
| Hospital 3 | numeric_integer | 1267 |

Ejemplos reales, hasta ocho valores distintos por categoría:

| Hospital | Categoría | Ejemplo | Filas del ejemplo |
| --- | --- | --- | --- |
| Hospital 1 | numeric_decimal_point | 0.1 | 144 |
| Hospital 1 | numeric_decimal_point | 0.2 | 101 |
| Hospital 1 | numeric_decimal_point | 0.3 | 97 |
| Hospital 1 | numeric_decimal_point | 0.4 | 75 |
| Hospital 1 | numeric_decimal_point | 0.5 | 56 |
| Hospital 1 | numeric_decimal_point | 0.7 | 40 |
| Hospital 1 | numeric_decimal_point | 0.6 | 37 |
| Hospital 1 | numeric_decimal_point | 0.8 | 29 |
| Hospital 1 | numeric_integer | 0 | 179 |
| Hospital 1 | numeric_integer | 1 | 34 |
| Hospital 1 | numeric_integer | 138 | 19 |
| Hospital 1 | numeric_integer | 2 | 17 |
| Hospital 1 | numeric_integer | 16 | 16 |
| Hospital 1 | numeric_integer | 100 | 15 |
| Hospital 1 | numeric_integer | 136 | 13 |
| Hospital 1 | numeric_integer | 14 | 13 |
| Hospital 2 | numeric_decimal_point | 0.1 | 143 |
| Hospital 2 | numeric_decimal_point | 0.2 | 96 |
| Hospital 2 | numeric_decimal_point | 0.4 | 86 |
| Hospital 2 | numeric_decimal_point | 0.3 | 75 |
| Hospital 2 | numeric_decimal_point | 0.7 | 51 |
| Hospital 2 | numeric_decimal_point | 0.5 | 44 |
| Hospital 2 | numeric_decimal_point | 0.6 | 39 |
| Hospital 2 | numeric_decimal_point | 0.9 | 31 |
| Hospital 2 | numeric_integer | 0 | 201 |
| Hospital 2 | numeric_integer | 1 | 29 |
| Hospital 2 | numeric_integer | 2 | 21 |
| Hospital 2 | numeric_integer | 138 | 19 |
| Hospital 2 | numeric_integer | 100 | 18 |
| Hospital 2 | numeric_integer | 9 | 18 |
| Hospital 2 | numeric_integer | 4 | 15 |
| Hospital 2 | numeric_integer | 139 | 14 |
| Hospital 3 | numeric_decimal_point | 0.1 | 143 |
| Hospital 3 | numeric_decimal_point | 0.2 | 101 |
| Hospital 3 | numeric_decimal_point | 0.3 | 81 |
| Hospital 3 | numeric_decimal_point | 0.4 | 67 |
| Hospital 3 | numeric_decimal_point | 0.6 | 43 |
| Hospital 3 | numeric_decimal_point | 0.5 | 41 |
| Hospital 3 | numeric_decimal_point | 0.7 | 34 |
| Hospital 3 | numeric_decimal_point | 1.1 | 24 |
| Hospital 3 | numeric_integer | 0 | 163 |
| Hospital 3 | numeric_integer | 1 | 34 |
| Hospital 3 | numeric_integer | 2 | 23 |
| Hospital 3 | numeric_integer | 13 | 15 |
| Hospital 3 | numeric_integer | 100 | 15 |
| Hospital 3 | numeric_integer | 141 | 12 |
| Hospital 3 | numeric_integer | 26 | 11 |
| Hospital 3 | numeric_integer | 4 | 11 |

Propuesta de representación, todavía sin aplicar:

- Entero o decimal con punto: candidato a `value_as_number`, con el texto original en `value_source_value`.
- Decimal con coma: no se convierte. Se conserva en `value_source_value` hasta una revisión explícita.
- Notación científica: se reconoce, no se convierte en esta exploración.
- Número con operador (`>`, `<`, `>=`, `<=`): el operador iría a `operator_concept_id` y la magnitud a `value_as_number` solo después de localizar el concepto operador en Athena. No se asigna ese concepto aquí. El texto completo queda en `value_source_value`.
- Resultado cualitativo: no se convierte en número. Sin un concepto estándar verificado, `value_as_concept_id` queda vacío o 0 y el texto queda en `value_source_value`.
- Resultado ausente: las columnas de valor quedan vacías. El CDM permite guardar la prueba sin resultado.
- Formato no interpretable: solo `value_source_value`.

## 4. Rangos e indicadores

Hospital 1, `rangoMuestra` con texto: 4019. Pares `[ número - número ]` con punto decimal, interpretables como `range_low` y `range_high`: 4019. Otras formas, no interpretadas: 0.

No se ha inventado ningún rango. Una forma distinta del par entre corchetes no se parte en límites.

| Forma de rangoMuestra | Filas |
| --- | --- |
| [ N - N ] | 4019 |
| (empty) | 273 |

Valores de `Normalidad` (Hospital 1) y `fuera_de_rango` (Hospital 3). No se mapean a un concepto.

| Hospital | Valor | Filas |
| --- | --- | --- |
| Hospital 1 | (empty) | 3090 |
| Hospital 1 | A | 685 |
| Hospital 1 | AA | 7 |
| Hospital 1 | B | 501 |
| Hospital 1 | BB | 9 |
| Hospital 3 | AA | 13 |
| Hospital 3 | Alto | 571 |
| Hospital 3 | BB | 5 |
| Hospital 3 | Bajo | 468 |
| Hospital 3 | Normal | 2819 |

## 5. Códigos

Hospital 2, códigos LOINC distintos: 97. Con un único destino Measurement estándar vigente: 97.

| Disposición | Códigos |
| --- | --- |
| SINGLE_MEASUREMENT_TARGET | 97 |

Códigos LOINC cuya descripción no queda en un único destino Measurement, o con una descripción marcada como posible discordancia:

Ninguno. El detalle de cada código está en `data/exploration/measurement_loinc_review.csv`.

Hospital 1, códigos locales distintos: 119. Códigos con más de una descripción clínica: 3. Códigos con más de una unidad: 10. Códigos con una variante de codificación del mismo texto: 18.
Descripciones de Hospital 1 usadas por más de un código: 10.
Candidatos por nombre oficial o sinónimo, no aprobados: 1.
Un parecido de nombre no aprueba el mapeo. La comparación de componente, muestra, propiedad, método y unidad solo procede cuando el código LOINC ya está identificado. En Hospital 1 el código es local.

| Código | Filas | Estado | Candidatos |
| --- | --- | --- | --- |
| LAB2407 | 79 | single_name_candidate_not_approved | synonym:bilirrubina total SNOMED 359986008 (4230543) Bilirubin, total measurement |

Algunas filas guardan el mismo texto catalán con los bytes UTF-8 leídos como Latin-1. Por ejemplo, `Leucòcits` y la forma corrupta que contiene U+00C3 U+00B2. Esa diferencia no se cuenta como otra descripción clínica y no se corrige en el archivo fuente. Las tres parejas que quedan están cortadas a 30 caracteres: en la forma corrupta el acento ocupa dos caracteres y se pierde la última letra. No son dos pruebas distintas.

Códigos de Hospital 1 con más de una descripción clínica:

| Código | Descripciones | Unidades | Filas |
| --- | --- | --- | --- |
| LAB1321 | HCM (Hemoglobina eritrocitÃ ri / HCM (Hemoglobina eritrocitària | pg | 88 |
| LAB1323 | ADE (Amplada de la distribuciÃ / ADE (Amplada de la distribució | % | 87 |
| LAB1324 | HDW (Amplada de la distribuciÃ / HDW (Amplada de la distribució | g/L | 14 |

Códigos de Hospital 1 con más de un texto de unidad. Las dos grafías `10^9/L` y `109/L` no se unifican.

| Código | Unidades | Filas |
| --- | --- | --- |
| LAB1300 | 109/L / 10^9/L | 125 |
| LAB1301 | 109/L / 10^9/L | 118 |
| LAB1305 | 1012/L / 10^12/L | 118 |
| LAB1307 | 109/L / 10^9/L | 110 |
| LAB1309 | 109/L / 10^9/L | 105 |
| LAB1311 | 109/L / 10^9/L | 98 |
| LAB1313 | 109/L / 10^9/L | 89 |
| LAB1316 | 109/L / 10^9/L | 87 |
| LAB1318 | 109/L / 10^9/L | 86 |
| LABGF | mL/min/1,73m2 / ml/min/1,73m2 | 52 |

Códigos locales cuyo texto coincide con algún `concept_code` del índice: 0. Esa coincidencia no se aprueba como mapeo.


Hospital 3, códigos locales distintos: 142. No hay descripción. El texto del código coincide con Hospital 1 en 77 códigos.
La coincidencia es solo el texto del identificador. No hay documentación ni descripción en Hospital 3 que confirme que sea la misma prueba. No se aprueba un cruce entre hospitales. La unidad se muestra como dato, no como prueba de identidad.
Descripciones normalizadas presentes a la vez en Hospital 1 y Hospital 2: 0. Tampoco se usan como mapeo.

De esos 77 códigos, 76 tienen el mismo conjunto de textos de unidad en los dos hospitales y 1 no.

| Código | Filas | Unidades | Misma unidad |
| --- | --- | --- | --- |
| LAB2404 | Hospital 1 79; Hospital 3 67 | Hospital 1: U/L; Hospital 3: U/L | sí |
| LAB2405 | Hospital 1 78; Hospital 3 64 | Hospital 1: U/L; Hospital 3: U/L | sí |
| LAB2406 | Hospital 1 80; Hospital 3 64 | Hospital 1: U/L; Hospital 3: U/L | sí |
| LAB2407 | Hospital 1 79; Hospital 3 70 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2408 | Hospital 1 49; Hospital 3 51 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2410 | Hospital 1 77; Hospital 3 63 | Hospital 1: U/L; Hospital 3: U/L | sí |
| LAB2419 | Hospital 1 71; Hospital 3 58 | Hospital 1: U/L; Hospital 3: U/L | sí |
| LAB2422 | Hospital 1 84; Hospital 3 68 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2466 | Hospital 1 11; Hospital 3 3 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2467 | Hospital 1 89; Hospital 3 75 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2469 | Hospital 1 11; Hospital 3 3 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2476 | Hospital 1 12; Hospital 3 3 | Hospital 1: mg/dL; Hospital 3: mg/dL | sí |
| LAB2492 | Hospital 1 2; Hospital 3 1 | Hospital 1: U/L; Hospital 3: U/L | sí |
| LAB2498 | Hospital 1 72; Hospital 3 54 | Hospital 1: g/L; Hospital 3: g/L | sí |
| LAB2505 | Hospital 1 3; Hospital 3 1 | Hospital 1: U/L; Hospital 3: U/L | sí |

La tabla completa está en `data/exploration/measurement_shared_local_codes.csv`.

## 6. Unidades

La coincidencia UCUM respeta las mayúsculas. Una variante de mayúsculas no se usa como mapa. Los candidatos de la columna de evidencia se han buscado en el paquete y quedan sin aprobar. No se convierten cantidades.

| Hospital | Unidad | Filas | Resultado | Confianza | Evidencia |
| --- | --- | --- | --- | --- | --- |
| Hospital 1 | (vacía) | 143 | missing | unresolved | no unit text |
| Hospital 1 | % | 839 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | 1012/L | 5 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*12/L concept_id 8734 standard=S domain=Unit |
| Hospital 1 | 109/L | 37 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*9/L concept_id 9444 standard=S domain=Unit |
| Hospital 1 | 10^12/L | 113 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*12/L concept_id 8734 standard=S domain=Unit |
| Hospital 1 | 10^9/L | 789 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*9/L concept_id 9444 standard=S domain=Unit |
| Hospital 1 | L/L | 90 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | U/L | 393 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: [iU]/L concept_id 8923 standard=S domain=Unit |
| Hospital 1 | fl | 212 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 1 | g/L | 288 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | g/dl | 4 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 1 | mEq/L | 164 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 1 | mL/min/1,73m2 | 15 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 1 | mg/dL | 602 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | ml/min/1,73m2 | 37 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 1 | mmHg | 50 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: mm[Hg] concept_id 8876 standard=S domain=Unit |
| Hospital 1 | mmol/L | 149 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | ng/L | 13 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | ng/mL | 132 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | pg | 88 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | pg/mL | 5 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 1 | seg | 124 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: s concept_id 8555 standard=S domain=Unit |
| Hospital 2 | (vacía) | 104 | missing | unresolved | no unit text |
| Hospital 2 | % | 808 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | 1012/L | 2 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*12/L concept_id 8734 standard=S domain=Unit |
| Hospital 2 | 109/L | 14 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*9/L concept_id 9444 standard=S domain=Unit |
| Hospital 2 | 10^12/L | 116 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*12/L concept_id 8734 standard=S domain=Unit |
| Hospital 2 | 10^9/L | 813 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*9/L concept_id 9444 standard=S domain=Unit |
| Hospital 2 | L/L | 89 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | U/L | 365 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: [iU]/L concept_id 8923 standard=S domain=Unit |
| Hospital 2 | fl | 206 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 2 | g/L | 262 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | g/dl | 1 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 2 | mEq/L | 160 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 2 | mL/min/1,73m2 | 9 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 2 | mOsm/kg | 1 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 2 | mg/dL | 550 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | ml/min/1,73m2 | 38 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 2 | mmHg | 55 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: mm[Hg] concept_id 8876 standard=S domain=Unit |
| Hospital 2 | mmol/L | 141 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | ng/L | 14 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | ng/mL | 124 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | pg | 89 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | pg/mL | 1 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 2 | seg | 88 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: s concept_id 8555 standard=S domain=Unit |
| Hospital 3 | (vacía) | 123 | missing | unresolved | no unit text |
| Hospital 3 | % | 817 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | * | 2 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 3 | 1012/L | 4 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*12/L concept_id 8734 standard=S domain=Unit |
| Hospital 3 | 109/L | 21 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*9/L concept_id 9444 standard=S domain=Unit |
| Hospital 3 | 10^12/L | 107 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*12/L concept_id 8734 standard=S domain=Unit |
| Hospital 3 | 10^9/L | 770 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: 10*9/L concept_id 9444 standard=S domain=Unit |
| Hospital 3 | Cèls/µL | 3 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 3 | L/L | 84 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | U/L | 319 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: [iU]/L concept_id 8923 standard=S domain=Unit |
| Hospital 3 | fl | 190 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 3 | g/L | 229 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | g/dl | 6 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 3 | g/mL | 7 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | mEq/L | 138 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 3 | mL/min/1,73m2 | 15 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 3 | mOsm/kg | 1 | case_differs | case_variant_not_used | Only the letter case differs. UCUM is case-sensitive, so this is not used as a map. |
| Hospital 3 | mg/dL | 481 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | ml/min/1,73m2 | 33 | not_found | unresolved | No current UCUM concept_code equals this text, and no reviewed candidate was found. |
| Hospital 3 | mm/h | 1 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | mmHg | 53 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: mm[Hg] concept_id 8876 standard=S domain=Unit |
| Hospital 3 | mmol/L | 144 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | ng/L | 20 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | ng/mL | 128 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | pg | 79 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | pg/mL | 5 | exact | exact | The source text is the UCUM concept_code. |
| Hospital 3 | seg | 96 | lookup_not_approved | candidate_unresolved | Candidate UCUM text exists in the package and is not approved: s concept_id 8555 standard=S domain=Unit |

## 7. Destinos Measurement del linaje de diagnósticos

Filas de `diagnosis_lineage.csv` con dominio de destino Measurement, agrupadas: 21. Proceden de códigos de diagnóstico, no de los archivos de laboratorio, y no tienen un resultado numérico de laboratorio.
Recomendación: no incorporarlas a MEASUREMENT en este paso. Permanecen en el linaje de diagnósticos. Cargarlas mezclaría un código diagnóstico con una prueba de laboratorio.

| Hospital | Concepto | Relación | Filas | Nombre | Estándar |
| --- | --- | --- | --- | --- | --- |
| Hospital 1 | 37174816 | Maps to | 1 | Finding of blood substance level | S |
| Hospital 2 | 4012918 | Maps to | 1 | Lactate dehydrogenase measurement | S |
| Hospital 1 | 4046263 | Maps to | 2 | Enzyme measurement | S |
| Hospital 2 | 4046263 | Maps to | 1 | Enzyme measurement | S |
| Hospital 3 | 4046263 | Maps to | 1 | Enzyme measurement | S |
| Hospital 3 | 40480893 | Maps to | 1 | Nonspecific tuberculin test reaction | S |
| Hospital 1 | 4098519 | Maps to | 1 | LDH blood measurement | S |
| Hospital 2 | 4098519 | Maps to | 1 | LDH blood measurement | S |
| Hospital 1 | 4155237 | Maps to | 7 | Measurement of liver enzyme | S |
| Hospital 2 | 4155237 | Maps to | 9 | Measurement of liver enzyme | S |
| Hospital 3 | 4155237 | Maps to | 11 | Measurement of liver enzyme | S |
| Hospital 3 | 4166144 | Maps to | 1 | Mineral level in blood outside reference range | S |
| Hospital 1 | 4306267 | Maps to | 5 | Coag./bleeding tests abnormal | S |
| Hospital 2 | 4306267 | Maps to | 2 | Coag./bleeding tests abnormal | S |
| Hospital 3 | 4306267 | Maps to | 6 | Coag./bleeding tests abnormal | S |
| Hospital 1 | 436230 | Maps to | 15 | Blood chemistry outside reference range | S |
| Hospital 3 | 436230 | Maps to | 9 | Blood chemistry outside reference range | S |
| Hospital 1 | 436238 | Maps to | 3 | Elevated level of transaminase and lactic acid dehydrogenase | S |
| Hospital 2 | 436238 | Maps to | 3 | Elevated level of transaminase and lactic acid dehydrogenase | S |
| Hospital 3 | 436238 | Maps to | 6 | Elevated level of transaminase and lactic acid dehydrogenase | S |
| Hospital 1 | 438557 | Maps to | 1 | Glucose level outside reference range | S |

## 8. Propuesta de campos, sin implementar

`measurement_type_concept_id` se propone como 0. No hay documentación de si la prueba viene de una historia clínica, una reclamación o un registro, y no se asignan esos conceptos.

Los identificadores propuestos serían consecutivos y reproducibles: ordenar por hospital, fila fuente y concepto de destino, y numerar desde 1. Un archivo `measurement_lineage.csv` conservaría hospital, archivo, fila, paciente, episodio, petición, código, descripción, resultado, unidad, rango, indicador, fecha, hora, concepto fuente, concepto destino y el motivo de exclusión. No se crea ese archivo ahora.

| Campo OMOP | Tipo | Propuesta |
| --- | --- | --- |
| measurement_id | Derivado | Identificador reproducible descrito arriba. |
| person_id | Directo | NHC, paciente_id o id_px, ya usados en PERSON. |
| measurement_concept_id | Vocabulario | Destino Measurement estándar vigente. 0 solo si más adelante se acepta cargar un código no identificable. |
| measurement_date | Directo | Fecha de extracción original. No se inventa. |
| measurement_datetime | Directo | Fecha y hora originales cuando hay hora, incluida 00:00:00 si consta. Si no hay hora, vacío. |
| measurement_time | No usado | El CDM lo conserva por compatibilidad y lo marca como futuro campo en desuso. La hora queda en measurement_datetime. |
| measurement_type_concept_id | Sin información | 0. Procedencia no documentada. |
| operator_concept_id | Derivado, pendiente | Solo si el resultado trae un operador y el concepto existe en Athena. Vacío cuando el número es exacto. |
| value_as_number | Derivado | Entero o decimal con punto, sin convertir comas ni cualitativos. |
| value_as_concept_id | Vocabulario o vacío | Solo con un concepto verificado para un resultado categórico. Si no hay mapeo, 0 o vacío según la revisión posterior. |
| unit_concept_id | Vocabulario | UCUM estándar cuando la coincidencia es exacta. 0 si hay unidad y no hay mapa aprobado. Vacío si no hay unidad. |
| range_low | Derivado | Solo el límite inferior de un rangoMuestra con la forma [ número - número ]. |
| range_high | Derivado | Solo el límite superior de esa misma forma. |
| provider_id | Ausente | No hay proveedor en los archivos. |
| visit_occurrence_id | Directo | Episodio, que ya es visit_occurrence_id. |
| visit_detail_id | Ausente | No hay visit detail. |
| measurement_source_value | Directo | Código original, con los ceros a la izquierda. |
| measurement_source_concept_id | Vocabulario | Concepto fuente LOINC cuando el código existe. 0 para un código local ausente del vocabulario. |
| unit_source_value | Directo | Texto original de la unidad. |
| unit_source_concept_id | Vocabulario | Concepto UCUM de la unidad cuando la coincidencia es exacta. Si no, 0 o vacío. |
| value_source_value | Directo | Resultado original, sin normalizar. |
| measurement_event_id | Ausente | No hay otro evento que enlazar. |
| meas_event_field_concept_id | Ausente | No hay evento enlazado. |

Quedan fuera de esta propuesta DRUG_EXPOSURE y cualquier cambio de PERSON, DEATH, VISIT_OCCURRENCE o CONDITION_OCCURRENCE.
## 9. Revisión semántica previa al STTM

Esta sección sigue a la revisión del informe estructural. No crea la hoja MEASUREMENT, no genera `MEASUREMENT.csv` y no aprueba ningún candidato. Los concept_id salen del paquete Athena.

### 9.1 Códigos locales del Hospital 1

Las descripciones se reparan solo en la copia de trabajo. El CSV original no se modifica. Una coincidencia exacta entre la descripción reparada y un nombre o sinónimo vigente, estándar y del dominio Measurement, sin añadir muestra ni método, se clasifica como `supported_mapping`. Una traducción o una abreviatura con un único concepto general se clasifica como `probable_mapping_requires_review`.

Códigos: 119. Filas: 4292.

- ambiguous_mapping: 20 códigos, 322 filas.
- insufficient_information: 15 códigos, 476 filas.
- probable_mapping_requires_review: 83 códigos, 3415 filas.
- supported_mapping: 1 códigos, 79 filas.

Las filas supported suman 79. Las filas probable suman 3415 y no entran en la cobertura del escenario B.

Códigos con más filas:

| local_code | row_count | normalized_description | clinical_meaning | candidate_concept_id | candidate_concept_name | proposed_decision |
| --- | --- | --- | --- | --- | --- | --- |
| LAB1300 | 125 | Leucòcits | Leucocyte count |  |  | insufficient_information |
| LAB1302 | 121 | Volum plaquetari mig | Mean platelet volume | 37397923 | Mean platelet volume | probable_mapping_requires_review |
| LAB1301 | 118 | Plaquetes | Platelet count | 4267147 | Platelet count | probable_mapping_requires_review |
| LAB1305 | 118 | Hematies | Erythrocyte count |  |  | insufficient_information |
| LAB1306 | 115 | Neutròfils | Neutrophils as a percentage | 37398605 | Percentage neutrophils | probable_mapping_requires_review |
| LAB1307 | 110 | Neutròfils | Neutrophil count | 4148615 | Neutrophil count | probable_mapping_requires_review |
| LAB1308 | 110 | Limfòcits | Lymphocytes as a percentage | 37399254 | Percentage lymphocytes | probable_mapping_requires_review |
| LAB1309 | 105 | Limfòcits | Lymphocyte count | 4254663 | Lymphocyte count | probable_mapping_requires_review |
| LAB1310 | 103 | Monòcits | Monocytes as a percentage | 37393321 | Percentage monocytes | probable_mapping_requires_review |
| LAB1311 | 98 | Monòcits | Monocyte count | 4194332 | Monocyte count | probable_mapping_requires_review |
| LAB1312 | 94 | Eosinòfils | Eosinophils as a percentage | 37399255 | Percentage eosinophils | probable_mapping_requires_review |
| LAB1315 | 92 | Basòfils | Basophils as a percentage | 37398606 | Percentage basophils | probable_mapping_requires_review |
| LAB1320 | 91 | VCM (Volum eritrocitari mig) | Mean corpuscular volume |  |  | ambiguous_mapping |
| LAB1314 | 90 | Hemoglobina | Hemoglobin measurement | 40480067 | Measurement of total hemoglobin concentration | probable_mapping_requires_review |
| LAB1317 | 90 | LUC | Large unstained cells as a percentage |  |  | insufficient_information |

El detalle de los 119 códigos está en `data/exploration/h1_lab_mapping_review.csv`.

### 9.2 Hospital 3

Códigos compartidos con Hospital 1: 77. Códigos solo de Hospital 3: 65.

El código compartido con distinto conjunto de unidades es LABGF (Hospital 1: mL/min/1,73m2 | ml/min/1,73m2; Hospital 3: * | mL/min/1,73m2 | ml/min/1,73m2). No se propone cruce para ese código.

Un cruce provisional exige el mismo texto de unidad y un único candidato en Hospital 1. La distribución numérica se describe y no confirma la identidad clínica. Si Hospital 1 no tiene candidato, el código compartido no se cuenta como mapeado. Los 65 códigos sin pareja quedan en `insufficient_information`.

### 9.3 Unidades

Filas de laboratorio: 12218. Filas con un concept_code UCUM exacto, estándar y vigente: 6279. Filas cuya unidad tiene una equivalencia propuesta, todavía sin aprobar: 4025. Filas sin unidad: 370.

No se convierte ninguna cantidad. `109/L` y `1012/L` no se leen como potencias a partir de los dígitos. La evidencia adicional es que los mismos códigos locales guardan también `10^9/L` o `10^12/L`. `U/L` no se iguala a unidad internacional. `mEq/L` no se cambia a `mmol/L`.

### 9.4 Rangos e indicadores

Pares analizados: 4019. Rangos vacíos: 273. No analizados: 0. Límites no numéricos: 0. Límite inferior mayor que el superior: 0. Límites iguales: 0. Precisión reescrita: 0.

La posición usa los límites inclusivos y el texto decimal original, leído con Decimal. En esta tabla, A y AA quedan por encima del rango y B y BB por debajo. Esa coincidencia no asigna un concepto: `Normalidad` sigue solo en el linaje.

| flag | below_range | within_range | above_range | invalid_order | empty_range | unparsed_range | unknown_result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| (empty) | 0 | 2812 | 7 | 0 | 271 | 0 | 0 |
| A | 0 | 0 | 685 | 0 | 0 | 0 | 0 |
| AA | 0 | 0 | 5 | 0 | 2 | 0 | 0 |
| B | 501 | 0 | 0 | 0 | 0 | 0 | 0 |
| BB | 9 | 0 | 0 | 0 | 0 | 0 | 0 |

### 9.5 Cobertura estimada

La fila `C_b_plus_provisional_h3` de la tabla siguiente no es cobertura confirmada. Sumaba cruces del Hospital 3 que dependían de candidatos del Hospital 1 todavía no aprobados. Esa suma queda retirada. El LOINC oficial, el mapeo manual implementado, las propuestas adicionales no implementadas y el cruce hipotético del Hospital 3 se informan por separado en el informe técnico. La tabla conserva la exploración anterior:

| scenario | original_records | standard_mapped_records | unmapped_records | coverage_percent | hospital_1 | hospital_2 | hospital_3 | distinct_source_codes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A_loinc_only | 12218 | 4050 | 8168 | 33.15 | 0 | 4050 | 0 | 97 |
| B_loinc_plus_supported_h1 | 12218 | 4129 | 8089 | 33.79 | 79 | 4050 | 0 | 98 |
| C_b_plus_provisional_h3 | 12218 | 5379 | 6839 | 44.03 | 79 | 4050 | 1250 | 148 |

### 9.6 Propuesta de campos

Estas decisiones están en la hoja MEASUREMENT del STTM y en el ETL. Los 70 mapeos manuales quedaron cerrados como `equivalent_mapping` o `broader_mapping`. El ETL no carga `pending_chatgpt_review`. La cobertura implementada sigue en 7473 de 12218 filas.

| Campo | Propuesta |
| --- | --- |
| measurement_id | Identificador nuevo, ordenado por hospital, fila fuente y concepto de destino, desde 1. |
| person_id | El mismo identificador de PERSON. |
| measurement_concept_id | Destino estándar verificado. 0 cuando la prueba de laboratorio no se puede mapear con seguridad. |
| measurement_date | Fecha de extracción original. |
| measurement_datetime | Fecha y hora cuando hay hora, incluida 00:00:00 si consta. Vacío si no hay hora. |
| measurement_time | Vacío. La hora queda en measurement_datetime. |
| measurement_type_concept_id | 0. |
| operator_concept_id | Vacío. En estos archivos el resultado es un número exacto. |
| value_as_number | El resultado numérico, sin cambiar la magnitud. |
| value_as_concept_id | Vacío. Normalidad y fuera_de_rango se quedan en el linaje. |
| unit_concept_id | UCUM exacto cuando existe. 0 si hay unidad y no hay mapa seguro. Vacío si no hay unidad. |
| range_low | Límite inferior solo si los dos límites se leen y el inferior no supera al superior. |
| range_high | Límite superior de ese mismo par. |
| provider_id | Vacío. |
| visit_occurrence_id | El episodio. |
| visit_detail_id | Vacío. |
| measurement_source_value | El código original. |
| measurement_source_concept_id | Concepto LOINC cuando el código existe en Athena. 0 para un código local sin concepto fuente. Un mapeo manual no se copia aquí. |
| unit_source_value | El texto original de la unidad. |
| unit_source_concept_id | El concepto UCUM cuando el código coincide exactamente. 0 si hay texto y no coincide. Vacío si no hay unidad. |
| value_source_value | El resultado original. |
| measurement_event_id | Vacío. |
| meas_event_field_concept_id | Vacío. |

Se conservan las 12218 filas, los duplicados exactos, las mediciones posteriores a la muerte y los identificadores de petición en el linaje. No se repite EVENT_AFTER_DEATH. Los diagnósticos con destino Measurement siguen solo en `diagnosis_lineage.csv`.

