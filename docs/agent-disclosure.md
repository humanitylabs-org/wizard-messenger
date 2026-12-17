# Which AI reads a Wizard chat (issue 895)

In a Wizard-to-Wizard chat each side sees which kind of AI, if any, reads the other side, and the thread says so when
it changes. Declared, not enforced: nothing is blocked and nobody is asked to consent.

## Classes and words

| Class | Header words | When |
|---|---|---|
| `none` | No agent | No agent may read Messenger, and no Tinfoil feature reads this chat |
| `private` | Private · Tinfoil | Every agent that may read Messenger runs on Tinfoil, or (no such agent) Catch me up reads this chat |
| `cloud` | Cloud agent · <provider> | Any other agent may read Messenger. Without a known provider: plain "Cloud agent" (fail honest) |

Only these words, never a model name. An expiry (the app key's Agent access with minutes, or a 24 hour Catch me up grant) adds ", until <time>".

## Where a box's own class comes from (`web.ViewServer.agent_read`, `agent_disclosure.own_state`)

- **Agents that may read Messenger**: every row with a level above No access in Settings › Agents: the Wizard's own
  agents (`wizard_agents.py`, the same levels Connected accounts › Agent access sets), per-agent keys (`agent_keys.py`)
  and the Wizard app key (`permissions.AgentAccess`, with its optional `until`).
- **Provider**: the Agent Service gateway may name the agent's AI provider (its `model.provider`, e.g. `anthropic`,
  `openai`, `tinfoil`) in `X-Wizard-Agent-Provider` on its /mcp calls. Messenger keeps it on that agent's row, and only
  from a call that carries the gateway's grant key (wizard-agent-service sends it with its grant headers: the main
  agent's current Hermes provider from `/api/model/options`, mapped to `claude` / `chatgpt` / `tinfoil`; any other
  agent's own `model.provider`). Agent keys and the app key never name one, so when any reading agent has no declared
  provider the class is `cloud` with no name. An agent seen before this header existed keeps no provider until its next
  call.
- **Messenger's own Tinfoil feature for that chat**: a Catch me up grant for the chat (Catch me up runs on Tinfoil through
  the attested app link); a 24 hour grant sends its expiry as `until`. Translation runs on the box's own model, so it does not count. Drafts are written by agents,
  so they count under the agents above.

## How it travels

An ordinary encrypted chat message in the chat (kind 9 inside kind 445, like issue 885's in-chat profile): a plain first
line `Wizard agent: <words>` for other Marmot clients and, in invisible tag characters, `{"v":1,"agent_read":{"class",
"provider","until"}}`. Sent by the engine's guard (every 15 s) when the chat is first seen, when the class changes and
once a day. Never in a public profile (kind 0) or any relay-visible tag. Messenger hides these messages, keeps the
newest per chat and member in `agent-disclosure.json` (it survives a restart) and adds a thread line for every change of
the other side's class. The inbox mirror touches the chat on a change, so an open chat refreshes within its 30 s pass.

## Groups

Wizard chats are two-person today (the engine refuses group chats). The view already takes the strictest class over all
other members ("Cloud agent reads this chat (Alex)") and the contact sheet lists each member, for when groups come.
