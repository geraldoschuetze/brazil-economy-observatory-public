#!/usr/bin/env python3
"""Aplica descrições de chart e dashboard no OpenMetadata, reutilizando as
legendas curadas em superset/bootstrap_dashboard.py.

Idempotente: dá PATCH apenas quando a descrição atual difere da desejada.

  OM_URL=http://localhost:28595 python3 scripts/om_descriptions.py   # QA via túnel
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

OM_URL = os.environ.get("OM_URL", "http://127.0.0.1:8595").rstrip("/")
ADMIN_EMAIL = os.environ.get("OM_ADMIN_EMAIL", "admin@open-metadata.org")
SUPERSET_SERVICE = "brazil-economy-superset"

# ---------------------------------------------------------------------------
# Descrições curadas (copiadas de superset/bootstrap_dashboard.py · CAPTIONS,
# indexadas pelo título exato do chart). Textos originais em PT-BR.
# tests/test_bootstrap_dashboard.py falha se este dicionário divergir das
# legendas do dashboard (título renomeado ou texto alterado só de um lado).
# ---------------------------------------------------------------------------

CHART_DESC: dict[str, str] = {
    "Selic (% a.a.)": (
        "Taxa básica de juros em vigor hoje (Selic), definida pelo Banco Central; é a"
        " referência de todo o crédito. Fonte: BACEN."
    ),
    "Inflação (% em 12m)": (
        "Inflação oficial (IPCA): quanto os preços subiram nos 12 meses até o último "
        "mês divulgado. Fonte: IBGE."
    ),
    "Juro real (% a.a.)": (
        "O juro que sobra depois de descontar a inflação — a Selic descontada do IPCA"
        " de 12 meses. Fonte: BACEN e IBGE."
    ),
    "Dólar (R$)": (
        "Quanto custa um dólar em reais (cotação oficial PTAX do último dia útil), "
        "comparado a um mês antes. Fonte: BACEN."
    ),
    "Desemprego (%)": (
        "Parcela da força de trabalho que procura emprego e não encontra, no último "
        "mês divulgado. Fonte: IBGE."
    ),
    "Dívida (% do PIB)": (
        "Dívida bruta do governo geral, em % do PIB, no último mês divulgado. Fonte: "
        "BACEN."
    ),
    "As seis perguntas": (
        "As seis perguntas do painel, cada uma com a resposta de uma linha escrita "
        "por regra a partir do dado mais recente. Fonte: BACEN, IBGE e CVM."
    ),
    "Resposta — Preços": (
        "A inflação de 12 meses comparada à meta, ao teto e ao piso: dentro ou fora "
        "da meta. Fonte: IBGE e BACEN."
    ),
    "Resposta — Juros": (
        "A Selic e o juro real, comparado ao juro neutro (o nível que nem acelera nem"
        " freia a economia). Fonte: BACEN."
    ),
    "Resposta — Câmbio": (
        "A cotação do dólar e quanto a média do mês mudou em relação ao mesmo mês do "
        "ano anterior. Fonte: BACEN."
    ),
    "Resposta — Contas públicas": (
        "O resultado primário em 12 meses (superávit ou déficit) e a dívida bruta, em"
        " % do PIB. Fonte: BACEN."
    ),
    "Resposta — Pagamentos": (
        "O volume pago por PIX no último mês fechado e a fatia paga por empresas. "
        "Fonte: BACEN."
    ),
    "Resposta — Investimentos": (
        "O patrimônio dos fundos, sem dupla contagem, e a fração deles que superou o "
        "CDI em 12 meses. Fonte: CVM e BACEN."
    ),
    "Inflação em 12 meses e a meta (%)": (
        "A inflação (IPCA em 12 meses) comparada à meta do governo e às margens de "
        "teto e piso: entre as duas, a inflação está dentro da meta. Fonte: IBGE e "
        "BACEN."
    ),
    "O que mais encareceu em 12 meses (%)": (
        "Quanto cada tipo de gasto subiu em 12 meses (último mês divulgado), do que "
        "mais encareceu ao que menos. A barra cinza é o IPCA cheio. Fonte: IBGE."
    ),
    "Selic e inflação (% ao ano)": (
        "A Selic e a inflação (IPCA em 12 meses), mês a mês: a distância entre as "
        "duas linhas é o juro real. Fonte: BACEN e IBGE."
    ),
    "Inflação esperada para o ano seguinte menos a meta (p.p.)": (
        "O quanto a inflação que o mercado espera para o ano seguinte se afasta da "
        "meta, em pontos percentuais: acima de zero, o mercado não acredita que a "
        "meta será cumprida. Fonte: BACEN (Focus)."
    ),
    "Dólar e euro (R$, média do mês)": (
        "Quantos reais custam um dólar e um euro, na média de cada mês. O eixo não "
        "começa no zero, para as oscilações ficarem visíveis. Fonte: BACEN (PTAX)."
    ),
    "Dólar em 12 meses (%)": (
        "A média do dólar em cada mês contra a do mesmo mês do ano anterior. Acima de"
        " zero, o dólar ficou mais caro (o real perdeu valor); abaixo, mais barato. "
        "Fonte: BACEN."
    ),
    "Dívida bruta (% do PIB)": (
        "Tudo o que o governo deve, em proporção do tamanho da economia (% do PIB). O"
        " eixo não começa no zero, para a trajetória aparecer. Fonte: BACEN."
    ),
    "Resultado primário em 12 meses (% do PIB)": (
        "Receitas menos despesas do governo central em 12 meses, sem contar os juros "
        "da dívida. Acima de zero = superávit (sobrou); abaixo = déficit (faltou). "
        "Fonte: BACEN."
    ),
    "Volume de PIX por mês (R$ trilhões)": (
        "Quanto dinheiro circulou por PIX a cada mês, em trilhões de reais (só meses "
        "já fechados). Fonte: BACEN."
    ),
    "PIX das pessoas por habitante — 10 maiores (R$)": (
        "Os dez estados em que as pessoas físicas mais pagam por PIX, por habitante, "
        "no último mês fechado. Não entram as empresas, que respondem pela maior "
        "parte do volume. Fonte: BACEN e IBGE."
    ),
    "Quem paga (% do valor)": (
        "Fatia do valor pago por PIX que vem de empresas (CNPJ) e de pessoas (CPF), "
        "no último mês fechado. Fonte: BACEN."
    ),
    "Em que região (% do valor)": (
        "Fatia de cada região no valor pago por PIX no último mês fechado (as cinco "
        "somam 100%). Fonte: BACEN."
    ),
    "Patrimônio dos fundos (R$ trilhões)": (
        "Tamanho da indústria de fundos: o valor sem dupla contagem (sem contar duas "
        "vezes o dinheiro de fundos que aplicam em outros fundos) e o valor bruto "
        "somado. A linha sem dupla contagem é interrompida nos meses em que a "
        "carteira de cotas da CVM está incompleta. Fonte: CVM."
    ),
    "Captação líquida por mês (R$ bilhões)": (
        "Aplicações menos resgates a cada mês, somando todos os fundos: acima de "
        "zero, entrou mais dinheiro do que saiu. Inclui fundos que aplicam em outros "
        "fundos, então parte do fluxo aparece mais de uma vez. Fonte: CVM."
    ),
    "Fundos que superam o CDI em 12 meses (%)": (
        "Que fração dos fundos rendeu mais que o CDI (referência da renda fixa) nos "
        "12 meses anteriores, mês a mês. Fonte: CVM e BACEN."
    ),
    "Quem supera o CDI, por tipo de fundo (%)": (
        "Dos fundos de cada tipo, que fração rendeu mais que o CDI em 12 meses "
        "(último mês disponível). Não inclui os FMP-FGTS, fundos de privatização que "
        "só recebem recursos do FGTS. Fonte: CVM e BACEN."
    ),
    "De onde vêm os dados": (
        "Cada fonte do painel, o que ela traz, até quando vai o dado mais recente e o"
        " link para os dados originais (BACEN, IBGE, CVM)."
    ),
}

DASHBOARD_DESC = (
    "Painel da economia brasileira para o leitor leigo, atualizado automaticamente a "
    "partir de fontes oficiais (BACEN, IBGE, CVM). É organizado por perguntas — a "
    "inflação está dentro da meta? quanto custa o dinheiro? quanto vale o real? as "
    "contas do governo fecham? como o brasileiro paga? onde o brasileiro investe? — e "
    "cada aba abre com a resposta em uma linha, escrita por regra a partir dos dados."
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def admin_password() -> str:
    pw = os.environ.get("OM_ADMIN_NEW_PASSWORD") or os.environ.get("OM_ADMIN_PASSWORD")
    if pw:
        return pw
    try:
        m = re.search(r"^OM_ADMIN_NEW_PASSWORD=(.+)$", open(".env").read(), re.M)
        return m.group(1).strip() if m else ""
    except OSError:
        return ""


def api(path, method="GET", tok=None, body=None, ct="application/json"):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": ct}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    req = urllib.request.Request(
        OM_URL + path, data=data, method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


def login() -> str:
    pw = admin_password()
    code, r = api(
        "/api/v1/users/login",
        "POST",
        body={
            "email": ADMIN_EMAIL,
            "password": base64.b64encode(pw.encode()).decode(),
        },
    )
    if code >= 300 or "accessToken" not in r:
        raise SystemExit(f"admin login falhou ({code}): {r}")
    return r["accessToken"]


def patch_description(
    tok, entity_type: str, entity_id: str, current_desc: str, new_desc: str
) -> int:
    """Aplica PATCH de /description no entity. Retorna o status HTTP."""
    op = "replace" if current_desc.strip() else "add"
    ops = [{"op": op, "path": "/description", "value": new_desc}]
    code, _ = api(
        f"/api/v1/{entity_type}/{entity_id}",
        "PATCH",
        tok,
        ops,
        ct="application/json-patch+json",
    )
    return code


def list_all(tok, endpoint: str) -> list[dict]:
    """Lista todas as entidades paginando (limit=100)."""
    results = []
    after = None
    while True:
        qs = f"service={SUPERSET_SERVICE}&limit=100"
        if after:
            qs += f"&after={urllib.parse.quote(after)}"
        code, r = api(f"/api/v1/{endpoint}?{qs}", tok=tok)
        if code >= 300 or not isinstance(r, dict):
            print(f"  ! erro ao listar {endpoint}: {code} {r}")
            break
        results.extend(r.get("data", []))
        paging = r.get("paging", {})
        after = paging.get("after")
        if not after:
            break
    return results


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    tok = login()
    print(f"Conectado ao OpenMetadata em {OM_URL}")

    # ---- Charts ----
    print(f"\n== Charts do serviço {SUPERSET_SERVICE} ==")
    charts = list_all(tok, "charts")
    print(f"  {len(charts)} charts encontrados no OM")

    matched = 0
    unmatched: list[str] = []

    for chart in charts:
        # OM pode usar displayName ou name dependendo de como o Superset connector indexou
        title = chart.get("displayName") or chart.get("name") or ""
        desc_new = CHART_DESC.get(title)
        if desc_new is None:
            unmatched.append(title)
            continue
        current = (chart.get("description") or "").strip()
        if current == desc_new:
            matched += 1
            print(f"  [=] {title}")
            continue
        code = patch_description(tok, "charts", chart["id"], current, desc_new)
        if code < 300:
            matched += 1
            print(f"  [✓] {title}")
        else:
            print(f"  [!] ERRO PATCH {title} -> HTTP {code}")

    # ---- Dashboard ----
    print(f"\n== Dashboards do serviço {SUPERSET_SERVICE} ==")
    dashboards = list_all(tok, "dashboards")
    print(f"  {len(dashboards)} dashboards encontrados no OM")

    dash_updated = 0
    for dash in dashboards:
        current = (dash.get("description") or "").strip()
        if current == DASHBOARD_DESC:
            print(f"  [=] {dash.get('displayName') or dash.get('name')}")
            dash_updated += 1
            continue
        code = patch_description(tok, "dashboards", dash["id"], current, DASHBOARD_DESC)
        name = dash.get("displayName") or dash.get("name")
        if code < 300:
            dash_updated += 1
            print(f"  [✓] {name}")
        else:
            print(f"  [!] ERRO PATCH dashboard '{name}' -> HTTP {code}")

    # ---- Relatório ----
    print("\n" + "=" * 60)
    print(
        f"RESULTADO: {matched}/{len(charts)} charts descritos, "
        f"{dash_updated}/{len(dashboards)} dashboards descritos."
    )
    if unmatched:
        print(f"\nATENÇÃO — {len(unmatched)} chart(s) no OM sem legenda no CHART_DESC:")
        for t in unmatched:
            print(f"  - {t!r}")
    else:
        print("Todos os charts foram casados com uma legenda.")


if __name__ == "__main__":
    main()
