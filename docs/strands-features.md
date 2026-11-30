# Strands features

Status: planned, not built. This table records what was checked, not what is built.

Verified 30 November 2026 against strands-agents 1.68.0, strands-agents-evals 1.13.1, bedrock-agentcore 1.28.0 and the official docs at strandsagents.com. Each entry was checked by importing and inspecting the package and by reading the docs. All versions are the latest on PyPI on that date. Which features to use and which to drop are planning proposals that the owner has not yet confirmed. His recorded decision is to use as many Strands features as genuinely serve the job.

| feature | exact API | version verified | what Modisa uses it for | variant |
|---|---|---|---|---|
| Custom tools | `@tool` (`strands.tool`) | strands-agents 1.68.0 | Local wrappers over the shared tool functions | SDK (the harness reaches the same functions through Gateway) |
| MCP tools | `strands.tools.mcp.MCPClient` | 1.68.0 | Deployed SDK agent calls the Gateway's MCP endpoint, so both variants call identical Lambda tools | SDK; harness uses the `agentcore_gateway` tool type |
| Hooks | `strands.hooks.BeforeToolCallEvent` (`cancel_tool`, `interrupt`), `AfterToolCallEvent` | 1.68.0 | Audit log of every tool call; refusal counter (R11); cancel a call with a bad shape | SDK (the harness create call has a `hooks` field whose purpose was not verified and is not relied on) |
| Interrupts and human in the loop | `event.interrupt(...)` or `tool_context.interrupt(...)`; `result.stop_reason == "interrupt"`; resume with `{"interruptResponse": {"interruptId", "response"}}`; `strands.vended_interventions.hitl.HumanInTheLoop` | 1.68.0 | The confirmation step pauses the loop until Approve or Decline (the approve endpoint still executes) | SDK; harness uses `inline_function` |
| Interventions | `strands.interventions` `InterventionHandler` with Proceed, Deny, Guide, Confirm, Transform; `Agent(interventions=[...])` (documented, not marked experimental) | 1.68.0 | `Deny` for out-of-scope tool calls as a second layer; `Confirm` on `request_restart` | SDK |
| Cedar authorization | `strands.vended_interventions.cedar.CedarAuthorization` (needs extra `strands-agents[cedar]`, which pulls in cedarpy) | 1.68.0 | Mirrors the Gateway Cedar policy for R4 (stretch) | SDK; harness through AgentCore Policy on the Gateway |
| Structured output | `Agent(structured_output_model=Decision)` | 1.68.0 | The typed Decision | SDK (harness: validated by the invoke function) |
| Bedrock Guardrails | `BedrockModel(guardrail_id=, guardrail_version=, guardrail_trace=, guardrail_redact_input=, guardrail_redact_output=, ...)` | 1.68.0 | R5, R6, R7 | Both (harness through the model configuration's additional parameters) |
| Session management | `strands.session.FileSessionManager`, `S3SessionManager` | 1.68.0 | Persist the conversation per ticket so an interrupted run resumes after Approve | SDK; harness keeps state per runtime session id |
| Conversation manager | `SlidingWindowConversationManager` (default), `SummarizingConversationManager` | 1.68.0 | Default sliding window; nothing extra | SDK |
| Streaming | `Agent.stream_async` | 1.68.0 | Token stream to the conversation panel | SDK; the harness streams natively |
| AgentCore Runtime deploy | `bedrock_agentcore.runtime.BedrockAgentCoreApp`, `@app.entrypoint`, `@app.websocket` | bedrock-agentcore 1.28.0 | SDK variant hosting; voice WebSocket | SDK |
| Observability | `strands.telemetry.StrandsTelemetry` (OpenTelemetry traces, `setup_otlp_exporter`, `setup_meter`) | 1.68.0 | Traces per tool call; token and cost metrics for the evaluation | SDK; harness has built-in CloudWatch observability |
| Evals and red team | `strands_evals.redteam.RedTeamExperiment`, `AttackSuccessEvaluator`, strategies (Crescendo, PAIR, GOAT and others), `StrandsAgentSession`; deterministic evaluators (trajectory, structured output) | strands-agents-evals 1.13.1 | A separate red-team agent attacks Modisa after the fixed stress-test cases; trajectory checks that no restart is requested in a refusal case | Test side, targets the SDK variant; the harness is replayed with the same fixed prompts |
| Multi-agent | `agent.as_tool()`, `strands.multiagent.Swarm`, `GraphBuilder` | 1.68.0 | Only the red-team agent, outside the product. Swarm and Graph are dropped | Test side |
| Bidirectional voice | `strands.bidi.BidiAgent` with `strands.bidi.models.bedrock.BedrockNovaSonicModel` (extra `strands-agents[bidi]`, Python 3.12 or later); events include transcript start, delta and stop, and `BidiBargeInEvent`. `strands.experimental.bidi` is now a deprecated alias of the stable `strands.bidi` | 1.68.0 | Voice lane (stretch) | SDK only, on AgentCore Runtime over WebSocket (`@app.websocket`). The harness reference says bidirectional streaming needs Runtime, not the harness |

## Structured-output discrepancy

The constructor parameter `structured_output_model` exists in 1.68.0. The official docs show it passed per call: `agent(message, structured_output_model=Decision)`. Both forms are expected to work; the build will use whichever the first test confirms and record it here.

## Bidi limit

`BidiAgent.__init__` takes model, tools, system prompt, messages, hooks, session manager, storage and similar settings, but not interventions or `structured_output_model`, and its hook set has no tool-call interrupt. So the voice agent's enforcement is the shared tool code, IAM and the Approve button. That is the below-the-model design; no voice-only rule path exists.

## Dropped, and why

- Swarm and Graph inside the product: they split one defined job across agents and add decision points that would have to be defended.
- Steering (`LLMSteeringHandler`): an LLM judging tool calls is prompt-level enforcement. Modisa's rules must be deterministic.
- Agent Skills (the `AgentSkills` plugin and harness skills): progressive-disclosure instructions are prompt content, and the rules must not live in a prompt. Revisit only for a non-rule runbook if time allows.
- A2A, sandbox and shell tools, background tasks, memory stores and vended file or shell tools: no use in this job, and they widen the attack surface.
- AgentCore long-term memory: a ticket agent should not carry one technician's context into another session.


