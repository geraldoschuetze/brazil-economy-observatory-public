"""Bootstrap the 'Economia Brasileira' dashboard on any Superset instance.

Dashboard-as-code, executed INSIDE the superset container with the app's own
ORM (the REST API path breaks when AUTH_ROLE_PUBLIC is set: JWT-authenticated
POSTs resolve the current user as anonymous and fail to assign ownership).
Target: Superset 6.1.0 (see docker-compose.yml). When upgrading Superset,
re-verify the anonymous Public permission set below (security finding M1).

The dashboard is organised by QUESTION, one tab each ("A inflação está dentro
da meta?"), instead of by data source. Every tab opens with the question and a
one-line answer computed from the data, followed by the charts that support it.

Usage:
    docker compose exec -T \
      -e ADMIN_USERNAME=admin -e BRAZIL_ECONOMY_DB_PASSWORD=... \
      superset python - < superset/bootstrap_dashboard.py
"""

from __future__ import annotations

import json
import os

DB_NAME = "brazil_economy warehouse"
DATASETS = [
    "fct_indicadores_macro",
    "fct_pix_uf_mensal",
    "fct_pix_pessoa_mensal",
    "fct_fundos_diario",
    "fct_pix_projecao",
    "fct_fundos_selic_mensal",
    "fct_inflacao_drivers_mensal",
    "fct_ipca_aberturas",
    "fct_focus_ipca_mensal",
    "fct_fundos_classe_mensal",
    "fct_fundos_vs_cdi",
    "fct_fundos_cdi_classe_mensal",
    "fct_fundos_top_cdi",
    "fct_pix_per_capita_rank",
    "fct_fiscal_mensal",
    "fct_taylor_mensal",
    "fct_fundos_pl_consolidado_mensal",
]

# Friendly column headers as Superset column labels (verbose_name), applied after
# each dataset syncs its columns. This lets marts keep lowercase/unquoted physical
# names — which dbt tests and OpenMetadata's dbt connector require — while tables
# still render nice headers. (fct_pix_per_capita_rank used quoted "Estado"/"Região"
# aliases before; that broke the OM test-case sync with `Invalid column name`.)
COLUMN_LABELS = {
    "fct_pix_per_capita_rank": {"estado": "Estado", "sigla_regiao": "Região"},
    "fct_pix_uf_mensal": {"estado": "Estado", "sigla_regiao": "Região"},
    "vw_pix_per_capita_top10": {"estado": "Estado", "regiao_nome": "Região"},
}
DASH_TITLE = "Economia Brasileira"
DASH_SLUG = "visao-geral"  # stable URL — title is the friendly name

# Dashboard CSS. Three things Superset has no setting for:
# 1) the tab bar as a navigation surface that stays visible while scrolling;
# 2) the DARK BAND behind the headline numbers of the first tab — the only row
#    whose background is "white" in the layout, which is the hook used here;
# 3) the question/answer blocks: table charts laid out as running text, written
#    straight on the page (see text_block()).
DASHBOARD_CSS = """
/* fundo geral do dashboard */
.dashboard .dashboard-content,
.dashboard-grid,
.grid-content { background-color: #F9F9F9; }
.dashboard-component-tabs,
.dashboard-component-tabs .ant-tabs-content-holder { background-color: #F9F9F9 !important; }

/* === Barra de abas === */
.dashboard-component-tabs .ant-tabs-nav {
  background-color: #FFFFFF;
  border: 1px solid #E7E7E7;
  border-radius: 8px;
  padding: 0 12px;
  margin: 6px 0 18px 0;
  /* Sempre visível: a barra gruda logo abaixo do cabeçalho do dashboard (título
     + filtros), que o Superset já mantém fixo com 121px de altura. O anel de
     8px na cor do fundo cobre a fresta entre as duas barras, para os gráficos
     não aparecerem por trás ao rolar. */
  position: sticky !important;
  top: 127px; /* 121px do cabeçalho + 6px de respiro (coberto pelo anel) */
  z-index: 20;
  box-shadow: 0 0 0 8px #F9F9F9, 0 12px 16px -10px rgba(25,25,25,.16);
}
.dashboard-component-tabs .ant-tabs-nav::before { border-bottom: none !important; }
.dashboard-component-tabs .ant-tabs-tab {
  padding: 12px 6px !important;
  margin: 0 10px !important;
}
.dashboard-component-tabs .ant-tabs-tab .ant-tabs-tab-btn {
  color: #666666 !important;
  font-weight: 500 !important;
  font-size: 15px !important;
}
.dashboard-component-tabs .ant-tabs-tab.ant-tabs-tab-active .ant-tabs-tab-btn { color: #191919 !important; }
.dashboard-component-tabs .ant-tabs-ink-bar { background-color: #257DE0 !important; height: 2px !important; }

/* === Cada gráfico como um cartão === */
.dashboard-component-chart-holder {
  background-color: #FFFFFF !important;
  border: 1px solid #E7E7E7 !important;
  border-radius: 8px !important;
  box-shadow: none !important;
}
.header-title, .editable-title { color: #191919 !important; }

/* === Faixa escura dos números do topo (a única linha "branca" do layout) ===
   Os seis números ficam direto sobre a faixa, sem cartão próprio. A linha não
   ganha padding: a largura dos filhos é fixada pelo grid e a faixa estouraria. */
.grid-row.background--white {
  background-color: #191919 !important;
  border-radius: 12px;
}
.grid-row.background--white .dashboard-component-chart-holder {
  background-color: transparent !important;
  border-color: transparent !important;
}
/* Logado, o título é um LINK para o Explore (<a>), com cor própria: sem a regra
   do link o título ficava escuro sobre a faixa escura — só o visitante anônimo,
   que recebe um texto simples, conseguia ler. */
.grid-row.background--white .header-title,
.grid-row.background--white .editable-title,
.grid-row.background--white .editable-title a,
.grid-row.background--white .editable-title a:hover { color: #EFEFEF !important; }
/* uma linha só: um título que quebra empurra o número para fora da linha dos
   vizinhos */
.grid-row.background--white .header-title {
  font-size: 14px !important;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.grid-row.background--white .header-line { color: #FFFFFF !important; }
.grid-row.background--white .subheader-line,
.grid-row.background--white .subtitle-line,
.grid-row.background--white .kicker { color: #C9C9C9 !important; }
.grid-row.background--white .kicker { font-size: 12px !important; }
.grid-row.background--white .anticon { color: #C9C9C9 !important; }

/* === Pergunta e resposta: uma tabela (pergunta, resposta) lida como texto ===
   O texto vem de um dataset (vw_resumo), então é um gráfico de TABELA; aqui ele
   perde o cartão, o título, o cabeçalho e as bordas, e as duas células viram
   título e parágrafo. O cabeçalho escondido é só o da tabela "fixa" (thead sem
   tbody): a tabela de medição que o Superset desenha antes, invisível, precisa
   continuar com o seu. Os gráficos são reconhecidos pelo NOME ("Resposta — …" e
   "As seis perguntas"), que o Superset expõe em data-test-chart-name. */
.dashboard-component-chart-holder:has(.chart-slice[data-test-chart-name^="Resposta — "]),
.dashboard-component-chart-holder:has(.chart-slice[data-test-chart-name="As seis perguntas"]) {
  background-color: transparent !important;
  border-color: transparent !important;
  padding-top: 0 !important;
  padding-bottom: 0 !important;
}
.chart-slice:is([data-test-chart-name^="Resposta — "], [data-test-chart-name="As seis perguntas"]) [data-test="slice-header"],
.chart-slice:is([data-test-chart-name^="Resposta — "], [data-test-chart-name="As seis perguntas"]) div:has(> table > thead):not(:has(> table > tbody)) {
  display: none !important;
}
.chart-slice:is([data-test-chart-name^="Resposta — "], [data-test-chart-name="As seis perguntas"]) .superset-chart-table div,
.chart-slice:is([data-test-chart-name^="Resposta — "], [data-test-chart-name="As seis perguntas"]) :is(.dashboard-chart, .chart-container, .slice_container) {
  width: auto !important;
  height: auto !important;
  overflow: visible !important;
}
.chart-slice:is([data-test-chart-name^="Resposta — "], [data-test-chart-name="As seis perguntas"]) :is(table, tbody, tr, td) {
  display: block !important;
  width: auto !important;
  padding: 0 !important;
  border: none !important;
  background: transparent !important;
  white-space: normal !important;
  cursor: text !important;
}
/* abre a aba: a pergunta como título, a resposta em uma linha */
.chart-slice[data-test-chart-name^="Resposta — "] td:first-child {
  margin-bottom: 6px;
  font-size: 28px;
  line-height: 1.15;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: #191919;
}
.chart-slice[data-test-chart-name^="Resposta — "] td:last-child {
  font-size: 17px;
  line-height: 1.45;
  color: #333333;
}
/* aba "Hoje": as seis perguntas em colunas */
.chart-slice[data-test-chart-name="As seis perguntas"] tbody {
  display: grid !important;
  grid-template-columns: repeat(3, 1fr);
  gap: 24px 32px;
  padding-top: 8px !important;
}
@media (max-width: 900px) {
  .chart-slice[data-test-chart-name="As seis perguntas"] tbody { grid-template-columns: 1fr; }
}
.chart-slice[data-test-chart-name="As seis perguntas"] tr {
  border-top: 1px solid #C2C2C2 !important;
  padding-top: 16px !important;
}
.chart-slice[data-test-chart-name="As seis perguntas"] td:first-child {
  margin-bottom: 4px;
  font-size: 16px;
  font-weight: 600;
  color: #191919;
}
.chart-slice[data-test-chart-name="As seis perguntas"] td:last-child {
  font-size: 15px;
  line-height: 1.5;
  color: #333333;
}
""".strip()


