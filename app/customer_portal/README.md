# Customer Portal (Streamlit)

A minimal, login-only portal that authenticates a customer against Amazon Cognito,
then lets them chat with the Order Support Agent. The signed-in user's identity is
**propagated into the agent session** and cryptographically verified by the agent,
so the assistant only ever answers for the logged-in customer (e.g. `CUST-1001`).

## How identity propagation works

```
Streamlit login ──(USER_PASSWORD_AUTH)──▶ Cognito ──▶ JWT (id + access token)
      │
      │  invoke_agent_runtime (SigV4)  payload = { prompt, id_token, access_token }
      ▼
AgentCore Runtime ──▶ agent verifies JWT against Cognito JWKS
                       ├─ resolves customer_id (custom:customer_id claim or email match)
                       ├─ pins the system prompt to that customer
                       ├─ uses customer_id as the memory actor_id
                       └─ writes an AUDIT log line for every action "on behalf of" the user
```

The portal never sends a plaintext "I am customer X" — it sends a signed token the
agent independently validates, so identity cannot be forged by the client.

## Setup

1. **Cognito user pool** with an **app client** that has `ALLOW_USER_PASSWORD_AUTH`
   enabled. Create your test user (no sign-up needed):

   ```bash
   aws cognito-idp admin-create-user \
     --user-pool-id <POOL_ID> \
     --username priya.sharma@example.com \
     --user-attributes Name=email,Value=priya.sharma@example.com Name=email_verified,Value=true
   # set a permanent password so there's no NEW_PASSWORD challenge (optional):
   aws cognito-idp admin-set-user-password \
     --user-pool-id <POOL_ID> --username priya.sharma@example.com \
     --password 'SomeStr0ng!Pass' --permanent
   ```

   > The email you assign must match a customer's `email` in
   > `app/order_support_agent/mock_data/customers.json` (that's how the agent maps
   > the Cognito user to `CUST-1001`). Alternatively add a `custom:customer_id`
   > attribute on the user set to `CUST-1001` and the agent will use it directly.

2. **Agent config** — set these in `agentcore/.env.local` (and the matching
   `envVars` in `agentcore/agentcore.json`) and redeploy the agent:

   ```
   COGNITO_REGION=us-west-2
   COGNITO_USER_POOL_ID=<POOL_ID>
   COGNITO_APP_CLIENT_ID=<APP_CLIENT_ID>
   REQUIRE_VERIFIED_IDENTITY=false   # set true to reject unverified callers
   ```

   Then: `agentcore deploy`

3. **Portal config**:

   ```bash
   cd app/customer_portal
   python -m venv .venv && . .venv/Scripts/activate   # Windows PowerShell
   pip install -r requirements.txt
   cp .env.example .env   # then edit .env
   ```

   Ensure your local AWS credentials can call `bedrock-agentcore:InvokeAgentRuntime`.

4. **Run**:

   ```bash
   streamlit run app.py
   ```

## Security notes

- **Token storage:** tokens are kept only in Streamlit server-side `session_state`;
  they are never written to the URL/query string, mitigating leakage via shared links.
- **Session fixation:** a fresh, unpredictable `runtimeSessionId` is generated on each
  login and discarded on logout.
- **Rotation:** access/id tokens are refreshed automatically before expiry using the
  refresh token; logout calls Cognito `GlobalSignOut` to revoke tokens.
  Enable **refresh token rotation** on the Cognito app client (console: App client →
  Auth Flows / Refresh token rotation, or CLI
  `aws cognito-idp update-user-pool-client --refresh-token-rotation Enabled`) so each
  refresh issues a new refresh token and invalidates the previous one.
- **Least trust:** the agent re-verifies every token (signature, issuer, audience,
  expiry) — the portal is not a trusted identity source.
- **Audit:** the agent emits structured `AUDIT {...}` JSON with `initiator`
  (`user`/`agent`/`both`/`external`) and `act_chain` on every invoke and tool call.
  See `app/order_support_agent/monitoring/README.md`.
