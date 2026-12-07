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
