-- Consolidated (net-of-fund-of-funds) industry net worth, month by month.
-- The daily CVM informe sums EVERY class's PL, double-counting the slice a
-- feeder holds in cotas of other funds. Here we subtract exactly that — the
-- value of cota holdings (CDA BLC_2) whose target fund is itself in the month's
-- PL universe — yielding an ANBIMA-comparable consolidated figure
-- (~R$10–11 tri vs the ~R$13 tri gross sum).
--
-- Only COMPLETE months are published. CVM keeps receiving a month's CDA filings
-- for weeks after it ends, so the newest month in the file holds a fraction of
-- the funds (e.g. ~7.9k of ~25.7k) — and summing that fraction plots the
-- industry "halving" at the right edge of the chart. A month is kept only when
-- its fund count reaches at least 90% of the highest count among the three
-- preceding months; a month still being filed simply shows up later, once it
-- crosses that bar.
WITH pl AS (
    SELECT anomes,
           sum(vl_patrim_liq) AS pl_bruto,
           count(*)           AS n_fundos
    FROM {{ ref('stg_cvm_cda_pl') }}
    GROUP BY anomes
),
pl_cobertura AS (
    SELECT pl.*,
           max(n_fundos) OVER (
               ORDER BY anomes ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING
           ) AS n_fundos_referencia
    FROM pl
),
universe AS (
    SELECT DISTINCT anomes, cnpj_digits
    FROM {{ ref('stg_cvm_cda_pl') }}
),
cotas AS (
    -- only cotas pointing AT a fund that is itself in the universe double-count
    SELECT c.anomes, sum(c.vl_mercado) AS vl_cotas_universo
    FROM {{ ref('stg_cvm_cda_cotas') }} c
    JOIN universe u
      ON u.anomes = c.anomes
     AND u.cnpj_digits = c.cnpj_investido_digits
    GROUP BY c.anomes
),
completos AS (
    SELECT pl.anomes,
           pl.pl_bruto,
           pl.n_fundos,
           coalesce(c.vl_cotas_universo, 0) AS vl_cotas_universo,
           coalesce(c.vl_cotas_universo, 0) / nullif(pl.pl_bruto, 0) AS razao_cotas
    FROM pl_cobertura pl
    LEFT JOIN cotas c USING (anomes)
    -- the first month has no reference yet (NULL) and is kept as-is
    WHERE pl.n_fundos_referencia IS NULL
       OR pl.n_fundos >= 0.9 * pl.n_fundos_referencia
),
-- The cotas file (CDA BLC_2) can be incomplete on its own while the PL file is
-- whole: 2026-03 and 2026-04 carry ~33k cota rows against ~127k in the months
-- around them. Subtracting half of the double counting inflates the consolidated
-- figure by ~R$ 2.8 tri — a jump that never happened. Cotas held inside the
-- universe are a stable ~40% of the gross PL, so a month whose ratio falls
-- below 75% of the highest ratio of the three preceding months gets a NULL
-- consolidated value (a gap in the chart) instead of a wrong one.
cotas_cobertura AS (
    SELECT completos.*,
           max(razao_cotas) OVER (
               ORDER BY anomes ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING
           ) AS razao_cotas_referencia
    FROM completos
)
SELECT to_date(anomes::text, 'YYYYMM') AS mes,
       anomes,
       round(pl_bruto, 2)              AS pl_bruto,
       round(vl_cotas_universo, 2)     AS vl_cotas_universo,
       CASE
           WHEN razao_cotas_referencia IS NULL
             OR razao_cotas >= 0.75 * razao_cotas_referencia
               THEN round(pl_bruto - vl_cotas_universo, 2)
       END                             AS pl_consolidado,
       n_fundos
FROM cotas_cobertura
ORDER BY anomes
