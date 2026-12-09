# Checklist para la visita a la cooperativa

> Escenario ficticio. Este checklist parte de los hallazgos del lago: lo que se revisa en el lugar depende de qué pruebas dieron hallazgos para esa cooperativa. La lógica de cada prueba, sus falsos positivos y qué se le pide a la cooperativa están en el [catálogo de pruebas](../PRUEBAS-DE-AUDITORIA.md).

Un hallazgo es un **indicio**, no una conclusión. La visita sirve para escuchar la explicación de la cooperativa y ver el respaldo, no para confirmar lo que ya pensábamos.

## Antes de viajar

- [ ] Generar el informe de auditoría de la cooperativa: `uv run lake audit-report COOP-X` (queda en `reports/auditoria_COOP-X_<período>.md`, con la evidencia de cada hallazgo hasta el archivo y la fila).
- [ ] Bajar la lista de hallazgos abiertos desde la página **Hallazgos** del tablero (botón de descarga a Excel).
- [ ] Revisar los falsos positivos posibles de cada prueba en el catálogo y descartar los que ya se puedan explicar con los datos.
- [ ] Mandar a la cooperativa, con anticipación, la lista de lo que se va a pedir en la visita (la columna "Qué se le pide" de cada hallazgo), así lo tienen preparado.
- [ ] Confirmar que no queden filas en cuarentena sin corregir que expliquen un hallazgo: por ejemplo, una recepción que no pasó la calidad puede hacer que parezca liquidado sin respaldo (AUD-02).
- [ ] Llevar la conciliación de stock por planta y grano de la página **Stock**.

## En la visita, según los hallazgos

### AUD-01 · CTG duplicado

- [ ] Pedir las cartas de porte de esos CTG y los tickets de balanza de cada recepción registrada.
- [ ] Ver en el sistema de la cooperativa cómo se anula una recepción y si la anulación sale en la exportación.
- [ ] Si una de las recepciones está anulada, ver el comprobante de la anulación.

### AUD-02 · Liquidado sin respaldo

- [ ] Revisar el detalle de recepciones que respaldan esas liquidaciones, con su CTG.
- [ ] Pedir el stock depositado del asociado al inicio de la campaña (grano recibido en campañas anteriores).
- [ ] Preguntar por transferencias de grano entre titulares (condominios, familiares, sociedades) y ver sus comprobantes.
- [ ] Ver quién autoriza una liquidación y qué controla antes de pagarla.

### AUD-03 · Merma por humedad mal aplicada

- [ ] Ver los análisis de calidad de esas recepciones (humedad medida y cómo se redondea).
- [ ] En la balanza o el laboratorio, preguntar qué tabla o qué sistema se usa para calcular la merma, y compararlo con la tabla de la norma.
- [ ] Preguntar si la columna de merma incluye otras mermas (zarandeo, materias extrañas, volátil).
- [ ] Si se aplica un acuerdo con el asociado distinto de la norma, ver el documento que lo respalda.

### AUD-04 · Precio fuera de rango

- [ ] Pedir el contrato o la fijación de precio de esas operaciones (precio fijado antes, contratos a fijar).
- [ ] Revisar el detalle de bonificaciones, rebajas por calidad, flete y gastos incluidos en el precio.
- [ ] Confirmar la moneda y el tipo de cambio aplicados.
- [ ] Recordar que los precios de referencia de la demo son ilustrativos: en un uso real, acordar con el equipo qué referencia usar.

### AUD-05 · Operación con asociado fuera del padrón o dado de baja

- [ ] Pedir el padrón actualizado con fechas de alta y baja.
- [ ] Ver el acta o la resolución de alta o baja de esos asociados.
- [ ] Si son terceros no asociados, preguntar cómo los identifica y registra la cooperativa.
- [ ] Ver si el mismo asociado tiene códigos distintos en distintos sistemas.

### AUD-06 · CUIT inválido

- [ ] Pedir la constancia de inscripción del asociado o cliente.
- [ ] Ver si el error está solo en el padrón o también en los comprobantes emitidos.
- [ ] Preguntar si el sistema usa un CUIT genérico para "consumidor final" u operaciones internas.

### AUD-07 · Numeración de facturas de insumos duplicada o con saltos

- [ ] Pedir el listado completo de comprobantes emitidos por ese punto de venta en el período, incluidos los anulados.
- [ ] Preguntar si otro sistema o sucursal usa el mismo punto de venta.
- [ ] Ver si las notas de crédito o débito comparten la numeración.

### AUD-08 · Diferencia de stock

- [ ] Recorrer las plantas y los silos de la planta y el grano con diferencia; si se puede, presenciar o pedir el acta de una medición o un recuento físico.
- [ ] Pedir las constancias de despacho y los camiones en tránsito al cierre (despachados y no descargados, o pesados y no registrados).
- [ ] Revisar el registro de mermas de almacenamiento del período (volátil, secado posterior, manipuleo).
- [ ] Preguntar por transferencias entre plantas y por grano de terceros en depósito.

## Al volver

- [ ] Anotar, para cada hallazgo, la explicación de la cooperativa y el respaldo que mostró.
- [ ] Separar los hallazgos explicados (falso positivo o respaldo suficiente) de los que siguen abiertos.
- [ ] Si un falso positivo se repite, proponer el ajuste de la prueba o de su tolerancia en `config/audit.yaml`, con el motivo.
- [ ] En `config/onboarding.yaml`, pasar la cooperativa a estado `auditada` con la fecha de la visita.

En el prototipo, todos los hallazgos quedan en estado `abierto`: registrar la respuesta de la cooperativa y el cambio de estado es parte de lo que falta para producción ([ARQUITECTURA.md](../ARQUITECTURA.md#cómo-se-llevaría-a-producción)).
