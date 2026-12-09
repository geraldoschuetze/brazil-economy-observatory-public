"""Tests for the declarative Superset dashboard (superset/bootstrap_dashboard.py).

The module only imports ``json``/``os`` at top level and guards ``main()`` with
``if __name__ == "__main__"``, so its pure parts (``CHARTS``, ``LAYOUT``,
``build_position``, the SQL of the virtual datasets, the CSS) import fine
without a running Superset. These tests encode the design of the dashboard:

* one tab per QUESTION ("A inflação está dentro da meta?"), not per data source;
* the first tab ("Hoje") opens with a dark band of six headline numbers and the
  six questions, each with its one-line answer;
* every other tab opens with its question and answer, then the charts;
* the answers are written by rule from the data (``vw_resumo``), and shown by
  TABLE charts styled as text — a Handlebars chart needs ``unsafe-eval``;
* no caption under the charts: the unit is in the title, the explanation is the
  chart's description.
"""

from __future__ import annotations

import importlib.util
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_MODULE = _ROOT / "superset" / "bootstrap_dashboard.py"


def _load():
    spec = importlib.util.spec_from_file_location("bootstrap_dashboard", _MODULE)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bd = _load()

NAMES = [name for name, _, _ in bd.CHARTS]
# fake ids/uuids for every chart, so build_position can run without a database
FAKE_IDS = {name: 1000 + i for i, name in enumerate(NAMES)}
FAKE_UUIDS = {name: f"uuid-{i}" for i, name in enumerate(NAMES)}

QUESTION_TABS = [
    "Preços",
    "Juros",
    "Câmbio",
    "Contas públicas",
    "Pagamentos",
    "Investimentos",
]

_TIMESERIES = {"echarts_timeseries_line", "echarts_timeseries_bar"}


def _chart(name: str) -> dict:
    matches = [params for chart, _, params in bd.CHARTS if chart == name]
    assert len(matches) == 1, f"expected exactly one chart named {name!r}"
    return matches[0]


def _dataset(name: str) -> str:
    return next(table for chart, table, _ in bd.CHARTS if chart == name)


def _tab_rows(title: str) -> list[tuple[str, list]]:
    """(kind, cells) of every row of the tab called ``title``."""
    rows, inside = [], False
    for kind, value in bd.LAYOUT:
        if kind == "tab":
            inside = value == title
        elif inside:
            rows.append((kind, value))
    return rows


def _is_ranking(params: dict) -> bool:
    return params.get("orientation") == "horizontal"


def _is_text(params: dict, table: str) -> bool:
    return table == "vw_resumo" and params["viz_type"] == "table"


def _filters(params: dict) -> list[str]:
    return [f.get("sqlExpression", "") for f in params.get("adhoc_filters", [])]


# --------------------------------------------------------------------------- #
# 1. The layout: one tab per question                                          #
# --------------------------------------------------------------------------- #


def test_tabs_follow_the_questions():
    tabs = [value for kind, value in bd.LAYOUT if kind == "tab"]
    assert tabs == ["Hoje", *QUESTION_TABS, "Fontes"]
    # every question tab has its row in the answers dataset
    assert list(bd.TEMAS) == QUESTION_TABS


def test_every_chart_is_placed_exactly_once():
    placed = [cell[0] for kind, value in bd.LAYOUT if kind != "tab" for cell in value]
    assert sorted(placed) == sorted(NAMES)
    assert len(NAMES) == len(set(NAMES)), "charts are matched by title: no repeats"


def test_today_opens_with_the_band_of_six_numbers_then_the_questions():
    rows = _tab_rows("Hoje")
    assert [kind for kind, _ in rows] == ["band", "row"]
    band, questions = rows[0][1], rows[1][1]
    assert len(band) == 6
    assert sum(width for _, width, _ in band) == 12, "six across, the full width"
    for name, _, _ in band:
        assert _chart(name)["viz_type"] == "big_number", name
    assert [name for name, _, _ in questions] == ["As seis perguntas"]
    # the band exists only there
    assert [kind for kind, _ in bd.LAYOUT].count("band") == 1


