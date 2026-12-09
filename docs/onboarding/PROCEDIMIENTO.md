# Procedimiento para incorporar una cooperativa al lago

> Escenario ficticio: la Federación Demo de Cooperativas y sus cooperativas no existen. **Todos los tiempos de este documento son estimaciones** (supuestos del escenario): no se midieron con cooperativas reales. Tampoco se registró cuánto llevó incorporar COOP-D en la demo.

La idea es pedirle a la cooperativa lo menos posible: que mande lo que su sistema ya exporta, en el formato que tenga. El que se adapta es el lago, con un contrato de ingesta (la "receta" que traduce sus archivos al formato común), no la cooperativa.

El avance de cada cooperativa se anota en [config/onboarding.yaml](../../config/onboarding.yaml) y se ve en la página **Resumen** del tablero. Cada paso indica en qué estado queda la cooperativa en esa tabla.

## Quién participa

- **Auditor/a a cargo:** el contacto con la cooperativa durante todo el proceso.
- **Responsable de datos del equipo:** revisa y aprueba el contrato de ingesta y corre el lago. Puede ser la misma persona que el/la auditor/a.
- **Administración de la cooperativa:** quien exporta los datos de su sistema o arma la planilla.

## Los pasos

| # | Paso | Responsable | Qué se entrega | Cuánto tarda (estimación) | Estado al terminar |
|---|---|---|---|---|---|
| 1 | Primer contacto | Auditor/a a cargo | Una llamada o un mail para presentarse, contar para qué son los datos y conseguir el nombre de quien los exporta | 1 a 3 días hábiles, según cuánto tarde en responder la cooperativa | `contactada` |
| 2 | Pedido de información | Auditor/a a cargo | El [pedido de información](PEDIDO-DE-INFORMACION.md) con el período y la fecha de entrega | 1 hora para prepararlo; la cooperativa tiene hasta 10 días después del cierre del mes | `pedido_enviado` |
| 3 | Recepción del primer lote | Responsable de datos | Los archivos guardados tal cual llegaron y registrados como lotes; acuse de recibo a la cooperativa | 1 hora | `datos_recibidos` |
| 4 | Propuesta y aprobación del contrato de ingesta | Responsable de datos | El contrato aprobado, con quién lo aprobó y qué se cambió a mano respecto de la propuesta | Medio día a 1 día de trabajo | `contrato_aprobado` |
| 5 | Primer reporte de calidad a la cooperativa | Auditor/a a cargo | El reporte de calidad (qué llegó bien, qué filas hay que corregir y en qué fila del archivo están) y la planilla con esas filas | 1 hora para revisarlo y mandarlo | `en_lago` |
| 6 | Ajustes | Administración de la cooperativa, con el/la auditor/a | Los archivos corregidos; si hace falta, el contrato ajustado en una versión nueva | 1 a 2 semanas, según la cooperativa | `en_lago` |
| 7 | Alta definitiva | Auditor/a a cargo | Confirmación a la cooperativa: formato, fecha de envío mensual y contacto acordados | 1 hora | `en_lago` |

Después del alta, la cooperativa manda sus datos todos los meses y el lago corre las pruebas de auditoría con cada envío. Cuando se hace la primera visita con los hallazgos ([CHECKLIST-VISITA.md](CHECKLIST-VISITA.md)), queda en estado `auditada`.

## Qué pasa en cada paso

### 1. Primer contacto

Antes de pedir datos, conviene entender cómo trabaja la cooperativa: qué sistema usa, quién exporta, si alguna vez mandó datos a la federación y en qué formato. Con eso se ajusta el pedido del paso 2. Si la cooperativa no puede exportar nada más que PDF, es mejor saberlo ahora.

### 2. Pedido de información

Se manda el [modelo de pedido](PEDIDO-DE-INFORMACION.md) completando el período, la fecha de entrega y el contacto. El plazo de 10 días después del cierre es el que usa el lago para medir la **oportunidad** en el puntaje de calidad ([config/quality.yaml](../../config/quality.yaml)): hasta 10 días, puntaje completo; desde 30 días, cero.

### 3. Recepción del primer lote

Los archivos se guardan sin tocarlos y quedan registrados como lotes, con la fecha de recepción y su huella (hash):

```bash
uv run lake ingest COOP-X <carpeta> --recibido-el AAAA-MM-DD
uv run lake status
```

Si la cooperativa manda el mismo archivo dos veces, el segundo queda como duplicado y no se procesa. Si todavía no tiene contrato, sus lotes quedan "sin clasificar" hasta el paso 4.

### 4. Propuesta y aprobación del contrato de ingesta

Un asistente con IA propone el contrato a partir de los encabezados y 20 filas de ejemplo de cada tabla. Una persona lo prueba sobre los datos sin aplicarlo, lo corrige si hace falta y lo aprueba con su nombre. Ningún contrato se aplica sin esa aprobación.

```bash
uv run lake map-suggest COOP-X        # propuesta en config/mappings/proposed/ (no se aplica)
uv run lake map-dry-run COOP-X        # qué filas pasarían y cuáles irían a cuarentena
uv run lake map-approve COOP-X --by "Nombre"
```

En la demo, COOP-D se incorporó así: el dry-run al aprobar dio 5.362 filas que pasan y 5 que van a cuarentena, y se cambiaron 2 campos a mano respecto de la propuesta ([mappings-log.md](../mappings-log.md)). Si el asistente no está disponible (o los datos no pueden salir del equipo), el contrato se escribe a mano: así se hicieron los de COOP-A, B y C.

### 5. Primer reporte de calidad a la cooperativa

Con el contrato aprobado, los datos de la cooperativa entran al formato común y se generan el puntaje de calidad y el reporte para la cooperativa:

```bash
uv run lake build
uv run lake check
uv run lake quality-report COOP-X     # reports/calidad_COOP-X_<período>.md y .xlsx
```

El reporte está escrito para quien armó los archivos, sin jerga: qué estuvo bien, qué filas hay que corregir, con ejemplos ("en la hoja Recepciones, fila 37, la fecha no existe"), y cómo mandarlo la próxima vez. Antes de mandarlo, el/la auditor/a lo lee como si fuera la cooperativa.

### 6. Ajustes

La cooperativa reenvía los archivos corregidos completos. El lago guarda la versión anterior y la nueva, y usa la última. Si la cooperativa cambió el formato (una columna nueva, otro nombre de hoja), falla solo esa cooperativa, con un mensaje claro, y se ajusta su contrato en una versión nueva.

### 7. Alta definitiva

Se confirma con la cooperativa lo acordado: formato, fecha de envío mensual y contacto. Desde ahí, cada envío sigue los pasos 3 y 5 sin tocar el contrato, y `lake audit` corre las pruebas de auditoría sobre sus datos.