def _br(expression: str, places: int, trim: bool = False) -> str:
    # a number written the Brazilian way inside SQL text: 4.44 -> '4,44'.
    # trim: drop trailing zeros — a rate set in quarter points reads "14" or
    # "13,75", never "14,00".
    text = f"round(({expression})::numeric, {places})::text"
    if trim:
        text = f"rtrim(rtrim({text}, '0'), '.')"
    return f"replace({text}, '.', ',')"


# "De onde vêm os dados": one row per source with the latest date it holds,
# re-queried on every load (a virtual dataset, so it never goes stale).
FRESHNESS_SQL = """
SELECT 1 AS ordem, 'BACEN · SGS' AS "Fonte",
       'Selic, IPCA em 12 meses, meta de inflação, dívida e resultado primário' AS "O que traz",
       'diária e mensal' AS "Frequência",
       to_char(MAX(obs_date), 'DD/MM/YYYY') AS "Dado mais recente",
       '<a href="https://dadosabertos.bcb.gov.br/dataset?q=sgs" target="_blank" rel="noopener">abrir ↗</a>' AS "Origem"
  FROM marts.fct_indicadores_macro
 WHERE selic_meta IS NOT NULL
UNION ALL
SELECT 2, 'BACEN · PTAX', 'Cotação oficial do dólar e do euro', 'diária',
       to_char(MAX(obs_date), 'DD/MM/YYYY'),
       '<a href="https://dadosabertos.bcb.gov.br/dataset/dolar-americano-usd-todos-os-boletins-diarios" target="_blank" rel="noopener">abrir ↗</a>'
  FROM marts.fct_indicadores_macro
 WHERE usd_brl IS NOT NULL
UNION ALL
SELECT 3, 'BACEN · Focus', 'Expectativas do mercado para a inflação', 'mensal',
       to_char(MAX(mes), 'MM/YYYY'),
       '<a href="https://dadosabertos.bcb.gov.br/dataset/expectativas-mercado" target="_blank" rel="noopener">abrir ↗</a>'
  FROM marts.fct_focus_ipca_mensal
UNION ALL
SELECT 4, 'BACEN · PIX', 'Valor e quantidade de transações por estado e tipo de pagador', 'mensal',
       to_char(MAX(mes), 'MM/YYYY'),
       '<a href="https://dadosabertos.bcb.gov.br/dataset/pix" target="_blank" rel="noopener">abrir ↗</a>'
  FROM marts.fct_pix_uf_mensal
 WHERE mes < date_trunc('month', CURRENT_DATE)
UNION ALL
SELECT 5, 'IBGE', 'IPCA por grupo de gasto, desemprego e população', 'mensal',
       to_char(MAX(mes), 'MM/YYYY'),
       '<a href="https://sidra.ibge.gov.br/tabela/7060" target="_blank" rel="noopener">abrir ↗</a>'
  FROM marts.fct_ipca_aberturas
UNION ALL
SELECT 6, 'CVM', 'Informe diário, cadastro e carteiras dos fundos de investimento', 'diária e mensal',
       to_char(MAX(mes), 'MM/YYYY'),
       '<a href="https://dados.cvm.gov.br/dados/FI/DOC/INF_DIARIO/DADOS/" target="_blank" rel="noopener">abrir ↗</a>'
  FROM marts.fct_fundos_pl_consolidado_mensal
""".strip()

# PIX per inhabitant, PEOPLE ONLY, for the last closed month: the ten states
# where people pay the most by PIX. The mart's per-capita divides the whole
# volume by the population, and ~2/3 of that volume is paid by COMPANIES: São
# Paulo read "R$ 26.534 por habitante" in one month — arithmetically right, but
# nobody's PIX. Paid-by-CPF volume per inhabitant is the figure that answers
# "how much do people here use PIX".
# The top 10 is cut HERE, not by the chart's row limit: a table that hits its
# row limit shows a warning sign next to the title.
# No date and no tipo_pessoa column on purpose: no filter can blank the table.
PIX_PER_CAPITA_TOP_SQL = """
SELECT replace(replace(replace(initcap(u.estado), ' De ', ' de '), ' Do ', ' do '), ' Da ', ' da ') AS estado,
       initcap(u.regiao) AS regiao_nome,
       u.populacao,
       u.vl_pago_pf / NULLIF(u.populacao, 0) AS pix_pf_per_capita
FROM marts.fct_pix_uf_mensal u
WHERE u.estado_ibge > 0
  -- the ranking mart already resolves "last closed month"; reuse its choice
  AND u.mes = (SELECT max(mes) FROM marts.fct_pix_per_capita_rank)
ORDER BY pix_pf_per_capita DESC
LIMIT 10
""".strip()

# Who pays and where, in the LAST CLOSED MONTH: each group's SHARE of the value
# paid, for the two ranking charts. No date column on purpose: the "Período"
# filter cannot empty a snapshot.
_PIX_LAST_CLOSED_MONTH = (
    "(SELECT max(mes) FROM marts.fct_pix_pessoa_mensal"
    " WHERE mes < date_trunc('month', CURRENT_DATE))"
)

PIX_PAYER_LATEST_SQL = f"""
SELECT CASE WHEN tipo_pessoa = 'CNPJ (pessoa jurídica)' THEN 'Empresas (CNPJ)'
            ELSE 'Pessoas (CPF)' END AS pagador,
       SUM(vl_pago) / SUM(SUM(vl_pago)) OVER () AS fatia
FROM marts.fct_pix_pessoa_mensal
WHERE mes = {_PIX_LAST_CLOSED_MONTH}
GROUP BY 1
""".strip()

PIX_REGION_LATEST_SQL = f"""
SELECT initcap(regiao) AS regiao_nome,
       SUM(vl_pago) / SUM(SUM(vl_pago)) OVER () AS fatia
FROM marts.fct_pix_pessoa_mensal
WHERE mes = {_PIX_LAST_CLOSED_MONTH}
  -- the five regions only: BACEN's unattributed "não informado" is not one
  AND estado_ibge > 0
GROUP BY 1
""".strip()

# The exchange rate per MONTH (average quote) and its change against the same
# month a year earlier. The daily mart cannot give the 12-month change inline
# (it needs a lag over monthly rows), and "how much dearer is the dólar than a
# year ago" is the question a reader actually asks of an FX chart.
FX_MONTHLY_SQL = """
SELECT mes, usd_medio, eur_medio,
       usd_medio / NULLIF(lag(usd_medio, 12) OVER (ORDER BY mes), 0) - 1 AS usd_var_12m,
       eur_medio / NULLIF(lag(eur_medio, 12) OVER (ORDER BY mes), 0) - 1 AS eur_var_12m
FROM (
    SELECT date_trunc('month', obs_date)::date AS mes,
           AVG(usd_brl) AS usd_medio,
           AVG(eur_brl) AS eur_medio
    FROM marts.fct_indicadores_macro
    WHERE usd_brl IS NOT NULL
    GROUP BY 1
) mensal
""".strip()

# "Latest month" snapshots for the ranking charts. No date column on purpose: a
# snapshot must not react to the dashboard's "Período" filter.
IPCA_GROUPS_LATEST_SQL = """
SELECT grupo, var_12m
FROM marts.fct_ipca_aberturas
WHERE mes = (SELECT max(mes) FROM marts.fct_ipca_aberturas)
""".strip()

FUNDS_CDI_BY_CLASS_LATEST_SQL = """
SELECT classe, n_fundos, pct_acima_cdi
FROM marts.fct_fundos_cdi_classe_mensal
WHERE mes = (SELECT max(mes) FROM marts.fct_fundos_cdi_classe_mensal)
  -- FMP-FGTS: ~90 privatization funds that only take FGTS money in specific
  -- share offers. Nobody chooses between them and a fixed-income fund, and
  -- their "99% beat the CDI" bar dwarfed the classes people do invest in.
  AND classe <> 'FMP-FGTS'
""".strip()

# The one-line ANSWER under each tab's question, written by RULE from the latest
# data: a fixed sentence with the numbers filled in, and a CASE choosing the
# verdict ("Está", "Não"). No sentence here interprets the data beyond what its
# rule checks — that is what keeps the text true when the numbers change.
_PCT = "'%'"  # the percent sign, as a SQL string to concatenate
_MONTH_NAME = (
    "(ARRAY['janeiro','fevereiro','março','abril','maio','junho','julho','agosto',"
    "'setembro','outubro','novembro','dezembro'])[extract(month FROM mes)::int]"
)

