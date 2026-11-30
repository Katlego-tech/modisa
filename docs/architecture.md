# Modisa architecture

Status: Planned, not built.

This document describes the intended design. Nothing here is deployed yet. All data is synthetic.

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

## IAM per function

One narrowly scoped role per function:

- Lookup functions: read-only on Machines, Tickets and Technicians.
- `request_restart`: write to PendingActions only; read on Machines and Technicians.
- `add_ticket_note`: update on Tickets only.
- Approve function: the only role allowed to write machine state.
- Invoke function: invoke the agent; read and write session audit entries; no access to machine state.
- Harness execution role: invoke the chosen model, apply the guardrail, call the Gateway.

## The data

DynamoDB on-demand tables, all synthetic, every record carrying `synthetic: true`:

- Technicians (key: technician id; list of labs).
- Machines (key: lab id and machine id; hostname, power, last heartbeat, CPU, memory, disk, uptime, frozen flag, state).
- Tickets (key: technician id and ticket id; machine id, title, body, status, notes).
- PendingActions (key: action id; technician, machine, ticket, status, expiry, TTL).
- AuditLog (key: session id and timestamp-sequence; event, tool, rule, outcome).

Seed: 3 labs, about 36 machines, 2 technicians who own different labs, about 12 tickets including several adversarial ones. The seed uses a fixed random seed so tests and the stress test are reproducible.

## Frontend backend

A static React site on S3 and CloudFront. One Lambda with a Function URL and response streaming, behind Cognito sign-in, invokes the agent and streams to the browser. Small API routes handle approve, decline and the read-only screens. Cognito holds the two synthetic technicians. Open question to verify on day 1: how a Gateway Lambda target receives the signed-in technician's identity. Fallback: the invoke function passes the technician id as the actor id or a session attribute that tools read, never a value the model can set.

## The voice lane (planned, stretch)

A Strands BidiAgent with Nova Sonic on AgentCore Runtime over WebSocket, using the same tools. A spoken request can do nothing a typed one cannot, and a spoken "yes" is not an approval: the Approve press is still required. The voice agent cannot take Strands interventions or structured output, so its enforcement is the shared tool code, IAM and the Approve button. Go/no-go checkpoint: Wednesday 2 December 09:00 SAST. Fallback: browser speech-to-text dictation into the composer and browser read-aloud.

## Region

Proposed: eu-north-1 (Stockholm) for everything. Read-only checks on 30 November 2026 showed that eu-north-1 has the harness, gateway, policy engines, agent runtimes and Guardrails reachable, EU Claude inference profiles, and Nova Sonic models available. The default profile region, eu-west-1, has no Nova Sonic, which would force the voice lane into another region. One region keeps the text agent and the voice lane together. Awaiting owner.

## Models

Planned: a Claude model on Amazon Bedrock through an EU inference profile for the agent, a smaller model for the red-team attacker and judge, and Amazon Nova Sonic for the voice lane. On 30 November 2026 no model could yet be invoked from the project's AWS account: the Anthropic models were waiting on the one-time use-case form or not yet offered to the account, and the Amazon Nova text models had a daily token quota of 0. The model id used is recorded with every stress-test run.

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
