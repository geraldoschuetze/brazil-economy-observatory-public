"""Tests for the Superset image configuration (infra/superset).

``superset_config.py`` only reads environment variables at import time, so it
loads without Superset installed. These tests pin the pt-BR presentation layer:
number/date locale and the interface language.
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest

_INFRA = pathlib.Path(__file__).resolve().parents[1] / "infra" / "superset"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _INFRA / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setenv("SUPERSET_SECRET_KEY", "test-only")
    monkeypatch.setenv("SUPERSET_DB_PASSWORD", "test-only")
    return _load("superset_config")


def test_numbers_use_brazilian_separators(config):
    assert config.D3_FORMAT["decimal"] == ","
    assert config.D3_FORMAT["thousands"] == "."
    assert config.D3_FORMAT["currency"] == ["R$ ", ""]


def test_dates_use_portuguese_names(config):
    fmt = config.D3_TIME_FORMAT
    assert len(fmt["months"]) == len(fmt["shortMonths"]) == 12
    assert len(fmt["days"]) == len(fmt["shortDays"]) == 7
    assert fmt["shortMonths"][0] == "jan" and fmt["shortMonths"][11] == "dez"
    assert fmt["days"][0] == "domingo", "d3 weeks start on Sunday"
    assert fmt["date"] == "%d/%m/%Y"


def test_interface_language_is_declared(config):
    # the frontend reads LANGUAGES[locale]["flag"] at startup; a default locale
    # missing from LANGUAGES crashes the whole app to a blank page.
    assert config.BABEL_DEFAULT_LOCALE == "pt_BR"
    assert "flag" in config.LANGUAGES[config.BABEL_DEFAULT_LOCALE]


def test_dockerfile_compiles_the_catalog_and_its_frontend_alias():
    # without this build step BABEL_DEFAULT_LOCALE changes nothing: the official
    # image ships only .po sources. "pt" is the code the browser requests.
    dockerfile = (_INFRA / "Dockerfile").read_text()
    assert "build_translations.py pt_BR pt" in dockerfile


def test_language_pack_layout():
    pytest.importorskip("babel")
    from babel.messages.catalog import Catalog

    builder = _load("build_translations")
    catalog = Catalog(locale="pt_BR")
    catalog.add("Apply", "Aplicar")
    catalog.add("Untranslated", "")
    catalog.add("Guessed", "Chutado", flags=["fuzzy"])
    catalog.add(("%s row", "%s rows"), ("%s linha", "%s linhas"))
    catalog.add("Open", "Abrir", context="verb")

    pack = builder.build_language_pack(catalog, "pt_BR")

    assert pack["domain"] == "superset"
    messages = pack["locale_data"]["superset"]
    assert messages[""]["lang"] == "pt_BR"
    assert messages["Apply"] == ["Aplicar"]
    assert messages["%s row"] == ["%s linha", "%s linhas"], "plural keyed by singular"
    assert messages["verb\u0004Open"] == ["Abrir"], "msgctxt glued with \\u0004"
    assert "Untranslated" not in messages, "missing keys fall back to English"
    assert "Guessed" not in messages, "unreviewed (fuzzy) guesses are left out"


def test_anonymous_color_sync_is_answered_without_writing(config):
    # A public visitor who refreshed the dashboard was sent to /login: the
    # frontend's colour-sync PUT got a 401 and Superset redirects on any 401.
    # The mutator answers that one call with an empty success — for anonymous
    # requests only, and without granting or writing anything.
    flask = pytest.importorskip("flask")
    flask_login = pytest.importorskip("flask_login")

    app = flask.Flask(__name__)
    app.secret_key = "test-only"
    login_manager = flask_login.LoginManager(app)
    login_manager.user_loader(lambda user_id: None)  # nobody is signed in
    reached = []

    @app.route("/api/v1/dashboard/<pk>/colors", methods=["PUT"])
    def real_colors_endpoint(pk):
        reached.append(pk)
        return "", 401

    @app.route("/api/v1/dashboard/<pk>", methods=["PUT"])
    def real_dashboard_endpoint(pk):
        return "", 401

    assert config.FLASK_APP_MUTATOR is not None
    config.FLASK_APP_MUTATOR(app)
    client = app.test_client()

    response = client.put("/api/v1/dashboard/1/colors?mark_updated=false", json={})
    assert response.status_code == 200
    assert response.get_json() == {"result": {}}
    assert reached == [], "the real (writing) endpoint must not run for anonymous"

    # every other write stays denied: only the colour sync is special-cased
    assert client.put("/api/v1/dashboard/1", json={}).status_code == 401
    assert client.get("/api/v1/dashboard/1/colors").status_code == 405