SUMMARY_SQL = f"""
WITH macro AS (
    SELECT
        (SELECT selic_meta FROM marts.fct_indicadores_macro
          WHERE selic_meta IS NOT NULL ORDER BY obs_date DESC LIMIT 1) AS selic,
        (SELECT juro_real_12m FROM marts.fct_indicadores_macro
          WHERE juro_real_12m IS NOT NULL ORDER BY obs_date DESC LIMIT 1) AS juro_real,
        (SELECT juro_neutro FROM marts.fct_focus_ipca_mensal
          WHERE juro_neutro IS NOT NULL ORDER BY mes DESC LIMIT 1) AS juro_neutro,
        (SELECT usd_brl FROM marts.fct_indicadores_macro
          WHERE usd_brl IS NOT NULL ORDER BY obs_date DESC LIMIT 1) AS usd
),
precos AS (
    -- the IPCA from the same mart as the headline number (it can be a month
    -- ahead of the drivers mart); the target band from the drivers mart
    SELECT (SELECT ipca_12m FROM marts.fct_indicadores_macro
             WHERE ipca_12m IS NOT NULL ORDER BY obs_date DESC LIMIT 1) AS ipca,
           meta_inflacao AS meta, meta_teto AS teto, meta_piso AS piso
    FROM marts.fct_inflacao_drivers_mensal
    WHERE meta_teto IS NOT NULL
    ORDER BY mes DESC LIMIT 1
),
cambio AS (
    SELECT usd_var_12m AS var_12m
    FROM ({FX_MONTHLY_SQL}) mensal_12m
    WHERE usd_var_12m IS NOT NULL
    ORDER BY mes DESC LIMIT 1
),
fiscal AS (
    SELECT
        (SELECT divida_bruta_pib FROM marts.fct_fiscal_mensal
          WHERE divida_bruta_pib IS NOT NULL ORDER BY mes DESC LIMIT 1) AS divida,
        (SELECT resultado_primario_pib FROM marts.fct_fiscal_mensal
          WHERE resultado_primario_pib IS NOT NULL ORDER BY mes DESC LIMIT 1) AS primario
),
pix AS (
    SELECT {_MONTH_NAME} AS mes_nome,
           SUM(vl_pago) AS total,
           SUM(vl_pago) FILTER (WHERE tipo_pessoa = 'CNPJ (pessoa jurídica)')
               / NULLIF(SUM(vl_pago), 0) AS fatia_empresas
    FROM marts.fct_pix_pessoa_mensal
    WHERE mes = {_PIX_LAST_CLOSED_MONTH}
    GROUP BY mes
),
fundos AS (
    SELECT
        (SELECT pl_consolidado FROM marts.fct_fundos_pl_consolidado_mensal
          WHERE pl_consolidado IS NOT NULL ORDER BY mes DESC LIMIT 1) AS pl,
        (SELECT pct_acima_cdi FROM marts.fct_fundos_vs_cdi
          WHERE pct_acima_cdi IS NOT NULL ORDER BY mes DESC LIMIT 1) AS acima_cdi
)
SELECT 1 AS ordem, 'precos' AS tema, 'A inflação está dentro da meta?' AS pergunta,
       CASE
           WHEN ipca > teto THEN 'Não: ' || {_br("ipca", 2)} || {_PCT}
               || ' em 12 meses, acima do teto de ' || {_br("teto", 1)} || {_PCT} || '.'
           WHEN ipca < piso THEN 'Não: ' || {_br("ipca", 2)} || {_PCT}
               || ' em 12 meses, abaixo do piso de ' || {_br("piso", 1)} || {_PCT} || '.'
           WHEN ipca >= teto - 0.25 THEN 'Está, por pouco: ' || {_br("ipca", 2)} || {_PCT}
               || ' em 12 meses, para um teto de ' || {_br("teto", 1)} || {_PCT} || '.'
           ELSE 'Está: ' || {_br("ipca", 2)} || {_PCT} || ' em 12 meses, para uma meta de '
               || {_br("meta", 1)} || {_PCT} || ' e um teto de ' || {_br("teto", 1)} || {_PCT} || '.'
       END AS resposta
FROM precos
UNION ALL
SELECT 2, 'juros', 'Quanto custa o dinheiro?',
       -- dear or cheap AGAINST the neutral rate (the level that neither speeds
       -- up nor slows down the economy), with a one-point margin on each side
       CASE
           WHEN juro_real > juro_neutro + 1 THEN 'Caro: '
           WHEN juro_real < juro_neutro - 1 THEN 'Barato: '
           ELSE 'Perto do neutro: '
       END
       || 'Selic de ' || {_br("selic", 2, trim=True)} || {_PCT} || ' ao ano e juro real de '
       || {_br("juro_real", 1)} || {_PCT} || '.'
FROM macro
UNION ALL
SELECT 3, 'cambio', 'Quanto vale o real?',
       'Um dólar custa R$ ' || {_br("usd", 2)} || '; a média do mês está '
       || {_br("abs(var_12m) * 100", 1)} || {_PCT}
       || CASE WHEN var_12m < 0 THEN ' abaixo' ELSE ' acima' END || ' da de um ano antes.'
FROM macro, cambio
UNION ALL
SELECT 4, 'contas', 'As contas do governo fecham?',
       CASE
           WHEN primario < 0 THEN 'Não: déficit de ' || {_br("abs(primario)", 2)} || {_PCT}
               || ' do PIB em 12 meses e dívida de ' || {_br("divida", 1)} || {_PCT} || ' do PIB.'
           ELSE 'Sim: superávit de ' || {_br("primario", 2)} || {_PCT}
               || ' do PIB em 12 meses; a dívida é de ' || {_br("divida", 1)} || {_PCT} || ' do PIB.'
       END
FROM fiscal
UNION ALL
SELECT 5, 'pagamentos', 'Como o brasileiro paga?',
       'R$ ' || {_br("total / 1000000000000.0", 2)} || ' trilhões por PIX em ' || mes_nome || ', '
       || {_br("fatia_empresas * 100", 0)} || {_PCT} || ' pagos por empresas.'
FROM pix
UNION ALL
SELECT 6, 'investimentos', 'Onde o brasileiro investe?',
       'R$ ' || {_br("pl / 1000000000000.0", 2)} || ' trilhões em fundos; '
       || CASE WHEN acima_cdi < 50 THEN 'só ' ELSE '' END
       || {_br("acima_cdi", 0)} || {_PCT} || ' deles superam o CDI.'
FROM fundos
""".strip()

# virtual datasets of earlier layouts: deleted from Superset once no chart reads
# them, so every environment ends up with the same set
RETIRED_VIRTUAL_DATASETS = [
    "vw_pix_growth",
    "vw_pix_uf_ultimo_mes",
    "vw_fundos_industria",
]

# name -> SQL of every virtual dataset the bootstrap provisions
VIRTUAL_DATASETS = {
    "vw_freshness": FRESHNESS_SQL,
    "vw_resumo": SUMMARY_SQL,
    "vw_pix_per_capita_top10": PIX_PER_CAPITA_TOP_SQL,
    "vw_pix_pagador_ultimo": PIX_PAYER_LATEST_SQL,
    "vw_pix_regiao_ultimo": PIX_REGION_LATEST_SQL,
    "vw_cambio_mensal": FX_MONTHLY_SQL,
    "vw_ipca_grupos_ultimo": IPCA_GROUPS_LATEST_SQL,
    "vw_fundos_cdi_classe_ultimo": FUNDS_CDI_BY_CLASS_LATEST_SQL,
}

# Series colours, pinned by label (same concept -> same colour on every chart).
# Few on purpose: blue is "the thing being measured", orange a second series,
# red the unfavourable side of a bar around zero, grey a reference line.
# EVERY colour has contrast >= 3:1 (WCAG 1.4.11) against the light card
# (#FFFFFF) AND the dark one (#151B24), so no line disappears in either theme
# (test_every_series_color_contrasts_on_both_themes).
AZUL = "#257DE0"
LARANJA = "#D9601A"
VERMELHO = "#EC4647"
CINZA = "#6E7788"
CINZA_CLARO = "#8C93A0"

LABEL_COLORS = {
    # Preços
    "IPCA": AZUL,
    "Meta": CINZA,
    "Teto": CINZA_CLARO,
    "Piso": CINZA_CLARO,
    "Grupos de gasto": AZUL,
    "IPCA cheio": CINZA,
    # Juros
    "Selic": AZUL,
    "IPCA em 12 meses": LARANJA,
    "acima da meta": VERMELHO,
    "abaixo da meta": AZUL,
    # Câmbio
    "Dólar": AZUL,
    "Euro": LARANJA,
    "mais caro": VERMELHO,
    "mais barato": AZUL,
    # Contas públicas
    "Dívida bruta": AZUL,
    "superávit": AZUL,
    "déficit": VERMELHO,
    # Pagamentos
    "Volume pago": AZUL,
    "Fatia do valor": AZUL,
    # Investimentos
    "sem dupla contagem": AZUL,
    "bruto (soma da CVM)": CINZA,
    "entrou": AZUL,
    "saiu": VERMELHO,
    "Acima do CDI (%)": AZUL,
}


