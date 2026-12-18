#!/usr/bin/env bash
set -Eeuo pipefail

readonly GIST_URL="https://gist.github.com/danielhjacobs/c861db5706ac047590135ff18cbb855d"
readonly BLASTDB_DIR_INPUT="${BLASTDB_DIR:-}"
readonly DB_VERSION="${DB_VERSION:-$(date -u +%Y%m)}"
readonly DB_PREFIX="${DB_PREFIX:-phydb${DB_VERSION}_physical}"
readonly GIST_REF="${GIST_REF:-}"
readonly KEEP_ARCHIVES="${KEEP_ARCHIVES:-0}"

if [[ -z "${BLASTDB_DIR_INPUT}" ]]; then
    printf 'Set BLASTDB_DIR explicitly; use a staging directory for the initial build.\n' >&2
    exit 2
fi

if [[ ! "${DB_VERSION}" =~ ^[0-9]{6}$ ]]; then
    printf 'DB_VERSION must be a UTC YYYYMM value; got: %s\n' "${DB_VERSION}" >&2
    exit 2
fi

if [[ ! "${DB_PREFIX}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    printf 'DB_PREFIX contains unsupported characters: %s\n' "${DB_PREFIX}" >&2
    exit 2
fi

if [[ "${KEEP_ARCHIVES}" != "0" && "${KEEP_ARCHIVES}" != "1" ]]; then
    printf 'KEEP_ARCHIVES must be 0 or 1; got: %s\n' "${KEEP_ARCHIVES}" >&2
    exit 2
fi

for command_name in git tar sha256sum flock mktemp blastdb_aliastool update_blastdb.pl blastdbcmd; do
    if ! command -v "${command_name}" >/dev/null 2>&1; then
        printf 'Required command not found in PATH: %s\n' "${command_name}" >&2
        exit 1
    fi
done

mkdir -p -- "${BLASTDB_DIR_INPUT}"
BLASTDB_DIR="$(cd -- "${BLASTDB_DIR_INPUT}" && pwd -P)"
export BLASTDB="${BLASTDB_DIR}"

# Do not allow two builds to update the shared core_nt database concurrently.
exec 9>"${BLASTDB_DIR}/.production-blastdb-build.lock"
if ! flock -n 9; then
    printf 'Another production BLAST database build is already running in %s\n' "${BLASTDB_DIR}" >&2
    exit 1
fi

if [[ -e "${BLASTDB_DIR}/${DB_PREFIX}.nal" ]]; then
    printf 'Refusing to overwrite existing alias %s.nal; choose a new DB_PREFIX.\n' "${DB_PREFIX}" >&2
    exit 1
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/blastdb-build.XXXXXX")"
trap 'rm -rf -- "${WORK_DIR}"' EXIT
GIST_DIR="${WORK_DIR}/gist"
SEQID_WORK_FILE="${WORK_DIR}/accessions.seqid"
ACCESSION_LIST="${BLASTDB_DIR}/${DB_PREFIX}-accession_numbers.txt"
SEQID_LIST="${BLASTDB_DIR}/${DB_PREFIX}-accessions.seqid"
GENERATOR_COPY="${BLASTDB_DIR}/${DB_PREFIX}-edirect.sh"
GIST_COMMIT_FILE="${BLASTDB_DIR}/${DB_PREFIX}-gist-commit.txt"
INPUT_CHECKSUM_FILE="${BLASTDB_DIR}/${DB_PREFIX}-inputs.sha256"
ARCHIVE_CHECKSUM_FILE="${BLASTDB_DIR}/${DB_PREFIX}-core-nt-archives.sha256"
CORE_INFO_FILE="${BLASTDB_DIR}/${DB_PREFIX}-core-nt-info.txt"
ALIAS_INFO_FILE="${BLASTDB_DIR}/${DB_PREFIX}-info.txt"
BLAST_VERSION_FILE="${BLASTDB_DIR}/${DB_PREFIX}-blast-plus-version.txt"
MANIFEST_FILE="${BLASTDB_DIR}/${DB_PREFIX}-build-manifest.txt"

printf 'Building Blue Line BLAST alias %s in %s\n' "${DB_PREFIX}" "${BLASTDB_DIR}"

# Preserve the exact generator revision used for this build.
git clone --quiet "${GIST_URL}" "${GIST_DIR}"
if [[ -n "${GIST_REF}" ]]; then
    git -C "${GIST_DIR}" checkout --detach "${GIST_REF}"
fi
GIST_COMMIT="$(git -C "${GIST_DIR}" rev-parse HEAD)"

if [[ ! -s "${GIST_DIR}/edirect.sh" ]]; then
    printf 'The accession-list Gist does not contain a non-empty edirect.sh\n' >&2
    exit 1
fi

(
    cd -- "${GIST_DIR}" || exit 1
    chmod +x edirect.sh
    ./edirect.sh
)

if [[ ! -s "${GIST_DIR}/accession_numbers.txt" ]]; then
    printf 'edirect.sh did not produce accession_numbers.txt\n' >&2
    exit 1
fi

# Convert the generated accession list to the BLAST v5 identifier-list format.
blastdb_aliastool \
    -seqid_file_in "${GIST_DIR}/accession_numbers.txt" \
    -seqid_file_out "${SEQID_WORK_FILE}"

if [[ ! -s "${SEQID_WORK_FILE}" ]]; then
    printf 'blastdb_aliastool did not produce a non-empty identifier list\n' >&2
    exit 1
fi

cp -- "${GIST_DIR}/accession_numbers.txt" "${ACCESSION_LIST}"
cp -- "${SEQID_WORK_FILE}" "${SEQID_LIST}"
cp -- "${GIST_DIR}/edirect.sh" "${GENERATOR_COPY}"
printf '%s\n' "${GIST_COMMIT}" > "${GIST_COMMIT_FILE}"

# Remember which archives were already present so cleanup only removes newly
# downloaded archives, never archives that pre-date this invocation.
shopt -s nullglob
archives_before=( "${BLASTDB_DIR}"/core_nt.*.tar.gz )
shopt -u nullglob

# NCBI's updater checks its metadata and downloads the required core_nt volumes.
(
    cd -- "${BLASTDB_DIR}" || exit 1
    update_blastdb.pl --blastdb_version 5 core_nt
)

shopt -s nullglob
archives=( "${BLASTDB_DIR}"/core_nt.*.tar.gz )
shopt -u nullglob
archive_names=()
new_archive_names=()
for archive in "${archives[@]}"; do
    archive_name="${archive##*/}"
    archive_names+=( "${archive_name}" )
    archive_existed_before=0
    for old_archive in "${archives_before[@]}"; do
        if [[ "${old_archive##*/}" == "${archive_name}" ]]; then
            archive_existed_before=1
            break
        fi
    done
    if (( archive_existed_before == 0 )); then
        new_archive_names+=( "${archive_name}" )
    fi
done

# Save archive hashes before extraction or optional cleanup. An empty file means
# the updater had no compressed archives available in this invocation.
(
    cd -- "${BLASTDB_DIR}" || exit 1
    if (( ${#archive_names[@]} > 0 )); then
        sha256sum -- "${archive_names[@]}" > "${ARCHIVE_CHECKSUM_FILE}"
    else
        : > "${ARCHIVE_CHECKSUM_FILE}"
    fi
)

for archive in "${archives[@]}"; do
    printf 'Extracting %s\n' "${archive##*/}"
    tar -xzf "${archive}" -C "${BLASTDB_DIR}"
done

# Validate the base database before building the subset alias.
blastdbcmd -db core_nt -info > "${CORE_INFO_FILE}"

(
    cd -- "${BLASTDB_DIR}" || exit 1
    blastdb_aliastool \
        -db core_nt \
        -seqidlist "${SEQID_LIST}" \
        -dbtype nucl \
        -out "${DB_PREFIX}" \
        -title "Blue Line ${DB_PREFIX}"
)

# Validate the finished alias; do not report success on a partial build.
blastdbcmd -db "${DB_PREFIX}" -info > "${ALIAS_INFO_FILE}"
blastdbcmd -version > "${BLAST_VERSION_FILE}"

(
    cd -- "${BLASTDB_DIR}" || exit 1
    sha256sum -- "${ACCESSION_LIST##*/}" "${SEQID_LIST##*/}" > "${INPUT_CHECKSUM_FILE}"
)

if [[ "${KEEP_ARCHIVES}" == "0" ]]; then
    for archive_name in "${new_archive_names[@]}"; do
        rm -f -- "${BLASTDB_DIR}/${archive_name}"
    done
fi

if [[ -n "${GIST_REF}" ]]; then
    gist_ref_record="${GIST_REF}"
else
    gist_ref_record="remote default branch at clone time"
fi

{
    printf 'build_time_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'database_prefix=%s\n' "${DB_PREFIX}"
    printf 'db_version_label=%s\n' "${DB_VERSION}"
    printf 'blastdb_directory=%s\n' "${BLASTDB_DIR}"
    printf 'gist_url=%s\n' "${GIST_URL}"
    printf 'gist_ref_requested=%s\n' "${gist_ref_record}"
    printf 'gist_commit=%s\n' "${GIST_COMMIT}"
    printf 'accession_list=%s\n' "${ACCESSION_LIST##*/}"
    printf 'identifier_list=%s\n' "${SEQID_LIST##*/}"
    printf 'input_checksums=%s\n' "${INPUT_CHECKSUM_FILE##*/}"
    printf 'core_nt_info=%s\n' "${CORE_INFO_FILE##*/}"
    printf 'blast_plus_version=%s\n' "${BLAST_VERSION_FILE##*/}"
    printf 'archive_checksums=%s\n' "${ARCHIVE_CHECKSUM_FILE##*/}"
    printf 'keep_new_archives=%s\n' "${KEEP_ARCHIVES}"
} > "${MANIFEST_FILE}"

printf '\nBLAST database build completed successfully.\n'
printf 'Alias: %s\n' "${DB_PREFIX}"
printf 'Manifest: %s\n' "${MANIFEST_FILE}"
printf 'Verify with: BLASTDB=%q blastdbcmd -db %q -info\n' "${BLASTDB_DIR}" "${DB_PREFIX}"
printf 'Before deployment, confirm run_blastn.py selects this exact prefix.\n'
