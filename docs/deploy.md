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
- Secret `ohb-odoo`, keys `admin_passwd` (the Odoo master password) and
  `admin_user_password` (the initial password of the `admin` user, at least 12
  characters, a single line);
- the image tag, through the `images` field (`ghcr.io/302-digital/oh-boss`,
  full commit sha, never `latest`);
- ingress host, TLS issuer annotation and `ingressClassName`;
- the storage class of the filestore PVC, and of the database when the cnpg
  component is used;
- the namespace of the ingress controller, patched into the NetworkPolicies
  `ohb-odoo-from-ingress` and `ohb-acme-solver-from-ingress` (the base ships a
  visible placeholder). The second policy lets the controller reach cert-manager
  HTTP-01 solver pods on port 8089; DNS-01 issuers do not need it;
- with the cnpg component, the namespace of the CloudNativePG operator, patched
  into the NetworkPolicy `ohb-pg-ingress` (third ingress rule, default
  `cnpg-system`).

Defaults in `ConfigMap ohb-settings` (`DB_HOST=ohb-pg-rw`, `DB_PORT=5432`,
`DB_NAME=ohb`, `ODOO_MODULES=ohb_common`) can be changed with a
`configMapGenerator` entry with `behavior: merge` in the overlay. `DB_NAME` must match
`[a-z0-9_]+` (it is used in the `dbfilter` regex).
`ODOO_MODULES` is a comma-separated list; spaces, empty items and duplicates are
ignored. With the cnpg
component the username in `ohb-db` must be `ohb`, because the component
bootstraps the database `ohb` owned by that role.

Create the secrets with values you generate; never commit them:

```
kubectl -n <namespace> create secret generic ohb-db \
  --type=kubernetes.io/basic-auth \
  --from-literal=username=ohb --from-literal=password="$(openssl rand -hex 24)"
kubectl -n <namespace> create secret generic ohb-odoo \
  --from-literal=admin_passwd="$(openssl rand -hex 24)" \
  --from-literal=admin_user_password="$(openssl rand -hex 24)"
```

Secrets can equally come from an operator (for example Vault Secrets Operator)
whose resources are part of the overlay; the pod waits in
`CreateContainerConfigError` until they exist.

## What the pod does

1. initContainer `config` composes `/run/odoo/odoo.conf` (an in-memory
   emptyDir) from the image's `/etc/odoo/odoo.conf` plus database credentials,
   `admin_passwd`, `dbfilter`, `list_db = False`, `proxy_mode = True`,
   `workers = 0` and `with_demo = False`. Values are never echoed.
2. initContainer `migrate` waits for the database, then decides:
   - database not initialised: `odoo -i <all modules>` (first install, no demo
     data);
   - otherwise it computes the configured modules that are not installed
     (missing) and those that are. If any is missing or the marker
     `/var/lib/odoo/.ohb-revision` differs from the image's `OHB_REVISION`, one
     call runs `odoo [-i <missing>] [-u <installed>]`;
   - otherwise no module work.
   In every case, including the last one, `odoo shell` (no HTTP server) sets the password of the
   `admin` user (`base.user_admin`) from the environment variable
   `ADMIN_USER_PASSWORD`, which comes from `ohb-odoo` key `admin_user_password`
   through `secretKeyRef`. The Python snippet arrives on stdin and reads the
   value from `os.environ`; the value is never on a command line, in a log or
   in a file. The password is written only if `admin` still has the default
   password `admin`, so a password changed later in the UI is never
   overwritten, and the step is idempotent. `migrate` fails before touching the
   database if the variable is empty, unset, shorter than 12 characters or
   multiline, on every start.
   The marker is written only after a run without `ERROR` or `CRITICAL` lines
   and a successful password step. If the password step fails after the
   install succeeded, the marker is missing, so the next start runs `-u` and
   the password step again and sets the password.
3. The `odoo` container runs `odoo -c /run/odoo/odoo.conf`, bypassing the image
   entrypoint so that no credentials appear on the command line.

The Deployment uses one replica and the `Recreate` strategy because the
filestore volume is ReadWriteOnce. Every new image revision triggers an
upgrade of the configured modules on its first start.