# Time formats. Month/day NAMES come out in Portuguese because superset_config.py
# sets D3_TIME_FORMAT (pt-BR locale); these are just the patterns.
FMT_MONTH = "%b/%y"  # x-axis ticks: "jan/26" (never the English "December")
FMT_MONTH_LONG = "%b/%Y"  # tooltips and KPI timestamps: "nov/2026"
FMT_DAY = "%d/%m/%Y"  # daily tooltips and KPI timestamps: "08/12/2026"

# d3 number formats. Separators follow D3_FORMAT in superset_config.py
# ("," decimal, "." thousands) and "$" renders as the "R$ " prefix.
# NEVER use SMART_NUMBER for money: its SI suffixes are English ("3.26T",
# "7.28B", "26.7k") and are not localizable — scale the metric in SQL instead
# (R$ trilhões / bilhões) and say the unit on the axis or in the title.
TRI = 1e12
BI = 1e9
MI = 1e6


def metric(column: str, agg: str = "AVG", label: str | None = None) -> dict:
    return {
        "expressionType": "SIMPLE",
        "column": {"column_name": column},
        "aggregate": agg,
        "label": label or column,
    }


def sql_metric(expression: str, label: str) -> dict:
    return {"expressionType": "SQL", "sqlExpression": expression, "label": label}


def scaled(column: str, divisor: float, label: str, agg: str = "SUM") -> dict:
    # a money/count metric expressed in a readable unit (trilhões, bilhões…).
    # The divisor is written as a DECIMAL literal ("1000000.0"): several columns
    # are integers (populacao, cotistas) and Postgres integer division would
    # silently truncate 46,2 milhões to "46,0".
    return sql_metric(f"{agg}({column}) / {divisor:.1f}", label)


def sql_filter(expression: str) -> dict:
    return {"clause": "WHERE", "expressionType": "SQL", "sqlExpression": expression}


def closed_months(x: str) -> dict:
    # Drop the still-running calendar month. The sources publish the current
    # month PARTIALLY (BACEN's PIX file on Dec 9 holds ~9 days of December), so a
    # monthly SUM plots the last bar at a fraction of the others — a fake
    # collapse at the right edge of every flow chart. Only closed months are
    # comparable.
    return sql_filter(f"{x} < date_trunc('month', CURRENT_DATE)")


def time_filter(subject: str, comparator: str = "No filter") -> dict:
    return {
        "clause": "WHERE",
        "expressionType": "SIMPLE",
        "operator": "TEMPORAL_RANGE",
        "subject": subject,
        "comparator": comparator,
    }


def big_number(
    col: str,
    sub: str,
    complete_months: bool = False,
    daily: bool = False,
    x: str = "obs_date",
    agg: str = "MAX",
    metric_override: dict | None = None,
    y_fmt: str = ",.2f",
    compare_lag: int | None = None,
    compare_suffix: str = "vs mês ant.",
    extra_filters: list[dict] | None = None,
    time_format: str | None = None,
) -> dict:
    # Big Number WITH a trendline (sparkline), the DATE the value refers to
    # (show_timestamp — "nov/2026", so "no mês" is never ambiguous) and an
    # optional delta vs an earlier bucket.
    # complete_months: drop the still-running current month (see closed_months).
    # daily: bucket by DAY instead of month, so the headline is the value in
    # effect on the latest day (e.g. the Selic after a mid-month Copom decision,
    # which a monthly MAX would miss — and a monthly MAX of a price shows the
    # month's PEAK, not the latest quote).
    # compare_lag: buckets back for the delta; 0 = no delta. The delta is always
    # a RELATIVE % change, which is meaningful for amounts and prices (PIX
    # volume, dólar) but misleading for rates: Selic 13,75 → 14,25 would read
    # "+3,6%" when the move is +0,5 p.p. Rate KPIs therefore pass compare_lag=0.
    # x defaults to obs_date (macro marts); PIX marts key on `mes` (SUM-based).
    filters = [time_filter(x)]
    if complete_months:
        filters.append(closed_months(x))
    filters.extend(extra_filters or [])
    return {
        "viz_type": "big_number",
        "metric": metric_override or metric(col, agg, sub),
        "x_axis": x,
        "time_grain_sqla": "P1D" if daily else "P1M",
        "adhoc_filters": filters,
        "compare_lag": compare_lag if compare_lag is not None else (30 if daily else 1),
        "compare_suffix": compare_suffix,
        "show_trend_line": True,
        # the sparkline's colour: a lighter blue, drawn over the dark band
        "color_picker": {"r": 51, "g": 140, "b": 237, "a": 1},
        "start_y_axis_at_zero": False,
        "header_font_size": 0.4,
        "subheader_font_size": 0.125,
        "subheader": sub,
        "y_axis_format": y_fmt,
        "show_timestamp": True,
        "time_format": time_format or (FMT_DAY if daily else FMT_MONTH_LONG),
    }


def axis_fmt(grain: str = "P1M", y_title: str | None = None) -> dict:
    # shared x/y axis presentation for every time-series chart: pt-BR tick and
    # tooltip dates, and (optionally) the unit written on the y axis.
    daily = grain == "P1D"
    out = {
        "x_axis_time_format": FMT_MONTH,
        "tooltipTimeFormat": FMT_DAY if daily else FMT_MONTH_LONG,
    }
    # Keep y titles SHORT (<= ~11 chars: "R$ trilhões", "% ao ano", "p.p."): the
    # title is centred over the axis line, so a longer one is clipped by the
    # card's left edge on half-width charts.
    if y_title:
        out.update(
            {
                "y_axis_title": y_title,
                "y_axis_title_position": "Top",
                "y_axis_title_margin": 30,
            }
        )
    return out


def line(
    x: str,
    metrics: list,
    grain: str = "P1D",
    y_fmt: str = ",.2~f",
    y_title: str | None = None,
    extra_filters: list[dict] | None = None,
    zoom_y: bool = False,
    time_range: str = "No filter",
) -> dict:
    # zoom_y: let the y axis start near the data instead of at zero. Right for
    # PRICES that move a few % around a high level (the dólar between R$ 4,80
    # and R$ 6,20 is a flat line on a 0–8 axis); wrong for amounts and rates,
    # where the distance to zero is the message — those keep the default.
    # time_range: the chart's own default window ("Last year"); the dashboard's
    # "Período" filter still overrides it when the reader picks a range.
    out = {
        "viz_type": "echarts_timeseries_line",
        "x_axis": x,
        "time_grain_sqla": grain,
        "metrics": metrics,
        "adhoc_filters": [time_filter(x, time_range), *(extra_filters or [])],
        "row_limit": 50000,
        "y_axis_format": y_fmt,
        "rich_tooltip": True,
        # one line is named by the chart's title; a legend is for telling apart
        "show_legend": len(metrics) > 1,
        "legendOrientation": "top",
        **axis_fmt(grain, y_title),
    }
    if zoom_y:
        out.update({"truncateYAxis": True, "y_axis_bounds": [None, None]})
    return out


def bars(
    x: str,
    metrics: list,
    y_fmt: str = ",.2~f",
    y_title: str | None = None,
    extra_filters: list[dict] | None = None,
) -> dict:
    # monthly bar chart. Flows (sums) should pass closed_months(x) in
    # extra_filters so the partial current month is dropped.
    return {
        "viz_type": "echarts_timeseries_bar",
        "x_axis": x,
        "time_grain_sqla": "P1M",
        "metrics": metrics,
        "adhoc_filters": [time_filter(x), *(extra_filters or [])],
        "row_limit": 10000,
        "y_axis_format": y_fmt,
        "rich_tooltip": True,
        "show_legend": False,
        "legendOrientation": "top",
        **axis_fmt("P1M", y_title),
    }


def signed_bars(
    x: str,
    expression: str,
    positive: str,
    negative: str,
    y_fmt: str = ",.2~f",
    y_title: str | None = None,
    extra_filters: list[dict] | None = None,
) -> dict:
    # monthly bars around zero in TWO colours: one series holds the months at or
    # above zero, the other the months below, stacked so both use the same slot.
    # Superset colours by series, not by value — a single series would paint a
    # surplus and a deficit the same blue and leave the reading to the axis.
    # expression: the aggregate to plot, e.g. "MAX(resultado_primario_pib)".
    out = bars(
        x,
        [
            sql_metric(f"CASE WHEN {expression} >= 0 THEN {expression} END", positive),
            sql_metric(f"CASE WHEN {expression} < 0 THEN {expression} END", negative),
        ],
        y_fmt=y_fmt,
        y_title=y_title,
        extra_filters=extra_filters,
    )
    out.update({"stack": True, "show_legend": True})
    return out


