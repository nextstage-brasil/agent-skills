# Acceptance

Automate with fake agent-api that streams scripted frames.

## Identity

1. Captured agent request has service key and agent token; no session token
2. Agent token refused on ordinary routes; session token refused on tool route
3. User without permission: same denial on screen and through agent
4. Response of every chat route: no `thread_id`, no `system_prompt`

## Turn

5. Frames reach client before upstream ends
6. `completed`: message saved before terminal sent
7. Upstream closes without terminal: client gets `failed`; lock clear
8. Upstream silent past idle: `failed`; lock clear
9. Upstream down: `503`, no SSE header, lock clear
10. Second send while running: `409`; over user limit: `429`
11. Client disconnects mid-turn: answer saved; reload shows it
12. Turn longer than stale time but active: second send still `409`
13. Stop: agent receives cancel with full identity; stream ends `cancelled`
14. Logout: running turns cancelled

## HITL

15. Pending question survives reload
16. Option outside saved interrupt refused
17. Empty decision never approves
18. Double answer: one runs
19. `always_escalate` without role refused; approver from session

## Agents

20. New agent row usable without deploy
21. Persona edit applies to next turn
22. Deactivated agent: history readable, no send
23. Conversation cannot change agent or subject

## UI

24. Each phase of state table
25. Event of conversation A ignored while B open
26. Door ignores wrong origin, window, channel, type
27. Storage has allowed keys only
28. Panel follows host record; closing loses nothing

## Manual, with real agent

29. Proxy in path does not buffer: first status under 2 s
30. Other screens usable while answer streams
