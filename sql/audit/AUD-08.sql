-- AUD-08 · Diferencia de stock (docs/PRUEBAS-DE-AUDITORIA.md).
-- Per plant, grain and period (gold stock_conciliacion): a finding when the declared closing
-- stock differs from the theoretical one by more than AUD-08.tolerancia_pct % of the
-- theoretical stock AND by more than AUD-08.tolerancia_kg kilos. It carries both stock rows
-- and every reception and dispatch of the period.
-- kg_involucrados: |declared - theoretical|.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-08')
SELECT
    'AUD-08' AS codigo_prueba,
    s.cooperativa_id,
    s.periodo,
    p.severidad,
    fmt_planta(s.planta) || ', ' || grano_label(s.grano) || ', cierre del '
        || fmt_fecha(s.fecha_cierre) || ': stock declarado ' || fmt_kg(s.stock_declarado_kg)
        || ' kg contra teórico ' || fmt_kg(s.stock_teorico_kg) || ' kg (inicial '
        || fmt_kg(s.stock_inicial_kg) || ' kg al ' || fmt_fecha(s.fecha_desde) || ' + '
        || fmt_kg(s.recepciones_netas_kg) || ' kg recibidos en '
        || plural(s.recepciones, 'recepción', 'recepciones') || ' - '
        || fmt_kg(s.despachos_kg) || ' kg despachados en '
        || plural(s.despachos, 'despacho', 'despachos') || '); diferencia ' || fmt_signed_kg(s.diferencia_kg) || ' kg, '
        || fmt_signed_dec1(s.diferencia_pct) || ' %' AS descripcion,
    NULL AS monto_ars,
    abs(s.diferencia_kg) AS kg_involucrados,
    s.linaje
FROM stock_conciliacion s
CROSS JOIN p
WHERE abs(s.diferencia_pct) > p.tolerancia_pct
    AND abs(s.diferencia_kg) > p.tolerancia_kg
