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

## First PR boundary

This PR establishes:

- schema version 1 for one-turn tasks;
- an HTTP adapter for one real OpenTalos turn;
- deterministic reply expectations;
- local JSON reports with task, model, session, usage, tool, latency, and error
  evidence;
- a validate/run CLI and smoke task.

It intentionally does not add Inspect AI imports to OpenTalos core, change the
existing `/eval` endpoints, or expose a long-running evaluation service.

## Follow-up boundaries

Inspect AI integration must live behind the optional `inspect` dependency group
in `agenteval/`. Multi-turn Session reuse requires an explicit continuation
contract from the adapter. Final-state checks must use an isolated workspace
and must not rely on the developer's home directory.
