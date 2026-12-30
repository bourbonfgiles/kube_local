"""Card diagrams for the docs, as SVGs that follow GitHub's light and dark theme.

Run from anywhere: python3 docs/images/cards.py
Every diagram is defined at the bottom of this file; edit the text there and
rerun. It warns when text is likely too long for its card.
"""
import pathlib
from html import escape as e

OUT = pathlib.Path(__file__).parent
W = 900
SANS = '-apple-system, "Segoe UI", "Noto Sans", Helvetica, Arial, sans-serif'
MONO = 'ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace'
STYLE = f"""  <style>
    .frame {{ fill: none; stroke: #d0d7de; }}
    .card {{ fill: #f6f8fa; stroke: #d0d7de; }}
    .done {{ fill: #dafbe1; stroke: #aceebb; }}
    .warn {{ fill: #fff8c5; stroke: #eac54f; }}
    .chip {{ fill: none; stroke: #d0d7de; }}
    .pick {{ fill: #0969da; stroke: #0969da; }}
    .head {{ fill: #1f2328; font: 600 17px {SANS}; }}
    .title {{ fill: #1f2328; font: 600 18px {SANS}; }}
    .ctrl {{ fill: #0969da; font: 13px {MONO}; }}
    .desc {{ fill: #59636e; font: 14px {SANS}; }}
    .chipt {{ fill: #59636e; font: 14px {MONO}; }}
    .pickt {{ fill: #ffffff; font: 600 14px {MONO}; }}
    .arrow {{ stroke: #59636e; stroke-width: 1.5; fill: none; }}
    .tip {{ fill: #59636e; }}
    .c {{ text-anchor: middle; }}
    @media (prefers-color-scheme: dark) {{
      .frame {{ stroke: #3d444d; }}
      .card {{ fill: #151b23; stroke: #3d444d; }}
      .done {{ fill: #12261e; stroke: #1f4a33; }}
      .warn {{ fill: #272115; stroke: #4d3f1a; }}
      .chip {{ stroke: #3d444d; }}
      .pick {{ fill: #1f6feb; stroke: #1f6feb; }}
      .head, .title {{ fill: #f0f6fc; }}
      .ctrl {{ fill: #4493f8; }}
      .desc, .chipt {{ fill: #9198a1; }}
      .arrow {{ stroke: #9198a1; }}
      .tip {{ fill: #9198a1; }}
    }}
  </style>
"""
# Rough average glyph widths, for overflow warnings
PX = {'title': 10.0, 'desc': 7.1, 'ctrl': 7.9, 'chipt': 8.5}
current = ''


def fits(text, cls, room):
    if len(text) * PX[cls] > room:
        print(f'  warning: {current}: "{text}" may not fit ({cls}, {room:.0f}px)')


def svg(name, title, h, body):
    global current
    doc = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}" role="img" aria-labelledby="t">\n'
           f'  <title id="t">{e(title)}</title>\n{STYLE}\n'
           f'  <rect class="frame" x="1" y="1" width="{W-2}" height="{h-2}" rx="14"/>\n'
           f'  <text class="head" x="24" y="36">{e(title)}</text>\n{body}</svg>\n')
    (OUT / f'{name}.svg').write_text(doc)
    print(f'{name}.svg')


def tip(x, y):
    return f'  <path class="tip" d="M{x-6} {y} L{x+6} {y} L{x} {y+8} Z"/>\n'


