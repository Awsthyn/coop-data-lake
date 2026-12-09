-- AUD-05 · Operaciones con asociados fuera del padrón o dados de baja
-- (docs/PRUEBAS-DE-AUDITORIA.md).
-- Every reception, liquidation and input sale is checked against the member list (the most
-- recent version of each member): a finding when the member is not in it, or the operation
-- is dated before the member's alta or after the baja. An invoice with several items is one
-- operation. The finding carries the operation's rows and the member's row.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-05'),
padron AS (
    SELECT cooperativa_id, asociado_id, fecha_alta, fecha_baja, _linaje AS linaje
    FROM silver_asociados
    QUALIFY row_number() OVER (
        PARTITION BY cooperativa_id, asociado_id
        ORDER BY periodo_declarado DESC, _source_file DESC, _source_row DESC
    ) = 1
),
operaciones AS (
    SELECT
        cooperativa_id, periodo_declarado AS periodo, asociado_id, fecha,
        'Recepción del ' || fmt_fecha(fecha) || ' (CTG ' || ctg || ', '
            || fmt_kg(kg_netos) || ' kg netos de ' || grano_label(grano) || ')' AS operacion,
        kg_netos AS kg,
        CAST(NULL AS DECIMAL(18, 2)) AS importe,
        [_linaje] AS linaje
    FROM silver_recepciones
    UNION ALL
    SELECT
        cooperativa_id, periodo_declarado, asociado_id, fecha,
        'Liquidación ' || numero || ' del ' || fmt_fecha(fecha) || ' (' || fmt_kg(kg)
            || ' kg de ' || grano_label(grano) || ', ' || fmt_ars(importe) || ')',
        kg,
        importe,
        [_linaje]
    FROM silver_liquidaciones
    UNION ALL
    SELECT
        cooperativa_id, max(periodo_declarado), asociado_id, min(fecha),
        'Factura de insumos ' || fmt_comprobante(tipo_comprobante, punto_venta) || '-'
            || fmt_numero(numero) || ' del ' || fmt_fecha(min(fecha)) || ' ('
            || fmt_ars(sum(importe)) || ')',
        NULL,
        sum(importe),
        list(_linaje ORDER BY item)
    FROM silver_ventas_insumos
    GROUP BY cooperativa_id, asociado_id, tipo_comprobante, punto_venta, numero,
        _source_file, _source_sheet, _source_row
)
SELECT
    'AUD-05' AS codigo_prueba,
    o.cooperativa_id,
    o.periodo,
    p.severidad,
    o.operacion || ' del asociado ' || o.asociado_id || ', '
        || CASE
            WHEN a.asociado_id IS NULL THEN 'que no está en el padrón'
            WHEN o.fecha < a.fecha_alta THEN 'anterior a su alta del ' || fmt_fecha(a.fecha_alta)
            ELSE 'dado de baja el ' || fmt_fecha(a.fecha_baja)
        END AS descripcion,
    o.importe AS monto_ars,
    o.kg AS kg_involucrados,
    CASE WHEN a.linaje IS NULL THEN o.linaje ELSE list_append(o.linaje, a.linaje) END AS linaje
FROM operaciones o
CROSS JOIN p
LEFT JOIN padron a ON a.cooperativa_id = o.cooperativa_id AND a.asociado_id = o.asociado_id
WHERE a.asociado_id IS NULL OR o.fecha < a.fecha_alta OR o.fecha > a.fecha_baja