def ranking(
    category: str,
    column: str,
    label: str,
    fmt: str = ",.1f",
    bounds: list | None = None,
    reference: tuple[str, str] | None = None,
) -> dict:
    # horizontal bars, one per CATEGORY, largest on top, value written on each
    # bar. For "which one is bigger right now" questions, where a line per
    # category over time (6–13 overlapping lines) answered nothing at a glance.
    # bounds: fix the value axis (a share of funds runs 0–100, not 0–120).
    # reference: (category value, series label) — that one bar becomes a second
    # series, in the reference grey (the IPCA cheio among the spending groups).
    if reference:
        value, reference_label = reference
        metrics = [
            sql_metric(
                f"MAX(CASE WHEN {category} <> '{value}' THEN {column} END)", label
            ),
            sql_metric(
                f"MAX(CASE WHEN {category} = '{value}' THEN {column} END)",
                reference_label,
            ),
        ]
    else:
        metrics = [metric(column, "MAX", label)]
    out = {
        "viz_type": "echarts_timeseries_bar",
        "x_axis": category,
        "metrics": metrics,
        "orientation": "horizontal",
        "x_axis_sort": label,
        "x_axis_sort_asc": True,  # horizontal bars draw bottom-up: largest on top
        "adhoc_filters": [],
        "row_limit": 50,
        "y_axis_format": fmt,
        "show_value": True,
        "show_legend": bool(reference),
        "legendOrientation": "top",
        "rich_tooltip": True,
    }
    if reference:
        out["stack"] = True
    if bounds:
        out["y_axis_bounds"] = bounds
    return out


def text_block(tema: str | None = None) -> dict:
    # Text computed from data: the questions and their one-line answers, read
    # from vw_resumo. It is a TABLE chart (pergunta, resposta) that DASHBOARD
    # CSS lays out as running text — see text_css(). A Handlebars chart would be
    # the obvious tool, but it compiles its template with eval(), which the
    # Content-Security-Policy of this deployment (no 'unsafe-eval') blocks, and
    # the policy is not worth loosening for a paragraph.
    # tema: keep only that tab's row; None = all six (the "Hoje" tab).
    return {
        "viz_type": "table",
        "query_mode": "raw",
        "all_columns": ["pergunta", "resposta"],
        "order_by_cols": [json.dumps(["ordem", True])],
        "adhoc_filters": [sql_filter(f"tema = '{tema}'")] if tema else [],
        "row_limit": 20,
        "page_length": 0,
        "include_search": False,
        "show_cell_bars": False,
    }


# tab title -> the `tema` of its row in vw_resumo
TEMAS = {
    "Preços": "precos",
    "Juros": "juros",
    "Câmbio": "cambio",
    "Contas públicas": "contas",
    "Pagamentos": "pagamentos",
    "Investimentos": "investimentos",
}

# Every chart of the dashboard: (title, dataset, params). The title is what the
# reader sees on the card, so it carries the UNIT ("R$ trilhões", "% do PIB") —
# there is no caption under the charts. Charts are matched by title on every
# run: a renamed chart is created anew and the old one is pruned as an orphan.
CHARTS = [
    # ===== Hoje: the six headline numbers (dark band). Rates carry NO relative
    # delta — see big_number(): "+3,6%" on a rate reads as percentage points.
    # Titles are short enough not to wrap in a 1/6-width card. =====
    (
        "Selic (% a.a.)",
        "fct_indicadores_macro",
        big_number(
            "selic_meta", "juro básico do Banco Central", daily=True, compare_lag=0
        ),
    ),
    (
        "Inflação (% em 12m)",
        "fct_indicadores_macro",
        # the raw monthly print (not the forward-filled copy): the timestamp is
        # then the REFERENCE month of the latest published IPCA, and a monthly
        # MAX can no longer pick an older, higher print over the latest one.
        big_number(
            "ipca_12m",
            "IPCA, último mês divulgado",
            daily=True,
            compare_lag=0,
            extra_filters=[sql_filter("ipca_12m IS NOT NULL")],
            time_format=FMT_MONTH_LONG,
        ),
    ),
    (
        "Juro real (% a.a.)",
        "fct_indicadores_macro",
        big_number(
            "juro_real_12m",
            "a Selic, descontada a inflação",
            daily=True,
            compare_lag=0,
            extra_filters=[sql_filter("juro_real_12m IS NOT NULL")],
        ),
    ),
    (
        "Dólar (R$)",
        "fct_indicadores_macro",
        # latest business-day quote (weekends carry no PTAX), compared with ~21
        # trading days earlier. A monthly MAX showed the month's PEAK instead.
        big_number(
            "usd_brl",
            "cotação oficial (PTAX)",
            daily=True,
            compare_lag=21,
            compare_suffix="em 1 mês",
            extra_filters=[sql_filter("usd_brl IS NOT NULL")],
        ),
    ),
    (
        "Desemprego (%)",
        "fct_inflacao_drivers_mensal",
        big_number(
            "desemprego",
            "da força de trabalho",
            x="mes",
            y_fmt=",.1f",
            compare_lag=0,
            extra_filters=[sql_filter("desemprego IS NOT NULL")],
        ),
    ),
    (
        "Dívida (% do PIB)",
        "fct_fiscal_mensal",
        big_number(
            "divida_bruta_pib",
            "tudo o que o governo deve",
            x="mes",
            y_fmt=",.1f",
            compare_lag=0,
            extra_filters=[sql_filter("divida_bruta_pib IS NOT NULL")],
        ),
    ),
    # ===== the questions: all six on "Hoje", then one per tab =====
    (
        "As seis perguntas",
        "vw_resumo",
        text_block(),
    ),
    *[
        (
            f"Resposta — {tab}",
            "vw_resumo",
            text_block(tema),
        )
        for tab, tema in TEMAS.items()
    ],
    # ===== Preços =====
    (
        "Inflação em 12 meses e a meta (%)",
        "fct_inflacao_drivers_mensal",
        line(
            "mes",
            [
                metric("ipca_12m", "MAX", "IPCA"),
                metric("meta_inflacao", "MAX", "Meta"),
                metric("meta_teto", "MAX", "Teto"),
                metric("meta_piso", "MAX", "Piso"),
            ],
            grain="P1M",
        ),
    ),
    (
        "O que mais encareceu em 12 meses (%)",
        "vw_ipca_grupos_ultimo",
        # one bar per spending group, latest month, sorted; the IPCA itself is
        # the grey bar the others are read against
        ranking(
            "grupo",
            "var_12m",
            "Grupos de gasto",
            reference=("Índice geral", "IPCA cheio"),
        ),
    ),
    # ===== Juros =====
    (
        "Selic e inflação (% ao ano)",
        "fct_indicadores_macro",
        # the gap between the two lines IS the real interest rate
        line(
            "obs_date",
            [
                metric("selic_meta", "AVG", "Selic"),
                metric("ipca_12m_ff", "AVG", "IPCA em 12 meses"),
            ],
            grain="P1M",
        ),
    ),
    (
        "Inflação esperada para o ano seguinte menos a meta (p.p.)",
        "fct_focus_ipca_mensal",
        signed_bars("mes", "MAX(desancoragem)", "acima da meta", "abaixo da meta"),
    ),
    # ===== Câmbio =====
    (
        "Dólar e euro (R$, média do mês)",
        "fct_indicadores_macro",
        # MONTHLY average, y axis zoomed. Daily points made this unreadable:
        # weekends carry no quote, so the line broke into dashes, and on a 0–8
        # axis six years of moves looked like two flat lines.
        line(
            "obs_date",
            [
                metric("usd_brl", "AVG", "Dólar"),
                metric("eur_brl", "AVG", "Euro"),
            ],
            grain="P1M",
            zoom_y=True,
        ),
    ),
    (
        "Dólar em 12 meses (%)",
        "vw_cambio_mensal",
        # bars around zero: above = the dólar is dearer than a year before
        signed_bars(
            "mes",
            "AVG(usd_var_12m)",
            "mais caro",
            "mais barato",
            y_fmt=".0%",
            extra_filters=[sql_filter("usd_var_12m IS NOT NULL")],
        ),
    ),
    # ===== Contas públicas =====
    (
        "Dívida bruta (% do PIB)",
        "fct_fiscal_mensal",
        # debt/GDP moves between ~70 and ~90: zoom the axis
        line(
            "mes",
            [metric("divida_bruta_pib", "MAX", "Dívida bruta")],
            grain="P1M",
            zoom_y=True,
        ),
    ),
    (
        "Resultado primário em 12 meses (% do PIB)",
        "fct_fiscal_mensal",
        signed_bars("mes", "MAX(resultado_primario_pib)", "superávit", "déficit"),
    ),
    # ===== Pagamentos =====
    (
        "Volume de PIX por mês (R$ trilhões)",
        "fct_pix_pessoa_mensal",
        bars(
            "mes",
            [scaled("vl_pago", TRI, "Volume pago")],
            extra_filters=[closed_months("mes")],
        ),
    ),
    (
        "PIX das pessoas por habitante — 10 maiores (R$)",
        "vw_pix_per_capita_top10",
        {
            "viz_type": "table",
            "query_mode": "aggregate",
            # friendly headers come from the dataset's column labels
            # (verbose_name — see COLUMN_LABELS)
            "groupby": ["estado", "regiao_nome"],
            "metrics": [
                # one row per state in the dataset, so SUM/MAX just pass the
                # value through. PEOPLE only: it is what "per capita" means to
                # a reader (see PIX_PER_CAPITA_TOP_SQL).
                metric("pix_pf_per_capita", "SUM", "R$ por habitante"),
                scaled("populacao", MI, "População (mi)", "MAX"),
            ],
            "timeseries_limit_metric": metric(
                "pix_pf_per_capita", "SUM", "R$ por habitante"
            ),
            "order_desc": True,
            "row_limit": 50,  # the dataset already holds the top 10 only
            "page_length": 0,
            "include_search": False,
            "show_cell_bars": False,
            "adhoc_filters": [],
            "column_config": {
                "R$ por habitante": {"d3NumberFormat": ",.0f"},
                "População (mi)": {"d3NumberFormat": ",.1f"},
            },
        },
    ),
    (
        "Quem paga (% do valor)",
        "vw_pix_pagador_ultimo",
        # a share is read off a labelled bar; a single bar split into 100% put
        # each slice's figure on top of the NEXT slice (Superset writes stacked
        # values at the end of the segment), so 60% looked like the other group's
        ranking("pagador", "fatia", "Fatia do valor", fmt=".0%", bounds=[0, 1]),
    ),
    (
        "Em que região (% do valor)",
        "vw_pix_regiao_ultimo",
        ranking("regiao_nome", "fatia", "Fatia do valor", fmt=".0%", bounds=[0, 1]),
    ),
    # ===== Investimentos =====
    (
        "Patrimônio dos fundos (R$ trilhões)",
        "fct_fundos_pl_consolidado_mensal",
        # "sem dupla contagem" nets out the money of funds that invest in other
        # funds; the gross CVM sum counts it twice (~R$ 2 tri more)
        line(
            "mes",
            [
                scaled("pl_consolidado", TRI, "sem dupla contagem", "MAX"),
                scaled("pl_bruto", TRI, "bruto (soma da CVM)", "MAX"),
            ],
            grain="P1M",
        ),
    ),
    (
        "Captação líquida por mês (R$ bilhões)",
        "fct_fundos_selic_mensal",
        signed_bars(
            "mes",
            f"SUM(captacao_liquida) / {BI:.1f}",
            "entrou",
            "saiu",
            y_fmt=",.0f",
            extra_filters=[closed_months("mes")],
        ),
    ),
    (
        "Fundos que superam o CDI em 12 meses (%)",
        "fct_fundos_vs_cdi",
        line(
            "mes",
            [metric("pct_acima_cdi", "MAX", "Acima do CDI (%)")],
            grain="P1M",
        ),
    ),
    (
        "Quem supera o CDI, por tipo de fundo (%)",
        "vw_fundos_cdi_classe_ultimo",
        ranking(
            "classe", "pct_acima_cdi", "Acima do CDI (%)", fmt=",.0f", bounds=[0, 100]
        ),
    ),
    # ===== Fontes =====
    (
        "De onde vêm os dados",
        "vw_freshness",
        {
            "viz_type": "table",
            "query_mode": "raw",
            "all_columns": [
                "Fonte",
                "O que traz",
                "Frequência",
                "Dado mais recente",
                "Origem",
            ],
            "order_by_cols": [json.dumps(["ordem", True])],
            "allow_render_html": True,
            "adhoc_filters": [],
            "row_limit": 20,
            "page_length": 0,
            "include_search": False,
            "show_cell_bars": False,
        },
    ),
]