Both init containers have resource requests and limits (`migrate` the same as
`odoo`), as namespaces with a quota require.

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
deploy/stand.sh up deploy/k8s/overlays/<name> --context <ctx>
deploy/stand.sh down deploy/k8s/overlays/<name> --context <ctx> --confirm <namespace>
```

`up` requires the expected kube context, creates the namespace, applies the overlay, waits up to
10 minutes for both
secrets to exist (created by hand or by an operator such as Vault Secrets
Operator from resources in the overlay), then waits for the rollout (the first install can take
many minutes). `down`
requires the expected kube context and the namespace typed again, refuses
protected namespaces and stands managed by ArgoCD, deletes the rendered
resources (including the PVC and, with the cnpg component, the database) and
the namespace last. Data is lost.

## First install and upgrade

First install: provide the secrets, apply the overlay (either path). The
database is empty, so `migrate` installs `ODOO_MODULES`. Log in at the ingress
host with the `admin` user and the password from `admin_user_password`. A
stand never starts with `admin`/`admin`.

Public sign-up is closed by default. `auth_signup` (pulled in by `portal`,
`website` and, through the sales modules, by Oh BOSs itself) ships with
`auth_signup.invitation_scope = b2c`, which lets anyone create a portal user.
The common-layer module `ohb_signup_policy` depends on `auth_signup`, is
`auto_install`, and sets the parameter to `b2b` (invitation only) once, in
`noupdate` data that Odoo runs only when the module is installed. An upgrade
never touches it again, so an owner who turns sign-up on (Settings, Customer
Account, Free sign up) keeps that choice. CI proves it: `tools/run_tests.sh`
installs `ohb_common,ohb_sales_screen` on a fresh database, checks that
`ohb_signup_policy` was installed automatically with `b2b`, and its
`assert-*` steps fail if sign-up is open.

Auto-install happens only when a module is installed that brings in
`auth_signup`. A database that already has `auth_signup` installed and gets
this image does not install `ohb_signup_policy` on `-u`, and `migrate`
installs only what `ODOO_MODULES` lists. Add `ohb_signup_policy` to
`ODOO_MODULES` on such stands: the next start installs it and closes sign-up
once (an owner choice of `b2c` made earlier is overwritten at that moment). A
stand that already set `b2b` by hand needs nothing, but listing the module is
harmless. The default `ODOO_MODULES=ohb_common` does not install
`auth_signup`, so it needs no change.

Later installs: installing from the UI any app that depends on `mail` pulls in
`auth_signup`, and the policy auto-installs with it, provided the database's
module list knows the module (`migrate`'s `-u` refreshes the list on every
image revision).

`--reinit` of `ohb_signup_policy` or `auth_signup` reloads data in init mode
and resets the parameter to `b2b`, overriding an owner's `b2c`.

Known gap (storefront): once `website` is installed, it overrides
`_get_signup_invitation_scope` to return `current_website.auth_signup_uninvited
or super()`. That website field has only `b2b`/`b2c` and defaults to `b2b`, so
the parameter is no longer read. `website_sale`'s `post_init_hook` sets every
website to `b2c`, and `website_forum` data sets the parameter to `b2c`. With
`website_sale` this module therefore does not close sign-up, and the
parameter-only CI check would still pass. The storefront work must add an
`auto_install` bridge (depends on `ohb_signup_policy` and `website_sale`) that
sets every existing and new website to `b2b`, and extend the CI sign-up check
to every website's `auth_signup_uninvited`.

Known issue: `/web/reset_password` answers "No account found for this login"
for an unknown login, so anyone can learn whether a login exists. No fix yet.

Upgrade: the Secret `ohb-odoo` must contain the key `admin_user_password`
before you move a stand to an image that has this contract. The reference is a
required `secretKeyRef`, so an existing stand whose `ohb-odoo` lacks the key
stops in `CreateContainerConfigError`. Add the key to the Secret source (the
Secret itself, or the Vault entry or other store that feeds it) first. On a
stand that still has the default password this sets it on the first start; on
a stand whose password was already changed it is left alone.

Change the image tag in the overlay to the new full commit sha and
apply (ArgoCD syncs on commit). The pod is recreated, `migrate` runs `-u` and
records the new revision.

## Recovery

There are no backups yet; they are future work. On a dev stand:

- First install failed (the `migrate` init container keeps failing and the
  database is half-initialised): fix the cause, then reset. With the cnpg
  component, delete the `Cluster` `ohb-pg` and its PVCs so it bootstraps an
  empty database again, delete the PVC `ohb-filestore`, and re-apply the
  overlay. For an external database, drop and recreate the empty database.
- Upgrade failed: the database may be half-upgraded. Restore it from a dump you
  took before the upgrade, or reset it as above. Do not just roll back the image
  tag: the marker is written only after a clean run, so it still holds the old
  revision, the rolled-back image matches it, and `migrate` will not touch the
  half-upgraded database again. After a restore or reset, set the intended tag
  and apply.

## Trying a PR image

CI publishes images only for pushes to `main` and manual runs, never for pull
requests. To try a PR branch: open the Actions tab, run the CI workflow
manually (`workflow_dispatch`) on the branch, wait for the `publish` job, take
the tag (the commit sha) from the job summary and set it as `newTag` in your
overlay. A manual run uses the workflow file from the selected branch, so a
branch that modifies the workflow can publish; this requires write access to the
repository.

Under `cancel-in-progress: false` a queued run of `main` can be superseded by a
newer one, so not every commit on `main` is necessarily published. Check the
registry before using a sha.

Prefer pinning a stand to the digest printed in the job summary
(`newDigest` in the kustomize `images` entry) over the tag.

## Registry

Images are published to `ghcr.io/302-digital/oh-boss:<full commit sha>`. A
package created by a workflow is private by default. Either make the package
public once in the organization settings (after the first publish), or add an
`imagePullSecret` in your overlay. The organization must also allow Actions to
create packages. The publish job fails (rather than overwriting) if it cannot
tell whether the tag already exists.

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

## Operational notes

- Avoid rotating the `ohb-db` password on a running stand: whether CloudNativePG
  syncs the owner role password from the secret, and how that interacts with an
  operator refreshing the secret, is unverified.
- The NetworkPolicies select the ingress controller by namespace. If the
  controller runs with `hostNetwork`, the policies will not match (unverified);
  adjust them in the overlay.
- The CloudNativePG image is pinned by digest in the component
  (`ghcr.io/cloudnative-pg/postgresql:16@sha256:...`); bump it deliberately.

## Validation

`tools/validate_k8s.sh` (also run by CI) renders every kustomization that has
no remote resources and validates the output with
`kubeconform -strict -ignore-missing-schemas`. Custom resources such as the
CloudNativePG `Cluster` have no bundled schema and are skipped, so their
fields are not validated offline.
