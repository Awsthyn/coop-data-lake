# Arquitectura

> Escenario ficticio. DuckDB y Parquet son las herramientas de la demo, no una recomendación: lo que se traslada al motor que use el equipo es el SQL y el diseño (capas, contratos, linaje, cuarentena). Las decisiones y sus alternativas están en [DECISIONS.md](DECISIONS.md).

## Capas

```mermaid
flowchart LR
    coops["Cooperativas<br/>CSV · Excel · JSON"] -->|envío| landing
    subgraph lago["Lago (data/)"]
        landing["<b>landing</b><br/>archivo tal cual llegó<br/>inmutable"]
        bronze["<b>bronze</b><br/>contenido crudo como texto<br/>+ lote, archivo y fila"]
        silver["<b>silver</b><br/>formato común validado"]
        cuarentena["<b>cuarentena</b><br/>filas mal formadas<br/>con su motivo"]
        gold["<b>gold</b><br/>modelos de auditoría,<br/>puntajes y hallazgos"]
        catalogo[("catálogo de lotes<br/>lake.duckdb")]
    end
    landing -->|lake ingest| bronze
    bronze -->|"lake build<br/>(contrato YAML aprobado)"| silver
    bronze -->|no valida| cuarentena
    silver -->|"lake audit<br/>(SQL: 3 modelos + 8 pruebas)"| gold
    landing -.registra.-> catalogo
    ia["Asistente de mapeo (IA)<br/>encabezados + 20 filas"] -.propone.-> contrato["contrato propuesto"]
    contrato -.una persona aprueba.-> bronze
    gold --> tablero["Tablero Streamlit"]
    gold --> informes["Informes de auditoría<br/>y CSV para Power BI"]
    cuarentena --> calidad["Reporte de calidad<br/>para la cooperativa"]
```

| Capa | Dónde | Qué vive ahí | Quién la escribe |
|---|---|---|---|
| **landing** | `data/landing/<COOP>/<AAAA-MM>/` | Los archivos como los mandó la cooperativa, byte por byte. Nunca se modifican ni se borran; una versión corregida es un archivo nuevo. En el repo está commiteado porque es ficticio. | La cooperativa (en la demo, `lake generate`) |
| **bronze** | `data/bronze/` | Un Parquet por lote: todas las columnas como texto, con sus nombres originales, más `_batch_id`, `_source_file`, `_source_sheet`, `_source_row` y `_ingested_at`. Las planillas guardan cada fila no vacía con sus columnas por letra; el JSON guarda su estructura anidada (ADR-007). | `lake ingest` |
| **silver** | `data/silver/<entidad>.parquet` | Las seis entidades del formato común (`asociados`, `recepciones`, `liquidaciones`, `despachos`, `ventas_insumos`, `stock_declarado`), con todas las cooperativas, `cooperativa_id`, `periodo_declarado` y el linaje. Solo lotes vigentes (no reemplazados). | `lake build`, aplicando el contrato de cada cooperativa (ADR-008) |
| **cuarentena** | `data/silver/quarantine/<entidad>.parquet` | Las filas que no cumplen el formato común, con el código del motivo, la columna, el valor recibido y el linaje. Ninguna prueba de auditoría las lee. | `lake build` |
| **gold** | `data/gold/` | `quality_scores` (calidad por lote en cinco dimensiones), los modelos `stock_conciliacion`, `posicion_asociado` y `merma_recalculada`, y `hallazgos.parquet` (ADR-010). | `lake build` (calidad) y `lake audit` |

bronze, silver y gold no se commitean: se regeneran desde landing con `lake ingest`, `lake build` y `lake audit`. Borrarlos no pierde nada.

## El catálogo de lotes

Vive en `data/lake.duckdb` (ADR-007). Un **lote** es una entidad de un archivo: una planilla de Excel con seis hojas son seis lotes.

- **`batches`:** un registro por lote, con cooperativa, archivo, hoja, hash SHA-256, tamaño, fecha de recepción, período declarado, entidad detectada, formato, codificación, separador, filas y estado (`recibido`, `procesado`, `con_errores` o `reemplazado`). Un lote que reemplaza a otro apunta a él en `reemplaza_a`.
- **`duplicados_omitidos`:** cada archivo que llegó otra vez idéntico (mismo hash). No se vuelve a procesar.
- **Vistas `bronze_<entidad>`:** sobre los Parquet de bronze, para consultar con SQL.

`lake status` muestra el catálogo por cooperativa. En el lago de la demo:

| Cooperativa | Archivos | Lotes | Duplicados omitidos | Reemplazados |
|---|---:|---:|---:|---:|
| COOP-A | 11 | 11 | 1 | 0 |
| COOP-B | 3 | 18 | 0 | 6 |
| COOP-C | 13 | 13 | 0 | 0 |
| COOP-D | 12 | 12 | 0 | 0 |

COOP-A reenvió un archivo idéntico (el duplicado omitido); COOP-B manda una planilla por mes con seis hojas y reenvió abril corregido (los seis lotes reemplazados).

## El linaje

Toda fila, de bronze en adelante, lleva `_batch_id`, `_source_file`, `_source_sheet` y `_source_row`, y ninguna transformación los pierde. La fila de origen es la línea física del CSV (el encabezado es la 1), el número de fila de Excel o la posición en el arreglo JSON, empezando en 1 (ADR-006): se puede abrir el archivo original y encontrarla.

