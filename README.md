# coop-data-lake

> **Prototipo de portfolio sobre organizaciones ficticias.** La "Federación Demo de Cooperativas" y sus cooperativas no existen, y todos los datos del repositorio son inventados. No representa a ninguna organización real.

Lago de datos de auditoría para una federación de cooperativas agropecuarias: recibe los datos que mandan cooperativas con sistemas distintos, los guarda tal cual llegaron, los normaliza a un formato común, valida su calidad y corre pruebas de auditoría que generan hallazgos con evidencia hasta el archivo y la fila de origen.

Estado: en construcción. Ya están el generador de datos ficticios, la ingesta a bronze, la normalización a silver con cuarentena, los puntajes de calidad y el informe de calidad para cada cooperativa. Ver [docs/discovery.md](docs/discovery.md), [docs/PRUEBAS-DE-AUDITORIA.md](docs/PRUEBAS-DE-AUDITORIA.md), [docs/DECISIONS.md](docs/DECISIONS.md) y [docs/DATOS-FICTICIOS.md](docs/DATOS-FICTICIOS.md).

```bash
uv sync
uv run lake --help
uv run lake generate --seed 42 --force   # regenera data/landing y data/answer_key.csv
uv run pytest
```

### Demo de punta a punta

Las fechas de recepción son un **supuesto del escenario**: COOP-B manda tarde y reenvía abril corregido junto con mayo.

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

## Summary (English)

Portfolio prototype of an audit data lake for a **fictitious** federation of Argentine agricultural cooperatives. It ingests files from cooperatives that use different systems, keeps them as received, normalizes them into a common format, validates data quality and runs documented audit tests that produce findings traceable to the source file and row. All organizations and data are fictitious. Stack: Python, DuckDB, Parquet, Streamlit.
