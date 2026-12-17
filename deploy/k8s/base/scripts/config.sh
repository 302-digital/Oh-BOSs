#!/usr/bin/env bash
set -euo pipefail
umask 077

source_conf=/etc/odoo/odoo.conf
target_conf=/run/odoo/odoo.conf
managed='db_host|db_port|db_user|db_password|db_name|dbfilter|list_db|proxy_mode|workers|with_demo|admin_passwd'

for name in DB_HOST DB_PORT DB_USER DB_PASSWORD DB_NAME ADMIN_PASSWD; do
    value="${!name:-}"
    if [ -z "$value" ]; then
        echo "required variable $name is empty or unset" >&2
        exit 1
    fi
    case "$value" in
        *$'\n'* | *$'\r'*)
            echo "variable $name must be a single line" >&2
            exit 1
            ;;
    esac
done

if [[ ! "$DB_NAME" =~ ^[a-z0-9_]+$ ]]; then
    echo "DB_NAME must match [a-z0-9_]+" >&2
    exit 1
fi

{
    grep -Ev "^[[:space:]]*(${managed})[[:space:]]*=" "$source_conf" || true
    printf '\n'
    printf 'db_host = %s\n' "$DB_HOST"
    printf 'db_port = %s\n' "$DB_PORT"
    printf 'db_user = %s\n' "$DB_USER"
    printf 'db_password = %s\n' "$DB_PASSWORD"
    printf 'db_name = %s\n' "$DB_NAME"
    printf 'dbfilter = ^%s$\n' "$DB_NAME"
    printf 'admin_passwd = %s\n' "$ADMIN_PASSWD"
    printf 'list_db = False\n'
    printf 'proxy_mode = True\n'
    printf 'workers = 0\n'
    printf 'with_demo = False\n'
} >"$target_conf"

echo "composed $target_conf"
