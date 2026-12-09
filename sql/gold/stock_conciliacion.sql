-- stock_conciliacion: stock reconciliation per cooperative, plant, grain and period.
--
-- Each declared stock is a closing. Its opening stock is the previous declared stock of the
-- same cooperative, plant and grain (LAG over fecha_cierre), so the closing of one period
-- chains into the opening of the next. The theoretical closing is
--   opening + net receptions - dispatches
-- counting the movements dated after the previous closing and up to this one.
--   diferencia_kg  = declared - theoretical
--   diferencia_pct = diferencia_kg / theoretical * 100
-- The first declared stock of each plant and grain has no opening (it only opens the chain)
-- and is not a row here. linaje lists every row that explains the line: the two stock rows,
-- the receptions and the dispatches.
WITH stock AS (
    SELECT
        s.*,
        LAG(s.kg) OVER w AS stock_inicial_kg,
        LAG(s.fecha_cierre) OVER w AS fecha_desde,
        LAG(s._linaje) OVER w AS linaje_inicial
    FROM silver_stock_declarado s
    WINDOW w AS (PARTITION BY s.cooperativa_id, s.planta, s.grano ORDER BY s.fecha_cierre)
),
cierres AS (
    SELECT * FROM stock WHERE stock_inicial_kg IS NOT NULL
),
recibido AS (
    SELECT c._linaje AS clave, sum(r.kg_netos) AS kg, count(*) AS filas, list(r._linaje) AS linaje
    FROM cierres c
    JOIN silver_recepciones r
        ON r.cooperativa_id = c.cooperativa_id AND r.planta = c.planta AND r.grano = c.grano
        AND r.fecha > c.fecha_desde AND r.fecha <= c.fecha_cierre
    GROUP BY c._linaje
),
despachado AS (
    SELECT c._linaje AS clave, sum(d.kg_netos) AS kg, count(*) AS filas, list(d._linaje) AS linaje
    FROM cierres c
    JOIN silver_despachos d
        ON d.cooperativa_id = c.cooperativa_id AND d.planta = c.planta AND d.grano = c.grano
        AND d.fecha > c.fecha_desde AND d.fecha <= c.fecha_cierre
    GROUP BY c._linaje
)
SELECT
    c.cooperativa_id,
    strftime(c.fecha_cierre, '%Y-%m') AS periodo,
    c.planta,
    c.grano,
    c.fecha_desde,
    c.fecha_cierre,
    c.stock_inicial_kg,
    coalesce(r.kg, 0) AS recepciones_netas_kg,
    coalesce(d.kg, 0) AS despachos_kg,
    c.stock_inicial_kg + coalesce(r.kg, 0) - coalesce(d.kg, 0) AS stock_teorico_kg,
    c.kg AS stock_declarado_kg,
    c.kg - stock_teorico_kg AS diferencia_kg,
    CASE WHEN stock_teorico_kg <> 0 THEN 100.0 * diferencia_kg / stock_teorico_kg END
        AS diferencia_pct,
    coalesce(r.filas, 0) AS recepciones,
    coalesce(d.filas, 0) AS despachos,
    list_concat(
        [c.linaje_inicial, c._linaje], coalesce(r.linaje, []), coalesce(d.linaje, [])
    ) AS linaje
FROM cierres c
LEFT JOIN recibido r ON r.clave = c._linaje
LEFT JOIN despachado d ON d.clave = c._linaje
ORDER BY c.cooperativa_id, c.planta, c.grano, c.fecha_cierre
