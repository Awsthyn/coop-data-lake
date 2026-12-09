# Decisiones de arquitectura (ADR)

Registro corto de decisiones. Una decisión nueva se agrega al final con el número siguiente; una decisión que cambia no se borra: se marca como **reemplazada por ADR-XXX**.

## Plantilla

```markdown
## ADR-XXX · Título corto

- **Estado:** propuesta | aceptada | reemplazada por ADR-YYY
- **Fecha:** aaaa-mm-dd

**Contexto.** Qué problema hay que resolver y qué restricciones pesan.

**Opciones.**
1. Opción A: en una línea.
2. Opción B: en una línea.

**Decisión.** Qué se eligió y por qué.

**Trade-off.** Qué se resigna con esta decisión.

**Cuándo revisarla.** La señal concreta que haría cambiarla.
```

---

## ADR-001 · Capas landing, bronze, silver y gold

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Las cooperativas mandan archivos en formatos distintos, a veces con correcciones y reenvíos. Auditoría necesita reprocesar cuando cambia una regla o llega una corrección, y tiene que poder demostrar de dónde sale cada número de un informe.

**Opciones.**
1. Leer cada archivo y escribir directamente una tabla consolidada.
2. Separar el procesamiento en capas con responsabilidades distintas.

**Decisión.** Cuatro capas:

- **landing:** el archivo tal cual llegó, inmutable. Nunca se modifica ni se borra; un reenvío corregido es un archivo nuevo.
- **bronze:** el contenido crudo, sin interpretar, más metadatos de lote: `_batch_id`, `_source_file`, `_source_row`, hash del archivo, cooperativa y fecha de recepción.
- **silver:** el formato común validado. Lo que no pasa la validación va a cuarentena con su motivo.
- **gold:** modelos de auditoría (conciliaciones, posiciones, mermas recalculadas) y hallazgos.

Así se puede **reprocesar sin volver a pedirle datos a la cooperativa** (todo se regenera desde landing con `lake build`) y **demostrar de dónde sale cada número** (el linaje viaja desde bronze hasta cada hallazgo).

**Trade-off.** Más almacenamiento (el mismo dato vive en varias capas) y más piezas que mantener que un script único.

**Cuándo revisarla.** Si el volumen hace inviable guardar todas las capas, o si el equipo ya tiene una plataforma con su propio modelo de capas.

## ADR-002 · Parquet + DuckDB para la demo

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** La demo tiene que correr gratis, en una notebook y en un servicio de hosting gratuito, sin servidores. No se sabe qué motor usa el equipo de Auditoría.

**Opciones.**
1. Una base de datos con servidor (PostgreSQL u otra).
2. Un servicio de datos en la nube.
3. Archivos Parquet consultados con DuckDB.

**Decisión.** Parquet + DuckDB: gratis, sin servidor, un archivo por tabla, SQL estándar y lectura directa de CSV, JSON y Parquet. El SQL de silver y gold se escribe en archivos `.sql`, un modelo por archivo, con SQL lo más estándar posible. **DuckDB es la herramienta de la demo, no una recomendación:** el SQL y el diseño (capas, contratos, linaje, cuarentena) se trasladan al motor que use el equipo.

**Trade-off.** No hay concurrencia de escritura ni control de acceso; algunas funciones de DuckDB no existen en otros motores y habría que adaptarlas.

**Cuándo revisarla.** Si varias personas tienen que escribir a la vez, si hacen falta permisos por usuario o si el volumen supera lo que entra cómodo en una máquina.

## ADR-003 · Un contrato de ingesta en YAML por cooperativa

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Cada cooperativa trae un formato distinto y van a seguir llegando cooperativas nuevas. Si cada formato se resuelve con código a medida, cada alta es un desarrollo y el criterio de normalización queda escondido en el código.

**Opciones.**
1. Un lector en Python por cooperativa.
2. Un contrato declarativo por cooperativa aplicado por un motor genérico.

