-- posicion_asociado: grain position per member, grain and campaign.
--
--   kg_recibidos   = net kilos received (after shrink), from every reception
--   kg_liquidados  = kilos liquidated
--   saldo_kg       = kg_recibidos - kg_liquidados (negative: liquidated more than received)
-- A member with liquidations and no receptions (or the other way round) is still a row
-- (FULL OUTER JOIN), with 0 on the missing side. linaje lists every reception and
-- liquidation of the combination.
WITH recibido AS (
    SELECT
        cooperativa_id, asociado_id, grano, campania,
        sum(kg_netos) AS kg,
        count(*) AS filas,
        max(periodo_declarado) AS periodo,
        list(_linaje ORDER BY fecha, _source_file, _source_row) AS linaje
    FROM silver_recepciones
    GROUP BY cooperativa_id, asociado_id, grano, campania
),
liquidado AS (
    SELECT
        cooperativa_id, asociado_id, grano, campania,
        sum(kg) AS kg,
        sum(importe) AS importe,
        count(*) AS filas,
        max(periodo_declarado) AS periodo,
        list(_linaje ORDER BY fecha, _source_file, _source_row) AS linaje
    FROM silver_liquidaciones
    GROUP BY cooperativa_id, asociado_id, grano, campania
)
SELECT
    cooperativa_id,
    asociado_id,
    grano,
    campania,
    coalesce(r.kg, 0) AS kg_recibidos,
    coalesce(l.kg, 0) AS kg_liquidados,
    coalesce(r.kg, 0) - coalesce(l.kg, 0) AS saldo_kg,
    l.importe AS importe_liquidado,
    coalesce(r.filas, 0) AS recepciones,
    coalesce(l.filas, 0) AS liquidaciones,
    l.periodo AS ultimo_periodo_liquidado,
    greatest(r.periodo, l.periodo) AS ultimo_periodo,
    list_concat(coalesce(r.linaje, []), coalesce(l.linaje, [])) AS linaje
FROM recibido r
FULL OUTER JOIN liquidado l USING (cooperativa_id, asociado_id, grano, campania)
ORDER BY cooperativa_id, asociado_id, grano, campania
