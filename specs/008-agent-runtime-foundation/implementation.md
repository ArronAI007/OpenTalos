# Implementation Evidence: Agent Runtime Foundation

**Date**: 2026-12-05

## Delivered

- Session/Turn/AgentRun/Event/Usage/Capability schema.
- SQLite WAL + 5s busy timeout shared by API, Gateway, and control plane.
- Session lifecycle, stale-session recovery, cancellation, retention.
- Session state, event replay, SSE stream, usage, requests, and cancellation APIs.
- Runtime creates sessions/turns and mirrors tool/approval/usage events.
- Gateway request correlation: session/turn/run/parent/attempt/billable.
- Failed retry attempts are recorded as non-billable attempt rows.
- Session usage is projected from the Gateway ledger.
- Capability manifest, session policy, runtime gate, and tool denial audit.
- External AgentRun records, stdout/stderr/exited events, start/stop supervisor.
- POSIX PTY support; Windows PTY uses optional pywinpty and reports a clear error when absent.
- External Agent version probe, minimum-version compatibility, transactional config writes and rollback.
- Usage page Session list and Gateway request drilldown.
- Capability toggles in SessionMonitor.

## Verification

```text
Python: 1065+ passed
Web:    194 passed
tsc:    pass
eslint: pass
Concurrent session load: 4 sessions, 0 errors
```

## Remaining platform work

- Windows ConPTY is optional and not exercised on the current macOS test host.
- External Agent adapters currently use generic command/config interfaces; vendor-specific
  config schemas can be added without changing the Session ledger.