Lo que agrupa filas conserva el linaje de **todas** las que lo explican, como lista: una conciliación de stock lleva los stocks declarados, las recepciones y los despachos que suma; un hallazgo de CTG duplicado lleva todas las recepciones con ese CTG. La página **Recorrido de un dato** del tablero sigue un registro de gold hasta la fila del archivo en landing, y `lake export-bi` saca ese linaje en tablas aparte (`<modelo>_linaje.csv`).

El `id` de un hallazgo es un hash del código de la prueba y de sus filas de origen ordenadas: el mismo hallazgo tiene el mismo `id` en cada corrida, y su estado se conserva.

## Cómo se incorpora una cooperativa

En lo técnico, una cooperativa nueva es un archivo YAML nuevo, no código nuevo (ADR-003). El procedimiento completo, con la parte de contacto con la cooperativa, está en [onboarding/PROCEDIMIENTO.md](onboarding/PROCEDIMIENTO.md).

1. `lake ingest COOP-X <carpeta>`: sin contrato, los lotes quedan en bronze como `sin_clasificar`.
2. `lake map-suggest COOP-X`: el asistente manda a la IA solo los encabezados y las primeras 20 filas de cada tabla, y valida la respuesta como un contrato del motor (una transformación fuera de la lista cerrada la rechaza). Escribe `config/mappings/proposed/COOP-X.yaml`, que nunca se aplica (ADR-004 y ADR-009).
3. `lake map-dry-run COOP-X`: aplica la propuesta sobre bronze sin escribir nada y muestra qué filas pasarían, cuáles irían a cuarentena y qué columnas obligatorias no tienen origen.
4. Una persona corrige la propuesta y la aprueba con `lake map-approve COOP-X --by "Nombre"`: falla si queda una columna obligatoria sin origen; si no, mueve el contrato a `config/mappings/` con quién lo aprobó, cuándo y su versión, guarda el original de la IA en `config/mappings/historial/ia/` y anota los cambios hechos a mano en [mappings-log.md](mappings-log.md).
5. `lake build`: clasifica los lotes con las reglas de archivo del contrato y lleva la cooperativa a silver.

Sin IA, el contrato se escribe a mano con el mismo formato (así están COOP-A, B y C). Qué tan bien propone la IA, medido contra esos contratos a mano, está en [evals/RESULTS.md](../evals/RESULTS.md).

## Cómo se agrega una prueba de auditoría

1. Escribirla primero en el [catálogo](PRUEBAS-DE-AUDITORIA.md), con el mismo formato que las demás: riesgo, lógica, datos, tolerancia, severidad, falsos positivos y qué se le pide a la cooperativa.
2. Sus parámetros (severidad, tolerancias) en `config/audit.yaml`, y su modelo en `AuditTests` de `src/lake/config.py`, que valida el archivo al cargarlo. Ningún valor de dominio va en el SQL.
3. `sql/audit/AUD-XX.sql`, con las mismas columnas de salida que las demás pruebas y la lista `linaje` de todas las filas que explican cada hallazgo. Lee las vistas `silver_<entidad>` (nunca la cuarentena) y las tablas de referencia (`audit_param`, `ref_merma`, `ref_precio`, etc.).
4. Su código en `AUDIT_CODES` (`src/lake/audit/engine.py`) y sus textos para los informes (pedido a la cooperativa, impacto) en `src/lake/audit/catalog.py`.
5. Un error plantado en el generador (`src/lake/generator/plan.py`), con su fila en `data/answer_key.csv`, y regenerar los datos con `lake generate --seed 42 --force`.
6. Un test con un caso que la dispara y otro casi igual que no (justo dentro y justo fuera de la tolerancia), y `uv run python -m evals.audit_eval`: tiene que seguir en recall 100 % y cero falsos positivos.

## Cómo se llevaría a producción

El prototipo demuestra el diseño con datos ficticios. Para usarlo con cooperativas reales falta, como mínimo:

- **Datos reales con permisos y resguardo.** Acuerdos con cada cooperativa sobre qué datos se mandan y para qué, acceso restringido a los archivos de landing (tienen datos personales de los asociados) y una política de cuánto tiempo se guardan.
- **El motor que use el equipo.** SQL Server, Postgres o el que sea: las capas pasan a esquemas o bases, los Parquet a tablas y el catálogo a tablas del motor. El SQL de `sql/gold` y `sql/audit` es estándar y se traslada con ajustes menores; el motor de contratos en Python sigue igual.
- **Recepción automática de archivos.** Hoy se ingesta una carpeta a mano. Haría falta una casilla de correo, una carpeta compartida o un formulario de carga por cooperativa, que registre el lote y avise a la cooperativa que llegó.
- **Historial de estados de los hallazgos y respuestas de la cooperativa.** Hoy un hallazgo tiene un solo estado (`abierto`) que se conserva entre corridas. Falta registrar quién lo cambió, cuándo, por qué, la respuesta de la cooperativa y el respaldo que mostró.
- **Usuarios y roles.** Quién ve qué cooperativa, quién aprueba contratos, quién cambia el estado de un hallazgo. El tablero de la demo es público y no tiene usuarios.
- **Backups.** De landing sobre todo: es lo único que no se puede regenerar. El resto se reconstruye desde landing.
- **IA solo bajo contrato, o sin IA.** La demo usa el tier gratuito de Gemini, donde el proveedor puede usar los prompts para entrenar; por eso la IA solo ve encabezados y filas ficticias. Con datos reales, el asistente tiene que ir con un proveedor bajo contrato que no entrene con los datos, o no usarse: los contratos se pueden escribir a mano.
- **Fuentes de referencia acordadas.** Los precios de referencia de la demo son ilustrativos y las tolerancias son supuestos del escenario: el equipo tiene que definir qué fuente de precios y qué tolerancias usar.
