# Homelab Kubernetes GitOps Monorepo

A multi-node, mixed-architecture **Kubernetes (`k3s`) + GitOps (`Argo CD`)** homelab (`pc` amd64 control-plane/worker + `pi` arm64 worker) managed declaratively from this repository, featuring:

- **Cluster**: Two-node [k3s](https://k3s.io/) cluster (`pc` Ubuntu x86_64 server with Intel Arc A750 / iGPU + `pi` Raspberry Pi ARM64 agent with Zigbee USB dongle & Bluetooth), using `local-path` PVCs, `hostPath` storage (`/mnt/sp-slc-1/*` and `/home/reagan/obsidian-vault` on `pc`, `/srv/*` on `pi`), and `nodeSelector` workload pinning
- **GitOps**: [Argo CD](https://argo-cd.readthedocs.io/) using the **App-of-Apps** pattern with Sync Waves (`prune: true`, `selfHeal: true`)
- **Secrets Management**: [External Secrets Operator (ESO)](https://external-secrets.io/) synced from **AWS Systems Manager (SSM) Parameter Store** (Standard `SecureString` — $0/mo, zero plaintext secrets in Git)
- **Networking & HTTPS**: [Tailscale Kubernetes Operator](https://tailscale.com/kb/1236/kubernetes-operator) — containerized Tailscale proxies giving every app a private `https://<app>.<tailnet>.ts.net` URL with automatic TLS, ACL tag scoping (`tag:k8s`, `tag:k8s-media`), selective Tailscale Funnel (`tag:k8s-funnel`) for public share links, and zero open router ports
- **Private Cloud AI (MCP Tunnels)**: Outbound-only [OpenAI Secure MCP Tunnel](https://github.com/openai/tunnel-client) (`tunnel-client` sidecar verified by `install.py` initContainer) exposing private in-cluster MCP endpoints (`obsidian-mcp`, `vikunja`) to ChatGPT / Dots with zero public ingress or Funnel exposure
- **CI Validation**: GitHub Actions validating Kustomize builds and Kubernetes schemas (`kubeconform -strict`) on every push/PR
- **Dependency Automation**: [Renovate](https://docs.renovatebot.com/) ([`renovate.json`](renovate.json)) managing Kubernetes image and Argo CD Helm chart updates with version grouping and safe major-bump guards for databases/caches

> New to Kubernetes? Start with [docs/kubernetes-101.md](docs/kubernetes-101.md) for a plain-English guide mapping Docker Compose concepts to this repo.

---

## Architecture

```text
GitHub (this repo)
   │
   ▼  watches & auto-syncs
Argo CD (root-app / App-of-Apps)
   ├── Wave 0: External Secrets Operator (Helm)
   ├── Wave 1: ClusterSecretStore ──────────────► AWS SSM Parameter Store (/homelab/*)
   ├── Wave 2: Tailscale Kubernetes Operator ───► Tailnet (*.ts.net HTTPS proxies & Funnel)
   └── Wave 3: Workloads & Ingresses
                 ├── Argo CD UI        (https://argocd.<tailnet>.ts.net)
                 ├── Beszel            (https://beszel.<tailnet>.ts.net)         [pc + pi agents]
                 ├── Home Assistant    (https://homeassistant.<tailnet>.ts.net)  [pi, + Matter Server]
                 ├── Jellyfin          (https://jellyfin.<tailnet>.ts.net)       [pc, QuickSync + S3 backup]
                 ├── Immich            (https://immich.<tailnet>.ts.net)         [pc, OpenVINO + S3 backup]
                 │    └─ Public Proxy  (https://immich-share.<tailnet>.ts.net)   [Tailscale Funnel]
                 ├── ASR               (https://asr.<tailnet>.ts.net)            [pc, Intel Arc Vulkan]
                 ├── Workouts PWA      (https://workouts.<tailnet>.ts.net)       [pc, remote Kustomize + Postgres]
                 ├── Obsidian LiveSync (https://livesync.<tailnet>.ts.net)       [pc, CouchDB + livesync-cli]
                 ├── Obsidian MCP      (https://obsidian-mcp.<tailnet>.ts.net)   [pc, Vault MCP + OpenAI tunnel sidecar]
                 └── Vikunja           (https://vikunja.<tailnet>.ts.net)        [pc, Postgres 16 + CalDAV + MCP + OpenAI tunnel]
```

---

## Deployed Workloads

| Workload | Node(s) | URL (`*.<tailnet>.ts.net`) | Highlights |
| :--- | :--- | :--- | :--- |
| **Argo CD** | `pc` | `https://argocd.*` | GitOps controller + Web UI |
| **Beszel** | `pc` (Hub + Intel agent), `pi` (ARM agent) | `https://beszel.*` | Cluster/host monitoring (`beszel-agent-intel` with Intel iGPU metrics on `pc`, `beszel-agent` on `pi`) |
| **Home Assistant** | `pi` | `https://homeassistant.*` | Smart home hub (`hostNetwork`, Zigbee USB dongle `/dev/zigbee`, D-Bus/Bluetooth) + **Matter Server** (`matterjs-server`) |
| **Jellyfin** | `pc` | `https://jellyfin.*` | Media server with Intel QuickSync (`/dev/dri/renderD128`), `tag:k8s-media`, and daily S3 Glacier backup `CronJob` (06:00) with RBAC |
| **Immich** | `pc` | `https://immich.*`<br>`https://immich-share.*` | Photo/video library (Server + OpenVINO ML + VectorChord Postgres + Valkey), `tag:k8s-media`, daily S3 Glacier backup `CronJob` (04:00), and **Immich Public Proxy** exposed via Tailscale Funnel (`tag:k8s-funnel`) |
| **ASR** | `pc` | `https://asr.*` | Self-contained OpenAI-compatible speech-to-text API (`apps/asr`, local image `localhost/asr:v1` with `transcribe.cpp` + `ffmpeg`), Cohere Transcribe 2 (2B Q8_0) + Silero VAD v6.2 on Intel Arc A750 Vulkan GPU, Bearer-authenticated gateway sidecar, and SHA256-verified GGUF model `initContainer` |
| **Workouts PWA** | `pc` | `https://workouts.*` | Remote Kustomize overlay pulling [`workouts-pwa`](https://github.com/reiganarmstrong/workouts-pwa) + bundled Postgres, WebAuthn Passkeys & Web Push config, `tag:k8s-media` |
| **Obsidian LiveSync** | `pc` | `https://livesync.*` | CouchDB backend for Obsidian Self-hosted LiveSync + headless `livesync-cli` daemon mirroring the vault to `/home/reagan/obsidian-vault` on `pc` |
| **Obsidian MCP** | `pc` | `https://obsidian-mcp.*` | Private Markdown vault MCP server mounting `/home/reagan/obsidian-vault`, strict `NetworkPolicy`, and outbound-only OpenAI `tunnel-client` sidecar for ChatGPT / Dots ([details](apps/obsidian-mcp/README.md)) |
| **Vikunja** | `pc` | `https://vikunja.*` | Self-hosted tasks/reminders + PostgreSQL 16, Apple Reminders CalDAV sync (`/dav/`), built-in `/api/v2/mcp` for local agents, strict `NetworkPolicy`, and outbound-only OpenAI `tunnel-client` sidecar for ChatGPT / Dots ([details](apps/vikunja/README.md)) |

---

## Repository Layout

```text
.
├── bootstrap/
│   ├── argocd/                 # Initial Argo CD install + root App-of-Apps manifest
│   └── scripts/
│       ├── bootstrap.sh        # Guided one-time cluster bootstrap script (pc)
│       └── join-pi.sh          # Worker node join script for Raspberry Pi (pi)
├── infrastructure/
│   ├── applications/           # Argo CD Applications for core cluster services (Waves 0–3)
│   ├── argocd-ingress/         # Tailscale Ingress for the Argo CD web UI
│   ├── external-secrets-config/# ClusterSecretStore connecting ESO -> AWS SSM
│   └── tailscale-operator/     # ExternalSecret pulling Tailscale OAuth creds from AWS SSM
├── apps/
│   ├── applications/           # Argo CD Applications for all user-facing workloads (Wave 3)
│   ├── asr/                    # ASR Dockerfile, Python backend/gateway, tests & K8s manifests
│   ├── beszel/                 # Beszel Hub + Intel/ARM agent DaemonSets
│   ├── home-assistant/         # Home Assistant + Matter Server (pinned to pi)
│   ├── immich/                 # Immich stack + OpenVINO ML + Public Proxy + S3 backup CronJob
│   ├── jellyfin/               # Jellyfin + Intel QuickSync + S3 backup CronJob & RBAC
│   ├── obsidian-livesync/      # CouchDB + headless livesync-cli vault mirror
│   ├── obsidian-mcp/           # Private Obsidian vault MCP server + OpenAI tunnel sidecar
│   ├── vikunja/                # Vikunja + Postgres 16 + CalDAV + built-in MCP + OpenAI tunnel sidecar
│   └── workouts/               # Workouts PWA remote Kustomize overlay + ExternalSecret
├── docs/
│   ├── kubernetes-101.md       # Beginner guide to Kubernetes & GitOps in this repo
│   └── aws-ssm-setup.md        # Step-by-step AWS IAM, SSM Parameter Store & Tailscale ACL setup
├── renovate.json               # Renovate configuration for K8s images & Argo CD Helm charts
└── .github/workflows/
    └── validate.yaml           # CI: Kustomize build + kubeconform strict manifest validation
```

---

## Documentation

- [docs/kubernetes-101.md](docs/kubernetes-101.md) — Docker Compose → Kubernetes mental model, Argo CD Sync Waves, and day-1 `kubectl` commands
- [docs/aws-ssm-setup.md](docs/aws-ssm-setup.md) — AWS IAM policy, SSM Parameter Store paths (`/homelab/*`), and Tailscale ACL tags
- [apps/obsidian-mcp/README.md](apps/obsidian-mcp/README.md) — Obsidian MCP vault mount, tunnel testing, and revocation
- [apps/vikunja/README.md](apps/vikunja/README.md) — Vikunja deployment, Apple Reminders CalDAV setup, local agent MCP, and OpenAI tunnel operations

---

## Quick Start (Bootstrap Order)

1. **Set up AWS SSM Parameter Store, IAM credentials & Tailscale ACL tags** — follow [docs/aws-ssm-setup.md](docs/aws-ssm-setup.md).
2. **Create Tailscale OAuth credentials** (in the Tailscale admin console with `devices:core` + `auth_keys` write scopes and tag `tag:k8s-operator`) and store them in AWS SSM Parameter Store:
   - `/homelab/tailscale/oauth-client-id`
   - `/homelab/tailscale/oauth-client-secret`
3. **Install k3s and bootstrap Argo CD on `pc`** — review and run [bootstrap/scripts/bootstrap.sh](bootstrap/scripts/bootstrap.sh).
4. **Join the Raspberry Pi (`pi`) worker node** — review and run [bootstrap/scripts/join-pi.sh](bootstrap/scripts/join-pi.sh).
5. **Build & import the local ASR image on `pc`** (if deploying `asr`):
   ```bash
   docker build -t localhost/asr:v1 apps/asr
   docker save localhost/asr:v1 | sudo k3s ctr images import -
   ```
6. **Access Argo CD** at `https://argocd.<your-tailnet>.ts.net` and watch it sync the entire cluster from Git!

---

## Completed Milestones

- [x] Core platform architecture (`k3s` + `Argo CD` + `ESO` + `AWS SSM` + `Tailscale Operator`)
- [x] **Beszel Hub** + **Beszel Agent DaemonSets** (`beszel-agent-intel` with Intel iGPU on `pc`, `beszel-agent` on `pi`)
- [x] Join **Raspberry Pi (`pi`)** worker node via [bootstrap/scripts/join-pi.sh](bootstrap/scripts/join-pi.sh) + **Home Assistant** & **Matter Server** (pinned to `pi`)
- [x] **Jellyfin** + Intel QuickSync (`/dev/dri/renderD128`) + S3 Glacier backup `CronJob` with RBAC (pinned to `pc`)
- [x] **Immich** (Server + OpenVINO ML + VectorChord Postgres + Valkey) + **Immich Public Proxy** (Tailscale Funnel) + S3 Glacier backup `CronJob` (pinned to `pc`)
- [x] **ASR OpenAI Endpoint** (`apps/asr`, self-contained `transcribe.cpp` + `ffmpeg` image, Intel Arc Vulkan GPU sidecar pattern, pinned to `pc`)
- [x] **Workouts PWA** (`apps/workouts`, remote Kustomize overlay + Postgres, pinned to `pc`)
- [x] **Obsidian Self-hosted LiveSync** (`apps/obsidian-livesync`, CouchDB + headless `livesync-cli` local vault mirror, pinned to `pc`)
- [x] **Obsidian MCP** (`apps/obsidian-mcp`, private vault MCP + `NetworkPolicy` + outbound-only OpenAI Secure MCP Tunnel sidecar for ChatGPT / Dots, pinned to `pc`)
- [x] **Vikunja** (`apps/vikunja`, Vikunja + Postgres 16 + Apple Reminders CalDAV + built-in `/api/v2/mcp` + outbound-only OpenAI Secure MCP Tunnel sidecar, pinned to `pc`)
- [x] Automated dependency PRs via **Renovate** ([`renovate.json`](renovate.json))
