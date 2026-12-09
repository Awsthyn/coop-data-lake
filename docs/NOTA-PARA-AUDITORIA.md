# Nota para el equipo de Auditoría a Cooperativas

> Prototipo de portfolio. La federación, las cooperativas y todos los datos son **ficticios**.

## El problema que intenta resolver

Imaginé este escenario: cada cooperativa manda lo que puede, en el formato que tiene (un sistema viejo, una planilla armada a mano, un sistema moderno), y antes de cada visita alguien lo junta todo a mano. Ese armado se rehace cada vez, cuesta volver a la fila de donde salió un número, y se mezclan un dato mal cargado y un posible problema de proceso. Seguramente la realidad de ustedes tiene muchas más vueltas: esto es un intento de entenderla, no una propuesta cerrada.

## Cómo funciona, en 4 pasos

1. **Se guarda lo que manda la cooperativa, tal cual llegó.** Si reenvía el mismo archivo, no se cuenta doble; si manda una versión corregida, se guardan las dos y se usa la última.
2. **Se traduce a un formato común.** Para cada cooperativa hay una "receta" escrita que dice qué columna es cuál y cómo vienen las fechas, los números y los granos. Una cooperativa nueva es una receta nueva, no un sistema nuevo.
3. **Se separa el dato mal cargado del hallazgo.** Una fecha imposible o un kilo negativo van a una lista aparte, con el motivo, para devolverle a la cooperativa en un reporte de calidad. Las pruebas de auditoría solo miran los registros bien cargados.
4. **Corren 8 pruebas de auditoría** (por ejemplo: la misma carta de porte usada dos veces, más kilos liquidados que recibidos, merma por humedad distinta de la norma, stock declarado que no cierra con los movimientos). Cada hallazgo dice qué archivo y qué fila lo explican y qué habría que pedirle a la cooperativa.

## Qué van a ver en el tablero

[coop-data-lake.streamlit.app](https://coop-data-lake.streamlit.app/). Si nadie lo abrió en un tiempo, puede estar dormido: aparece un botón para despertarlo y hay que esperar a que arranque. Muestra un resumen por cooperativa con semáforo, la calidad del dato de cada una, los hallazgos con su evidencia, la conciliación de stock y el recorrido de un número hasta la fila de la planilla original.

## Qué es ficticio y qué no

- **Ficticio:** la federación, las cuatro cooperativas, los asociados, los CUIT, las cartas de porte y todas las operaciones. Tienen errores puestos a propósito para medir las pruebas.
- **Real:** la lógica de las pruebas y su catálogo ([PRUEBAS-DE-AUDITORIA.md](PRUEBAS-DE-AUDITORIA.md)): riesgo que cubre cada una, falsos positivos posibles y qué se le pide a la cooperativa. La tabla de mermas por humedad está transcripta de las normas de calidad de la Cámara Arbitral de la Bolsa de Cereales de Buenos Aires, con página. Los precios de referencia son **ilustrativos** y las tolerancias son supuestos míos: se cambian en un archivo de configuración.

## Lo que medí

- **Pruebas de auditoría:** había 24 errores puestos a propósito (3 por prueba). Las 8 pruebas encontraron los 24 y no marcaron ningún hallazgo de más. Ningún hallazgo sale de un registro mal cargado.
- **Incorporar una cooperativa nueva:** una IA propone la receta mirando solo los encabezados y 20 filas de ejemplo. Contra las recetas que escribí a mano para tres cooperativas, acertó la columna de origen en el 100 %, 100 % y 92,3 % de los casos, y la traducción de códigos (granos, productos) entre el 66,7 % y el 100 %. Por eso ninguna receta se aplica sin que una persona la apruebe: en la cuarta cooperativa corregí 2 campos a mano.

## Cinco preguntas antes de usar algo así con cooperativas reales

1. ¿Qué sistemas usan las cooperativas y qué pueden exportar sin depender de un proveedor?
2. ¿Con qué frecuencia mandan datos hoy, y con qué frecuencia les serviría recibirlos?
3. ¿Quién es el contacto en cada cooperativa para pedir datos y aclarar dudas?
4. ¿Qué pruebas priorizan ustedes, y cuáles faltan en este catálogo?
5. ¿Qué restricciones de confidencialidad hay sobre los datos de los asociados, y dónde pueden guardarse?
