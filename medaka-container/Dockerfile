# CPU Medaka image. PyTorch is installed from its CPU-only wheel index.
FROM mambaorg/micromamba:2.10.0-ubuntu24.04@sha256:c3897a06f87c1c13f038188b3665a8c4162da62eac5109ae6a939d1e290dcefa

USER root
RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
USER $MAMBA_USER

ARG MEDAKA_VERSION=2.3.0

# Medaka's pip installation expects these command-line tools on PATH.
# Use Bioconda/conda-forge for the external bioinformatics binaries.
RUN micromamba install --yes --name base \
        --channel conda-forge \
        --channel bioconda \
        "python=3.12" \
        "pip=26.3.1" \
        samtools \
        minimap2 \
        htslib \
        bcftools \
      "setuptools=84.2.1" \
    && micromamba clean --all --yes \
    && micromamba run --name base python -c "import setuptools; assert setuptools.__version__ == '84.2.1'"

ENV PATH="/opt/conda/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    MPLCONFIGDIR=/tmp/matplotlib

# The CPU-only PyTorch index is recommended by the Medaka installation docs
# for machines that do not need CUDA inference.
RUN micromamba run --name base python -m pip install --no-cache-dir \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        "medaka==${MEDAKA_VERSION}" \
    && micromamba run --name base python -c "import setuptools; assert setuptools.__version__ == '84.2.1'"

WORKDIR /app
COPY --chown=$MAMBA_USER:$MAMBA_USER run_medaka.py /app/run_medaka.py

# Execute the script through Python; it does not need an executable bit.
ENTRYPOINT ["python", "/app/run_medaka.py"]
