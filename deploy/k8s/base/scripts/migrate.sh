#!/usr/bin/env bash
set -euo pipefail

conf=/run/odoo/odoo.conf
marker=/var/lib/odoo/.ohb-revision
revision="${OHB_REVISION:-unknown}"
wait_seconds="${DB_WAIT_SECONDS:-600}"
log=/tmp/odoo-migrate.log
error_line='^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:,]+ [0-9]+ (ERROR|CRITICAL) '
min_password_length=12

if [ -z "${ADMIN_USER_PASSWORD:-}" ]; then
    echo "ADMIN_USER_PASSWORD is empty or unset" >&2
    exit 1
fi
if [ "${#ADMIN_USER_PASSWORD}" -lt "$min_password_length" ]; then
    echo "ADMIN_USER_PASSWORD is shorter than $min_password_length characters" >&2
    exit 1
fi
case "$ADMIN_USER_PASSWORD" in
    *$'\n'* | *$'\r'*)
        echo "ADMIN_USER_PASSWORD must be a single line" >&2
        exit 1
        ;;
esac

export PGHOST="$DB_HOST" PGPORT="$DB_PORT" PGUSER="$DB_USER" PGPASSWORD="$DB_PASSWORD" PGDATABASE="$DB_NAME"

waited=0
until psql -qtAc 'select 1' >/dev/null 2>&1; do
    if [ "$waited" -ge "$wait_seconds" ]; then
        echo "database not reachable after ${wait_seconds}s" >&2
        exit 1
    fi
    sleep 5
    waited=$((waited + 5))
done

declare -A seen=()
wanted=()
IFS=, read -ra raw <<<"$ODOO_MODULES"
for module in "${raw[@]}"; do
    module="${module//[[:space:]]/}"
    [ -n "$module" ] || continue
    if [[ ! "$module" =~ ^[a-z0-9_]+$ ]]; then
        echo "invalid module name in ODOO_MODULES" >&2
        exit 1
    fi
    [ -z "${seen[$module]:-}" ] || continue
    seen[$module]=1
    wanted+=("$module")
done
if [ "${#wanted[@]}" -eq 0 ]; then
    echo "ODOO_MODULES is empty" >&2
    exit 1
fi
all="$(IFS=,; echo "${wanted[*]}")"

join() {
    local IFS=,
    echo "$*"
}

run_odoo() {
    odoo -c "$conf" -d "$DB_NAME" "$@" --stop-after-init --no-http 2>&1 | tee "$log"
    if grep -Eq "$error_line" "$log"; then
        echo "odoo reported ERROR or CRITICAL lines, see the log above" >&2
        exit 1
    fi
}

set_admin_password() {
    odoo shell -c "$conf" -d "$DB_NAME" --no-http 2>&1 <<'PY' | tee "$log"
import os
import sys

env_users = env["res.users"]
admin = env.ref("base.user_admin", raise_if_not_found=False)
if not admin:
    sys.exit("ohb: user base.user_admin does not exist, cannot set the admin password")
env.cr.execute("SELECT COALESCE(password, '') FROM res_users WHERE id = %s", [admin.id])
[stored] = env.cr.fetchone()
crypt = env_users._crypt_context()
if stored and not crypt.verify("admin", stored):
    print("ohb: admin password is not the default, left unchanged")
else:
    env_users._set_encrypted_password(admin.id, crypt.hash(os.environ["ADMIN_USER_PASSWORD"]))
    env.cr.commit()
    print("ohb: admin password set")
PY
    if grep -Eq "$error_line" "$log"; then
        echo "odoo reported ERROR or CRITICAL lines, see the log above" >&2
        exit 1
    fi
}

initialised="$(psql -qtAc "select to_regclass('public.ir_module_module') is not null")"

if [ "$initialised" != "t" ]; then
    echo "install: $all"
    run_odoo -i "$all"
else
    installed=()
    out="$(psql -qtA -v modules="$all" <<<"select name from ir_module_module where state in ('installed', 'to upgrade') and name = any(string_to_array(:'modules', ',')) order by name")"
    if [ -n "$out" ]; then
        mapfile -t installed <<<"$out"
    fi
    missing=()
    for module in "${wanted[@]}"; do
        found=0
        for have in "${installed[@]}"; do
            if [ "$have" = "$module" ]; then
                found=1
            fi
        done
        if [ "$found" -eq 0 ]; then
            missing+=("$module")
        fi
    done
    if [ "${#missing[@]}" -eq 0 ] && [ -f "$marker" ] && [ "$(cat "$marker")" = "$revision" ]; then
        echo "database is current at revision $revision"
        set_admin_password
        exit 0
    fi
    args=()
    if [ "${#missing[@]}" -gt 0 ]; then
        args+=(-i "$(join "${missing[@]}")")
    fi
    if [ "${#installed[@]}" -gt 0 ]; then
        args+=(-u "$(join "${installed[@]}")")
    fi
    echo "migrate to revision $revision: ${args[*]}"
    run_odoo "${args[@]}"
fi

set_admin_password

printf '%s\n' "$revision" >"$marker"
echo "recorded revision $revision"
