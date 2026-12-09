# Catálogo de pruebas de auditoría

> **Escenario ficticio.** Las pruebas corren sobre datos de cooperativas inventadas. Los valores iniciales de tolerancias y severidades son *supuestos del escenario* salvo que se indique una fuente; todos viven en `config/audit.yaml`, nunca en el código ni en el SQL.

## Antes de empezar: calidad del dato ≠ hallazgo de auditoría

El lago separa dos cosas que en una planilla consolidada a mano suelen mezclarse:

| | **Problema de calidad del dato** | **Hallazgo de auditoría** |
|---|---|---|
| Qué es | El registro está **mal formado**: no se puede interpretar o no cumple el formato común | El registro está **bien formado** y, cruzado con otros, muestra un **posible problema de proceso** |
| Ejemplos | Fecha `31/02/2026`, kilos con letras, CUIT con 9 dígitos, grano que no está en el catálogo, campo obligatorio vacío | El mismo CTG registrado dos veces, más kilos liquidados que recibidos, merma mal calculada |
| Dónde se detecta | Al pasar de bronze a silver (contrato de ingesta + validaciones) | En gold, sobre silver |
| Qué pasa con el registro | Va a **cuarentena** con su motivo y no entra a silver | Entra a silver y genera un **hallazgo** con evidencia |
| A quién se le devuelve | A la cooperativa, en el **reporte de calidad**: "reenviá estas filas corregidas" | Al equipo de Auditoría y luego a la cooperativa, en el **informe de auditoría**: "explicá o documentá esto" |

Reglas que valen para todas las pruebas:

1. **Ninguna prueba corre sobre filas en cuarentena.** Si un registro no pasó la calidad, no puede generar un hallazgo.
2. **Cada hallazgo lleva el linaje de todas las filas que lo explican** (`_batch_id`, `_source_file`, `_source_row`), no solo de una.
3. **Si una cooperativa reenvió una versión corregida de un archivo**, las pruebas usan la última versión. Un reenvío idéntico no genera duplicados.
4. **Un hallazgo es un indicio, no una conclusión.** Cada prueba lista sus falsos positivos posibles para que el/la auditor/a sepa qué descartar antes de pedir explicaciones.
5. **Tolerancias y severidades se leen de `config/audit.yaml`.** Si una prueba no detecta un error plantado, se corrige la lógica, no la tolerancia.
6. **Medición:** cada prueba se evalúa contra el *answer key* del generador de datos ficticios. Meta: 100 % de los errores plantados detectados y cero hallazgos en un lote limpio.

Severidad:

- **Alta:** puede implicar pago indebido, kilos o dinero que no tienen respaldo, o un documento de traslado usado dos veces. Se revisa antes de la visita.
- **Media:** error de cálculo o de registro con impacto económico acotado, o control interno débil. Se revisa en la visita.
- **Baja:** inconsistencia que conviene corregir pero no tiene impacto económico directo.

Resumen:

| Código | Prueba | Severidad inicial | Parámetro en `config/audit.yaml` |
|---|---|---|---|
| AUD-01 | CTG duplicado | Alta | — (sin tolerancia) |
| AUD-02 | Liquidado sin respaldo | Alta | `AUD-02.tolerancia_kg` |
| AUD-03 | Merma por humedad mal aplicada | Media | `AUD-03.tolerancia_pp`, `AUD-03.tolerancia_kg` |
| AUD-04 | Precio fuera de rango | Media | `AUD-04.banda_pct` + `config/reference/rangos_precios.yaml` |
| AUD-05 | Asociado fuera del padrón o dado de baja | Alta | — (sin tolerancia) |
| AUD-06 | CUIT inválido | Media | — (sin tolerancia) |
| AUD-07 | Numeración de facturas de insumos duplicada o con saltos | Media | `AUD-07.salto_minimo` |
| AUD-08 | Diferencia de stock | Alta | `AUD-08.tolerancia_pct`, `AUD-08.tolerancia_kg` |

---

## AUD-01 · CTG duplicado

