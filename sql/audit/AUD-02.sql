-- AUD-02 · Liquidado sin respaldo (docs/PRUEBAS-DE-AUDITORIA.md).
-- Per member, grain and campaign (gold posicion_asociado): a finding when the liquidated
-- kilos exceed the net kilos received by more than AUD-02.tolerancia_kg. It carries every
-- reception and liquidation of the combination.
-- monto_ars: the excess valued at the mean price of those liquidations.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-02')
SELECT
    'AUD-02' AS codigo_prueba,
    a.cooperativa_id,
    a.ultimo_periodo_liquidado AS periodo,
    p.severidad,
    'Asociado ' || a.asociado_id || ', ' || grano_label(a.grano) || ' ' || a.campania
        || ': liquidados ' || fmt_kg(a.kg_liquidados) || ' kg en '
        || plural(a.liquidaciones, 'liquidación', 'liquidaciones') || ' contra '
        || fmt_kg(a.kg_recibidos) || ' kg netos recibidos en '
        || plural(a.recepciones, 'recepción', 'recepciones') || ' (exceso '
        || fmt_kg(-a.saldo_kg) || ' kg)'
        AS descripcion,
    CASE WHEN a.kg_liquidados > 0
        THEN round(-a.saldo_kg * a.importe_liquidado / a.kg_liquidados, 2)
    END AS monto_ars,
    -a.saldo_kg AS kg_involucrados,
    a.linaje
FROM posicion_asociado a
CROSS JOIN p
WHERE a.kg_liquidados - a.kg_recibidos > p.tolerancia_kg
