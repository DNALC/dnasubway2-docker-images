FROM mambaorg/micromamba:2.10.0-ubuntu22.04@sha256:4292706e8f440aace45678ac27d99448576b2798dec1746fbeb3285213509376

USER root
RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
USER $MAMBA_USER

# MUSCLE 3 provides the classic -in/-out command-line interface used by this
# workflow. The Bioconda package installs the executable as `muscle`.
RUN micromamba install --yes --name base \
      --channel conda-forge \
      --channel bioconda \
      pip=26.3.1 \
      "muscle=3.8.1551" \
      "biopython=1.86" \
      "setuptools=84.2.1" \
    && micromamba clean --all --yes \
    && micromamba run --name base python -c "import setuptools; assert setuptools.__version__ == '84.2.1'"

USER $MAMBA_USER
WORKDIR /app
COPY --chown=$MAMBA_USER:$MAMBA_USER run_muscle.py /app/run_muscle.py

ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "/app/run_muscle.py"]
