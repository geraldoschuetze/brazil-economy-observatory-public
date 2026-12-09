-- State ranking of PIX paid per inhabitant, latest complete month, LONG by
-- payer type (CPF/CNPJ) so the CPF/CNPJ filter slices the table and the map.
-- With no filter the charts SUM over both types (CPF + CNPJ per capita = total
-- per capita, since both divide by the same state population); a filter narrows
-- it to the chosen type. Physical columns stay lowercase/unquoted so dbt tests
-- and OpenMetadata's dbt connector can reference them (a quoted mixed-case
-- "Estado" makes OM reject the test case with `Invalid column name "Estado"`);
-- the friendly "Estado"/"Região" headers are restored as Superset column labels.
WITH ultimo AS (
    SELECT max(mes) AS mes
    FROM {{ ref('fct_pix_pessoa_mensal') }}
    WHERE mes < date_trunc('month', current_date)
)
SELECT estado,
       uf_iso,
       sigla_regiao,
       tipo_pessoa,
       mes,
       vl_pago,
       qt_pago,
       populacao,
       round((vl_pago / nullif(populacao, 0))::numeric, 2) AS vl_pago_per_capita,
       round((vl_pago / nullif(qt_pago, 0))::numeric, 2)   AS ticket_medio
FROM {{ ref('fct_pix_pessoa_mensal') }}
WHERE estado_ibge > 0
  AND mes = (SELECT mes FROM ultimo)
ORDER BY vl_pago_per_capita DESC
