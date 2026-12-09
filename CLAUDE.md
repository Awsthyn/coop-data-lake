# CLAUDE.md · coop-data-lake

Prototipo de portfolio: lago de datos de auditoría para una federación de cooperativas agropecuarias **ficticia** de Argentina ("Federación Demo de Cooperativas"). Recibe datos de cooperativas con sistemas distintos, los guarda tal cual llegaron, los normaliza a un formato común, valida su calidad y corre pruebas de auditoría que generan hallazgos con evidencia.

Documentos de referencia: [docs/discovery.md](docs/discovery.md), [docs/PRUEBAS-DE-AUDITORIA.md](docs/PRUEBAS-DE-AUDITORIA.md), [docs/DECISIONS.md](docs/DECISIONS.md). Leelos antes de cambiar el diseño.

## Idiomas

- Código, identificadores, comentarios, docstrings y mensajes de commit: **inglés**.
- UI, documentos, reportes e informes generados: **español rioplatense**.
- README en español con un resumen en inglés.
- Los nombres de entidades y columnas del formato común están en español porque son términos de dominio (`asociados`, `recepciones`, `kg_netos`); el resto del código, en inglés.

## Escenario

| Cooperativa | Formato |
|---|---|
| COOP-A "Laguna Seca Demo" | ERP viejo: un CSV por entidad, separador `;`, coma decimal, fechas `dd/mm/aaaa`, Latin-1, encabezados abreviados |
| COOP-B "Los Aromos Demo" | Excel armado a mano: una hoja por entidad, título y filas en blanco antes del encabezado, celdas combinadas, fila de totales, granos y CUIT escritos de formas distintas |
| COOP-C "Santa Clara Demo" | ERP moderno: JSON anidado, fechas ISO, productos con código y catálogo aparte |
| COOP-D "El Ombú Demo" | Formato nuevo sin mapeo, para demostrar el asistente de mapeo |

Entidades del formato común: `asociados`, `recepciones` (granos con CTG), `liquidaciones`, `despachos`, `ventas_insumos`, `stock_declarado`.

## Capas (ADR-001)

- **landing:** archivo tal cual llegó. Inmutable: nunca se modifica ni se borra. Un reenvío corregido es un archivo nuevo.
- **bronze:** contenido crudo + metadatos de lote (cooperativa, hash del archivo, fecha de recepción).
- **silver:** formato común validado. Lo que no valida va a **cuarentena** con su motivo; nunca se descarta en silencio.
- **gold:** modelos de auditoría y hallazgos.

### Regla de linaje (no negociable)

Toda fila de bronze en adelante lleva `_batch_id`, `_source_file` y `_source_row`. **Ninguna transformación los pierde.** Un agregado o un hallazgo conserva el linaje de todas las filas que lo explican (por ejemplo, como lista). Si un cambio rompe esta regla, no está terminado.

### Otras reglas del pipeline

- Idempotencia: procesar dos veces el mismo lote o recibir un archivo idéntico no duplica nada.
- Una versión corregida de un archivo convive con la anterior en landing y bronze; silver y gold usan la última.
- Calidad del dato ≠ hallazgo de auditoría: un registro mal formado va a cuarentena; un hallazgo sale solo de registros bien formados. Ninguna prueba de auditoría lee filas en cuarentena.
- El motor de ingesta es genérico y determinístico; cada cooperativa tiene su contrato YAML (ADR-003). Una cooperativa nueva es un YAML nuevo, no código nuevo.
- La IA solo propone contratos; ninguno se aplica sin aprobación humana registrada. La IA nunca ve datos fuera de encabezados y una muestra de filas ficticias (ADR-004).

## Dominio

- Federación y cooperativas **ficticias**. Nunca usar nombres, marcas, logos ni datos de organizaciones reales (tampoco de la organización a la que apunta este portfolio). Los nombres de cooperativas llevan "Demo". La UI muestra un banner que lo aclara.
- Solo datos ficticios: asociados, CUIT, CTG y operaciones generados.
- **No inventar valores de dominio.** La tabla de mermas por humedad, los rangos de precios y las tolerancias se cargan desde `config/` con su fuente (norma, organismo, página, fecha de consulta). Lo ilustrativo se marca como **ilustrativo**; lo que no tiene fuente se marca como **supuesto del escenario**. Ningún valor de dominio va hardcodeado en Python o SQL.
- Nombres de documentos y formularios (CPE, CTG, liquidación primaria de granos) y el algoritmo del dígito verificador de CUIT se verifican contra la fuente oficial antes de usarse.

