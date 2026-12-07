# Decisiones de arquitectura (ADR)

Registro corto de decisiones. Una decisión nueva se agrega al final con el número siguiente; una decisión que cambia no se borra: se marca como **reemplazada por ADR-XXX**.

## Plantilla

```markdown
## ADR-XXX · Título corto

- **Estado:** propuesta | aceptada | reemplazada por ADR-YYY
- **Fecha:** aaaa-mm-dd

**Contexto.** Qué problema hay que resolver y qué restricciones pesan.

**Opciones.**
1. Opción A: en una línea.
2. Opción B: en una línea.

**Decisión.** Qué se eligió y por qué.

**Trade-off.** Qué se resigna con esta decisión.

**Cuándo revisarla.** La señal concreta que haría cambiarla.
```

---

## ADR-001 · Capas landing, bronze, silver y gold

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Las cooperativas mandan archivos en formatos distintos, a veces con correcciones y reenvíos. Auditoría necesita reprocesar cuando cambia una regla o llega una corrección, y tiene que poder demostrar de dónde sale cada número de un informe.

**Opciones.**
1. Leer cada archivo y escribir directamente una tabla consolidada.
2. Separar el procesamiento en capas con responsabilidades distintas.

**Decisión.** Cuatro capas:

- **landing:** el archivo tal cual llegó, inmutable. Nunca se modifica ni se borra; un reenvío corregido es un archivo nuevo.
- **bronze:** el contenido crudo, sin interpretar, más metadatos de lote: `_batch_id`, `_source_file`, `_source_row`, hash del archivo, cooperativa y fecha de recepción.
- **silver:** el formato común validado. Lo que no pasa la validación va a cuarentena con su motivo.
- **gold:** modelos de auditoría (conciliaciones, posiciones, mermas recalculadas) y hallazgos.

Así se puede **reprocesar sin volver a pedirle datos a la cooperativa** (todo se regenera desde landing con `lake build`) y **demostrar de dónde sale cada número** (el linaje viaja desde bronze hasta cada hallazgo).

**Trade-off.** Más almacenamiento (el mismo dato vive en varias capas) y más piezas que mantener que un script único.

**Cuándo revisarla.** Si el volumen hace inviable guardar todas las capas, o si el equipo ya tiene una plataforma con su propio modelo de capas.

## ADR-002 · Parquet + DuckDB para la demo

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** La demo tiene que correr gratis, en una notebook y en un servicio de hosting gratuito, sin servidores. No se sabe qué motor usa el equipo de Auditoría.

**Opciones.**
1. Una base de datos con servidor (PostgreSQL u otra).
2. Un servicio de datos en la nube.
3. Archivos Parquet consultados con DuckDB.

**Decisión.** Parquet + DuckDB: gratis, sin servidor, un archivo por tabla, SQL estándar y lectura directa de CSV, JSON y Parquet. El SQL de silver y gold se escribe en archivos `.sql`, un modelo por archivo, con SQL lo más estándar posible. **DuckDB es la herramienta de la demo, no una recomendación:** el SQL y el diseño (capas, contratos, linaje, cuarentena) se trasladan al motor que use el equipo.

**Trade-off.** No hay concurrencia de escritura ni control de acceso; algunas funciones de DuckDB no existen en otros motores y habría que adaptarlas.

**Cuándo revisarla.** Si varias personas tienen que escribir a la vez, si hacen falta permisos por usuario o si el volumen supera lo que entra cómodo en una máquina.

## ADR-003 · Un contrato de ingesta en YAML por cooperativa

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Cada cooperativa trae un formato distinto y van a seguir llegando cooperativas nuevas. Si cada formato se resuelve con código a medida, cada alta es un desarrollo y el criterio de normalización queda escondido en el código.

**Opciones.**
1. Un lector en Python por cooperativa.
2. Un contrato declarativo por cooperativa aplicado por un motor genérico.

**Decisión.** Cada cooperativa tiene un contrato de ingesta en YAML (validado con Pydantic) que describe cómo leer sus archivos (formato, separador, codificación, filas a saltear, hoja), cómo mapear sus columnas al formato común y cómo normalizar sus valores (fechas, decimales, sinónimos de granos, códigos). El motor que lo aplica es **genérico y determinístico**: el mismo contrato sobre el mismo archivo da siempre el mismo resultado. **Una cooperativa nueva es un YAML nuevo, no código nuevo.**

**Trade-off.** El lenguaje del contrato tiene que cubrir los casos raros; un formato que no entre obliga a extender el motor (para todas las cooperativas) en vez de resolverlo a medida.

**Cuándo revisarla.** Si aparecen formatos que obligan a llenar el contrato de excepciones, o si el YAML se vuelve tan complejo como el código que reemplaza.

## ADR-004 · La IA solo propone contratos de ingesta

- **Estado:** aceptada
- **Fecha:** 2026-12-07

**Contexto.** Mapear columnas de una cooperativa nueva es trabajo repetitivo donde un modelo de lenguaje puede ayudar. Pero un mapeo equivocado contamina todos los análisis, el tier gratuito de Gemini puede usar los prompts para entrenar, y en auditoría cada paso tiene que ser explicable.

**Opciones.**
1. Sin IA: los contratos se escriben a mano.
2. La IA transforma los datos directamente.
3. La IA propone un contrato; una persona lo revisa y lo aprueba; el motor determinístico lo aplica.

**Decisión.** Opción 3. La IA **solo propone** contratos de ingesta. **Ningún contrato se aplica sin aprobación humana**, y la aprobación queda registrada. La IA **nunca ve ni modifica datos** fuera de los encabezados y una muestra de filas ficticias. Los tests usan un proveedor falso: ninguno llama a una API real.

**Trade-off.** El alta sigue necesitando una persona que revise; la IA ahorra tiempo pero no lo elimina. Si se usaran datos reales, el tier gratuito no sirve: haría falta un proveedor bajo contrato que no entrene con los datos, o prescindir de la IA.

**Cuándo revisarla.** Si la medición contra mapeos hechos a mano muestra que la IA no ahorra tiempo, o si el proyecto pasa a trabajar con datos reales.
