# Frontend surfaces

Chat UI = separate app: own build, own layout, own theme tokens. Host only serves and opens it. Reason: host CSS and release cycle must not break chat, and chat must run in page, window, panel.

## Build and serve

| Item | Rule |
| ---- | ---- |
| Location | Own folder and `package.json`; artifact copied to host static path by build script |
| Base path | Relative to host path; no absolute domain in bundle |
| Served by | Host page that already checks session + permission |
| Runtime config | Host injects `{ apiBase, locale, texts, version }` before module script. No token, no agent-api address |
| Auth | Same-origin session cookie + host CSRF mechanism |
| Cache | Hashed files; host page not cached |
| Texts | Dictionary from host i18n; product name is config |
| Layout | Own tokens for color, radius, type; light and dark; no host stylesheet |

## Surfaces, one bundle

| Surface | Use | Form |
| ------- | --- | ---- |
| Page or window | Main work with agents | Sidebar + conversation |
| Side panel | Ask about open record | iframe, no sidebar, agent and subject fixed |
| Mobile | Small screen | New tab; sidebar as drawer |

Surface from strict parse of query: unknown value = standalone. Panel parameters are hints; server checks permission.

Both surfaces use one turn engine and one message renderer. Fork = two sets of bugs.

## Panel life

| Moment | Behavior |
| ------ | -------- |
| First open | iframe created then, not at page load |
| Loading | Background equals chat theme: no flash |
| Host shows other record | `set-subject`; panel loads that conversation |
| Running turn while switching | Server continues; late events of old conversation dropped |
| Host closes record | iframe removed; nothing lost |
| Session expired in panel | `unauthorized` to host; host runs its login flow |
| Link to record in answer | `open-record` to host; host opens native screen |

`Content-Security-Policy: frame-ancestors 'self'` on chat page. Other pages keep their policy.

## Message door

One module per side: `templates/reference-code/embed-bridge.ts`. No other `postMessage` or `message` listener.

| Check | Rule |
| ----- | ---- |
| Origin | Exact match. `targetOrigin` never `*` |
| Source window | Is the expected peer |
| Discriminator | Fixed `channel` field |
| Type | Closed set; each with payload validator |
| Before `ready` | Host queues |

| Direction | Types |
| --------- | ----- |
| Panel to host | `ready`, `open-record`, `open-file`, `unauthorized`, `close` |
| Host to panel | `set-subject` |

Never through door: tokens, messages, prompts.

## Browser storage

| Data | Where |
| ---- | ----- |
| Theme, sidebar open | `localStorage` |
| Open conversation id | `sessionStorage` (tab) |
| Messages, titles, subject names, tokens, `thread_id`, draft answers | **FORBIDDEN** |

One storage module with allowed keys; test fails on any other key.
