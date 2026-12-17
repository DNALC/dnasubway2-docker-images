FROM mambaorg/micromamba:2.3.2

# MUSCLE 3 provides the classic -in/-out command-line interface used by this
# workflow. The Bioconda package installs the executable as `muscle`.
RUN micromamba install --yes --name base \
      --channel conda-forge \
      --channel bioconda \
      "muscle=3.8.1551" \
      "biopython=1.86" \
    && micromamba clean --all --yes

WORKDIR /app
COPY --chown=$MAMBA_USER:$MAMBA_USER run_muscle.py /app/run_muscle.py

ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "/app/run_muscle.py"]
