# Product vision

> **Status:** Draft for Round 2 · **Owner:** WS4 (demo, testing and documentation) · Source of truth for problem, evidence and users: the Submission 1 proposal (`docs/Submission- 1-zeroShot.pdf`). Architecture: [overview](../architecture/overview.md). Scope and requirements: [scope.md](scope.md).

## 1. Problem statement

Developers who build multi-agent AI workflows cannot tell, when a step is denied, fails or does something it should not:

- on whose behalf an agent acted,
- where along the chain its authority changed, and
- whether the action actually happened.

A user asks agent A; A delegates to B, B to C, and C calls a tool such as an orders database. Each agent holds its own API keys, OAuth scopes or service account.

### 1.1 Three kinds of failure

| Kind | What happens | Example |
|---|---|---|
| **Wrongly denied** | A permission is lost at one handoff; the failure only appears three agents later. The developer joins every agent's and service's logs by hand to find it. | Token exchange succeeds but the exchanged token carries only `openid`; every tool call is denied |
| **Wrongly allowed** | B forwards the user's full token to C (token passthrough), or every agent shares one service account, so C can do far more than its task needs. | C holds `hr:read` it never needs |
| **Unclear outcome** | The agent reports "done" but the tool failed; a step times out and nobody knows whether the record changed; a retry runs the action twice; a workflow is marked failed although three of five steps completed. | "Refund ran twice" |

### 1.2 Why it happens

1. **Identity systems were built for single users and services.** A bearer token says "whoever holds this may act" and carries no record of the chain.
2. **Agent protocols carry credentials but do not define what a delegated authority means.** In A2A the server, not the caller, creates the task ID, so a permission cannot simply be tied to a task when it starts [3].
3. **Decision, claim and effect are logged in three places, and nothing links them.** The decision ("allowed"), the claim ("I did it") and the effect ("row 42 changed") live apart.
4. **The caller is an LLM.** It takes a different path each run and can be manipulated, so what an agent says it did cannot be trusted on its own.

### 1.3 Impact

In WSO2's HR-to-IT agent sample, the token exchange succeeded but the exchanged token carried only `openid`. Every IT tool call was denied. A developer investigating the tool would see the denial, while its cause lay at the earlier exchange. The report gives no diagnosis time ([WSO2 iam-ai-samples PR #49](https://github.com/wso2/iam-ai-samples/pull/49)).

## 2. What ChainSight answers

One page per run answers three questions. The vocabulary is defined in [domain-model](../architecture/domain-model.md).

