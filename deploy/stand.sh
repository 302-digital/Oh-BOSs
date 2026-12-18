#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat >&2 <<'USAGE'
usage:
  stand.sh up <overlay-dir> --context <name>
  stand.sh down <overlay-dir> --context <name> --confirm <namespace>

Plain kubectl path only. Never use it for a stand owned by an ArgoCD Application.
USAGE
    exit 2
}

die() {
    echo "error: $*" >&2
    exit 1
}

render_namespace() {
    kubectl kustomize "$1" | awk '
        /^---$/ { kind = ""; ns = ""; next }
        /^kind: / { kind = $2 }
        /^  namespace: / { ns = $2 }
        kind == "Deployment" && ns != "" { print ns; exit }'
}

check_context() {
    local expected="$1" current
    current="$(kubectl config current-context)"
    if [ -n "$expected" ] && [ "$expected" != "$current" ]; then
        die "current context is '$current', expected '$expected'"
    fi
}

check_not_argocd() {
    local ns="$1" owner
    owner="$(kubectl -n "$ns" get deployment ohb-odoo --ignore-not-found \
        -o 'jsonpath={.metadata.annotations.argocd\.argoproj\.io/tracking-id}{.metadata.labels.app\.kubernetes\.io/instance}')"
    if [ -n "$owner" ]; then
        die "deployment ohb-odoo in '$ns' is managed by ArgoCD ($owner); do not mix the two paths"
    fi
}

[ "$#" -ge 2 ] || usage
command="$1"
overlay="$2"
shift 2

context=""
confirm=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --context)
            [ "$#" -ge 2 ] || usage
            context="$2"
            shift 2
            ;;
        --confirm)
            [ "$#" -ge 2 ] || usage
            confirm="$2"
            shift 2
            ;;
        *) usage ;;
    esac
done

[ -f "$overlay/kustomization.yaml" ] || die "no kustomization.yaml in $overlay"
namespace="$(render_namespace "$overlay")"
[ -n "$namespace" ] || die "overlay does not set a namespace on the ohb-odoo Deployment"

case "$command" in
    up)
        [ -n "$context" ] || die "--context is required for up"
        check_context "$context"
        check_not_argocd "$namespace"
        kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
        kubectl apply -k "$overlay"
        for secret in ohb-db ohb-odoo; do
            waited=0
            until kubectl -n "$namespace" get secret "$secret" >/dev/null 2>&1; do
                if [ "$waited" -ge 600 ]; then
                    die "secret $secret did not appear in namespace $namespace within 600s; see docs/deploy.md"
                fi
                sleep 5
                waited=$((waited + 5))
            done
        done
        kubectl -n "$namespace" rollout status deployment/ohb-odoo --timeout=30m
        ;;
    down)
        [ -n "$context" ] || die "--context is required for down"
        [ -n "$confirm" ] || die "--confirm <namespace> is required for down"
        check_context "$context"
        [ "$confirm" = "$namespace" ] || die "--confirm '$confirm' does not match overlay namespace '$namespace'"
        case "$namespace" in
            default | kube-system | kube-public | kube-node-lease | argocd)
                die "refusing to delete protected namespace $namespace"
                ;;
        esac
        check_not_argocd "$namespace"
        part_of="$(kubectl -n "$namespace" get deployment ohb-odoo --ignore-not-found \
            -o 'jsonpath={.metadata.labels.app\.kubernetes\.io/part-of}')"
        [ "$part_of" = "oh-boss" ] || die "deployment ohb-odoo with label part-of=oh-boss not found in $namespace"
        kubectl kustomize "$overlay" | kubectl delete --ignore-not-found --wait -f -
        kubectl delete namespace "$namespace" --ignore-not-found --wait
        ;;
    *) usage ;;
esac
