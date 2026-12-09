-- AUD-03 · Merma por humedad mal aplicada (docs/PRUEBAS-DE-AUDITORIA.md).
-- Per reception (gold merma_recalculada): a finding when the recorded shrink differs from
-- the standard's by more than AUD-03.tolerancia_pp percentage points AND by more than
-- AUD-03.tolerancia_kg kilos. Receptions without a standard shrink (moisture above the
-- table, grain without a standard) are not judged.
-- kg_involucrados: |recorded - standard| shrink in kilos.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-03')
SELECT
    'AUD-03' AS codigo_prueba,
    m.cooperativa_id,
    m.periodo,
    p.severidad,
    'Recepción del ' || fmt_fecha(m.fecha) || ', CTG ' || m.ctg || ', asociado '
        || m.asociado_id || ', ' || grano_label(m.grano) || ' con humedad '
        || fmt_dec1(m.humedad) || ' %: corresponde merma ' || fmt_dec2(m.merma_norma_pct)
        || ' % (' || fmt_kg(m.merma_norma_kg) || ' kg sobre ' || fmt_kg(m.kg_carga)
        || ' kg) y se registró ' || fmt_dec2(m.merma_registrada_pct) || ' % ('
        || fmt_kg(m.merma_registrada_kg) || ' kg)' AS descripcion,
    NULL AS monto_ars,
    abs(m.diferencia_kg) AS kg_involucrados,
    m.linaje
FROM merma_recalculada m
CROSS JOIN p
WHERE m.merma_norma_pct IS NOT NULL
    AND abs(m.diferencia_pp) > p.tolerancia_pp
    AND abs(m.diferencia_kg) > p.tolerancia_kg
