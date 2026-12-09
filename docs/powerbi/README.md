# Conectar el lago a Power BI Desktop

`lake export-bi` escribe los modelos gold y una tabla de cooperativas como CSV que Power BI Desktop en español abre sin tocar nada: UTF-8 con BOM (los acentos se ven bien), punto y coma como separador y coma decimal.

> Todos los datos son **ficticios** (Federación Demo de Cooperativas). Estos pasos no se probaron en Power BI Desktop real; el formato de los archivos sí está verificado por `tests/test_export_bi.py`.

## 1. Generar los archivos

```bash
uv run lake build
uv run lake audit
uv run lake export-bi            # escribe en exports/powerbi/ (no se commitea)
```

`--salida <carpeta>` cambia el destino y `--data-dir` apunta a otro lago. Sin gold, el comando falla y pide correr `lake build` y `lake audit`.

| Archivo | Una fila por | Clave |
|---|---|---|
| `cooperativas.csv` | cooperativa (nombre y versión del contrato aprobado) | `cooperativa_id` |
| `quality_scores.csv` | lote procesado: filas, cuarentena, dimensiones y puntaje de calidad (0 a 1) | `_batch_id` |
| `hallazgos.csv` | hallazgo de auditoría | `id` |
| `stock_conciliacion.csv` | cooperativa, planta, grano y período | `clave_stock` |
| `posicion_asociado.csv` | cooperativa, asociado, grano y campaña | `clave_posicion` |
| `hallazgos_linaje.csv`, `stock_conciliacion_linaje.csv`, `posicion_asociado_linaje.csv` | fila de origen que explica la fila de gold (`entidad`, `_batch_id`, `_source_file`, `_source_sheet`, `_source_row`) | la clave de su tabla |

Fechas en formato ISO (`2026-04-30`, `2026-05-07 12:00:00`) y celdas vacías para los valores faltantes. `filas_origen` dice cuántas filas de linaje tiene cada fila.

## 2. Cargar los CSV

Para cada uno de los 8 archivos:

1. **Inicio > Obtener datos > Texto/CSV** y elegir el archivo.
2. En la vista previa, comprobar **Origen del archivo: 65001: Unicode (UTF-8)** y **Delimitador: Punto y coma**. Las dos se detectan solas.
3. En **Detección del tipo de datos**, elegir **Basado en todo el conjunto de datos**. Con la opción por defecto (primeras 200 filas), Power BI puede tipar como número columnas que son texto: `asociado_id` y `planta` son números en COOP-A pero texto en COOP-D (`P-001`, `Planta Sur`), y esas filas quedarían con error.
4. **Cargar**.

Alternativa: **Obtener datos > Carpeta** sobre `exports/powerbi/` y **Transformar datos**, si preferís manejarlos juntos en Power Query.

Si tu Power BI está en una configuración regional que no usa coma decimal (por ejemplo, inglés de EE. UU.), en Power Query cambiá el tipo de las columnas numéricas con **Cambiar tipo > Usar configuración regional… > Decimal > Español (Argentina)**.

## 3. Relaciones

En la **vista de modelo**, abrí **Administrar relaciones** y dejá exactamente estas (cardinalidad *uno a varios*, filtro en una dirección, desde el lado "uno"):

| Desde (lado uno) | Hacia (lado varios) |
|---|---|
| `cooperativas[cooperativa_id]` | `quality_scores[cooperativa_id]` |
| `cooperativas[cooperativa_id]` | `hallazgos[cooperativa_id]` |
| `cooperativas[cooperativa_id]` | `stock_conciliacion[cooperativa_id]` |
| `cooperativas[cooperativa_id]` | `posicion_asociado[cooperativa_id]` |
| `hallazgos[id]` | `hallazgos_linaje[id]` |
| `stock_conciliacion[clave_stock]` | `stock_conciliacion_linaje[clave_stock]` |
| `posicion_asociado[clave_posicion]` | `posicion_asociado_linaje[clave_posicion]` |

La detección automática de relaciones puede crear de más, por ejemplo entre `quality_scores[_batch_id]` y las tablas de linaje, o entre tablas de linaje. Borralas: `_batch_id` se repite en los dos lados y esa relación no significa nada útil. Las claves de linaje tienen nombres distintos (`id`, `clave_stock`, `clave_posicion`) justamente para que Power BI no relacione las tablas equivocadas.

Con esto, un filtro por cooperativa llega a todas las tablas, y desde un hallazgo se puede bajar a las filas de los archivos originales que lo explican (archivo, hoja y fila).

## 4. Medidas DAX sugeridas

Creá cada una con **Modelado > Nueva medida**. Están escritas con coma como separador de argumentos. Si tu Power BI en español espera punto y coma, cambiá la opción en **Archivo > Opciones y configuración > Opciones > Configuración regional > Separadores de DAX** o reemplazá las comas que separan argumentos.

### Hallazgos abiertos

```dax
Hallazgos abiertos =
CALCULATE ( COUNTROWS ( hallazgos ), hallazgos[estado] = "abierto" )
```

Cuenta los hallazgos que nadie revisó todavía. Usala con `severidad` o `codigo_prueba` en el eje.

### % de filas en cuarentena

```dax
% filas en cuarentena =
DIVIDE (
    SUM ( quality_scores[filas_cuarentena] ),
    SUM ( quality_scores[filas_evaluadas] )
)
```

Formato: porcentaje. Las filas en cuarentena son las que no pasaron el formato común; ninguna prueba de auditoría las lee.

### Diferencia de stock en kg

```dax
Diferencia de stock (kg) =
SUM ( stock_conciliacion[diferencia_kg] )
```

`diferencia_kg` es stock declarado menos stock teórico (inicial + recepciones netas − despachos): negativo significa que falta grano. Las diferencias de signo contrario se compensan al sumar; para ver cuánto se aparta en total, usá además:

```dax
Diferencia de stock absoluta (kg) =
SUMX ( stock_conciliacion, ABS ( stock_conciliacion[diferencia_kg] ) )
```

### Puntaje de calidad ponderado

```dax
Puntaje de calidad ponderado =
VAR Peso =
    SUMX (
        quality_scores,
        IF (
            quality_scores[estado] = "procesado",
            quality_scores[filas_evaluadas],
            quality_scores[filas_bronze]
        )
    )
VAR Puntos =
    SUMX (
        quality_scores,
        IF (
            quality_scores[estado] = "procesado",
            quality_scores[filas_evaluadas],
            quality_scores[filas_bronze]
        ) * quality_scores[puntaje]
    )
RETURN
    DIVIDE ( Puntos, Peso )
```

Formato: porcentaje. Es el mismo cálculo que `lake check`: cada lote pesa por sus filas evaluadas (o por sus filas de bronze si no se pudo procesar), y un lote sin puntaje cuenta como 0. El test `test_documented_measures_match_the_lake` comprueba que esta fórmula, aplicada al CSV, da lo mismo que el pipeline. `lake check` redondea hacia abajo al mostrarlo (99,98 % se ve como 99,9 %), así que puede diferir en el último decimal del formato de Power BI.
