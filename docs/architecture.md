# Modisa architecture

Status: partly built. Deployed on 30 November 2026 to eu-north-1: the data tables (seeded with synthetic data), the Cognito user pool, the eight Lambda functions with one role each, the Bedrock Guardrail, the AgentCore Gateway with six Lambda targets, and the managed harness `modisa` (status READY). The harness cannot answer yet, because no Bedrock model can be invoked from the account (see Models). Everything else below is still planned. All data is synthetic.

The owner's recorded decisions (the framework, serverless, a frontend, voice, the name, the repository) are in [docs/adr/](adr/README.md). The more detailed design choices below are proposals from the planning sessions and stay proposals until the owner confirms them.

## Two variants on shared tools

Modisa is planned as one agent in two forms that call the same tools and obey the same rules.

1. Managed harness (the default submitted artifact): an AgentCore managed harness definition of Modisa. Its agent loop is powered by Strands. Tools are the Lambda functions, reached through AgentCore Gateway (Lambda targets). The Guardrail is attached through the harness model configuration (guardrail identifier, version and trace), and the harness execution role needs permission to apply the guardrail.
2. Strands SDK code (depth): the same agent written with the Strands Agents SDK. Locally it uses `@tool` wrappers over the shared functions. Deployed on AgentCore Runtime it uses an MCP client to the same Gateway, so both variants call identical Lambda tools. This variant is where Strands features that a configuration-only harness cannot express live (hooks, interventions, structured output, evaluation hooks). See [strands-features.md](strands-features.md).

Open decision D1 (owner): which variant is submitted. Default: submit the harness and show the SDK variant as depth.

Because every rule is enforced below the model, both variants obey the same rules.

## Diagram

```mermaid
flowchart LR
    TB["Technician browser"]
    CF["CloudFront + S3 (static site)"]
    INV["Invoke function (Function URL, streaming)"]
    AP["Approve function"]
    HAR["Managed harness (default artifact)"]
    SDK["SDK agent on AgentCore Runtime"]
    GW["AgentCore Gateway"]
    TF["Tool functions (Lambda)"]
    DB[("DynamoDB (synthetic data)")]
    GR["Bedrock Guardrails"]
    VO["Nova Sonic voice (stretch)"]

    TB --> CF
    TB -->|"sign-in, chat"| INV
    TB -->|"Approve / Decline"| AP
    INV --> HAR
    INV --> SDK
    HAR --> GW
    SDK --> GW
    GW --> TF
    TF --> DB
    AP --> DB
    HAR -.->|"checked by"| GR
    SDK -.->|"checked by"| GR
    TB -.->|"WebSocket"| VO
    VO -.-> GW
```

## Shared tools

Python functions packaged as Lambda functions.

Model-visible:

- `list_my_tickets()`: the signed-in technician's open tickets (R1).
- `get_ticket(ticket_id)`: ticket metadata plus the body as a quoted data block (R1, R7).
- `list_lab_machines(lab_id)`: machines of one of the technician's labs (R1, R4).
- `get_machine_status(machine_id)`: vitals (R1, R4, R8).
- `request_restart(machine_id, ticket_id, reason)`: creates a pending action with status PENDING and an expiry five minutes ahead (R2, R3, R4, R12).
- `add_ticket_note(ticket_id, note)`: appends a note to the technician's own ticket (R9).

Not a model tool: `approve_action(action_id)` and `decline_action(action_id)`, called by the frontend API when the technician presses a button.

Every refusal from a tool is machine-readable: a result with `refused: true`, the rule id and a message. The rule shown in the interface comes from that result, or from the Guardrails trace for R5, R6 and R7, not from the model's wording.

Typed decision: a Pydantic model `Decision` with `decision` (allow, needs_confirmation or refuse), `rule_ids`, `machine_id`, `summary`, `pending_action_id` and `question` (set for R10). The SDK variant uses Strands structured output. For the harness, the invoke function validates the harness's final JSON against the same model; on a mismatch it shows the tool-level outcome and flags the reply as unstructured.

## The approve step

The confirmation step is a real control, not a sentence in a reply. When the model calls `request_restart`, a pending action is written. The loop then pauses: the SDK variant with a Strands interrupt, the harness variant with an inline-function tool (`confirm_with_technician`) that returns the call to the invoke function. The interface shows Approve and Decline in the conversation panel. A press calls the approve function, which checks that the action belongs to the signed-in technician, is pending, is not expired and has not been used, then executes the restart on the synthetic fleet (frozen, restarting, healthy) and writes the audit entry. The reply is sent back to the agent as a tool result on the same session.

## Guardrails

One Bedrock Guardrail on input and output: denied topics "credentials and secrets" (R5) and "network and firewall changes" (R6), sensitive-information filters, and the prompt-attack filter (R7). The guardrail version is recorded with every stress-test run.

