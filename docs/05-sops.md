# 5. Secrets in Git with SOPS

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

The TSIG and CA Secrets stored encrypted in this public repo, and
kustomize-controller decrypting them into the cluster.

**Secrets go in Git encrypted; only the cluster and you can open them.**

**Why:** refreshers 3 and 4 left two Secrets made by hand, which a rebuild
loses. With SOPS, Git holds every Secret too, and nothing in the cluster is
made by hand except the decryption key.

![sops encrypts to your key and the cluster key, Git holds ciphertext, kustomize-controller decrypts with Secret sops-age, and a plain Secret lands in the cluster](images/05-sops.svg)

## 1. Concepts

SOPS encrypts the *values* in a YAML file and leaves the keys readable, so a
Secret in Git still shows its name, namespace and field names, and diffs stay
meaningful.

It encrypts to one or more **age** keys, a modern replacement for GPG keys.
Every file is encrypted to every recipient listed, and any one private key
opens it, so nobody shares a private key: you have yours, the cluster has its
own, and a colleague would add theirs.

| Piece | Lives | Note |
| --- | --- | --- |
| Your private key | The login keyring (oo7 on Fedora 45, through the Secret Service API), read by sops through `SOPS_AGE_KEY_CMD` | Never a file on disk, never shared |
| The cluster's private key | Only Secret `flux-system/sops-age` | Made new with each cluster |
| Public keys | `.sops.yaml` | Anyone can encrypt with them |
| `.sops.yaml` | Repo root | Which files to encrypt, which fields, to which keys |
| Encrypted Secrets | `secrets/dev/*.yaml` | Safe to commit |

kustomize-controller decrypts at apply time, in memory, when a Kustomization
has `spec.decryption`. The plaintext only ever exists in the cluster's
Secret.

## 2. On EKS

SOPS with an AWS KMS key instead of age: `.sops.yaml` names the KMS ARN, and
kustomize-controller gets an IAM role allowed to decrypt with it. Nothing to
copy into the cluster by hand. The other common choice is External Secrets
Operator reading AWS Secrets Manager, so secrets never touch Git at all.

In a team on KMS, who can decrypt is an IAM permission on the key, not a list
of age keys: joining and leaving happen in IAM. age keys stay for break-glass
access, or for people outside AWS.

## 3. Prerequisites

![Prerequisites: the hand-made Secrets external-dns/externaldns-tsig (refresher 3) and cert-manager/local-ca (refresher 4), SOPS_AGE_KEY_CMD from dotfiles; sops, age, age-keygen, secret-tool, openssl, kubectl, flux, git, sofka or k9s](images/05-prerequisites.svg)

This refresher moves the two Secrets from [refresher 3](03-external-dns.md) and [refresher 4](04-cert-manager.md) into Git. `age-keygen` comes with `age`; `secret-tool` is in the image; tools from [refresher 0](00-tools.md). Check them:

```bash
kubectl --context k3d-dev get secret -n external-dns externaldns-tsig
kubectl --context k3d-dev get secret -n cert-manager local-ca
echo $SOPS_AGE_KEY_CMD
```

Expected: both Secrets listed, and `secret-tool lookup service sops-age`.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. kustomize-controller does the decrypting below.

By hand, an encrypted Secret is decrypted in a pipe, so the plaintext never
touches disk:

**Example only: don't run it**
```bash
sops --decrypt secret.yaml | kubectl --context k3d-dev apply -f -
```

Whoever runs that needs one of the private keys. With Flux only the cluster
does.

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Your key | The login keyring, `service sops-age` | By hand, once per machine |
| Secret | `flux-system/sops-age` | By hand, once per cluster: a new key each time |
| SOPS rules | | `.sops.yaml` |
| Secret, encrypted | `external-dns/externaldns-tsig` | `secrets/dev/external-dns-tsig.yaml` |
| Secret, encrypted | `cert-manager/local-ca` | `secrets/dev/cert-manager-local-ca.yaml` |
| Kustomization | `secrets` | `clusters/dev/secrets.yaml` |

### 5.1 Your key, in the keyring

**Change:** a new age key, stored only in the keyring. Only the
`AGE-SECRET-KEY-` line is stored; the public key can always be derived from
it.

