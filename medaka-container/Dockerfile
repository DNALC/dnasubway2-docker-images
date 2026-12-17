# CPU Medaka image. PyTorch is installed from its CPU-only wheel index.
FROM mambaorg/micromamba:2.10.0-ubuntu24.04

ARG MEDAKA_VERSION=2.3.0

# Medaka's pip installation expects these command-line tools on PATH.
# Use Bioconda/conda-forge for the external bioinformatics binaries.
RUN micromamba install --yes --name base \
        --channel conda-forge \
        --channel bioconda \
        "python=3.12" \
        pip \
        samtools \
        minimap2 \
        htslib \
        bcftools \
    && micromamba clean --all --yes

ENV PATH="/opt/conda/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    MPLCONFIGDIR=/tmp/matplotlib

# The CPU-only PyTorch index is recommended by the Medaka installation docs
# for machines that do not need CUDA inference.
RUN micromamba run --name base python -m pip install --no-cache-dir \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        "medaka==${MEDAKA_VERSION}"

WORKDIR /app
COPY --chown=$MAMBA_USER:$MAMBA_USER run_medaka.py /app/run_medaka.py

# Execute the script through Python; it does not need an executable bit.
ENTRYPOINT ["python", "/app/run_medaka.py"]
