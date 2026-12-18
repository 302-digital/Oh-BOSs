# shellcheck shell=bash
# shellcheck disable=SC2034,SC2154

pack_sql() {
    docker exec "$db_container" psql -U odoo -d "$1" -qtAX -F '|' -c "$2"
}

pack_check() {
    local step="$1"
    local message="$2"
    shift 2
    if ! "$@"; then
        echo "FAIL $step: $message" >&2
        failed=1
    fi
}

run_country_pack_tests() {
    local manifest module country chart currency language db_name step forbidden_names
    local started installed_upper apply_log rows row companies taxes languages

    forbidden_names=""
    for manifest in "$root"/addons/common/*/__manifest__.py "$root"/addons/niche/*/__manifest__.py; do
        [ -f "$manifest" ] || continue
        forbidden_names+="${forbidden_names:+,}'$(basename "$(dirname "$manifest")")'"
    done

    for manifest in "$root"/addons/base/ohb_country_*/__manifest__.py; do
        [ -f "$manifest" ] || continue
        module="$(basename "$(dirname "$manifest")")"
        if ! read -r country chart currency language < <(python3 -c '
import ast, sys
pack = ast.literal_eval(open(sys.argv[1]).read())["ohb_country_pack"]
print(pack["country"], pack["chart_template"], pack["currency"], pack["language"])
' "$manifest"); then
            echo "FAIL $module: cannot read the ohb_country_pack descriptor" >&2
            failed=1
            continue
        fi

        db_name="${module}_test"
        step="pack-${module}-test"
        docker exec "$db_container" createdb -U odoo "$db_name"
        run_odoo "$step" -i "$module" --test-enable --test-tags "/${module},/ohb_country"
        started="$(grep -cE " odoo\.addons\.(${module}|ohb_country)\.tests\.[A-Za-z0-9_.]+: Starting " \
            "$log_dir/$step.log" || true)"
        pack_check "$step" "no test executed for $module" \
            grep -qE " odoo\.addons\.${module}\.tests\.[A-Za-z0-9_.]+: Starting " "$log_dir/$step.log"
        pack_check "$step" "no test executed for ohb_country" \
            grep -qE " odoo\.addons\.ohb_country\.tests\.[A-Za-z0-9_.]+: Starting " "$log_dir/$step.log"
        installed_upper=""
        if [ -n "$forbidden_names" ]; then
            installed_upper="$(pack_sql "$db_name" "select string_agg(name, ',') from ir_module_module
                where state = 'installed' and name in (${forbidden_names})")"
        fi
        pack_check "$step" "common or niche modules installed: $installed_upper" test -z "$installed_upper"

        db_name="${module}_apply"
        step="pack-${module}-apply"
        docker exec "$db_container" createdb -U odoo "$db_name"
        run_odoo "pack-${module}-install" -i "$module"
        apply_log="$log_dir/$step.log"
        echo "== $step: apply('$country') through odoo shell"
        PASSWORD="$db_password" OHB_COUNTRY="$country" docker run --rm -i --name "${prefix}-${step}" \
            --network "$network" -e HOST="$db_container" -e PORT=5432 -e USER=odoo -e PASSWORD \
            -e OHB_COUNTRY "$image" odoo shell -d "$db_name" --no-http >"$apply_log" 2>&1 <<'PY' || true
import os

code = os.environ["OHB_COUNTRY"]
country = env.ref("base." + code)
fresh = env["res.company"].create({"name": "Country pack check", "country_id": country.id})
packs = env["ohb.country.pack"]
packs.apply(code)
packs.apply(code, company=fresh)
env.cr.commit()
print("ohb-apply: ok")
PY
        pack_check "$step" "apply failed, see $apply_log" grep -q '^ohb-apply: ok' "$apply_log"
        if grep -E "$error_line" "$apply_log" >&2; then
            echo "FAIL $step: ERROR or CRITICAL lines in $apply_log" >&2
            failed=1
        fi

        rows="$(pack_sql "$db_name" "select cur.name, c.chart_template,
                c.account_sale_tax_id is null, c.account_purchase_tax_id is null,
                (select count(*) from account_tax t where t.company_id = c.id and t.active)
            from res_company c join res_currency cur on cur.id = c.currency_id order by c.id")"
        companies=0
        taxes=0
        while IFS='|' read -r -a row; do
            [ "${#row[@]}" -eq 5 ] || continue
            companies=$((companies + 1))
            taxes=$((taxes + row[4]))
            pack_check "$step" "company $companies: currency ${row[0]}, expected $currency" \
                test "${row[0]}" = "$currency"
            pack_check "$step" "company $companies: chart ${row[1]}, expected $chart" \
                test "${row[1]}" = "$chart"
            pack_check "$step" "company $companies: default sale or purchase tax is set" \
                test "${row[2]}${row[3]}" = "tt"
            pack_check "$step" "company $companies: no active tax" test "${row[4]}" -gt 0
        done <<<"$rows"
        pack_check "$step" "expected 2 companies, found $companies" test "$companies" -eq 2
        languages="$(pack_sql "$db_name" "select count(*) from res_lang where active
            and code in ('en_US', 'ru_RU', '${language}')")"
        pack_check "$step" "expected 3 active languages, found $languages" test "$languages" -eq 3

        echo "country pack $module ($country): $started tests started," \
            "$companies companies applied, $taxes active taxes, $languages languages active"
    done
}