# What each chart shows, in plain language (key = chart title). Not printed
# under the charts any more — it becomes the chart's DESCRIPTION in Superset
# (the "i" next to the title) and in the OpenMetadata catalogue
# (scripts/om_descriptions.py keeps a copy; a test fails if they diverge).
CAPTIONS = {
    "Selic (% a.a.)": "Taxa básica de juros em vigor hoje (Selic), definida pelo Banco Central; é a referência de todo o crédito. Fonte: BACEN.",
    "Inflação (% em 12m)": "Inflação oficial (IPCA): quanto os preços subiram nos 12 meses até o último mês divulgado. Fonte: IBGE.",
    "Juro real (% a.a.)": "O juro que sobra depois de descontar a inflação — a Selic descontada do IPCA de 12 meses. Fonte: BACEN e IBGE.",
    "Dólar (R$)": "Quanto custa um dólar em reais (cotação oficial PTAX do último dia útil), comparado a um mês antes. Fonte: BACEN.",
    "Desemprego (%)": "Parcela da força de trabalho que procura emprego e não encontra, no último mês divulgado. Fonte: IBGE.",
    "Dívida (% do PIB)": "Dívida bruta do governo geral, em % do PIB, no último mês divulgado. Fonte: BACEN.",
    "As seis perguntas": "As seis perguntas do painel, cada uma com a resposta de uma linha escrita por regra a partir do dado mais recente. Fonte: BACEN, IBGE e CVM.",
    "Resposta — Preços": "A inflação de 12 meses comparada à meta, ao teto e ao piso: dentro ou fora da meta. Fonte: IBGE e BACEN.",
    "Resposta — Juros": "A Selic e o juro real, comparado ao juro neutro (o nível que nem acelera nem freia a economia). Fonte: BACEN.",
    "Resposta — Câmbio": "A cotação do dólar e quanto a média do mês mudou em relação ao mesmo mês do ano anterior. Fonte: BACEN.",
    "Resposta — Contas públicas": "O resultado primário em 12 meses (superávit ou déficit) e a dívida bruta, em % do PIB. Fonte: BACEN.",
    "Resposta — Pagamentos": "O volume pago por PIX no último mês fechado e a fatia paga por empresas. Fonte: BACEN.",
    "Resposta — Investimentos": "O patrimônio dos fundos, sem dupla contagem, e a fração deles que superou o CDI em 12 meses. Fonte: CVM e BACEN.",
    "Inflação em 12 meses e a meta (%)": "A inflação (IPCA em 12 meses) comparada à meta do governo e às margens de teto e piso: entre as duas, a inflação está dentro da meta. Fonte: IBGE e BACEN.",
    "O que mais encareceu em 12 meses (%)": "Quanto cada tipo de gasto subiu em 12 meses (último mês divulgado), do que mais encareceu ao que menos. A barra cinza é o IPCA cheio. Fonte: IBGE.",
    "Selic e inflação (% ao ano)": "A Selic e a inflação (IPCA em 12 meses), mês a mês: a distância entre as duas linhas é o juro real. Fonte: BACEN e IBGE.",
    "Inflação esperada para o ano seguinte menos a meta (p.p.)": "O quanto a inflação que o mercado espera para o ano seguinte se afasta da meta, em pontos percentuais: acima de zero, o mercado não acredita que a meta será cumprida. Fonte: BACEN (Focus).",
    "Dólar e euro (R$, média do mês)": "Quantos reais custam um dólar e um euro, na média de cada mês. O eixo não começa no zero, para as oscilações ficarem visíveis. Fonte: BACEN (PTAX).",
    "Dólar em 12 meses (%)": "A média do dólar em cada mês contra a do mesmo mês do ano anterior. Acima de zero, o dólar ficou mais caro (o real perdeu valor); abaixo, mais barato. Fonte: BACEN.",
    "Dívida bruta (% do PIB)": "Tudo o que o governo deve, em proporção do tamanho da economia (% do PIB). O eixo não começa no zero, para a trajetória aparecer. Fonte: BACEN.",
    "Resultado primário em 12 meses (% do PIB)": "Receitas menos despesas do governo central em 12 meses, sem contar os juros da dívida. Acima de zero = superávit (sobrou); abaixo = déficit (faltou). Fonte: BACEN.",
    "Volume de PIX por mês (R$ trilhões)": "Quanto dinheiro circulou por PIX a cada mês, em trilhões de reais (só meses já fechados). Fonte: BACEN.",
    "PIX das pessoas por habitante — 10 maiores (R$)": "Os dez estados em que as pessoas físicas mais pagam por PIX, por habitante, no último mês fechado. Não entram as empresas, que respondem pela maior parte do volume. Fonte: BACEN e IBGE.",
    "Quem paga (% do valor)": "Fatia do valor pago por PIX que vem de empresas (CNPJ) e de pessoas (CPF), no último mês fechado. Fonte: BACEN.",
    "Em que região (% do valor)": "Fatia de cada região no valor pago por PIX no último mês fechado (as cinco somam 100%). Fonte: BACEN.",
    "Patrimônio dos fundos (R$ trilhões)": "Tamanho da indústria de fundos: o valor sem dupla contagem (sem contar duas vezes o dinheiro de fundos que aplicam em outros fundos) e o valor bruto somado. A linha sem dupla contagem é interrompida nos meses em que a carteira de cotas da CVM está incompleta. Fonte: CVM.",
    "Captação líquida por mês (R$ bilhões)": "Aplicações menos resgates a cada mês, somando todos os fundos: acima de zero, entrou mais dinheiro do que saiu. Inclui fundos que aplicam em outros fundos, então parte do fluxo aparece mais de uma vez. Fonte: CVM.",
    "Fundos que superam o CDI em 12 meses (%)": "Que fração dos fundos rendeu mais que o CDI (referência da renda fixa) nos 12 meses anteriores, mês a mês. Fonte: CVM e BACEN.",
    "Quem supera o CDI, por tipo de fundo (%)": "Dos fundos de cada tipo, que fração rendeu mais que o CDI em 12 meses (último mês disponível). Não inclui os FMP-FGTS, fundos de privatização que só recebem recursos do FGTS. Fonte: CVM e BACEN.",
    "De onde vêm os dados": "Cada fonte do painel, o que ela traz, até quando vai o dado mais recente e o link para os dados originais (BACEN, IBGE, CVM).",
}