- **Riesgo que cubre:** que la misma carta de porte (identificada por su CTG) se registre como más de una recepción, inflando los kilos recibidos de un asociado. Puede ser un error de carga o una forma de respaldar una liquidación con grano que no entró.
- **Lógica:** dentro de cada cooperativa, se agrupan las recepciones por CTG. Si un mismo CTG aparece en más de una recepción, es un hallazgo. El hallazgo agrupa todas las recepciones con ese CTG.
- **Datos que usa:** `recepciones` (CTG, fecha, asociado, grano, planta, kilos netos).
- **Umbral o tolerancia:** ninguno: un CTG repetido ya es hallazgo.
- **Severidad:** alta.
- **Falsos positivos posibles:**
  - Una recepción anulada y vuelta a cargar, donde el sistema conserva el registro anulado sin marcarlo como tal en la exportación.
  - El mismo archivo enviado dos veces con nombres distintos (el lago detecta reenvíos idénticos por hash, pero no si el contenido cambió en otra columna).
  - Un error de tipeo que hace coincidir el CTG de dos viajes distintos.
- **Qué se le pide a la cooperativa:** las cartas de porte de esos CTG y los tickets de balanza de cada recepción registrada; si una está anulada, el comprobante de la anulación y la explicación de por qué sigue en el sistema.

## AUD-02 · Liquidado sin respaldo

- **Riesgo que cubre:** que se liquide (y se pague) a un asociado por más kilos de los que entregó. Es el riesgo económico más directo de una cooperativa de acopio.
- **Lógica:** para cada asociado, grano y campaña se suman los kilos netos recibidos (después de mermas) y los kilos liquidados. Si los kilos liquidados superan a los recibidos por más de la tolerancia, es un hallazgo. El hallazgo lleva todas las liquidaciones y recepciones de esa combinación.
- **Datos que usa:** `recepciones` (asociado, grano, campaña, kilos netos), `liquidaciones` (asociado, grano, campaña, kilos liquidados, importe).
- **Umbral o tolerancia:** `AUD-02.tolerancia_kg` (valor inicial: 0 kg, *supuesto del escenario*).
- **Severidad:** alta.
- **Falsos positivos posibles:**
  - El asociado liquida grano recibido en la campaña anterior, que quedó depositado y no está en el período enviado.
  - Grano recibido a nombre de otro titular (un condominio, un familiar, una sociedad) y liquidado a este asociado.
  - Transferencias de grano entre asociados registradas fuera de las recepciones.
  - Recepciones que existen pero quedaron en cuarentena por un problema de calidad: el lago lo informa junto al hallazgo para que se corrija primero el dato.
- **Qué se le pide a la cooperativa:** el detalle de recepciones que respaldan esas liquidaciones (con CTG), el stock depositado del asociado al inicio de la campaña y, si corresponde, los comprobantes de transferencia entre titulares.

## AUD-03 · Merma por humedad mal aplicada

- **Riesgo que cubre:** que se le descuenten al asociado más o menos kilos de los que corresponden por humedad. Si se descuenta de más, se perjudica al asociado; si se descuenta de menos, la cooperativa absorbe una pérdida y el stock teórico queda inflado.
- **Lógica:** para cada recepción con humedad por encima de la tolerancia de recibo del grano, se busca en la tabla de la norma el porcentaje de merma que corresponde a la humedad medida (más la merma por manipuleo que fija la norma), se calculan los kilos de merma que corresponden y se comparan con la merma registrada. Si la diferencia supera la tolerancia, es un hallazgo. Si la humedad está dentro de la tolerancia de recibo, la merma por humedad que corresponde es cero.
- **Datos que usa:** `recepciones` (grano, kilos brutos, tara, humedad, merma registrada), tabla de mermas en `config/reference/mermas_humedad.yaml` (norma de calidad de cada grano, con fuente y página).
- **Umbral o tolerancia:** `AUD-03.tolerancia_pp` en puntos porcentuales de merma y `AUD-03.tolerancia_kg` en kilos; se marca si se superan ambas, para no marcar redondeos en recepciones chicas ni diferencias mínimas en recepciones grandes (valores iniciales: *supuesto del escenario*).
- **Severidad:** media.
- **Falsos positivos posibles:**
  - La cooperativa registra en la misma columna la merma por humedad y otras mermas (zarandeo, materias extrañas, volátil).
  - Humedad registrada con distinto redondeo que la del análisis.
  - Humedad fuera del rango de la tabla, donde la norma deja el descuento a convenir entre las partes.
  - Un acuerdo con el asociado que aplica una merma de manipuleo distinta de la de la norma.