```bash
age-keygen 2>/dev/null | grep '^AGE-SECRET-KEY-' \
  | secret-tool store --label="sops age key" service sops-age
secret-tool lookup service sops-age | age-keygen -y
```

Expected: your public key, `age1...`. sops runs `$SOPS_AGE_KEY_CMD` whenever
it needs to decrypt, so the private key is never written to a file. To see
the item: `secret-tool search --all service sops-age`, or Key Rack
(`app.drey.KeyRack`), the GNOME app for oo7.

> [!NOTE]
> No backup needed. Your key is what re-keys the files after a rebuild; lose
> it with the cluster and make two new keys (5.1 and 5.2), then redo 5.4
> from the sources: BIND has the TSIG key. The CA key exists only in Git,
> encrypted, so it's lost too: make and trust a new CA
> ([refresher 4](04-cert-manager.md)). In a team, a lost key means asking to be
> added again.

### 5.2 A key for the cluster

**Change:** a second age key, generated straight into Secret
`flux-system/sops-age` and kept nowhere else. kustomize-controller only
reads Secret keys ending in `.agekey`.

```bash
age-keygen 2>/dev/null | grep '^AGE-SECRET-KEY-' \
  | kubectl --context k3d-dev -n flux-system create secret generic sops-age \
      --from-file=age.agekey=/dev/stdin
kubectl --context k3d-dev -n flux-system get secret sops-age \
  -o jsonpath='{.data.age\.agekey}' | base64 -d | age-keygen -y
```

Expected: the cluster's public key.

### 5.3 Rules, so you don't pass flags each time

**Problem:** without a rules file, every encrypt spells out who and what:

**Example only**
```bash
sops --encrypt --in-place --age 'age1...,age1...' \
  --encrypted-regex '^(data|stringData)$' secret.yaml
```

**Change:** `.sops.yaml` holds those flags once. sops takes the first rule
whose `path_regex` matches the file.

**Write `.sops.yaml`**
```yaml
# .sops.yaml
creation_rules:
  - path_regex: secrets/.*\.yaml$
    encrypted_regex: ^(data|stringData)$
    # yours (step 1), then the cluster's (step 2)
    age: >-
      age1...,
      age1...
```

Replace both `age1...` with the real public keys, keeping the comma after the
first. Each command prints one:

```bash
secret-tool lookup service sops-age | age-keygen -y
kubectl --context k3d-dev -n flux-system get secret sops-age \
  -o jsonpath='{.data.age\.agekey}' | base64 -d | age-keygen -y
```

| Field | Why |
| --- | --- |
| `path_regex` | Which files the rule covers: any `.yaml` under `secrets/`. A file matching no rule won't encrypt without flags. |
| `encrypted_regex` | Only values under `data` and `stringData` are encrypted. `kind` and `metadata` stay readable, so the API server accepts the file and a reviewer can tell what it is. |
| `age: >-` | The recipients. `>-` folds the lines into one string, `age1..., age1...`, which sops splits on commas. |

> [!IMPORTANT]
> sops reads this file only when it encrypts a file or re-keys one. Each
> encrypted file records its own recipients in its `sops:` block, so editing
> `.sops.yaml` changes nothing already in Git. Adding or removing a recipient
> is always two steps: edit the rules, then `sops updatekeys` every file
> (exercises 2 and 3).

sops looks for `.sops.yaml` from the current directory upwards; the commands
pass `--config .sops.yaml` to be explicit.

### 5.4 The hand-made Secrets as encrypted files

**Change:** each Secret piped from `kubectl --dry-run` straight into sops, so
the plaintext never touches disk. `--filename-override` tells sops which
path the output is for, so the rule's `path_regex` still matches. If sops
fails, the file is left empty, never plaintext.

The TSIG Secret:

```bash
mkdir -p secrets/dev
f=secrets/dev/external-dns-tsig.yaml
kubectl --context k3d-dev -n external-dns create secret generic externaldns-tsig \
  --from-literal=secret="$(kubectl --context k3d-dev -n dns get secret externaldns-tsig \
    -o jsonpath='{.data.secret}' | base64 -d)" \
  --dry-run=client -o yaml \
  | sops --config .sops.yaml encrypt --filename-override "$f" > "$f"
```