## Estructura

```text
src/lake/
  ingest/      # landing -> bronze: batch registration, hashing, raw reads (readers.py), catalog.py
  contracts/   # Pydantic models for ingestion contracts (closed list of transforms)
  transform/   # bronze -> silver: generic engine that applies a contract (ops.py)
  quality/     # common format (schema.py), quarantine reasons, scores, report
  audit/       # engine.py runs sql/gold and sql/audit with config tables; report.py; catalog.py texts
  llm/         # LLM providers: generate_structured with Gemini and a fake; retries, quota, data/llm_calls.csv
  mapping/     # mapping assistant: bronze samples, prompt, proposals, dry-run, approval, eval measures
  generator/   # `lake generate`: fictitious cooperatives, planted errors (plan.py), answer key
  dashboard/   # data.py (what each page shows), fmt.py (Argentine formats), demo.py (builds the demo lake)
  config.py    # Pydantic loaders for config/ (fail with a clear message if a source is missing)
  cuit.py      # CUIT check digit
  arrow.py     # typed pyarrow wrappers; the only file with relaxed pyright rules
  paths.py     # LakePaths: landing, bronze, silver, gold and the catalog
  pipeline.py  # `lake build`: bronze -> silver -> quality
  onboarding.py  # config/onboarding.yaml: onboarding states, dates that follow the state
  bi.py        # `lake export-bi`: gold as CSV for Power BI in Spanish (BOM, `;`, decimal comma)
  cli.py       # Typer app exposed as `lake`
sql/
  silver/      # one model per file
  gold/        # one model per file, with a header comment explaining what it computes
  audit/       # AUD-01.sql ... AUD-08.sql, all with the same output columns and a `linaje` list
  macros.sql   # text formatting and finding_id (no domain values)
config/
  reference/   # domain values with source: mermas_humedad.yaml, rangos_precios.yaml, granos.yaml, ctg.yaml
  canonical/   # common format: one schema per entity (types, required, rules)
  quality.yaml # quality score weights, timeliness and the `lake check` threshold
  audit.yaml   # tolerance and severity per audit test
  generator.yaml  # scenario parameters of the generator (supuestos del escenario)
  demo.yaml    # reception date of each shipment, used to build the demo lake (supuesto del escenario)
  onboarding.yaml  # onboarding tracker per cooperative (state, dates, next steps), shown on Resumen
  mappings/    # one ingestion contract per cooperative; only `estado: aprobado` is applied
    proposed/  # AI proposals (`estado: propuesto`, never applied); proposed/ia/ keeps the untouched originals
    historial/ia/  # the AI's original behind each approved version (<COOP>.vN.yaml), never applied
data/
  landing/     # committed (fictitious data, regenerate with `lake generate --seed 42 --force`)
  answer_key.csv  # planted errors; ONLY tests and evals read it, never the pipeline
  bronze/      # NOT committed, regenerated by `lake build`
  silver/      # NOT committed
  gold/        # NOT committed
reports/       # NOT committed: quality reports for the cooperatives
exports/       # NOT committed: exports/powerbi/ written by `lake export-bi`
app/           # Streamlit dashboard: Inicio.py (entry, banner, builds the lake), comun.py, paginas/
tests/
evals/         # one section each in RESULTS.md: mapping_eval.py (real API, by hand, not in CI); audit_eval.py (answer key, runs in CI)
docs/          # discovery, catalog, decisions, ARQUITECTURA.md, NOTA-PARA-AUDITORIA.md, DATOS-FICTICIOS.md,
               # mappings-log.md, onboarding/ (procedure, data request, visit checklist), powerbi/, img/
```