- **Qué se le pide a la cooperativa:** el análisis de calidad de esas recepciones, el criterio que usó para calcular la merma (tabla o sistema) y, si aplicó un acuerdo distinto de la norma, el documento que lo respalda.

## AUD-04 · Precio fuera de rango

- **Riesgo que cubre:** liquidaciones con un precio que no se explica por el mercado del día: error de carga (precio en miles, por quintal en vez de por tonelada), precio de favor a un asociado o precio en otra moneda cargado como pesos.
- **Lógica:** para cada liquidación se toma el precio de referencia del grano para la semana de la operación y se arma una banda alrededor (referencia ± porcentaje). Si el precio liquidado queda fuera de la banda, es un hallazgo con la diferencia en pesos sobre los kilos liquidados.
- **Datos que usa:** `liquidaciones` (fecha, grano, kilos, precio, moneda), precios de referencia en `config/reference/rangos_precios.yaml` (promedio semanal de la pizarra de Rosario, redondeado a 1.000 $/t).
- **Umbral o tolerancia:** `AUD-04.banda_pct` (valor inicial: 10 %, *supuesto del escenario*). **Los precios de referencia de la demo son ilustrativos** y se marcan como tales en el archivo de config; en un uso real se reemplazan por la fuente que el equipo considere válida (por ejemplo, la pizarra de una cámara arbitral).
- **Severidad:** media.
- **Falsos positivos posibles:**
  - Precio fijado en una fecha anterior a la liquidación (contratos a fijar o a precio pactado de antemano).
  - Bonificaciones o rebajas por calidad, o descuentos de flete y gastos incluidos en el precio informado.
  - Operaciones en dólares convertidas con un tipo de cambio distinto del que usa la referencia.
  - Semanas con mucha volatilidad: un promedio semanal puede quedar lejos del precio de un día puntual. Si pasa seguido, conviene pasar a referencia diaria.
  - Liquidaciones en el interior: el precio pagado suele estar por debajo de la pizarra de Rosario por flete y gastos; la banda tiene que contemplarlo.
- **Qué se le pide a la cooperativa:** el contrato o la fijación de precio de esas operaciones, el detalle de bonificaciones, rebajas y gastos, y la moneda y el tipo de cambio aplicados.

## AUD-05 · Operaciones con asociados fuera del padrón o dados de baja

- **Riesgo que cubre:** operaciones registradas a nombre de personas que no son asociadas, o que ya no lo eran a la fecha de la operación: pueden ser errores de registro, operaciones con terceros no declaradas como tales o un padrón desactualizado.
- **Lógica:** cada recepción, liquidación y venta de insumos se cruza con el padrón de asociados. Es un hallazgo si el asociado no existe en el padrón, si la fecha de la operación es anterior a su alta o si es posterior a su baja.
- **Datos que usa:** `asociados` (id, CUIT, fecha de alta, fecha de baja), `recepciones`, `liquidaciones`, `ventas_insumos`.
- **Umbral o tolerancia:** ninguno: la condición se cumple o no.
- **Severidad:** alta.
- **Falsos positivos posibles:**
  - Padrón desactualizado: un alta tramitada pero no cargada todavía.
  - Operaciones con terceros no asociados que la cooperativa registra en el mismo sistema (el marco legal las admite en ciertas condiciones; *a verificar con la Ley 20.337 antes de citarlo en un informe*).
  - Una baja cargada con fecha errónea.
  - Un asociado identificado con un código distinto en cada sistema de la cooperativa.
- **Qué se le pide a la cooperativa:** el padrón actualizado con fechas de alta y baja, el acta o la resolución de alta o baja de esos asociados y, si son terceros no asociados, cómo los identifica y registra.

## AUD-06 · CUIT inválido

- **Riesgo que cubre:** asociados o clientes registrados con un CUIT que no puede existir. Impide emitir comprobantes válidos a ese contribuyente y puede ocultar una identidad mal cargada o inventada.
- **Lógica:** a cada CUIT con formato correcto (11 dígitos, después de quitar guiones y espacios en la normalización) se le recalcula el dígito verificador con el algoritmo de módulo 11 que publica ARCA (*a verificar contra la fuente oficial antes de implementarlo*). Si el dígito calculado no coincide con el último dígito, es un hallazgo.
  - **Frontera con calidad del dato:** un CUIT con letras o con una cantidad de dígitos distinta de 11 es un problema de **calidad** y va a cuarentena. Un CUIT de 11 dígitos con el verificador incorrecto está bien formado pero no es válido: es un **hallazgo**.
