# Identity & Audit Monitoring

Structured audit lines are emitted as:

```text
AUDIT {"ts":...,"action":"agent_invoked|tool_called|tool_result|access_denied|invocation_rejected",...}
```

Logger name: `order_support_agent.audit` (runtime and gateway Lambda).

## Actor-chain CloudWatch Logs Insights

Replace the log group with your AgentCore runtime log group (typically
`/aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT`):

```sql
fields @timestamp, @message
| filter @message like /AUDIT /
| parse @message /AUDIT (?<audit_json>\{.*\})/
| filter ispresent(audit_json)
| sort @timestamp desc
| limit 100
```

Filter denials:

```sql
fields @timestamp, @message
| filter @message like /AUDIT /
| filter @message like /"decision":"deny"/ or @message like /invocation_rejected/ or @message like /access_denied/
| sort @timestamp desc
| limit 50
```

Trace one session:

```sql
fields @timestamp, @message
| filter @message like /AUDIT /
| filter @message like /"session_id":"<SESSION_ID>"/
| sort @timestamp asc
```

## Metric filters & alarms

From `app/order_support_agent/monitoring/`, run (PowerShell):

```powershell
.\setup_cloudwatch_alarms.ps1 -LogGroupName "/aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT" -Region us-west-2
```

This creates:

| Metric | Pattern | Alarm |
| --- | --- | --- |
| `InvocationRejected` | `invocation_rejected` | ≥1 in 5 min |
| `AccessDenied` | `access_denied` | ≥1 in 5 min |

Namespace: `Ecommerce/OrderSupportAgent/Identity`.

## What each audit field means

| Field | Meaning |
| --- | --- |
| `initiator` | `user` / `agent` / `both` / `external` |
| `act_chain` | Provenance labels, e.g. `["user:CUST-1001","agent:order_support_agent"]` |
| `requested_by` | `user_prompt` / `agent_plan` / `external_system` |
| `decision` | `allow` / `deny` |
| `tool` | Tool name when applicable |
