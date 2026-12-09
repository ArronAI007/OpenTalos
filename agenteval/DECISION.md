# Agent Evaluation Foundation

Status: accepted for implementation

## Context

OpenTalos currently has two separate evaluation-related paths:

- The application-level `/eval` flow runs one real chat turn and asks an LLM for
  a 1-5 quality score.
- AgentRL captures trainable episodes with token IDs, logprobs, and rewards.

Neither owns the full evaluation lifecycle. OpenTalos already persists ordered
session events and local JSONL traces, so the main gap is a reproducible task
protocol, an external runner, and deterministic scoring.

## Decision

Use Inspect AI as the execution and scoring engine, beginning with a
framework-neutral task/result protocol.

- Keep evaluation in an independent `agenteval/` process boundary.
- Call OpenTalos only through its public HTTP API.
- Keep `Episode` for RL training and `EvalTask` for evaluation.
- Prefer deterministic final-state and trajectory checks over LLM judges.
- Preserve OpenTalos as the product UI and data owner.

## Implemented foundation

The evaluation foundation establishes:

- schema version 1 for one or more turns;
- an HTTP adapter that reuses one OpenTalos task across a multi-turn sample;
- deterministic reply and tool-trajectory expectations;
- local JSON reports with task, model, session, usage, tool, latency, and error
  evidence;
- an Inspect AI `Task`, `Solver`, and `Scorer` adapter;
- native and Inspect command-line entry points, plus smoke tasks;
- a local evaluation service with SQLite run state and report retrieval.

Inspect AI remains isolated behind the optional `inspect` dependency group. It
is never imported by OpenTalos core or the existing `/eval` endpoints.

## Follow-up boundaries

Final-state checks must use an isolated workspace and must not rely on the
developer's home directory. UI integration remains separate from the Inspect
execution engine and talks to the local evaluation service.
