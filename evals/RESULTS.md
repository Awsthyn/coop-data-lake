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
| COOP-B | 100,0 % (52/52) | 87,2 % (41/47) | no aplica |
| COOP-C | 92,3 % (48/52) | 100,0 % (46/46) | 100,0 % (13/13) |
| COOP-A | propuesta rechazada | - | - |

COOP-A: ProposalRejectedError: la propuesta no es un contrato válido: entidades.recepciones.columnas.kg_brutos.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.recepciones.columnas.kg_tara.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.recepciones.columnas.merma_kg.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.recepciones.columnas.kg_netos.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.liquidaciones.columnas.kg.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.despachos.columnas.kg_netos.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.ventas_insumos.columnas.cantidad.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators; entidades.stock_declarado.columnas.kg.transformaciones.0.parse_number: Value error, `miles` and `decimal` must be different separators

## Diferencias en COOP-B

- asociados.cuit: transformaciones con otro resultado
- asociados.fecha_baja: transformaciones con otro resultado
- recepciones.fecha: transformaciones con otro resultado
- despachos.fecha: transformaciones con otro resultado
- ventas_insumos.cuit: transformaciones con otro resultado
- stock_declarado.fecha_cierre: transformaciones con otro resultado

## Diferencias en COOP-C

- ventas_insumos.producto_codigo: origen 'items._item.producto' (a mano: 'items.producto')
- ventas_insumos.cantidad: origen 'items._item.cantidad' (a mano: 'items.cantidad')
- ventas_insumos.precio_unitario: origen 'items._item.precio_unitario' (a mano: 'items.precio_unitario')
- ventas_insumos.importe: origen 'items._item.subtotal' (a mano: 'items.subtotal')
