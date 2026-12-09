-- Formatting macros for the Spanish text of findings (Argentine style: 1.234.567 and 3,72).
-- They only format values; no domain value lives here.
CREATE OR REPLACE MACRO fmt_kg(x) AS replace(format('{:,}', CAST(round(x) AS BIGINT)), ',', '.');
CREATE OR REPLACE MACRO fmt_ars(x) AS '$ ' || fmt_kg(x);
CREATE OR REPLACE MACRO fmt_dec1(x) AS replace(printf('%.1f', CAST(x AS DOUBLE)), '.', ',');
CREATE OR REPLACE MACRO fmt_dec2(x) AS replace(printf('%.2f', CAST(x AS DOUBLE)), '.', ',');
CREATE OR REPLACE MACRO fmt_signed_dec1(x) AS CASE WHEN x > 0 THEN '+' ELSE '' END || fmt_dec1(x);
CREATE OR REPLACE MACRO fmt_signed_kg(x) AS CASE WHEN x > 0 THEN '+' ELSE '' END || fmt_kg(x);
CREATE OR REPLACE MACRO fmt_num(x) AS
    replace(rtrim(rtrim(printf('%.4f', CAST(x AS DOUBLE)), '0'), '.'), '.', ',');
CREATE OR REPLACE MACRO plural(n, one, many) AS
    CAST(n AS VARCHAR) || ' ' || CASE WHEN n = 1 THEN one ELSE many END;
CREATE OR REPLACE MACRO fmt_fecha(d) AS strftime(d, '%d/%m/%Y');
CREATE OR REPLACE MACRO fmt_cuit(c) AS c[1:2] || '-' || c[3:10] || '-' || c[11:11];
CREATE OR REPLACE MACRO fmt_planta(p) AS
    CASE WHEN lower(p) LIKE 'planta%' THEN p ELSE 'Planta ' || p END;
CREATE OR REPLACE MACRO fmt_comprobante(tipo, punto_venta) AS
    tipo || ' ' || lpad(CAST(punto_venta AS VARCHAR), 4, '0');
CREATE OR REPLACE MACRO fmt_numero(n) AS lpad(CAST(n AS VARCHAR), 8, '0');
CREATE OR REPLACE MACRO grano_label(g) AS
    coalesce((SELECT lower(r.nombre) FROM ref_grano r WHERE r.grano = g), g);

-- Stable finding id: the test code plus the sorted source rows (file, sheet, row) that explain
-- it. Batch ids are left out on purpose: re-ingesting the same files gives the same ids.
CREATE OR REPLACE MACRO finding_id(codigo, linaje) AS
    'H-' || left(sha256(
        codigo || chr(10) || array_to_string(list_sort(list_transform(
            linaje,
            lambda x: x._source_file || '|' || coalesce(x._source_sheet, '') || '|'
                || CAST(x._source_row AS VARCHAR)
        )), chr(10))
    ), 16);