def flow(name, title, steps):
    """Cards top to bottom. A step is (title, mono, description, class), or a
    list of those to sit side by side. A single step after a row may add a
    fifth item: the indexes of the row's cards that arrow into it."""
    global current
    current = name
    ch, gap, y, out = 84, 40, 60, []
    rows = [s if isinstance(s, list) else [s] for s in steps]
    prev = None
    for row in rows:
        n = len(row)
        cw = (W - 48 - 16 * (n - 1)) / n
        cx = [24 + i * (cw + 16) + cw / 2 for i in range(n)]
        if prev:
            a = y - gap
            pcx, pn = prev
            if pn == 1 and n == 1:
                out.append(f'  <path class="arrow" d="M{cx[0]} {a+8} V{a+26}"/>\n' + tip(cx[0], a + 26))
            elif pn == 1:
                out.append(f'  <path class="arrow" d="M{pcx[0]} {a+8} V{a+16} M{cx[0]} {a+16} H{cx[-1]}"/>\n')
                for x in cx:
                    out.append(f'  <path class="arrow" d="M{x} {a+16} V{a+26}"/>\n' + tip(x, a + 26))
            else:
                src = row[0][4] if n == 1 and len(row[0]) > 4 else range(pn)
                xs = [pcx[i] for i in src]
                for x in xs:
                    out.append(f'  <path class="arrow" d="M{x} {a+8} V{a+16}"/>\n')
                to = cx[0] if n == 1 else None
                if to is not None:
                    lo, hi = min(xs + [to]), max(xs + [to])
                    out.append(f'  <path class="arrow" d="M{lo} {a+16} H{hi} M{to} {a+16} V{a+26}"/>\n' + tip(to, a + 26))
        for i, card in enumerate(row):
            t, m, d, cls = card[:4]
            x = 24 + i * (cw + 16)
            for text, k in ((t, 'title'), (m, 'ctrl'), (d, 'desc')):
                fits(text, k, cw - 32)
            out.append(f'  <rect class="{cls}" x="{x}" y="{y}" width="{cw}" height="{ch}" rx="10"/>\n'
                       f'  <text class="title c" x="{cx[i]}" y="{y+28}">{e(t)}</text>\n'
                       f'  <text class="ctrl c" x="{cx[i]}" y="{y+50}">{e(m)}</text>\n'
                       f'  <text class="desc c" x="{cx[i]}" y="{y+70}">{e(d)}</text>\n')
        prev = (cx, n)
        y += ch + gap
    svg(name, title, y - gap + 24, ''.join(out))


def pills(items, x0, y, right, cls='chip', tcls='chipt'):
    """Wrapping pills from x0; returns (svg, bottom y)."""
    out, x = [], x0
    for t in items:
        w = 24 + PX['chipt'] * len(t)
        if x + w > right:
            x, y = x0, y + 44
        out.append(f'  <rect class="{cls}" x="{x}" y="{y}" width="{w}" height="34" rx="17"/>\n'
                   f'  <text class="{tcls} c" x="{x+w/2}" y="{y+22}">{e(t)}</text>\n')
        x += w + 10
    return ''.join(out), y + 34


def checklist(name, title, rows, tools_title='', tools=()):
    """rows: (need, detail, badge)"""
    global current
    current = name
    rh, gap, y, out = 72, 12, 60, []
    for need, d, badge in rows:
        bw = max(120, 28 + PX['ctrl'] * len(badge))
        fits(need, 'title', W - 48 - bw - 60)
        fits(d, 'desc', W - 48 - bw - 60)
        out.append(f'  <rect class="card" x="24" y="{y}" width="{W-48}" height="{rh}" rx="10"/>\n'
                   f'  <text class="title" x="44" y="{y+31}" style="font-size:17px">{e(need)}</text>\n'
                   f'  <text class="desc" x="44" y="{y+53}">{e(d)}</text>\n'
                   f'  <rect class="chip" x="{W-44-bw}" y="{y+18}" width="{bw}" height="36" rx="18"/>\n'
                   f'  <text class="ctrl c" x="{W-44-bw/2}" y="{y+41}" style="font-size:14px">{e(badge)}</text>\n')
        y += rh + gap
    if tools:
        y += 14
        out.append(f'  <text class="head" x="24" y="{y+10}">{e(tools_title)}</text>\n')
        p, y = pills(tools, 24, y + 28, W - 24)
        out.append(p)
        y += 24
    else:
        y += 24 - gap
    svg(name, title, y, ''.join(out))


def bands(name, title, rows):
    """Stacked cards, each with a title, a line, and wrapping pills.
    rows: (title, description, pills, class)"""
    global current
    current = name
    gap, y, out = 12, 60, []
    for t, d, items, cls in rows:
        fits(t, 'title', W - 88)
        fits(d, 'desc', W - 88)
        p, bottom = pills(items, 44, y + 66, W - 44)
        h = bottom - y + 18
        out.append(f'  <rect class="{cls}" x="24" y="{y}" width="{W-48}" height="{h}" rx="10"/>\n'
                   f'  <text class="title" x="44" y="{y+30}">{e(t)}</text>\n'
                   f'  <text class="desc" x="44" y="{y+52}">{e(d)}</text>\n' + p)
        y += h + gap
    svg(name, title, y - gap + 24, ''.join(out))