# Heights are in Superset grid units (1u ≈ 8px); widths in twelfths of the page.
KPI = (2, 30)  # six across
ANSWER = (12, 10)  # the question + one-line answer that opens a tab
HALF = (6, 44)  # two charts per row

# The dashboard, tab by tab:
#   ("tab", title)   opens a tab;
#   ("band", cells)  the dark band of headline numbers;
#   ("row", cells)   a row of charts.
# A cell is (chart title, width, height).
LAYOUT = [
    ("tab", "Hoje"),
    (
        "band",
        [
            ("Selic (% a.a.)", *KPI),
            ("Inflação (% em 12m)", *KPI),
            ("Juro real (% a.a.)", *KPI),
            ("Dólar (R$)", *KPI),
            ("Desemprego (%)", *KPI),
            ("Dívida (% do PIB)", *KPI),
        ],
    ),
    ("row", [("As seis perguntas", 12, 26)]),
    ("tab", "Preços"),
    ("row", [("Resposta — Preços", *ANSWER)]),
    (
        "row",
        [
            ("Inflação em 12 meses e a meta (%)", *HALF),
            ("O que mais encareceu em 12 meses (%)", *HALF),
        ],
    ),
    ("tab", "Juros"),
    ("row", [("Resposta — Juros", *ANSWER)]),
    (
        "row",
        [
            ("Selic e inflação (% ao ano)", *HALF),
            ("Inflação esperada para o ano seguinte menos a meta (p.p.)", *HALF),
        ],
    ),
    ("tab", "Câmbio"),
    ("row", [("Resposta — Câmbio", *ANSWER)]),
    (
        "row",
        [
            ("Dólar e euro (R$, média do mês)", *HALF),
            ("Dólar em 12 meses (%)", *HALF),
        ],
    ),
    ("tab", "Contas públicas"),
    ("row", [("Resposta — Contas públicas", *ANSWER)]),
    (
        "row",
        [
            ("Dívida bruta (% do PIB)", *HALF),
            ("Resultado primário em 12 meses (% do PIB)", *HALF),
        ],
    ),
    ("tab", "Pagamentos"),
    ("row", [("Resposta — Pagamentos", *ANSWER)]),
    (
        "row",
        [
            ("Volume de PIX por mês (R$ trilhões)", 6, 50),
            ("PIX das pessoas por habitante — 10 maiores (R$)", 6, 50),
        ],
    ),
    (
        "row",
        [
            ("Quem paga (% do valor)", 6, 28),
            ("Em que região (% do valor)", 6, 28),
        ],
    ),
    ("tab", "Investimentos"),
    ("row", [("Resposta — Investimentos", *ANSWER)]),
    (
        "row",
        [
            ("Patrimônio dos fundos (R$ trilhões)", *HALF),
            ("Captação líquida por mês (R$ bilhões)", *HALF),
        ],
    ),
    (
        "row",
        [
            ("Fundos que superam o CDI em 12 meses (%)", *HALF),
            ("Quem supera o CDI, por tipo de fundo (%)", *HALF),
        ],
    ),
    ("tab", "Fontes"),
    ("row", [("De onde vêm os dados", 12, 34)]),
]


def build_native_filters() -> list[dict]:
    """The dashboard's one interactive filter: a time range for every tab.

    The "latest month" charts (rankings, the state table, the answer
    texts) read snapshot datasets with no date column, so the filter narrows the
    time series and leaves the snapshots alone.
    """
    return [
        {
            "id": "NATIVE_FILTER-periodo",
            "name": "Período",
            "filterType": "filter_time",
            "type": "NATIVE_FILTER",
            "targets": [{}],
            "controlValues": {},
            "defaultDataMask": {"filterState": {}},
            "cascadeParentIds": [],
            "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
        }
    ]


def build_dashboard_metadata() -> dict:
    """The dashboard's json_metadata (filters, colors, filter-bar placement)."""
    return {
        "refresh_frequency": 0,
        # NO dashboard-level "color_scheme": Superset pushes it into every
        # chart's form data. Series colors do not need it: label_colors pins
        # them by name.
        "label_colors": LABEL_COLORS,
        "expanded_slices": {},
        # no cross-filtering: a click on a bar (or on the text blocks, which are
        # table charts) would silently filter the other charts of the tab
        "cross_filters_enabled": False,
        # filters across the TOP instead of the left rail (frees width)
        "filter_bar_orientation": "HORIZONTAL",
        "native_filter_configuration": build_native_filters(),
    }


def build_position(chart_ids: dict[str, int], chart_uuids: dict[str, str]) -> dict:
    """The dashboard's position_json: one TAB per ("tab", title), rows inside.

    chart_ids / chart_uuids are keyed by chart TITLE. A chart missing from them
    (its dataset is not in the warehouse yet) is skipped; a row left empty is
    not created.
    """
    tabs_id = "TABS-main"
    pos = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {
            "type": "GRID",
            "id": "GRID_ID",
            "children": [tabs_id],
            "parents": ["ROOT_ID"],
        },
        "HEADER_ID": {
            "id": "HEADER_ID",
            "type": "HEADER",
            "meta": {"text": DASH_TITLE},
        },
        tabs_id: {
            "type": "TABS",
            "id": tabs_id,
            "children": [],
            "parents": ["ROOT_ID", "GRID_ID"],
            "meta": {},
        },
    }
    tab_id = None
    for r, (kind, content) in enumerate(LAYOUT):
        if kind == "tab":
            tab_id = f"TAB-{r}"
            pos[tabs_id]["children"].append(tab_id)
            pos[tab_id] = {
                "type": "TAB",
                "id": tab_id,
                "children": [],
                "parents": ["ROOT_ID", "GRID_ID", tabs_id],
                "meta": {"text": content},
            }
            continue
        cells = [cell for cell in content if cell[0] in chart_ids]
        if not cells or tab_id is None:
            continue
        ancestry = ["ROOT_ID", "GRID_ID", tabs_id, tab_id]
        row_id = f"ROW-{r}"
        pos[tab_id]["children"].append(row_id)
        pos[row_id] = {
            "type": "ROW",
            "id": row_id,
            "children": [],
            "parents": ancestry,
            # the band is the ONLY "white" row: DASHBOARD_CSS paints it dark
            "meta": {
                "background": "BACKGROUND_WHITE"
                if kind == "band"
                else "BACKGROUND_TRANSPARENT"
            },
        }
        for name, width, height in cells:
            cid = f"CHART-{chart_ids[name]}"
            pos[row_id]["children"].append(cid)
            pos[cid] = {
                "type": "CHART",
                "id": cid,
                "children": [],
                "parents": ancestry + [row_id],
                "meta": {
                    "chartId": chart_ids[name],
                    "sliceName": name,
                    "width": width,
                    "height": height,
                    # the slice's REAL uuid — Superset reconciles layout<->slices
                    # by uuid; a random one makes it think the slices aren't placed
                    # and append a duplicate flat set (see the doubled-layout bug).
                    "uuid": chart_uuids[name],
                },
            }
    return pos