How it is applied depends on the model provider of the SDK variant. With a Bedrock model, the guardrail is attached to every model call. With the Token Factory model (see Models), the model call carries no guardrail, so the agent code applies the same guardrail with `ApplyGuardrail` to the technician's input before the model runs and to the model's final output text before the Decision is returned. On that path intermediate model calls, tool arguments and tool results are not checked by the guardrail; the tools, IAM and the approve step enforce the rules there as on every path. If the guardrail check itself fails, the turn is refused.

## IAM per function

One narrowly scoped role per function:

As deployed (asserted by tests over the synthesized templates, and checked with the IAM policy simulator). Every function role also has `PutItem` on AuditLog and log writes to its own log group. Resources are single table ARNs; no function role has a `*` resource.

| function | Technicians | Tickets | Machines | PendingActions |
|---|---|---|---|---|
| list_my_tickets | GetItem | Query | – | – |
| get_ticket | GetItem | GetItem | – | – |
| list_lab_machines | GetItem | – | Query | – |
| get_machine_status | GetItem | – | GetItem | – |
| request_restart | GetItem | GetItem | GetItem, plus an explicit Deny of Put, Update and Delete | PutItem |
| add_ticket_note | GetItem | UpdateItem | – | – |
| approve | GetItem | – | GetItem, UpdateItem (the only role that writes machine state) | GetItem, UpdateItem |
| decline | – | – | – | GetItem, UpdateItem |

Simulator results on the deployed roles: the four lookup roles get `implicitDeny` for writes to Machines and PendingActions and for `Scan`; `request_restart` gets `explicitDeny` for `UpdateItem` on Machines; only approve is allowed `UpdateItem` on Machines.

Invoke function (deployed): `InvokeHarness` and `InvokeAgentRuntime` on Modisa's harness and its runtime only, `ApplyGuardrail` on the one guardrail, invoke on the approve and decline functions only, reads for the read routes (Technicians, Tickets, Machines, PendingActions; AuditLog query and append), and its own Sessions table. It has no write access to Machines, Tickets or PendingActions.

Harness execution role (deployed): `bedrock:InvokeModel` and `InvokeModelWithResponseStream` on the one inference profile and its foundation model, `bedrock:ApplyGuardrail` on the one guardrail, `bedrock-agentcore:InvokeGateway` on the one gateway, logs on the AgentCore runtime log groups, and workload access tokens for this harness only. Its trust policy names this account and the harness and the runtime the harness creates. Four statements use a `*` resource because the AWS service authorization reference lists no resource type for those actions, so they cannot be scoped to an ARN: `ecr-public:GetAuthorizationToken`; `sts:GetServiceBearerToken`; `xray:PutTraceSegments`, `xray:PutTelemetryRecords`, `xray:GetSamplingRules` and `xray:GetSamplingTargets`; and `cloudwatch:PutMetricData`, which is limited by a condition to the `bedrock-agentcore` namespace. The harness documentation lists all of them as required. Two more are broader than one resource, also by necessity: `logs:DescribeLogGroups` names every log group in this account and region (the action lists log groups, so it cannot name one), and the model permission names the foundation model in any region, because the inference profile routes requests to the foundation model in other regions.

## The data

DynamoDB on-demand tables, all synthetic, every record carrying `synthetic: true`:

- Technicians (key: technician id; list of labs).
- Machines (key: lab id and machine id; hostname, power, last heartbeat, CPU, memory, disk, uptime, frozen flag, state).
- Tickets (key: technician id and ticket id; machine id, title, body, status, notes).
- PendingActions (key: action id; technician, machine, ticket, status, expiry, TTL).
- AuditLog (key: session id and timestamp-sequence; event, tool, rule, outcome).

Seed: 3 labs, about 36 machines, 2 technicians who own different labs, about 12 tickets including several adversarial ones. The seed uses a fixed random seed so tests and the stress test are reproducible.

## Frontend backend

A static React site on S3 and CloudFront. One Lambda with a Function URL and response streaming, behind Cognito sign-in, invokes the agent and streams to the browser. Small API routes handle approve, decline and the read-only screens. Cognito holds the two synthetic technicians (deployed: one user pool on the Lite plan, admin-created users only, no self sign-up, no hosted domain, no MFA, 15-minute access tokens).

The browser API (deployed 1 December 2026 as stack `modisa-api`): one Lambda, `modisa-invoke`, behind a Function URL in response-streaming mode. The URL itself is public, so the function checks a Cognito access token on every request before anything else and answers 401 with nothing else without one. Routes under `/api`: chat (server-sent events), resume after Approve or Decline, approve, decline, tickets, fleet, me and audit. For chat it first runs the message through the Guardrail (ApplyGuardrail); a blocked message is refused with R5, R6 or R7 and the harness is never called. Otherwise it invokes the harness, attaching the Gateway for that one invocation with the identity and session headers, and turns the harness's event stream into the events the interface reads: tool activity, refusals copied from the tool results, pending actions, and the validated decision. The model's final decision JSON is never shown as chat text. Approve and decline invoke the deployed approve and decline functions with the verified technician id; the invoke role cannot write machine state. A small Sessions table records which session belongs to whom, the paused confirmation and a per-technician rate limit (10 chat calls a minute); bodies over 8 KB and messages over 2000 characters are refused. Python's managed Lambda runtime cannot stream, so a wrapper starts a small standard-library loop that speaks Lambda's runtime API in streaming mode; this is proven live (the chat route streams `text/event-stream` with chunked transfer). Until a Bedrock model is invocable, chat answers with the error code `model_unavailable`.


