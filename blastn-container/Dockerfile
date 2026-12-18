# NCBI BLAST+ 2.17.0. The large project databases are mounted at runtime
# from host storage (for example /mnt/data2), not copied into this image.
FROM mambaorg/micromamba:2.10.0-ubuntu22.04@sha256:4292706e8f440aace45678ac27d99448576b2798dec1746fbeb3285213509376

USER root
RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
USER $MAMBA_USER

LABEL org.opencontainers.image.title="blastn-job" \
      org.opencontainers.image.description="Run local BLASTN searches against project nucleotide databases" \
      org.opencontainers.image.source="https://blast.ncbi.nlm.nih.gov/"

# Install BLAST+ and Python into the base environment.
RUN micromamba install --yes --name base \
      --channel conda-forge \
      --channel bioconda \
      pip=26.3.1 \
      blast=2.17.0 \
      python=3.12 \
      "setuptools=84.2.1" \
    && micromamba clean --all --yes \
    && micromamba run --name base python -c "import setuptools; assert setuptools.__version__ == '84.2.1'"

WORKDIR /app

# Keep the image small; the database is mounted read-only at runtime.
COPY --chown=$MAMBA_USER:$MAMBA_USER run_blastn.py /app/run_blastn.py

# Preserve micromamba-docker's entrypoint so the base conda environment is
# activated before Python starts. Do not invoke `micromamba run` here.
ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "/app/run_blastn.py"]
