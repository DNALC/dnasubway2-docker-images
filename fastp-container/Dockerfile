# Build the requested upstream fastp release from its tagged source.
FROM debian:trixie-slim@sha256:62bd423aeee912639ca8ee681c2b762cb3e25137e0a92b20be455898a9f034ad AS fastp-build

ARG FASTP_VERSION=v1.4.0

RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        build-essential \
        ca-certificates \
        git \
        pkg-config \
        libisal-dev \
        libdeflate-dev \
        libhwy-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src/fastp
RUN git clone --depth 1 --branch "${FASTP_VERSION}" \
        https://github.com/OpenGene/fastp.git . \
    && make -j"$(nproc)" \
    && install -D -m 0755 fastp /out/fastp \
    && /out/fastp --version

# Keep the runtime image smaller by leaving compilers and development headers
# in the build stage.
FROM debian:trixie-slim@sha256:62bd423aeee912639ca8ee681c2b762cb3e25137e0a92b20be455898a9f034ad

RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get install --yes --no-install-recommends \
        libisal2 \
        libdeflate0 \
        libhwy1t64 \
        passwd \
        python3 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=fastp-build /out/fastp /usr/local/bin/fastp
RUN fastp --version

COPY run_fastp.py /usr/local/bin/run_fastp.py
RUN chmod 0755 /usr/local/bin/run_fastp.py

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app \
    && mkdir -p /work \
    && chown -R app:app /work

WORKDIR /work
USER app
ENTRYPOINT ["python3", "/usr/local/bin/run_fastp.py"]
