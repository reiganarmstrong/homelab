# Obsidian MCP rollout

The Argo application mounts the LiveSync mirror on pc. The base alone uses disposable storage. Pod replacement erases disposable test notes. No CouchDB connection is required. Only the vault container receives the vault mount. The tunnel sidecar authenticates upstream calls using the shared token. Every principal who can use this tunnel has vault access. Limit it to the personal workspace and verify the organization's tunnel permissions before promotion.

## Prerequisites

- Confirm the pinned GHCR image can be pulled on pc and the host directory is owned by UID 1000.
- Set standard SecureString parameters under `/homelab/obsidian-mcp/` in us-east-1 for `token` (32 random bytes encoded as hex), `tunnel-id` and `runtime-key` (restricted to Tunnels Read and Use). Keep values out of Git, shell history and logs.
- The init container verifies the upstream Linux amd64 archive before installing the tunnel binary. Restart requires GitHub access. Only the Tailscale ingress proxy may initiate connections to the pod on 8000. No Funnel or public DNS changes are needed.

## Testing and recovery

1. For an isolated test, remove the live patch in Git and wait for the replacement pod. Confirm the vault volume is emptyDir. Confirm ExternalSecret Ready, both containers ready and the tunnel connected. Check that anonymous requests to the tailnet MCP path receive 401.
2. Choose the private tunnel in ChatGPT developer settings. Use a throwaway note to test creation, reading, editing, stale revision rejection and deletion through the actual client. Verify the intended user is the only caller.
3. To restore the live mount in a reviewed commit, append the following to kustomization.yaml. Render with kubectl kustomize and verify the vault volume before applying.

```yaml
patches:
  - target:
      kind: Deployment
      name: obsidian-mcp
    path: live-vault.patch.yaml
```

4. Create one uniquely named test note and confirm it arrives on a second device via LiveSync. Do not assume local success means sync has completed. Deletion is permanent. Backups are tracked in issue #12.

## Operations

Rotate both credentials in SSM, wait for ExternalSecret reconciliation, then restart the deployment. For emergency revocation, disable the tunnel and remove the Tailscale ingress, setting replicas to zero in Git. Revert the promotion patch to restore disposable storage. Rollback cannot undo changes already synced.
