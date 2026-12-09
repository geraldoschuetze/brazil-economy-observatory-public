"""Superset configuration — loaded via SUPERSET_CONFIG_PATH."""

import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

SQLALCHEMY_DATABASE_URI = (
    "postgresql+psycopg2://superset:"
    f"{os.environ['SUPERSET_DB_PASSWORD']}@postgres:5432/superset"
)

FEATURE_FLAGS = {
    "DASHBOARD_RBAC": True,
}

# Force the LIGHT theme for every visitor. Superset 6 ships THEME_DEFAULT (light)
# AND THEME_DARK (dark); when both exist it auto-detects the OS/browser
# `prefers-color-scheme` and serves dark to dark-mode users. This public dashboard
# is a layperson-facing portfolio meant to read light for everyone, so we disable
# dark mode entirely (the Superset docs' documented way: set THEME_DARK = None).
# The dashboard's own light styling lives in superset/bootstrap_dashboard.py
# (DASHBOARD_CSS) — this just stops the app chrome/text from flipping to dark.
THEME_DARK = None

# Interface language: Brazilian Portuguese. The dashboard's own text is written
# in Portuguese, but Superset's chrome around it ("Apply", "Clear all",
# "No filter", "Search", "Login") stayed in English. The official image ships
# only the .po source, so infra/superset/Dockerfile compiles the pt_BR catalog
# (build_translations.py) — without that step this setting has no effect.
# LANGUAGES must list the default locale: the frontend reads
# LANGUAGES[locale]["flag"] at startup and crashes to a blank page ("Cannot read
# properties of undefined (reading 'flag')") if the entry is missing.
BABEL_DEFAULT_LOCALE = "pt_BR"
LANGUAGES = {"pt_BR": {"flag": "br", "name": "Português (Brasil)"}}

# pt-BR number and date formatting for every chart (the audience is Brazilian).
# Without this, d3 renders "3.26" / "1,234" (US separators) and English month
# names ("December", "Tue 08") on a Portuguese-language dashboard. These two
# dicts are d3-format / d3-time-format locale definitions, passed verbatim to the
# frontend: "," as decimal mark, "." as thousands separator, "R$ " as the
# currency prefix (used by "$"-prefixed formats such as "$,.2f").
D3_FORMAT = {
    "decimal": ",",
    "thousands": ".",
    "grouping": [3],
    "currency": ["R$ ", ""],
}
D3_TIME_FORMAT = {
    "dateTime": "%A, %e de %B de %Y. %X",
    "date": "%d/%m/%Y",
    "time": "%H:%M:%S",
    "periods": ["AM", "PM"],
    "days": [
        "domingo",
        "segunda-feira",
        "terça-feira",
        "quarta-feira",
        "quinta-feira",
        "sexta-feira",
        "sábado",
    ],
    "shortDays": ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"],
    "months": [
        "janeiro",
        "fevereiro",
        "março",
        "abril",
        "maio",
        "junho",
        "julho",
        "agosto",
        "setembro",
        "outubro",
        "novembro",
        "dezembro",
    ],
    "shortMonths": [
        "jan",
        "fev",
        "mar",
        "abr",
        "mai",
        "jun",
        "jul",
        "ago",
        "set",
        "out",
        "nov",
        "dez",
    ],
}

# Anonymous visitors can VIEW published dashboards (read-only portfolio mode).
# Editing, SQL Lab and admin remain login-only.
# NOTE: PUBLIC_ROLE_LIKE = "Gamma" is intentionally NOT set — it would copy a
# content creator's whole permission set to anonymous visitors (write on charts,
# Charts/Datasets/Databases menus, CSV export, SQL view). bootstrap_dashboard.py
# instead grants the Public role a curated view-only-dashboard set on each deploy.
AUTH_ROLE_PUBLIC = "Public"

# Behind the Cloudflare Tunnel, Superset is reached over HTTPS via a reverse
# proxy. Honor X-Forwarded-* so generated URLs/redirects use https and cookies
# are marked secure (avoids mixed-content and login/redirect loops).
ENABLE_PROXY_FIX = True
PREFERRED_URL_SCHEME = "https"
# Secure cookies require HTTPS. Default OFF so HTTP API clients on loopback work
# — preset-cli (dashboard-as-code sync) and admin over an SSH tunnel both hit
# Superset on plain http://localhost; a Secure cookie would never be sent back,
# breaking login. Enable on the public HTTPS environments with
# SUPERSET_SECURE_COOKIES=true (the tunnel still serves everything over TLS).
SESSION_COOKIE_SECURE = (
    os.environ.get("SUPERSET_SECURE_COOKIES", "false").lower() == "true"
)
SESSION_COOKIE_SAMESITE = "Lax"


def _quiet_anonymous_color_sync(app):
    """Answer the dashboard's colour-sync call for anonymous visitors.

    When a dashboard's stored colour map is out of date (it always is after a
    deploy: the bootstrap rewrites json_metadata), the frontend tries to save
    the fresh map with ``PUT /api/v1/dashboard/<id>/colors`` as the page is
    left. An anonymous visitor may not write, the API answers 401, and
    Superset's client reacts to ANY 401 by sending the browser to the login
    page — so a public visitor who pressed F5 on the dashboard landed on
    /login instead of the dashboard.

    The fix keeps Public strictly read-only: nothing is granted and nothing is
    written. The call is simply answered with an empty success for
    unauthenticated requests; signed-in users still reach the real endpoint and
    persist the colours as before.
    """
    import re

    from flask import jsonify, request
    from flask_login import current_user

    colors_endpoint = re.compile(r"^/api/v1/dashboard/[^/]+/colors/?$")

    @app.before_request
    def _skip_anonymous_color_sync():
        if (
            request.method == "PUT"
            and colors_endpoint.match(request.path)
            and not current_user.is_authenticated
        ):
            return jsonify(result={}), 200
        return None


FLASK_APP_MUTATOR = _quiet_anonymous_color_sync