- **Datos que usa:** `asociados` (CUIT) y `ventas_insumos` (CUIT del asociado o cliente). El formato común no trae CUIT en `liquidaciones` (ADR-010).
- **Umbral o tolerancia:** ninguno.
- **Severidad:** media.
- **Falsos positivos posibles:**
  - Casi ninguno sobre el cálculo en sí. Lo más probable es un error de tipeo en el padrón y no en los comprobantes emitidos, lo que baja el impacto.
  - Un CUIT de prueba o genérico usado por el sistema de la cooperativa para "consumidor final" u operaciones internas.
- **Qué se le pide a la cooperativa:** la constancia de inscripción del asociado o cliente y la corrección del CUIT en su sistema y en los comprobantes afectados.

## AUD-07 · Numeración de facturas de insumos duplicada o con saltos

- **Riesgo que cubre:** ventas de insumos que no se registraron (un salto en la numeración puede ser una factura emitida y no informada) o comprobantes registrados dos veces.
- **Lógica:** las ventas de insumos se agrupan por tipo de comprobante y punto de venta, y se ordenan por número. Es un hallazgo si un mismo número aparece más de una vez o si entre dos números consecutivos registrados falta uno o más números.
- **Datos que usa:** `ventas_insumos` (tipo de comprobante, punto de venta, número, fecha, importe).
- **Umbral o tolerancia:** `AUD-07.salto_minimo`: cantidad mínima de números faltantes para marcar un salto (valor inicial: 1, *supuesto del escenario*, es decir, cualquier salto). No se marca el hueco entre el período enviado y el anterior: la secuencia empieza en el primer número del lote.
- **Severidad:** media.
- **Falsos positivos posibles:**
  - Comprobantes anulados que el sistema no exporta.
  - Un mismo punto de venta usado por otro sistema (por ejemplo, otra sucursal o un sistema de facturación aparte).
  - Notas de crédito o débito numeradas en la misma secuencia y exportadas en otro archivo.
  - El mismo comprobante exportado en dos lotes con alguna columna distinta.
- **Qué se le pide a la cooperativa:** el listado completo de comprobantes emitidos por ese punto de venta en el período, incluidos los anulados, y la explicación de cada número faltante o repetido.

## AUD-08 · Diferencia de stock

- **Riesgo que cubre:** que el stock declarado por la cooperativa no se explique con sus propios movimientos: grano faltante, recepciones o despachos no registrados, o stock de terceros mezclado con el propio.
- **Lógica:** para cada planta y grano se calcula el stock teórico al cierre: stock inicial + recepciones netas − despachos. El stock inicial de un período es el stock declarado al cierre del anterior. Se compara con el stock declarado al cierre. Si la diferencia supera la tolerancia, es un hallazgo con la diferencia en kilos y en porcentaje.
- **Datos que usa:** `stock_declarado` (planta, grano, fecha de cierre, kilos), `recepciones` (planta, grano, kilos netos), `despachos` (planta, grano, kilos).
- **Umbral o tolerancia:** `AUD-08.tolerancia_pct` sobre el stock teórico y `AUD-08.tolerancia_kg` absoluta; se marca si se superan ambas (valores iniciales: *supuesto del escenario*).
- **Severidad:** alta.
- **Falsos positivos posibles:**
  - Mermas de almacenamiento (volátil, secado posterior, manipuleo) todavía no registradas al cierre.
  - Camiones en tránsito al cierre: despachados pero no descargados, o recibidos en balanza pero no registrados.
  - Transferencias de grano entre plantas de la misma cooperativa que no están en el lote.
  - Stock de terceros en depósito incluido en el declarado pero no en los movimientos.
- **Qué se le pide a la cooperativa:** el detalle de mermas de almacenamiento del período, los movimientos en tránsito al cierre, las transferencias entre plantas y, si corresponde, el acta de medición o recuento físico del stock.

---

## Cómo se mantiene este catálogo

- Una prueba nueva entra con este mismo formato, un archivo `sql/audit/AUD-XX.sql`, sus parámetros en `config/audit.yaml`, un error plantado en el generador y su caso en el *answer key*.
- Si una cooperativa o un/a auditor/a revisa el catálogo, se registra quién, cuándo y qué se cambió. Si nadie lo revisó, no se dice que fue validado.
