# coop-data-lake

> **Prototipo de portfolio sobre organizaciones ficticias.** La "Federación Demo de Cooperativas" y sus cooperativas no existen, y todos los datos del repositorio son inventados. No representa a ninguna organización real.

Lago de datos de auditoría para una federación de cooperativas agropecuarias: recibe los datos que mandan cooperativas con sistemas distintos, los guarda tal cual llegaron, los normaliza a un formato común, valida su calidad y corre pruebas de auditoría que generan hallazgos con evidencia hasta el archivo y la fila de origen.

**Demo en vivo:** [coop-data-lake.streamlit.app](https://coop-data-lake.streamlit.app/) (datos ficticios; la primera visita puede tardar unos segundos mientras arma el lago).

Estado: en construcción. Ya están el generador de datos ficticios, la ingesta a bronze, la normalización a silver con cuarentena, los puntajes de calidad, el informe de calidad para cada cooperativa, el asistente de mapeo con IA, los modelos gold, las ocho pruebas de auditoría con sus hallazgos, el informe de auditoría y el tablero. Ver [docs/discovery.md](docs/discovery.md), [docs/PRUEBAS-DE-AUDITORIA.md](docs/PRUEBAS-DE-AUDITORIA.md), [docs/DECISIONS.md](docs/DECISIONS.md) y [docs/DATOS-FICTICIOS.md](docs/DATOS-FICTICIOS.md).

```bash
uv sync
uv run lake --help
uv run lake generate --seed 42 --force   # regenera data/landing y data/answer_key.csv
uv run pytest
```

### Demo de punta a punta

Las fechas de recepción son un **supuesto del escenario** (también están en `config/demo.yaml`, que usa el tablero): COOP-B manda tarde y reenvía abril corregido junto con mayo.

```bash
uv run lake ingest COOP-A data/landing/COOP-A/2026-04 --recibido-el 2026-05-07
uv run lake ingest COOP-A data/landing/COOP-A/2026-05 --recibido-el 2026-06-08
uv run lake ingest COOP-B data/landing/COOP-B/2026-04 --recibido-el 2026-05-14
uv run lake ingest COOP-B data/landing/COOP-B/2026-05 --recibido-el 2026-06-12
uv run lake ingest COOP-C data/landing/COOP-C/2026-04 --recibido-el 2026-05-04
uv run lake ingest COOP-C data/landing/COOP-C/2026-05 --recibido-el 2026-06-03
uv run lake ingest COOP-D data/landing/COOP-D/2026-04 --recibido-el 2026-05-11
uv run lake ingest COOP-D data/landing/COOP-D/2026-05 --recibido-el 2026-06-10
uv run lake status                    # lotes, duplicados y reemplazos
uv run lake build                     # bronze -> silver -> calidad
uv run lake check                     # sale con código 1 si una cooperativa baja del umbral
uv run lake quality-report COOP-B     # reports/calidad_COOP-B_2026-05.md y .xlsx
```

### Asistente de mapeo (cooperativa nueva)

COOP-D llegó sin contrato: sus lotes quedaban en bronze sin clasificar. El asistente propuso un contrato con IA y una persona lo probó, lo corrigió y lo aprobó (ADR-004 y ADR-009); el contrato está en [config/mappings/COOP-D.yaml](config/mappings/COOP-D.yaml) y el cambio hecho a mano, en [docs/mappings-log.md](docs/mappings-log.md). Para una cooperativa nueva, el recorrido es:

```bash
uv run lake map-suggest COOP-D        # IA: escribe config/mappings/proposed/COOP-D.yaml (no se aplica)
uv run lake map-dry-run COOP-D        # prueba la propuesta sobre bronze, sin escribir silver
uv run lake map-approve COOP-D --by "Nombre"   # solo si no faltan columnas obligatorias
uv run lake build                     # ahora COOP-D entra a silver
```

- La IA recibe solo los encabezados y 20 filas ficticias de cada tabla, nunca el archivo completo. Cada llamada queda en `data/llm_calls.csv`.
- `map-suggest` usa Gemini y necesita `GEMINI_API_KEY` en el entorno o en `.env` (ver `.env.example`). Sin clave, `map-dry-run` y `map-approve` funcionan con las propuestas guardadas en `config/mappings/proposed/`.
- Al aprobar, el contrato pasa a `config/mappings/` con quién lo aprobó, cuándo y su versión, y los cambios hechos a mano quedan en [docs/mappings-log.md](docs/mappings-log.md).
- `uv run python -m evals.mapping_eval` compara las propuestas de la IA para COOP-A, B y C con sus contratos hechos a mano y escribe su sección de `evals/RESULTS.md`. Usa la API real: no corre en los tests ni en CI.

### Auditoría (gold y hallazgos)

Con silver armado, las ocho pruebas del [catálogo](docs/PRUEBAS-DE-AUDITORIA.md) corren en SQL sobre los registros bien formados (ADR-010):

```bash
uv run lake audit                     # gold/ + gold/hallazgos.parquet, resumen por cooperativa y severidad
uv run lake audit-report COOP-A       # reports/auditoria_COOP-A_2026-05.md
uv run python -m evals.audit_eval     # hallazgos contra el answer key: sección de evals/RESULTS.md
```

- Modelos gold en `sql/gold/`: conciliación de stock por planta, grano y período (el cierre de un período es el inicio del siguiente), posición de cada asociado por grano y campaña, y merma recalculada con la tabla de la norma para cada recepción.
- Cada hallazgo lleva un id estable (hash de la prueba y de sus filas de origen), un estado (`abierto` la primera vez; se conserva entre corridas) y el linaje de **todas** las filas que lo explican.
- Tolerancias, severidades, tabla de mermas y precios de referencia se leen de `config/`; ninguno está escrito en el SQL. Ninguna prueba lee filas en cuarentena.
- La evaluación (sin IA, corre en CI) exige recall 100 % y cero falsos positivos sobre los 24 errores de auditoría plantados. Resultado actual en [evals/RESULTS.md](evals/RESULTS.md).

### Tablero

```bash
uv run streamlit run app/Inicio.py
```

Publicado en [coop-data-lake.streamlit.app](https://coop-data-lake.streamlit.app/).

Si todavía no existe `data/gold`, el tablero arma el lago al arrancar (ingesta los envíos de `config/demo.yaml`, `lake build` y `lake audit`). Páginas:

1. **Resumen:** cooperativas, último lote, puntaje de calidad y hallazgos abiertos por severidad, con semáforo.
2. **Cooperativa:** las cinco dimensiones de calidad, los lotes recibidos (con duplicados omitidos y reemplazos), las filas en cuarentena con su motivo y la descarga del reporte de calidad.
3. **Hallazgos:** tabla filtrable con descarga a Excel; el detalle de cada uno con su pedido a la cooperativa y la evidencia como llegó (desde bronze), con archivo y fila.
4. **Stock:** conciliación por planta y grano, con las diferencias fuera de tolerancia resaltadas.
5. **Recorrido de un dato:** de un registro de gold a la fila original del archivo de landing, pasando por silver y bronze.
6. **Incorporar una cooperativa:** la propuesta de la IA para COOP-D al lado del contrato aprobado y lo que se corrigió a mano (solo lectura).
7. **Cómo funciona:** las capas en lenguaje simple y los links al catálogo de pruebas y a los resultados de las evaluaciones.

Para Streamlit Community Cloud: archivo principal `app/Inicio.py`, Python 3.12. `requirements.txt` sale de `uv.lock` (`uv export --no-hashes --format requirements-txt --no-dev --locked -o requirements.txt`) y CI verifica que esté al día. El tablero no usa IA ni necesita claves.

### Power BI

```bash
uv run lake export-bi
```

Escribe en `exports/powerbi/` los modelos gold (`quality_scores`, `hallazgos`, `stock_conciliacion`, `posicion_asociado`), una tabla `cooperativas` y el linaje de cada fila de gold, como CSV que Power BI Desktop en español abre sin configurar nada (UTF-8 con BOM, punto y coma, coma decimal). Pasos para conectarlos, relaciones y medidas DAX sugeridas en [docs/powerbi/README.md](docs/powerbi/README.md).

## Summary (English)

Portfolio prototype of an audit data lake for a **fictitious** federation of Argentine agricultural cooperatives. It ingests files from cooperatives that use different systems, keeps them as received, normalizes them into a common format, validates data quality (an AI mapping assistant proposes ingestion contracts for new cooperatives, which a person must approve) and runs documented audit tests that produce findings traceable to the source file and row. All organizations and data are fictitious. Stack: Python, DuckDB, Parquet, Streamlit. Live demo: [coop-data-lake.streamlit.app](https://coop-data-lake.streamlit.app/).
