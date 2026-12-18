FROM mambaorg/micromamba:2.10.0-ubuntu22.04@sha256:4292706e8f440aace45678ac27d99448576b2798dec1746fbeb3285213509376

USER root
RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
USER $MAMBA_USER

# PHYLIP 3.697 supplies the dnaml maximum-likelihood executable.
RUN micromamba install --yes --name base \
      --channel conda-forge \
      --channel bioconda \
      pip=26.3.1 \
      phylip=3.697 \
      "setuptools=84.2.1" \
    && micromamba clean --all --yes \
    && micromamba run --name base python -c "import setuptools; assert setuptools.__version__ == '84.2.1'"

WORKDIR /app
COPY --chown=mambauser:mambauser run_phylip_ml.py /app/run_phylip_ml.py

# Preserve micromamba's entrypoint so the Conda environment's PATH is active.
ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "/app/run_phylip_ml.py"]
