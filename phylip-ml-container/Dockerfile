FROM mambaorg/micromamba:2.3.2

# PHYLIP 3.697 supplies the dnaml maximum-likelihood executable.
RUN micromamba install --yes --name base \
      --channel conda-forge \
      --channel bioconda \
      phylip=3.697 \
    && micromamba clean --all --yes

WORKDIR /app
COPY --chown=mambauser:mambauser run_phylip_ml.py /app/run_phylip_ml.py

# Preserve micromamba's entrypoint so the Conda environment's PATH is active.
ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "/app/run_phylip_ml.py"]
