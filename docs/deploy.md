# Deployment

The `deploy/k8s` tree describes one Oh BOSs stand as Kustomize manifests. It
deploys Odoo only; the cluster, the ingress controller, cert-manager and (for
the bundled database) the CloudNativePG operator are provided by the cluster.

```
deploy/k8s/base/               Odoo Deployment, PVC, Services, Ingress, NetworkPolicies, scripts
deploy/k8s/components/cnpg/    optional CloudNativePG cluster `ohb-pg` and its NetworkPolicy
deploy/k8s/overlays/example/   placeholders showing everything an overlay must supply
deploy/stand.sh                `up` and `down` for the plain kubectl path
```

All resources are prefixed `ohb-`.

## Contract of the base

An overlay must provide:

- the namespace (the `namespace:` field of the overlay kustomization, plus the
  Namespace object or `CreateNamespace` in ArgoCD);
- Secret `ohb-db`, type `kubernetes.io/basic-auth`, keys `username` and
  `password`: the PostgreSQL role Odoo connects as;
- Secret `ohb-odoo`, key `admin_passwd`: the Odoo master password;
- the image tag, through the `images` field (`ghcr.io/302-digital/oh-boss`,
  full commit sha, never `latest`);
- ingress host, TLS issuer annotation and `ingressClassName`;
- the storage class of the filestore PVC, and of the database when the cnpg
  component is used;
- the namespace of the ingress controller, patched into the NetworkPolicy
  `ohb-odoo-from-ingress` (the base ships a visible placeholder).

Defaults in `ConfigMap ohb-settings` (`DB_HOST=ohb-pg-rw`, `DB_PORT=5432`,
`DB_NAME=ohb`, `ODOO_MODULES=ohb_common`) can be changed with a
`configMapGenerator` entry with `behavior: merge` in the overlay. With the cnpg
component the username in `ohb-db` must be `ohb`, because the component
bootstraps the database `ohb` owned by that role.

Create the secrets with values you generate; never commit them:

```
kubectl -n <namespace> create secret generic ohb-db \
  --type=kubernetes.io/basic-auth \
  --from-literal=username=ohb --from-literal=password="$(openssl rand -hex 24)"
kubectl -n <namespace> create secret generic ohb-odoo \
  --from-literal=admin_passwd="$(openssl rand -hex 24)"
```

Secrets can equally come from an operator (for example Vault Secrets Operator)
whose resources are part of the overlay; the pod waits in `ContainerCreating`
until they exist.

## What the pod does

1. initContainer `config` composes `/run/odoo/odoo.conf` (an in-memory
   emptyDir) from the image's `/etc/odoo/odoo.conf` plus database credentials,
   `admin_passwd`, `dbfilter`, `list_db = False`, `proxy_mode = True`,
   `workers = 0` and `with_demo = False`. Values are never echoed.
2. initContainer `migrate` waits for the database, then decides:
   - database empty, or a configured module not installed: `odoo -i <modules>`
     (first install, no demo data);
   - the marker `/var/lib/odoo/.ohb-revision` differs from the image's
     `OHB_REVISION`: `odoo -u <modules>` (upgrade);
   - otherwise nothing.
   The marker is written only after a run without `ERROR` or `CRITICAL` lines.
   A failed run fails the pod and is retried by Kubernetes.
3. The `odoo` container runs `odoo -c /run/odoo/odoo.conf`, bypassing the image
   entrypoint so that no credentials appear on the command line.

The Deployment uses one replica and the `Recreate` strategy because the
filestore volume is ReadWriteOnce. Every new image revision triggers an
upgrade of the configured modules on its first start.

The pod is pinned to `kubernetes.io/arch: amd64`: CI builds linux/amd64 only.
On a cluster without amd64 nodes the pod stays Pending instead of failing with
exec format errors. The pod runs as uid 100 and gid 101 (`fsGroup` 101); CI
prints `id` from the built image, check that output when the base image is
bumped.

## Two owners, never mixed

A stand has exactly one owner. Pick one path and keep it.

**ArgoCD path.** Create an `Application` whose source is your overlay
(kustomize path in a repository ArgoCD can read), with
`syncOptions: [CreateNamespace=true]`, the finalizer
`resources-finalizer.argocd.argoproj.io`, and automated sync with prune and
self-heal. Bring the stand up by applying the Application, tear it down by
deleting the Application (the finalizer cascades to all resources). Do not run
`stand.sh` against it; the script refuses when ArgoCD tracking is present.

**kubectl path.**

```
deploy/stand.sh up deploy/k8s/overlays/<name> [--context <ctx>]
deploy/stand.sh down deploy/k8s/overlays/<name> --context <ctx> --confirm <namespace>
```

`up` creates the namespace, applies the overlay, waits up to 10 minutes for both
secrets to exist (created by hand or by an operator such as Vault Secrets
Operator from resources in the overlay), then waits for the rollout (the first install can take many minutes). `down`
requires the expected kube context and the namespace typed again, refuses
protected namespaces and stands managed by ArgoCD, deletes the rendered
resources (including the PVC and, with the cnpg component, the database) and
the namespace last. Data is lost.

## First install and upgrade

First install: provide the secrets, apply the overlay (either path). The
database is empty, so `migrate` installs `ODOO_MODULES`. Log in at the ingress
host with the `admin` user; set its password immediately.

Upgrade: change the image tag in the overlay to the new full commit sha and
apply (ArgoCD syncs on commit). The pod is recreated, `migrate` runs `-u` and
records the new revision.

## Trying a PR image

CI publishes images only for pushes to `main` and manual runs, never for pull
requests. To try a PR branch: open the Actions tab, run the CI workflow
manually (`workflow_dispatch`) on the branch, wait for the `publish` job, take
the tag (the commit sha) from the job summary and set it as `newTag` in your
overlay.

## Registry

Images are published to `ghcr.io/302-digital/oh-boss:<full commit sha>`. A
package created by a workflow is private by default. Either make the package
public once in the organization settings (after the first publish), or add an
`imagePullSecret` in your overlay. The organization must also allow Actions to
create packages.

## Database manager exposure

- `list_db = False` disables the web database manager and selector, and in
  Odoo 19 also blocks the database management functions of the RPC `db`
  service (create, drop, duplicate, dump, restore, rename, change master
  password); this was checked in `odoo/service/db.py` of the 19.0 branch.
- The Ingress sends `/web/database`, `/xmlrpc/db` and `/xmlrpc/2/db` to a
  Service without endpoints, so those paths never reach Odoo.
- `dbfilter` is fixed to `^<DB_NAME>$`.
- `admin_passwd` must be a strong random value; it remains the second layer.
- `/jsonrpc` is not blocked because external API clients use it.

## Validation

`tools/validate_k8s.sh` (also run by CI) renders every kustomization that has
no remote resources and validates the output with
`kubeconform -strict -ignore-missing-schemas`. Custom resources such as the
CloudNativePG `Cluster` have no bundled schema and are skipped, so their
fields are not validated offline.
