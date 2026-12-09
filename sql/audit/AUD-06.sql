-- AUD-06 · CUIT inválido (docs/PRUEBAS-DE-AUDITORIA.md).
-- Every CUIT in silver already has 11 digits (a malformed CUIT is a quality problem and stays
-- in quarantine). ref_cuit holds, for each of them, whether its check digit is right; it is
-- computed by lake.cuit, the same module the quality layer uses. One finding per member and
-- CUIT in the member list, and one per member and CUIT on input invoices, with every row
-- where that CUIT appears.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-06'),
padron AS (
    SELECT
        a.cooperativa_id, a.asociado_id, a.cuit,
        min(a.periodo_declarado) AS periodo,
        list(a._linaje ORDER BY a.periodo_declarado, a._source_file, a._source_row) AS linaje
    FROM silver_asociados a
    GROUP BY a.cooperativa_id, a.asociado_id, a.cuit
),
facturas AS (
    SELECT
        v.cooperativa_id, v.asociado_id, v.cuit,
        min(v.periodo_declarado) AS periodo,
        count(DISTINCT (v._source_file, v._source_sheet, v._source_row)) AS cantidad,
        sum(v.importe) AS importe,
        list(v._linaje ORDER BY v.fecha, v._source_file, v._source_row, v.item) AS linaje
    FROM silver_ventas_insumos v
    GROUP BY v.cooperativa_id, v.asociado_id, v.cuit
),
casos AS (
    SELECT *, 'en el padrón de asociados' AS donde, NULL AS importe FROM padron
    UNION ALL BY NAME
    SELECT
        cooperativa_id, asociado_id, cuit, periodo, linaje,
        'en ' || cantidad || CASE WHEN cantidad = 1 THEN ' factura' ELSE ' facturas' END
            || ' de insumos' AS donde,
        importe
    FROM facturas
)
SELECT
    'AUD-06' AS codigo_prueba,
    c.cooperativa_id,
    c.periodo,
    p.severidad,
    'CUIT ' || fmt_cuit(c.cuit) || ' del asociado ' || c.asociado_id || ', informado '
        || c.donde || ', con dígito verificador inválido ('
        || CASE WHEN k.digito_esperado IS NULL
            THEN 'ningún dígito es válido para esos diez primeros dígitos'
            ELSE 'corresponde ' || k.digito_esperado
        END || ')' AS descripcion,
    c.importe AS monto_ars,
    NULL AS kg_involucrados,
    c.linaje
FROM casos c
CROSS JOIN p
JOIN ref_cuit k ON k.cuit = c.cuit
WHERE NOT k.valido
