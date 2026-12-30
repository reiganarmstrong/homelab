# Vikunja Rollout (Private Tailnet + Apple Reminders CalDAV + OpenAI MCP Tunnel)

Self-hosted [Vikunja](https://vikunja.io/) (`>=2.7.0`, built-in `/api/v2/mcp` and CalDAV) backed by a dedicated PostgreSQL 16 deployment on `pc`.

- **Current state**: Deployed with single-user registration disabled (`VIKUNJA_SERVICE_ENABLEREGISTRATION="false"` in `apps/vikunja/base/vikunja.yaml`) and the Phase 2 OpenAI Secure MCP Tunnel sidecar enabled in `apps/vikunja/kustomization.yaml`.
- **Network**: Tailnet-only at `https://vikunja.tail2b6521.ts.net` (`NetworkPolicy` allows port `3456` ingress strictly from the Tailscale ingress proxy pod; Postgres port `5432` allows ingress strictly from the `vikunja` pod). Zero Funnel or public DNS exposure.
- **Tailscale readiness**: The `tunnel` sidecar intentionally omits a `/readyz` readiness probe so the Tailscale `Service` tracks Vikunja's own `/api/v1/info` readiness probe and stays reachable even if the OpenAI MCP tunnel stalls.
- **iOS / Apple Reminders**: Hybrid first-party workflow — Apple Reminders via built-in CalDAV for Siri, widgets, and native alerts + Vikunja PWA (Safari → *Add to Home Screen*) for labels, filters, and full task management.
- **Backups**: Tracked in GitHub issue #16 (online `pg_dump` + `/app/vikunja/files` PVC to S3 Glacier).

---

## Phase 1: Deploy Vikunja + PostgreSQL (Tailnet-only)

1. **Create Phase 1 AWS SSM Parameter Store secrets (`us-east-1`, Standard `SecureString`)**:
   - `/homelab/vikunja/db-password` — random alphanumeric password (**avoid literal `@`**, as Vikunja 2.7+'s `pgx` DSN parser rejects unescaped `@` characters)
   - `/homelab/vikunja/jwt-secret` — 32 random bytes encoded as hex (`openssl rand -hex 32`)

2. **Deploy & verify**:
   - Merge the Phase 1 manifests to `main` and let Argo CD sync `vikunja`.
   - Confirm `ExternalSecret` `vikunja-secrets` is `Ready`, both `vikunja-postgres` and `vikunja` pods are `1/1 Running`, and `https://vikunja.tail2b6521.ts.net` loads over Tailscale.

3. **Create your single-user account & lock down registration**:
   - Register your account at `https://vikunja.tail2b6521.ts.net`.
   - Set `VIKUNJA_SERVICE_ENABLEREGISTRATION` to `"false"` in `apps/vikunja/base/vikunja.yaml` and commit/push.

4. **Generate scoped tokens inside Vikunja**:
   - **Apple Reminders (CalDAV)**: *Settings → CalDAV* (or API token with CalDAV permissions) → generate a dedicated CalDAV token.
   - **ChatGPT / Dots MCP**: *Settings → MCP → Create a token* → name `ChatGPT Dots`, preset **Typed tools read + write**.
   - **Local agents MCP** (T3 Code / Claude Code / Codex on `pc`): *Settings → MCP → Create a token* → name `Local Agents`, preset **Typed tools read + write** (kept separate so Dots and local agents can be revoked independently).

---

## Phase 2: OpenAI Secure MCP Tunnel (ChatGPT / Dots)

Currently enabled in `apps/vikunja/kustomization.yaml` (`tunnel-secret.yaml` + `tunnel-patch.yaml`). For a fresh deployment:

1. **Create Phase 2 AWS SSM Parameter Store secrets (`us-east-1`, Standard `SecureString`)**:
   - `/homelab/vikunja/mcp-auth-header` — full header value: `Bearer <ChatGPT Dots Vikunja MCP token>`
   - `/homelab/vikunja/tunnel-id` — OpenAI tunnel ID for Vikunja
   - `/homelab/vikunja/runtime-key` — OpenAI API key restricted to `Tunnels Read` and `Tunnels Use`

2. **Enable & verify the tunnel sidecar in Git**:
   - Ensure `- tunnel-secret.yaml` and the `tunnel-patch.yaml` patch are active in `apps/vikunja/kustomization.yaml`.
   - Render locally with `kustomize build apps/vikunja` to verify the `install-tunnel` initContainer and `tunnel` sidecar before pushing.

3. **Verify in ChatGPT / Dots**:
   - Select the Vikunja tunnel ID in ChatGPT developer/app settings and test creating, reading, updating, and completing a throwaway task.

---

## Apple Reminders (CalDAV) Setup (iOS / macOS)

1. Keep Tailscale connected (or enable Tailscale On-Demand on iOS).
2. Open **Settings → Apps → Reminders → Reminders Accounts → Add Account → Other → Add CalDAV Account**:
   - **Server**: `https://vikunja.tail2b6521.ts.net/dav/`
   - **User Name**: your Vikunja username
   - **Password**: your Vikunja CalDAV token (not your account password)
3. Set a Vikunja list as your **Default List** in Reminders settings so Siri captures directly into Vikunja.

*(Note: CalDAV `VTODO` syncs lists, titles, notes, due dates, priority, and completion; Vikunja-specific labels, relations, and nested sub-projects remain in the Vikunja web/PWA UI.)*

---

## Local Agents MCP Setup (`pc`)

Use your separate `Local Agents` Vikunja MCP token against `https://vikunja.tail2b6521.ts.net/api/v2/mcp`:

- **Claude Code**:
  ```bash
  claude mcp add --transport http --header 'Authorization: Bearer YOUR_LOCAL_TOKEN' vikunja 'https://vikunja.tail2b6521.ts.net/api/v2/mcp'
  ```
- **Codex**:
  ```bash
  export VIKUNJA_MCP_TOKEN='YOUR_LOCAL_TOKEN'
  codex mcp add vikunja --url 'https://vikunja.tail2b6521.ts.net/api/v2/mcp' --bearer-token-env-var VIKUNJA_MCP_TOKEN
  ```

---

## Operations & Revocation

- **Rotate credentials**: Update the SSM parameter(s), wait for ExternalSecret reconciliation (or annotate/force-sync), then run `kubectl rollout restart deployment/vikunja -n vikunja`.
- **Emergency MCP revocation**: Revoke the token in Vikunja *Settings → MCP* and/or disable the OpenAI tunnel; comment out `tunnel-patch.yaml` in `apps/vikunja/kustomization.yaml` to remove the sidecar.