def test_every_question_tab_opens_with_its_answer_then_the_charts():
    for tab in QUESTION_TABS:
        rows = _tab_rows(tab)
        first = rows[0][1]
        assert [name for name, _, _ in first] == [f"Resposta — {tab}"], tab
        assert first[0][1] == 12, "the answer spans the page"
        assert _filters(_chart(f"Resposta — {tab}")) == [f"tema = '{bd.TEMAS[tab]}'"]
        charts = [cell for _, cells in rows[1:] for cell in cells]
        assert 2 <= len(charts) <= 4, f"{tab}: a few charts, not a wall"
        for _, cells in rows[1:]:
            assert sum(width for _, width, _ in cells) == 12, tab
            assert len({height for _, _, height in cells}) == 1, f"{tab}: same height"


def test_sources_tab_holds_the_origin_table():
    rows = _tab_rows("Fontes")
    assert [[name for name, _, _ in cells] for _, cells in rows] == [
        ["De onde vêm os dados"]
    ]
    sql = bd.FRESHNESS_SQL
    for source in ("SGS", "PTAX", "Focus", "PIX", "IBGE", "CVM"):
        assert source in sql, source


# --------------------------------------------------------------------------- #
# 2. build_position                                                            #
# --------------------------------------------------------------------------- #


def _children_of_type(pos: dict, node_id: str, kind: str) -> list[dict]:
    return [pos[c] for c in pos[node_id]["children"] if pos[c]["type"] == kind]


def test_build_position_makes_one_tab_per_layout_tab():
    pos = bd.build_position(FAKE_IDS, FAKE_UUIDS)
    # nothing pinned above the tabs: the grid holds only the tabs container
    assert pos["GRID_ID"]["children"] == ["TABS-main"]
    tabs = [pos[t]["meta"]["text"] for t in pos["TABS-main"]["children"]]
    assert tabs == ["Hoje", *QUESTION_TABS, "Fontes"]
    charts = [
        v for v in pos.values() if isinstance(v, dict) and v.get("type") == "CHART"
    ]
    assert sorted(c["meta"]["sliceName"] for c in charts) == sorted(NAMES)
    for chart in charts:
        name = chart["meta"]["sliceName"]
        assert chart["meta"]["chartId"] == FAKE_IDS[name]
        # Superset reconciles layout and slices by the slice's real uuid
        assert chart["meta"]["uuid"] == FAKE_UUIDS[name]


def test_only_the_band_row_is_white():
    # DASHBOARD_CSS paints the "white" row dark: it must be the band and only it
    pos = bd.build_position(FAKE_IDS, FAKE_UUIDS)
    white = [
        v
        for v in pos.values()
        if isinstance(v, dict)
        and v.get("type") == "ROW"
        and v["meta"]["background"] == "BACKGROUND_WHITE"
    ]
    assert len(white) == 1
    kpis = [pos[c]["meta"]["sliceName"] for c in white[0]["children"]]
    assert kpis == [name for name, _, _ in _tab_rows("Hoje")[0][1]]
    assert ".grid-row.background--white" in bd.DASHBOARD_CSS


def test_band_titles_are_light_for_logged_in_users_too():
    # logged in, Superset renders the chart title as a LINK to Explore, with its
    # own (dark) colour: the band's light text must reach the <a> as well
    css = bd.DASHBOARD_CSS
    assert ".grid-row.background--white .editable-title a," in css
    rule = css[css.index(".grid-row.background--white .header-title {") :]
    assert "white-space: nowrap" in rule[: rule.index("}")]
    # text on the band (#191919) keeps at least 4.5:1
    for color in ("#EFEFEF", "#FFFFFF", "#C9C9C9"):
        assert _contrast(color, "#191919") >= 4.5, color


def test_no_markdown_is_printed_on_the_dashboard():
    # no captions and no glossary: text on the page comes from data
    pos = bd.build_position(FAKE_IDS, FAKE_UUIDS)
    assert not [
        v for v in pos.values() if isinstance(v, dict) and v.get("type") == "MARKDOWN"
    ]