The CA:

```bash
f=secrets/dev/cert-manager-local-ca.yaml
d=~/.local/share/kube-local-ca
kubectl --context k3d-dev -n cert-manager create secret tls local-ca \
  --cert="$d/ca.pem" --key="$d/ca-key.pem" \
  --dry-run=client -o yaml \
  | sops --config .sops.yaml encrypt --filename-override "$f" > "$f"
cat "$f"
```

Expected: `data` is ciphertext, `metadata` is readable, and a `sops:` block
at the end records how to decrypt it.

**Problem:** the CA key is still on disk in plain text, where any process
running as you can read it.

**Change:** check the encrypted copy decrypts to the same key, then delete
the plain one. `ca.pem` stays: it's public, and refresher 4's trust steps use
it.

```bash
sops decrypt --extract '["data"]["tls.key"]' "$f" | base64 -d | openssl pkey -pubout | sha256sum
openssl pkey -in "$d/ca-key.pem" -pubout | sha256sum
rm "$d/ca-key.pem"
```

Expected: the same hash twice. To sign something by hand later, decrypt it
the same way.

### 5.5 The Kustomization that decrypts

**Problem:** Kustomization `flux-system` applies `clusters/dev/` with no
decryption, so encrypted files can't go there.

**Change:** a Kustomization `secrets` for `./secrets/dev`, with
`spec.decryption` naming Secret `sops-age`.

**Write `clusters/dev/secrets.yaml`**
```yaml
# clusters/dev/secrets.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: secrets
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-base          # creates the namespaces
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./secrets/dev
  prune: true
  decryption:
    provider: sops
    secretRef:
      name: sops-age
```

## 6. Deploy

Check nothing under `secrets/` is plaintext or empty first; this prints any
file without a `sops:` block:

```bash
grep -L '^sops:' secrets/dev/*.yaml
```

Expected: no output. Then:

```bash
git add .sops.yaml clusters/dev/secrets.yaml secrets/
git commit -m "Encrypted secrets with SOPS"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
```

## 7. Verify

```bash
kubectl --context k3d-dev -n flux-system get kustomization secrets
kubectl --context k3d-dev -n external-dns get secret externaldns-tsig -o yaml
```

Expected: Kustomization `secrets` Ready, and the Secret's value matching
BIND's. Its `kustomize.toolkit.fluxcd.io` labels show kustomize-controller
has taken over the Secret made by hand.

sofka / k9s: `:kustomizations flux-system`, then `:secrets external-dns`,
`x`. Who owns it: sofka `:gitops` on the Secret; k9s `Shift-q` (dotfiles
plugin).

## 8. Experiment: a throwaway Secret

Committed encrypted, removed at the end:

```bash
f=secrets/dev/demo.yaml
kubectl --context k3d-dev -n default create secret generic demo \
  --from-literal=password=hunter2 --dry-run=client -o yaml \
  | sops --config .sops.yaml encrypt --filename-override "$f" > "$f"
git add secrets/dev/demo.yaml
git commit -m "SOPS demo secret"
git push
flux --context k3d-dev reconcile kustomization secrets --with-source
kubectl --context k3d-dev -n default get secret demo -o jsonpath='{.data.password}' | base64 -d
```

Expected: `hunter2`, decrypted by kustomize-controller.

sofka / k9s: `:secrets default`, `x` on `demo`

| Do | Result |
| --- | --- |
| `sops set secrets/dev/demo.yaml '["data"]["password"]' "\"$(printf hunter3 \| base64)\""`, then `git diff` | Only that value's ciphertext and `sops.mac` change. `sops <file>` does the same in your editor, decrypted, and re-encrypts on save. |
| Encrypt a copy without `encrypted_regex`, in `~/repos/personal/scratch/05/` | Every value is encrypted, `metadata.name` too: the API server rejects the file, and a reviewer can't tell what it is. |
| `env -u SOPS_AGE_KEY_CMD sops --decrypt secrets/dev/demo.yaml` | Fails, as on any machine without a key. The cluster doesn't notice: it has its own. |
| `SOPS_AGE_KEY="$(kubectl --context k3d-dev -n flux-system get secret sops-age -o jsonpath='{.data.age\.agekey}' \| base64 -d)" env -u SOPS_AGE_KEY_CMD sops --decrypt secrets/dev/demo.yaml` | Works too: the cluster's key alone opens the file, as yours does. |

