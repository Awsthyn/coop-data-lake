# coop-data-lake

> **Prototipo de portfolio sobre organizaciones ficticias.** La "Federación Demo de Cooperativas" y sus cooperativas no existen, y todos los datos del repositorio son inventados. No representa a ninguna organización real.

Lago de datos de auditoría para una federación de cooperativas agropecuarias. Recibe los datos que mandan cooperativas con sistemas distintos, los guarda tal cual llegaron, los normaliza a un formato común, valida su calidad y corre pruebas de auditoría que generan hallazgos con evidencia hasta el archivo y la fila de origen.

**Demo en vivo:** [coop-data-lake.streamlit.app](https://coop-data-lake.streamlit.app/) (datos ficticios). Si nadie la abrió en un tiempo, puede estar dormida: aparece un botón para despertarla y hay que esperar a que arranque. La primera visita también tarda mientras arma el lago.

**Para Auditoría (sin jerga):** [docs/NOTA-PARA-AUDITORIA.md](docs/NOTA-PARA-AUDITORIA.md), una página.

![Página Resumen del tablero: cooperativas con semáforo, puntaje de calidad y hallazgos abiertos por severidad](docs/img/resumen.png)

## El problema

En el escenario, cada cooperativa manda lo que puede, en el formato que tiene, y Auditoría arma todo a mano antes de cada visita ([discovery](docs/discovery.md)):

- **Formatos distintos:** un ERP viejo que exporta CSV con `;` y Latin-1, planillas de Excel armadas a mano con títulos, celdas combinadas y totales, un ERP moderno con JSON anidado, y una cooperativa nueva con un formato que nadie mapeó.
- **Trabajo que no se reutiliza:** la consolidación se rehace en cada visita, y un reenvío corregido obliga a rehacerla.
- **"El dato vino mal" mezclado con "el dato muestra un problema":** un CUIT con letras y un CUIT bien escrito pero inválido terminan en la misma lista.
- **Sin trazabilidad:** cuesta volver al archivo y la fila de donde salió un número del informe.

## Las capas

```text
Cooperativas ──> landing ──> bronze ──> silver ──> gold ──> tablero, informes, Power BI
                 tal cual    crudo +    formato    modelos,
                 llegó       lote,      común      calidad y
                 (inmutable) archivo    validado   hallazgos
                             y fila        │
                                           └──> cuarentena: filas mal formadas con su motivo
```

- **landing:** el archivo como llegó, byte por byte. Nunca se modifica; una versión corregida es un archivo nuevo y un reenvío idéntico se detecta por su hash y no se duplica.
- **bronze:** el contenido crudo, todo como texto, con el lote, el archivo y la fila de origen.
- **silver:** el formato común (`asociados`, `recepciones`, `liquidaciones`, `despachos`, `ventas_insumos`, `stock_declarado`), traducido con un contrato YAML por cooperativa. Lo que no cumple va a **cuarentena** con su motivo.
- **gold:** puntajes de calidad, conciliación de stock, posición de cada asociado, merma recalculada y hallazgos.

Toda fila lleva su linaje (`_batch_id`, `_source_file`, `_source_sheet`, `_source_row`) y cada hallazgo guarda el de **todas** las filas que lo explican. Diagrama, catálogo de lotes y linaje en [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md).

## Las 8 pruebas de auditoría

Corren en SQL solo sobre registros bien formados (ninguna lee la cuarentena). Tolerancias y severidades están en `config/audit.yaml`. El [catálogo](docs/PRUEBAS-DE-AUDITORIA.md) explica, para cada una, el riesgo que cubre, la lógica, los falsos positivos posibles y qué se le pide a la cooperativa.

| Código | Prueba | Qué detecta | Severidad |
|---|---|---|---|
| [AUD-01](docs/PRUEBAS-DE-AUDITORIA.md#aud-01--ctg-duplicado) | CTG duplicado | La misma carta de porte registrada en más de una recepción | Alta |
| [AUD-02](docs/PRUEBAS-DE-AUDITORIA.md#aud-02--liquidado-sin-respaldo) | Liquidado sin respaldo | Más kilos liquidados a un asociado que los recibidos, por grano y campaña | Alta |
| [AUD-03](docs/PRUEBAS-DE-AUDITORIA.md#aud-03--merma-por-humedad-mal-aplicada) | Merma por humedad mal aplicada | Merma registrada distinta de la que da la tabla de la norma | Media |
| [AUD-04](docs/PRUEBAS-DE-AUDITORIA.md#aud-04--precio-fuera-de-rango) | Precio fuera de rango | Precio de liquidación fuera de la banda de referencia (ilustrativa) | Media |
| [AUD-05](docs/PRUEBAS-DE-AUDITORIA.md#aud-05--operaciones-con-asociados-fuera-del-padrón-o-dados-de-baja) | Asociado fuera del padrón o dado de baja | Operaciones con alguien que no era asociado a la fecha | Alta |
| [AUD-06](docs/PRUEBAS-DE-AUDITORIA.md#aud-06--cuit-inválido) | CUIT inválido | CUIT de 11 dígitos con el dígito verificador incorrecto | Media |
| [AUD-07](docs/PRUEBAS-DE-AUDITORIA.md#aud-07--numeración-de-facturas-de-insumos-duplicada-o-con-saltos) | Facturas de insumos duplicadas o con saltos | Números repetidos o faltantes por tipo de comprobante y punto de venta | Media |
| [AUD-08](docs/PRUEBAS-DE-AUDITORIA.md#aud-08--diferencia-de-stock) | Diferencia de stock | Stock declarado al cierre que no cierra con inicial + recepciones − despachos | Alta |

![Página Hallazgos: tabla filtrable con kilos y montos involucrados y descarga a Excel](docs/img/hallazgos.png)

## Resultados de las evaluaciones

Detalle y fecha en [evals/RESULTS.md](evals/RESULTS.md).

**Pruebas de auditoría** (sin IA, corre en CI): contra los 24 errores de auditoría plantados en los datos ficticios (3 por prueba), las 8 pruebas los encuentran todos y no marcan ningún hallazgo de más. Ningún hallazgo usa filas en cuarentena.

| Plantados | Hallazgos | Verdaderos positivos | Falsos positivos | Falsos negativos | Recall | Precisión |
|---:|---:|---:|---:|---:|---:|---:|
| 24 | 24 | 24 | 0 | 0 | 100,0 % | 100,0 % |

**Asistente de mapeo** (IA, se corre a mano): la propuesta de gemini-3.5-flash-lite comparada con los contratos escritos a mano.

| Cooperativa | Columnas | Transformaciones | Valores categóricos |
|---|---|---|---|
| COOP-A | 100,0 % (52/52) | 98,0 % (50/51) | 66,7 % (14/21) |
| COOP-B | 100,0 % (52/52) | 89,4 % (42/47) | no aplica |
| COOP-C | 92,3 % (48/52) | 100,0 % (46/46) | 100,0 % (13/13) |

**Calidad del dato:** los 21 errores de calidad plantados terminan en cuarentena con el motivo esperado (lo mide `tests/test_silver.py`).

Estos números miden la lógica contra errores que plantó el mismo autor: dicen que las pruebas hacen lo que el catálogo describe, no cómo rendirían con datos reales.

## Incorporar una cooperativa nueva

Una cooperativa nueva es un contrato YAML nuevo, no código nuevo. La IA solo propone: ve los encabezados y 20 filas de ejemplo de cada tabla, y ningún contrato se aplica sin que una persona lo apruebe (ADR-004 y ADR-009).

```bash
uv run lake map-suggest COOP-D        # IA: escribe config/mappings/proposed/COOP-D.yaml (no se aplica)
uv run lake map-dry-run COOP-D        # prueba la propuesta sobre bronze, sin escribir silver
uv run lake map-approve COOP-D --by "Nombre"   # falla si faltan columnas obligatorias
uv run lake build                     # ahora COOP-D entra a silver
```

COOP-D se incorporó así. Al aprobar, el dry-run dio 5.362 filas que pasan y 5 que van a cuarentena, y se cambiaron 2 campos a mano respecto de la propuesta ([docs/mappings-log.md](docs/mappings-log.md)). La página **Incorporar una cooperativa** del tablero muestra la propuesta al lado del contrato aprobado.

- `map-suggest` usa Gemini y necesita `GEMINI_API_KEY` en el entorno o en `.env` (ver `.env.example`). Sin clave, `map-dry-run` y `map-approve` funcionan con las propuestas guardadas en `config/mappings/proposed/`. Cada llamada queda en `data/llm_calls.csv`.
- La parte que no es código está en [docs/onboarding/](docs/onboarding/): el [procedimiento](docs/onboarding/PROCEDIMIENTO.md) paso por paso, el [pedido de información](docs/onboarding/PEDIDO-DE-INFORMACION.md) para la cooperativa y el [checklist de la visita](docs/onboarding/CHECKLIST-VISITA.md). El seguimiento de cada cooperativa está en `config/onboarding.yaml` y se ve en la página Resumen.

## Correrlo en local

Requiere Python 3.12+ y [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run lake generate --seed 42 --force   # regenera data/landing y data/answer_key.csv (ya están commiteados)
```

Ingesta de los envíos con su fecha de recepción. Las fechas son un **supuesto del escenario** y están también en `config/demo.yaml`: COOP-B manda tarde y reenvía abril corregido junto con mayo.

```bash
uv run lake ingest COOP-A data/landing/COOP-A/2026-04 --recibido-el 2026-05-07
uv run lake ingest COOP-A data/landing/COOP-A/2026-05 --recibido-el 2026-06-08
uv run lake ingest COOP-B data/landing/COOP-B/2026-04 --recibido-el 2026-05-14
uv run lake ingest COOP-B data/landing/COOP-B/2026-05 --recibido-el 2026-06-12
uv run lake ingest COOP-C data/landing/COOP-C/2026-04 --recibido-el 2026-05-04
uv run lake ingest COOP-C data/landing/COOP-C/2026-05 --recibido-el 2026-06-03
uv run lake ingest COOP-D data/landing/COOP-D/2026-04 --recibido-el 2026-05-11
uv run lake ingest COOP-D data/landing/COOP-D/2026-05 --recibido-el 2026-06-10
```

Después:

```bash
uv run lake status                    # lotes, duplicados y reemplazos por cooperativa
uv run lake build                     # bronze -> silver -> calidad
uv run lake check                     # puntaje de calidad; sale con código 1 si una cooperativa baja del umbral
uv run lake audit                     # modelos gold y hallazgos
uv run streamlit run app/Inicio.py    # tablero en http://localhost:8501
```

Si `data/gold` no existe, el tablero hace la ingesta, `lake build` y `lake audit` solo al arrancar: alcanza con `uv sync` y `streamlit run`.

Otros comandos:

```bash
uv run lake quality-report COOP-B     # reporte de calidad para la cooperativa: reports/calidad_COOP-B_2026-05.md y .xlsx
uv run lake audit-report COOP-A       # informe de auditoría: reports/auditoria_COOP-A_2026-05.md
uv run lake export-bi                 # CSV para Power BI en exports/powerbi/ (ver docs/powerbi/README.md)
uv run python -m evals.audit_eval     # hallazgos contra el answer key: sección de evals/RESULTS.md
uv run pytest                         # ningún test llama a una API real de IA
```

### El tablero

1. **Resumen:** cooperativas con semáforo, último lote, puntaje de calidad, hallazgos abiertos por severidad y el seguimiento de la incorporación.
2. **Cooperativa:** las cinco dimensiones de calidad, los lotes recibidos (con duplicados omitidos y reemplazos), las filas en cuarentena con su motivo y la descarga del reporte de calidad.
3. **Hallazgos:** tabla filtrable con descarga a Excel; el detalle de cada uno con su pedido a la cooperativa y la evidencia como llegó, con archivo y fila.
4. **Stock:** conciliación por planta y grano, con las diferencias fuera de tolerancia resaltadas.
5. **Recorrido de un dato:** de un registro de gold a la fila original del archivo, pasando por silver y bronze.
6. **Incorporar una cooperativa:** la propuesta de la IA para COOP-D al lado del contrato aprobado y lo que se corrigió a mano.
7. **Cómo funciona:** las capas en lenguaje simple y los links al catálogo y a las evaluaciones.

Deploy en Streamlit Community Cloud: archivo principal `app/Inicio.py`, Python 3.12. `requirements.txt` sale de `uv.lock` (`uv export --no-hashes --format requirements-txt --no-dev --locked -o requirements.txt`) y CI verifica que esté al día. El tablero no usa IA ni necesita claves.

### Power BI

`uv run lake export-bi` escribe los modelos gold, una tabla de cooperativas y el linaje de cada fila como CSV que Power BI Desktop en español abre sin configurar nada (UTF-8 con BOM, punto y coma, coma decimal). Pasos, relaciones y medidas DAX sugeridas en [docs/powerbi/README.md](docs/powerbi/README.md).

## Stack

Python 3.12 con uv · DuckDB · Parquet (pyarrow) · pandas y openpyxl solo para leer Excel · Pydantic v2 para configuración y contratos · Typer para la CLI `lake` · Streamlit para el tablero · google-genai (Gemini, tier gratuito) para el asistente de mapeo · pytest, Ruff y pyright estricto · GitHub Actions.

DuckDB y Parquet son las herramientas de la demo, no una recomendación: lo que se traslada al motor que use un equipo es el SQL y el diseño.

## Decisiones

Cada decisión, con sus alternativas y cuándo revisarla, está en [docs/DECISIONS.md](docs/DECISIONS.md): capas (ADR-001), Parquet + DuckDB (ADR-002), un contrato YAML por cooperativa (ADR-003), la IA solo propone (ADR-004), CUIT ficticios (ADR-005), fila de origen (ADR-006), bronze y lotes (ADR-007), silver y cuarentena (ADR-008), asistente de mapeo (ADR-009), gold y hallazgos (ADR-010) y tablero (ADR-011).

## Limitaciones

- **Todo es ficticio.** Las pruebas se midieron contra errores plantados por el mismo autor del generador. El recall de 100 % muestra que la lógica hace lo que dice el catálogo, no cómo funcionaría con datos reales, donde aparecerían los falsos positivos que el catálogo anticipa.
- **Nadie del rubro revisó todavía el catálogo de pruebas.** Las tolerancias son supuestos del escenario y los precios de referencia son ilustrativos.
- **Los hallazgos no tienen historial.** Su estado se conserva entre corridas, pero no se registra quién lo cambió ni la respuesta de la cooperativa.
- **No hay usuarios ni permisos.** El tablero de la demo es público.
- **La ingesta es manual**, por carpeta. No hay recepción automática de archivos.
- **La validación de CUIT es solo el dígito verificador**, sin consulta al padrón de ARCA.
- **El asistente de mapeo se midió una vez**, con un modelo y tres cooperativas. Usa el tier gratuito de Gemini: con datos reales haría falta un proveedor bajo contrato que no entrene con los datos, o escribir los contratos a mano.
- **No se registró cuánto llevó incorporar COOP-D.**
- **Power BI:** están los CSV y la guía; no se probaron en Power BI Desktop.

Lo que faltaría para producción está en [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md#cómo-se-llevaría-a-producción). Los datos ficticios y cómo se generan, en [docs/DATOS-FICTICIOS.md](docs/DATOS-FICTICIOS.md).

## Summary (English)

Portfolio prototype of an audit data lake for a **fictitious** federation of Argentine agricultural cooperatives; all organizations and data are invented. Cooperatives send files from different systems (a legacy ERP's CSV, hand-made Excel sheets, nested JSON). The lake keeps every file as received, normalizes it into a common format through one approved YAML contract per cooperative, and sends malformed rows to a quarantine with their reason. Eight documented audit tests run in SQL over the well-formed rows (duplicate grain waybills, settlements without receipts, moisture shrink, prices, member registry, CUIT check digit, invoice numbering, stock reconciliation). Every finding is traceable to the source file and row.

Against 24 planted audit errors, the tests reach 100 % recall with zero false positives. An AI mapping assistant (Gemini) proposes contracts for new cooperatives from headers and 20 sample rows. A person must approve each contract; measured against hand-written contracts, it picked the right source column for 92.3 % to 100 % of the columns.

Stack: Python, DuckDB, Parquet, Streamlit. Live demo: [coop-data-lake.streamlit.app](https://coop-data-lake.streamlit.app/) (it may be asleep; click the button to wake it).
