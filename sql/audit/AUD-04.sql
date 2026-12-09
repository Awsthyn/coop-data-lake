-- AUD-04 · Precio fuera de rango (docs/PRUEBAS-DE-AUDITORIA.md).
-- Per liquidation: the weekly reference of its grain and currency on its date
-- (config/reference/rangos_precios.yaml, ILUSTRATIVO) +/- AUD-04.banda_pct %. A price outside
-- that band is a finding. A liquidation without currency is compared in
-- AUD-04.moneda_por_omision (supuesto del escenario) and the text says so. A grain or week
-- without reference is not judged.
-- monto_ars: |price - reference| * kilos / 1000 (only for prices in ARS).
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-04'),
liquidaciones AS (
    SELECT l.*, coalesce(l.moneda, p.moneda_por_omision) AS moneda_usada
    FROM silver_liquidaciones l
    CROSS JOIN p
)
SELECT
    'AUD-04' AS codigo_prueba,
    l.cooperativa_id,
    l.periodo_declarado AS periodo,
    p.severidad,
    'Liquidación ' || l.numero || ' del ' || fmt_fecha(l.fecha) || ', asociado '
        || l.asociado_id || ', ' || grano_label(l.grano) || ': precio '
        || fmt_ars(l.precio_tn) || '/t por ' || fmt_kg(l.kg) || ' kg; referencia de la semana '
        || fmt_ars(r.referencia) || '/t (banda ±' || fmt_num(p.banda_pct) || ' %: '
        || fmt_ars(r.referencia * (1 - p.banda_pct / 100)) || ' a '
        || fmt_ars(r.referencia * (1 + p.banda_pct / 100)) || '/t), '
        || CASE WHEN l.precio_tn > r.referencia THEN 'por encima' ELSE 'por debajo' END
        || ' de la referencia en ' || fmt_dec1(100.0 * abs(l.precio_tn - r.referencia) / r.referencia)
        || ' %'
        || CASE WHEN l.moneda IS NULL
            THEN ' (la liquidación no informa moneda: se tomó ' || p.moneda_por_omision || ')'
            ELSE ''
        END AS descripcion,
    CASE WHEN l.moneda_usada = 'ARS'
        THEN round(abs(l.precio_tn - r.referencia) * l.kg / 1000, 2)
    END AS monto_ars,
    l.kg AS kg_involucrados,
    [l._linaje] AS linaje
FROM liquidaciones l
CROSS JOIN p
JOIN ref_precio r
    ON r.grano = l.grano AND r.moneda = l.moneda_usada AND l.fecha BETWEEN r.desde AND r.hasta
WHERE l.precio_tn < r.referencia * (1 - p.banda_pct / 100)
    OR l.precio_tn > r.referencia * (1 + p.banda_pct / 100)
