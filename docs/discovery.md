# Discovery: lago de datos de auditoría para cooperativas

> **Escenario ficticio.** La "Federación Demo de Cooperativas" y sus cooperativas no existen. Este documento describe un problema plausible para armar un prototipo de portfolio; **no surge de entrevistas con usuarios reales**. Todo número que no tenga fuente está marcado como *supuesto del escenario*.

## 1. Quién usa esto

| Usuario | Qué hace hoy | Qué necesita del lago |
|---|---|---|
| **Equipo de Auditoría a Cooperativas** de la federación (auditores/as y líder del equipo) | Pide información a cada cooperativa, la consolida a mano, arma muestras y viaja a hacer la revisión en el lugar | Tener los datos de todas las cooperativas en un formato común, con calidad conocida, y llegar a cada visita con los hallazgos ya identificados y con evidencia |
| **Cooperativas asociadas** (administración, contaduría, gerencia; quien exporta los datos de su sistema) | Exporta lo que su sistema le permite, en el formato que tiene, y responde pedidos de aclaración por mail o teléfono | Un pedido de información claro, saber qué registros vinieron mal y por qué, y recibir hallazgos concretos con la fila exacta a revisar |
| **Conducción de la federación** (lector secundario) | Recibe informes de auditoría por cooperativa | Un resumen comparable entre cooperativas: calidad del dato y hallazgos por severidad |

## 2. El problema, en sus palabras

> "Cada cooperativa manda lo que puede, en el formato que tiene, y armamos todo a mano antes de cada visita."
>
> *(Frase del escenario, no de una entrevista.)*

Desarmado:

- **Formatos distintos.** Una cooperativa exporta CSV de un ERP viejo (separador `;`, coma decimal, Latin-1, encabezados abreviados); otra manda planillas de Excel armadas a mano (títulos, filas en blanco, celdas combinadas, filas de totales, granos y CUIT escritos de mil formas); otra manda JSON anidado de un ERP moderno con códigos y catálogos aparte. Cada cooperativa nueva trae un formato nuevo.
- **Trabajo manual que no se reutiliza.** La consolidación se rehace en cada visita. Si la cooperativa reenvía un archivo corregido, hay que rehacer el armado.
- **No se distingue "el dato vino mal" de "el dato muestra un problema".** Un CUIT con letras y un CUIT bien escrito pero inexistente terminan mezclados en la misma lista de "cosas raras".
- **Sin trazabilidad.** Cuando un número del informe se discute, cuesta volver al archivo y la fila que lo originó.
- **Pruebas de auditoría implícitas.** Lo que se revisa depende de la experiencia de cada auditor/a; no está escrito qué riesgo cubre cada control, con qué tolerancia ni qué falsos positivos puede dar.

## 3. Cómo se resuelve hoy (en el escenario)

1. Auditoría manda un mail pidiendo "acopio, liquidaciones, ventas de insumos y stock" del período.
2. Cada cooperativa responde con lo que exporta su sistema, a veces en varias tandas y con correcciones.
3. Un/a auditor/a abre los archivos, los copia a una planilla maestra, normaliza a mano (granos, CUIT, fechas, unidades) y arma tablas dinámicas y `BUSCARV` para cruzar recepciones con liquidaciones y stock.
4. Con esa planilla se arma una muestra para revisar en la visita.
5. Los hallazgos se escriben en un informe en Word; la evidencia queda en la planilla de quien la armó.

**Lo que se pierde:** el archivo original tal como llegó, la versión que se usó, el criterio con que se normalizó, y la posibilidad de rehacer el análisis cuando cambia un dato.

## 4. Qué proponemos (en una línea)

Un lago de datos en capas (`landing → bronze → silver → gold`) que guarda lo que manda cada cooperativa tal cual llegó, lo traduce a un formato común con un contrato de ingesta por cooperativa, separa los registros mal formados en una cuarentena con motivo, y corre un catálogo de pruebas de auditoría documentadas que generan hallazgos con evidencia hasta la fila de origen. Ver [DECISIONS.md](DECISIONS.md) y [PRUEBAS-DE-AUDITORIA.md](PRUEBAS-DE-AUDITORIA.md).

## 5. Criterios de éxito medibles