**Decisión.** Cada cooperativa tiene un contrato de ingesta en YAML (validado con Pydantic) que describe cómo leer sus archivos (formato, separador, codificación, filas a saltear, hoja), cómo mapear sus columnas al formato común y cómo normalizar sus valores (fechas, decimales, sinónimos de granos, códigos). El motor que lo aplica es **genérico y determinístico**: el mismo contrato sobre el mismo archivo da siempre el mismo resultado. **Una cooperativa nueva es un YAML nuevo, no código nuevo.**

**Trade-off.** El lenguaje del contrato tiene que cubrir los casos raros; un formato que no entre obliga a extender el motor (para todas las cooperativas) en vez de resolverlo a medida.

**Cuándo revisarla.** Si aparecen formatos que obligan a llenar el contrato de excepciones, o si el YAML se vuelve tan complejo como el código que reemplaza.

## ADR-004 · La IA solo propone contratos de ingesta

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Mapear columnas de una cooperativa nueva es trabajo repetitivo donde un modelo de lenguaje puede ayudar. Pero un mapeo equivocado contamina todos los análisis, el tier gratuito de Gemini puede usar los prompts para entrenar, y en auditoría cada paso tiene que ser explicable.

**Opciones.**
1. Sin IA: los contratos se escriben a mano.
2. La IA transforma los datos directamente.
3. La IA propone un contrato; una persona lo revisa y lo aprueba; el motor determinístico lo aplica.

**Decisión.** Opción 3. La IA **solo propone** contratos de ingesta. **Ningún contrato se aplica sin aprobación humana**, y la aprobación queda registrada. La IA **nunca ve ni modifica datos** fuera de los encabezados y una muestra de filas ficticias. Los tests usan un proveedor falso: ninguno llama a una API real.

**Trade-off.** El alta sigue necesitando una persona que revise; la IA ahorra tiempo pero no lo elimina. Si se usaran datos reales, el tier gratuito no sirve: haría falta un proveedor bajo contrato que no entrene con los datos, o prescindir de la IA.

**Cuándo revisarla.** Si la medición contra mapeos hechos a mano muestra que la IA no ahorra tiempo, o si el proyecto pasa a trabajar con datos reales.

## ADR-005 · Rango de documento para los CUIT ficticios

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Los asociados ficticios necesitan CUIT con dígito verificador válido para que la prueba AUD-06 tenga sentido. Un número al azar puede coincidir con el de una persona o una empresa real, y el repositorio es público.

**Opciones.**
1. Números al azar en el rango de documentos de adultos (5 a 45 millones): parecen reales, pero casi seguro coinciden con personas reales.
2. Un rango de documento que hoy no esté asignado.

**Decisión.** Los ocho dígitos centrales de todos los CUIT ficticios (personas con prefijo 20 o 27, empresas con 30) salen del rango **88.000.000 a 88.999.999** (`config/generator.yaml`, `rango_documento`). Que ese rango no está asignado hoy es un **supuesto del escenario**, apoyado en esto:

