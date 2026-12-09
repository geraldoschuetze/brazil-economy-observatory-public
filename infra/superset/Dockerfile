# The official Superset image ships no database drivers — extend it with the
# Postgres one (used both for Superset metadata and the brazil_economy warehouse).
ARG SUPERSET_IMAGE_TAG=6.1.0
FROM apache/superset:${SUPERSET_IMAGE_TAG}

USER root
# pt-BR interface. The official image is built without translations (only the
# .po sources ship), so BABEL_DEFAULT_LOCALE in superset_config.py would be a
# no-op. Compile the pt_BR catalog here, and also publish its language pack under
# "pt" — the code the browser actually requests (see build_translations.py).
COPY build_translations.py /tmp/build_translations.py
RUN /app/.venv/bin/python /tmp/build_translations.py pt_BR pt \
    && rm /tmp/build_translations.py
# Superset 6 runs from a uv-managed virtualenv at /app/.venv that has no `pip`;
# the system pip would install outside it. Install the driver INTO the venv with
# uv, otherwise Superset fails at boot with ModuleNotFoundError: psycopg2.
RUN uv pip install --no-cache --python /app/.venv/bin/python psycopg2-binary==2.9.10
USER superset
