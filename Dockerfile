# ── docsearch-plugin-rss — image du module ───────────────────
# Image de base pleinement qualifiée : podman n'a pas de registre
# implicite, et un nom court est bloquant sur les serveurs isolés où les
# images arrivent par « podman load ».
FROM docker.io/library/python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Modules à plat, comme dans les autres dépôts du produit — le contrat
# vendorisé (app/docsearch_contract/) suit le même chemin.
COPY app/ .

ARG MODULE_VERSION=inconnu
ENV MODULE_VERSION=${MODULE_VERSION}
LABEL org.opencontainers.image.title="docsearch-plugin-rss" \
      org.opencontainers.image.version=${MODULE_VERSION}

ARG APP_UID=1000
RUN useradd -m -u ${APP_UID} appuser 2>/dev/null || useradd -m appuser && chown -R appuser /app
USER appuser

CMD ["python", "main.py"]
