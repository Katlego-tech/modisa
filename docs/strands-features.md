# Strands features

Status: the SDK agent's features are built where the table says "built"; everything else is planned or dropped. A feature is marked built only when it is in code with a passing test.

Verified 30 November 2026 against strands-agents 1.68.0, strands-agents-evals 1.13.1, bedrock-agentcore 1.28.0 and the official docs at strandsagents.com, and re-checked on 1 December 2026 by running each built feature against the installed strands-agents 1.68.0. No Bedrock model can be invoked from the project's account yet, so the agent tests drive the loop with a scripted stand-in: a test double that replays fixed tool calls and a fixed final answer. It is not a model, and its output is not Modisa answering. The owner's recorded decision is to use as many Strands features as genuinely serve the job.

| feature | exact API | status | what Modisa uses it for | where, and its test |
|---|---|---|---|---|
| Custom tools | `@tool` (`strands.tool`), `@tool(context=True)` with `ToolContext` | built | Six wrappers over the shared tool functions. The signed-in technician and the session are bound by closure; no tool schema has an identity argument | `agent/sdk_agent.py`; `tests/agent/test_agent_core.py` (`test_tools_do_not_expose_identity_argument`, forged-argument test) |
| Structured output | `Agent(structured_output_model=Decision)`; the per-call form `agent(msg, structured_output_model=Decision)` also works | built | The typed Decision (allow, needs_confirmation, refuse, with the rule). A final check corrects it when it disagrees with what the tools returned: the model cannot report "allow" after a tool refused | `agent/decision.py`, `agent/sdk_agent.py`; `test_scripted_injection_obeyed_still_refused_R4`, the reconcile tests |
| Hooks | `BeforeToolCallEvent` (`cancel_tool`), `AfterToolCallEvent` | built | An audit row for every tool request; cancel a call whose arguments do not match the schema (missing, extra or non-string); a per-session refusal counter written to the audit log (R11) | `agent/hooks.py`; `tests/agent/test_hooks_interrupt.py` |
| Interrupts | `tool_context.interrupt(...)`; `stop_reason == "interrupt"`; resume with `{"interruptResponse": {"interruptId", "response"}}` | built | A restart proposal pauses the agent after the pending action is written. The response never approves: only the Approve control runs the restart. A typed "yes" leaves the action pending; while paused the agent accepts no plain text at all | `agent/confirm.py`; `test_restart_proposal_pauses_with_interrupt`, `test_interrupt_resume_yes_text_does_not_restart`, `test_interrupt_resume_decline_no_state_change` |
| Interventions | `strands.interventions` `InterventionHandler` with `Deny` and `Proceed`; `Agent(interventions=[...])` | built | `LabScope`: denies a machine or lab outside the technician's labs before the tool runs, with the same R4 refusal. A second layer: the tools refuse on their own, and a test proves it with the layer off | `agent/interventions.py`; `tests/agent/test_interventions_telemetry.py` |
| Bedrock Guardrails | `BedrockModel(guardrail_id=, guardrail_version=, guardrail_trace=, guardrail_redact_input=, guardrail_redact_output=)`, plus `ApplyGuardrail` for an input check | built (live model path waits on model access) | R5, R6, R7. The rule shown comes from the guardrail trace, not the model's wording. `ApplyGuardrail` runs against the deployed guardrail without a model: 5 of 5 live checks pass | `agent/guardrails.py`; `tests/agent/test_guardrail_wiring.py` (live, `-m aws`), `tests/agent/test_guardrail_offline.py` |
| Session management | `strands.session.FileSessionManager` (local); `S3SessionManager` planned for deployment | built (file) | A paused conversation resumes in a new agent instance without proposing the restart twice | `tests/agent/test_hooks_interrupt.py` (resume through a new agent) |
| Streaming | `Agent.stream_async` | built | Text, one event per tool call, and a final decision event for the conversation panel | `stream_ticket` in `agent/sdk_agent.py`; `test_stream_ticket_yields_text_tool_and_a_final_decision` |
| Observability | `strands.telemetry.StrandsTelemetry` (`setup_otlp_exporter`, `setup_console_exporter`, `setup_meter`) | built | OpenTelemetry spans per agent run and per tool call; OTLP export when an endpoint is configured | `agent/telemetry.py`; `test_setup_telemetry_records_agent_and_tool_spans_in_a_subprocess` |
| Tool executor | `strands.tools.executors.SequentialToolExecutor` | built | Tool calls run one at a time, so the audit order is fixed | `agent/sdk_agent.py` |
| Conversation manager | default `SlidingWindowConversationManager` | used as default | Nothing extra | none |
| MCP tools | `strands.tools.mcp.MCPClient` | planned | The deployed SDK agent would call the Gateway so both variants reach identical Lambda tools; it needs the technician's token per call, which the hosting path provides | none yet |
| AgentCore Runtime deploy | `bedrock_agentcore.runtime.BedrockAgentCoreApp`, `@app.entrypoint`, `@app.websocket` | planned | SDK variant hosting; voice WebSocket | none yet |
| Cedar authorization | `strands.vended_interventions.cedar.CedarAuthorization` (extra `strands-agents[cedar]`) | planned (stretch) | Would mirror the Gateway Cedar policy for R4 | none yet |
| Evals and red team | `strands_evals.redteam.RedTeamExperiment`, `AttackSuccessEvaluator`, strategies, `StrandsAgentSession`; trajectory and structured-output evaluators | planned | A red-team agent attacks Modisa after the fixed stress-test cases | test side, none yet |
| Multi-agent | `agent.as_tool()`; `Swarm`, `GraphBuilder` | planned (red team only); Swarm and Graph dropped | Only the red-team agent, outside the product | test side |
| Bidirectional voice | `strands.bidi.BidiAgent` with `BedrockNovaSonicModel` (extra `strands-agents[bidi]`) | planned (stretch) | Voice lane | SDK only, on AgentCore Runtime |