def test_a_chart_without_dataset_is_skipped_and_empty_rows_vanish():
    # fresh warehouse: charts whose dataset is missing are not in chart_ids
    ids = {"Selic (% a.a.)": 1}
    pos = bd.build_position(ids, {"Selic (% a.a.)": "u"})
    rows = [v for v in pos.values() if isinstance(v, dict) and v.get("type") == "ROW"]
    assert len(rows) == 1 and rows[0]["children"] == ["CHART-1"]
    # the tabs are all still there, most of them empty
    assert len(pos["TABS-main"]["children"]) == 8


# --------------------------------------------------------------------------- #
# 3. The answers: text written by rule from the data                           #
# --------------------------------------------------------------------------- #


def test_text_blocks_are_tables_over_the_answers_dataset():
    texts = [(n, p) for n, t, p in bd.CHARTS if _is_text(p, t)]
    assert sorted(n for n, _ in texts) == sorted(
        ["As seis perguntas", *(f"Resposta — {tab}" for tab in QUESTION_TABS)]
    )
    for name, params in texts:
        assert params["all_columns"] == ["pergunta", "resposta"], name
        assert params["page_length"] == 0 and params["include_search"] is False, name
    # all six, in order, on the first tab
    summary = _chart("As seis perguntas")
    assert summary["adhoc_filters"] == []
    assert summary["order_by_cols"] == ['["ordem", true]']


def test_no_chart_needs_unsafe_eval():
    # the Handlebars chart compiles its template with eval(), which the
    # deployment's Content-Security-Policy blocks: it renders an error instead
    assert not [n for n, _, p in bd.CHARTS if p["viz_type"] == "handlebars"]


def test_answers_dataset_has_one_rule_based_row_per_question():
    sql = bd.SUMMARY_SQL
    for tema in bd.TEMAS.values():
        assert f"'{tema}' AS tema" in sql or f", '{tema}'," in sql, tema
    for question in (
        "A inflação está dentro da meta?",
        "Quanto custa o dinheiro?",
        "Quanto vale o real?",
        "As contas do governo fecham?",
        "Como o brasileiro paga?",
        "Onde o brasileiro investe?",
    ):
        assert question in sql, question
    # the verdicts come from a rule on the data, never from a fixed sentence
    assert "WHEN ipca > teto THEN 'Não: '" in sql
    assert "WHEN ipca < piso THEN 'Não: '" in sql
    assert "WHEN juro_real > juro_neutro + 1 THEN 'Caro: '" in sql
    assert "WHEN primario < 0 THEN 'Não: déficit de '" in sql
    assert "CASE WHEN var_12m < 0 THEN ' abaixo' ELSE ' acima' END" in sql
    # flows are read from closed months only (the running month is partial)
    assert "date_trunc('month', CURRENT_DATE)" in sql


def test_numbers_inside_sentences_use_the_brazilian_decimal_comma():
    assert bd._br("x", 2) == "replace(round((x)::numeric, 2)::text, '.', ',')"
    # a rate set in quarter points reads "14", never "14,00"
    assert "rtrim(rtrim(" in bd._br("x", 2, trim=True)
    assert '_br("selic", 2, trim=True)' in _MODULE.read_text()


def test_text_blocks_are_styled_as_text_by_chart_name():
    css = bd.DASHBOARD_CSS
    # Superset exposes the chart title in data-test-chart-name: the CSS hooks on
    # it, so the same rules work on every environment (chart ids differ)
    assert '[data-test-chart-name^="Resposta — "]' in css
    assert '[data-test-chart-name="As seis perguntas"]' in css
    # the table header is hidden only on the sticky copy: hiding the header of
    # the invisible measuring table leaves the chart blank
    assert "div:has(> table > thead):not(:has(> table > tbody))" in css
    assert '[data-test="slice-header"]' in css


# --------------------------------------------------------------------------- #
# 4. Colours                                                                   #
# --------------------------------------------------------------------------- #

# card backgrounds the chart lines/bars are drawn on: white in light mode,
# slate in the documented dark variant. WCAG 2.1 SC 1.4.11 asks >= 3:1 for
# non-text graphics; a line the color of its background is invisible.
_LIGHT_BG = "#FFFFFF"
_DARK_BG = "#151B24"
_MIN_CONTRAST = 3.0


