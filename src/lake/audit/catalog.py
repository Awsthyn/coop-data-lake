"""Report texts of each audit test, summarized from docs/PRUEBAS-DE-AUDITORIA.md.

They are the risk each test covers, what its amount or kilos mean and what is asked of the
cooperative. No tolerance or domain value lives here: those are in config/audit.yaml.
Keep these texts in step with the catalog when a test changes.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class TestText:
    riesgo: str
    impacto: str  # what monto_ars and kg_involucrados measure for this test
    pedido: str


TEXTS: dict[str, TestText] = {
    "AUD-01": TestText(
        riesgo=(
            "Que la misma carta de porte se registre como más de una recepción e infle los "
            "kilos recibidos del asociado: un error de carga o grano que respalda una "
            "liquidación sin haber entrado."
        ),
        impacto="kilos registrados de más respecto de la primera recepción del CTG",
        pedido=(
            "Las cartas de porte de esos CTG y el ticket de balanza de cada recepción registrada; "
            "si una está anulada, el comprobante de la anulación y por qué sigue en el sistema."
        ),
    ),
    "AUD-02": TestText(
        riesgo=(
            "Que se liquide (y se pague) a un asociado por más kilos de los que entregó: el "
            "riesgo económico más directo de una cooperativa de acopio."
        ),
        impacto=(
            "kilos liquidados por encima de los recibidos; el monto los valúa al precio medio "
            "de esas liquidaciones"
        ),
        pedido=(
            "El detalle de las recepciones que respaldan esas liquidaciones (con CTG), el stock "
            "depositado del asociado al inicio de la campaña y, si corresponde, los comprobantes "
            "de transferencia de grano entre titulares."
        ),
    ),
    "AUD-03": TestText(
        riesgo=(
            "Descontarle al asociado más o menos kilos de los que corresponden por humedad: de "
            "más perjudica al asociado; de menos, la cooperativa absorbe la pérdida y el stock "
            "teórico queda inflado."
        ),
        impacto="diferencia en kilos entre la merma registrada y la que fija la norma",
        pedido=(
            "El análisis de calidad de esas recepciones, el criterio con que se calculó la merma "
            "(tabla o sistema) y, si se aplicó un acuerdo distinto de la norma, el documento "
            "que lo respalda."
        ),
    ),
    "AUD-04": TestText(
        riesgo=(
            "Una liquidación con un precio que el mercado de la semana no explica: error de "
            "carga, precio de favor o un precio en otra moneda cargado como pesos."
        ),
        impacto=(
            "kilos de la liquidación; el monto es la diferencia entre el precio liquidado y la "
            "referencia sobre esos kilos"
        ),
        pedido=(
            "El contrato o la fijación de precio de esas operaciones, el detalle de "
            "bonificaciones, rebajas y gastos, y la moneda y el tipo de cambio aplicados."
        ),
    ),
    "AUD-05": TestText(
        riesgo=(
            "Operaciones a nombre de personas que no son asociadas o que ya no lo eran: errores "
            "de registro, operaciones con terceros no declaradas como tales o un padrón "
            "desactualizado."
        ),
        impacto="kilos o importe de la operación",
        pedido=(
            "El padrón actualizado con fechas de alta y baja, el acta o la resolución de alta o "
            "baja de esos asociados y, si son terceros no asociados, cómo los identifica y "
            "registra."
        ),
    ),
    "AUD-06": TestText(
        riesgo=(
            "Un CUIT que no puede existir: impide emitir comprobantes válidos a ese contribuyente "
            "y puede ocultar una identidad mal cargada o inventada."
        ),
        impacto="importe de las facturas emitidas con ese CUIT, si las hay",
        pedido=(
            "La constancia de inscripción del asociado o cliente y la corrección del CUIT en el "
            "sistema y en los comprobantes afectados."
        ),
    ),
    "AUD-07": TestText(
        riesgo=(
            "Ventas de insumos que no se registraron (un número faltante puede ser una factura "
            "emitida y no informada) o comprobantes registrados dos veces."
        ),
        impacto="importe de las facturas repetidas más allá de la primera",
        pedido=(
            "El listado completo de comprobantes emitidos por ese punto de venta en el período, "
            "incluidos los anulados, y la explicación de cada número faltante o repetido."
        ),
    ),
    "AUD-08": TestText(
        riesgo=(
            "Que el stock declarado no se explique con los propios movimientos: grano faltante, "
            "recepciones o despachos no registrados, o stock de terceros mezclado con el propio."
        ),
        impacto="diferencia en kilos entre el stock declarado y el teórico",
        pedido=(
            "El detalle de mermas de almacenamiento del período, los movimientos en tránsito al "
            "cierre, las transferencias entre plantas y, si corresponde, el acta de medición o "
            "recuento físico del stock."
        ),
    ),
}