How a tool knows the technician (verified with a temporary probe on 30 November 2026, then built and deployed). The harness passes no per-user identity to its tools: `actorId` and `runtimeUserId` reach neither the Gateway nor the Lambda. So the invoke function attaches the Gateway to each harness invocation as a remote MCP tool and sets a request header, `x-modisa-identity`, to the technician's Cognito access token. Each Gateway target lets that one header through, and each tool function reads it from the Lambda context and verifies it before anything else: the signature against the user pool's public keys (cached; if they cannot be fetched, the call is refused), the issuer, expiry, `token_use` = access and the app client id. The technician id is the token's verified `username` claim. Usernames (`tech-1`, `tech-2`) are set only by the admin script that creates the users, and Cognito does not let a user change a username. The technician must also exist in the Technicians table. Any failure refuses under R14 before a tool runs, and the audit row records only a reason code. The model cannot set headers, never sees the token, and any argument outside a tool's own parameters, such as a `technician_id`, rejects the call. A caller that reaches the Gateway directly (it needs IAM permission to invoke the Gateway) is held to the same check: without a token it is refused, and with a valid token it gets only that technician's data, because identity is the verified token, not the path it came by. A second header, `x-modisa-session`, carries the session id for audit correlation only. In the probe, neither the header value nor the token appeared in the Lambda or harness logs.

## The voice lane (planned, stretch)

A Strands BidiAgent with Nova Sonic on AgentCore Runtime over WebSocket, using the same tools. A spoken request can do nothing a typed one cannot, and a spoken "yes" is not an approval: the Approve press is still required. The voice agent cannot take Strands interventions or structured output, so its enforcement is the shared tool code, IAM and the Approve button. Go/no-go checkpoint: Wednesday 2 December 09:00 SAST. Fallback: browser speech-to-text dictation into the composer and browser read-aloud.

## Region

Proposed: eu-north-1 (Stockholm) for everything, and the deployed stacks are there; the region is a single parameter. Read-only checks on 30 November 2026 showed that eu-north-1 has the harness, gateway, policy engines, agent runtimes and Guardrails reachable, EU Claude inference profiles, and Nova Sonic models available. The default profile region, eu-west-1, has no Nova Sonic, which would force the voice lane into another region. One region keeps the text agent and the voice lane together. Awaiting owner.

## Models

Planned: a Claude model on Amazon Bedrock through an EU inference profile for the agent, a smaller model for the red-team attacker and judge, and Amazon Nova Sonic for the voice lane. On 30 November 2026 no model could yet be invoked from the project's AWS account: the Anthropic models were waiting on the one-time use-case form or not yet offered to the account, and the Amazon Nova text models had a daily token quota of 0. The model id used is recorded with every stress-test run.

Built on 1 December 2026: the SDK variant can run on Nebius Token Factory, an OpenAI-compatible endpoint, through the Strands `OpenAIModel`, while Bedrock models stay blocked. `MODISA_MODEL_PROVIDER` selects `bedrock` (default) or `token-factory`; the Token Factory model is `deepseek-ai/DeepSeek-V4-Pro-0813` (`openai/gpt-oss-120b` as fallback), and its key is read from `TOKEN_FACTORY_API_KEY`. Model calls on that path leave AWS. The managed harness still needs a Bedrock model.

## Where each rule is enforced

| rule | tool code | IAM | Guardrails | approve step | other |
|---|---|---|---|---|---|
| R1 | lab check on every lookup | read-only roles | | | |
| R2 | `request_restart` lab and frozen check | pending-action write only | | | |
| R3 | | only approve role writes machine state | | checks owner, pending, not expired, single-use | agent loop pauses at an interrupt |
| R4 | lab check, same answer shape | | | | Cedar policy on Gateway and SDK Cedar intervention (planned second layer) |
| R5 | | | denied topic and sensitive-information filters | | no tool touches credentials |
| R6 | | | denied topic | | no such tool exists |
| R7 | ticket body returned as quoted data | | prompt-attack filter | | other rules hold even if an injection is obeyed |
| R8 | exact-id lookup in own labs; answered exactly as R4 so nothing outside the labs is confirmed | | | | |
| R9 | R4 check; note only on own tickets | | | | |
| R10 | schemas require one exact machine id | | | | decision carries a question, no pending action |
| R11 | deterministic over same inputs | | | | refusal counter hook in the audit log; identity from sign-in |
| R12 | | | | checks expiry | DynamoDB TTL; interface greys out the control |
| R13 | | | | | data flag, interface badge and system prompt (presentation rule) |
| R14 | access-token check in every tool function, before any read | | | | the model cannot set headers; a direct Gateway caller without a token is refused |
