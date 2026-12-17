#!/usr/bin/env bash
set -euo pipefail

conf=/run/odoo/odoo.conf
marker=/var/lib/odoo/.ohb-revision
revision="${OHB_REVISION:-unknown}"
wait_seconds="${DB_WAIT_SECONDS:-600}"
log=/tmp/odoo-migrate.log
error_line='^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:,]+ [0-9]+ (ERROR|CRITICAL) '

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

IFS=, read -ra wanted <<<"$ODOO_MODULES"

initialised="$(psql -qtAc "select to_regclass('public.ir_module_module') is not null")"
installed=0
if [ "$initialised" = "t" ]; then
    installed="$(psql -qtA -v modules="$ODOO_MODULES" <<<"select count(*) from ir_module_module where state = 'installed' and name = any(string_to_array(:'modules', ','))")"
fi

run_odoo() {
    odoo -c "$conf" -d "$DB_NAME" "$1" "$ODOO_MODULES" --stop-after-init --no-http 2>&1 | tee "$log"
    if grep -Eq "$error_line" "$log"; then
        echo "odoo reported ERROR or CRITICAL lines, see the log above" >&2
        exit 1
    fi
}

if [ "$initialised" != "t" ] || [ "$installed" -lt "${#wanted[@]}" ]; then
    echo "install: $ODOO_MODULES"
    run_odoo -i
elif [ ! -f "$marker" ] || [ "$(cat "$marker")" != "$revision" ]; then
    echo "upgrade to revision $revision: $ODOO_MODULES"
    run_odoo -u
else
    echo "database is current at revision $revision"
    exit 0
fi

printf '%s\n' "$revision" >"$marker"
echo "recorded revision $revision"