def grid(name, title, tags, rows):
    """One row per option, a pill per tag, the chosen one filled.
    rows: (option, description, chosen tag)"""
    global current
    current = name
    rh, gap, y, out = 72, 12, 60, []
    cw = 150
    cx0 = W - 44 - 3 * cw - 2 * 16
    for p, d, pick in rows:
        out.append(f'  <rect class="card" x="24" y="{y}" width="{W-48}" height="{rh}" rx="10"/>\n'
                   f'  <text class="ctrl" x="44" y="{y+30}" style="font-size:15px">{e(p)}</text>\n'
                   f'  <text class="desc" x="44" y="{y+52}">{e(d)}</text>\n')
        for i, t in enumerate(tags):
            x = cx0 + i * (cw + 16)
            on = t == pick
            out.append(f'  <rect class="{"pick" if on else "chip"}" x="{x}" y="{y+18}" width="{cw}" height="36" rx="18"/>\n'
                       f'  <text class="{"pickt" if on else "chipt"} c" x="{x+cw/2}" y="{y+41}">{e(t)}</text>\n')
        y += rh + gap
    svg(name, title, y - gap + 24, ''.join(out))


# ── Diagrams ──────────────────────────────────────────────────────────────

C, D, X = 'card', 'done', 'warn'
YOURS = 'On your machine'
TUI = 'sofka or k9s'

# 0. Tools
flow('00-three-views', 'Three ways to look at the cluster', [
    [('kubectl', 'kubectl --context k3d-dev', 'One request, then exit', C),
     ('sofka', 'sofka', 'Watches; reads Flux itself', C),
     ('k9s', 'k9s', 'Watches; Flux through CLI plugins', C)],
    ('API server', 'k3d-dev', 'The same objects, three views', D),
])
flow('00-troubleshoot', 'Troubleshooting in sofka', [
    ('1. Only what\'s broken', 'ctrl-z', 'Hides everything healthy', C),
    ('2. Why it\'s unhealthy', 'X', 'Findings, with the evidence for each', C),
    [('3a. The evidence', '⏎   E   l', 'The pod, its events, its logs', C),
     ('3b. What changed', 'T   :diff', 'When it changed, and the change', C),
     ('3c. Who manages it', ':gitops', 'Its Kustomization and source', C)],
])
checklist('00-prerequisites', 'In the cluster', [
    ('Nothing', 'metrics-server, which k3s ships, adds CPU and memory columns', 'k3s'),
], YOURS, ['kubectl', 'sofka', 'k9s'])

# 1. Cilium
flow('01-gateway', 'A request through Cilium\'s Gateway', [
    ('1. curl on your machine', 'http://10.89.0.200/', 'Any host on the k3d network', C),
    ('2. LoadBalancer Service', '10.89.0.200', 'Cilium LB-IPAM gives the address, L2 announcements answer for it', C),
    ('3. Gateway web', 'Envoy, listener :80', 'Accepts the request for its HTTPRoutes', C),
    ('4. HTTPRoute demo', 'host, path and header rules', 'Picks a backend for each request', C),
    [('Service blue-podinfo', '/', '90% of plain requests', D),
     ('Service green-podinfo', '/green, x-colour, 10%', 'The path, the header, or the weight', D)],
])
checklist('01-prerequisites', 'In the cluster', [
    ('Cilium healthy', 'The CNI and kube-proxy replacement, installed by bootstrap.sh', 'bootstrap.sh'),
    ('GatewayClass cilium accepted', 'Gateway API CRDs, then Cilium\'s Gateway controller', 'bootstrap.sh'),
], YOURS, ['kubectl', 'helm', 'cilium', 'hubble', 'curl', 'jq', TUI])

# 2. Flux
flow('02-flux', 'From a commit to a running app', [
    ('1. GitRepository flux-system', 'source-controller', 'Pulls master from GitHub every minute', C),
    ('2. Kustomizations', 'kustomize-controller', 'Applies each path in the repo, and prunes what left it', C),
    ('3. Objects from Git', 'Namespaces, Gateway, HelmReleases, ConfigMaps', 'Exactly what the files say', C),
    ('4. HelmRelease podinfo', 'helm-controller', 'Installs the chart from OCIRepository podinfo', C),
    ('5. podinfo running', 'Deployment, Service', 'Changed only by changing Git', D),
])
flow('02-layers', 'The Kustomization layers', [
    ('flux-system', './clusters/dev', 'Only Kustomizations: one per layer', C),
    ('infra-base', './infrastructure/base', 'What every cluster gets', C),
    [('infra-dev', './infrastructure/dev', 'This cluster\'s values and objects', C),
     ('apps-base', './apps/base', 'Applications every cluster gets', C)],
    ('apps-dev', './apps/dev', 'This cluster\'s application values', C, [1]),
])
checklist('02-prerequisites', 'In the cluster', [
    ('The platform from bootstrap.sh', 'Cilium, Gateway API CRDs, LB pool, BIND; nothing left from refresher 1', 'bootstrap.sh'),
    ('Refresher 1\'s Gateway file', '~/repos/personal/scratch/01/gateway.yaml, moved into Git in 5.3', 'Refresher 1'),
], YOURS, ['flux', 'kubectl', 'helm', 'git', 'jq', TUI, 'GitHub token, step 5.1'])