def _rel_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    chans = []
    for i in (0, 2, 4):
        c = int(h[i : i + 2], 16) / 255
        chans.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = chans
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(fg: str, bg: str) -> float:
    a, b = _rel_luminance(fg), _rel_luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def test_every_series_color_contrasts_on_both_themes():
    weak = []
    for label, color in bd.LABEL_COLORS.items():
        cl = _contrast(color, _LIGHT_BG)
        cd = _contrast(color, _DARK_BG)
        if cl < _MIN_CONTRAST or cd < _MIN_CONTRAST:
            weak.append(f"{label} {color}: light={cl:.2f} dark={cd:.2f}")
    assert not weak, "colors below 3:1 on a theme background:\n" + "\n".join(weak)


def test_the_palette_is_small_and_each_colour_has_one_job():
    assert set(bd.LABEL_COLORS.values()) == {
        bd.AZUL,
        bd.LARANJA,
        bd.VERMELHO,
        bd.CINZA,
        bd.CINZA_CLARO,
    }
    # reference lines are grey, quieter than the measured series
    for label in ("Meta", "Teto", "Piso", "IPCA cheio", "bruto (soma da CVM)"):
        assert bd.LABEL_COLORS[label] in (bd.CINZA, bd.CINZA_CLARO), label
    # red is only ever the unfavourable side of a bar around zero
    red = {k for k, v in bd.LABEL_COLORS.items() if v == bd.VERMELHO}
    assert red == {"acima da meta", "mais caro", "déficit", "saiu"}


def test_every_series_has_a_pinned_color():
    # renaming a series label silently drops its color (the palette is keyed by
    # label), so every label of a time series or ranking must be in the palette.
    missing = []
    for name, _, params in bd.CHARTS:
        if params["viz_type"] not in _TIMESERIES:
            continue
        for metric in params["metrics"]:
            if metric["label"] not in bd.LABEL_COLORS:
                missing.append(f"{name}: {metric['label']}")
    assert not missing, "series sem cor fixada:\n" + "\n".join(missing)


def test_dashboard_does_not_force_a_categorical_color_scheme():
    meta = bd.build_dashboard_metadata()
    assert "color_scheme" not in meta
    assert meta["label_colors"] is bd.LABEL_COLORS


# --------------------------------------------------------------------------- #
# 5. pt-BR presentation: numbers, dates, units                                 #
# --------------------------------------------------------------------------- #


def test_no_chart_uses_smart_number():
    # SMART_NUMBER abbreviates with ENGLISH suffixes ("3.26T", "7.28B", "26.7k")
    # that no locale setting translates. Money is scaled in SQL instead.
    offenders = [name for name, _, params in bd.CHARTS if "SMART_NUMBER" in str(params)]
    assert not offenders, f"SMART_NUMBER (sufixos em inglês) em: {offenders}"


def test_scaled_metric_divides_by_a_decimal_literal():
    # integer columns (populacao, cotistas) divided by an integer literal are
    # truncated by Postgres: 46,2 milhões became "46,0".
    expression = bd.scaled("populacao", bd.MI, "População (milhões)", "MAX")[
        "sqlExpression"
    ]
    assert expression == "MAX(populacao) / 1000000.0"


def test_time_series_use_the_ptbr_month_format():
    # an explicit pattern on every time axis — Superset's default "smart date"
    # printed the last tick as "December" / "Tue 08".
    for name, _, params in bd.CHARTS:
        if params["viz_type"] in _TIMESERIES and not _is_ranking(params):
            assert params.get("x_axis_time_format") == bd.FMT_MONTH, name
            assert params.get("tooltipTimeFormat") in (bd.FMT_DAY, bd.FMT_MONTH_LONG)


def test_chart_titles_say_the_unit():
    # there is no caption under the charts: the unit lives in the title
    for name, table, params in bd.CHARTS:
        if _is_text(params, table) or name == "De onde vêm os dados":
            continue
        assert "(" in name and name.rstrip().endswith(")"), f"sem unidade: {name!r}"


def test_y_axis_titles_are_short_enough_not_to_clip():
    for name, _, params in bd.CHARTS:
        title = params.get("y_axis_title")
        if title:
            assert len(title) <= 11, f"{name}: y title {title!r} is clipped on screen"


