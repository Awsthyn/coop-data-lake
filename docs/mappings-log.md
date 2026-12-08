# Registro de contratos aprobados con el asistente de mapeo

Cada aprobación de `lake map-approve` agrega una entrada: quién aprobó, cuándo, qué versión
y qué campos se cambiaron a mano respecto de la propuesta de la IA.

## COOP-D · versión 1 · 2026-12-08

- Aprobado por: Agustín Wagner
- Propuesta: gemini/gemini-3.5-flash-lite, generada el 2026-12-08 con 20 filas de muestra por tabla
- Dry-run al aprobar: 5362 filas pasarían, 5 irían a cuarentena
- Campos cambiados a mano respecto de la propuesta de la IA: 2
  - `entidades.ventas_insumos.columnas.tipo_comprobante.transformaciones[1].op`: quitado (era "extract")
  - `entidades.ventas_insumos.columnas.tipo_comprobante.transformaciones[1].patron`: quitado (era "Factura (?P<valor>[A-B])")