# 3. ExternalDNS
flow('03-external-dns', 'From a route to a name', [
    ('1. HTTPRoute', 'podinfo.kube.internal', 'A hostname on a route', C),
    ('2. Gateway web', 'status address 10.89.0.200', 'Where that hostname should point', C),
    ('3. ExternalDNS', 'source: gateway-httproute', 'Sends an RFC2136 update, signed with the TSIG key', C),
    ('4. BIND', 'kube.internal on 10.89.0.250', 'Holds the record', C),
    ('5. Your machine', 'kube-internal-dns', 'Asks BIND for *.kube.internal', D),
])
checklist('03-prerequisites', 'In the cluster', [
    ('Flux syncing this repo and owning Cilium', 'Every Kustomization in flux-system Ready', 'Refresher 2'),
    ('podinfo answering through the Gateway', 'podinfo.kube.internal on 10.89.0.200', 'Refresher 2'),
    ('BIND answering', 'kube.internal on 10.89.0.250', 'bootstrap.sh'),
    ('Your machine asks BIND', 'The kube-internal-dns unit on k3d0', 'os_build'),
], YOURS, ['kubectl', 'helm', 'flux', 'dig', 'curl', 'jq', TUI])

# 4. cert-manager
flow('04-cert-manager', 'From a Gateway annotation to HTTPS', [
    ('1. Gateway web', 'HTTPS listener *.kube.internal', 'Annotated cert-manager.io/cluster-issuer: local-ca', C),
    ('2. Certificate', 'cert-manager', 'Created from the Gateway\'s annotation', C),
    ('3. ClusterIssuer local-ca', 'cert-manager', 'Signs with Secret local-ca: your CA, limited to .internal', C),
    ('4. Secret wildcard-tls', 'tls.crt, tls.key', 'Named in the listener\'s certificateRefs', C),
    ('5. HTTPS in Zen', 'https://podinfo.kube.internal', 'Trusted, because the CA is in every store', D),
])
checklist('04-trust-stores', 'Three trust stores, and each needs the CA', [
    ('System: /etc/pki/ca-trust', '/usr/bin/curl, Podman, most system tools', 'Step 1'),
    ('Homebrew\'s bundle', 'brew\'s curl, first on your PATH, and brew\'s OpenSSL', 'Step 2'),
    ('Zen\'s profile', 'Zen, a Flatpak with its own store', 'Steps 3 to 5'),
])
checklist('04-prerequisites', 'In the cluster', [
    ('Flux and ExternalDNS', 'Names resolve: podinfo.kube.internal is 10.89.0.200', 'Refresher 3'),
], YOURS, ['openssl', '/usr/bin/trust', 'kubectl', 'helm', 'flux', 'curl', 'jq', 'Zen', TUI])

# 5. SOPS
flow('05-sops', 'A Secret through SOPS', [
    ('1. Encrypt', 'sops --encrypt', 'To your age key and the cluster\'s', C),
    ('2. Git', 'data: ENC[AES256_GCM,...]', 'Only ciphertext is committed', C),
    ('3. Kustomization', 'kustomize-controller, decryption: sops', 'Decrypts with Secret flux-system/sops-age', C),
    ('4. Secret in the cluster', 'plain values', 'Your key edits it later: sops opens it from the keyring', D),
])
checklist('05-prerequisites', 'In the cluster', [
    ('Secret external-dns/externaldns-tsig', 'Made by hand; this refresher moves it into Git', 'Refresher 3'),
    ('Secret cert-manager/local-ca', 'Made by hand; this refresher moves it into Git', 'Refresher 4'),
    ('SOPS_AGE_KEY_CMD set', 'Reads your key from the keyring', 'dotfiles'),
], YOURS, ['sops', 'age', 'age-keygen', 'secret-tool', 'openssl', 'kubectl', 'flux', 'git', TUI])