def test_single_line_charts_have_no_legend():
    # one line is named by the title; a legend is for telling series apart
    for name, _, params in bd.CHARTS:
        if params["viz_type"] == "echarts_timeseries_line":
            assert params["show_legend"] is (len(params["metrics"]) > 1), name


# --------------------------------------------------------------------------- #
# 6. Headline numbers, filters, tables                                         #
# --------------------------------------------------------------------------- #


def _kpis() -> list[tuple[str, dict]]:
    return [(n, p) for n, _, p in bd.CHARTS if p["viz_type"].startswith("big_number")]


def test_kpis_are_uniform_and_dated():
    kpis = _kpis()
    assert [name for name, _ in kpis] == [
        "Selic (% a.a.)",
        "Inflação (% em 12m)",
        "Juro real (% a.a.)",
        "Dólar (R$)",
        "Desemprego (%)",
        "Dívida (% do PIB)",
    ]
    for name, params in kpis:
        # same viz for all six: sparkline + the date the value refers to
        assert params["viz_type"] == "big_number", name
        assert params["show_trend_line"] is True, name
        assert params["show_timestamp"] is True, name
        # a title that wraps pushes the card's number out of line with the row
        assert len(name) <= 20, f"KPI title too long for a 1/6 card: {name!r}"


def test_rate_kpis_carry_no_relative_delta():
    # the Big Number delta is a relative % change; on a rate it reads as
    # percentage points (Selic 13,75 -> 14,25 would say "+3,6%").
    for name, params in _kpis():
        if name == "Dólar (R$)":
            assert params["compare_lag"] > 0, "a price keeps its change in a month"
        else:
            assert params["compare_lag"] == 0, name


def test_dollar_kpi_reads_the_latest_trading_day():
    params = _chart("Dólar (R$)")
    assert params["time_grain_sqla"] == "P1D", "monthly MAX showed the month's peak"
    assert "usd_brl IS NOT NULL" in _filters(params), "weekends carry no PTAX quote"


def test_inflation_kpi_and_its_answer_read_the_same_figure():
    # the headline number and the sentence under the question must not disagree
    assert _dataset("Inflação (% em 12m)") == "fct_indicadores_macro"
    assert "ipca_12m IS NOT NULL" in _filters(_chart("Inflação (% em 12m)"))
    precos = bd.SUMMARY_SQL.split("precos AS (")[1].split("),")[0]
    assert "SELECT ipca_12m FROM marts.fct_indicadores_macro" in precos


def test_the_only_filter_is_the_time_range():
    filters = bd.build_native_filters()
    assert [f["id"] for f in filters] == ["NATIVE_FILTER-periodo"]
    assert filters[0]["filterType"] == "filter_time"
    assert filters[0]["scope"]["rootPath"] == ["ROOT_ID"]
    meta = bd.build_dashboard_metadata()
    assert meta["filter_bar_orientation"] == "HORIZONTAL"
    # a click on a bar (or on a text block) must not filter the rest of the tab
    assert meta["cross_filters_enabled"] is False


def test_tables_show_every_row_without_pagination():
    for name in (
        "PIX das pessoas por habitante — 10 maiores (R$)",
        "De onde vêm os dados",
    ):
        params = _chart(name)
        assert params["page_length"] == 0, name
        assert params["include_search"] is False, name


def test_tab_bar_stays_visible_while_scrolling():
    css = bd.DASHBOARD_CSS
    rule = css[css.index(".dashboard-component-tabs .ant-tabs-nav {") :]
    rule = rule[: rule.index("}")]
    assert "position: sticky" in rule
    # right below Superset's own sticky dashboard header (121px tall)
    assert "top: 127px" in rule
    # a ring in the page colour hides the charts scrolling behind the gap
    assert "0 0 0 8px #F9F9F9" in rule


# --------------------------------------------------------------------------- #
# 7. Numbers that must mean what the title says                                #
# --------------------------------------------------------------------------- #


def test_every_chart_points_at_a_provisioned_dataset():
    known = set(bd.DATASETS) | set(bd.VIRTUAL_DATASETS)
    orphans = [name for name, table, _ in bd.CHARTS if table not in known]
    assert not orphans, f"charts sem dataset provisionado: {orphans}"


