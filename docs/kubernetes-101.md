# Kubernetes & GitOps 101 (For This Homelab)

If you're coming from **Docker Compose** and **systemd**, here is how every piece of this repository maps to what you already know.

---

## Docker Compose → Kubernetes Cheat Sheet

| Docker Compose / Linux | Kubernetes Equivalent | What it does |
| :--- | :--- | :--- |
| `docker-compose.yml` service | `Deployment` (or `StatefulSet`) | Declares which container image to run, env vars, health checks, and how many copies (`replicas`). |
| `ports:` + reverse proxy | `Service` + `Ingress` | `Service` gives pods a stable internal IP/DNS name. `Ingress` exposes HTTP/HTTPS externally (here, via Tailscale). |
| `volumes:` | `PersistentVolumeClaim` (PVC) | Requests persistent storage on disk so data survives container restarts/upgrades. |
| `.env` (non-secret config) | `ConfigMap` | Key-value configuration mounted or injected as environment variables. |
| `.env` (passwords / tokens) | `Secret` (managed by `ExternalSecret`) | Sensitive values synced automatically from AWS SSM Parameter Store by External Secrets Operator. |
| `systemd` timer + service | `CronJob` | Runs a container on a cron schedule (perfect for S3 Glacier backups). |
| Host daemon on every server | `DaemonSet` | Ensures one copy of a pod runs on every node in the cluster (e.g., node monitoring agents). |
| Separate compose projects | `Namespace` | Logical folder/isolation boundary inside the cluster (e.g., `argocd`, `beszel`, `tailscale`). |
| Firewall / isolated Docker networks | `NetworkPolicy` | Restricts which pods can talk to a workload (e.g., allowing only the Tailscale ingress proxy to reach `obsidian-mcp` or `vikunja`). |
| Pinning a stack to a specific host | `nodeSelector` | Schedules a pod onto a specific node (`pc` for Intel GPU / `/mnt/sp-slc-1`, `pi` for Zigbee USB & Bluetooth). |
| Setup script / companion container | `initContainer` & Sidecar | `initContainers` run to completion before app startup (e.g., verifying GGUF models or installing `tunnel-client`); sidecars run alongside the main container in the same pod (e.g., OpenAI MCP tunnel or ASR gateway). |

---

## How GitOps Works (Argo CD)

Instead of SSHing into your server and running `docker compose up -d`:

1. You edit a YAML file in this Git repo and push to `main`.
2. **Argo CD** (running inside your cluster) detects the new commit.
3. Argo CD compares what's in Git (**desired state**) against what's running in k3s (**live state**).
4. Argo CD automatically applies the difference — and if someone manually edits a resource in the cluster, `selfHeal: true` reverts it back to match Git.

### The "App-of-Apps" Pattern

You only manually apply **one** file during bootstrap: [`bootstrap/argocd/root-app.yaml`](../bootstrap/argocd/root-app.yaml).

That single root `Application` watches:
- `infrastructure/applications/` (cluster-wide plumbing: ESO, AWS SSM config, Tailscale Operator, Argo CD Ingress)
- `apps/applications/` (your services: Beszel, Home Assistant, Jellyfin, Immich, ASR, Workouts, Obsidian LiveSync, Obsidian MCP, Vikunja)

**Sync Waves** (`argocd.argoproj.io/sync-wave`) tell Argo CD what order to deploy things in:
- **Wave 0**: External Secrets Operator (installs the secret-syncing controller)
- **Wave 1**: `ClusterSecretStore` (connects ESO to AWS SSM Parameter Store)
- **Wave 2**: Tailscale Operator (pulls its OAuth credentials via ESO, then starts proxying)
- **Wave 3**: Apps & Ingresses (Argo CD Tailscale Ingress and all workloads in `apps/applications/`)

---

## Useful Day-1 Commands

```bash
# Check your node status
kubectl get nodes

# See all running pods across every namespace
kubectl get pods -A

# Inspect Argo CD Applications and sync health
kubectl get applications -n argocd

# Check if External Secrets synced properly from AWS SSM
kubectl get externalsecrets -A

# Check scheduled backup CronJobs and recent runs
kubectl get cronjobs,jobs -A

# View logs for a pod
kubectl logs -n beszel deploy/beszel-hub -f

# Locally validate a Kustomize overlay (same check CI runs)
kustomize build apps/vikunja | kubeconform -strict -ignore-missing-schemas -summary
```