# 6. Flux Operator
flow('06-flux-operator', 'Flux run by Flux Operator', [
    ('1. HelmRelease flux-operator', 'helm-controller', 'Installs Flux Operator\'s chart', C),
    ('2. FluxInstance flux', 'Flux Operator', 'From Git: version, components, and the sync of ./clusters/dev', C),
    ('3. Flux controllers', 'source, kustomize, helm, notification, image', 'Installed and upgraded by the operator', C),
    ('4. Flux Web UI', 'https://flux.kube.internal', 'Gateway web to the operator on port 9080', D),
])
flow('06-notifications', 'From a failure to Discord', [
    ('1. Events', 'source-, kustomize-, helm-controller', 'Every reconcile reports what happened', C),
    ('2. Alert discord', 'notification-controller', 'Keeps errors from the objects in eventSources', C),
    ('3. Provider discord', 'Secret discord-webhook, from SOPS', 'Where to send them', C),
    ('4. Your Discord channel', 'webhook', 'One message per failure', D),
])
checklist('06-prerequisites', 'In the cluster', [
    ('The HTTPS Gateway and infra-dev-config', 'For the Web UI\'s route', 'Refresher 4'),
    ('DNS names for routes', 'flux.kube.internal resolves', 'Refresher 3'),
    ('SOPS', 'For the Discord webhook URL', 'Refresher 5'),
    ('A Discord webhook URL', 'Server Settings, Integrations, Webhooks, New Webhook', 'Discord'),
    ('Commits signed with your SSH key', 'The key also added on GitHub as a signing key', 'dotfiles'),
], YOURS, ['kubectl', 'helm', 'flux', 'hubble', 'git', 'curl', 'sops', TUI])

# 7. Monitoring
flow('07-monitoring', 'From a ServiceMonitor to a dashboard', [
    ('1. ServiceMonitors', 'from any chart', 'Say which Services to scrape', C),
    ('2. Prometheus Operator', 'kube-prometheus-stack', 'Turns them into Prometheus\'s scrape config', C),
    ('3. Prometheus scrapes /metrics', 'every 30s', 'From every target', C),
    [('cilium-agent', ':9962', 'Datapath and policy', C),
     ('Hubble', ':9965', 'Flows, DNS, HTTP', C),
     ('And the rest', 'node-exporter, kubelet...', 'Nodes, objects, podinfo', C)],
    ('4. Grafana', 'PromQL', 'Dashboards on the scraped metrics', D),
])
checklist('07-prerequisites', 'In the cluster', [
    ('Cilium managed by its HelmRelease', 'Its values gain the metrics settings', 'Refresher 2'),
    ('SOPS', 'For Grafana\'s login', 'Refresher 5'),
    ('The Discord Alert', 'Gains the monitoring namespace', 'Refresher 6'),
    ('About 2 GB of spare memory', 'kubectl top nodes', 'Check'),
], YOURS, ['kubectl', 'helm', 'flux', 'hubble', 'sops', 'openssl', 'curl', 'jq', TUI])

# 8. Registry
flow('08-registry', 'An image from upstream to a pod', [
    ('1. Upstream', 'ghcr.io/stefanprodan/podinfo', 'The vendor\'s registry', C),
    ('2. Mirror', 'skopeo copy --all', 'Every architecture, so the digest stays the same', C),
    ('3. Registry container', 'localhost:5050 from your machine', 'Outside k3d, so it survives a cluster delete', C),
    ('4. containerd on each node', 'k3d-registry.localhost:5000', 'The same registry, by its name inside the cluster', C),
    ('5. Pods', 'podinfo', 'Pull from the mirror, never the internet', D),
])
checklist('08-prerequisites', 'In the cluster', [
    ('The registry container', 'Created with the cluster, outside k3d', 'dotfiles'),
    ('podinfo', 'The workload to point at the mirror', 'Refresher 2'),
], YOURS, ['skopeo', 'curl', 'jq', 'kubectl', TUI])

