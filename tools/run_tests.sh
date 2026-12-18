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
migrate_db="ohb_migrate"
error_line='^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:,]+ [0-9]+ (ERROR|CRITICAL) '

log_dir="${LOG_DIR:-$(mktemp -d)}"
mkdir -p "$log_dir"

suffix="$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
prefix="ohb-test-${suffix}"
network="${prefix}-net"
db_container="${prefix}-db"
db_password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
filestore="${prefix}-filestore"
admin_password_a="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
admin_password_b="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"

cleanup() {
    docker rm -f -v "${prefix}-oca" "${prefix}-own" "${prefix}-auto" "${prefix}-auto-shell" "$db_container" >/dev/null 2>&1 || true
    docker ps -aq --filter "name=${prefix}-migrate-" --filter "name=${prefix}-assert-" \
        | xargs -r docker rm -f -v >/dev/null 2>&1 || true
    docker volume rm "$filestore" >/dev/null 2>&1 || true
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
        "$image" odoo -d "${odoo_db:-$db_name}" "$@" --stop-after-init --no-http >"$log" 2>&1 || rc=$?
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

odoo_db=ohb_auto run_odoo auto -i ohb_common,ohb_sales_screen
auto_state="$(docker exec "$db_container" psql -U odoo -d ohb_auto -qtAc "select m.state || ' ' || coalesce(p.value, 'unset') from ir_module_module m left join ir_config_parameter p on p.key = 'auth_signup.invitation_scope' where m.name = 'ohb_signup_policy'" 2>/dev/null || true)"
if [ "$auto_state" != "installed b2b" ]; then
    echo "FAIL auto: ohb_signup_policy was not auto-installed with sign-up closed (got: ${auto_state:-none})" >&2
    failed=1
fi
auto_rc=0
PASSWORD="$db_password" docker run --rm -i --name "${prefix}-auto-shell" --network "$network" \
    -e HOST="$db_container" -e PORT=5432 -e USER=odoo -e PASSWORD \
    "$image" odoo shell -d ohb_auto --no-http >"$log_dir/auto-shell.log" 2>&1 <<'PY' || auto_rc=$?
scope = env["res.users"]._get_signup_invitation_scope()
assert scope == "b2b", "public sign-up is enabled"
print("ohb-auto: ok")
PY
if [ "$auto_rc" -ne 0 ] || ! grep -q '^ohb-auto: ok' "$log_dir/auto-shell.log"; then
    echo "FAIL auto: sign-up scope check failed" >&2
    tail -n 20 "$log_dir/auto-shell.log" >&2
    failed=1
fi

migrate_container() {
    local name="$1"
    local interactive="$2"
    local command="$3"
    local flags=(--rm --name "${prefix}-${name}" --network "$network"
        --tmpfs "/run/odoo:uid=100,gid=101,mode=0700"
        -v "$filestore:/var/lib/odoo"
        -v "$root/deploy/k8s/base/scripts:/scripts:ro"
        -e DB_HOST="$db_container" -e DB_PORT=5432 -e DB_USER=odoo -e DB_NAME="$migrate_db"
        -e DB_PASSWORD -e ADMIN_PASSWD -e ADMIN_USER_PASSWORD -e CHECK_ACCEPT -e CHECK_REJECT
        -e ODOO_MODULES="$own_list" -e DB_WAIT_SECONDS=60 -e OHB_REVISION)
    if [ "$interactive" = "yes" ]; then
        flags+=(-i)
    fi
    docker run "${flags[@]}" --entrypoint bash "$image" -c "$command"
}

run_migrate() {
    local step="$1"
    local revision="$2"
    local admin_password="$3"
    local expect="$4"
    local log="$log_dir/$step.log"
    local rc=0
    echo "== $step: migrate.sh at revision $revision"
    DB_PASSWORD="$db_password" ADMIN_PASSWD="$db_password" ADMIN_USER_PASSWORD="$admin_password" \
        CHECK_ACCEPT="" CHECK_REJECT="" OHB_REVISION="$revision" \
        migrate_container "$step" no 'bash /scripts/config.sh && bash /scripts/migrate.sh' >"$log" 2>&1 || rc=$?
    if [ "$expect" = "fail" ]; then
        if [ "$rc" -eq 0 ]; then
            echo "FAIL $step: migrate.sh succeeded but was expected to fail" >&2
            failed=1
        fi
        return
    fi
    if [ "$rc" -ne 0 ]; then
        echo "FAIL $step: migrate.sh exited with $rc" >&2
        tail -n 40 "$log" >&2
        failed=1
    fi
    if grep -E "$error_line" "$log" >&2; then
        echo "FAIL $step: ERROR or CRITICAL lines in $log" >&2
        failed=1
    fi
}

assert_admin() {
    local step="$1"
    local accept="$2"
    local reject="$3"
    local log="$log_dir/$step.log"
    local rc=0
    echo "== $step: admin login assertions"
    DB_PASSWORD="$db_password" ADMIN_PASSWD="$db_password" ADMIN_USER_PASSWORD="$accept" \
        CHECK_ACCEPT="$accept" CHECK_REJECT="$reject" OHB_REVISION=assert \
        migrate_container "$step" yes \
        "bash /scripts/config.sh >/dev/null && odoo shell -c /run/odoo/odoo.conf -d \"\$DB_NAME\" --no-http" \
        >"$log" 2>&1 <<'PY' || rc=$?
import os
from odoo.exceptions import AccessDenied

users = env["res.users"]


def can_login(password):
    try:
        users.authenticate({"type": "password", "login": "admin", "password": password}, {"interactive": False})
    except AccessDenied:
        return False
    return True


assert not can_login("admin"), "default admin password is still accepted"
assert can_login(os.environ["CHECK_ACCEPT"]), "expected admin password is rejected"
assert not can_login(os.environ["CHECK_REJECT"]), "unexpected admin password is accepted"
installed = env["ir.module.module"].search_count([("name", "=", "auth_signup"), ("state", "=", "installed")])
if installed:
    scope = env["ir.config_parameter"].sudo().get_param("auth_signup.invitation_scope", "b2b")
    assert scope == "b2b", "public sign-up is enabled"
print("ohb-assert: ok, auth_signup installed: %s" % bool(installed))
PY
    if [ "$rc" -ne 0 ] || ! grep -q '^ohb-assert: ok' "$log"; then
        echo "FAIL $step: admin assertions failed" >&2
        tail -n 40 "$log" >&2
        failed=1
    fi
}

expect_log() {
    if ! grep -qF "$2" "$log_dir/$1.log"; then
        echo "FAIL $1: expected log line not found: $2" >&2
        failed=1
    fi
}

docker volume create "$filestore" >/dev/null
docker exec "$db_container" createdb -U odoo "$migrate_db"

run_migrate migrate-short ci-0 "short-pw" fail
expect_log migrate-short 'shorter than'
run_migrate migrate-empty ci-0 "" fail
expect_log migrate-empty 'is empty or unset'
run_migrate migrate-multiline ci-0 "$(printf '%s\n%s' "$admin_password_a" "$admin_password_b")" fail
expect_log migrate-multiline 'must be a single line'
uninitialised="$(docker exec "$db_container" psql -U odoo -d "$migrate_db" -qtAc "select to_regclass('public.ir_module_module') is null")"
if [ "$uninitialised" != "t" ]; then
    echo "FAIL migrate-short: database was touched" >&2
    failed=1
fi

run_migrate migrate-first ci-1 "$admin_password_a" ok
expect_log migrate-first 'ohb: admin password set'
assert_admin assert-first "$admin_password_a" "$admin_password_b"

run_migrate migrate-again ci-1 "$admin_password_b" ok
expect_log migrate-again 'ohb: admin password is not the default, left unchanged'
if ! grep -q 'database is current at revision ci-1' "$log_dir/migrate-again.log"; then
    echo "FAIL migrate-again: second run with the same revision was not a no-op" >&2
    failed=1
fi
assert_admin assert-again "$admin_password_a" "$admin_password_b"

docker exec "$db_container" psql -U odoo -d "$migrate_db" -qtAc "update res_users set password = 'admin' where login = 'admin'" >/dev/null
run_migrate migrate-repair ci-2 "$admin_password_a" ok
expect_log migrate-repair 'ohb: admin password set'
assert_admin assert-repair "$admin_password_a" "$admin_password_b"

run_migrate migrate-keep ci-3 "$admin_password_b" ok
expect_log migrate-keep 'ohb: admin password is not the default, left unchanged'
assert_admin assert-keep "$admin_password_a" "$admin_password_b"

if [ "$failed" -ne 0 ]; then
    echo "FAILED, logs in $log_dir" >&2
    exit 1
fi
echo "PASSED: OCA modules installed; tests ran for ${own_list}; migrate.sh set and kept the admin password"