| Question | Record family | Written by |
|---|---|---|
| Who allowed it, through which agent? | Authority: runs, hops, credentials, scopes | Agent SDK |
| What did the agent say happened? | Claim | Agent SDK (shown as the agent's word, not as truth) |
| Did it really happen? | Verification and evidence | Tool SDK, with a tool-role key |

**Core rule:** an agent saying "completed" never counts as verified on its own. Claim, evidence and verification are separate records; no verification means `unverified`, never success ([domain-model, intro](../architecture/domain-model.md)).

ChainSight explains five causes with deterministic rules ([findings-rules](../architecture/findings-rules.md#5-the-rules)): authority lost at a handoff (F1), token forwarded or shared (F2), more access than needed (F3), agent's claim not trusted (F4), retries and timeouts (F5).

## 3. Evidence that the problem exists

### 3.1 Public developer reports

The 30 November 2026 review recorded **11 GitHub records across eight repositories**: six issues, four pull requests and one discussion. The search covered delegation, token forwarding, scope propagation and tool failures. The table is reproduced from proposal section 3.1.

| Observed pattern | Public report | What the author reported |
|---|---|---|
| Authority lost at a handoff | [WSO2 iam-ai-samples #49](https://github.com/wso2/iam-ai-samples/pull/49) | The token exchange succeeded, but the IT agent lost the scopes its tools required. |
| | [A2A discussion #930](https://github.com/a2aproject/A2A/discussions/930) | The user's authorization header disappeared before the executor received the request. |
| | [agentscope-java #3938](https://github.com/agentscope-ai/agentscope-java/pull/3938) | The user and session IDs were lost when a message crossed the agent boundary. |
| | [stls-ai #74](https://github.com/sparkle-stls-ai/stls-ai/issues/74) | The identity check verified the delegation scope, then discarded it before tool execution. |
| Caller identity lost | [A2A #2028](https://github.com/a2aproject/A2A/issues/2028) | The feature request describes a final agent that sees its immediate caller's credential but cannot trace it back to the user. |
| | [AWS Labs open-agentic-platform #9](https://github.com/awslabs/open-agentic-platform/pull/9) | The gateway recorded the workload identity, so tool calls could not be attributed to the user. |
| Wrong authority | [microsoft-agentic-harness #773](https://github.com/MCKRUZ/microsoft-agentic-harness/pull/773) | A delegated agent's tool calls inherited the entry agent's authorization. |
| | [kagent #3052](https://github.com/kagent-dev/kagent/issues/3052) | Python wrappers could send a default admin user ID on controller calls. |
| Unclear outcome | [CrewAI #3154](https://github.com/crewAIInc/crewAI/issues/3154) | The agent produced a plausible search result without invoking the search tool. |
| | [CrewAI #8088](https://github.com/crewAIInc/crewAI/issues/8088) | After a tool failure, the parallel planner could mark the task complete and start the next agent. |
| | [CrewAI #2881](https://github.com/crewAIInc/crewAI/issues/2881) | After a version change, a tool was called repeatedly even though its first invocation succeeded. |

A developer's account, from CrewAI #3154 (public issue report): "There are no traces of tool usage in logs or the Phoenix interface." The reporter had checked both places after the agent produced a search result.

### 3.2 Published sources

| Ref | Source | Used for |
|---|---|---|
| [1] | [OWASP Top 10 for Agentic Applications 2026, ASI03: Identity and Privilege Abuse](https://genai.owasp.org/agentic-applications-2026/asi03-identity-and-privilege-abuse/) | Identity and privilege abuse is a listed risk |
| [2] | [Palo Alto Networks, OWASP Top 10 for Agentic Applications 2026 Is Here](https://www.paloaltonetworks.com/blog/cloud-security/owasp-agentic-ai-security/) | Illustration: a support agent reusing an administrator's credential to reach HR data |
| [3] | [A2A Protocol Specification](https://a2a-protocol.org/latest/specification/) | The A2A server assigns the task ID |
| [4] | [A2A Discussion #2472](https://github.com/a2aproject/A2A/discussions/2472) (team member proposal, November 2026) | Separate records for an operation, its evidence and its acceptance |
| [5] | [Tenuo](https://github.com/tenuo-ai/tenuo) | Capability tokens with signed receipts and a delegation-chain viewer |
| [6] | [MCP Security Best Practices, token passthrough](https://modelcontextprotocol.io/specification/2025-11-25/basic/security_best_practices) | Guidance warns against token passthrough |

### 3.3 Limits of the evidence

- **No denominator.** The 11 records document failures across projects; they cannot estimate how often the problem occurs.
- **No comparable diagnosis times.** The reports give none, so "costs developer time" is a reasoned claim, not a measurement.
- **No team-run research yet.** The proposal reports no team-run interviews or timed observations. Planned research is described in [user-journeys §6](user-journeys.md#6-planned-round-2-research).
- **Alternatives compared from public documentation only;** not every tool has been run.

## 4. Target users

| Group | Who | Need |
|---|---|---|
| **Primary** | The developer who builds and debugs multi-agent workflows (for example with LangGraph, CrewAI or the A2A SDK) at a software company, startup or university research team, asked "why did this run fail?" or "did the agent actually do it?" | Find the failing handoff and establish whether the record changed |
| **Others affected** | Security engineers who must find over-permissioned agents (served later from the same traces); end customers whose data the agents reach; compliance reviewers who ask "who allowed this?" | Permissions report and exportable evidence |
| **Who would pay** | Engineering managers and heads of platform (team plan); security teams (permissions and audit view) | **To be validated in Round 3** |

Recruitment is planned, not done: UCSC final-year project teams and alumni, and Sri Lankan engineers working on agent integrations, including developers at WSO2. Personas: [user-journeys](user-journeys.md).

## 5. Alternatives and the gap

| Alternative | Does well | Falls short for our user |
|---|---|---|
| Manual log joining (today's workflow) | Uses logs already collected by each service | Slow and error-prone; logs show "service-account-7 wrote row 42", not "user X via A→B→C" |
| LLM observability (LangSmith, Langfuse, OpenTelemetry traces) | Shows what ran, in what order, how long, what it cost | Records execution, not whose authority each call used; takes the agent's reported result at face value |
| Capability tokens (Tenuo, Biscuit, Macaroons) | Authority can only narrow at each handoff, checked at the tool; Tenuo adds signed allow/deny receipts and a delegation-chain viewer [5] | Helps only teams that adopt the token system; shows the authority chain but not whether data really changed; assumes the right grants are known |
| Agent gateways (Gravitee, Kong) and OAuth token exchange (RFC 8693) | Authenticate callers and apply per-skill policy at a proxy; token exchange can record a delegation chain | See only the hop they sit on; token exchange is rarely implemented in agent frameworks; no outcome record |

**The gap ChainSight closes:** correlating, for the same handoff, the delegated authority, the agent's claim and the tool's evidence, using the team's existing credentials and without a new token system.

## 6. Hypothesis and success measures

**Hypothesis.** Developers can diagnose failed or over-permitted steps faster and more accurately with this view than with their current logs.

| Measure | How | Target / state | Checked by |
|---|---|---|---|
| Findings correct | All five rules tested against known outcomes in the demo suite (S1–S7) | Exact match with the [oracle](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) | Scenario tests ([testing-strategy](../plan/testing-strategy.md)) |
| Diagnosis accuracy and time | Equivalent cases with ChainSight versus raw logs (and an observability trace as a second baseline) | No result yet; Round 2 exercise is planned | Usability exercise |
| Added latency per call | Benchmark of the SDK hot path | < 1 ms p95 ([overview quality goal 4](../architecture/overview.md#quality-goals-in-priority-order)) | Latency benchmark |

## 7. Non-goals (first version)

From proposal section 6 and [scope.md](scope.md):

- Blocking or enforcing permissions: ChainSight observes and verifies only.
- A new permission or token system.
- Multiple frameworks at launch (LangGraph would follow).
- Machine-learning detection.
- Storing prompts, payloads, raw tokens or real customer data.
- Billing, single sign-on or large-scale deployment.