# 9. Image promotion
flow('09-image-promotion', 'Image promotion workflow', [
    ('1. Mirror the image', 'you, with skopeo', 'Copy 6.7.1 into the local registry', C),
    ('2. ImageRepository', 'image-reflector-controller', "Lists the registry's tags every minute", C),
    ('3. ImagePolicy', 'image-reflector-controller', 'Picks the newest tag in >=6.0.0 <7.0.0', C),
    ('4. ImageUpdateAutomation', 'image-automation-controller', 'Rewrites the marked tag in apps/base/podinfo/release.yaml, pushes as fluxcdbot', C),
    ('5. GitRepository and Kustomization', 'source-controller, kustomize-controller', 'Fetch the commit and apply the changed HelmRelease', C),
    ('6. HelmRelease', 'helm-controller', 'Upgrades podinfo: pods run 6.7.1', D),
])
flow('09-values-merge', "How helm-controller merges podinfo's values", [
    ('1. ConfigMap podinfo-values-base', 'replicaCount: 2', 'Values every cluster shares', C),
    ('2. ConfigMap podinfo-values-dev', 'ui.message, image.repository', 'One string field: a marker in here is text, never rewritten', X),
    ('3. HelmRelease spec.values', 'image.tag: 6.7.1  # {"$imagepolicy": "podinfo:podinfo:tag"}', 'A real field: image-automation-controller rewrites it', D),
    ('Result: the image podinfo runs', 'k3d-registry.localhost:5000/podinfo:6.7.1', 'Later sources win: spec.values overrides both ConfigMaps', C),
])
grid('09-policy-picks', 'Which tag each ImagePolicy picks', ['6.7.0', '6.7.1', '6.8.0-rc.1'], [
    ('semver: ">=6.0.0 <7.0.0"', 'The newest stable 6.x', '6.7.1'),
    ('semver: "6.7.0"', 'Rollback: Flux commits the older tag', '6.7.0'),
    ('semver: ">=6.0.0-0"', 'The -0 lets prereleases in', '6.8.0-rc.1'),
    ('alphabetical: asc', 'String order, not versions', '6.8.0-rc.1'),
])
checklist('09-prerequisites', 'In the cluster', [
    ('Both image controllers', 'image-reflector-controller and image-automation-controller in the FluxInstance', 'Refresher 6'),
    ('Flux syncs only signed commits', 'Secret flux-system/git-signers', 'Refresher 6'),
    ('A deploy key with write access', 'Secret flux-system/flux-system; on GitHub, Allow write access ticked', 'Refresher 2'),
    ('podinfo from the local registry', '6.7.0 running from the mirror, 6.7.1 already mirrored', 'Refresher 8'),
], YOURS, ['skopeo', 'flux', 'kubectl', 'git', TUI])

# 10. Flagger
flow('10-flagger', 'A release through Flagger', [
    ('1. Canary created', 'Flagger', 'Copies Deployment podinfo to podinfo-primary, writes Services and the HTTPRoute', C),
    ('2. Initialized', 'all traffic on podinfo-primary', 'Deployment podinfo scaled to zero', C),
    ('3. The pod template changes', 'a Git commit', 'New tag or values: Deployment podinfo scales up as the canary', C),
    ('4. Progressing', 'every 30s', 'Loadtester runs, metrics are checked, weight += stepWeight', C),
    [('Promoted', 'weight reaches maxWeight', 'Canary copied to primary', D),
     ('Rolled back', 'threshold failed checks', 'Traffic back on primary', X)],
])
checklist('10-prerequisites', 'In the cluster', [
    ('The HTTPS Gateway', 'Flagger writes podinfo\'s HTTPRoute on it', 'Refresher 4'),
    ('Prometheus, with Hubble\'s HTTP metrics', 'httpV2 with labelsContext', 'Refresher 7'),
    ('podinfo from the mirror, with image automation', 'Each Flux commit becomes a canary', 'Refreshers 8, 9'),
], YOURS, ['kubectl', 'helm', 'flux', 'curl', 'jq', TUI])

# 11. OpenTelemetry Demo
bands('11-otel-demo', 'The shop, by layer', [
    ('Edge', 'One hostname for the shop and every UI', ['Gateway web', 'frontend-proxy :8080'], C),
    ('UIs', 'Paths on otel.kube.internal', ['/', '/jaeger/ui/', '/grafana/', '/loadgen/', '/feature/'], C),
    ('Services', 'About 20, in a dozen languages, over HTTP and gRPC',
     ['frontend', 'cart', 'checkout', 'payment', 'shipping', 'currency', 'recommendation', 'ad', 'email', 'quote'], C),
    ('Kafka', 'checkout produces to topic orders', ['kafka', 'accounting', 'fraud-detection'], C),
    ('Telemetry', 'Every service sends OTLP to the collector', ['otel-collector', 'jaeger', 'prometheus', 'grafana', 'opensearch'], D),
])
checklist('11-prerequisites', 'In the cluster', [
    ('Flux, the HTTPS Gateway and ExternalDNS', 'otel.kube.internal gets a name and a certificate', 'Refreshers 2 to 4'),
    ('About 6 GB of free memory', 'kubectl top nodes', 'Check'),
], YOURS, ['kubectl', 'helm', 'flux', 'hubble', 'curl', 'openssl', TUI])

