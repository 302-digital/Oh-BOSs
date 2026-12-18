#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo "usage: $0 <image-ref>" >&2
    exit 2
fi

image="$1"
root="$(cd "$(dirname "$0")/.." && pwd)"
postgres_image="postgres:16@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a"
oca_modules="web_responsive,mail_gateway,mail_gateway_telegram,document_knowledge,document_page"
db_name="ohb_test"
error_line='^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:,]+ [0-9]+ (ERROR|CRITICAL) '

log_dir="${LOG_DIR:-$(mktemp -d)}"
mkdir -p "$log_dir"

suffix="$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
prefix="ohb-test-${suffix}"
network="${prefix}-net"
db_container="${prefix}-db"
db_password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"

cleanup() {
    docker rm -f -v "${prefix}-oca" "${prefix}-own" "$db_container" >/dev/null 2>&1 || true
    docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

own_modules=()
for manifest in "$root"/addons/*/*/__manifest__.py; do
    [ -f "$manifest" ] || continue
    own_modules+=("$(basename "$(dirname "$manifest")")")
done
if [ "${#own_modules[@]}" -eq 0 ]; then
    echo "no own modules found under $root/addons" >&2
    exit 1
fi
own_list="$(IFS=,; echo "${own_modules[*]}")"
own_tags="$(printf '/%s,' "${own_modules[@]}")"
own_tags="${own_tags%,}"

echo "logs: $log_dir"
docker network create "$network" >/dev/null

POSTGRES_PASSWORD="$db_password" docker run -d -q --name "$db_container" --network "$network" \
    -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD -e POSTGRES_DB=postgres \
    "$postgres_image" >/dev/null

ready=0
for _ in $(seq 1 60); do
    if docker exec "$db_container" pg_isready -h 127.0.0.1 -U odoo -d postgres >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 1
done
if [ "$ready" -ne 1 ]; then
    docker logs "$db_container" >"$log_dir/postgres.log" 2>&1 || true
    echo "postgres did not become ready, see $log_dir/postgres.log" >&2
    exit 1
fi

failed=0

run_odoo() {
    local step="$1"
    shift
    local log="$log_dir/$step.log"
    local rc=0
    echo "== $step: odoo $*"
    PASSWORD="$db_password" docker run --rm --name "${prefix}-${step}" --network "$network" \
        -e HOST="$db_container" -e PORT=5432 -e USER=odoo -e PASSWORD \
        "$image" odoo -d "$db_name" "$@" --stop-after-init --no-http >"$log" 2>&1 || rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "FAIL $step: odoo exited with $rc" >&2
        tail -n 40 "$log" >&2
        failed=1
    fi
    if grep -E "$error_line" "$log" >&2; then
        echo "FAIL $step: ERROR or CRITICAL lines in $log" >&2
        failed=1
    fi
}

run_odoo oca -i "$oca_modules"

# shellcheck source=/dev/null
. "$root/tools/country_pack_tests.sh"
run_country_pack_tests

run_odoo own -i "$own_list" --test-enable --test-tags "$own_tags"
for module in "${own_modules[@]}"; do
    if ! grep -qE " odoo\.addons\.${module}\.tests\.[A-Za-z0-9_.]+: Starting " "$log_dir/own.log"; then
        echo "FAIL own: no test executed for $module" >&2
        failed=1
    fi
done
grep -E 'odoo\.tests\.result: ' "$log_dir/own.log" || true

if [ "$failed" -ne 0 ]; then
    echo "FAILED, logs in $log_dir" >&2
    exit 1
fi
echo "PASSED: OCA modules installed; tests ran for ${own_list}"
