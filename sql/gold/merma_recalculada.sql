-- merma_recalculada: recorded shrink vs the shrink of the quality standard, per reception.
--
--   kg_carga         = kg_brutos - kg_tara (scale weight before shrink)
--   merma_norma_pct  = 0 when the moisture is at or below the grain's receipt tolerance;
--                      above it, drying shrink of the table row for the measured moisture
--                      plus the standard's handling shrink (config/reference/mermas_humedad.yaml)
--   merma_norma_kg   = kg_carga * merma_norma_pct / 100, rounded to the kilogram
--   diferencia_kg / diferencia_pp = recorded - standard, in kilos and percentage points
-- criterio says how the standard shrink was obtained:
--   dentro_de_recibo  moisture at or below the receipt tolerance (shrink 0)
--   tabla             a row of the table matches the moisture (rounded to 0.1, as measured)
--   fuera_de_tabla    moisture above the last row: the standard leaves it to agreement
--   sin_norma         no standard for that grain in config
-- In the last two cases there is no standard shrink and no difference.
SELECT
    r.cooperativa_id,
    r.periodo_declarado AS periodo,
    r.numero,
    r.fecha,
    r.ctg,
    r.asociado_id,
    r.planta,
    r.grano,
    r.humedad,
    r.kg_brutos - r.kg_tara AS kg_carga,
    r.merma_kg AS merma_registrada_kg,
    CASE WHEN kg_carga > 0 THEN 100.0 * r.merma_kg / kg_carga END AS merma_registrada_pct,
    t.humedad_recibo,
    CASE
        WHEN t.grano IS NULL THEN 'sin_norma'
        WHEN round(r.humedad, 1) <= t.humedad_recibo THEN 'dentro_de_recibo'
        WHEN m.humedad IS NULL THEN 'fuera_de_tabla'
        ELSE 'tabla'
    END AS criterio,
    CASE criterio WHEN 'tabla' THEN m.merma_secado_pct END AS merma_secado_pct,
    CASE criterio WHEN 'tabla' THEN t.manipuleo_pct END AS merma_manipuleo_pct,
    CASE criterio
        WHEN 'dentro_de_recibo' THEN CAST(0 AS DECIMAL(6, 2))
        WHEN 'tabla' THEN m.merma_secado_pct + t.manipuleo_pct
    END AS merma_norma_pct,
    CAST(round(CAST(kg_carga AS DECIMAL(18, 4)) * merma_norma_pct / 100, 0) AS BIGINT)
        AS merma_norma_kg,
    r.merma_kg - merma_norma_kg AS diferencia_kg,
    merma_registrada_pct - merma_norma_pct AS diferencia_pp,
    [r._linaje] AS linaje
FROM silver_recepciones r
LEFT JOIN ref_recibo t ON t.grano = r.grano
LEFT JOIN ref_merma m ON m.grano = r.grano AND m.humedad = round(r.humedad, 1)
ORDER BY r.cooperativa_id, r.fecha, r._source_file, r._source_row