# 12. Istio ambient
bands('12-istio-ambient', 'What sits where', [
    ('L7: service mesh, Istio ambient', 'Identity, mTLS and L7 policy, for namespaces that opt in',
     ['ztunnel per node: L4 mTLS', 'waypoints: L7 policy', 'istiod'], D),
    ('L3/L4: Cilium, always', 'Every mesh needs a CNI underneath',
     ['CNI', 'kube-proxy replacement', 'NetworkPolicy', 'Gateway API', 'Hubble', 'WireGuard'], C),
])
checklist('12-prerequisites', 'In the cluster', [
    ('Refreshers 0 to 11 done', 'The platform, Flux and the apps', 'Refreshers 0 to 11'),
    ('The OpenTelemetry Demo', 'The traffic to encrypt and mesh', 'Refresher 11'),
], YOURS, ['kubectl', 'helm', 'flux', 'cilium', 'hubble', 'istioctl', 'tcpdump', TUI])

# 13. KEDA
flow('13-keda', 'Scaling on Kafka lag', [
    ('1. checkout produces', 'Kafka topic orders', 'One message per order', C),
    ('2. Deployment accounting consumes', 'consumer group accounting', 'Lag builds when the shop is busy', C),
    ('3. ScaledObject accounting', 'keda-operator', 'Reads the group\'s lag, and owns an HPA', C),
    ('4. HPA keda-hpa-accounting', 'keda-operator-metrics-apiserver', 'Gets the lag as an external metric', C),
    ('5. accounting scales', '1 to 3 replicas', 'Only KEDA goes to and from zero', D),
])
checklist('13-prerequisites', 'In the cluster', [
    ('The OpenTelemetry Demo', 'Deployments accounting and kafka in otel-demo', 'Refresher 11'),
    ('metrics-server', 'For the HPA', 'k3s'),
], YOURS, ['kubectl', 'helm', 'flux', TUI])

# 14. Karpenter
flow('14-karpenter', 'From a pending pod to a node, and back', [
    ('1. Pods Pending', 'no node fits', 'The scheduler can\'t place them', C),
    ('2. Karpenter', 'NodePool default', 'Bin-packs them and picks the cheapest instance types', C),
    ('3. NodeClaim', 'one per node', 'The node Karpenter decided to create', C),
    ('4. Provider', 'KWOK here, EC2 on AWS', 'Delivers a Node', C),
    [('Scheduler binds the pods', 'Running', 'On the new node', D),
     ('Consolidation, later', 'underused nodes', 'Cordon, drain, delete', X)],
])
checklist('14-prerequisites', 'In the cluster', [
    ('Flux and Kustomization infra-dev-config', 'The NodePool needs Karpenter\'s CRDs first', 'Refresher 4'),
    ('The local registry', 'Karpenter\'s image is built and pushed here', 'Refresher 8'),
], YOURS, ['git', 'go', 'ko', 'kwok', 'make', 'skopeo', 'jq', 'kubectl', 'helm', 'flux', TUI])

# 15. Minecraft
flow('15-minecraft', 'Playing, and profiling', [
    ('1. Minecraft client', 'your LAN, port 25565', 'Joins at this machine\'s address', C),
    ('2. k3d port mapping', 'host 25565 to NodePort 30000', 'Set in the dotfiles k3d config', C),
    ('3. Service minecraft', 'NodePort 30000', 'To the one server pod', C),
    ('4. The JVM in the pod', 'world on a PersistentVolumeClaim', 'local-path storage on one node', C),
    ('5. BCC and bpftrace on the host', 'same PID view', 'Rootful Podman: the JVM is a host process', D),
])
checklist('15-prerequisites', 'In the cluster', [
    ('Flux', 'Syncing this repo', 'Refresher 2'),
    ('About 3 GB of spare memory', 'kubectl top nodes', 'Check'),
    ('Host port 25565 mapped', 'To node port 30000, by the k3d config', 'dotfiles'),
], YOURS, ['kubectl', 'helm', 'flux', 'git', TUI, 'bpftrace', 'BCC tools', 'Minecraft Java client'])

# 16. Chaos Mesh
flow('16-chaos', 'One switch, then a pod kill', [
    ('1. Kustomization chaos', 'postBuild.substitute: CHAOS_PAUSED', 'Sets every Schedule\'s pause annotation', C),
    ('2. Schedule pod-kill', '@every 5m', 'Runs only when not paused', C),
    ('3. chaos-controller-manager', 'PodChaos', 'Creates one experiment per run', C),
    ('4. chaos-daemon', 'on the target\'s node', 'Kills, adds tc rules or stresses, through containerd', C),
    ('5. A pod in otel-demo', 'killed', 'Jaeger and Grafana show who noticed', X),
])
checklist('16-prerequisites', 'In the cluster', [
    ('Flux', 'Syncing this repo', 'Refresher 2'),
    ('The OpenTelemetry Demo', 'Something worth breaking', 'Refresher 11'),
], YOURS, ['kubectl', 'helm', 'flux', 'git', TUI])

