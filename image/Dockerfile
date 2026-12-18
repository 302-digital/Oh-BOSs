FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS fetch

RUN apt-get update \
    && apt-get install -y --no-install-recommends "git=1:2.39.*" \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY tools/fetch_addons.py tools/fetch_addons.py
COPY image/vendor.toml image/vendor.toml
RUN python3 tools/fetch_addons.py --manifest image/vendor.toml --dest /out/oca

COPY addons /out/addons
COPY image/odoo.conf /out/odoo.conf
RUN chmod -R a+rX,go-w /out


FROM odoo:19.0@sha256:bbd1adfd309c51fe0f37bb5393cd7af7daf4b0618abffefea7809659a33d73a0

ARG OHB_REVISION=unknown
ARG OHB_VERSION=dev

LABEL maintainer="Oh BOSs contributors" \
      org.opencontainers.image.source="https://github.com/302-digital/Oh-BOSs" \
      org.opencontainers.image.licenses="LGPL-3.0-only AND AGPL-3.0-only" \
      org.opencontainers.image.title="Oh BOSs" \
      org.opencontainers.image.description="Odoo 19 Community with Oh BOSs addons and pinned OCA modules" \
      org.opencontainers.image.revision="${OHB_REVISION}" \
      org.opencontainers.image.version="${OHB_VERSION}"

USER root

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# A separate target appended to sys.path by a .pth file: packages the image already ships keep precedence.
COPY image/requirements.txt /tmp/requirements.txt
RUN pip3 install --require-hashes --no-deps --no-build-isolation --target /opt/ohb/pylib -r /tmp/requirements.txt \
    && site_dir="$(python3 -c 'import site; print(site.getsitepackages()[0])')" \
    && mkdir -p "$site_dir" \
    && echo /opt/ohb/pylib > "$site_dir/ohb-pylib.pth" \
    && rm /tmp/requirements.txt \
    && chmod -R a+rX,go-w /opt/ohb/pylib

COPY --from=fetch /out/oca/web /opt/ohb/oca/web
COPY --from=fetch /out/oca/mail /opt/ohb/oca/mail
COPY --from=fetch /out/oca/knowledge /opt/ohb/oca/knowledge
COPY --from=fetch /out/oca/l10n_az /opt/ohb/oca/l10n_az
COPY --from=fetch /out/oca/THIRD_PARTY.json /opt/ohb/THIRD_PARTY.json
COPY --from=fetch /out/addons /opt/ohb/addons
COPY --from=fetch /out/odoo.conf /etc/odoo/odoo.conf

ENV OHB_REVISION=${OHB_REVISION}

USER 100
