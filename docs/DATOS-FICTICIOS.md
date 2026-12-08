# Datos ficticios

> Todo lo que está en `data/landing` es **inventado** y lo genera `uv run lake generate --seed 42`. La federación, las cooperativas, los asociados, los CUIT, los CTG y las operaciones no existen. La misma semilla genera los mismos archivos, byte por byte.

## Qué se genera

Dos lotes mensuales (abril y mayo de 2026, cosecha gruesa) para cuatro cooperativas, con seis entidades cada una: asociados, recepciones, liquidaciones, despachos, ventas de insumos y stock declarado. Volumen por cooperativa y por mes: 120 a 160 asociados, 1.200 a 1.600 recepciones y 150 a 240 facturas de insumos (*supuestos del escenario*, en `config/generator.yaml`).

| Cooperativa | Formato | Archivos por lote |
|---|---|---|
| COOP-A Laguna Seca Demo | CSV con `;`, coma decimal y punto de miles, `dd/mm/aaaa`, Latin-1, CRLF, encabezados abreviados, granos con código (`SJ`, `MZ`, `TR`) | `ASOC_`, `RECEP_`, `LIQ_`, `DESP_`, `FACT_INS_` y `STOCK_` + `AAAAMM.csv` |
| COOP-B Los Aromos Demo | Excel armado a mano: una hoja por entidad, título y filas en blanco antes del encabezado, fecha combinada por día, fila de totales, granos y CUIT escritos de varias formas, fechas a veces como texto, comprobante en una sola celda (`A 0001-00012345`) | `Planilla <Mes> <Año>.xlsx` |
| COOP-C Santa Clara Demo | JSON anidado con un sobre (`cooperativa`, `periodo`, `cantidad`), fechas ISO, granos e insumos por código con catálogo aparte, facturas con varios ítems | `asociados.json`, `recepciones.json`, `liquidaciones.json`, `despachos.json`, `ventas_insumos.json` y `stock.json` (más `catalogo_productos.json` en el primer lote) |
| COOP-D El Ombú Demo | CSV con `,`, UTF-8 con BOM, `dd-mm-aaaa`, punto decimal, encabezados largos, nombres de archivo que no coinciden con las entidades y **stock en toneladas** | `productores_`, `ingresos_cereal_`, `liquidaciones_productores_`, `salidas_cereal_`, `facturacion_insumos_` y `existencias_` + `AAAA-MM.csv` |

COOP-D llegó sin contrato de ingesta: se incorporó con el asistente de mapeo. Su contrato lo propuso la IA y lo aprobó una persona (ver [mappings-log.md](mappings-log.md)).

## Cómo se arma cada dato

- **Recepciones:** camiones de 25 a 32 t de carga neta y tara de 14 a 17,5 t; soja y maíz según la mezcla del mes; humedad con distribución normal por grano. La merma es la de la tabla de la norma (`config/reference/mermas_humedad.yaml`): secado más manipuleo cuando la humedad supera la tolerancia de recibo, redondeada al kilo.
- **Liquidaciones:** algunos meses, cada asociado liquida una parte de lo que tiene recibido y sin liquidar. El precio es la referencia semanal (`config/reference/rangos_precios.yaml`, **ilustrativa**) menos un descuento del 1 % al 5 %.
- **Despachos:** camiones de 25 a 32 t a puerto, fábrica o molino, por una fracción del stock disponible de cada planta y grano. El trigo de la cosecha fina solo aparece en el stock inicial y en los despachos.
- **Stock declarado:** el primer lote incluye el cierre de marzo como stock inicial. Cada cierre es inicial + recepciones netas − despachos − una pérdida de almacenamiento de hasta 0,3 %, por debajo de la tolerancia de AUD-08.
- **CUIT:** dígito verificador válido, con documentos de un rango no asignado (ADR-005).

## Eventos del escenario

- **Reenvío idéntico:** en mayo, COOP-A vuelve a mandar `ASOC_202604.csv` igual, byte por byte. El lago tiene que detectarlo y no duplicar nada.
- **Versión corregida:** COOP-B manda abril con un error de tipeo en el stock de maíz de una planta (un cero de más) y en mayo reenvía `Planilla Abril 2026 - CORREGIDA.xlsx`. El lago guarda las dos y usa la corregida; si usara la original, AUD-08 daría un falso positivo.
- **Altas y bajas:** en cada cooperativa, un asociado se da de baja el 20 de abril; COOP-C y COOP-D suman asociados en mayo.

## Errores plantados

`data/answer_key.csv` lista cada error con su archivo y su fila de origen (la forma de contar filas está en ADR-006). Está fuera de `data/landing` y el pipeline no lo lee.

- **De calidad (van a cuarentena):** fecha imposible (31/04), kilos negativos, grano desconocido (colza), campo obligatorio vacío (CTG o asociado), fila duplicada exacta y CUIT con 10 dígitos. Son filas agregadas: no alimentan liquidaciones ni stock, así que mandarlas a cuarentena no genera hallazgos.
- **De auditoría (los detectan las pruebas):** 3 casos por prueba, de AUD-01 a AUD-08, repartidos en al menos dos cooperativas y en filas que pasan la validación de calidad. Qué se planta y dónde está en `src/lake/generator/plan.py`.

Para regenerar: `uv run lake generate --seed 42 --force`. Un test verifica que lo commiteado coincide con la semilla 42.