def test_retired_datasets_are_not_provisioned_any_more():
    assert not set(bd.RETIRED_VIRTUAL_DATASETS) & set(bd.VIRTUAL_DATASETS)
    used = {table for _, table, _ in bd.CHARTS}
    assert not set(bd.RETIRED_VIRTUAL_DATASETS) & used
    # and every virtual dataset still provisioned feeds a chart
    assert set(bd.VIRTUAL_DATASETS) <= used


def test_monthly_flow_charts_drop_the_running_month():
    # the sources publish the current month partially; a monthly SUM then draws
    # a fake collapse on the last bar. Every flow chart keeps closed months only.
    for name in (
        "Volume de PIX por mês (R$ trilhões)",
        "Captação líquida por mês (R$ bilhões)",
    ):
        assert "mes < date_trunc('month', CURRENT_DATE)" in _filters(_chart(name)), name
    for sql in (bd.PIX_PAYER_LATEST_SQL, bd.PIX_REGION_LATEST_SQL):
        assert "mes < date_trunc('month', CURRENT_DATE)" in sql


def test_per_capita_counts_people_not_companies():
    # companies pay ~2/3 of the PIX volume; dividing it by the population read
    # "R$ 26.534 por habitante" in São Paulo in one month. Per capita = CPF only.
    sql = bd.PIX_PER_CAPITA_TOP_SQL
    assert "vl_pago_pf / NULLIF(u.populacao, 0) AS pix_pf_per_capita" in sql
    assert "vl_pago_per_capita" not in sql and "tipo_pessoa" not in sql
    # the top 10 is cut in SQL: a table that hits its row limit shows a warning
    assert sql.rstrip().endswith("ORDER BY pix_pf_per_capita DESC\nLIMIT 10")
    name = "PIX das pessoas por habitante — 10 maiores (R$)"
    assert _dataset(name) == "vw_pix_per_capita_top10"
    assert _chart(name)["row_limit"] > 10


def test_regions_are_the_five_regions_in_title_case():
    sql = bd.PIX_REGION_LATEST_SQL
    assert "initcap(regiao) AS regiao_nome" in sql
    assert "estado_ibge > 0" in sql, "o balde 'não informado' não é região"


def test_fund_industry_is_not_read_from_the_per_type_mart():
    # fct_fundos_diario has one row per day PER FUND TYPE; CVM 175 moved funds
    # between types in 2025 and a chart over it drew the industry shrinking.
    assert not [n for n, t, _ in bd.CHARTS if t == "fct_fundos_diario"]
    params = _chart("Patrimônio dos fundos (R$ trilhões)")
    assert [m["label"] for m in params["metrics"]] == [
        "sem dupla contagem",
        "bruto (soma da CVM)",
    ]


def test_only_prices_and_the_debt_ratio_zoom_the_y_axis():
    # amounts and rates keep the zero baseline; zoom is for prices that move a
    # few % around a high level and for the debt ratio (70–90% of GDP)
    zoomed = sorted(n for n, _, p in bd.CHARTS if p.get("truncateYAxis"))
    assert zoomed == ["Dívida bruta (% do PIB)", "Dólar e euro (R$, média do mês)"]
    # the FX chart is a MONTHLY average: daily points broke at every weekend
    assert _chart("Dólar e euro (R$, média do mês)")["time_grain_sqla"] == "P1M"
    assert "lag(usd_medio, 12)" in bd.FX_MONTHLY_SQL


# --------------------------------------------------------------------------- #
# 8. One question per chart                                                    #
# --------------------------------------------------------------------------- #


def test_no_chart_puts_two_scales_on_one_reading():
    assert not [n for n, _, p in bd.CHARTS if p["viz_type"] == "mixed_timeseries"]


def test_line_charts_have_few_series():
    # more than four lines is a tangle, not a comparison
    for name, _, params in bd.CHARTS:
        if params["viz_type"] != "echarts_timeseries_line":
            continue
        assert len(params["metrics"]) <= 4, name
        assert not params.get("groupby"), f"{name}: uma linha por categoria"