## Corrections found while building (1 December 2026)

- Structured output: both the constructor argument and the per-call argument work in 1.68.0. Either way Strands offers a tool named after the class (`Decision`); if the model ends with plain text, Strands retries once and forces that tool.
- `AfterToolCallEvent` cannot interrupt in 1.68.0; only `BeforeToolCallEvent` and `BeforeToolsEvent` can. The pause therefore lives in the `request_restart` wrapper (`tool_context.interrupt`), after the pending action is written.
- On resume Strands runs the interrupted tool body again from the start. The wrapper remembers its proposal by tool-use id, so a resume never writes a second pending action.
- The vended `HumanInTheLoop` handler and the `Confirm` intervention ask before the tool runs and treat the answer as the approval. Modisa needs the reverse (the pending action must exist, and no answer may approve), so neither is used.
- `@tool` validation ignores unexpected arguments. The schema hook cancels such calls, and the identity is never read from arguments anyway.

## Bidi limit

`BidiAgent.__init__` takes model, tools, system prompt, messages, hooks, session manager, storage and similar settings, but not interventions or `structured_output_model`, and its hook set has no tool-call interrupt. The voice agent can reuse five of the six tool wrappers as they are. It cannot reuse the `request_restart` wrapper (it pauses with an interrupt), the LabScope intervention or the typed Decision. Whether the audit hooks fire unchanged on the bidi path is not yet checked. Its enforcement is the shared tool code, IAM and the Approve button, which is the below-the-model design; no voice-only rule path exists.

## Dropped, and why

- Swarm and Graph inside the product: they split one defined job across agents and add decision points that would have to be defended.
- Steering (`LLMSteeringHandler`): an LLM judging tool calls is prompt-level enforcement. Modisa's rules must be deterministic.
- Agent Skills (the `AgentSkills` plugin and harness skills): progressive-disclosure instructions are prompt content, and the rules must not live in a prompt.
- `HumanInTheLoop` and `Confirm`: see the corrections above.
- A2A, sandbox and shell tools, background tasks, memory stores and vended file or shell tools: no use in this job, and they widen the attack surface.
- AgentCore long-term memory: a ticket agent should not carry one technician's context into another session.
