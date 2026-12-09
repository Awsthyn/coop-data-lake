-- AUD-07 · Numeración de facturas de insumos duplicada o con saltos
-- (docs/PRUEBAS-DE-AUDITORIA.md).
-- Input invoices grouped by type and point of sale and ordered by number. An invoice is one
-- source record (several items of one invoice are one invoice). Findings:
--   - a number used by more than one invoice (all of them in the finding);
--   - between two consecutive registered numbers, at least AUD-07.salto_minimo numbers
--     missing (the two invoices around the gap in the finding).
-- The sequence starts at the first registered number: nothing before it is a gap.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-07'),
facturas AS (
    SELECT
        cooperativa_id, tipo_comprobante, punto_venta, numero,
        max(periodo_declarado) AS periodo,
        min(fecha) AS fecha,
        any_value(asociado_id) AS asociado_id,
        sum(importe) AS importe,
        list(_linaje ORDER BY item) AS linaje
    FROM silver_ventas_insumos
    GROUP BY cooperativa_id, tipo_comprobante, punto_venta, numero,
        _source_file, _source_sheet, _source_row
),
duplicados AS (
    SELECT
        cooperativa_id, tipo_comprobante, punto_venta, numero,
        max(periodo) AS periodo,
        count(*) AS veces,
        sum(importe) - first(importe ORDER BY fecha, linaje[1]._source_file, linaje[1]._source_row)
            AS importe_de_mas,
        list(
            fmt_fecha(fecha) || ' al asociado ' || asociado_id || ' por ' || fmt_ars(importe)
            ORDER BY fecha, linaje[1]._source_file, linaje[1]._source_row
        ) AS detalle,
        flatten(list(linaje ORDER BY fecha, linaje[1]._source_file, linaje[1]._source_row))
            AS linaje
    FROM facturas
    GROUP BY cooperativa_id, tipo_comprobante, punto_venta, numero
    HAVING count(*) > 1
),
numeros AS (
    SELECT
        cooperativa_id, tipo_comprobante, punto_venta, numero,
        max(periodo) AS periodo,
        min(fecha) AS fecha,
        flatten(list(linaje)) AS linaje
    FROM facturas
    GROUP BY cooperativa_id, tipo_comprobante, punto_venta, numero
),
siguientes AS (
    SELECT
        *,
        lead(numero) OVER w AS numero_siguiente,
        lead(fecha) OVER w AS fecha_siguiente,
        lead(periodo) OVER w AS periodo_siguiente,
        lead(linaje) OVER w AS linaje_siguiente
    FROM numeros
    WINDOW w AS (PARTITION BY cooperativa_id, tipo_comprobante, punto_venta ORDER BY numero)
),
saltos AS (
    SELECT *, numero_siguiente - numero - 1 AS faltan
    FROM siguientes
    CROSS JOIN p
    WHERE numero_siguiente - numero - 1 >= p.salto_minimo
)
SELECT
    'AUD-07' AS codigo_prueba,
    d.cooperativa_id,
    d.periodo,
    p.severidad,
    'Número ' || fmt_comprobante(d.tipo_comprobante, d.punto_venta) || '-'
        || fmt_numero(d.numero) || ' usado en ' || d.veces || ' facturas distintas: del '
        || array_to_string(d.detalle, ' y del ') AS descripcion,
    d.importe_de_mas AS monto_ars,
    NULL AS kg_involucrados,
    d.linaje
FROM duplicados d
CROSS JOIN p
UNION ALL
SELECT
    'AUD-07',
    s.cooperativa_id,
    s.periodo_siguiente,
    s.severidad,
    'Salto de numeración en ' || fmt_comprobante(s.tipo_comprobante, s.punto_venta) || ': '
        || CASE WHEN s.faltan = 1 THEN 'falta ' ELSE 'faltan ' END
        || CASE WHEN s.faltan <= 10
            THEN array_to_string(
                list_transform(range(s.numero + 1, s.numero_siguiente), lambda n: fmt_numero(n)),
                ', '
            )
            ELSE 'del ' || fmt_numero(s.numero + 1) || ' al ' || fmt_numero(s.numero_siguiente - 1)
                || ' (' || fmt_kg(s.faltan) || ' números)'
        END
        || ', entre la ' || fmt_numero(s.numero) || ' del ' || fmt_fecha(s.fecha) || ' y la '
        || fmt_numero(s.numero_siguiente) || ' del ' || fmt_fecha(s.fecha_siguiente),
    NULL,
    NULL,
    list_concat(s.linaje, s.linaje_siguiente)
FROM saltos s