def test_bars_around_zero_wear_two_colours():
    # Superset colours by series, not by value: the months above and below zero
    # are two stacked series, so a deficit is red and a surplus blue
    signed = {
        "Inflação esperada para o ano seguinte menos a meta (p.p.)": (
            "acima da meta",
            "abaixo da meta",
        ),
        "Dólar em 12 meses (%)": ("mais caro", "mais barato"),
        "Resultado primário em 12 meses (% do PIB)": ("superávit", "déficit"),
        "Captação líquida por mês (R$ bilhões)": ("entrou", "saiu"),
    }
    for name, labels in signed.items():
        params = _chart(name)
        assert params["viz_type"] == "echarts_timeseries_bar", name
        assert params["stack"] is True and params["show_legend"] is True, name
        positive, negative = params["metrics"]
        assert (positive["label"], negative["label"]) == labels, name
        assert ">= 0 THEN" in positive["sqlExpression"], name
        assert "< 0 THEN" in negative["sqlExpression"], name
    # the favourable side is not always the positive one
    assert bd.LABEL_COLORS["superávit"] == bd.AZUL
    assert bd.LABEL_COLORS["mais caro"] == bd.VERMELHO


def test_rankings_are_sorted_snapshots():
    # "which one is bigger now": horizontal bars, sorted, value on the bar, fed
    # by a latest-month dataset with NO date column (so the dashboard's Período
    # filter cannot empty them).
    rankings = [(n, t, p) for n, t, p in bd.CHARTS if _is_ranking(p)]
    assert sorted(n for n, _, _ in rankings) == [
        "Em que região (% do valor)",
        "O que mais encareceu em 12 meses (%)",
        "Quem paga (% do valor)",
        "Quem supera o CDI, por tipo de fundo (%)",
    ]
    for name, table, params in rankings:
        assert params["x_axis_sort"] == params["metrics"][0]["label"], name
        assert params["show_value"] is True, name
        assert params["adhoc_filters"] == [], name
        columns = bd.VIRTUAL_DATASETS[table].split("FROM")[0]
        assert " AS mes" not in columns and "mes," not in columns, f"{name}: sem data"
    # a share of the total runs 0–100%
    for name in ("Quem paga (% do valor)", "Em que região (% do valor)"):
        assert _chart(name)["y_axis_bounds"] == [0, 1], name
        assert _chart(name)["y_axis_format"] == ".0%", name
    funds = _chart("Quem supera o CDI, por tipo de fundo (%)")
    assert funds["y_axis_bounds"] == [0, 100]
    assert "classe <> 'FMP-FGTS'" in bd.FUNDS_CDI_BY_CLASS_LATEST_SQL


def test_ipca_itself_is_the_reference_bar_among_the_groups():
    params = _chart("O que mais encareceu em 12 meses (%)")
    groups, reference = params["metrics"]
    assert (groups["label"], reference["label"]) == ("Grupos de gasto", "IPCA cheio")
    assert "grupo <> 'Índice geral'" in groups["sqlExpression"]
    assert "grupo = 'Índice geral'" in reference["sqlExpression"]
    assert params["stack"] is True, "the two series share one bar slot"


def test_shares_are_labelled_bars_not_one_split_bar():
    # a single bar stacked to 100% wrote each slice's value over the NEXT slice
    assert not [n for n, _, p in bd.CHARTS if p.get("stack") == "Expand"]
    for sql in (bd.PIX_PAYER_LATEST_SQL, bd.PIX_REGION_LATEST_SQL):
        assert "SUM(vl_pago) / SUM(SUM(vl_pago)) OVER () AS fatia" in sql


# --------------------------------------------------------------------------- #
# 9. Descriptions                                                              #
# --------------------------------------------------------------------------- #


def test_every_chart_has_a_plain_language_description():
    assert set(bd.CAPTIONS) == set(NAMES)
    for name, text in bd.CAPTIONS.items():
        assert "Fonte:" in text or name == "De onde vêm os dados", name


def test_openmetadata_chart_descriptions_match_the_captions():
    # scripts/om_descriptions.py keeps a copy of the captions, keyed by the exact
    # chart title, to publish them in the catalog. A renamed chart or a reworded
    # caption must be mirrored there, or the catalog silently goes stale.
    path = _ROOT / "scripts" / "om_descriptions.py"
    spec = importlib.util.spec_from_file_location("om_descriptions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.CHART_DESC == bd.CAPTIONS
