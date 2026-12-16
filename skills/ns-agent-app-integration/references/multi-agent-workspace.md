# Several agents on one screen

Default: agents are personas, rows in application DB, one compiled graph. Each turn carries `agent { id, system_prompt }`.

## Persona or real second agent

| Need | Answer |
| ---- | ------ |
| Different tone, focus, vocabulary, suggestions | Persona |
| Anchored to one business record | Persona + `requires_subject` |
| Different tools, data boundary, approval policy, model budget | Second graph or capability profile: `ns-agent-architecture` |
| Agents calling each other | Supervisor topology: `ns-langgraph-agents` `architectures.md` |

Test: same user asks persona A and B for same record. Must answers differ in **access**? No: persona. Yes, because of who the user is: persona too, tool route decides. Yes, because of which agent it is: capability profile.

Capability profile = named tool subset fixed in runtime config, chosen by server-side `kind`. Never a list inside persona text. Reduces tools; user permission still decides.

## Collapsing one deployment per agent

1. Keep one runtime; prompts of the others become registry rows
2. Compare tools and guards of copies: differences = capability profile or drift to fix
3. Old conversations: keep readable in application DB; `thread_id` of removed runtime is dead, so read-only or restart with summary
4. Remove copies and their keys

## Registry

| Field | Rule |
| ----- | ---- |
| `kind` | Closed set in code = behavior contract (`general`, `subject`). Many agents share one kind. Not free text |
| `is_system` | Seeded per tenant; admin may adjust text, not delete or change `kind` |
| `system_prompt` | Admin only. Length cap. Change audited. Applies to next turn of open conversations |
| `requires_subject`, `available` | Derived on server from `kind` + module flags |
| Icon, color | Keys of closed sets. UI maps to assets; no URL, no hex |
| Suggestions | Per agent, ordered; click fills or sends |

Persona text = untrusted configuration: cannot add tools, skip HITL, raise limits. Motor rules in graph win.

Planned agent: visible, `available: false`, "coming soon". No dead click.

## Subject-anchored conversation

| Rule | Detail |
| ---- | ------ |
| Open from host record | Find last conversation of user + agent + subject, else create on first message |
| Permission | Checked when opening and on every turn |
| Subject in prompt | Id sent as `subject_id`; agent does not search it |
| Subject name on screen | From application, not from agent |
| Question about another record | Agent answers within its access, or suggests general agent; binding unchanged |

## Screen

| Area | Content |
| ---- | ------- |
| Sidebar | New conversation, search, filters (agent with counts, favorites, archived), list grouped by date, agent badge per row |
| Picker | Cards: icon, name, description, available. One usable agent: skip picker. Agent that needs a record: "open from record", or record search first |
| Header | Agent badge, subject, actions |
| Empty state | Welcome + suggestions of chosen agent. Client-side; not saved as message |
| Switch agent | New conversation, explicit. Never swaps inside thread |

Conversation row created on first message. No empty rows.
