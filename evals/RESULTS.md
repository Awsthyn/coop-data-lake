# Resultados de las evaluaciones

<!-- seccion:mapeo -->
## Asistente de mapeo (IA)

- Fecha: 2026-12-08
- Modelo: gemini/gemini-3.5-flash-lite
- Muestra: encabezados y hasta 20 filas por tabla (datos ficticios).
- Referencia: los contratos escritos a mano de config/mappings/ (COOP-A, B y C).
- Se corre a mano con `uv run python -m evals.mapping_eval` (usa la API real; no corre en CI).

Medidas:

- **Columnas**: columnas comunes con el mismo origen que el contrato a mano (sobre todas las columnas comunes de las entidades que mapea; sin origen en los dos cuenta como acierto).
- **Transformaciones**: entre las columnas con el origen correcto, las que dan el mismo valor tipado que el contrato a mano para cada valor distinto en bronze.
- **Valores categóricos**: en las columnas que el contrato a mano traduce con `map_values`, los valores distintos en bronze que la propuesta lleva al mismo valor común.

| Cooperativa | Columnas | Transformaciones | Valores categóricos |
|---|---|---|---|
| COOP-A | 100,0 % (52/52) | 98,0 % (50/51) | 66,7 % (14/21) |
| COOP-B | 100,0 % (52/52) | 89,4 % (42/47) | no aplica |
| COOP-C | 92,3 % (48/52) | 100,0 % (46/46) | 100,0 % (13/13) |

### Diferencias en COOP-A

- ventas_insumos.producto_codigo: transformaciones con otro resultado
- ventas_insumos.producto_codigo: valor '1006' mal mapeado
- ventas_insumos.producto_codigo: valor '1005' mal mapeado
- ventas_insumos.producto_codigo: valor '1002' mal mapeado
- ventas_insumos.producto_codigo: valor '1004' mal mapeado
- ventas_insumos.producto_codigo: valor '1003' mal mapeado
- ventas_insumos.producto_codigo: valor '1007' mal mapeado
- ventas_insumos.producto_codigo: valor '1001' mal mapeado

### Diferencias en COOP-B

- asociados.cuit: transformaciones con otro resultado
- recepciones.fecha: transformaciones con otro resultado
- despachos.fecha: transformaciones con otro resultado
- ventas_insumos.cuit: transformaciones con otro resultado
- stock_declarado.fecha_cierre: transformaciones con otro resultado

### Diferencias en COOP-C

- ventas_insumos.producto_codigo: origen 'items._item.producto' (a mano: 'items.producto')
- ventas_insumos.cantidad: origen 'items._item.cantidad' (a mano: 'items.cantidad')
- ventas_insumos.precio_unitario: origen 'items._item.precio_unitario' (a mano: 'items.precio_unitario')
- ventas_insumos.importe: origen 'items._item.subtotal' (a mano: 'items.subtotal')
<!-- /seccion:mapeo -->

<!-- seccion:auditoria -->
## Pruebas de auditoría (sin IA)

- Fecha: 2026-12-08
- Datos: data/landing (semilla 42) de las cuatro cooperativas, ingestados con sus contratos aprobados, `lake build` y `lake audit`.
- Referencia: los errores de auditoría plantados en data/answer_key.csv.
- Corre en CI: `uv run python -m evals.audit_eval --check` (no usa IA). Para actualizar esta sección: `uv run python -m evals.audit_eval`.
- Un hallazgo detecta un error plantado si la fila plantada (archivo, hoja y fila de origen) está entre sus filas de origen.
- Umbral: recall 100 % y cero falsos positivos en cada prueba.

| Prueba | Plantados | Hallazgos | VP | FP | FN | Recall | Precisión | Estado |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| AUD-01 · CTG duplicado | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-02 · Liquidado sin respaldo | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-03 · Merma por humedad mal aplicada | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-04 · Precio fuera de rango | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-05 · Operación con asociado fuera del padrón o dado de baja | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-06 · CUIT inválido | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-07 · Numeración de facturas de insumos duplicada o con saltos | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| AUD-08 · Diferencia de stock | 3 | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % | OK |
| **Total** | **24** | **24** | **24** | **0** | **0** | 100,0 % | 100,0 % | |

Hallazgos que usan filas en cuarentena: 0 (tiene que ser 0).
<!-- /seccion:auditoria -->