- Desde septiembre de 2023, los DNI de los recién nacidos argentinos empiezan en 70 millones, porque se agotó la numeración hasta 59.999.999 (difundido por RENAPER; ver por ejemplo [El Economista](https://eleconomista.com.ar/actualidad/por-numeros-dni-saltaran-59999999-70-millones-partir-septiembre-n65920)). Con unos 0,5 a 0,6 millones de nacimientos por año, esa serie no llega a 88 millones en esta década.
- Las matrículas de 60 a 69,9 millones quedaron inhabilitadas para DNI y reservadas a CUIT y CUIL provisorios de extranjeros (Disposición RENAPER 4678/19, [Boletín Oficial](https://www.boletinoficial.gob.ar/detalleAviso/primera/223593/20191210)).
- No se encontró una fuente oficial que asigne el rango de 88 millones. **A verificar** con RENAPER o ARCA antes de afirmarlo fuera de este repositorio.

En las empresas (prefijo 30), los ocho dígitos son un número de secuencia y no un DNI; se usa el mismo rango por simplicidad, con el mismo supuesto.

**Trade-off.** Un CUIT que empieza con 20-88… le puede llamar la atención a un auditor (no hay adultos con ese documento). Es preferible a arriesgar que coincida con una persona real.

**Cuándo revisarla.** Si aparece una fuente que asigne ese rango, o si la serie de recién nacidos se acerca a 88 millones.

## ADR-006 · Fila de origen y clave de respuestas de los datos ficticios

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Cada hallazgo tiene que rastrearse hasta el archivo y la fila de origen (`_source_row`), y las pruebas se miden contra los errores plantados por el generador. Las dos cosas tienen que contar las filas igual, en tres formatos distintos.

**Opciones.**
1. Índice interno de cada lector (empieza en 0, saltea encabezados y filas en blanco).
2. La posición que una persona encuentra al abrir el archivo.

**Decisión.** Opción 2, porque el auditor y la cooperativa abren el archivo, no el código:

| Formato | Fila de origen |
|---|---|
| CSV (COOP-A, COOP-D) | Número de línea física, con el encabezado como línea 1 (la primera fila de datos es la 2) |
| Excel (COOP-B) | Número de fila de Excel en la hoja indicada, contando título y filas en blanco |
| JSON (COOP-C) | Posición del registro en el arreglo de la entidad, empezando en 1 |

`data/answer_key.csv` tiene una fila por error plantado: cooperativa, período, archivo (relativo a `data/landing`), hoja (Excel) o arreglo (JSON), fila de origen, entidad, tipo (`calidad` o `auditoria`), código esperado (`AUD-xx` o motivo de cuarentena) y detalle. Solo lista errores de archivos vigentes: el Excel de abril de COOP-B, reemplazado por su versión corregida, no aporta filas. El pipeline nunca lee este archivo; solo lo leen los tests y las evaluaciones.

**Trade-off.** Una celda combinada de Excel o un ítem anidado en JSON se identifican por la fila o el registro que los contiene, no por la celda o el ítem.

**Cuándo revisarla.** Si aparece un formato donde "fila" no tiene un significado natural (por ejemplo, XML o PDF).

## ADR-007 · Representación de bronze, lotes y reemplazos

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Bronze tiene que guardar lo que llegó sin interpretarlo, pero en un formato que DuckDB pueda leer. Las tres fuentes no se parecen: COOP-A tiene encabezados propios, COOP-B tiene títulos, celdas combinadas y filas de totales antes y después de los datos, y COOP-C tiene registros anidados. Además, hay que decidir qué es un lote y cuándo una versión nueva reemplaza a la anterior.

**Opciones.**
1. Limpiar en bronze: detectar el encabezado del Excel, aplanar el JSON y tipar las columnas.
2. Guardar crudo y dejar toda interpretación para silver.

**Decisión.** Opción 2.

| Formato | Qué guarda bronze |
|---|---|
| CSV | El encabezado del propio archivo; cada valor como el texto que era. Se detectan codificación (UTF-8 con o sin BOM, si no Latin-1) y separador, y quedan registrados en el lote |
| Excel | Todas las filas no vacías de cada hoja, títulos y totales incluidos, con columnas nombradas por su letra (`A`, `B`, …). Encontrar el encabezado es trabajo de silver |
| JSON | Cada registro del arreglo tal cual: los objetos anidados quedan como columnas `struct`, con hojas de texto |

- Todas las columnas de datos son texto; además, cada fila lleva `_batch_id`, `_source_file`, `_source_row` (ADR-006) e `_ingested_at`.
- **Un lote es una entidad de un archivo.** Un Excel con seis hojas da seis lotes con el mismo hash.
- **Duplicado:** un archivo cuyo hash ya tiene la cooperativa se registra en `duplicados_omitidos` y no se lee. El mismo archivo en la misma ruta cuenta como "ya ingestado" y no deja rastro nuevo.
- **Reemplazo:** un lote nuevo con la misma cooperativa, entidad y período declarado reemplaza al anterior, que queda en bronze con estado `reemplazado`. El nuevo apunta al anterior con `reemplaza_a`, y gana el último recibido. Sin contrato (entidad `sin_clasificar`), la clave suma el nombre del archivo y la hoja.
- **Período declarado:** sale del contrato (grupo del nombre de archivo o campo del JSON). Si no, del nombre del archivo y, en último caso, de la carpeta. El catálogo de productos no tiene período.
- **Vistas:**
  - `bronze_<entidad>_<coop>` muestra las columnas crudas de una cooperativa.
  - `bronze_<entidad>` une todas las cooperativas con el linaje y la fila empaquetada como JSON (`fila`).
  - No hay una sola vista ancha porque DuckDB compara nombres de columna sin mayúsculas, y el mismo nombre puede ser texto en una fuente y `struct` en otra (`DESTINO` en COOP-A, `destino` en COOP-C).

**Trade-off.** Bronze no se puede consultar "por columna de negocio" hasta silver. A cambio, nunca pierde un título, una fila de totales ni un valor mal escrito que después sirva como evidencia.

**Cuándo revisarla.** Si el volumen hace que guardar filas de título y totales pese, o si una fuente necesita reemplazos parciales (por ejemplo, una sola hoja corregida).

## ADR-008 · Silver: formato común, contratos de mapeo y cuarentena

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Silver junta a todas las cooperativas en un formato común. Cada cooperativa escribe distinto: COOP-A con códigos propios y coma decimal, COOP-B a mano (títulos, celdas combinadas, totales, el número de factura en una sola celda) y COOP-C en JSON anidado con renglones de factura en una lista. Lo que no cumple el formato común no puede llegar a las pruebas de auditoría, pero tampoco puede perderse.

**Decisión.**

- **Formato común:** el formato común se declara en `config/canonical/<entidad>.yaml`. Cada columna tiene tipo, obligatoriedad, reglas y descripción en español.
  - Tipos: texto, entero, decimal, fecha, cuit, ctg, grano y campaña.
  - Reglas de una lista cerrada: `mayor_que`, `mayor_o_igual`, `entre` y `dentro_del_periodo`.
  - Los límites llevan su fuente o se marcan como **supuesto del escenario**.
  - El largo del CTG sale de `config/reference/ctg.yaml`.
- **Contratos:** el contrato de cada cooperativa vive en `config/mappings/<COOP>.yaml`, que reemplaza a `config/contracts/`: un solo archivo por cooperativa, como pide ADR-003. El contrato:
  - suma a `archivos` la sección `entidades`, que dice dónde está el encabezado, de qué columna sale cada dato y qué filas ignorar;
  - lleva sus metadatos (`aprobado_por`, `aprobado_el`, `version`).
- **Transformaciones (lista cerrada, validada con Pydantic):**
  - Pedidas en el planteo: `strip`, `upper`, `parse_date`, `parse_number`, `unit`, `map_values`. El renombre, la concatenación y el aplanado de JSON son fuentes de la columna (`desde`, `concat`, `json_path`) y no pasos.
  - Agregadas: `fill_down`, para las celdas combinadas de COOP-B, y `extract`, para separar letra, punto de venta y número de «A 0001-00012345».
  - En JSON, `expandir` da una fila por elemento de una lista; la posición queda en `_item`.
  - Cualquier otra operación es un error de validación.
- **Cuarentena:**
  - La primera falla de una fila la manda a `silver/quarantine/<entidad>.parquet` con motivo (código de una lista cerrada y texto en español), columna, columna de origen, valor recibido, la fila de origen completa y el linaje.
  - Una fila idéntica a otra anterior del mismo lote va como `fila_duplicada`. El duplicado se mide dentro del lote, porque cada padrón se manda completo todos los meses.
- **Calidad del dato ≠ hallazgo:** un CUIT de 11 dígitos con el dígito verificador mal **no** va a cuarentena: es un hallazgo de AUD-06 (`docs/PRUEBAS-DE-AUDITORIA.md`). La regla de calidad del CUIT es solo de formato.
- **Contrato que no coincide:** si al contrato le falta una columna o el encabezado no está donde dice, ese lote queda `con_errores` con un mensaje claro y el resto se procesa. Un contrato que mapea columnas que no existen en el formato común se rechaza entero, antes de leer datos.
- **Puntaje de calidad:** hay un puntaje por cooperativa, entidad y lote en cinco dimensiones (completitud, validez, unicidad, consistencia y oportunidad) y se guarda en `gold/quality_scores.parquet`.
  - Los pesos, el plazo y el umbral de `lake check` están en `config/quality.yaml` (supuesto del escenario).
  - La oportunidad se mide desde la fecha de recepción del lote, que `lake ingest --recibido-el` permite registrar.

**Trade-off.** Una fila con varios problemas informa solo el primero. Alcanza para mandarla a corregir, pero la cooperativa puede descubrir el segundo problema recién en el reenvío. `fill_down` puede rellenar una celda que de verdad estaba vacía; por eso se usa solo en la columna que el contrato declara combinada.

**Cuándo revisarla.** Si una cooperativa necesita una transformación que no está en la lista, o si los reportes piden todos los problemas de cada fila.

## ADR-009 · Asistente de mapeo: propuesta, dry-run y aprobación

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** ADR-004 decide que la IA solo propone contratos. Falta decidir qué ve el modelo, en qué forma responde, cómo se prueba una propuesta sin tocar silver y qué queda registrado al aprobarla. COOP-D llega sin contrato y sus lotes quedan en bronze como `sin_clasificar`.

**Decisión.**

- **Qué ve la IA:** por cada tabla de origen (un tipo de archivo, más la hoja en Excel), los nombres de columna y las **primeras 20 filas** del lote más reciente, junto con el formato común, la lista cerrada de transformaciones (armada desde los modelos del contrato, no escrita a mano) y los granos con sus sinónimos. Nunca el archivo completo: un test mide lo que se manda. Cada llamada queda en `data/llm_calls.csv` (fecha, proveedor, modelo, tokens de entrada y salida, latencia, ok, error y caracteres enviados).
- **Qué responde:** JSON estructurado y validado con Pydantic: por tabla, la entidad (o `ninguna`) y, por cada columna común, el origen o `sin_origen`, las transformaciones, la confianza (alta, media o baja) y una justificación corta. Para valores categóricos propone el diccionario de `map_values`. Los patrones de nombre de archivo **no** los escribe la IA: se derivan de los nombres, de forma determinística.
- **Validación:** la respuesta se convierte al mismo modelo `Contract` que usa el motor. Una transformación fuera de la lista cerrada o con parámetros inválidos **rechaza la propuesta entera**; nada se repara ni se acepta a medias.
- **Dónde queda:** en `config/mappings/proposed/<COOP>.yaml`, con `estado: propuesto` y una sección `revision` con la confianza y la justificación de cada columna. Una copia sin tocar va a `config/mappings/proposed/ia/` para comparar después. El motor nunca lee esas carpetas, y un archivo de propuesta ni siquiera valida como contrato.
- **Dry-run:** `lake map-dry-run` aplica la propuesta a los lotes vigentes de bronze con el mismo motor que `lake build`, en memoria. Muestra filas que pasarían, filas que irían a cuarentena por motivo, columnas obligatorias sin origen y 5 filas de ejemplo al lado de su original. No escribe silver, cuarentena ni catálogo.
- **Aprobación:** `lake map-approve <COOP> --by "Nombre"` se niega mientras haya columnas obligatorias sin origen o el contrato no coincida con algún archivo. Si pasa, mueve el contrato a `config/mappings/` con `aprobado_por`, `aprobado_el` y `version` (la anterior + 1), y agrega a `docs/mappings-log.md` los campos que una persona cambió respecto de la propuesta de la IA.
- **Lotes sin clasificar:** `lake build` clasifica los lotes `sin_clasificar` con las reglas de archivo del contrato aprobado. No hace falta reingestar.
- **Evaluación:** `evals/mapping_eval.py` compara las propuestas para COOP-A, B y C con sus contratos escritos a mano. Mide el porcentaje de columnas con el mismo origen, el de transformaciones con el mismo resultado sobre cada valor de bronze y el de valores categóricos bien mapeados. Usa la API real: se corre a mano y no forma parte de los tests ni de CI.

**Trade-off.** Veinte filas pueden no mostrar todos los valores de una columna categórica: un código que aparece recién en la fila 300 queda fuera del diccionario propuesto y pasa sin traducir, así que el dry-run lo muestra como fila en cuarentena (por ejemplo, `grano_desconocido`). Para JSON, la propuesta no toma el período del sobre del archivo: lo toma del nombre o de la carpeta.

**Cuándo revisarla.** Si la evaluación muestra que hace falta más muestra, o si una cooperativa manda tablas que no se pueden reconocer por el nombre del archivo.

## ADR-010 · Gold, pruebas de auditoría y hallazgos

- **Estado:** aceptada
- **Fecha:** 2026-12-08

**Contexto.** Las ocho pruebas de [PRUEBAS-DE-AUDITORIA.md](PRUEBAS-DE-AUDITORIA.md) tienen que correr sobre silver, leer tolerancias y tablas de `config/` sin escribirlas en el SQL, conservar el linaje de todas las filas que explican cada hallazgo y producir hallazgos que se puedan seguir entre corridas.

**Decisión.**

- **Un SQL por modelo y por prueba.** `sql/gold/` tiene `stock_conciliacion`, `posicion_asociado` y `merma_recalculada`, cada uno con un comentario arriba que explica qué calcula. `sql/audit/AUD-0X.sql` devuelve siempre las mismas columnas: `codigo_prueba`, `cooperativa_id`, `periodo`, `severidad`, `descripcion` (en español, con los valores concretos), `monto_ars`, `kg_involucrados` y `linaje`. `sql/macros.sql` solo formatea números, fechas y CUIT, y define el id del hallazgo.
- **Sin valores de dominio en el SQL.** `lake audit` corre en un DuckDB en memoria y carga tablas desde `config/`: `audit_param` (tolerancias y severidades de `audit.yaml`), `ref_merma` y `ref_recibo` (tabla de mermas, tolerancia de recibo y merma de manipuleo de cada norma), `ref_precio` (referencias semanales, ilustrativas) y `ref_grano`. El dígito verificador de cada CUIT lo calcula `lake.cuit` y se carga como `ref_cuit`: el algoritmo vive en un solo lugar.
- **Solo silver.** Las pruebas leen vistas `silver_<entidad>`; la cuarentena no se lee nunca. Cada fila lleva `_linaje` (entidad, lote, archivo, hoja y fila) y cada hallazgo y cada modelo gold agregado guarda la **lista** de linajes de todas sus filas: las dos recepciones del CTG repetido, todas las recepciones y liquidaciones de un asociado, o los dos stocks, las recepciones y los despachos de una conciliación. Un hallazgo sin filas de origen detiene la corrida.
- **Stock encadenado.** El stock inicial de un período es el declarado al cierre del anterior (`LAG` sobre la fecha de cierre); los movimientos se cuentan entre los dos cierres. El primer stock declarado de cada planta y grano solo abre la cadena.
- **Id estable.** `id = 'H-' + 16 hex de sha256(código de prueba + filas de origen ordenadas)`, con archivo, hoja y fila, sin el id de lote: reingestar los mismos archivos da los mismos ids. `estado` es `abierto` la primera vez y, en corridas siguientes, conserva el que tenía el mismo id en `gold/hallazgos.parquet`.
- **Moneda faltante.** COOP-B no informa la moneda de sus liquidaciones. AUD-04 las compara en `AUD-04.moneda_por_omision` (ARS, supuesto del escenario) y la descripción del hallazgo lo dice.
- **AUD-06.** El formato común no tiene CUIT en `liquidaciones`, así que la prueba mira el padrón y las facturas de insumos.
- **Informe.** `lake audit-report <COOP>` es determinístico (sin IA): alcance, cooperativa, resumen por severidad y prueba, y por hallazgo observación, evidencia (archivo y filas), impacto, riesgo y pedido a la cooperativa. Cubre los períodos hasta el indicado. Los textos de riesgo y pedido salen de `lake/audit/catalog.py`, resumidos del catálogo.
- **Medición.** `evals/audit_eval.py` compara los hallazgos con el answer key: un error plantado está detectado si su fila está en el linaje de un hallazgo de la misma prueba. Umbral: recall 100 % y cero falsos positivos. No usa IA, así que corre en CI (`--check`) y como test.

**Trade-off.** Las pruebas en SQL son fáciles de leer y de auditar, pero el texto de las descripciones queda armado en SQL. Guardar el linaje completo hace pesado un hallazgo de stock (cientos de filas); el informe lo resume por archivo y la lista completa queda en `gold/hallazgos.parquet`. Un hallazgo que desaparece en una corrida (porque se corrigió el dato) no queda registrado como cerrado: solo se conserva el estado de los que siguen.

**Cuándo revisarla.** Si un equipo de auditoría necesita historial de estados, si las referencias de precio pasan a ser diarias o si una prueba nueva necesita datos que no están en silver.

## ADR-011 · Tablero Streamlit y despliegue de la demo

- **Estado:** aceptada
- **Fecha:** 2026-12-08

**Contexto.** La demo pública tiene que mostrar el lago sin que nadie corra comandos: en Streamlit Community Cloud solo está lo que se commitea (landing, config y código), no bronze, silver ni gold. Las páginas tienen que mostrar la evidencia hasta la fila de origen y la incorporación de COOP-D, cuya propuesta original de la IA se borraba al aprobarla.

**Decisión.**

- **El tablero arma su lago.** Si no existe `data/gold/hallazgos.parquet`, `app/Inicio.py` ingesta los envíos de `config/demo.yaml` (las mismas fechas de recepción que el README, supuesto del escenario), corre `lake build` y `lake audit` una sola vez por proceso (`st.cache_resource`). Si el catálogo ya tiene lotes, no reingesta: solo reconstruye silver y gold.
- **Datos fuera de Streamlit.** `lake.dashboard.data` arma lo que muestra cada página (resumen, lotes, cuarentena, hallazgos, evidencia, stock y recorrido de un dato) con registros simples, y `lake.dashboard.fmt` da el formato argentino (1.234.567,8 y dd/mm/aaaa). Las páginas en `app/paginas/` solo dibujan. Así se prueba la lógica sin un navegador, y `streamlit.testing` (AppTest) recorre las siete páginas en los tests.
- **Evidencia desde bronze.** Las filas de un hallazgo se muestran como las mandó la cooperativa: la fila de bronze (en Excel, cada letra con el nombre del encabezado de la planilla) y, en *Recorrido de un dato*, la línea original del CSV, la fila de la planilla o el registro del JSON, leídos de landing.
- **Stock sin recalcular la tolerancia.** La página de stock marca las filas que son hallazgos de AUD-08 (mismo linaje); la tolerancia la decide solo la prueba.
- **La propuesta de la IA se archiva.** `lake map-approve` ya no borra la propuesta original: la mueve a `config/mappings/historial/ia/<COOP>.v<N>.yaml`. La de COOP-D v1 se recuperó del historial de git. La página *Incorporar una cooperativa* la muestra al lado del contrato aprobado y de `docs/mappings-log.md`, solo lectura.
- **Despliegue.** `requirements.txt` se genera con `uv export --no-hashes --format requirements-txt --no-dev --locked` (sin las herramientas de desarrollo) y CI falla si no coincide con `uv.lock`. El tablero no usa IA ni claves de API.

**Trade-off.** El primer arranque en la nube tarda unos segundos mientras arma el lago, y el lago se rearma cada vez que la plataforma reinicia el contenedor. Los gráficos usan el formato de números de Vega-Lite en los ejes; las tablas y las métricas usan el formato argentino.

**Cuándo revisarla.** Si el lago crece al punto de que armarlo al arrancar deja de ser razonable (entonces se publica gold ya armado) o si la demo necesita cambiar estados de hallazgos (hoy es de solo lectura).
