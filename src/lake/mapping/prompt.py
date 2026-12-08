"""The prompt of the mapping assistant: common format, closed transform list, grains, samples.

The only cooperative data in it is each source table's column names and its first
`SAMPLE_ROWS` rows (fictitious data, ADR-004). The transform list is built from the contract
models, so the prompt cannot describe a transformation the engine does not have.
"""

import json
from typing import get_args

from pydantic import BaseModel

from lake.contracts import TRANSFORM_OPS, CanonicalEntity, Transform
from lake.mapping.proposal import NO_ENTITY, NO_SOURCE
from lake.mapping.sources import SAMPLE_ROWS, SourceTable, sample_json
from lake.quality.schema import CanonicalSchema, References

SYSTEM = f"""\
Sos un asistente que propone contratos de ingesta para un lago de datos de auditoría de una
federación de cooperativas agropecuarias (datos ficticios). Un contrato dice, para cada tabla
que manda una cooperativa, a qué entidad del formato común corresponde y de qué columna de
origen sale cada columna común, con qué transformaciones de una lista cerrada.

Reglas:
- Respondé solo con el JSON pedido. Una entrada en `tablas` por cada tabla recibida, con el
  mismo `tabla`.
- `entidad`: una entidad del formato común, o "{NO_ENTITY}" si la tabla no corresponde a ninguna
  (por ejemplo, un catálogo).
- Para cada columna común de la entidad, una entrada en `columnas` con `origen`: el nombre exacto
  de la columna de origen (CSV: el encabezado; Excel: el texto de la fila de encabezado; JSON: la
  ruta con puntos, como `pesaje.bruto_kg`), o "{NO_SOURCE}" si ninguna columna la explica. No
  inventes columnas.
- Si hacen falta dos o más columnas de origen, usá `concat_partes` (y `concat_separador`).
- Excel: las columnas vienen con letras; `encabezado_fila` es el número de fila (campo `fila`)
  donde está el encabezado; el `origen` es el texto de esa fila, no la letra. Usá `ignorar_filas`
  para filas de totales o pies (columna y texto con el que empiezan).
- JSON: si cada registro tiene una lista de ítems y la entidad es por ítem, poné esa lista en
  `expandir`; cada elemento queda en la misma ruta y `_item` es su posición (1, 2, ...).
- Transformaciones: solo las de la lista (`op`), en orden; `fill_down` va primera. Las fechas
  terminan en AAAA-MM-DD con `parse_date` y formatos strptime. Los números con separadores
  distintos del punto decimal llevan `parse_number`; si el número ya está escrito como 1234.5
  no hace falta. Los pesos del formato común van en kilos: si vienen en toneladas, `unit`.
- `parse_number` lleva siempre los dos separadores, `miles` y `decimal`, y tienen que ser
  distintos (`miles` vacío si no hay). Ejemplos: "1.234,5" es miles "." y decimal ",";
  "1,234.5" es miles "," y decimal "."; "1234,5" es miles vacío y decimal ",". Si una columna
  no muestra decimales (kilos enteros como "47.110"), el decimal es el que usa la misma
  cooperativa en sus otras columnas (por ejemplo "12,7" o "412.800,00"): nunca el mismo
  separador que los miles.
- Valores categóricos (granos, moneda, tipo de comprobante, códigos de producto): si el origen
  usa códigos propios, proponé `map_values` con el diccionario completo de los valores que ves
  en la muestra hacia el valor del formato común. Los granos ya se reconocen por los sinónimos
  listados: no hace falta `map_values` para ellos.
- `confianza`: alta si el nombre y los valores lo confirman, media si es una inferencia
  razonable, baja si dudás. `justificacion`: una oración corta.
- Se ven solo {SAMPLE_ROWS} filas de cada tabla: no supongas valores que no aparecen.
"""


def _parameters(model: type[BaseModel]) -> dict[str, str]:
    return {
        name: str(field.annotation).replace("typing.", "")
        for name, field in model.model_fields.items()
        if name != "op"
    }


def transform_catalog() -> list[dict[str, object]]:
    """The closed transform list as the model sees it: op, parameters and what it does."""
    union = get_args(get_args(Transform)[0])
    catalog: list[dict[str, object]] = []
    for model in union:
        op = get_args(model.model_fields["op"].annotation)[0]
        catalog.append(
            {"op": op, "parametros": _parameters(model), "que_hace": (model.__doc__ or "").strip()}
        )
    if [c["op"] for c in catalog] != list(TRANSFORM_OPS):
        raise RuntimeError("transform catalog out of sync with TRANSFORM_OPS")
    return catalog


def _common_format(schemas: dict[CanonicalEntity, CanonicalSchema]) -> dict[str, object]:
    return {
        entity: {
            "descripcion": schema.descripcion,
            "columnas": [
                {
                    "nombre": c.nombre,
                    "tipo": c.tipo,
                    "obligatoria": c.obligatoria,
                    "descripcion": c.descripcion,
                }
                for c in schema.columnas
            ],
        }
        for entity, schema in schemas.items()
    }


def _table_block(table: SourceTable) -> str:
    sheet = f"\nhoja: {table.hoja}" if table.formato == "xlsx" else ""
    array = f"\narreglo: {table.hoja}" if table.es_json and table.hoja else ""
    return (
        f"### tabla: {table.tabla}\n"
        f"formato: {table.formato}{sheet}{array}\n"
        f"columnas: {json.dumps(table.columnas, ensure_ascii=False)}\n"
        f"muestra ({len(table.muestra)} filas):\n{sample_json(table)}"
    )


def build_prompt(
    cooperativa: str,
    tables: list[SourceTable],
    schemas: dict[CanonicalEntity, CanonicalSchema],
    refs: References,
) -> tuple[str, str]:
    """(system, prompt) for one cooperative."""
    grains = {
        code: {"nombre": g.nombre, "sinonimos": g.sinonimos}
        for code, g in refs.granos.granos.items()
    }
    context = {
        "formato_comun": _common_format(schemas),
        "transformaciones": transform_catalog(),
        "granos": grains,
    }
    prompt = (
        f"Cooperativa: {cooperativa}\n\n"
        f"## Formato común, transformaciones y granos\n"
        f"{json.dumps(context, ensure_ascii=False, indent=1)}\n\n"
        f"## Tablas recibidas ({len(tables)})\n\n" + "\n\n".join(_table_block(t) for t in tables)
    )
    return SYSTEM, prompt
