-- AUD-01 · CTG duplicado (docs/PRUEBAS-DE-AUDITORIA.md).
-- Within a cooperative, receptions grouped by CTG: a CTG in more than one reception is a
-- finding with every reception that carries it. No tolerance.
-- kg_involucrados: kilos registered beyond the first reception of the CTG.
WITH p AS (SELECT * FROM audit_param WHERE codigo = 'AUD-01'),
repetidos AS (
    SELECT
        cooperativa_id,
        ctg,
        count(*) AS veces,
        max(periodo_declarado) AS periodo,
        sum(kg_netos) - first(kg_netos ORDER BY fecha, _source_file, _source_row) AS kg_de_mas,
        list(
            fmt_fecha(fecha) || ' (asociado ' || asociado_id || ', ' || fmt_planta(planta)
            || ', ' || fmt_kg(kg_netos) || ' kg netos)'
            ORDER BY fecha, _source_file, _source_row
        ) AS detalle,
        list(_linaje ORDER BY fecha, _source_file, _source_row) AS linaje
    FROM silver_recepciones
    GROUP BY cooperativa_id, ctg
    HAVING count(*) > 1
)
SELECT
    'AUD-01' AS codigo_prueba,
    r.cooperativa_id,
    r.periodo,
    p.severidad,
    'CTG ' || r.ctg || ' registrado ' || r.veces || ' veces: recepciones del '
        || array_to_string(r.detalle, ' y del ') AS descripcion,
    NULL AS monto_ars,
    r.kg_de_mas AS kg_involucrados,
    r.linaje
FROM repetidos r
CROSS JOIN p
