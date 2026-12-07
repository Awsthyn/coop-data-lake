# coop-data-lake

> **Prototipo de portfolio sobre organizaciones ficticias.** La "Federación Demo de Cooperativas" y sus cooperativas no existen, y todos los datos del repositorio son inventados. No representa a ninguna organización real.

Lago de datos de auditoría para una federación de cooperativas agropecuarias: recibe los datos que mandan cooperativas con sistemas distintos, los guarda tal cual llegaron, los normaliza a un formato común, valida su calidad y corre pruebas de auditoría que generan hallazgos con evidencia hasta el archivo y la fila de origen.

Estado: en construcción. Ya están la CLI y el generador de datos ficticios. Ver [docs/discovery.md](docs/discovery.md), [docs/PRUEBAS-DE-AUDITORIA.md](docs/PRUEBAS-DE-AUDITORIA.md), [docs/DECISIONS.md](docs/DECISIONS.md) y [docs/DATOS-FICTICIOS.md](docs/DATOS-FICTICIOS.md).

```bash
uv sync
uv run lake --help
uv run lake generate --seed 42 --force   # regenera data/landing y data/answer_key.csv
uv run pytest
```

## Summary (English)

Portfolio prototype of an audit data lake for a **fictitious** federation of Argentine agricultural cooperatives. It ingests files from cooperatives that use different systems, keeps them as received, normalizes them into a common format, validates data quality and runs documented audit tests that produce findings traceable to the source file and row. All organizations and data are fictitious. Stack: Python, DuckDB, Parquet, Streamlit.
