FROM mambaorg/micromamba:2.3.2

# PHYLIP 3.697 provides seqboot, dnadist, neighbor, and consense.
RUN micromamba install --yes --name base \
      --channel conda-forge \
      --channel bioconda \
      phylip=3.697 \
    && micromamba clean --all --yes

WORKDIR /app
COPY --chown=mambauser:mambauser run_phylip_nj.py /app/run_phylip_nj.py

# Preserve micromamba's environment activation. Calling python directly as
# the image entrypoint would bypass the activated Conda PATH.
ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "/app/run_phylip_nj.py"]
