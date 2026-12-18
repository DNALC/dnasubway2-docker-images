FROM mambaorg/micromamba:2.3.2-ubuntu22.04@sha256:0e87302b8b802b595c947f408e02c436c1d49aa582132ddaa4cd5e1c991a4871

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