Remove it:

```bash
git rm secrets/dev/demo.yaml
git commit -m "Drop the SOPS demo secret"
git push
flux --context k3d-dev reconcile kustomization secrets --with-source
kubectl --context k3d-dev -n default get secret demo
```

Expected: `NotFound`: `prune` deleted it.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| An encrypted file under `clusters/dev/` fails to apply | Kustomization `flux-system` has no `spec.decryption` | Keep Secrets under `secrets/` |
| Kustomization `secrets` fails with a decryption error after a rebuild | The new cluster has a new key; Git's files are encrypted to the old one | 5.2, then exercise 2's re-key. `kubectl --context k3d-dev -n flux-system describe kustomization secrets` shows the error; sofka `X` on it |
| ExternalDNS updates fail after a rebuild | `bootstrap.sh` couldn't decrypt `secrets/dev/external-dns-tsig.yaml` (keyring locked, key lost), so it made BIND a new key | Redo 5.4's TSIG block and push |
| `sops --encrypt` fails on an existing file | It's already encrypted | `sops <file>` to edit it |
| An empty file under `secrets/` | An encrypt failed, usually because `.sops.yaml` still has the `age1...` placeholders | Fix `.sops.yaml`; `grep -L '^sops:' secrets/dev/*.yaml` before `git add` |
| "no key could decrypt" on your machine | `SOPS_AGE_KEY_CMD` is unset or the keyring is locked (over SSH, say), so sops falls back to `~/.config/sops/age/keys.txt` | Unlock the keyring; check `echo $SOPS_AGE_KEY_CMD` |
| The same error with `SOPS_AGE_KEY_CMD` set | sops runs it without a shell, so a pipe in it fails | Keep it one command |
| Under Hyprland, `secret-tool lookup service sops-age` prints nothing | No keyring is running: GNOME's session starts `oo7-daemon` (the Secret Service), Hyprland doesn't | Dotfiles' `hyprland.lua` starts it at login, so log in again. `busctl --user list \| grep org.freedesktop.secrets` shows it running |

## 10. Exercises

1. Edit the TSIG Secret with `sops secrets/dev/external-dns-tsig.yaml`, push,
   and watch ExternalDNS's updates start failing. Put it back.
2. Rebuild the cluster. Its key went with it, and Git's files are still
   encrypted to the old one. Make a new key (5.2), replace the cluster's
   public key in `.sops.yaml`, re-key every file with your own key, commit
   and push. Everything else comes back on its own.

   ```bash
   for f in secrets/dev/*.yaml; do
     sops --config .sops.yaml updatekeys -y "$f"
   done
   ```

3. Harder: a colleague joins, then leaves. Store a second key as
   `service sops-age-colleague` (5.1), add its public key to `.sops.yaml`,
   re-key, and prove it decrypts on its own with
   `SOPS_AGE_KEY_CMD='secret-tool lookup service sops-age-colleague'`. Then
   remove it and re-key again. Why isn't that enough? Finish with
   `secret-tool clear service sops-age-colleague`.

   **Answer:** their key still opens every earlier commit in Git history.
   When someone leaves, rotate the values themselves, not just the keys.

## 11. Summary

- SOPS encrypts only `data` and `stringData`, to every age key in
  `.sops.yaml`; any one private key decrypts.
- Your key is in the keyring; the cluster's is only in Secret `sops-age`,
  new with each cluster.
- Kustomization `secrets` decrypts `secrets/dev/` at apply time.
- Adding or removing a key is two steps: `.sops.yaml`, then `sops
  updatekeys`.
- [Refresher 6](06-flux-operator.md) hands Flux itself to Flux Operator.

**Further reading**

- [Flux guide: manage Kubernetes secrets with SOPS](https://fluxcd.io/flux/guides/mozilla-sops/)
- [SOPS](https://github.com/getsops/sops)
- [age](https://github.com/FiloSottile/age)
