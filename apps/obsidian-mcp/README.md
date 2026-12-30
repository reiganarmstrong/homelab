# Obsidian MCP Rollout

The Argo CD application mounts the LiveSync mirror (`/home/reagan/obsidian-vault`) on `pc` via `live-vault.patch.yaml` (enabled in `apps/obsidian-mcp/kustomization.yaml`). The `base/` manifests alone use disposable `emptyDir` storage, where pod replacement erases test notes. No CouchDB connection is required. Only the `vault` container receives the vault mount. The `tunnel` sidecar authenticates upstream calls using the shared token — every principal who can use this tunnel has vault access, so limit it to the personal workspace and verify the organization's tunnel permissions before promotion.

## Prerequisites

- Confirm the pinned GHCR image can be pulled on `pc` and `/home/reagan/obsidian-vault` is owned by UID `1000`.
- Set Standard `SecureString` parameters under `/homelab/obsidian-mcp/` in `us-east-1` for `token` (32 random bytes encoded as hex), `tunnel-id`, and `runtime-key` (restricted to `Tunnels Read` and `Tunnels Use`). Keep values out of Git, shell history, and logs.
- The `install-tunnel` initContainer verifies the upstream Linux `amd64` archive before installing `tunnel-client` (pod restart requires GitHub access). `NetworkPolicy` allows only the Tailscale ingress proxy to connect to port `8000`. No Funnel or public DNS changes are needed.

## Testing & Recovery

1. For an isolated test, remove the `live-vault.patch.yaml` patch in Git and wait for the replacement pod. Confirm the `vault` volume is `emptyDir`, `ExternalSecret` is `Ready`, both containers are `Ready`, and the tunnel is connected. Check that anonymous requests to the tailnet MCP path receive `401`.
2. Choose the private tunnel in ChatGPT developer settings. Use a throwaway note to test creation, reading, editing, stale revision rejection, and deletion through the actual client. Verify the intended user is the only caller.
3. To restore the live mount in a reviewed commit, keep the patch in `apps/obsidian-mcp/kustomization.yaml`, render with `kustomize build apps/obsidian-mcp`, and verify the `vault` volume before applying:

```yaml
patches:
  - target:
      kind: Deployment
      name: obsidian-mcp
    path: live-vault.patch.yaml
```

4. Create one uniquely named test note and confirm it arrives on a second device via LiveSync. Do not assume local success means sync has completed. Deletion is permanent. Backups are tracked in GitHub issue #12.

## Operations

Rotate credentials in AWS SSM, wait for `ExternalSecret` reconciliation, then restart the deployment (`kubectl rollout restart deployment/obsidian-mcp -n obsidian-mcp`). For emergency revocation, disable the tunnel and remove the Tailscale ingress, setting replicas to `0` in Git. Revert the promotion patch to restore disposable storage. Rollback cannot undo changes already synced.
