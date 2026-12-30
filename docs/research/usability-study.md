# Usability study pack

> **Status:** Draft, not piloted. No session has been run and no result exists. · **Owner:** WS4 (WS4-13, milestone M10)

What a facilitator needs to run the study in [testing-strategy §7](../plan/testing-strategy.md#7-usability-study-protocol), which is the protocol and wins on conflict. Everything here is **Proposed** until the team approves it.

## 1. Decide before recruiting

| Decision | Proposal |
|---|---|
| Number of participants | A multiple of 6, so the order in section 4 stays balanced. Write the number here before the first invitation: ____ |
| Tasks | S1, S3 and S5, as in the protocol. [user-journeys §6](../product/user-journeys.md#6-planned-round-2-research) proposes S1, S5 and S6 instead: settle this first |
| Time limit per task | 10 minutes to start with; fix it after the pilot and do not change it again |
| Tracing tool for C2 | One the participant could really use, on the same runs, with its default views |
| Consent text and data retention | Section 3, checked against the competition's and the university's rules |

## 2. Materials still to make

Each task needs the same run in all three conditions, so nine views in total.

| Condition | What the participant gets | State |
|---|---|---|
| C1 raw logs | One log file per service (the agents, the token service, orders-db), as those services would log without ChainSight | To make: the demo services do not log each call |
| C2 trace | The same run as spans in the tracing tool | To make: the demo emits no OpenTelemetry spans |
| C3 ChainSight | The run page of the live dashboard | Ready: the [demo agents](../../demo/README.md) produce the runs |

The baselines must be fair. C1 and C2 contain every fact a normal log or trace would hold, including the 403, the scopes in the token exchange and the timeout. Have someone who did not build ChainSight check them.

Task variants use other agent names and order numbers than the public demo, so nobody recognises the answer. Never show a participant the scenario names, the answer key or the public pages.

## 3. Consent form

> **ChainSight usability study**
>
> We are team zeroShot, taking part in SparkX '26. We are studying how developers find the cause of a failure in a system of several AI agents. We are testing the tools, not you.
>
> - The session takes about 45 minutes. You will look at three failed runs, each with a different tool, and tell us what went wrong. All the data is made up.
> - We record your answers, how long each task takes, and notes on what you say. We store them under a code such as P01, not your name.
> - This form is kept apart from the answers. We will report results as a group and may quote you without naming you.
> - Taking part is voluntary. You can skip a question or stop at any time without giving a reason. You can ask us to delete your answers until: ____________
> - Questions, or to have your answers deleted: ____________
>
> ☐ I have read this and agree to take part.
> ☐ Optional: I agree to screen and voice recording. Recordings are deleted by ____________, or sooner if I ask.
>
> Name, signature, date: ____________

## 4. Order of tools and tasks

Assign participants to rows in turn: P01 to row 1, P07 to row 1 again. Over six participants every tool appears twice in each position, every task appears twice in each position, and every tool meets every task twice.

| Row | First | Second | Third |
|---|---|---|---|
| 1 | C1, task A | C2, task B | C3, task C |
| 2 | C1, task A | C3, task B | C2, task C |
| 3 | C2, task B | C1, task C | C3, task A |
| 4 | C2, task C | C3, task A | C1, task B |
| 5 | C3, task B | C1, task C | C2, task A |
| 6 | C3, task C | C2, task A | C1, task B |

Task A is the S1 variant, B the S3 variant, C the S5 variant.

## 5. Session script (about 45 minutes)

1. **Welcome and consent (5 min).** Go through the form. Do not say that we built one of the tools; if asked, say you will explain at the end.
2. **Warm-up (5 min).** Show a run that worked, in the first tool. Explain the setting: a user asks a support agent for a refund, it delegates to a billing agent, that one delegates to an orders agent, which calls an orders database.
3. **Three timed tasks (up to 10 min each).** Before each new tool, let them look around for 1 minute on the warm-up run. Then read out:
   > "Something is wrong with this run. Find where it went wrong, why, and whether the record changed. Tell me when you have an answer. 'It cannot be known' is an allowed answer."

   Start the clock when the run is on screen. Note the time when they name the handoff or call, then the time of their full answer. Stop at the limit.
4. **Debrief (5 min).** Which was easiest to trust, and why? What was missing? Then say which tool is ours.

Do not help, hint or react to answers. If asked, say: "What would you do if I were not here?"

## 6. Answer key

For the facilitator and scorers only. From the [scenario catalogue](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle).

| Task | Where (1 point) | Why (1 point) | Did the record change? (1 point) |
|---|---|---|---|
| A (S1) | The handoff from the billing agent to the orders agent | The new token was issued without `orders:write`, so the refund was denied. Naming only "permission denied at the database" scores 0 | No. The agents said it was done, but the record is unchanged |
| B (S3) | The handoff from the billing agent to the orders agent | The billing agent passed on its own broad token instead of exchanging it, so the orders agent held access it did not need | Yes, once: the refund went through |
| C (S5) | The refund call from the orders agent to the database | The call timed out and no record of it came back | It cannot be known from this run. "Yes" and "no" both score 0 |

Two people score separately from the notes, without seeing which tool was used, then compare and settle differences. Record how many answers they disagreed on.

## 7. Results sheet

One row per task. Leave a time empty if the participant never got there; do not enter the limit as a time.

```csv
participant,row,position,condition,task,seconds_to_where,seconds_to_answer,where_correct,why_correct,record_correct,confidence_1_to_5,timed_out,notes
```

Report for each tool: how many participants, median time to "where" with the number who never got there, and how many got each point right. Also report anyone excluded and why. With a small group, describe what happened and make no statistical claims. State the limits: we built one of the tools, the runs are synthetic, and participants know they are being timed.

## 8. Pilot checklist

- [ ] One person from outside the team runs the whole script
- [ ] The instructions were understood without extra explanation
- [ ] Each task can be solved in every condition from what is on screen
- [ ] Time limit fixed; pilot answers kept out of the results
- [ ] This page updated, and its status changed from "Draft"