def main() -> None:
    from superset.app import create_app

    app = create_app()
    with app.app_context():
        from superset import db, security_manager as sm
        from superset.connectors.sqla.models import SqlaTable
        from superset.models.core import Database
        from superset.models.dashboard import Dashboard
        from superset.models.slice import Slice

        admin = sm.find_user(os.environ.get("ADMIN_USERNAME", "admin"))

        # Lock the anonymous Public role down to VIEW-ONLY-DASHBOARD. The config
        # no longer sets PUBLIC_ROLE_LIKE = "Gamma" (which copied a content
        # creator's whole permission set to anonymous visitors — including
        # can_write on charts/dashboards, the Charts/Datasets/Databases menus,
        # CSV export and SQL view). Instead we derive Public deterministically
        # from Gamma MINUS a denylist of write/menu/export/introspection perms,
        # plus all_datasource_access (the warehouse holds only public government
        # data). Rebuilt on every deploy, so it survives restarts.
        public = sm.find_role("Public")
        gamma = sm.find_role("Gamma")
        all_ds = sm.find_permission_view_menu(
            "all_datasource_access", "all_datasource_access"
        )
        if public is not None and gamma is not None:
            # permission names stripped from Public (no writing, no browsing the
            # internals, no export, no SQL/query introspection)
            deny = {
                "can_write",
                "can_add",
                "can_edit",
                "can_delete",
                "can_list",
                "can_show",
                "menu_access",
                "can_export",
                "can_csv",
                "can_export_streaming_csv",
                "can_export_as_example",
                "can_tag",
                "can_tags",
                "can_bulk_create",
                "can_view_query",
                "can_put_chart_customizations",
                "can_delete_embedded",
                "can_explore",
                "can_slice",
                "can_recent_activity",
                "can_userinfo",
                "resetmypassword",
                "can_this_form_get",
                "can_this_form_post",
            }
            # ...except these, which transient dashboard state needs to work:
            keep_write_views = {
                "DashboardFilterStateRestApi",
                "DashboardPermalinkRestApi",
                "ExploreFormDataRestApi",
                "ExplorePermalinkRestApi",
            }
            keep_menu_views = {"Dashboards", "Home"}

            # M1: belt-and-suspenders against version drift — besides the explicit
            # deny set above, drop ANY permission whose name looks write-like or
            # SQL-related, so a new/renamed mutating permission introduced by a
            # future Superset upgrade is NOT auto-granted to anonymous visitors.
            # (read perms are preserved; transient-state writes survive via the
            # keep sets.) The read-only DB role from H3 is the real backstop.
            danger_prefixes = (
                "can_write",
                "can_add",
                "can_edit",
                "can_delete",
                "can_save",
                "can_import",
                "can_export",
                "can_mulexport",
                "can_bulk",
                "can_csv",
            )

            def write_like(pname: str) -> bool:
                return pname.startswith(danger_prefixes) or "sql" in pname.lower()

            target = []
            for pvm in gamma.permissions:
                pname, vname = pvm.permission.name, pvm.view_menu.name
                if pname == "can_write" and vname in keep_write_views:
                    target.append(pvm)
                    continue
                if pname == "menu_access" and vname in keep_menu_views:
                    target.append(pvm)
                    continue
                if pname in deny or write_like(pname):
                    continue
                target.append(pvm)
            if all_ds is not None and all_ds not in target:
                target.append(all_ds)
            public.permissions = target
            db.session.flush()
            print(f"role Public hardened: {len(target)} perms (view-only)")

        # H3: prefer the least-privilege read-only role when its password is
        # provided (scripts/create_superset_reader.sh provisions it in the deploy);
        # otherwise fall back to the warehouse OWNER with a loud warning so the
        # deploy never breaks while the operator wires SUPERSET_READER_PASSWORD.
        reader_pw = os.environ.get("SUPERSET_READER_PASSWORD")
        if reader_pw:
            uri = (
                "postgresql+psycopg2://superset_reader:"
                f"{reader_pw}@postgres:5432/brazil_economy"
            )
        else:
            print(
                "WARNING: SUPERSET_READER_PASSWORD unset — Superset connects as the "
                "warehouse OWNER (brazil_economy). Set it to enable the read-only "
                "role (security finding H3)."
            )
            uri = (
                "postgresql+psycopg2://brazil_economy:"
                f"{os.environ['BRAZIL_ECONOMY_DB_PASSWORD']}@postgres:5432/brazil_economy"
            )
        database = (
            db.session.query(Database).filter_by(database_name=DB_NAME).one_or_none()
        )
        if database is None:
            database = Database(database_name=DB_NAME, sqlalchemy_uri=uri)
            db.session.add(database)
        else:
            database.sqlalchemy_uri = uri  # keep the connection in sync (idempotent)
        db.session.flush()
        print(f"database id={database.id}")

        from sqlalchemy.exc import NoSuchTableError

        datasets: dict[str, SqlaTable] = {}
        for table in DATASETS:
            ds = (
                db.session.query(SqlaTable)
                .filter_by(table_name=table, schema="marts", database_id=database.id)
                .one_or_none()
            )
            created = ds is None
            if created:
                ds = SqlaTable(table_name=table, schema="marts", database=database)
                db.session.add(ds)
                db.session.flush()
            try:
                # always resync columns: mart schemas evolve (new columns must
                # reach existing datasets, or charts fail with missing columns)
                ds.fetch_metadata()
            except NoSuchTableError:
                # fresh warehouse (DAGs not run yet): skip for now —
                # the next deploy provisions it once the table exists
                print(f"dataset {table}: table not in warehouse yet, skipping")
                if created:
                    db.session.delete(ds)
                    db.session.flush()
                continue
            # friendly headers without quoted SQL aliases: label the physical
            # columns via verbose_name (idempotent — only writes on change).
            labels = COLUMN_LABELS.get(table, {})
            for col in ds.columns:
                want = labels.get(col.column_name)
                if want and col.verbose_name != want:
                    col.verbose_name = want
            datasets[table] = ds
            print(f"dataset {table} id={ds.id}")

        # virtual datasets: SQL that a chart metric cannot express (Superset
        # blocks sub-queries in metric SQL), re-queried on every load.
        for table, sql in VIRTUAL_DATASETS.items():
            ds = (
                db.session.query(SqlaTable)
                .filter_by(table_name=table, database_id=database.id)
                .one_or_none()
            )
            if ds is None:
                ds = SqlaTable(table_name=table, database=database)
                db.session.add(ds)
            ds.sql = sql
            db.session.flush()
            try:
                ds.fetch_metadata()
            except Exception as exc:  # noqa: BLE001 — warehouse may be empty on first deploy
                print(f"dataset {table} skipped: {exc}")
                continue
            labels = COLUMN_LABELS.get(table, {})
            for col in ds.columns:
                want = labels.get(col.column_name)
                if want and col.verbose_name != want:
                    col.verbose_name = want
            datasets[table] = ds
            print(f"dataset {table} id={ds.id}")

        chart_ids: dict[str, int] = {}
        chart_uuids: dict[str, str] = {}
        slices: list[Slice] = []
        for name, table, params in CHARTS:
            if table not in datasets:
                print(f"chart '{name}': dataset unavailable, skipping")
                continue
            ds = datasets[table]
            full_params = json.dumps({**params, "datasource": f"{ds.id}__table"})
            slc = db.session.query(Slice).filter_by(slice_name=name).one_or_none()
            if slc is None:
                slc = Slice(
                    slice_name=name,
                    datasource_type="table",
                    datasource_id=ds.id,
                    viz_type=params["viz_type"],
                    params=full_params,
                    owners=[admin] if admin else [],
                )
                db.session.add(slc)
                db.session.flush()
                action = "created"
            else:
                # declarative mode: this file is the source of truth, so
                # promoting a chart change is just running the script again
                slc.viz_type = params["viz_type"]
                slc.params = full_params
                slc.datasource_id = ds.id
                action = "updated"
            # the plain-language explanation travels with the chart (the "i"
            # next to its title) instead of being printed under it
            slc.description = CAPTIONS.get(name)
            chart_ids[name] = slc.id
            chart_uuids[name] = str(slc.uuid)
            slices.append(slc)
            print(f"chart '{name}' id={slc.id} ({action})")

        if not slices:
            db.session.commit()
            print("warehouse empty — no charts to publish; dashboard deferred")
            return

        dash = db.session.query(Dashboard).filter_by(slug=DASH_SLUG).one_or_none()
        if dash is None:
            dash = Dashboard(dashboard_title=DASH_TITLE, slug=DASH_SLUG)
            db.session.add(dash)
        dash.dashboard_title = DASH_TITLE  # declarative: renames propagate
        dash.published = True
        dash.css = DASHBOARD_CSS  # declarative UX styling (tabs, band, text)
        dash.owners = [admin] if admin else []
        dash.slices = slices
        dash.position_json = json.dumps(build_position(chart_ids, chart_uuids))
        dash.json_metadata = json.dumps(build_dashboard_metadata())
        # Declarative ownership: this dashboard fully owns its charts. Any slice
        # no longer in the managed set and not attached to another dashboard is an
        # orphan — e.g. left behind by a rename, where the new name is created as a
        # fresh chart and the old one drops out of the layout. Prune it so the chart
        # list tracks the code on every env (no manual REMOVED_CHARTS bookkeeping).
        db.session.flush()
        managed = {s.id for s in slices}
        # L8: scope the prune to charts on THIS project's datasets only, so a
        # shared Superset instance never loses unrelated standalone charts.
        retired = [
            ds
            for ds in (
                db.session.query(SqlaTable)
                .filter_by(table_name=table, database_id=database.id)
                .one_or_none()
                for table in RETIRED_VIRTUAL_DATASETS
            )
            if ds is not None
        ]
        # ...including the retired virtual datasets: their charts are orphans too
        our_table_ids = {ds.id for ds in datasets.values()} | {ds.id for ds in retired}
        for orphan in db.session.query(Slice).all():
            if (
                orphan.id not in managed
                and not orphan.dashboards
                and orphan.datasource_id in our_table_ids
            ):
                print(f"chart '{orphan.slice_name}' id={orphan.id} pruned (orphan)")
                db.session.delete(orphan)
        db.session.flush()
        # a retired dataset goes away once nothing reads it any more
        for ds in retired:
            in_use = db.session.query(Slice).filter_by(datasource_id=ds.id).count()
            if in_use:
                print(f"dataset {ds.table_name} kept: {in_use} chart(s) still read it")
                continue
            print(f"dataset {ds.table_name} deleted (retired)")
            db.session.delete(ds)
        db.session.commit()
        print(f"dashboard id={dash.id} published -> /superset/dashboard/{DASH_SLUG}/")


if __name__ == "__main__":
    main()
