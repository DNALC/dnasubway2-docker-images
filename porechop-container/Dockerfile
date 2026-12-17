# Debian's packaged Porechop includes the compiled components and avoids
# rebuilding this legacy project from source during every image build.
FROM debian:trixie-slim@sha256:62bd423aeee912639ca8ee681c2b762cb3e25137e0a92b20be455898a9f034ad

ARG PORECHOP_DEB_VERSION=0.2.4+dfsg-6
ARG ANSI2HTML_VERSION=1.9.5

RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get install --yes --no-install-recommends \
        ca-certificates \
        passwd \
        porechop=${PORECHOP_DEB_VERSION} \
        python3 \
        python3-venv \
    && python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check \
        "ansi2html==${ANSI2HTML_VERSION}" \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/opt/venv/bin:${PATH}"

COPY run_porechop.py /usr/local/bin/run_porechop.py
RUN chmod 755 /usr/local/bin/run_porechop.py

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app \
    && mkdir -p /work \
    && chown -R app:app /work

WORKDIR /work
USER app
ENTRYPOINT ["python", "/usr/local/bin/run_porechop.py"]
