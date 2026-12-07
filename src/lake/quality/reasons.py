"""Quarantine reasons: a closed list of codes with their Spanish texts.

`texto` is the short technical reason stored with each quarantined row. `que_pasa` and
`que_hacer` are written for the cooperative (plain language, no technical terms) and are used
by the quality report.
"""

from dataclasses import dataclass
from typing import Literal

ReasonCode = Literal[
    "campo_obligatorio_vacio",
    "fecha_invalida",
    "numero_invalido",
    "kg_negativo",
    "valor_no_positivo",
    "grano_desconocido",
    "cuit_formato_invalido",
    "ctg_formato_invalido",
    "campania_invalida",
    "humedad_fuera_de_rango",
    "fecha_fuera_de_periodo",
    "valor_no_reconocido",
    "fila_duplicada",
]


@dataclass(frozen=True)
class Reason:
    texto: str
    que_pasa: str  # "{columna}", "{valor}" and "{detalle}" are filled in by the report
    que_hacer: str


REASONS: dict[ReasonCode, Reason] = {
    "campo_obligatorio_vacio": Reason(
        "Campo obligatorio vacío",
        "falta completar {columna}",
        "Completar el dato. Sin él no se puede usar la fila.",
    ),
    "fecha_invalida": Reason(
        "Fecha inexistente o ilegible",
        "la fecha «{valor}» no existe o no se puede leer",
        "Revisar la fecha y escribirla como día/mes/año (por ejemplo, 30/04/2026).",
    ),
    "numero_invalido": Reason(
        "Valor no numérico",
        "en {columna} dice «{valor}», que no es un número",
        "Escribir solo el número, sin letras ni símbolos.",
    ),
    "kg_negativo": Reason(
        "Kilos menores o iguales a cero",
        "en {columna} los kilos son «{valor}»; tienen que ser mayores que cero",
        "Revisar el pesaje y corregir los kilos.",
    ),
    "valor_no_positivo": Reason(
        "Valor menor o igual a cero",
        "en {columna} dice «{valor}»; tiene que ser mayor que cero",
        "Revisar el valor y corregirlo.",
    ),
    "grano_desconocido": Reason(
        "Grano fuera del catálogo de granos",
        "el grano «{valor}» no está en la lista de granos de la federación",
        "Usar uno de estos nombres: {detalle}. Si empezaron a recibir un grano nuevo, "
        "avísennos para agregarlo.",
    ),
    "cuit_formato_invalido": Reason(
        "CUIT con formato inválido",
        "el CUIT «{valor}» no tiene 11 números",
        "Copiar el CUIT completo, con sus 11 números, de la constancia de inscripción.",
    ),
    "ctg_formato_invalido": Reason(
        "CTG con formato inválido",
        "el CTG «{valor}» no tiene {detalle} números",
        "Copiar el CTG completo de la carta de porte.",
    ),
    "campania_invalida": Reason(
        "Campaña ilegible",
        "la campaña «{valor}» no se puede leer",
        "Escribir la campaña como 2025/26.",
    ),
    "humedad_fuera_de_rango": Reason(
        "Humedad fuera del rango posible",
        "la humedad «{valor}» está fuera de lo posible ({detalle})",
        "Revisar el análisis de la muestra y corregir la humedad.",
    ),
    "fecha_fuera_de_periodo": Reason(
        "Fecha fuera del período declarado",
        "la fecha «{valor}» no corresponde al mes informado ({detalle})",
        "Revisar la fecha, o mandar esa operación con el mes que corresponde.",
    ),
    "valor_no_reconocido": Reason(
        "Valor con formato no reconocido",
        "en {columna} dice «{valor}», que no tiene la forma esperada",
        "Revisar el valor; tiene que estar escrito como en el resto de las filas.",
    ),
    "fila_duplicada": Reason(
        "Fila idéntica a otra del mismo archivo",
        "la fila está repetida: es igual a la fila {detalle}",
        "Borrar la fila repetida. Si son dos operaciones distintas, revisar los datos.",
    ),
}