| # | Criterio | Cómo se mide | Meta |
|---|---|---|---|
| 1 | **Incorporación de una cooperativa nueva** | Tiempo registrado para incorporar COOP-D (formato nuevo) con el asistente de mapeo: desde recibir los archivos hasta tener su contrato aprobado y sus datos en silver | Menos de **1 día de trabajo** (*supuesto del escenario*) |
| 2 | **Una cooperativa nueva no requiere código nuevo** | Diff del alta de COOP-D | Solo archivos YAML de contrato (y datos de landing), cero cambios en `src/` |
| 3 | **Detección de errores plantados** | Evaluación contra el *answer key* del generador de datos ficticios | **100 %** de los errores plantados detectados (recall) en cada prueba |
| 4 | **Sin falsas alarmas en un lote limpio** | Correr las 8 pruebas sobre un lote generado sin errores plantados | **0** hallazgos |
| 5 | **Trazabilidad completa** | Para cada hallazgo, verificar que lleva `_batch_id`, `_source_file` y `_source_row` de todas las filas que lo explican | **100 %** de los hallazgos rastreables hasta archivo y fila de origen |
| 6 | **Separación calidad / hallazgo** | Ningún hallazgo se genera a partir de una fila en cuarentena | **0** hallazgos sobre filas en cuarentena (test automático) |
| 7 | **Idempotencia** | Procesar dos veces el mismo lote, o recibir un archivo idéntico reenviado | Cero filas duplicadas; los ids de hallazgos no cambian entre corridas |
| 8 | **Correcciones sin perder historia** | La cooperativa reenvía una versión corregida de un archivo | Se guardan ambas versiones en landing/bronze; silver y gold usan la última |
| 9 | **Reproceso sin volver a pedir datos** | Borrar bronze, silver y gold y correr `lake build` | Se regeneran idénticos a partir de landing |
| 10 | **Asistente de mapeo medido, no maquillado** | Porcentaje de columnas bien mapeadas por la IA contra mapeos hechos a mano | Se reporta el valor obtenido, sea el que sea; ningún contrato se aplica sin aprobación humana |

Volúmenes de prueba: ~150 asociados y ~1.500 recepciones por cooperativa y por mes, dos lotes mensuales por cooperativa (*supuestos del escenario*; alcanzan para que las pruebas tengan sentido sin que el repo pese).

## 6. Restricciones

- **Solo datos ficticios.** Federación, cooperativas, asociados, CUIT y operaciones son inventados. Los nombres de las cooperativas llevan "Demo" y no usan nombres, marcas ni datos de organizaciones reales.
- **IA en un rol acotado.** El asistente de mapeo usa el tier gratuito de Gemini, en el que el proveedor puede usar los prompts para entrenar. Por eso solo ve encabezados y una muestra de filas ficticias, y solo propone contratos: no toca datos ni aplica nada sin aprobación humana. Con datos reales de asociados esto requeriría un proveedor bajo contrato que no entrene con los datos, o prescindir de la IA.
- **Valores de dominio con fuente.** La tabla de mermas por humedad se carga desde `config/` con norma, fuente y página. Los precios de referencia son **ilustrativos** y se marcan como tales. Los nombres de formularios y documentos (CPE, CTG, liquidación primaria de granos) se verifican contra la fuente oficial antes de usarse en un documento.
- **Stack de la demo, no recomendación.** No se conoce qué ERP usan las cooperativas ni qué motor usa el equipo. DuckDB + Parquet es la herramienta de la demo; lo que se traslada es el SQL y las ideas (capas, contratos, linaje, cuarentena).
- **Costo cero.** Todo corre local o en servicios gratuitos (GitHub, Streamlit Community Cloud, Gemini free tier).
- **Tiempo.** Unas 2 semanas a 8-10 h por semana (*supuesto del escenario*).

## 7. Fuera del alcance

- Integración automática con los ERP de las cooperativas (APIs, conexiones directas). La entrada es siempre un archivo que la cooperativa manda.
- Consultas en línea a organismos (padrón de ARCA, INAES). La validación de CUIT es solo del dígito verificador.
- Contabilidad completa, balances, cuentas corrientes de asociados e informes regulatorios.
- Gestión de usuarios, permisos y autenticación del tablero.
- Ingesta en tiempo real; el lago trabaja por lotes.
- Corrección automática de datos: el lago marca y explica, la cooperativa corrige y reenvía.
- Conclusiones de auditoría: un hallazgo es un **indicio** que el/la auditor/a revisa, no una conclusión.
- Validación con usuarios reales: si alguien del rubro revisa el catálogo de pruebas, se registra; si no, no se menciona.