# 17. Admission
flow('17-admission', 'A write through admission', [
    ('1. kubectl or a controller', 'create, update or delete', 'Authenticated and authorised first', C),
    ('2. Mutating admission', 'built-in plugins, MutatingAdmissionPolicy, webhooks', 'Change the object: defaults, injected fields', C),
    ('3. Schema validation', 'OpenAPI and CRD schemas', 'Is the changed object valid for its kind', C),
    ('4. Validating admission', 'PodSecurity, ValidatingAdmissionPolicy, webhooks', 'Accept or reject, never change', C),
    ('5. Stored in etcd', 'then controllers see it', 'Only now does anything act on it', D),
])
grid('17-failure-policy', 'What happens to the request', ['admitted', 'unchecked', 'rejected'], [
    ('Fail, webhook up', 'cert-manager answers and checks it', 'admitted'),
    ('Fail, webhook down', 'cert-manager with no pods', 'rejected'),
    ('Ignore, webhook down', 'KEDA, the Prometheus Operator', 'unchecked'),
    ('Policy broken, Fail', 'The seccomp policy, misspelt', 'rejected'),
    ('Policy broken, Ignore', 'Admitted without the mutation', 'unchecked'),
])
checklist('17-prerequisites', 'In the cluster', [
    ('Kubernetes 1.36', 'Serves MutatingAdmissionPolicy at admissionregistration.k8s.io/v1', 'k3s'),
    ('cert-manager', 'Its webhook is the one this refresher hardens', 'Refresher 4'),
    ('Prometheus', 'Scrapes the API server\'s admission metrics', 'Refresher 7'),
    ('The OpenTelemetry Demo', 'Namespace otel-demo opts in to the seccomp default', 'Refresher 11'),
    ('KEDA and Chaos Mesh', 'Their webhooks are in the inventory', 'Refreshers 13, 16'),
], YOURS, ['kubectl', 'helm', 'flux', 'git', 'curl', 'jq', TUI])

# 22. Hubble
flow('22-hubble', 'From a timeout to a fix', [
    ('1. The caller times out', 'wget: download timed out', 'Nothing in either pod\'s logs', C),
    ('2. Find the drop', 'hubble observe --drop-reason-desc POLICY_DENIED', 'Policy, not a broken pod', C),
    ('3. Read the flow', 'INGRESS DENIED', 'Both identities, the pod\'s port, and whose side refused', C),
    ('4. See the policies in force', ':networkpolicies, :ciliumnetworkpolicies', 'In sofka: which select the target, and what they allow', C),
    ('5. Allow it from Git', 'CiliumNetworkPolicy', 'That caller, that target, that port', D),
])
checklist('22-prerequisites', 'In the cluster', [
    ('Hubble Relay and UI', 'Both on since bootstrap.sh', 'Refresher 1'),
    ('The flux-system policies', 'They refuse the call this refresher traces', 'Refresher 6'),
    ('Flagger', 'Its pod makes the call', 'Refresher 10'),
], YOURS, ['kubectl', 'cilium', 'hubble', 'flux', 'git', 'jq', TUI])

# Root README
flow('readme-gitops', 'This repo, run by Flux', [
    ('Git', 'kube_local master', 'Every change is a commit', C),
    ('Flux', 'source-, kustomize-, helm-controller', 'Applies the repo in layers', C),
    [('Platform', 'infrastructure/', 'Cilium, ExternalDNS, cert-manager, SOPS, monitoring', C),
     ('Workloads', 'apps/', 'OTel shop, KEDA, Karpenter, Flagger canaries', C)],
    ('Cilium Gateway', 'HTTPS *.kube.internal', 'One entry point for every app', D),
])
flow('readme-bootstrap', 'What bootstrap.sh does', [
    ('1. Empty cluster', 'kube-create, from dotfiles', 'Nodes NotReady: no CNI', C),
    ('2. Gateway API CRDs', 'pinned in bootstrap.sh', 'Before Cilium, so its Gateway controller starts', C),
    ('3. Cilium', 'Flux\'s version and values', 'Server IP saved in ConfigMap cluster-vars', C),
    ('4. Nodes Ready', 'lb-ipam.yaml', 'The LoadBalancer pool applied', C),
    ('5. TSIG key and BIND', 'kube.internal', 'DNS for routes', C),
    ('6. Ready for Flux', 'refresher 2', 'Everything after this is Git', D),
])