- `data/landing/**` is marked `-text` in `.gitattributes`: its bytes (CRLF, Latin-1, BOM) are part of the scenario and must not be normalized.
- Source rows follow ADR-006: CSV physical line (header = 1), Excel row number, JSON 1-based array position.
- Bronze (ADR-007): everything as text, nothing renamed; Excel keeps every non-empty row with columns named by letter; JSON keeps structs. A batch is one entity of one file. Catalog tables `batches` and `duplicados_omitidos` and the `bronze_<entidad>` views live in `data/lake.duckdb` (not committed).
- Silver (ADR-008): one file per entity with every cooperative, `cooperativa_id`, `periodo_declarado` and lineage (`_batch_id`, `_source_file`, `_source_sheet`, `_source_row`). A row that fails the common format goes to `silver/quarantine/<entidad>.parquet` with a reason code from `quality/reasons.py`. The CUIT check digit is NOT a quality rule (it is AUD-06).
- Never edit files in `data/landing` by hand: change the generator and regenerate. A test checks that the committed data matches seed 42.
- Mapping assistant (ADR-009): `lake map-suggest` sends only headers and the first 20 rows of each source table; the answer is validated as the engine's `Contract` (an op outside the closed list rejects it) and written to `config/mappings/proposed/`. `lake map-dry-run` writes nothing. `lake map-approve --by` refuses while a required column has no source, then moves the contract to `config/mappings/` and logs hand changes in `docs/mappings-log.md`. `lake build` classifies `sin_clasificar` batches with the approved contract's file rules.
- Dashboard (ADR-011): `app/Inicio.py` builds the lake if `data/gold/hallazgos.parquet` is missing (ingest of `config/demo.yaml`, build, audit). Resumen also shows the onboarding tracker of `config/onboarding.yaml` (its reception and approval dates must match `config/demo.yaml` and the contracts; a test checks it). Pages only draw what `lake.dashboard.data` returns; numbers go through `lake.dashboard.fmt`. `LAKE_DATA_DIR` points it at another lake (tests use AppTest on a temporary one). `requirements.txt` is `uv export --no-hashes --format requirements-txt --no-dev --locked` and CI checks it.
- Power BI export: `lake export-bi` writes quality_scores, hallazgos, stock_conciliacion, posicion_asociado and cooperativas as CSV (UTF-8 with BOM, `;`, decimal comma, ISO dates). The `linaje` list is not dropped: each keyed model gets `<modelo>_linaje.csv`, one row per source row, keyed by `id`, `clave_stock` or `clave_posicion`. Steps, relationships and DAX measures in `docs/powerbi/README.md`.
- Audit (ADR-010): `lake audit` runs in an in-memory DuckDB over `silver_<entidad>` views (never quarantine) plus tables loaded from config (`audit_param`, `ref_merma`, `ref_recibo`, `ref_precio`, `ref_grano`, `ref_cuit` from lake.cuit). It writes the gold models and `gold/hallazgos.parquet`; a finding's `id` hashes the test code and its sorted source rows (file, sheet, row) and its `estado` survives re-runs. `evals/audit_eval.py` must keep recall 100 % and zero false positives.

## Stack

Python 3.12+ con `uv`, DuckDB, Parquet (pyarrow), pandas solo para leer Excel (openpyxl), Pydantic v2 para configuración y contratos, Typer para la CLI `lake`, Streamlit para el tablero, `google-genai` (Gemini free tier) para el asistente de mapeo.

## Tests

- **Ningún test llama a una API real de LLM.** Se usa el proveedor falso de `src/lake/llm/`. Las evaluaciones contra el modelo real están fuera de la suite y no corren en CI.
- Las pruebas de auditoría se testean contra los **errores plantados del generador** (answer key): 100 % de detección y cero hallazgos en un lote limpio.
- Cada prueba de auditoría tiene un caso que la dispara y uno casi igual que no la dispara (justo dentro y justo fuera de la tolerancia).
- No se modifican ni borran tests existentes, ni se bajan tolerancias o umbrales para que algo pase. Si una prueba falla, se corrige la lógica.

## Antes de dar algo por terminado

Correr y mostrar cada comando con su **resultado real** (no un resumen inventado):

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

Los cuatro tienen que estar en verde. Si algo no se pudo verificar, decirlo explícitamente. Al final, listar archivos creados o modificados, qué se verificó y qué no.
