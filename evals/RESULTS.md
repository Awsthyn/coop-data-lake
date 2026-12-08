# Evaluación del asistente de mapeo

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

## Diferencias en COOP-A

- ventas_insumos.producto_codigo: transformaciones con otro resultado
- ventas_insumos.producto_codigo: valor '1006' mal mapeado
- ventas_insumos.producto_codigo: valor '1005' mal mapeado
- ventas_insumos.producto_codigo: valor '1002' mal mapeado
- ventas_insumos.producto_codigo: valor '1004' mal mapeado
- ventas_insumos.producto_codigo: valor '1003' mal mapeado
- ventas_insumos.producto_codigo: valor '1007' mal mapeado
- ventas_insumos.producto_codigo: valor '1001' mal mapeado

## Diferencias en COOP-B

- asociados.cuit: transformaciones con otro resultado
- recepciones.fecha: transformaciones con otro resultado
- despachos.fecha: transformaciones con otro resultado
- ventas_insumos.cuit: transformaciones con otro resultado
- stock_declarado.fecha_cierre: transformaciones con otro resultado

## Diferencias en COOP-C

- ventas_insumos.producto_codigo: origen 'items._item.producto' (a mano: 'items.producto')
- ventas_insumos.cantidad: origen 'items._item.cantidad' (a mano: 'items.cantidad')
- ventas_insumos.precio_unitario: origen 'items._item.precio_unitario' (a mano: 'items.precio_unitario')
- ventas_insumos.importe: origen 'items._item.subtotal' (a mano: 'items.subtotal')
