# Unified inbox preview (0.2.0-unified.1)

This branch adds People, Groups and Telegram to the existing Messenger UI. Matrix is **private transport**, not a second app or UI. The original Messenger tab, invitations, keyring unlock, drafts and shared Appearance/Back integration remain available.

## Baseline reconciliation

Started from `feature/private-beta-20261015` (`16e245e`), not the older MVP checkout. Compared its four view/test files with the uncommitted live-view snapshot: the only difference was the displayed version string. Thus the private-beta baseline already includes the live shared WizardApp client and Appearance work. The original checkout and live installation were not modified.

## Plumbing decision

Use **Synapse v1.166.0 with SQLite**, plus the official **mautrix-telegram Go/bridgev2 v0.2610.0 with SQLite**. Images are pinned by official multi-architecture manifest digest in `runtipi/docker-compose.yml`.

Continuwuity was considered first (the published v26.7.2 image exists), but its unattended appservice-registration/owner-bootstrap path was not proved here. Synapse provides config-file appservice registration and a documented shared-secret local user bootstrap; both are exercised by this preview. This is a conservative MVP fallback, **not a finding that Continuwuity is incompatible**. No Go or Rust build is needed for these services.

- Homeserver: registration closed, no federation listener, empty federation allowlist, no public rooms over federation, no trusted key servers, internal Compose network only, no host port. Server name is the installation-local `messenger.internal`.
- Telegram alone joins `telegram-egress`. Existing Messenger keeps its relay egress for Marmot; removing that would break the original app. Translation has a separate internal model lane and `model-egress`. These are network separations, not domain-firewall allowlists.
- A networkless first-start service generates stable appservice, provisioning, owner-bootstrap and worker-auth secrets. Files are private under this app's `/data`; no secret is committed, printed or sent to the browser. The worker mount contains only its own auth token, not Matrix/appservice secrets.
- All durable state is in `/data/{matrix,telegram,unified,translation}` alongside existing Marmot state. Synapse and bridge databases use SQLite for this single-owner preview.
- With no Telegram application credentials the bridge process stays dormant, its health check distinguishes dormancy, and the API says **Telegram not configured**. A dormant bridge is not claimed to be a connected Telegram account. Existing Telegram sessions are not started while credentials are absent.
- Configure `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` at install, then recreate the stack so init re-renders config. The UI uses the bridgev2 provisioning API for QR and phone/code/password steps, cancel and logout. Only the one internal owner is permitted; provisioning secrets never enter the UI.
- Internal owner creation is separate from the Marmot identity. The homeserver is not exposed to other Matrix clients or federation.

## Chats list

The first tab is **Chats**: only conversations that have messages, newest first, each showing its latest line and time (groups prefix the sender's first name). **Groups** works the same way. The full A–Z directory of people and groups appears only behind **New chat**, with search.

**Desktop split (0.2.0-unified.15.1).** When Messenger's own window is at least 900px wide (`SPLIT_MIN` in `static/unified.js`, measured on `#messenger`, never the device), the Inbox shows the chat list (header actions, filters, search, list) on the left at 320–380px and the open chat on the right, like Chats' session list beside its thread. Opening a row only redraws the right pane, so the list keeps its scroll, filters and search; the open row is highlighted (`.selected`, `aria-current`). The thread header has no Back there; its ✕ (Close chat), Back/Escape or the New chat button clear the chat to a New message pane on the right (0.2.0-unified.15.2): a focused "To:" search, New Wizard chat, and the A–Z people list from `directory`; picking someone opens that chat in place. That pane is also what shows when nothing is open. A native Wizard thread (`#workspace`) takes the right side the same way. Crossing the width line keeps the open chat (narrow shows it alone, wide shows it beside the list), and a pending draft save is flushed rather than dropped when switching chats. Narrower windows, including phones and their title-bar tools, are unchanged. Guard: `tests/desktop_split_browser.cjs`.

## Telegram history

On login the bridge creates rooms for the owner's 50 most recent Telegram chats and copies the last 50 messages of each (forward backfill, which stock Synapse supports). Chats beyond those 50 appear when they next get a message. The chat list is fetched only at sign-in, so Disconnect deletes the bridged copies (never anything on Telegram) and the next Connect rebuilds every chat with fresh history; cards for removed rooms are dropped. Photos, video, voice, files, locations and stickers show as a short label plus any caption; group messages show the sender's name. Older history (backward backfill) needs Beeper's batch-send API and stays off.

## Agent access boundary

The app's machine key (`MESSENGER_API_TOKEN`) is held by the Wizard host, so any agent on the box can find it. With that key alone an agent can read status and identity, mint the owner's view ticket, resolve a contact address and run passphrase-proved setup. Every message, contact, People/Groups, send, sync, translate or Telegram-login route answers `403 agent_access_off`.

The owner can allow agent access for 1 hour or 24 hours from **Connected accounts → Agent access**; it turns itself off when the time ends, and only the passphrase-unlocked owner session (cookie + CSRF) can change it. Every machine-key request outside the open set is logged by route shape (`/api/unified/people/:id/send`, never ids or content) and the last 20 entries show in the same panel. This guards against accidental exfiltration; an agent with host root can still read app data or mint a view session deliberately, so the private-agent seal remains the policy boundary until Messenger and the agents run in separately administered containers.

## People, Groups, translation

A SQLite person has a display name, language and optional preferred identity. Each contact auto-creates an identity/person. Merge moves identities and their histories; Separate creates another person without deleting messages. The default reply channel is the identity with the newest incoming message; an explicit preferred identity or visible channel selector overrides it.

Telegram portal metadata determines person vs group; Matrix spaces are omitted. Every chat (people, groups, merged people) can carry owner-assigned labels, a label is a named group of chats you filter by across networks and can exist while empty (see docs/labels-groups.md). Existing Marmot supports DMs only; this change does not invent Marmot group-chat support.

Translation stays out of the way by default. Chats with no language set show the original text, send immediately and make no model calls. An incoming message containing letters outside the Latin script (Thai, Cyrillic, CJK…) gets a small **Translate** link; tapping it makes one cached model call and toggles between the English and the original. Setting a person's optional **Auto-translate** language switches that chat to the reviewed mode: incoming English is shown above the original, and outgoing English is previewed server-side, bound to the selected identity, and sent only after confirmation. Both source and sent text are retained. Confirmation uses a stable Matrix transaction ID; retries cannot change the body/channel. Failed translations offer **Send English original instead**, never silently pretend to translate. Cached translations include model and language in their key.

Since issue 209 (on for everyone) every translation the box makes (auto-translate, the send preview and a tapped Translate the browser can't do itself) runs on the box's own model: Argos Translate packages on CTranslate2 in the translation worker (`private_translation.py`), downloaded once per language pair on first use into `data/translation-models`. No message text goes to Tinfoil for translation. The Tinfoil notes below now apply to Catch me up and transcript formatting only. Since issue 861 transcript formatting is on for everyone with no switch (issue 792 had put it behind the cloud switch `tidy-transcripts`, now removed; a stored value is ignored): it reaches Tinfoil only through the attested Wizard Tinfoil app, which wizard-os DECISIONS #118 does not count as a cloud service. Without the link, or on any failure, Transcribe saves the raw text.

Messenger never calls `inference.tinfoil.sh` itself (wizard-os issue 1623): a plain TLS call with a raw key is **not client-side enclave attestation**, so the translation worker makes no model call and the install-form `TINFOIL_API_KEY` is no longer used. Every Tinfoil call (Catch me up, transcript formatting) goes through the Wizard Tinfoil app, whose official SDK verifies the enclave before anything is sent and fails closed. Translation is assistive, not guaranteed correct: review the send preview.

Catch me up and transcript formatting go through the Wizard Tinfoil app on the same box (issue 251, `tinfoil_link.py`): the owner's Messenger page asks Tinfoil for a Messenger-only box token (`POST /wizard-tinfoil/api/app-tokens`, as Search's AI overviews do), Messenger keeps it 0600 in `unified/tinfoil-link.json` and calls `http://wizard-tinfoil:18804/v1` (override with `MESSENGER_TINFOIL_APP`). The Tinfoil key never leaves the Tinfoil app; Remove on the Tinfoil page revokes the token. Without the link, the error says Tinfoil isn't connected and offers Open Tinfoil.

A tapped **Translate** first uses (issue 199, on for everyone) the browser's own built-in translator (Chrome's `Translator` and `LanguageDetector` APIs, on-device language packs), so that text never leaves the device and is not cached on the box. Where the browser has no built-in translator (Safari, Firefox, phones today), the language is unknown or the pack can't be fetched, Translate falls back to Tinfoil as above. Auto-translate chats and the send preview also translate on the device (issue 204, on for everyone): a browser with a built-in translator opens auto-translate chats with `?translate=device`, so the box queues nothing for Tinfoil, translates incoming messages to English itself (a message it can't read goes to the one-message translate route, i.e. Tinfoil), and sends its own translation of a reply to the preview (`translated`, `on_device: true`), which the box binds to that preview like a Tinfoil result (the mention check still applies). Browsers without one (Safari, Firefox, phones today) use Tinfoil as before.

Holding a chat in the list (or right-clicking it on a computer) offers **Agent keeps a draft ready** / **Stop keeping a draft ready** (issue 201, on for everyone), for people and groups, without opening the chat. An open chat shows a one-tap **Drafts** pill next to Catch me up (filled dot = on), which replaced the old ⋯ menu item.

### Privacy and MVP limits

The existing Marmot keyring remains encrypted, but the unified history mirror, Matrix/Telegram databases, cached translations and drafts are **plaintext on the box**. Protect the disk and backups. Telegram cloud chats are not end-to-end encrypted; Telegram secret chats are not supported. Text selected for translation leaves the box for Tinfoil. The browser uses the existing scoped Secure/HttpOnly session and Origin/CSRF boundary; no new unauthenticated private API or MCP message tools were added.

Text only. No media, edits/reactions, group creation, delivery/read receipts, remote contact discovery or phone push. Latest 2,000 local messages per merged thread are shown; initial Matrix sync is bounded, and a limited sync honestly warns that older history may be incomplete. Full historical backfill/pagination is follow-up work. Server-side Matrix sync continues while the browser is closed. Marmot ingestion/translation happens when the relevant API/view is opened.

## Wizard OS inbox feed

`GET /api/inbox` (`inbox_feed.py`) lists one item per chat the app badge counts: unread incoming messages, never muted or Low priority chats. Key `chat:<chat id>`, title = chat name, text = newest unread line (`N new · …` when more than one), time = its unix seconds, priority 3 (Messenger has no mentions yet), `open` = `#chat=<chat id>` (unified.js opens that chat on load or hashchange and drops the fragment), actions Reply (input), Draft me a reply (`ask`, handled by the shell's agent, never posted here) and Mark as read. Read-only, one SQL query.

Instant change signal (contract v1.1): the feed also carries `version` (an etag of the items) and `watch: "api/inbox/wait"`. `GET /api/inbox/wait?v=<version>` is a long poll: it answers at once with the feed (`changed: true`) when `v` is stale, otherwise it sleeps on `UnifiedInbox.cond` (the same condition every store write notifies for the view's own `api/unified/updates` long poll) and, after a write, re-reads the feed once (cached per store seq, so one query serves every waiter) and returns only when the version moved; after `hold` seconds (default and max 25) it returns `{inbox:1, changed:false, version}`. No DB work while it sleeps. At most 6 waiters (429 `busy` beyond, separate from the view's 8). Same owner-only auth as the feed; the owner ingress does not count it as activity (GET, not api/drafts), so deploy gates are unaffected.

`POST /api/inbox/act` `{key, action, text}`: `read` runs the same `people/<id>/read` route as opening the chat (badge, list and feed clear, read receipts go out); `reply` sends `text` through the view's `people/<id>/send` route (client id derived from chat + newest unread + text, so a retried tap never sends twice), then reads the chat. Anything else is 400; non-JSON is 415; body cap is the normal 64 KiB. Owner only, never a bearer: on a trusted Wizard install the authenticated ingress's per-request owner proof is the authority (the same proof that opens a view session) and writes need an allowed Origin and never `Sec-Fetch-Site: cross-site`; without trusted ingress the routes need the owner's view session plus CSRF like every other owner route. Errors use the feed contract's shape `{ok:false, error:"<message>", code}`. Wizard chats that exist only on this device (native rows without a mirrored chat, pending invites) keep their unread state in the browser and are not in the feed. Tests: `tests/test_inbox_feed.py`, `tests/inbox_link_browser.cjs`.

## Verification and preview

Light checks:

```sh
python3 -W error::ResourceWarning -m unittest discover -s tests -v
node --test tests/test_view.cjs tests/test_unified_view.cjs
python3 tools/build_view.py
```

`tools/unified_preview.py --directory <owned-empty-directory> --port <free-loopback-port>` prepares private configuration, refusing an unowned existing directory. It does not start anything or touch the installed app. A temporary `--source-mount` mode is explicitly pre-build QA, not proof of the final image.

Start with an architecture-matching loaded image:

```sh
docker compose --project-name messenger-unified-preview \
  --env-file <preview>/preview.env \
  -f runtipi/docker-compose.yml -f <preview>/override.json up -d
```

`tools/unified_preview_gateway.py` is an optional loopback HTTPS gateway fixture serving the real shared `app-client.js`; it is not a full Wizard/WAM installation. Mount its certificate and shared client read-only. The private preview contains disposable accounts only. The gateway bootstrap is appropriate only on loopback behind the tester's private connection.

`tools/unified_proof.py` runs **inside only the disposable preview**, guarded by `UNIFIED_PREVIEW_PROOF=1`. It creates real second-user Matrix rooms with explicitly simulated Telegram portal metadata, sends both directions, calls real Tinfoil, merges/separates identities, and assigns a group label. It does not authenticate Telegram or contact anyone. `tests/unified_browser.cjs` runs on the remote browser machine at 390×844, using actual API state; it checks physical Back overlay → thread → list → guarded root and saves screenshots.

Evidence boundaries: real Synapse/bridge health and registration, real bridgev2 phone-login-start with a dummy application ID, real local Matrix roundtrip and real Tinfoil calls. Portal/contact metadata is simulated. No real Telegram login, Telegram send/receive, or QR handshake is claimed; the dummy QR attempt timed out and the API returned a safe `upstream_unavailable` error. Existing unit tests are regression evidence, not a new full Marmot relay campaign.

`tools/build_unified_thales.py` is a **developer-only** source-build helper, not a recipient installer. Its name and defaults reflect the original development machine (Colima, Homebrew and an already-loaded architecture-matching MDK carrier). It verifies the carrier's committed SHA-256 values, labels the source revision and exports an image; it does not fetch or install the current Store release. Thales access and this helper are **not required** for recipients: the current public Store recipe pulls digest-pinned GHCR images. Follow [README.md](README.md) for installation. Any intentional source build runs from a pushed commit on the designated architecture-native build host via the durable worker, never on the control-plane VPS; this historical helper is not a clean-host build guarantee.

## Catch me up (0.2.0-unified.16.28)

Title-bar sparkle beside the chat menu, and "Summarize these" under the "N new messages" line, open an opaque bottom sheet with bullets (who said what, decisions, open questions, things aimed at the owner); each bullet opens its source message. Input is every unread message in the chat with no cap (if none are unread: since the owner last wrote, else the whole loaded history). When the text exceeds one pass (`SUMMARY_PART_CHARS`, 120000) it is split by time into parts, each summarized, then merged; the sheet footer says "Summarized N messages in K parts". The model call goes only through the Wizard Tinfoil app (`tinfoil_link.py`, its SDK checks the enclave first; wizard-os issue 1623). Model choice and the 8-transcript side-by-side test: `docs/catch-me-up.md`. Tables `catchup_grant` and `catchup_summary` are created with `CREATE TABLE IF NOT EXISTS`; existing data is untouched. Permission: AGENT-PERMISSIONS.md.

## 0.2.0-unified.16.321

- Read checks (issue 997, bug fix, on for everyone). WhatsApp group reads in WhatsApp's newer batched form arrive (bridge v0.2611.0). Telegram shows what was read before the box signed in or while it was offline, and reads in groups (`reads.patch`). A read of a line whose history is still loading counts once the line is stored. Once per box Messenger also reads every receipt the homeserver already holds (`catch_up_reads`), so older chats catch up after the update. Settings > Accounts says per account when a read receipt was last heard, or none yet, with how many matched no message (`read_receipts.py`, numbers and times only); Slack and ChatGPT Dots say they don't send them.

## 0.2.0-unified.16.320

- Your agent's answers come with a link to the exact chat, with any draft it saved waiting in it. (wizard-os#2017)

## 0.2.0-unified.16.319

- Share suggestions follow who the owner shares to (issue 990): the chats published to Wizard's share sheet (now 24),
  "Send to…" and "Forward to…" start with the chats he forwards to or shares into most, each share halving in weight
  every 14 days, then the newest chats. The box keeps one time per share and chat (`share_use`, 60 days, never the
  words), counts the forwards made before this version, and every device gets the same `used` times.
- An agent's reply shared into Messenger ("From Archimedes:" and a blank line) opens "Send to <name>" with the exact
  words and "Sends as Archimedes". Send takes the same path as `/api/agent-send`: the signed agent field on a Wizard
  chat, "From Archimedes" on the others. Put in message box keeps the old way. His own text still lands there unsent.

## 0.2.0-unified.16.318

- Search inside an open chat (issue 979): Search in the chat's header and ⋯ menu, or Ctrl/Cmd+F. The words are marked in
  the bubbles, newest match first, with "3 of 17" and up/down (Enter older, Shift+Enter newer); each match opens in its
  real place, with the history up to it loaded in growing pages. List shows all matches, From: picks one member of a
  group, the calendar jumps to a day's first message. Back or Escape closes the bar first; the chat and the draft stay.
  The same bar on every network, merged people and Wizard chats included, at every width.
- Both searches find a word from its start ("meet" finds "meetings"), ignoring case and accents, and Thai, Chinese,
  Japanese and emoji anywhere in a message. They also look in file names, link titles and addresses, and voice
  transcripts. About 50 ms on 100,000 messages.
- The list's search has filters: All, Chats, Messages, Photos & videos, Files, Links, Voice; a network; a from and to day.
  A result opens in its chat with the words marked; Back returns to the results.
- Contact info has Shared media: photos and videos, files, links and voice notes, newest first, each opening at its place.
- The index (`readiness/search.py`, filled by plain SQL triggers) is made again once on the first start, and an older
  version still works on it. Nothing leaves the box: only its own `api/unified/search` is asked.
- No switch: James asked for it on for everyone. Proof: `tests/search_stage.py` + `tests/search_chat_browser.cjs`.

## 0.2.0-unified.16.317

- Voice notes this Wizard could not transcribe yet are caught up (issue 986). An Agent Service that can't be reached no
  longer uses up a note's two tries: nothing is given up, and it is asked again every 20 seconds while a note waits.
  Once it answers, and after each start, the voice notes of the last 3 days that were missed are transcribed: those from
  before this box could, and once those the earlier version gave up on.
- The hold menu's preview says the same as the chat under a voice note: "Transcribing…", the words, or a button that
  works there too ("Retry transcription" after a failure). A note older than 3 days is asked for when the preview shows it.
- One log line per attempt: `messenger: voice transcript <message id>: done|retry|failed|missed|waiting, status <HTTP status>`.
  Never what was said.

## 0.2.0-unified.16.316

- Sent and read checks in the Messages list are on for everyone (issue 978, approved): the `list-checks` switch is gone
  and a stored value for it is ignored and dropped.

## 0.2.0-unified.16.315

- Sent and read checks in the Messages list (issue 978; feature, app switch `list-checks`, off): a chat whose latest
  message is yours shows ✓ (sent) or ✓✓ (read) right of its time, and with `delivered-ticks` on a muted ✓✓ once it
  reached their phone. No check for an incoming line, a draft, typing, a message still being sent or one not delivered.
  The row's `last` now names the account its message went out on (`identity_id`), and only that account's read mark
  counts, so a merged chat never borrows another network's receipt. Nothing extra is fetched and no receipt is sent.

## 0.2.0-unified.16.314

- Voice notes transcribe themselves (issue 977, no switch). Every new voice note, received or sent, on any network and in
  groups, is transcribed on the box as it arrives (`voice_transcripts.py`), saved through the Transcribe button's own
  path (so it is tidied the same way) and carried by the change feed, so the words are under it in the chat and in the
  hold menu's preview card. While it runs the note says "Transcribing…". One automatic try and one retry, then "Could
  not transcribe" with Retry transcription. An older note is transcribed once it is on screen in an open chat
  (`POST messages/<id>/transcribe`); audio sent as a file keeps the Transcribe button.
- The audio goes only to the Agent Service's `/wizard/voice/transcribe`, with Messenger's app token
  (wizard-agent-service#1074). It refuses when somebody else could read the audio (DECISIONS #118). Then, and with an
  older Agent Service, nothing is sent and the Transcribe button stays as before.
- New columns `message.transcript_state` and `message.transcript_error` (additive).

## 0.2.0-unified.16.313

- An old WhatsApp sign-in no longer speaks for the one that is linked (wizard-os issue 1930, bug fix, on for everyone).
  - Accounts shows the state of the sign-ins the network did not end. While a linked account's bridge is restarting it
    says Reconnecting, where it used to offer Connect (`signed_out_login.live_logins`, `Linked`).
  - A sign-in WhatsApp ended (its linked device is gone) is removed from the bridge once another one is connected. Its
    chats stay and keep saying that account is signed out.
  - A message the bridge refused only because the account was reconnecting says so and is sent again once the account is
    back, for up to six hours. Before, it said the account was signed out. New: `send_again.py`.

## 0.2.0-unified.16.312

- Disconnect does what it says, for every network (issue 967, bug fix, on for everyone). Its chats leave Messages at once,
  and their messages, pictures and cached copies are removed from the Wizard: from Synapse, from the bridge (which starts
  over with an empty database) and from Messages. Until now only Telegram's chats left the list, and no network's copies
  left the disk. Nothing changes on the network itself. New: `disconnect.py`, `plumbing/bridge_start.sh`
  (docs/synapse-storage.md).

## 0.2.0-unified.16.311

- The ChatGPT Dots bridge no longer shows as unhealthy while it works (issue 971): its health check called `curl`,
  which that image does not have. It now uses the image's `wget`, as the Telegram bridge's check does.

## 0.2.0-unified.16.310

- First open explains Messages (issue 966, no switch). While no account is connected and there are no chats, the list is
  one screen: what Messages is, a sample picture, one row per network with how it connects (a row starts that
  network's sign-in through its Accounts tile), five answers under "Before you connect", and who made it. Settings has
  About Messages with the same content. The words and pictures are `listing/` only (`listing.json` and PNGs captured by
  `LISTING_SHOTS=1 node tests/first_open_browser.cjs`); a new network needs its line in `connect`, which
  `tests/test_listing.py` checks. An account with no chats yet keeps one sentence.
- Every release sets `whats_new` in wizard.md and the same line as `MESSENGER_WHATS_NEW` in the recipe.
- A wide window reopened from its saved copy got its two panes back but never repainted the list until the window was
  resized; it now repaints as soon as the box answers.

## 0.2.0-unified.16.309

- The chat-list hold / right-click menu is now just four items: Mark as read/unread, Mute, Priority, Labels (issue
  962, James, 26 Dec 2026: the nine-item menu left little room for the preview card from issue 957/960). Merge
  with…, Add to Contacts, Agent keeps a draft ready, Draft a reply and Block & delete / Report spam & block moved
  out: all five stay reachable in the open chat's own ⋯ menu (Agent keeps a draft ready as the header's Drafts
  toggle, already there). A chat's agent has no Draft-only access: Draft a reply is simply absent now, never a
  greyed-out item pointing at Settings. Switch: none (James chose it; ships on).

## 0.2.0-unified.16.308

- The hold-menu peek card (issue 957) now fills its capped height with as many recent messages as fit and scrolls
  back through them with normal touch momentum (issue 960, James, 26 Dec 2026): it loads at least the last 30 when
  it opens and fetches more once the top is reached, without marking anything read. Scrolling never closes the
  card, opens the chat, selects text or moves the chat list behind it; a tap that didn't move still opens the chat
  at that message (or at the bottom), the same as a tap on the fallback line. Switch: none (James asked for it;
  ships on for everyone).

## 0.2.0-unified.16.307

- Holding (or right-clicking) a chat in the list shows a read-only peek card above the hold menu: avatar, name,
  network badge and the newest few messages, drawn by the chat's own bubble renderer, media as thumbnails that never
  autoplay (issue 957, James, 20 Dec 2026). It paints at once from a cached thread or the row's own last message, then
  fills in from the box if nothing current was cached. The newest message always stays in view: longer ones are cut
  from the top. Peeking marks nothing read and sends no read receipt: tap the card to
  open the chat, tap outside, Back or Esc to close it. Switch: none (ships on for everyone).

## 0.2.0-unified.16.306

- The + menu can attach files that are already on this Wizard (wizard-os issue 1856, off until Wizard's switch "Send
  chat files in fewer taps", `wizard/quick-file-share`, is on): From AI chats and From Wizard Files open Wizard's own
  picker (`WizardApp.share.pick`), and the file tapped there lands in this chat's message box like any other
  attachment, waiting for Send. Messenger never sees the lists, only the picked file. On an older Wizard, or with the
  switch off, the menu is unchanged.

## 0.2.0-unified.16.305

- Messages tabs: with a saved tab on screen (say Direct) and room for another, + opens the New tab choices instead of
  saying "“Direct” is already a tab" (issue 952, a fix, on for everyone). A pick there (Groups) saves a new tab beside
  Direct; the menu leaves out its "Save … as a tab" row for a view that is already a tab. An unsaved filter is still
  saved at once by +, and at the 3-tab limit + still explains the limit (`plusAction` in unified.js).

## 0.2.0-unified.16.304

- Formatting people send on Telegram (and Signal) shows in the bubble (issue 946, a fix, on for everyone): italic,
  bold, underline, strikethrough, inline code, code blocks, quotes, the sender's own links, and spoilers (painted over
  until tapped). These bridges put formatting only in the event's `formatted_body`; the box turns it into style ranges
  over the plain words (`format_spans` in unified.py, kept beside mentions in the message's data and made again on every
  edit), only when the HTML's words are exactly the plain body, and the bubble draws them from a fixed list of elements
  (`richText` in static/unified.js), never as HTML. The stored words stay plain, so the chat list, notifications,
  search, copy and quotes are unchanged; WhatsApp, whose body keeps `*x*` / `_x_`, still renders through its markers.
  Messages that arrived before this version show their formatting after an edit.

## 0.2.0-unified.16.303

- The "isn’t working right now, messages won’t be delivered" bar names only the network the reply goes out on
  (issue 945, a fix, on for everyone). In a chat that joins one person across networks (Telegram and Instagram), with
  Instagram down and replies going by Telegram, the bar becomes a quiet line, "Instagram isn’t working right now ·
  replies go by Telegram". Picking Instagram in "Replying on ▾" (or replying to an Instagram message) brings the
  warning back at once; picking Telegram again turns it back into the quiet line. Single-network chats and the
  Notifications alerts (issue 544) are unchanged.

## 0.2.0-unified.16.302

- A chat opened from the copy saved on the phone is read right away (issue 928 reopened, a fix, on for everyone): James
  opened a chat with a new message on his phone, saw it and went Back, and the chat stayed unread with its notification
  still there. A chat drawn from the saved copy only settled where reading starts once the box answered (seconds over
  the network), and nothing is read before that, so a glance and Back read nothing. A saved copy that holds the first
  unread now opens on it at once, as a fresh copy does: what is on screen is read straight away (the list row updates,
  the read reaches the box, which marks the chat's notifications read), and a long unread run opens on its divider
  instead of the bottom, so only the messages on screen are read. A copy too short to hold the first unread still
  waits for the box, and so does a copy behind its list row (a message came after it was saved). A reaction or
  mention the chat's answer from the box knows before the list row does still sends its read (issue 674).
  Journey: tests/seen_read_slow_box_browser.cjs.

## 0.2.0-unified.16.301

- Sticker suggestions show only when the draft is nothing but one word or one emoji (issue 940, a fix, on for
  everyone): a blank box where the owner types "love" or 😂 to find a sticker. Writing a sentence ("I love this",
  "ok 😂", ten words full of emoji keywords) never brings the row up after the first word; deleting back to one word
  brings it back. Spaces around the word still count, and sending a suggested sticker leaves an empty box.

## 0.2.0-unified.16.300

- Messages shows one header again when it reopens from this phone's saved copy (issue 937, a fix, on for everyone).
  The header's title "Messages" is not set here: Wizard names the window from its launcher names, the title-bar
  hand-off has no title field, and wizard.md `name:` must stay `Messenger` (the App Index refuses any other name for
  the id, issue 742). Boxes set up before 10 Dec had no `messenger: "Messages"` launcher name and showed the Store
  name; wizard-ux#3191 (merged 21 Dec, Refs issue 937) gives them the shipped default, so every box reads "Messages".
  The saved copy (issue 912) paints before the box answers, and only a list the box had answered handed Search and New
  message to Wizard's header, so Wizard's header showed with no buttons and Messenger's own top bar under it; the box's
  answer never re-ran the hand-off when the list was already painted. Now the saved copy hands them over too
  (`wantOwnHead`), `authenticated()` re-runs `syncBar()`, and leaving Wizard's frame (full screen) clears the
  `data-frame-head` mark so Messenger's own bar shows there instead of no header. Under the browser boundary Wizard's
  title bar refuses every hand-off until `WizardApp.ready()` has answered, and the saved copy paints before that:
  app.js now calls `MessengerUnified.hostReady()` on that answer, which sends the hand-off again. Unit:
  tests/test_saved_copy_header.cjs.

## 0.2.0-unified.16.299

- A photo send (and any send this phone doesn't keep in its outbox) no longer leaves the chat until it is sent (issue
  934, a fix, on for everyone). Opening a chat from the phone's saved copy (or a resync, or signing in again) replaces
  the whole chat with the box's fresh copy, and only the outbox's kept texts (issue 913) were put back, so a photo with
  its caption, or a text typed into a box with a draft, vanished when that copy landed and came back only once sent.
  Now every send on the page is tracked (`sendsLive`, by client id) until the box answers it, and `outboxAdopt` puts it
  back whenever a chat is replaced; a refused send leaves the chat as it is now, not the copy it started on. A failed
  photo or file send also gets Discard next to Retry (`sendDiscard`). Unit: tests/test_send_kept_in_chat.cjs; journey:
  tests/photo_caption_pending_browser.cjs (photo and text, fresh and from the saved copy, phone and desktop).

## 0.2.0-unified.16.298

- Picked photos and videos are in the message box at once, with upload progress (issue 931, a fix, on for everyone).
  Two picked phone videos showed nothing for seconds (each video's first frame was drawn, one after another, before
  any was staged) and no chip ever showed its upload. Now a video is staged like a photo (`pickedVideo`): by name with
  its size and a spinner, its first frame and length filled in afterwards (`prepareVideoSoon`, one at a time), and its
  draft upload starts at once. Draft uploads report progress (`draftRaw` over `xhrSend`) into Wizard's shared attach
  chip in place (`trayChip`, `paintTrayItem`: percent and bar, "Reconnecting" during the automatic retries, Retry and
  Remove after). A file over 25 MB says "Uploads when you send"; the network's size limit no longer holds up the box.
  A send made while its files still go up to the draft shows that progress on its bubble (`draftProgress`). Guards:
  `tests/test_tray_upload_progress.cjs`, `tests/test_draft_attachment_recovery.cjs`; journey
  `tests/video_pick_progress_browser.cjs` on `tests/agent_drafts_stage.py` (a real throttled line that can be cut).

## 0.2.0-unified.16.297

- Seen messages count as read the moment they are on screen, like Telegram (issue 928, a fix, on for everyone). A chat
  marked read only at the bottom, and since issue 912 it opens parked at the first unread, so open, glance, Back read
  nothing. Now the newest incoming message at least half on screen is the chat's read point, measured on the frame a
  paint lands in and on every scroll (`noteSeen`, `seenUpTo` in unified.js): the chat is read up to there at once on the
  device (the rest keeps its count) and `people/<id>/read {timestamp}` goes out within 0.4 s, at once on Back, leaving
  the chat or hiding the page. The box already reads each account up to the newest incoming message at or before it
  and sends the network that message's m.read, so nothing below the screen is read anywhere. A read that can't reach
  the box (offline, opened from the saved copy) is kept in localStorage `messenger-read-due-v1` and sent on reconnect.
  Reading a chat (here, Mark all read, the inbox feed, or on the network's own app) also marks the items Messenger
  posted to Notifications for it, up to the read point, read (`phone_notify` `chat_read`, MCP `notifications_mark`), so
  the Notifications count drops and the Wizard phone app takes the note off the shade (wizard-ux); a whole chat read
  also asks the phone app to clear that chat's note at once (`clearPhoneNotes`, `WizardOSNative.clearThread(<#chat= link>)`). Guards: `tests/test_seen_read.cjs`,
  `tests/test_phone_notify.py`; journey `tests/seen_read_browser.cjs` on `tests/unread_divider_stage.py`.

## 0.2.0-unified.16.296

- Photos sent together reach every chat network, not only Telegram (wizard-os issue 1769, a fix, on for everyone). An
  album went as one Matrix image carrying the other photos only in `org.wizard.gallery`, which only our patched
  Telegram bridge reads: an 8-photo album to WhatsApp arrived as its first photo while Messages showed all 8 as sent
  (the bridge's one SUCCESS marked every tile). Now every bridge but Telegram's (`GALLERY_NETWORKS`) gets one Matrix
  image per photo, in order, the way LINE already did (`send_photo_group`, deterministic `<client_id>.pNN`
  transactions, rows stored after every receipt), each marked `org.wizard.album {id, index, count}` (LINE keeps
  `org.wizard.line.album`), which Messages reads back on its own sent photos so they stay one album in order. Each
  photo has its own send answer: the album keeps its clock while any photo waits, and refused photos show
  "Not delivered · 2 of 8 photos · … · Retry", which sends only those photos again (`albumStatus` in unified.js).
  Guards: `tests/test_photo_groups_every_network.py`, `tests/test_album_send_status.cjs`; journey
  `tests/album_delivery_stage.py` + `tests/album_delivery_browser.cjs` (a stand-in for the stock WhatsApp bridge).

## 0.2.0-unified.16.295

- Translate shows its result on the first tap (issue 923, a fix, on for everyone). A box translation is kept on the
  page by message id and put on whichever copy of the message the chat holds (a change-feed update or the fresh
  fetch over a saved copy often replaces it while the request runs, and the answer used to land on the old copy:
  "Translating…", then the original with no error). Translate only flips to the translation when one exists for the
  message's current text, otherwise it asks again. The box's `messages/<id>/translate` bumps the message's `seq`
  when it stores a translation (other open views get it from the change feed) and answers `preparing: true` while
  its model downloads; the page then asks again by itself after 3, 6, 12 and 24 s before showing the error with
  Retry. Auto-translate chats keep their box answers the same way. Proof: tests/translate_replaced_browser.cjs
  (phone, 1440 and 900 px), tests/test_translate_adopt.cjs, tests/test_unified.py.

## 0.2.0-unified.16.294

- Stickers ready ahead (issue 917, on for everyone). The Telegram bridge's sticker list and each pack, and the LINE
  pack list, are kept on the box (`stickers-cache.json`) and answered at once, also right after a restart; a copy
  older than 1 minute (a pack: 6 hours) is asked again in the background. The bridge asks Telegram with the hash of
  its last recent, favourite and installed lists (pickers.patch, image tag `pickers2`), so an unchanged library is a
  "not modified" answer and its previews answer is reused (never after a failed ask or a missing preview). A warm-up loop 20 s after start and every 2 minutes
  refreshes the list, keeps every installed pack (up to 60, refetched when its count changes; owned LINE
  packs imported) and downloads every preview into `media-cache`, one at a time. Picks are rebuilt from that copy, so
  a preview or send after a restart never says "Pick it again". The page keeps the lists and packs on the device
  (`messenger-stickers-v1`, cleared with the rest of the device copy) and paints them at once in the Stickers tab and
  the suggestion strip, swapping in the box's answer when it changed; a page left open asks the box again once its
  last ask is a minute old, so a pack added on Telegram shows without a reload. Proof: `wizardpickers_test.go`, tests/test_sticker_cache.py,
  tests/sticker_cache_browser.cjs on `STICKER_SLOW=8 LINE_STICKERS=on python tests/pickers_stage.py`.

## 0.2.0-unified.16.293

- Chats open from a copy on this phone, with new messages already downloaded (issue 912, on for everyone, no switch:
  James asked for it). The device copy (`messenger-unified-cache-v2`) now keeps the 50 most recent chats with up to
  100 messages each (chats opened lately first, then the newest in the list; storage that refuses it keeps fewer per
  chat, at last only the list) and belongs to one owner (a different owner's copy is wiped). Whenever the list knows of
  a message newer than a chat's copy (list load, every change-feed update, after the phone was idle), that chat is
  downloaded in the background, one at a time, pausing while the owner loads something, so opening it shows the new
  messages at once with the new-messages line, never the old ones followed by a load.
- A cold open paints the saved copy at once, before the box answers. While the box can't be reached it stays on
  screen with one quiet line, "Offline · showing saved chats" above the bottom bar (no Opening/Reconnecting card); a locked,
  signed-out or setup answer still replaces it. A chat never saved says so; a photo never downloaded says "Not
  available offline".
- Offline shell: wizard-ux's WizOffline worker and client (`static/offline-sw.js`, `static/offline-kit.js`, vendored
  byte for byte from wizard-ux `a3c96805`), replica prefix `messenger-`. `GET /sw.js` (web.py `offline_worker`) lists
  Messenger's page files with a version made of their content keys, so a release installs a new shell and no generated
  file follows every edit; `?v=` keyed files still come from the browser's cache (the worker's `stamped` rule), and the
  Wizard's shared `/wizard-os-home/` files are network first with the last copy kept. `wizard.md` declares
  `home_screen.offline: true`, so the pinned home-screen icon opens with no connection too. Not registered in a
  sandboxed (opaque-origin) window or over another worker on the scope (the opt-in push worker). Once the worker
  controls the page, the shared files the page already loaded are asked for once more through it, so the very first
  open is enough to open offline. Back (the phone's, Escape) works on the saved copy before the box answers.
  On a box with push on, `sw.js` also imports the push handlers (one worker owns the app's scope) and the
  Enable notifications button accepts it. After a locked answer (`messenger.lockedSeen`) a cold open paints nothing
  until Messages is unlocked. A download ahead that reaches back into the saved copy merges into it (older messages
  and waiting sends kept); one with a gap replaces it. The vendored kit's digests are pinned in
  `tests/fixtures/offline-kit-source.json` (tests/test_web.py).
- Downloads ahead are messages only and ignore the photo prefetch mode and its Wi-Fi-only rule (text is small; the
  photos of those chats still follow the prefetch setting). A chat the box refuses (403/404) is skipped, not retried
  ahead of the rest; no connection or a restarting box stops and retries on the next list change. Screen readers hear
  the offline line, not "Reconnecting", over the saved chats, and an open chat leaves room under its last message for
  the line. Signed in again on the same page (the same or another owner): the offline shell starts again at once (no
  reload needed). Minutes without the box never take the saved chats away: past the 40 quick retries it keeps them on
  screen and retries every 15 s. On a box with push on, sign-out removes `sw.js` and with it this device's
  notifications (a signed-out phone gets none); Enable notifications turns them on again after signing in.
- Reopening catches the copy up first: it keeps its change-feed position (`seq`) and, once the box answers, asks
  `api/unified/updates?since=<saved seq>&hold=0` (again while an answer holds 400 rows) before the list reloads or the
  live feed starts. Each touched chat's list row arrives with its new messages in that one answer, so a newer preview
  never shows over the old messages; a saved chat it brings up to date is not downloaded again. A copy with no
  position (older versions) or a `reset` answer loads the full list as before; a failed catch-up hands over to the
  live feed from the same position.
- Lock, sign-out, a setup or other-device answer, or another owner: the device copy, every `messenger-` cache (the
  shell and the photo copies) and the worker are wiped (`MessengerOffline.clear`, WizOffline `clear()`).
- Tests: `tests/offline_copy.test.cjs` (which chats are kept and downloaded ahead, storage shrink),
  `tests/test_web.py` (sw.js), and the browser journey `tests/offline_stage.py` + `tests/offline_browser.cjs` (first
  open saves every recent chat, live and closed-time messages downloaded ahead and shown at once with the box slowed
  to 4 s, a reopen tapped as the newer preview shows on a 300 ms link, airplane-mode cold reload under 1 s with the offline line, Back, owner change, sign-out clear).

## 0.2.0-unified.16.292

- Send with no connection (issue 913) is approved and on for everyone: the switch `offline-sends` is gone (a stored
  on or off value is ignored and cleared on the next switches write). A text or voice note sent in a chat is kept on
  the phone (IndexedDB `messenger-outbox`, the voice note's audio included) before its first try, under its client
  id. With no connection, or the box out of reach, the bubble says "Saved · sends when you're back online" and waits
  with no time limit; it is tried again on reconnect, when Messages comes back to the front and every 30 s, in order
  per chat. A Messages closed meanwhile puts the kept sends back in their chats on the next open and sends them. The
  box keeps a receipt per client id and refuses the same id with a different message (409 `send_id_reused`). A send
  the network refuses stays in the chat with Retry and Discard (also after a reload). Proof: tests/test_unified.py
  (receipts), tests/offline_sends_browser.cjs on `python3 tests/offline_sends_stage.py`.

## 0.2.0-unified.16.291

- Send with no connection (issue 913, switch `offline-sends`, off by default, reason experimental: it changes how
  every message is sent). A text or voice note sent in a chat is kept on the phone (IndexedDB `messenger-outbox`, the
  voice note's audio included) before its first try, under its client id. With no connection, or the box out of
  reach, the bubble says "Saved · sends when you’re back online" (the shell's words) and waits with no time limit
  instead of turning into "Messages was restarting" after two minutes; it is tried again on reconnect, when Messages
  comes back to the front and every 30 s, in order per chat. A Messages closed meanwhile puts the kept sends back in
  their chats on the next open and sends them. The box keeps a receipt per client id (`send_receipt`: what it
  carried) and refuses the same id with a different message (409 `send_id_reused`); the id is the Matrix transaction
  id, so a send whose answer was lost goes once. A send the network refuses stays in the chat with Retry and Discard
  (also after a reload) instead of going back into the box; a kept voice note still archives its original first and
  is never offered again as an Unsent voice note. Lock clears the kept sends with the rest of the device copy.
  Photos, files, stickers and a stacked draft's Send keep the ordinary path. With the switch off nothing is kept and
  nothing changes. Proof: tests/test_unified.py (receipts), tests/offline_sends_browser.cjs on
  `OFFLINE_SENDS=on|off python tests/offline_sends_stage.py`.

## 0.2.0-unified.16.290

- Your own LINE sticker packs in the Stickers tab (issue 907, on for everyone with LINE, no switch: James asked for
  it). Messenger asks the LINE bridge's stock provisioning routes for the packs the owner owns
  (`GET /v3/image_pack/list`, kept 10 minutes; a missing answer is asked again after a minute) and, when a pack is
  opened, its stickers (`GET /v3/image_pack/import`, which puts LINE's files on the box's own homeserver; kept per pack
  in `unified/line-stickers.json`, so that happens once). The pack row gets TELEGRAM and LINE headings only once LINE
  packs exist. In a LINE chat a LINE sticker is an `m.sticker` with `fi.mau.bridged_sticker {network: line}`, which the
  LINE bridge sends as a native LINE sticker (STKPKGID/STKID); elsewhere it goes the issue 855 way (sticker or picture
  as the chat takes it, the file in Wizard chats). No LINE login or no answer from LINE: no LINE section, the tab is as
  before. Proof: tests/test_line_stickers.py, tests/line_stickers_browser.cjs on
  `LINE_STICKERS=on|none python tests/pickers_stage.py`.

## 0.2.0-unified.16.289

- Sticker suggestions while typing (issue 906), like Telegram and LINE: when the last thing in a chat's draft is one
  emoji, or a word whose emoji (from Wizard's shared emoji keywords) the owner has stickers for, a row of his matching
  stickers shows above the box: Recent first, then Favourites, then every installed pack. A tap sends that sticker the
  way the Stickers tab does for the chat's network and takes the emoji or word out of the draft. Back, a tap outside,
  sending or the token going away hides it; no Telegram account means no row and no error. Matching runs on the
  device: the typed emoji or word is never sent anywhere. On for everyone (no switch).

## 0.2.0-unified.16.288

- A Wizard-chat voice note the media server deleted (issue 886, after 30 days) says "🎤 No longer available (over 30
  days old)" in its bubble instead of a red error line on Play. Once the box has heard the server say it is gone
  (`<key>.gone` in media-cache, `PeopleStore.marmot_expired`), the timeline marks that media `expired` and the chat
  draws photos, voice notes and files as that line at once, with no play button or broken picture. Proof:
  tests/test_wizard_chat_media.py, tests/test_expired_media.cjs, tests/expired_media_browser.cjs (phone and desktop).

## 0.2.0-unified.16.287

- Wizard-to-Wizard chats show which kind of AI reads each side (issue 895, no switch: transparency). A line under the
  chat header says "Their agent: No agent" / "Private · Tinfoil" / "Cloud agent · ChatGPT, until 4:09 PM" and "Your
  agent: ..." (what the other side sees); a tap opens the contact sheet, which repeats it with "Reported by their
  Wizard" and one sentence on what it means. When the other side's class changes the thread gets one line ("Bob's agent
  now reads this chat via ChatGPT" / "... stopped reading this chat" / "... is now private (Tinfoil)"). Each box sends
  its own class into each Wizard chat as an ordinary encrypted chat message (the issue-885 carrier: a plain first line
  `Wizard agent: <words>` plus a hidden field), when a chat is first seen, when the class changes and once a day
  (engine guard tick, every 15 s); nothing goes into a public profile or a relay-visible tag. Messenger hides these
  messages and keeps the newest per chat and member (`agent-disclosure.json`); an ended grant reads as no agent. How a
  box works out its class: docs/agent-disclosure.md (`agent_disclosure.py`). The gateway may declare each agent's
  provider in `X-Wizard-Agent-Provider` on /mcp (trusted only with its grant key); without it a reading agent shows as
  plain "Cloud agent". Proof: tests/test_agent_disclosure.py, tests/test_agent_read.cjs, tests/agent_read_stage.py +
  tests/agent_read_browser.cjs (phone, wide and narrow desktop).

## 0.2.0-unified.16.286

- Wizard-chat media goes to the AI Wizards media server (issue 886, feature, no switch: privacy default). Photos,
  voice notes and files in Wizard-to-Wizard chats are uploaded (already encrypted) to `https://blossom.aiwizards.com`
  (`MESSENGER_MEDIA_SERVERS` for test rigs), which deletes blobs after 30 days, instead of MDK's three public
  defaults: every `Media.Upload` names the server, and a chat this Wizard starts names it in its group record
  (`Media.SetEndpoints`) so the other member's app uploads there too. Settings › Wizard chats › Media server shows
  the server, tests the owner's own Blossom server (an encrypted-style upload from a throwaway key, read back,
  deleted), uses it only once it passed, resets to AI Wizards, and "Use for existing chats" names it in every chat
  this account may change. A blob the server deleted shows "No longer available (over 30 days old)" (HTTP 410,
  remembered in the media cache). `media_servers.py`, docs/wizard-chat-media.md. Guards: `tests/test_media_servers.py`.
  wn reports a failed command as its JSON error with exit code 1; `engine._rpc` now hands that to the caller's
  failure handler (before, every one of them was skipped: an expired blob said "Marmot could not complete this
  operation" and a failed upload left its send pending). Server side: humanitylabs-org/zapstore-pilot (encrypted
  chat media class, R2, 30 days). Two-account run: `MEDIA=... EXPIRE=<lifetime> python3 tools/media_canary.py`.

## 0.2.0-unified.16.285

- Safety numbers for Wizard chats (issue 887, no switch: a new sheet, nothing changes for owners who never open it).
  Contact info › **Verify safety number** shows a 60-digit number (12 groups of 5) and a QR code that both people
  see the same, derived from both Nostr public keys and both current MLS leaf signature keys
  (`docs/safety-numbers.md`). Scan their code (the device camera takes a photo of it; BarcodeDetector or the bundled jsQR 1.4.0, Apache-2.0, reads it), pick
  a photo of it, type or paste their number, or mark it verified after comparing by eye. A verified chat shows a
  check next to the name in the header and the list; when a verified member's keys change the check goes and the
  chat says "<name>'s safety number changed. Verify again". Engine patch 0005 makes `wn groups members` answer each
  member's leaf `signature_key` (read-only). Owner only: `GET/POST /api/unified/people/<id>/safety`. Tests:
  `tests/test_safety_numbers.py`, `tests/safety_numbers_stage.py` + `safety_numbers_browser.cjs`, real engine:
  `tools/safety_canary.py`.

## 0.2.0-unified.16.284

- Wizard-to-Wizard chats: your name stays inside the encrypted chat (issue 885, switch `private-profiles`, off by
  default). On: Messenger no longer publishes the name in the Messenger address's Nostr profile (kind 0); the name is
  kept on the box (`chat-profiles.json`), and the first time the switch is on the published profile is emptied once
  (name, display_name, about, picture). The name goes into each Wizard chat as an ordinary encrypted chat message
  (kind 9 inside 445; wnd sends text only, so the profile rides as a hidden field in invisible tag characters after a
  plain first line `Wizard profile: <name>`, `chat_profile.py`), when a chat is created or joined and after a rename
  (engine guard tick, every 15 s). An invitation carries the inviter's profile in the group description, inside the
  encrypted welcome, so the invitation names the inviter. Until a name arrives the short address shows (first 8 and
  last 4 characters). Messenger hides profile messages and keeps each member's newest name per chat; reading works
  with the switch off too, so a peer with it on is named for you. Each Wizard chat shows one line: "Names and pictures
  now stay inside this chat". Switching it off publishes the name again. Messenger has no profile picture of its own,
  so only the name travels and nothing goes to blossom.primal.net. Other Marmot clients (White Noise) see no name for
  a Wizard user with the switch on, and see the profile messages as `Wizard profile: <name>` lines; accepted.
  Guards: `tests/test_chat_profile.py`; two-account run: `tools/profile_canary.py`.

## 0.2.0-unified.16.283

- Share-and-send preview answers per channel (issue 889, bug fix, no switch). `POST /api/agent-send` with
  `preview: true` now sends nothing and answers `{state: preview, text, network, network_label, channel_id}`: the exact
  words for the channel the send will use (`channel_id`, else the chat's "Replying on"). A Wizard chat previews the
  plain words (the agent label rides in the signed field), a bridged chat `From <agent>`, a blank line, the words.
  Before, the preview was refused for its missing request id, so the shell guessed a From line for any merged contact
  that is not only on Wizard and sent it as the owner's plain text. A send without a request id is still refused
  (`invalid`). Guards: `tests/test_agent_label.py` (`MergedShareSend`).

## 0.2.0-unified.16.282

- Wizard-to-Wizard chats use relays from two operators, and the list is a setting (issue 884, no switch). Defaults:
  `wss://relay.eu.whitenoise.chat` (Internet Privacy Foundation) and `wss://nostr.21crypto.ch` (an independent
  operator in Switzerland); the second IPF relay (US) is no longer a default. Messenger › Settings › Wizard chats › Relays
  adds, removes (never the last) and resets them, at most 4, each with a live reachable / unreachable (NIP-11). A
  change restarts `wnd` with the new list and moves the account's kind 10002 / 10050 lists and key package onto it;
  an address made before is moved onto the list once. `wnd --relay` is the first relay that answers, so a name or
  relay-list change works with the first relay down. Existing chats travel over the union of their own relays and
  the account's list (engine patch 0004), so a chat made on the two IPF relays keeps working without them.
  Evidence and the relays that did not work: `docs/relays.md`.
  Guards: `tests/test_relays.py`, `tests/test_relays_view.py`, `tests/relays_settings_browser.cjs`, the
  two-account canary `tools/relay_canary.py` (EU relay blocked).

## 0.2.0-unified.16.281

- Wizard-to-Wizard messages expire from relays after 30 days (issue 883, on for everyone, no switch). Engine patch
  `engine/patches/0003-relay-expiry.patch` (MDK transport peeler only, recorded in `engine/provenance.json` and the
  image label `mdk-patches`): every application message (kind 445) carries NIP-40 `expiration` = `created_at` +
  2592000 (or the group's shorter retention), every invitation gift wrap (kind 1059) carries one anchored to its
  randomized `created_at`; commits/proposals and key packages carry none. Transport only: local history is never
  pruned and chats are still created with `retention: None`. `relay_gap.py` keeps `/data/relay-expiry.json`: a box
  that ran with its chats unlocked more than 30 days ago records the gap, and each chat that had messages before it
  shows one plain line ("Messages from the time this Wizard was off for more than 30 days could not be fetched") in
  the Wizard chat view and the inbox thread. A chat it can no longer read stays listed with "You were away too long.
  Ask <name> to add you again" and an Ask button (only within 30 days of coming back). An incoming invitation first
  listed more than 30 days ago shows as expired (Accept refused); one I sent with no answer for 30 days says it may
  have expired (joining sends nothing, so that is all this side can know), with Invite again. Both buttons start a
  fresh chat with that person (`POST /api/dms/<group>/invite-again`): an unreadable chat leaves the list, an
  unanswered one stays.
  Guards: `tests/test_relay_expiry.py`, `tests/relay_expiry_browser.cjs` (with `tests/relay_expiry_stage.py`).

## 0.2.0-unified.16.280

- Edit and Delete for everyone in Wizard-to-Wizard chats (issue 879, bug fix, no switch). My own text messages in a
  Wizard chat offer Edit, and my own messages Delete for everyone, as bridged chats do (not while still sending, never
  on someone else's message, no Edit on photos or files). Both go through the engine (Messages.Edit /
  Messages.Delete; a photo message is deleted whole) and the row changes as the mirror will list it. The Wizard chat
  mirror now also takes later edits (new words + "edited") and deletes into messages it already stored, so the other
  side sees them. Guards: `tests/test_wizard_edit.py`, `tests/wizard_edit_browser.cjs` (with
  `tests/wizard_edit_stage.py`).

## 0.2.0-unified.16.279

- Agent messages labelled as the agent's (issue 877, on for everyone, no switch). A message the owner approves for his
  agent goes out as the agent's: in a Wizard chat the owner-signed message carries an agent field (agent_label.py;
  invisible Unicode tag characters after a first line "Archimedes (James's agent):" that older clients show), checked
  against the signing account and shown as "Archimedes · James's agent" above the words on both sides (inbox thread
  and the private Wizard chat view); a forged field shows the message as written, no label. Bridged chats get
  "From Archimedes", a blank line, then the words. New owner-only `POST /api/agent-send` (owner proof or session, own
  Origin, `X-Wizard-Send: 1`, never a bearer) is the shell share sheet's background send, once per request id.
  `messenger_create_draft` / `messenger_update_draft` take `as_agent: true`: the draft waits as "Archimedes wants to
  send:" with Send, Edit, Discard. A chat whose newest message came from someone's agent is never listed as needing a
  draft. New table `agent_message` (CREATE TABLE IF NOT EXISTS). Guards: `tests/test_agent_label.py`,
  `tests/test_stacked_drafts.cjs`, `tests/agent_label_browser.cjs` (with `tests/agent_label_stage.py`).

## 0.2.0-unified.16.278

- Your own tabs next to Unread (issue 807) is approved and on for everyone: the switch `filter-tabs` is gone (a
  stored on or off value for it is now ignored), no Try new features entry, the + at the end of the All · Unread bar
  saves the filter you have on as your own tab, up to three, stays as the only behaviour.

## 0.2.0-unified.16.277

- GIFs and stickers in every chat (issue 855) is approved and on for everyone: the switch `gifs-everywhere` is gone
  (a stored on or off value for it is now ignored), no Try new features entry, the smiley picker shows Emoji, GIFs
  and Stickers in every chat from 0.2.0-unified.16.270 as the only behaviour.

## 0.2.0-unified.16.276

- Copy image on photo messages (issue 812) is approved and on for everyone: the switch `copy-image` is gone (and a
  stored 'off' value for it is now ignored), no Try new features entry, the behaviour from 0.2.0-unified.16.256 stays
  as the only behaviour.

## 0.2.0-unified.16.275

- File previews (issue 769) is approved and on for everyone: the switch `file-previews` is gone (a stored on or off
  value for it is now ignored), no Try new features entry, the first-page/image preview from 0.2.0-unified.16.241
  stays as the only behaviour.

## 0.2.0-unified.16.274

- Change your passphrase (switch `change-passphrase`, off by default; wizard-os issue 1680): Settings › Passphrase lock
  gets Change passphrase (current one, new one twice). The vault key, address and chats stay; the box keeps the key
  wrapped with the new passphrase only, so the old one stops working. Also offered on a Messenger whose owner chose
  the passphrase at setup. Images built from 255986c.

## 0.2.0-unified.16.273

- Catch me up works when Messenger was never linked to the Tinfoil app (issue 863): tapping it makes the link then
  (Tinfoil only, through the Tinfoil app), and when it can't (Tinfoil not connected, link removed on the Tinfoil page,
  a window that can't reach Tinfoil) the sheet says why with one button, Connect or Open Tinfoil. Every Catch me up
  message, including "There is nothing to summarize here yet.", now shows inside the sheet instead of behind it. A
  saved model name follows Tinfoil's dated name (deepseek-v4-1-flash -> deepseek-v4-1-flash-1214). Images built from 0ef15fc.

## 0.2.0-unified.16.272

- Transcribe tidies voice notes into paragraphs again, for everyone (issue 861): the `tidy-transcripts` switch is
  removed (a stored value is ignored). The tidy-up goes only through the attested Wizard Tinfoil app (DECISIONS #118:
  not a cloud service); without the link, or on any failure or changed word, the raw text is saved. Images built
  from ae2b6b4.

## 0.2.0-unified.16.271

- Merged chats reply where you last talked (issue 858): when one person is merged across networks and the newest
  message, either way, is under 3 days old, the chat opens "Replying on" that message's network, so a fresh WhatsApp
  message gets its answer on WhatsApp. A network you pick yourself holds until a newer message comes in elsewhere.
  After 3 quiet days it falls back to your saved pick, else the most secure network you share (issue 845). Edit
  contact's automatic Reply on reads "Where you last talked, else most secure". Images built from 721eede.

## 0.2.0-unified.16.270

- GIFs and stickers in every chat (switch `gifs-everywhere`, off until you turn it on; issue 855): the smiley picker
  shows Emoji, GIFs and Stickers in WhatsApp, Signal, Instagram, Facebook, X, LINE, LinkedIn, Slack, Google Messages
  and Wizard chats too, from your own Telegram GIFs and sticker packs. Each is sent as the file itself in the form that
  chat's network takes (a looping GIF, a sticker, or a picture); without Telegram the tabs say how to get them. A GIF
  you just sent now plays at once instead of staying blank (all chats). Images built from 8dc9cb2.

## 0.2.0-unified.16.269

- Wizard-to-Wizard chats take emoji reactions (issue 846): the message menu (phone hold or tap, right-click on a
  computer) offers the same reaction row and full emoji panel as other chats; picking another emoji changes yours,
  picking it again (or tapping your chip on a computer) takes it back, and the other person's reactions show with their
  name. Same on the Wizard chat screen. Images built from ccc2715 (includes #847 voice notes and #845).

## 0.2.0-unified.16.268

- Voice notes in Wizard-to-Wizard chats (issue 847): the mic shows in Wizard chats, a recorded note goes through the
  same encrypted media path as photos (as `voice-message.ogg`, or `.m4a` from Safari), and the other Wizard shows it as
  the compact voice-note player (play, waveform, length), not a file card. A received note is fetched at once and
  learns its length from the file. Images built from 7fcb95f (includes #848, merged chats reply on the most secure
  network you share).

## 0.2.0-unified.16.267

- Look up points at its words (issue 837) is approved and on for everyone: the switch `lookup-pointer` is gone (and a
  stored 'off' value for it is now ignored), no Try new features entry, the pointer and soft shadow from
  0.2.0-unified.16.265 stay as the only behaviour.

## 0.2.0-unified.16.266

- Wizard-to-Wizard chats name the other person (issue 839): the sender line, the small face beside their messages, reply
  quotes and the chat list show their Wizard profile name (else your saved contact name, else a short `Wizard 1a2b…9f0e`),
  never their full 64-character public key. Also fixes messages already received. Images built from 656c3a3 (includes
  #842, Telegram without WizardOS keys guides the owner).

## 0.2.0-unified.16.265

- Look up points at its words (issue 837, switch `lookup-pointer`, off until you turn it on): the Look up card gets a
  small pointer aimed at the selected word or phrase (the line nearest the card when the selection wraps), opens below
  or above on the side with room without covering the words, and casts one soft shadow, deeper below, in place of the
  old hard-edged one. Off: the card is exactly as before. Images built from 2f5812c (includes .264).

## 0.2.0-unified.16.264

- Accounts (Miguel's fresh Mac, 16 Dec 2026; wizard-messenger PR 832): every network offered works on a fresh box, none
  shows a red error. Telegram's Connect applies WizardOS's own Telegram app keys (baked into the image from the
  WIZARD_TELEGRAM_API_ID/HASH repo secrets) and goes straight to its QR code; a build without them lists Telegram as
  Soon (this build: no secrets yet, so Soon). A box where the owner set his own keys keeps them. The my.telegram.org
  "Set up Telegram" form is gone. Networks are listed by popularity: WhatsApp, Facebook Messenger, Instagram, Telegram,
  LINE, Signal, X, LinkedIn, Slack, Google Messages, ChatGPT Dots, then Soon. Images built from 9d2584c (includes .263).

## 0.2.0-unified.16.263

- Suggested merges (issue 829): opens as the Settings sheet (pinned title with Back and X, one body that scrolls on its
  own, swipe down to close), so on a phone every suggestion's Merge and Not the same can be reached and no All · Unread
  pill sits over it (Refs humanitylabs-org/wizard-messenger#829; wizard-messenger PR 831). Images built from f809249.

## 0.2.0-unified.16.262

- Messages list (issue 828): holding the Unread tab (touch, right-click, Menu key / Shift+F10) opens Mark all read as
  one compact row right above that tab, in the Filter menu's look with its stem on the tab's centre, on Wizard's bar
  (the held pill's place comes with the hold, wizard-ux PR 3026) and on Messenger's own bar. Images built from 00dbc20.

## 0.2.0-unified.16.261

- Accounts: on a fresh box, Telegram's Connect opens its own Set up Telegram step (API ID and API hash) instead of a
  red "This network uses installation settings" (Miguel's fresh Mac, 16 Dec 2026; wizard-messenger PR 825). Images
  built from a60cabd.

## 0.2.0-unified.16.260

- Labels (issue 823): a chat's Labels sheet and Manage labels open as the Settings sheet (pinned title and X, one
  body that scrolls on its own, swipe down to close; Back from Manage labels returns to the chat's Labels). While any
  sheet is open Messenger hands Wizard no tabs, so Wizard's floating All · Unread pill no longer covers a sheet's last
  rows (Refs humanitylabs-org/wizard-messenger#823; wizard-messenger PR 824). Images built from ccfbbff.

## 0.2.0-unified.16.259

- Hold Unread for Mark all read (issue 818) is approved and on for everyone: the switch `unread-hold` is gone (and a
  stored 'off' value for it is now ignored), no Try new features entry, the behaviour from 0.2.0-unified.16.258 stays
  (Refs humanitylabs-org/wizard-messenger#818; wizard-messenger PR 821). Images built from c758067.

## 0.2.0-unified.16.258

- Hold Unread for Mark all read (switch `unread-hold`, off until you turn it on): a long-press, right-click, or the
  Menu key / Shift+F10 on the Unread tab opens a small menu with Mark all read (every unread chat, whatever filter is
  on); a tap still only shows Unread. Works on Messenger's own bar and on the bar Wizard draws on the phone (wizard-ux
  PR 3002); Mark all read then leaves Settings and more, except under an older Wizard (Refs
  humanitylabs-org/wizard-messenger#818; wizard-messenger PR 819). Images built from 7a31e75.

## 0.2.0-unified.16.257

- The Filter ▴ menu (the desktop, and anywhere Messenger's own menu opens) shows Networks as the phone's Messages-tile
  menu does: one wrapped row of the networks' own coloured marks that toggle, several on at once, ringed when on, the
  others dimmed; Labels, Priority, Type and Settings and more are unchanged (Refs humanitylabs-org/wizard-messenger#815;
  wizard-messenger PR 816). Images built from 2d52cbf.

## 0.2.0-unified.16.256

- Copy image on photo messages (switch `copy-image`, off until you turn it on): hold or right-click a photo and the
  menu offers Copy image right before Save; the picture goes to the clipboard as a PNG (an album copies the photo
  held). Videos, text Copy and the rest of the menu are unchanged (Refs humanitylabs-org/wizard-messenger#812;
  wizard-messenger PR 813). Images built from 17b17af.

## 0.2.0-unified.16.255

- Messages tells Wizard's bar tile which filter is on: with Wizard's switch `wizard/tile-menu-hint` on, the Messages
  tile reads "Messages ▾", and "Messages · Unread ▾" (or a label, priority, type or network) once a filter is picked.
  Older shells ignore the label (Refs humanitylabs-org/wizard-ux#2923; wizard-messenger PR 809). Images built from 797593a.

## 0.2.0-unified.16.254

- Your own tabs next to Unread (on for everyone): a + at the end of the All · Unread bar
  saves the filter you have on (for example WhatsApp and Unread, a label, Medium or Groups) as your own tab there, up
  to three. One tap shows it again and it lights up whenever that filter is on; its count follows Unread's rules. Hold
  it (or right-click) to rename, move or remove it. The tabs are kept on your Wizard, so every device shows them
  (Refs humanitylabs-org/wizard-messenger#807; wizard-messenger PR 808). Images built from 0cfe21a.

## 0.2.0-unified.16.253

Store recipe: pins the image built from main `8da3bb2`.
- On a phone, one tap outside the people who reacted (the Reactions sheet or the small names box) only closes them:
  the names no longer come back over the message and that tap opens no menu; Back closes them too (#805, Refs #804).

## 0.2.0-unified.16.252

Store recipe: pins the image built from main `67717ec`.
- An e-mail address in a message no longer gets a website card for its domain, and an edit that only adds the
  network's link card no longer marks the message "edited" (#802, Refs #801).

## 0.2.0-unified.16.251

Store recipe: pins the image built from main `b6a13d5`.
- Tidy voice-note transcripts names its real destination: Tinfoil through the Wizard Tinfoil app, which verifies
  Tinfoil's secure enclave first (#798, Refs humanitylabs-org/wizard-os#1623). Messenger names no Tinfoil host itself.

## 0.2.0-unified.16.250

Store recipe: pins the image built from main `d641b0f`.
- Voice-note transcripts go to Tinfoil only with the owner's own switch on (#795, Refs #792, DECISIONS #118): new
  cloud switch **Tidy voice-note transcripts** (`tidy-transcripts`, off by default, the owner's flip recorded). Off,
  Transcribe saves the raw text and sends nothing.
- Catch me up reaches Tinfoil only through the attested Tinfoil app (#790).

## 0.2.0-unified.16.249

- wizard.md declares Messenger's direct calls to Tinfoil (`cloud_hosts`, wizard-os spec/WIZARD_MD.md rule 18,
  DECISIONS #118): Catch me up and voice-note transcript formatting run only on the owner's tap
  (humanitylabs-org/wizard-os#1617). Image unchanged.

## 0.2.0-unified.16.248

- Network icons in Wizard's Messages tile menu are on for everyone (wizard-ux issue 2874; switch `tile-network-icons`
  retired): each network's own mark in its brand colour with no white disc behind it (a network with no glyph keeps
  its text mark on a small brand disc), and each mark's colour goes to Wizard as a contrast hint, so a mark that would
  vanish on the skin (X or Slack on a dark skin) is drawn in the skin's text colour. Networks are a set beside the
  other filter everywhere, also in Filter ▴ where it stays (desktop shell, outside Wizard, an older Wizard).

## 0.2.0-unified.16.247

- Wizard apps that `uses: [messenger]` read the owner's own X and Instagram usernames (`GET /consumer/v1/own-accounts`,
  App Manager grant only, no messages), so Wizard Social's Connect screen says "Found you as @handle"
  (humanitylabs-org/wizard-social issue 11).

## 0.2.0-unified.16.246

- Network icons in Wizard's Messages tile menu (switch `tile-network-icons`, off by default; wizard-ux issue 2860):
  Networks is one row of the networks' own icons that toggle (several on at once), combined with Unread, a label, a
  priority or a type; All clears everything; a reload keeps the choice. "Settings and more" is in the tile menu, and
  Messenger's own Filter tab is gone where Wizard's tile carries the menu (it stays on the desktop shell).

## 0.2.0-unified.16.245

- Several own reactions where the chat allows them (issue 781): the box reads the bridge's per-person limit
  (`reaction_count` in the room features; Telegram Premium 3, free 1). Under the limit a new emoji is added; picking an
  own one again removes only that one; at the limit only the oldest own reaction is replaced. A room with no limit
  keeps one per person on WhatsApp, Signal, Instagram, Facebook, Telegram, LINE, Google Messages, X and LinkedIn, and
  any number elsewhere (Slack). The menu's quick row lights every own reaction.

## 0.2.0-unified.16.244

- Wizard's Messages tile can open Messenger's filters (Wizard's switch `wizard/messages-filters`, off until it is
  turned on): Messenger hands Wizard All, Unread and its Filter list (labels, networks, priority, type, with the same
  unread counts and the chosen one marked) and applies a pick as its own Filter menu does (from an open chat it shows
  the list first). With the switch off, or an older Wizard, nothing changes. Refs humanitylabs-org/wizard-ux#2854;
  wizard-messenger PR 779. Images built from f002684.

## 0.2.0-unified.16.243

- Signing in again to the same LINE, WhatsApp or Telegram account makes its existing chats and groups sendable
  straight away: before a chat is refused as "signed out" the box asks the network again, a finished sign-in in
  Messages asks again for the next minute, and an open chat gets its message box back by itself (before, chats kept
  saying the account was signed out for up to 5 minutes, and longer in a chat already loaded). Refs
  humanitylabs-org/wizard-messenger#773; wizard-messenger PR 775. Images built from 925910e.

## 0.2.0-unified.16.242

- Sign in from a signed-out chat (switch `signin-link`, off until you turn it on): when a chat's account is signed
  out, "Sign in to LINE again" (or WhatsApp, Telegram...) in the line in place of the message box is a link that
  opens that network's sign-in card (Refs humanitylabs-org/wizard-messenger#774; wizard-messenger PR 776).
  Images built from 14786c6.

## 0.2.0-unified.16.241

- File previews (switch `file-previews`, off until you turn it on): a file in a chat shows a small picture of what it
  is above its name: the first page of a PDF (drawn once on your Wizard and kept with the photo thumbnails) or the
  picture itself for an image sent as a file. Other files keep the paperclip; tapping opens the file as before. The
  image now carries poppler-utils for this (Refs humanitylabs-org/wizard-messenger#769; wizard-messenger PR 771).
  Images built from 29d1034.

## 0.2.0-unified.16.240

- WhatsApp chats show the name you saved for the contact in your phone, then the contact's own WhatsApp name, then
  the number. The WhatsApp bridge names contacts with your saved address-book name first (also for chats under a
  privacy id), Messages asks the bridge once after the update to rename the contacts it already knows, and a person
  merged with another network's chat takes the saved name too. Names you set yourself are never changed. Agent tools
  list the same names (Refs humanitylabs-org/wizard-messenger#763; wizard-messenger PR 765). Images built from 1ed3e90.

## 0.2.0-unified.16.239

- A chat from an old WhatsApp login that is signed out no longer sends into that dead chat. When the same contact has a
  chat on the connected login, the two are filed as one chat and every send, forward and Retry goes through the live
  one; when there is none, the message box says "This WhatsApp account is signed out. Sign in to WhatsApp again to send
  here." A send the bridge refuses shows its reason ("This WhatsApp account is signed out", or "WhatsApp did not accept
  it: <reason>") instead of only "did not accept it". Works the same for every bridge with one chat per login
  (Refs humanitylabs-org/wizard-messenger#762; wizard-messenger PR 764). Images built from 432a3f3.

## 0.2.0-unified.16.238

- A Telegram channel you can't post in (one you only follow) shows "Only channel admins can post here" in place of the
  message box, and Messages asks the Telegram bridge to re-read that channel. A send the network refuses comes back
  with a toast that says why, also when you have moved to another chat; an agent's draft is closed as sent only once
  its send went through, so a refused one stays a draft and is never counted as sent_as_drafted. The Telegram bridge
  (`ownpower.patch`) gives you post rights in a channel you created or post in as an admin, also in channel rooms made
  before (Refs humanitylabs-org/wizard-messenger#757; wizard-messenger PR 758). Images built from 1d8ba6b.

## 0.2.0-unified.16.237

- Same app as 0.2.0-unified.16.236, which the App Index refused: its rule "the app id is the app's name in kebab-case"
  rejects `name: Messages` with id `messenger`, and the id must stay. wizard.md keeps `name: Messenger` (the index's
  identity); runtipi/config.json `name`, the app's own screens, notifications and the shell say Messages
  (Refs humanitylabs-org/wizard-messenger#742). Image built from 99f7222.

## 0.2.0-unified.16.236

- The app calls itself Messages (Refs humanitylabs-org/wizard-messenger#742; wizard-messenger PR 746): the browser
  tab, headings, lock screen ("Unlock Messages"), status and error lines, Settings lines, notifications, the passkey
  prompt and the App Store name say Messages. The app id `messenger`, tool names, headers and the
  `Messenger/Attachments` folder are unchanged. Image built from 99f7222.

## 0.2.0-unified.16.235

- Passphrase lock is always on (Refs humanitylabs-org/wizard-messenger#669; feature approved, switch `passphrase-lock`
  removed; wizard-messenger PR 739): on a Wizard that keeps Messenger's key, Settings always offers Passphrase lock,
  with no Try new features step first. A stored value for the old switch is now ignored and cleared. Image built
  from main 65ed103 (PR #739): `sha-65ed103db2c4f75b5e320efc5dfae7159519f49d`.

## 0.2.0-unified.16.234

- Warn when a network stops working is on for everyone (Refs humanitylabs-org/wizard-messenger#544; feature
  approved, switch `network-warnings` removed; wizard-messenger PR 737): when a network refuses your connected
  account (for example Instagram after it locks the account), that network's open chats show a bar, "Instagram isn’t
  working right now, messages won’t be delivered", and Messenger posts one Notifications alert when it starts
  ("Instagram is refusing your account. Open Instagram to unlock it, then reconnect in Messenger.") and one when it
  works again; a stored value for the old switch is now ignored and cleared.

## 0.2.0-unified.16.233

- Draft a reply is on for everyone (issue 566, switch `draft-a-reply` removed: a stored value is ignored and cleared on the next switches write; PR #740). A chat's ⋯ menu and its list hold / right-click menu offer Draft a reply with no switch to turn on: the agent is asked for ONE reply draft in that chat now, without the keep-a-draft-ready watch. The box keeps the request (kv `draft_requests`, 30 min), lists the chat first in `messenger_chats_needing_draft` with `one_off: true`, wakes the agent through the box's own wake, and clears it when an agent saves a draft there, the owner sends there or cancels. While it waits the composer shows "Agent is drafting… Cancel"; without an agent at Draft-only the item is greyed with the reason. Image built from main e811753 (PR #740): `sha-e811753cd3ae6049f1bb60c31316be9b35c17c8b`.

## 0.2.0-unified.16.232

- Mark all read is always on (Refs humanitylabs-org/wizard-messenger#585; feature approved, switch `mark-all-read`
  removed; wizard-messenger PR 738): the chat list's ⋯ menu always offers Mark all read whenever something is
  unread; a stored value for the old switch is now ignored and cleared.

## 0.2.0-unified.16.231

- Report spam & block is on for everyone (Refs humanitylabs-org/wizard-messenger#511; feature approved, switch
  `spam-block` removed; wizard-messenger PR 736): the one-to-one chat menu (phone long-press, thread ⋯, desktop
  right-click) always offers Report spam & block on Telegram and Signal and Block & delete on WhatsApp, Instagram
  and Facebook; a stored value for the old switch is now ignored and cleared.

## 0.2.0-unified.16.230

- Instagram story videos (Refs humanitylabs-org/wizard-messenger#731; bug fix, no switch; wizard-messenger PR 732): a
  story shared or replied to on Instagram showed a still photo, because the Instagram bridge's story fetch (GET
  feed/reels_media) now gets HTTP 500 from Instagram. The Instagram bridge moves to mautrix-meta ig-v0.2611.0 (POST
  feed/reels_media), so new video stories arrive as a playable video under the story tag; photo stories stay photos,
  older story messages stay as they were. The chat list keeps a long story caption whole ("📖 Shared a story").

## 0.2.0-unified.16.229

- Photos in shared LINE posts (Refs humanitylabs-org/wizard-messenger#728; bug fix, no switch; wizard-messenger PR 729):
  a LINE post a contact shares into a chat (a home/VOOM post, a note; not an album update) used to arrive as the text
  "You received a LINE post notification." only. The LINE bridge (wizard-line-bridge sha-b336087) now fetches the
  post's photos and sends them as one album with the post text as caption ("Open LINE to see the rest of this post."
  when a photo or video could not be fetched); with no photo the text notice stays as before.

## 0.2.0-unified.16.228

- Delivered ticks (Refs humanitylabs-org/wizard-messenger#721; feature, app switch `delivered-ticks`, off; wizard-messenger
  PR 726): a sent message shows a faded ✓✓ once it reached the other person's phone and the bright ✓✓ once they read
  it. The box keeps a per-account `peer_delivered_ts` from the bridges' `com.beeper.message_send_status`
  `delivered_to_users` (WhatsApp, Signal, Google Messages one-to-one chats); other networks stay ✓ until read.

## 0.2.0-unified.16.227

- Email and phone links show clean (Refs humanitylabs-org/wizard-messenger#720; a fix, on for everyone; wizard-messenger
  PR 724): an email a bridge hands over as Markdown (`[a@b.com](mailto:a@b.com)`) shows as just the address, one link
  that opens mail, in the bubble, the chat list and Copy. Phone (`tel:`) links show their label, a bare email address
  links too, and any other link scheme (javascript:, data:) stays plain text.

## 0.2.0-unified.16.226

- Read ticks work (Refs humanitylabs-org/wizard-messenger#715; a fix, on for everyone; wizard-messenger PR 722): a
  message you sent turns ✓✓ once the other person read it on WhatsApp, Telegram, Signal and the other bridged
  networks, and keeps ✓✓ when the app opens again or the read came while the chat was closed. Each account in a
  merged chat keeps its own read mark, and a read pointing at a line Messenger keeps no row for is looked up live.

## 0.2.0-unified.16.225

- Chats and Messenger as a matched pair, on for everyone (Refs humanitylabs-org/wizard-ux#2088; James said yes, 9 Dec
  2026; wizard-messenger PR 718): the open chat matches Chats' thread with no switch. Your own bubbles follow the
  Wizard skin (its accent mixed into the background, with an accent edge) instead of a fixed blue, the other side's
  are the skin's raised surface, text is 15.5 px with 15 px corners and a 4 px tail corner, and the header is 53 px
  with its actions as 36 px buttons at the top right.

## 0.2.0-unified.16.224

- Files open in Wizard's viewer (Refs humanitylabs-org/wizard-messenger#713; a fix, on for everyone): tapping a file
  someone sent (or one staged in the composer) opens it in Wizard's own viewer: Markdown rendered, text as text, a PDF
  inline, anything else as the file card with Download. Needs a Wizard whose viewer takes files
  (`WizardApp.media.files`, humanitylabs-org/wizard-ux#2692); on an older Wizard the tap downloads as before. Image
  built from main 3751914 (PR #716).

## 0.2.0-unified.16.223

- One Messages list at every size (Refs humanitylabs-org/wizard-messenger#711; on for everyone): Wizard's desktop
  shell and wide windows show the same list as the phone (Messages title, Search, New message, 48 px faces, All ·
  Unread · Filter with the Filter list); a wide window keeps the list beside the open chat. The old list is gone: the
  Inbox header, filter rows, floating +, the Inbox view choice (Compact) and the box switches human-chats-header
  (#514) and bottom-tabs (#528). Image built from main fa5293a (PR #712).

## 0.2.0-unified.16.222

- Messages list in Wizard's bottom bar (Refs humanitylabs-org/wizard-ux#2648, Wizard's switch
  wizard/standalone-app-bottom-navigation, off by default): on a phone the Messages list offers All, Unread and Filter
  to Wizard whether or not Wizard draws its header; opened from its own home-screen icon, Wizard puts them in its
  bottom bar around the orb and Messenger hides its own tab bar. Off, or an older Wizard: nothing changes. Image built
  from main 2287805 (PR #709).

## 0.2.0-unified.16.221

- Draft a reply wakes the agent (Refs issue 706, bug fix, no switch): when the box's agent reaches Messenger through
  the Wizard app key (Settings > Agents > Wizard app key at Draft-only, its own row left at No access), a Draft a reply
  tap now wakes the box's main agent through the box's app wake (`messenger.draft_request`); before, Messenger woke
  nobody and the request sat until the next poll. An owner's tap also asks the box again when its cached answer left
  the agent out, retries a wake that got no answer once, and logs `messenger: app wake draft_request: woke N agent(s)`
  or `nobody woken (<why>)`. Image built from main 5535aca (PR #707).

## 0.2.0-unified.16.220

- Links show and copy without `<` `>` (Refs issue 703, bug fix, no switch): a link a bridge leaves as `<url>` or
  `<url|label>` in the plain text (Slack wraps every URL that way, also inside code; Markdown autolinks) shows as the
  plain URL in code blocks and inline code, and as a link (with its label) in ordinary text and the chat list. The
  message menu's Copy gives what the bubble shows (code without its fence marks, `label (url)`), so a copied command
  runs in a terminal. Other `<` and `>` (`a < b`, `<div>`) stay. Stored messages are untouched.

## 0.2.0-unified.16.219

- WhatsApp group invites are a card (Refs issue 700, bug fix, no switch): mautrix-whatsapp's invite line ("This
  invitation to join ... Reply to this message with `!wa accept`") shows as a card with the group, who invited and
  the expiry, plus Join group and Ignore; the chat list says "👥 Group invite · <group>". Join sends `!wa accept` as a
  reply to the invite behind the scenes (`group_invite.py`, owner-only `POST /api/unified/messages/<id>/invite`);
  neither the command nor the bridge's answer becomes a chat line, and the new group opens once its chat arrives.
  Expired invites (and ones the bridge can't accept) have no button. Invites already stored show as cards too.

## 0.2.0-unified.16.218

- Settings in one list is always on (Refs issue 559): show-and-tell approved it, so the `settings-sheet` switch is
  gone and the one-sheet Settings in the apps-menu look (Accounts, Agent access, More; the header keeps only Search
  and Settings) is simply on for everyone. A box that had the switch off keeps working; the stored value is ignored.

## 0.2.0-unified.16.217

- LINE account key watch (issue 637, reopened, bug fix, no switch): the LINE bridge (wizard-line-bridge sha-2e2a35d)
  reads the account's own E2EE keys from LINE (`getE2EEPublicKeysEx`, as LINE's Chrome extension does) at every start
  and every 15 minutes. It logs each change at warn level in wizard-errors.log with every key ID and the time LINE
  made it ("LINE account E2EE key changed"). When LINE has a newer key than the login holds, it asks for the LINE
  sign-in at once (one "LINE needs you to sign in again" note), before messages fail to decrypt.

## 0.2.0-unified.16.216

- One app frame (Refs humanitylabs-org/wizard-ux issue 2544, feature, Wizard's switch `wizard/app-frame`, off): when
  Wizard draws the frame (`html[data-wz-frame]`), the Messages list on a phone gives Search and New message to Wizard's
  header (`WizardApp.titlebar`) and All · Unread · Filter to Wizard's tab bar (`WizardApp.tabs`), in the places Agents
  uses, and hides its own top bar and tab bar once Wizard shows them. Without the frame nothing changes.

## 0.2.0-unified.16.215

- Optional passphrase lock (Refs issue 669, feature, app switch `passphrase-lock`, off): on a Wizard that keeps
  Messenger's key (issue 667), Settings › Passphrase lock lets the owner choose a passphrase (16+ characters). The kept
  key is then stored only wrapped with it (scrypt + AES-GCM, `box-unlock.json` version 2; the passphrase is never
  stored), so a restart, "Lock Messenger now" and a device with no session ask for it; taking it off needs it once.
  A device on the passphrase screen keeps it while the inbox's early reads are refused (no "Couldn't reach
  Messenger"). Image `sha-4e6d25b` (also carries #689).

## 0.2.0-unified.16.214

- The Messages bar on a phone sits where Agents' bar sits (Refs issue 689, bug, always on): inside Wizard's phone
  shell Messenger counted the phone's bottom safe area a second time, so on a real phone All · Unread · Filter floated
  about 33 px above the Agents bar. It now keeps the same 25 px over Wizard's phone bar as Agents, with an empty, short
  or scrolling list, and still clears the safe area when Messenger is opened on its own. The bar is 288 px wide and the
  active Unread has 14 px either side of `Unread N`. Image `sha-6b8876e` (#690).

## 0.2.0-unified.16.213

- A fresh Mac never shows "Finish setup or unlock with your passphrase first" (Refs issue 667, hotfix, always on):
  16.210-16.212 let the view make the vault key and hand it to the box in a second request; when that second request
  never landed, the address had a key nobody held and the Inbox stayed on skeleton rows with that red line. Now the box
  writes its own key first and makes the address with it in one step: at first start with nobody at the screen, and on
  any open, in any order. A Messenger already stuck that way is repaired on update: its never-opened first address is
  set aside (moved to `stranded-setup-<time>/`, never deleted) and made again, and the same window opens home with no
  passphrase, also after restarts. An owner who chose and used a passphrase keeps it. Tailscale stays the only sign-in:
  after the first open a call with no cookie needs Wizard's front door. Image `sha-6b8fb85` (#684, #685; also #683).

## 0.2.0-unified.16.212

- Opening a chat clears the network's reaction and mention notifications (Refs issue 674, bug, always on): when
  someone reacts to one of my messages (or @mentions me) and nothing else new came in, opening that chat in Messenger
  now sends one read receipt, on the reaction itself, so the bridge reads the chat's reactions and mentions on the
  network (Telegram: `messages.readReactions` / `readMentions`) and the phone notification clears. The box keeps the
  newest such event per chat (`identity.read_due`, new columns, existing chats start with none); chats with nothing new
  still send no receipt. Image `sha-abf96c8` (also carries #684).

## 0.2.0-unified.16.211

- Save keeps a video on the phone (Refs issue 670, bug, always on): the full-screen video player has a Save button
  again (download icon, "Save video"; it was lost when Messenger's own player replaced Wizard's viewer), and Save in a
  message's menu on a video or photo works on the Android app. Both use one route: the box is asked whether it has the
  file, then the original is handed over as a real download named `Messenger video <date> <time>.mp4` (the box answers
  `?save=<name>` as an attachment), so the Android app's download manager keeps it and a browser downloads it, never
  held in page memory (big Telegram videos too). Toast "Saved", or the box's plain reason. Image `sha-13b8e82`.

## 0.2.0-unified.16.210

- No passphrase on a new Wizard (Refs issue 667, hotfix, always on): a new Messenger makes its vault key itself and the
  box keeps it (0600 `box-unlock.json` in Messenger's data), so the first open lands on Messages and a restart reopens
  it with nobody typing anything. Tailscale is the Wizard's sign-in (Miguel, 7 Dec): every device through Wizard's
  front door (tailnet, the Wizard window) opens it; other apps, bridges and a plain call to the host port stay refused.
  A new Mac's window before its Tailscale sign-in also sets up with no passphrase. Owners who chose a passphrase keep
  it. Image `sha-6e124f7`.

## 0.2.0-unified.16.209

- Save in the photo viewer keeps the original (Refs wizard-ux issue 2519 and issue 666, bug, always on, no switch):
  each sent photo and video handed to Wizard's viewer carries the original's own address as `download`, so Save stores
  the full-size original, and Wizard's Android app saves it with its download manager instead of opening the share
  sheet. Photos still open instantly from the view copy. Image `sha-32cce71`.

## 0.2.0-unified.16.208

- Messages phone header matches Agents (Refs issue 663, bug, always on, no switch): the title is 600 18 px / 21.6
  like the Agents title, Search and New message are 40 x 40 px targets with 20 x 20 px glyphs, 2 px apart, and the
  bar keeps 56 px with the Agents padding, so both actions sit on the Agents actions' row. Image `sha-1b29e07`.

## 0.2.0-unified.16.207

- Unread counts on chat rows are always on, no switch (Refs issue 662, hotfix): removes the off-by-default
  `messages-row-counts` switch from #665/#668, so every chat with unread messages shows its own unread-message
  number at the right of the preview line for everyone (99+ above 99, grey for muted, Medium and Low chats); read
  rows stay empty. Image `sha-fd651f4`.

## 0.2.0-unified.16.206

- Unread counts on chat rows (Refs issue 662, bug, always on, no switch): on the phone Messages list each chat with
  unread messages shows its own unread-message number at the right of the preview line (99+ above 99, grey for
  muted, Medium and Low chats); read rows stay empty. Image `sha-bfccdb3`.

## 0.2.0-unified.16.205

- The words' selection menu and Look up are opaque (Refs issue 660, bug): holding words in a message on the phone
  inside Wizard showed the message text through the Copy/Share/Look up menu and the Look up card; both now paint a
  solid panel in every skin, hosted and standalone. Image `sha-7ddb58b`.

## 0.2.0-unified.16.204

- Finished Messages list on the phone is always on (Refs issue 655, approved; app switch `messages-phone-list`
  removed): the phone Messages list keeps the finished look for everyone now — 48 px faces in the same rows, no
  amber/green row marks, the title reads Messages with Search and a small New message icon at the top right (the
  round floating button is gone), and the All · Unread · Filter bar sits centred with the unread number always
  beside Unread (0 too). Image `sha-b4f7e7f`.

## 0.2.0-unified.16.203

- Finished Messages list on the phone (Refs issue 655, feature, app switch `messages-phone-list`, off by default): with
  it on, the phone Messages list has 48 px faces in the same rows, no amber/green row marks, the title reads Messages
  with Search and a small New message icon at the top right (the round floating button goes), and the All · Unread ·
  Filter bar sits centred with the unread number always beside Unread (0 too). Switch off: unchanged. Image
  `sha-178618c`.

## 0.2.0-unified.16.202

- Stale drafts (Refs issue 651, bug, on for everyone): a draft this device kept as a copy of a box draft (an agent's
  draft once opened here) is dropped when the box no longer has it (sent, discarded or deleted by the agent, here or
  on another device): it leaves the chat list and the composer at the latest on reload and is never saved back to the
  box. Words typed here that never reached the box still survive a reload. Image `sha-9699105`.

## 0.2.0-unified.16.201

- Chat list rows: name first (Refs issue 649, on for everyone as James asked): on the phone Messages list each row
  shows the chat name as the big line in the skin's main text colour (bold when unread) and the message as the small,
  regular, grey line under it (main text colour when unread; the "You:" prefix muted). Nothing else on the screen
  changes. Image `sha-eee84d7`.

## 0.2.0-unified.16.200

- Phone bottom bar back to All · Unread · Filter ▴ (Refs issue 646, James 6 Dec): the four tabs All / Unread / Medium /
  Low go; Filter opens its list upward from the bar (Medium and Low under Priority, Settings and more last), names the
  chosen filter, and leaves the top bar (Messages, count, Search). On for everyone, no switch. Image `sha-c3ac4c8`.

## 0.2.0-unified.16.199

- Messages list is always on (Refs issue 640): show-and-tell approved it, so the `messages-list` switch is gone and
  the AI-chats look (one top bar, pictures with network badges, amber/green dots, the four tabs and the new-message
  button) is simply on for everyone. A box that had the switch off keeps working; the stored value is ignored. Image
  `sha-ec3abab`.

## 0.2.0-unified.16.198

- Messages list like AI chats (switch `messages-list`, off by default; issue 640): on a phone the chat list takes the AI
  chats list's look: one top bar (Messages, the unread count, Search and Filter), each chat's picture with its network's
  badge, amber and green dots, and All / Unread / Medium / Low at the bottom beside a round new-message button. Settings
  and every filter are under Filter. Image `sha-aa67c52`.

## 0.2.0-unified.16.197

- LINE asks once for a fresh sign-in, and its locked messages lead to it and come back after (issue 637, PR #638, bug fix, no switch). When the LINE bridge's E2EE keys are out of date (LINE made a new key on the account, e.g. LINE set up again on the phone), Messenger sends ONE high-priority Notifications item "LINE needs you to sign in again" whose tap opens the LINE sign-in card (`#signin=line`), instead of one "[Unable to decrypt LINE message.]" notification per message; it comes again only after LINE has worked in between (kv `signin_alerts`, checked every minute by the background loop and right after a locked message). In the chat each such message reads "🔒 LINE needs you to sign in again" with a "Sign in to LINE" button to the same card (email sign-in leads to the PIN); once LINE is connected it is a quiet "🔒 LINE couldn’t unlock this message (on LINE)". The LINE bridge (still beeper/line 6ea0619, image `wizard-line-bridge:sha-8c83de733a4e296eee4be0f0be33ea21724f9c18@sha256:0fe1deb0e8fc651450b44417de7f6c2bcdb655a35fb4f1f61d16ec8e341d90a7`) logs the login's E2EE key IDs and the account's current key ID at warn level at every start and when a full reconnect is needed, remembers the messages it could not decrypt (and once finds the ones an older bridge posted in the last 14 days), and after the sign-in fetches them from LINE again and edits each notice into the real message; plus upstream #377. Image built from main c993825 (PR #638): `sha-c993825d61851b34e1f9b4daed21654d4a003279@sha256:db4951d4d16d171a3927f508f5e7d9cf82fa288cefc27d32e6aa3907d0bbccb4`.

## 0.2.0-unified.16.196

- Messenger restarts in seconds during an app update (wizard-app-manager issue 1215, bug fix, on for everyone): Messenger's page no longer waits for Synapse to be healthy before it starts (its sync retries until Synapse answers); the two setup jobs no longer chown every data file on each start (only files with another owner, and connector-init only what it wrote); and the 13 containers that ignored the stop signal (Messenger, translation, the bridges) run under Docker's init, so a stop no longer waits 10 s. On a 2-CPU test Wizard with 4.2 GB / 60,000 files, an update kept Messenger down 21-25 s instead of 32-36 s.

## 0.2.0-unified.16.195

- LINE sign-in PIN shows plainly (issue 599, bug fix, on for everyone): sign-in instructions from a bridge are shown as text with their bold and paragraphs, so LINE's PIN step no longer shows asterisks around the PIN; on a step that waits for the phone, the PIN sits in the large code box and the "click Continue below" line (there is no Continue button) is dropped.

## 0.2.0-unified.16.194

- A photo this phone can't draw goes as a file (issue 624, bug fix, on for everyone): a picked photo the browser can't decode (a HEIF original that came as a .jpg, a broken JPEG) stays in the box as a file and is sent as the original file instead of being dropped with "The source image could not be decoded."; a saved draft holding one loads it as a file tile and sends; no raw browser error text shows anywhere.

## 0.2.0-unified.16.193

- Photos show normally after a restart (issue 623, bug fix, on for everyone): a chat that was open when the page went down no longer turns its photos, videos and stickers into "Tap to load" boxes, and chats an earlier version had marked that way show their media again right after the update (the leftover `messenger.plainMedia` and `messenger.openChat` keys are removed on start).

## 0.2.0-unified.16.192

- An open chat draws at most 200 messages (issue 598, bug fix, on for everyone): the newest 60 when it opens (also a reopened chat whose cache holds hundreds), 60 more as you near the top or the bottom while the far end is let go, and the whole unread run so the "N new messages" line parks as before. A busy LINE chat no longer grows the phone app's page until Android ends it. Scroll to newest, replies, search hits and @ mentions outside the drawn part redraw around their message.

## 0.2.0-unified.16.191

- Photo attachments like Chats (issue 592, on for everyone): + in a chat opens Wizard's own attach menu, the one Chats' + opens (opaque skin panel, round icon tiles, no darkened screen; Back or an outside tap closes it), and a photo album in a chat uses Chats' grid (square rounded tiles; three photos = one wide on top and two below). The tray and the viewer were already Wizard's shared ones.

## 0.2.0-unified.16.190

- Hold to select words is on for everyone (issue 591; the switch `hold-selects-text` is gone, a stored value is ignored): a hold on a message's words selects them with Chats' selection menu, and the tap menu has Select.

## 0.2.0-unified.16.189

- Hold to select words (issue 591, switch `hold-selects-text`, off by default): holding a message selects the words under the finger instead of selecting the message, and shows the WizardOS text selection menu Chats has (Copy, Share, Quote, Look up, Search, Ask Wizard, Select all). Select moves into the menu a tap opens, for every message.

## 0.2.0-unified.16.188

- Mark all read (issue 585, PR #615, feature behind the off-by-default switch `mark-all-read`). With it on, the chat list's ⋯ menu has Mark all read while anything is unread: one tap clears every unread chat and group at once (screen and app badge), the box moves each read mark with owner-only `POST /api/unified/read-all` and sends the networks their read receipts, and private Messenger chats are marked seen. Image built from main 3b4f182: `sha-3b4f182da69ea55a707f27ccd02e588f57d79d11@sha256:3a54c3abb9436c099594dd99d2e77015d5a92335475d6d04433bde84335a80d0`.

## 0.2.0-unified.16.187

- Messenger installs where dock.mau.dev can't be reached (issue 584, PR #613, bug fix, no switch). The 8 mautrix bridges (WhatsApp, Signal, Slack, Instagram, Facebook, X, LinkedIn, Google Messages) now come from byte-identical GHCR copies with the same `@sha256` digests (`ghcr.io/humanitylabs-org/mautrix-*`), made by the `mirror` job in bridges.yml from `plumbing/mirrored-images.json`; the recipe pulls only from ghcr.io and Docker Hub. Recipe-only change; the image stays the one built from main 434e702 (PR #609): `sha-434e70279b024f7dfd4764c10cc65954cb4e6939@sha256:d51ce8ca0db9b067ee794a7ac217cde53c0047dd67a49ac2281b86d59ff049e8`.

## 0.2.0-unified.16.186

- The call helper containers `call-auth` and `call-tunnel` no longer show as unhealthy (issue 583, PR #611, bug fix, no switch). Each has its own health check: healthy while calls are off or idle, and with calls on it checks the service it runs (lk-jwt-service `/healthz`, cloudflared `/ready` on loopback port 20241). The one-shot `unified-init` and `connector-init` jobs report no health. Recipe-only change; the image stays the one built from main 434e702 (PR #609): `sha-434e70279b024f7dfd4764c10cc65954cb4e6939@sha256:d51ce8ca0db9b067ee794a7ac217cde53c0047dd67a49ac2281b86d59ff049e8`.

## 0.2.0-unified.16.185

- The + attach menu in a chat lists Photo or video first, then Camera (touch screens only), then File, the same order as the WizardOS Chats attach menu (issue 582, PR #609, bug fix, no switch). Image built from main 434e702 (PR #609): `sha-434e70279b024f7dfd4764c10cc65954cb4e6939@sha256:d51ce8ca0db9b067ee794a7ac217cde53c0047dd67a49ac2281b86d59ff049e8`.

## 0.2.0-unified.16.184

- One app header on for everyone (humanitylabs-org/wizard-os#1205, PR #606, no switch). Wizard's switch `wizard/app-header` is gone (wizard-ux#2394): in Wizard's phone (a window or a home-screen icon) Messenger always sits under Wizard's one header, draws no title of its own (no "Human chats" or "Inbox" under it), and its header buttons are Search and ⋯ (QR, Settings and the Agent/Reports eye are in ⋯). A browser tab or the desktop: as before. Image built from main c8cb074 (PR #606): `sha-c8cb074d3aa9f200a95450fa55bd33d618ba789a@sha256:ee690d4a4718b194571d00131f7205b3e1ac9a9f5ced6d68f62109384a541c34`.

## 0.2.0-unified.16.183

- A LINE chat opens on the phone app without decoding thumbless videos, and a chat open when the page went down reopens with plain media (issue 598, PR #604, bug fix, no switch). In the Android app a video with no thumbnail (every LINE video) shows black with its play button and loads nothing until tapped. A chat that was open when Messenger's page went down (the phone app rebuilds its page after a crash) reopens with "Tap to load" placeholders for its photos, videos and stickers for 7 days, with a note and Show media; a message the view can't draw is one plain line. The phone's restart reason now reaches the box (wizard-ux#2387). Image built from main a3acdfa (PR #604): `sha-a3acdfa24bfd3c70b750f608f31a554fe176d3a5@sha256:74e366aa648e72ddbc0156012628efac3a3f605c5ebdc4493bd170995757f1d8`.

## 0.2.0-unified.16.182

- One phone notification per chat burst (issue 580, PR #601, bug fix, no switch). After a chat posts a Messenger notification, further messages from that same chat within 60 s (a WhatsApp album, a quick run of messages) stay quiet instead of adding one notification each; a 3-photo album now gives 1 notification instead of 4. Other chats still notify at once, the same chat notifies again after the 60 s, and account alerts (no chat) never wait. Image built from main 3bfe2d8 (PR #601): `sha-3bfe2d81c8b4f8a23a129e13e66407f5bd40db92@sha256:f5446461f5269c054ad367cc7077206d0fc14e19a3c8391fdbb4c5ba26d0034a`.

## 0.2.0-unified.16.181

- LINE messages decrypt again (issue 572, PR #597, bug fix, no switch). The LINE bridge moves from beeper/line 72c7a51 (22 Oct) to upstream main 6ea0619 (2 Dec) with its E2EE key fixes (#298 keeps the reconnect prompt after a restart, #309, #318 asks for the PIN when a reconnect would keep outdated keys, #346, #348, #350 starts E2EE before reporting connected, #351, #366): image `wizard-line-bridge:sha-098d1c03508f40dfe721302bc39b9c396c2a386d@sha256:098f56d783c19396943cbd4cdc6d7454dd2b3b57e569f7b81a0d95bc9ca87826` (revision label 6ea0619). Our patch keeps only the photo groups (upstream bridges own reads itself). When LINE's stored E2EE keys are out of date, the LINE card says Needs sign-in: "LINE can't unlock new messages: its encryption keys on this box are out of date. Sign in to LINE again and type the PIN shown here into LINE on your phone." Bridge messages no longer say "in Beeper". The LINE worker makes /data/data so the bridge can save its E2EE secure file. Messages that already failed stay as "[Unable to decrypt LINE message.]" (the bridge never re-decrypts them). Image built from main c2c5ac7 (PR #597): `sha-c2c5ac79d0049119fa7c6d600c6ff4bd323d553b@sha256:6b19d64fe40a11c40eb8826f1f9a800ec7293b4e9e6005a0cc1159869d3db8fd`.

## 0.2.0-unified.16.180

- The Agent and Reports chats are removed from Messenger completely (issue 571, PR #595, no switch). Chats shows only human chats on phone and desktop: no pinned Agent or Reports row, no eye toggle in ⋯ or the title bar, no "Agent and Reports in the list" row in Settings, nothing from them in search, filters, notifications or unread counts. Agents no longer get the `messenger_agent_chat_*` tools, the agent-inbox door (notes, Sweep, pings) or the `messenger.agent_chat` wake. On start Messenger deletes kv `agent_chat` and `agent_chat_wake` and the `unified/agent-chat/` folder once; human chats, contacts, drafts and settings stay. Draft a reply (issue 566) now wakes Draft-only agents through the box's app wake as `messenger.draft_request`. Image built from main 7eea868 (PR #595): `sha-7eea868126c1fb9b67740dbd6644b22f374d80d9@sha256:6556ca3772dc81f8fbc8eefef260109381b473cb8ab8e8432c625fdc46983d6f`.

## 0.2.0-unified.16.179

- The phone Filter popup is the WizardOS app switcher panel (issue 574 kick-back, PR #593, bug fix, no switch). Filter ▴ opens the phone bar's app menu panel (wizard-ux core/phone-sections.css `.ap-panel`, as AI chats' menu draws it with slot-menus + menu-pointer) on Messenger's tokens: right-anchored just above the bar, 18 px corners, a pointer to the Filter pill, 44 px rows with a 24 px icon tile under quiet heads (Labels, Networks, Priority, Type), the count at the row's end, the shown row in the accent with a check, All chats first and New label as an accent row. It is as tall as its rows up to the room above the bar. Image built from main 5d19dc2 (PR #593): `sha-5d19dc2230214e36df4304c20fe15e5f88bc60b2@sha256:14a8c284ed64bf7d6cea5bb1484498ddd32b760bfd33df909372ded579ac3393`.

## 0.2.0-unified.16.178

- The phone Filter popup is AI chats' switcher sheet (issue 574, also 587's ways back; PR #589, bug fix, no switch). Filter ▴ opens a full-width sheet 8 px from the edges with 22 px corners, rising from the bar (wizard-ux core/chats-switcher.css on Messenger's tokens): All chats · Unread as big tiles on top, then Labels (+ New label), Networks, Priority and Type as a grid of four tiles with count badges, all on one level. It is as tall as its tiles up to the room above the bar and scrolls only past that. Tapping the outlined choice again goes back to all chats. Image built from main 1901ae8 (PR #589): `sha-1901ae8b2a248211070a00a834442600e563fab9@sha256:cb8e49b9976feb7058afe2e57155356e1dcbf1d9a83335186344ff5a7f4ad3bb`.

## 0.2.0-unified.16.177

- Voice notes ride out an app update (issue 567, PR #586, bug fix, no switch). Transcribe, Play and the early fetch of a voice note retry a gateway 502/503/504 or a dropped connection with backoff (0.5 s doubling to 3 s, about 60 s in total, `outlastRestart`), and so does saving the transcript (the transcription is never asked twice). If Messenger stays away the toast reads "Messenger is updating. Try again in a moment.", and a box answer with its own sentence (e.g. 413 "That file is too large to open here") is shown as written, never `media 502`. Image built from main 2c99b43 (PR #586): `sha-2c99b4300d963e8c6502ea9eb4ecb051d139b176@sha256:6e1cf22f526a135c2676662540580579e28d7daf6cbef3b9519866cad964c8f8`.

## 0.2.0-unified.16.176

- Draft a reply, behind the off-by-default switch `draft-a-reply` (issue 566, PR #579). A chat's ⋯ menu and its list hold / right-click menu offer Draft a reply: the agent is asked for ONE reply draft in that chat now, without the keep-a-draft-ready watch. The box keeps the request (kv `draft_requests`, 30 min), lists the chat first in `messenger_chats_needing_draft` with `one_off: true`, wakes the agent through the Agent chat wake (`draft_requests` in its inbox), and clears it when an agent saves a draft there, the owner sends there or cancels. While it waits the composer shows "Agent is drafting… Cancel"; without an agent at Draft-only the item is greyed with the reason. Image built from main 1ea8c05 (PR #579): `sha-1ea8c05b527a58cafa37430b9eb8b740384a18a7@sha256:4cef65624e5ef449c3d6bda1565453171533d19f8f2d4b1f2a86f5aa2e1532a1`.

## 0.2.0-unified.16.175

- One filter bar is on for everyone (issue 547, switch `filter-bar` removed: a stored value is ignored and cleared on the next switches write, and the device's remembered `messenger.filterBar` is removed; PR #577). On a phone (under 600 px, outside the desktop shell) Human chats' bottom is always the one bar All · Unread · Filter ▴, and New chat is the first item in ⋯. Wide windows and the desktop keep the rows and the +. Image built from main 879d009 (PR #577): `sha-879d0098ca2a4e2b921884f604286dc76801162c@sha256:2a8dfa8dd0c0ac5dbf8d7aa39ce001a3b6c3b1cbcf0ecde8d5950608b947c41e`.

## 0.2.0-unified.16.174

- Any emoji as a reaction is on for everyone (issue 471, switch `full-reactions` removed: a stored value is ignored and cleared on the next switches write; PR #575). The ＋ next to a message's reactions always opens the full emoji panel, the quick row leads with the most-used reactions, and a reaction outside what the chat's bridge allows is refused before sending. The old 72-emoji grid is gone. Image built from main 3960397 (PR #575): `sha-3960397203ae0f18b038fcf17d69cbd4ad21421d@sha256:986a3681f30de9abb746834243428cbbf69191071b164d687c100c4a480a994d`.

## 0.2.0-unified.16.173

- Old Telegram "Too large file" lines always open as the real file (issue 525, switch `telegram-originals` removed: on for everyone, a stored off is ignored; PR #570).

## 0.2.0-unified.16.172

- Faster updates (issue 563, feature behind the switch `lean-backups`, off by default; PR #568, with wizard-app-manager#1254). With it on, Messenger puts a `.wizard-no-backup` file in its photo/video cache (data/unified/media-cache) and in Synapse's generated thumbnails (data/matrix/media/local_thumbnails), and the App Manager's backups leave those folders out, including the one taken before every update. On a test Wizard with 3.7 GB of Messenger data the update outage went from 112 s to 81 s (the stopped backup copy from 54 s to 7 s) and the backup from 3.5 GB to 1.45 GB. After a restore Messenger fetches photos again when shown and Synapse makes its thumbnails again. Off: the files are removed and backups are as before.

## 0.2.0-unified.16.171

- Slack messages keep reaching Messenger after an update or a dropped connection (issue 562, bug fix, on for everyone; PR #564). The Slack bridge moves to mautrix-slack v0.2611.0: a failed request while it starts is retried instead of leaving Slack stopped for good, and messages that came in while Slack's live connection was down are fetched once it is back. Settings now says what a signed-in account really is (Needs sign-in, Reconnecting or Not receiving, with the bridge's reason) instead of "Needs reconnecting" for everything. Every bridge keeps its warnings in its capped log file (no message text); the container log stays errors only.

## 0.2.0-unified.16.170

- Settings in one list (issue 559, feature behind the switch `settings-sheet`, off by default; PR #560). Settings opens as one bottom sheet in the look of Wizard's apps menu: "Settings" and a round X stay on top while the list scrolls, then Accounts (one row per network with its account line, Connected or a Connect pill), Agent access (one row per agent with what it may do, › to its page; the Agent drafts choice), and More (My QR codes, Suggested merges with what it does, Notifications, Inbox view), then Blocked and Try new features. Swipe down from the top, a tap outside, X or Back close it. The header keeps only Search and Settings, so "Messenger" fits on a phone. Off: as before.

## 0.2.0-unified.16.169

- One filter bar (issue 547, feature behind the switch `filter-bar`, off by default; PR #555). On a phone, Human chats' two bottom filter rows and the + become one floating bar of three pills, All · Unread · Filter ▴, built like AI chats' pill bar. One filter is on at a time; Filter opens one short menu with your labels (each its own colour dot, + New label), your connected networks, and More filters › with Priority and Type. New chat is the first item of the list's ⋯ (inside Wizard a ⋯ takes the gear's place in the title bar, holding New chat and Settings), and the n key still opens it. Off, a browser on a computer or the desktop: as before.

## 0.2.0-unified.16.168

- One app header (humanitylabs-org/wizard-os#1205, Wizard's switch `wizard/app-header`, off by default; PR #553). With it on in Wizard's phone, Wizard's header names Messenger and Messenger draws no title of its own (no "Human chats" or "Inbox" under it), and its header buttons are Search and ⋯ (QR, Settings and the Agent/Reports eye are in ⋯). Off, a browser tab or the desktop: as before.

## 0.2.0-unified.16.167

- Warn when a network stops working (issue 544, feature behind the switch `network-warnings`, off by default; PR #554). When a network refuses your connected account (issue 540's account health, e.g. a locked Instagram), that network's open chats show a bar "Instagram isn’t working right now, messages won’t be delivered", and Messenger posts one Notifications alert when it starts ("Instagram is refusing your account. Open Instagram to unlock it, then reconnect in Messenger.") and one when it works again. The check runs on the box every minute (account_alerts.py), also with Messenger closed; what was told is kept in the store so a restart never repeats it.

## 0.2.0-unified.16.166

- Tabs at the bottom moves Human chats' whole top menu down unchanged (issue 542, bug fix to the switch `bottom-tabs` from issue 528, also on while Wizard's `wizard/phone-bottom-tabs` is; PR #550). On a phone with the switch on, the one-row menu (All / Unread / Medium / Low tabs, Search, Filters, QR, ⋯) now sits at the bottom, right above Wizard's bar, looking exactly as it does at the top; only the title stays on top. The capsule restyle of the tabs is gone. Switch off and the desktop are unchanged.

## 0.2.0-unified.16.165

- A message its network never took no longer looks sent (issue 541, bug fix, on for everyone; PR #548). The bridges now answer each send (message_status_events), a message waits with a clock until its network has it, and a refusal or no answer within 60 s (3 min for media) shows "Not delivered · <why> · Retry" in the chat, "Not delivered:" with a red "!" in the chat list, and `not_delivered` to agents. Retry sends it again.

## 0.2.0-unified.16.164

- An account the network refuses shows Needs reconnecting (issue 540, bug fix, on for everyone; PR #545). A bridge can stay CONNECTED while the network refuses every request (a locked Instagram account: mautrix-meta logs 1357031 on every frame and nothing is bridged). Each bridge now also writes its error lines to `logs/wizard-errors.log` in its own folder; Messenger reads them (bridge_health.py), and 5 refusals within 30 minutes on 2+ chats make that account "Needs reconnecting" with the plain reason ("Instagram is refusing this account. Open Instagram to unlock it, then reconnect."), the warning dot on the Settings gear, and a warning tile in Settings that opens sign-in and Disconnect. It clears by itself on a newer incoming message from that network, a new sign-in, or 6 hours without a refusal.

## 0.2.0-unified.16.163

- WhatsApp chats under a privacy ID show the real number (issue 539, bug fix, on for everyone; PR #543). A WhatsApp contact under a privacy ID (LID) with no saved name was titled with the masked number ("+152****7550"). The title repair now asks the WhatsApp bridge to look such contacts up in its own store (its LID map and contacts, no call to WhatsApp): the chat takes the push name, else the real number ("+1 520-668-7550"), also as the sender name in shared groups. The full number in any common format finds the chat in Inbox search and in `messenger_list_chats`, also when a name titles it.

## 0.2.0-unified.16.162

- The message box fits shared and saved text (issue 536, bug fix, on for everyone; PR #537). Text shared in from Wizard Chats, a saved draft and the box's own draft now open the chat with the message box already sized to the text, as if typed: one line stays one line, a few lines fit, a long text stops at 140 px and scrolls inside.

## 0.2.0-unified.16.161

- Tabs at the bottom (issue 528, switch `bottom-tabs`, off by default; also on while Wizard's `wizard/phone-bottom-tabs` is; PR #529). On a phone, Human chats' All / Unread / Medium / Low tabs leave the top and sit in one slim row at the bottom, right above Wizard's bar, with AI chats' bottom-tab look (wizard-ux issue 2220): a 44 px row, 32 px pills of the word and its count badge, the one shown in the bar's accent capsule. The top keeps the title and the icons on one line; the networks stay in Filters. Desktop and wide windows are unchanged.

## 0.2.0-unified.16.160

- Translate gives feedback and answers fast (issue 530, bug fix, on for everyone; PR #532). A tap on Translate shows a spinner and "Translating…" at once (disabled against double taps), a failure shows one plain error with Retry, and the on-device translator is used only when its language pack is already installed, otherwise the box's own model answers instead of waiting for a pack download.

## 0.2.0-unified.16.159

- Files and videos as big as the networks carry (issue 524, bug fix, on for everyone; PR #527). A Telegram video or file over 50 MB arrived as "Too large file <name> (<size> MiB)" and Messenger sent nothing over 25 MB. Now the box's homeserver takes 4 GB (`max_upload_size: 4096M`), Synapse and every bridge keep their temp files on the data disk (`TMPDIR=/data/tmp`, not the 64 MB /tmp), and a received file or video up to the network's limit (Telegram 2 GB, 4 GB from Premium; WhatsApp 2000 MB; Signal 100 MB) is a normal file or video bubble: a big video starts playing in about a second and can be scrubbed (the box serves it while it still downloads), a big file downloads with progress. From the composer, a file or video goes up to the chat network's own limit (read from the bridge), in parts with "Sending 42%" on its bubble, never held in the box's memory; over the limit says so before uploading ("Signal takes files up to 100 MB. x is 150 MB."); a box short on disk says so in plain words, and so does the Telegram bridge for a file it has no space to keep (`space.patch`). Where big files live: docs/synapse-storage.md. Guards: `tests/test_big_files.py`, `tests/test_big_files.cjs`, `tests/big_files_browser.cjs` on `tests/big_files_stage.py` (a real Synapse). Images built from main 029841d: `wizard-messenger:sha-029841d2aa3bc7995e8bb2260b14246101f0b95e@sha256:260b532901649f583ef31bd6d700dcd1bbac30723831332cf1fca32058aeb47d`, `wizard-telegram-bridge:sha-029841d2aa3bc7995e8bb2260b14246101f0b95e@sha256:4eac98c972a3dd306380a9b6ba9e94e7f317a2814948c788afb3128bbcba6bca`.

## 0.2.0-unified.16.158

- Old Telegram "Too large file" lines open as the real file (issue 525, feature, switch `telegram-originals`, off by default; PR #526). With it on, a Telegram line "Too large file <name> (<size> MiB)" (a file the homeserver refused before issue 524) shows as a file attachment with its name and size, in the chat and the chat list. A tap downloads it with progress (the Android app hands it to its download manager): the box streams it from the Telegram bridge, which fetches that Telegram message again (new route `GET /v3/wizard/original`, plumbing/telegram-bridge/originals.patch). Nothing is stored on the box; at most 3 such downloads at once. When Telegram no longer has the file the owner sees "Telegram no longer has this file". Off: the line stays text and nothing asks the bridge. The Telegram bridge image moves to main ab4c7a4 (`0.2610.0-albums1-pickers1-contacts1-originals1`). Guards: `tests/test_telegram_originals.py`, `tests/telegram_originals_browser.cjs`, `wizardoriginals_test.go`. Images built from main ab4c7a4 (PR #526): Messenger `sha-ab4c7a48fc2ed25ad60b530ec991a74452fda77c@sha256:05f0c35c6f2154b0d9efde16128e609e0e95a2334656b6b28933fc255f792bff`, Telegram bridge `sha-ab4c7a48fc2ed25ad60b530ec991a74452fda77c@sha256:c1f7d6246fe8d656c33f21115d02ec70cb507c51442fce4fe92ce1bf40d7388d`.

## 0.2.0-unified.16.157

- Forward to a person or chat (issue 521, feature, switch `forward-to-chat`, off by default; PR #522). With it on, the message menu (unified threads and the text-only Wizard tab) and Select's bar get Forward next to Forward to Wizard. Forward opens a picker (recent chats first, search, one or more chats, an optional note, Send; ✕, Back or a tap outside sends nothing). The box (`POST /api/unified/forward`, forward.py, owner only: no agent capability or MCP tool) sends the note, then each item in order, through the composer's own send path: an album as one album, a voice note as a voice note, bridged chats reusing the box's own Matrix copy of each file, Wizard chats getting the bytes from the box. Copies carry a small Forwarded line ("Forwarded from <name>" when that sender is in the chat). With the switch off nothing changes. Image built from main ca4983f (PR #522): `sha-ca4983ffbc2b26cc7056865e14a76e4f3279ec1a@sha256:8bd616af0cc8c5f52143db90de46aa4348da6178139c702356b9d871d4b60910`.

## 0.2.0-unified.16.156

- AI and Humans in Wizard's phone bar (wizard-ux issue 2163, the Wizard's shell switch `wizard/phone-chat-bar`, off by default; PR #518). Inside Wizard's phone shell with that switch on, the bottom bar says Humans, so Messenger draws no "Human chats" title; its one row is AI chats' twin (48 px, tabs, then QR, Search, Filters, ⋯) and stays one line at any width: QR, then Low, Medium, Unread and All move into ⋯ one at a time (a dot on ⋯ when a moved tab has a count), and ⋯ lists them first. Anywhere else nothing changes. Image built from main 70f21e6 (PR #518): `sha-70f21e6fc0ab1482d40560304c79202b735c0973@sha256:477e530e8726cf17feecb04aa725e49ee5a18ed1d17db6e17794ed06dab1707a`.

## 0.2.0-unified.16.155

- Twin chats (wizard-ux issue 2160, the Wizard's shell switch `wizard/twin-chats`, off by default; PR #517). Inside a Wizard window whose bar names the list (the shell calls it Human chats), Messenger draws no title of its own and its one row takes AI chats' exact shape: 48 px, the tabs as words with the accent underline and count pill, 38 px icons, then the chats. Read from the Wizard page like Matched Chats, so the one shell switch turns on both halves; anywhere else nothing changes. Image built from main 801d000 (PR #517): `sha-801d000b9cf72c76df19e1cae562f07b85a7db7c@sha256:6487fe72076062dd109de25ee1b368bed248cfad5f004449f6755185e0fbbfb2`.

## 0.2.0-unified.16.154

- Human chats header (issue 514, switch `human-chats-header`, off by default; PR #515). The chat list is titled Human chats and its header is one row: the All / Unread / Medium / Low tabs, a Search magnifying glass, Filters (which also holds the networks), My QR codes and ⋯ (Settings now sits in it), then the chats straight away, on a phone, inside Wizard and in the desktop split. The new-chat button is a round + like Chats'. Image built from main bf71d95 (PR #515): `sha-bf71d95e0d403abe2b85757e1e850d1bc3b81180@sha256:f86cfeb56642ecaabc2e85f61c101258565833ecfd3e058a22a2a8a4f39ead12`.

## 0.2.0-unified.16.153

- Report spam & block from the chat menu (issue 511, switch `spam-block`, off by default; PR #512). A one-to-one chat's menu (hold or right-click the row, or the open chat's ⋯) ends with Report spam & block on Telegram and Signal and Block & delete on WhatsApp, Instagram and Facebook (nothing on LINE, other networks or groups). After a confirm, Messenger sends the bridge's own `block-user [--report-spam]` command into that chat through the owner sender, waits for the bridge's answer (✅, or its error, which the owner sees), and takes the chat out of every list. Settings › Blocked unblocks it again and the chat comes back with its history. Owner only: no agent route or MCP tool. Image built from main 4c94bf8 (PR #512): `sha-4c94bf8f6f140ca88a1abc1df71f7834bfdde738@sha256:da247fa4c3d518f95af1d478991ba032098e1dc6549ca62e601c58e6e56a42b4`.

## 0.2.0-unified.16.152

- Chats and Messenger as a matched pair (wizard-ux issue 2088, the Wizard's switch wizard/matched-chats, off by default; PR #506). Since 9 Dec 2026 on for everyone with no switch: the list half became the Messages list (issue 711) and the thread half (skin-coloured bubbles instead of the fixed blue, TG sizes, the 53 px header) is unconditional (wizard-messenger PR 718). With it on, Messenger takes Chats' layout: the title and its actions at the top, a full-width search bar with Filters beside it (networks are in Filters), All / Unread / Medium / Low as a tab row, 54 px avatars on 70 px rows, a thread header with 36 px actions at the top right, and 15.5 px bubbles in the skin's colours. Messenger reads the switch from the Wizard page around it and follows it live; off changes nothing. Image built from main 114accf (PR #506): `sha-114accf3d2c0fb8f7818050f3da6b4645b29150a@sha256:7a19a17b9b5db7b910736aada330f26716452dcf4658c81583254abca8883da6`.

## 0.2.0-unified.16.151

- An empty draft no longer shows "Draft:" in the chat list (issue 505, bug fix, on for everyone). A draft with no words and no attachment shows no "Draft:" line or compact "Draft" chip and does not pin its chat to the top; opening that chat removes it from the box, and clearing a draft's words removes it too. On the desktop the chat just left beside the list shows its waiting draft at once. Image built from main f6d70c7 (PR #507): `sha-f6d70c7461f623d98fadd12357fa4f3d4359bd99@sha256:d9bb8ecea7887db74f0a80825d3c21537fcb82bbb132c9c14aefc0bdc2f74d7e`.

## 0.2.0-unified.16.150

- Voice notes start at once and always play (issue 502, bug fix, on for everyone). On a desktop (the Mac app, desktop browsers) a note streams through an audio element, also at 1.5x/2x; phones keep Web Audio (the owner's music keeps going), which now starts on the first part of a long note, stretches speed just ahead of playback, replaces an audio context the system stopped (else plays through the audio element), and shows a turning ring until sound starts. A 6-minute note: about 0.3 s from tap to sound instead of 1.3-2.6 s. Image built from main 6ff5e6a (PR #503): `sha-6ff5e6a8d7d5f572835ff37a8b9bf2ad297c4a8c@sha256:8cdebd7d4ff28134f625c20b89defad2560a554368ec0653387de409117571d6`.

## 0.2.0-unified.16.149

- Postgres message store and longer history are on for everyone; switch `synapse-postgres` is gone (issue 451, approved at show-and-tell). On the next start every box moves Synapse from SQLite to Postgres once, checked and with a backup (`homeserver.db.pre-postgres`); a failed move keeps SQLite, at most 3 tries. Telegram bridges up to 200 chats, new chats bring up to 500 first messages (100 per thread) and Messenger imports up to 1000. Image built from main 6c185da (PR #498): `sha-6c185da6716e7e085ad3d2524b08753aa9ec665d@sha256:f7ce9b0c26b69f8f0d6e802c468a4df7a06bfb2e1fb60232210709f49eb6d880`.

## 0.2.0-unified.16.148

- A refused send that comes back into the box says one clean sentence, e.g. "Upload failed. Your message is back in the box." (was "Upload failed. Tap to retry.. Your message is back in the box."), and the Not sent bubble no longer repeats "Tap to retry" (issue 487). Image built from main b5868cc (PR #496): `sha-b5868cc1fd4c7c39786fdb2c1d5adb608b016c57@sha256:515800865216c8a6af17a114d3994e6d9389490b7417a6f96d554504de8711d0`.

## 0.2.0-unified.16.147

- Picked photos show in the box at once (a dimmed chip with a spinner while each is prepared), are prepared two at a time, and each starts saving to the draft as soon as it is ready; sent size and orientation are unchanged (issue 485). Throttled phone (4x CPU), four 8-12 MP photos: chips on screen in about 70 ms (was 2-2.5 s). Image built from main 04415cc (PR #495): `sha-04415cc738483edefddfdc80ed725b10d22493f8@sha256:4e75a96ffa6f52fef54ef23bfe4d290e880626b1e6365cd481739fad51263155`.

## 0.2.0-unified.16.146

- Messenger opens with one request (issue 484): `GET /api/view/boot` answers trusted-owner, session, status, identity and the chat lists at once, asked by `boot-early.js` while the scripts download; each part goes through the same checks its own call has and is handed to the old code as that call's answer, so every gate screen stays. `TCP_NODELAY` removes about 40 ms per kept-alive answer. Scripts and styles are gzip-encoded and cached for a year under content keys (issue 482, PR #491's change). Throttled phone (150 ms RTT, 1.6 Mbps, 4x CPU), 40 chats: first chat row cold about 2.5 s (was 6.5 s), warm 0.6-0.7 s (was 6.2 s). Image built from main 1700d00 (PR #494): `sha-1700d004c1609f20fb6ef716d9d418bfb8b59a10@sha256:e1b28bef7e19300f4ea99c0b5b571f55dc240b5b0e27edc70d098fa18378ed2a`.

## 0.2.0-unified.16.145

- The chat list and live updates read only each chat's newest line (issue 483): building the list no longer ranks every stored message, and a live update reads only the chats that changed. On a 100,000-message store `GET /api/unified/people` went from 230 ms to 5 ms and the update after one new message from 327 ms to 3 ms; unread and mention counts use a new covering index `message_unread` (built once at start), so even a chat with tens of thousands unread stays fast. Guard: `tests/test_people_list_index.py`. Image built from main 86ebfc7 (PR #492): `sha-86ebfc7cb0c34618c27db06217a98d35c7b19008@sha256:1eaf49e34a41fc6202b493c16609f620c020d2a3d9874eeccc72a63c274d28b6`.

## 0.2.0-unified.16.144

- Each photo, video and file uploads once (issue 481): Send now uses the copies the composer already saved to the chat's draft, which the box sends from its own disk, instead of uploading every file again from the phone. 4 photos on a throttled 4G phone: 1.69 MB on the wire instead of 3.37 MB, sent 23.9 s after attaching instead of 46.7 s. Draft uploads run 3 at a time; a file that never reached the draft still uploads from the phone.

## 0.2.0-unified.16.143

- Photo sends show at once (issue 480): tapping Send with photos still saving to the draft empties the box and puts the sending album (this phone's previews) in the thread at once, instead of after every draft copy uploaded (39.8 s for 4 photos on a throttled 4G phone, now under 30 ms). The send carries its own copy of each photo, so draft copies still uploading no longer hold it up; a photo already showing Retry still blocks Send (issue 463), and a refused send comes back into the box with a toast. The sending album is drawn as an album again (`albumPosts` keeps a pending album's own photos). Guards: `tests/photo_send_instant_browser.cjs`, `tests/test_sending_album.cjs`. Image built from main fd90ff8 (PR #486): `sha-fd90ff849e927b7d7b9d5789a07d7046993db576@sha256:6df651f6304f865aef33f3b6d1c09caa4cfc5b0e929c3629a53167c414ae7246`.

## 0.2.0-unified.16.142

- Add contact on Telegram is on for everyone (issue 399): a one-to-one chat with someone who is not your Telegram contact yet shows the Add contact bar under the chat header, plus "Add contact on Telegram" in the chat menu and Contact info; one tap adds them as a real Telegram contact and saves them in Wizard Contacts. Networks whose bridge can't add contacts show nothing. The `add-contact` switch is removed and a value or feedback stored for it is ignored and cleared on the next switches write. Still owner only (no agent tool or capability). Guards: `tests/test_network_contact.py`, `tests/add_contact_browser.cjs`, `tests/test_switches.py`. Image built from main 0a5cab3 (PR #478): `sha-0a5cab3f08368242e1def528924528c3ad21a80b@sha256:9a046c462ae92b018458d0854f7ecfa10b0933179eebafab2a9d7bd6ea17e269`.

## 0.2.0-unified.16.141

- New group is on for everyone (issue 397): New chat (phone) and New message (desktop) offer New group whenever a connected network's bridge can create groups (today WhatsApp and Telegram); with none, no button shows. The `new-group` switch is removed and a value or feedback stored for it is ignored and cleared on the next switches write. Still owner only (no agent tool or capability). Guards: `tests/test_group_create.py`, `tests/new_group_browser.cjs`, `tests/test_switches.py`. Image built from main ce4e3f8 (PR #476): `sha-ce4e3f8282f19f416c9e918c2abde50a2ef6d8c4@sha256:85ce1e872b61a9614a4cb6b16ae91704f2cd30c369d900393e65a03af426e0e4`.

## 0.2.0-unified.16.140

- Any emoji as a reaction (issue 471, feature, switch `full-reactions`, off by default): with it on, the ＋ next to a message's reactions opens the full emoji panel (the composer's own: Search emoji, categories, Recent, skin tones), so ⚡ and every other emoji can be a reaction, like Telegram. Reactions count in the same Recent ranking, and the quick row shows the owner's most-used reactions first (the usual six until there is history). Chats whose bridge lists only some reactions (Telegram groups with a limited set, Telegram without Premium, LINE) show only those, and the box refuses one outside them before sending ("Telegram only allows some reactions in this chat"). With the switch off nothing changes. Ships #474.

## 0.2.0-unified.16.139

- Calls (issue 445, feature, switch `calls`, off by default): with it on, every chat header has a Call button that starts an end-to-end encrypted video call on the box's own LiveKit (v1.13.11) and Element Call (v0.29.0), advertised by Synapse (`rtc_foci`) with lk-jwt-service 0.10.0. The owner's call opens in its own window: in the WizardOS phone app (0.10.80+) a call window where Element Call routes sound to the speaker, the earpiece (Handset) or a headset; in the Wizard shell the owner's browser. Guests join from a link (name only) and their account reaches only that call room; a call nobody is in for 10 minutes ends and its guest accounts are deactivated. A link anyone can open runs through the owner's own Cloudflare account (a tunnel and a TURN key made while calls are on and deleted when off; connect it from the chat's Call link sheet); without it calls stay on the owner's own devices. With the switch off: no Call button, LiveKit and its token service idle, nothing answers. Ships #472.

## 0.2.0-unified.16.138

- Photo speed on for everyone (issue 468): Photos ready on arrival, Photos open instantly, Photos ready in Wizard's viewer and Background photo download are no longer switches. The box fetches incoming photos as they arrive (thumbnail, original, 1600 px screen copy), a tapped photo opens from its thumbnail and sharpens, Wizard's viewer gets the phone's screen copy, and the phone downloads recent photos in the background (any network unless this phone chose Wi-Fi only). Stored values for the four switches are ignored. The media cache always uses `MESSENGER_MEDIA_CACHE_MB` (2048 by default). Photo timings stays a switch. Ships #469.

## 0.2.0-unified.16.137

- Photos stuck with "An attachment could not be saved" fixed (issue 463, bug, on for everyone): each staged file carries a one-time upload key; when an upload's answer is lost (gateway 502, dropped connection) but the box kept the file, the retry or the next drafts poll adopts the saved attachment instead of a second copy. Passing trouble retries by itself 3 times, then the photo shows Retry. The attachments PUT takes an optional `key`.

## 0.2.0-unified.16.136

- Dropped feature removed (wizard-ux issue 1276, cleanup wizard-ux issue 1818): Messenger no longer tells Wizard which chat was read so the Android app could clear that chat app's notification. Nothing changes for anyone: the shell switch was off and is gone too. Ships #464.

## 0.2.0-unified.16.135

- Postgres message store and longer history (issue 451, new switch `synapse-postgres`, off by default): with it on, the next start moves Synapse from SQLite to Postgres inside Synapse's own container (integrity check, backup `homeserver.db.pre-postgres`, background updates finished, `synapse_port_db`, every table's row count compared, stream sequences settled), and the bridges then bring up to 200 Telegram chats and up to 500 first messages per new chat (Messenger imports up to 1000). Any failure keeps SQLite. Once moved it stays on Postgres. Media: both copies stay, see docs/synapse-storage.md.

## 0.2.0-unified.16.134

- Videos open full screen (issue 379, on for everyone, its `video-fullscreen` switch is gone): one tap on a received video opens it full screen on black, already playing with sound, with Messenger's own controls (a tap shows or hides play/pause, a scrubber and Close). Back, Esc, Close or a swipe down returns to the chat where it was. GIFs and stickers still loop in the chat. The old in-bubble player and its corner button are gone.

## 0.2.0-unified.16.133

- Several drafts in one chat (issue 353, feature approved at show-and-tell, now on for everyone): the `stacked-drafts` switch is gone. An agent can line up to 5 drafts in one chat (`messenger_create_draft` adds another, `draft_stack_full` past 5); with two or more, they wait as stacked bubbles above an empty message box, oldest first, each with Send, Edit and Remove. One draft sits in the box as before, and nothing is sent on its own.

## 0.2.0-unified.16.132

- Personal data label (wizard-os issue 929, feature, nothing changes on its own): wizard.md says `personal_data: reads your messages`, so the Privacy check and the install sheet's private AI card (each behind its own switch) count Messenger as an app that holds personal data. Agent access is unchanged.

## 0.2.0-unified.16.131

- Synapse housekeeping (issue 444, bug fix, on for everyone): when more messages reach a chat between two of Messenger's syncs than one sync shows (a bridge catching up after an update, a busy group), Messenger now reads the skipped part back, so every message on the box shows and the "Earlier history may be incomplete" note goes away; before, the rest were missing for good. The built-in Synapse moves from v1.163.0 to v1.166.0 (security fixes; Dependabot watches it), and its registration secret moved out of homeserver.yaml into its own owner-only file. Postgres, a larger history cap and media retention are issue 451.

## 0.2.0-unified.16.130

- Videos ready on mobile data (issue 443, bug fix, on for everyone): received videos (up to 25 MB, the 3 newest per chat) now download to the phone in the background on mobile data too, like photos, unless the phone chose Wi-Fi only, so one tap plays them at once with sound. A video with no thumbnail (LINE sends none) shows its own first frame, or plain black, never the Android WebView's stretched play icon; the full-screen player shows a spinner and "Loading video" while a video still streams.

## 0.2.0-unified.16.129

- Updating screen (issue 439, bug fix, on for everyone): while an automatic app update has Messenger stopped, its page now says "Messenger is updating · back in a moment" on one steady screen with a spinner, instead of flipping between "Opening your messages…" and "Messenger is restarting", and it opens by itself within seconds once the update is done (it asks the App Manager's app-updates status). A plain restart keeps one steady "Messenger is restarting. Reconnecting…" line.

## 0.2.0-unified.16.128

- Signal chat names, round 4 (issue 401, bug fix, on for everyone): a Signal one-to-one chat keeps its contact's name even when that name is spelled the same as one of the owner's own names (for example a contact also called James). Before, such a name was thrown away as "the owner's name" and the chat stayed on the contact's number.

## 0.2.0-unified.16.127

- Signal chat names, round 3 (issue 401, bug fix, on for everyone): Signal contacts are named the way the Signal app names them (the nickname you gave them, else the name in your phone's contacts, else their profile name, else their number). One-to-one chats an older version titled with a number are rechecked (at most hourly) and take the name once the Signal bridge knows it, without a new message. A chat still on a number logs a privacy-safe `messenger: dm-label number` line (kinds only).

## 0.2.0-unified.16.29 (single trunk, Standard release)

`main` is the one trunk (renamed from `feature/unified-inbox` on 6 Nov 2026). There is no Alpha channel for Messenger: this is the Standard release (public digest-pinned GHCR images for amd64 and arm64). It carries Catch me up (16.28) and the platform owner proof (#107): with an App Manager that provides the owner proof, Messenger accepts it and the fingerprint prompt stops repeating; without one it fails closed to the existing unlock.

## 0.2.0-unified.16.30 (profile pictures load again)

16.27 kept each profile picture hidden until it loaded but handed that hidden picture to the lazy-load observer; a hidden element never intersects, so no picture was ever requested and every chat showed initials. The observer now watches the visible avatar circle and requests its picture when the row comes near the screen, including after a repaint. Guard: `tests/avatar_refresh.test.cjs` (lazy loading watches the visible avatar circle).

## 0.2.0-unified.16.31 (PDFs and Office files save with their real type)

Downloads of attached files were always sent as `application/octet-stream`, so Android's download manager saved a PDF as `name.bin`, and the 80-character filename cut could drop the extension. PDF, zip, wav, Office and plain-text files now keep their real type (still `attachment`, sandboxed and `nosniff`); HTML, SVG and script files stay octet-stream. Long filenames keep their extension and carry an RFC 5987 `filename*`. Guards: `tests/test_download_type.py`, `tests/test_web.py`, `tests/test_unified.py`.

## 0.2.0-unified.16.32 (reading a chat in LINE's own app clears it here)

Messenger already cleared a chat when the network reported the owner's read (Telegram, WhatsApp, Signal, Slack, Instagram, Facebook, X, LinkedIn and Google Messages bridges all relay it as a Matrix read receipt from the owner). The LINE bridge did not: LINE sends "you read this chat on another device" as operation 40 (`SEND_CHAT_CHECKED`), which the pinned bridge ignored; it only handled other people's reads (operation 55). The pinned bridge now carries one patch (`plumbing/line-own-read-sync.patch`, hash in `plumbing/connectors-provenance.json`) that turns operation 40 into the owner's read receipt up to the message LINE names. Messenger side: a read receipt is also honoured when it names an edit, album tile or message Messenger holds under another id (resolved to the newest line at or before it, in that chat only), and `/api/unified/status` reports per-network `read_sync` counts (`seen`, `cleared`, `last`: numbers only) so the owner can see native reads arrive. Guards: `tests/test_native_read_sync.py` (clears that room only; later lines stay unread; badge, inbox feed and divider mark; peer receipts never clear; each network's own ghost), LINE `pkg/connector/own_read_test.go` inside the patch. Per-network matrix: `CONNECTORS.md` "Native reads".

## 0.2.0-unified.16.33 (LINE photos load; photos shared from other apps land in the chat's photo tray)

**LINE photos.** Every LINE photo showed "Photo unavailable". The LINE bridge sends a photo as a bare `m.image` (a url and the name `image.jpg`, no `info` block, so no mimetype; its stickers, files, video and audio do carry one). Messenger's picture route decided "is this a picture?" only from the mimetype, so it answered 404 "No preview" for every LINE photo. The event type now decides when the bridge sent no mimetype (`is_picture` in `unified.py`), for the list row (`media.thumb`) and the thumbnail/full routes alike. The decision is made when a photo is shown, not when it was stored, so photos already received start loading too (while their media is still in Matrix). Photos the bridge could not download from LINE never reached Matrix and are not repaired. Guards: `tests/test_incoming_media.py` `LinePhotoTests`.

**Shared photos.** Messenger now tells the Wizard share sheet it takes images as well as text and links. A photo shared to Messenger opens the chosen chat (or asks who to send it to), stages it in the same photo tray as the + picker, paste and drop, and puts any caption in the message box. It never sends by itself and is only marked as received once it is really in the tray; chats that cannot take photos, a full tray, plain files and a locked Messenger leave it waiting. Ported from #8 (written against 16.11) onto the current composer. Guard: `tests/share_image_receive.test.cjs`.

## 0.2.0-unified.16.126

- Add contact on Telegram (issue 399, switch `add-contact`, off by default): with it on, a one-to-one chat with someone who is not your Telegram contact yet shows an Add contact bar under the chat header (also "Add contact on Telegram" in the chat menu and Contact info). One tap adds them as a real Telegram contact under the chat's name (your phone number is not shared) and saves them in Wizard Contacts. Contacts, bots, WhatsApp, Signal and groups show nothing (their bridges can't add contacts). Owner only (no agent tool or capability). The Telegram bridge image moves to main d60d5e0 (`0.2610.0-albums1-pickers1-contacts1`, plumbing/telegram-bridge/contacts.patch). Guards: `tests/test_network_contact.py`, `tests/add_contact_browser.cjs`, `tests/test_switches.py`, `wizardcontacts_test.go`. Images built from main d60d5e0 (PR #438): Messenger `sha-d60d5e09b3e02fcd0dfc67df36302d78cf58be92@sha256:eef915fa842c9077d0b87eab05fac7c29e7afb70426e504f5a7c617c6effbb85`, Telegram bridge `sha-d60d5e09b3e02fcd0dfc67df36302d78cf58be92@sha256:24457b14ea17ea6f09ec145ed3c3ee5646d3b06d1d62f6f0a0a0d878735a259e`.

## 0.2.0-unified.16.125

- New group (issue 397, switch `new-group`, off by default): with it on, New chat (phone) and New message (desktop) offer New group for the connected networks whose bridge can create groups (today WhatsApp and Telegram; read from each bridge's provisioning capabilities, so there is no dead button). Pick the network, two or more people from its contacts and chats, a name (empty = their first names) and an optional photo, then Create: the bridge makes the group on the real network, Messenger joins it, lists it in the Inbox before any message and opens it ready to send. Owner only (no agent tool or capability), and a repeated Create makes one group. Guards: `tests/test_group_create.py`, `tests/new_group_browser.cjs`, `tests/test_switches.py`. Image built from main 2889a0a (PR #436): `sha-2889a0a089e979b2b04feaee83a2f8b4e348ff05@sha256:a2b8e11198428e91416248cfddbc5944889ebd7f89fd4f9eaa95f684c82f22b1`.

## 0.2.0-unified.16.124

- The Telegram-style emoji panel is on for everyone (issue 349): a category bar that jumps to a section and lights the one on screen, a bottom strip with Emoji/GIFs/Stickers and a delete key (hold to keep deleting, the phone keyboard stays down), a keyboard button that swaps back to typing with the caret kept, skin tones on a long press that stick, Recent ranked by use, and on a phone the keyboard's own height. The `telegram-emoji` switch is removed and a stored value for it is ignored. Guards: `tests/telegram_emoji_browser.cjs`, `tests/test_telegram_emoji.cjs`, `tests/test_switches.py`. Image built from main dd05f97 (PR #433): `sha-dd05f973abc7095e8da2bbd3f28fc1364ba3295a@sha256:b46b1964a6eb30998ef8f5ea3e27dd8f2baf05515ac1bef9337356ba6b785746`.

## 0.2.0-unified.16.123


## 0.2.0-unified.16.122

- Background video download is on for everyone (issue 320): the phone downloads videos up to 25 MB (3 per chat, after the photos) from the newest chats while Messenger is open, on Wi-Fi only unless this device chose Always, and the bubble plays the kept copy, so one tap starts it at once. Bigger videos stream on tap; GIFs and stickers are left alone. The `video-prefetch` switch is removed and a stored value for it is ignored. Guard: `tests/video_prefetch_browser.cjs`. Image built from main 3ede32d (PR #429): `sha-3ede32d8db1c4c83949debf21931ab5008c12ede@sha256:25bd89b6191ab115075dc6b6e8f13f0fd59de0d10b6d42516282bd51146545ea`.

## 0.2.0-unified.16.121

- Share files to Messenger is on for everyone (issue 314): Messenger always tells Wizard's share sheet it takes files as well as text, links and photos. A shared file (a PDF, an .md from a chat) opens the chosen chat, or the Send to… picker, with the file as an attachment in the message box, kept in the chat's draft until you tap Send; over 25 MB says it is too big. The `share-files` switch is removed and a stored value for it is ignored. Image built from main fe4a584 (PR #427): `sha-fe4a5846b057178afe2c16992ceea72b7b899ef1@sha256:057308d4f4427243e3c40e253f44ac6fb036c53ae59928a0e914bf00ff292a0c`.

## 0.2.0-unified.16.120

- Unread count on the phone icon is on for everyone (issue 296, with issue 302's private chats): `GET /api/unread` and `POST /api/view/private-seen` always answer (owner only, as before), so the Wizard phone app can show how many chats are unread on the Messenger icon. The `unread-count` switch is removed and a stored value for it is ignored. Image built from main b276376 (PR #425): `sha-b27637688d8b1887d211ea5ddaa7aae1024be28c@sha256:1c460a7c8014eb072ca38834e0fdd79760fa05395011dc77d8de1871b8a9102e`.

## 0.2.0-unified.16.119

- Signal chat names, second round (issue 401): one-to-one chats no longer stay on "Signal conversation". Besides the room name and the joined contact, Messenger now also reads a contact who is only invited, the number in the bridge's topic and the bridge's own contact list (name, else username, else number). It treats the bridge's "Unknown user" and a contact's raw id as stand-ins, not names. Chats that are still stuck are re-read after every start and then every 15 minutes. A one-to-one chat an older version filed as a group moves back. Each chat that is still stuck writes one log line (`messenger: dm-label stuck ...`) that lists which name sources exist and what kind each is, with no names or numbers. Image built from main 738dfb9 (PR #423): `sha-738dfb959258e627d25165782b0ac772695b3041@sha256:fe74572031fbea0c9c521a8265dd85958d90bd5794f8d6e832f4b5c0b33565db`.

## 0.2.0-unified.16.118

- Tap beside a message for its menu, on for everyone (issue 182): James said yes at show-and-tell, so the `row-tap-menu` switch is gone. On a phone, tapping the empty space to the right of someone's photo, video, album or text opens that message's menu (the same one holding it opens); tapping the photo still opens the viewer, and dragging still scrolls. A stored value for the old switch is ignored and cleared. Image built from main 127b1fa (PR #421): `sha-127b1fa3e262383d875d2d01f018f666deb542dd@sha256:8ac412b1b62524760af28afffb20ff7330b21feb55ea0f91043484626e6b3a71`.

## 0.2.0-unified.16.117

- Desktop Inbox row and bottom filter rows (issue 409): on the desktop, QR, Search and Settings stay in Messenger's own Inbox row at every window width (they no longer move into the window title bar, which holds the width buttons), and the filter rows (All / Unread / Medium / Low and the network icons) always sit at the bottom of the chat list, so nothing jumps when the window is resized. The phone keeps its title-bar tools. Image built from main 1416772 (PR #419): `sha-14167729efeaa6abac847cc46dc985e1d67110fd@sha256:ba37cf9059501c2ec1946bf668f38a7a4eebb575e9612cb66ee2cb68dee69539`.

## 0.2.0-unified.16.116

- Received photos always show and open (issue 404): a photo in a format phones can't show (an iPhone HEIC photo that LINE passes on as image.jpg) is turned into a JPEG on the box, and the box makes the thumbnail itself when the homeserver can't. A photo nothing can read says "📷 Photo not available · Tap to try again" in its bubble, and a tap asks the box again instead of opening an empty viewer. The image now carries libheif-examples (heif-convert). Image built from main 5b1fbb4 (PR #417): `sha-5b1fbb479cc4ce797df9c91f97c09b1a2f43865c@sha256:373086717b04b89b7865aba64ae5191f06a41e9945c9839a5ea0bb3407d14475`.

## 0.2.0-unified.16.115

- Messenger opens with Wizard's browser boundary on behind an owner ingress (issue 413): the App Manager's owner edge (wizard-app-manager#1045) and Messenger's own `tools/owner_ingress.py` let the sandboxed window's own page files and media through unsigned, a ticketed photo/video/avatar read no longer needs the owner proof on a trusted Wizard, and the own ingress keeps `X-Messenger-CSRF` so drafts save through it. Image `sha-e709f19bf966197695b67df3fd7c484c3273c36e@sha256:77409c8f9e127c02fbcc209a5703b6bd8657dcf82c565c435ae23c846c6a0632`.

## 0.2.0-unified.16.114

Videos you send go out as real videos (issue 402): a video picked with + → "Photo or video" shows its first frame, a play badge and its length in the tray, sends as a video (with that frame as its thumbnail) on LINE, WhatsApp, Signal, Telegram and the other networks and in Wizard chats, and plays inline in the thread. "File" still sends a video as a file. Image built from main 162407e (PR #412).

## 0.2.0-unified.16.113

Store recipe: pins the image built from main `6a949e9`. Ships #410 (Refs humanitylabs-org/wizard-messenger#401). Signal one-to-one chats are now titled with the contact's name, or their number when they have no Signal profile name, and never "Signal conversation" or the owner's own name. A chat first seen before the bridge had a name for the contact used to keep the stand-in for good, because a number was never allowed to replace it. Both room-naming paths now share one rule (`dm_label`), and a one-time pass after the update retitles chats that are already stuck. Groups are unchanged. Bug fix, no switch. Guard: `tests/test_history_identity.py` SignalDmLabelTests.

## 0.2.0-unified.16.112

Store recipe: pins the image built from main `0f55939`. Ships #407 (Refs humanitylabs-org/wizard-messenger#336): the Unread list no longer changes on its own. Each refresh Wizard sends (focus, coming back, every minute) reloads the whole chat list, and an answer that arrived after the live feed had moved some chats on put their older copies back, so chats, previews, badges and the Unread count stepped back and then forward again, and a chat just read could show as unread for a moment. A reload now keeps the newer copy of every chat the feed or this device changed after the reload was asked, and the box reads the list position before the list. Bug fix, no switch. Guard: `tests/test_list_snapshot.cjs`, `tests/unread_list_steady_browser.cjs`.

## 0.2.0-unified.16.111

Store recipe: pins the image built from main `7b629b9`. Ships #405 (Refs humanitylabs-org/wizard-messenger#284): a sign-in page the network refuses with HTTP 429 ("too many requests", as Instagram does for its login page from some server addresses) no longer leaves the owner on Chrome's "This page isn't working" picture. Messenger closes that sign-in window at once and says in plain words that the network is limiting sign-ins from this Wizard's connection for now, that it is not a problem with the account, and offers Start again (held for 30 seconds so it can't hammer the network) or Username and password. Nothing retries on its own. Bug fix, no switch.

## 0.2.0-unified.16.110

Store recipe: pins the image built from main `b5701f5`. Ships #400 (Refs humanitylabs-org/wizard-messenger#282, #283): a passkey prompt no longer freezes a network's sign-in page. Each sign-in window in Messenger's own Chromium now runs Chromium's WebAuthn test environment (no hidden native passkey window) with an empty key on every transport whose user check always fails, so a passkey request (Facebook's "confirm it's you", Google's "Verifying it's you") ends at once with NotAllowedError, like a person cancelling the prompt; the site then offers its other ways to sign in, and the page keeps taking taps. Nothing is created or signed. Bug fix, no switch. Guard: `tests/test_signin_passkeys.py`.

## 0.2.0-unified.16.109

Store recipe: pins the image built from main `3c033fb`. Ships #396 (Refs humanitylabs-org/wizard-os#634): the Agent chat wakes the owner's agent through the box. When the Wizard offers app wake events (wizard-os spec/APP_WAKE.md, `wizard.app-wake/1`, the Agent Service's switch `wizard/app-wake`), a note, a Sweep tap or an answer wakes every Wizard agent the owner gives Draft-only access, with no Hermes webhook subscription and no `messenger_agent_chat_wake_me` setup; the event carries counts only, never the words. The Agent chat header then reads "Your agent hears about each note within seconds". With the box's switch off (404) the wake is exactly as before. No Messenger switch. Guards: `tests/test_agent_chat.py`.

## 0.2.0-unified.16.108

Store recipe: pins the image built from main `5cd635b`. Ships #393 (Refs humanitylabs-org/wizard-messenger#392, #348): photos are on the phone on mobile data too. Background photo download now runs on any network unless the device chose Wi-Fi only (videos still wait for Wi-Fi), inside the 300 MB cap, and the chat you open goes first; a bubble paints from the phone's kept thumbnail; with "Photos open instantly" on, Wizard's viewer loads the 1600 px screen copy (the phone's when kept) with the on-screen thumbnail as stand-in instead of the original, so no loading wheel waits on a several-MB file; and the box warms the original and screen copy of any photo whose thumbnail the phone asks for. Bug fix, no switch. Guards: `tests/photos_ready_mobile_browser.cjs`, `tests/test_viewer_items.cjs`, `tests/test_unified.py`.

## 0.2.0-unified.16.107

Store recipe: pins the image built from main `58a3ed9`. Ships #390 (Refs humanitylabs-org/wizard-ux#1745): when Forward to Wizard does not send, the toast says why instead of "Sharing unavailable" for every case: Send to Wizard can't open in this window (an older Wizard, or another share still open), couldn't send, or the receipt by name; the selection is always kept. The cause of the failure itself, the Send to Wizard sheet never opening in Messenger opened from its own home-screen icon, is fixed in the Wizard shell (humanitylabs-org/wizard-ux#1770). Bug fix, no switch. Guard: `tests/test_forward_problem.cjs`.

## 0.2.0-unified.16.106

Store recipe: pins the image built from main `7763fb7`. Ships #367 (Refs humanitylabs-org/wizard-messenger#348): a tapped photo is handed to Wizard's shared viewer in the tap itself. The screen copies this phone already downloaded are kept ready in memory (read ahead when a chat shows its photos and on the finger's touch), so there is no wait on the phone's photo cache first; hand-over is 2-3x faster, and Messenger's own full-size view never shows a black first frame. Bug fix, no switch. Guards: `tests/test_ready_copies.cjs`, `tests/photo_tap_instant_browser.cjs`.

## 0.2.0-unified.16.105

Store recipe: pins the image built from main `ba32d74`. Ships #386 (Refs humanitylabs-org/wizard-messenger#379): full-screen videos behind the off-by-default switch `video-fullscreen` ("Videos open full screen"). With it on, one tap on a video opens it full screen on black, already playing with sound, with Messenger's own controls (tap to show or hide: play/pause, scrubber, Close); Back, Esc, Close or a swipe down returns to the chat where it was. GIFs and stickers still loop in the chat; switch off keeps playing in the bubble. Tap to first moving frame is timed as `video_first_frame` with Photo timings on. Guards: `tests/video_fullscreen_browser.cjs`, `tests/test_video_swipe.cjs`, `tests/test_switches.py`.

## 0.2.0-unified.16.104

Store recipe: pins the image built from main `7c0801d`. Ships #384 (Refs humanitylabs-org/wizard-messenger#353): stacked drafts behind the off-by-default switch `stacked-drafts` ("Several drafts in one chat"). With it on, an agent can line up to 5 drafts in one chat (`draft_stack_full` after that); with two or more, the message box stays empty and they wait as stacked bubbles above it, oldest first, each with Send, Edit and Remove. One draft works as before; switch off keeps one draft per chat (`draft_exists`). Also: the phone-notify worker no longer reads the store (CI sqlite segfault in teardown). Guards: `tests/test_stacked_drafts.py`, `tests/test_stacked_drafts.cjs`, `tests/stacked_drafts_browser.cjs`, `tests/test_switches.py`.

## 0.2.0-unified.16.103

Store recipe: pins the image built from main `f09aa90`. Ships #382 (Refs humanitylabs-org/wizard-messenger#368, Refs humanitylabs-org/wizard-messenger#223): the dropped draft wake is removed. The `agent-wake` switch, the `messenger_wake_me` agent tool, `draft_wake.py` and the "Drafts paused" line are gone, and the stored wake list (agents' event-inbox urls and secrets) is deleted on start. Agents keep drafts ready by checking `messenger_chats_needing_draft` as before; the Agent chat wake is unchanged. Guards: `tests/test_draft_watch.py`, `tests/test_agent_chat.py`, `tests/test_switches.py`.

## 0.2.0-unified.16.102

Store recipe: pins the image built from main `06b718b`. Ships #380 (Refs humanitylabs-org/wizard-messenger#343): received videos start sooner. The box keeps a received MP4/MOV with its index (moov) in front, moved once on arrival with no re-encode, so the player streams from the first bytes; on Wi-Fi or wired, a video bubble near the screen buffers its first seconds before the tap. Guards: `tests/test_video_faststart.py`, `tests/test_video_preload.cjs`, `tests/video_stream_start_browser.cjs`.

## 0.2.0-unified.16.101

Store recipe: pins the image built from main `7528425`. Ships #377 (Refs humanitylabs-org/wizard-messenger#342): Agent levels in Connected accounts is on for everyone; `GET/POST /api/agent-levels` always answers (owner only, as before), so Connected accounts' Agent access screen always lists Messenger's chat accounts and each agent's Messenger level, and the `connected-accounts-levels` switch is removed. Guards: `tests/test_agent_levels_route.py`, `tests/test_switches.py`.

## 0.2.0-unified.16.100

Store recipe: pins the image built from main `d2e35b5`. Ships #375 (Refs humanitylabs-org/wizard-messenger#308): Messages on your phone is on for everyone; new incoming messages and urgent Agent chat pings always go to the Notifications app, and the `phone-notifications` switch is removed. Guards: `tests/test_phone_notify.py`, `tests/test_switches.py`, `tests/phone_notify_browser.cjs`.

## 0.2.0-unified.16.99

Store recipe: pins the image built from main `246df33`. Ships #373 (Refs humanitylabs-org/wizard-messenger#291): the Hide/Show Agent and Reports button beside My QR codes is on for everyone; the `agent-rows-toggle` switch is removed. Guards: `tests/test_switches.py`, `tests/agent_rows_toggle_browser.cjs`.

## 0.2.0-unified.16.98

Store recipe: pins the image built from main `95e1620`. Ships #371 (Refs humanitylabs-org/wizard-messenger#276): Notifications in Reports is on for everyone; the `reports-notifications` switch is removed. Also fixes the 16.97 image pin, which had a doubled `sha256:` in its digest. Guards: `tests/test_agent_chat.py`, `tests/test_switches.py`, `tests/reports_notifications_browser.cjs`.

## 0.2.0-unified.16.97

Store recipe: pins the image built from main `7b2ba40`. Ships #369 (Refs #201): Draft ready from the chat list is on for everyone (switch `list-draft-ready` removed). Holding or right-clicking a chat offers Agent keeps a draft ready / Stop keeping a draft ready, and an open chat always shows the one-tap Drafts pill next to Catch me up.

## 0.2.0-unified.16.96 (Saved photos keep their file name for everyone)

Store recipe: pins the image built from main `8b37f67`. Ships #365 (Refs humanitylabs-org/wizard-messenger#337): the `photo-file-names` switch is removed (approved), so Save on a photo or video in Wizard's media viewer or a message's menu always keeps the photo's own file name, else a dated name like "Messenger photo 2026-11-20 14.03.jpg", never the sender's name. Guards: `tests/test_saved_media_name.cjs`, `tests/test_switches.py`.

## 0.2.0-unified.16.95 (Agent chat always shows your agent's name)

Store recipe: pins the image built from main `4356903`. Ships #363 (Refs humanitylabs-org/wizard-messenger#277): the `agent-chat-name` switch is removed (approved), so the pinned Agent chat always shows your agent's own name and hat picture in its colour ("Agent" when no agent is known). Guards: `tests/test_agent_chat_name.cjs`, `tests/agent_chat_name_browser.cjs`.

## 0.2.0-unified.16.94 (Draft photos open full size)

Store recipe: pins the image built from main `3236013`. Ships #360 (Refs humanitylabs-org/wizard-messenger#354), a bug fix with no switch: tapping a photo staged in the composer (picked, pasted, shared in or restored from a saved draft) opens it full size in Wizard's media viewer (pinch to zoom, swipe through the draft's photos), or Messenger's own full-size view when Wizard's viewer is not around; Remove still only removes. A photo still sending also opens from the phone's own copy. Guards: `tests/test_open_media.cjs`, `tests/draft_photo_open_browser.cjs`.

## 0.2.0-unified.16.93 (Messenger opens faster)

Store recipe: pins the image built from main `de25932`. Ships #358 (Refs humanitylabs-org/wizard-messenger#356), a bug fix with no switch: private (Marmot) chats no longer ask the messaging daemon for each chat's members on every list, read and send (they are kept and refreshed in the background), reads run side by side instead of queueing behind one engine lock (writes and the daemon restart still run alone), and the phone icon's private unread count comes from a snapshot of each chat's newest message, so asking for it makes no daemon call. Guards: `tests/test_engine_read_cache.py`, `tests/test_unread_count.py`, `tests/test_engine_memory_guard.py`.

## 0.2.0-unified.16.92 (Transcripts in paragraphs for everyone)

Store recipe: pins the image built from main `3c0a53b`. Ships #355 (Refs humanitylabs-org/wizard-messenger#248): the `transcript-paragraphs` switch is removed, so Transcribe on a voice note always gives the saved transcript paragraph breaks, punctuation and capitals (the raw text is saved when the words would change or the call fails). A stored value for the old switch is ignored. Guards: `tests/test_unified.py`, `tests/test_switches.py`, `tests/transcript_paragraphs_browser.cjs`.

## 0.2.0-unified.16.91 (Emoji panel like Telegram, switch off)

Store recipe: pins the image built from main `6eca887`. Ships #350 (Refs humanitylabs-org/wizard-messenger#349), behind switch `telegram-emoji` (off by default): the emoji panel gets a category bar that jumps to a section and lights the one on screen, a delete key in a bottom strip (hold to repeat, the phone keyboard stays down), a keyboard button that swaps the panel for the keyboard and back with the caret kept, skin tones on a long press (or right-click) that stick per emoji and show in Recent, a Recent of about three rows ranked by use, the phone keyboard's height on a phone, tabs in the bottom strip with a sideways swipe between them, and lazy section painting. Guards: `tests/test_telegram_emoji.cjs`, `tests/telegram_emoji_browser.cjs`, `tests/test_switches.py`.

## 0.2.0-unified.16.90 (Android Back from a chat lands on the chat list)

Store recipe: pins the image built from main `748085b`. Ships #346 (Refs humanitylabs-org/wizard-messenger#341), a bug fix switched on: on a phone, opening a chat while a private Wizard chat is open now closes the Wizard chat (it stayed on screen over the chat being opened), and the Wizard chats view with nothing of its own open answers Back by showing the chat list instead of handing Back to the Wizard (Home). Guard: `tests/android_back_thread_browser.cjs`.

## 0.2.0-unified.16.89 (Connected accounts can show and set agent levels, switch off)

Store recipe: pins the image built from main `693be81`. Ships #344 (Refs humanitylabs-org/wizard-messenger#342), behind switch `connected-accounts-levels` (off by default): an owner-only route `GET/POST /api/agent-levels` lets Connected accounts' Agent access screen list Messenger's connected chat accounts (names only) and show and change each Wizard agent's Messenger level. The level stays in Messenger's one store (the Settings > Agents row), so a change on either side shows on the other. Guards: `tests/test_agent_levels_route.py`, `tests/test_switches.py`.

## 0.2.0-unified.16.88 (saved photos keep their file name, switch off)

Store recipe: pins the image built from main `9d14a4e`. Ships #338 (Refs humanitylabs-org/wizard-messenger#337), behind switch `photo-file-names` (off by default): Save on a photo or video in Wizard's media viewer (and Save in the message menu) names the file after the photo, its own file name when the sender's app sent a real one, else `Messenger photo 2026-11-20 14.03.jpg`, instead of after the sender (`You.jpg`). The box keeps an incoming photo's file name as `media.source_name`. Guards: `tests/test_saved_media_name.cjs`, `tests/test_unified.py`.

## 0.2.0-unified.16.87 (agent inbox door: no lost pings, no double work, switch off)

Store recipe: pins the image built from main `62dfca8`. Ships #334 (Refs humanitylabs-org/wizard-messenger#325), still behind switch `agent-inbox-door` (off by default): urgent pings from the box are acked only after they are stored in the Agent chat (`GET .../pings?keep=1` + `POST .../pings {ack}`, wizard-agent-service#573), a note whose capture already went out is never handed to Messenger's own agent on a failed probe (it is sent again with the same item id), and the Yes to all label is centred. Guards: `tests/test_agent_inbox_door.py`, `tests/agent_inbox_door_browser.cjs`.

## 0.2.0-unified.16.86 (a restart shows plain words)

Store recipe: pins the image built from main `bdc6609`. Ships #332 (Refs humanitylabs-org/wizard-messenger#326), a bug fix, on for everyone: while Messenger restarts (every app update), the red notice line and toasts no longer show the raw code `server_restarting`. A chat or action the owner opens during the restart says "Messenger is restarting. Try again in a moment.", background refreshes stay quiet and retry, and the line clears by itself once Messenger answers again. Guards: `tests/test_restart_words.cjs`, `tests/restart_notice_browser.cjs`.

## 0.2.0-unified.16.85 (the Agent chat as a door to your agent inbox, switch off)

Store recipe: pins the image built from main `65045f8`. Ships #330 (Refs humanitylabs-org/wizard-messenger#325), a feature behind the off-by-default switch `agent-inbox-door` (Agent chat through your agent inbox). With it on and the box's agent inbox on (wizard-agent-service `wizard/agent-inbox`, app doors from issue 569), each Agent chat note goes to the box's inbox once as a background task (it gets its tick when the box has the record), Sweep shows the box's capped card (Waiting with up to 4 answer buttons, Open to confirm, Done, the counts, Yes to all when allowed) and answers go to the box, so Daily and Messenger show the same items. Urgent alerts arrive as one-line pings. The messenger service gets `MESSENGER_AGENT_INBOX_TOKEN` (Messenger's own app token, handed over by the App Manager, wizard-app-manager#804) and `MESSENGER_AGENT_SERVICE`. Without a token, with the inbox off, or with the switch off, the Agent chat works as before. Guards: `tests/test_agent_inbox_door.py`, `tests/test_agent_inbox_door_view.cjs`, `tests/agent_inbox_door_browser.cjs`.

## 0.2.0-unified.16.84 (open chat stays highlighted in Search)

Search's Chats section (Search finds chats by name, shipped in 16.79) now keeps the open chat highlighted on a wide window when the results redraw, and marks private chats too, like the Inbox row. Guard: `tests/search_chats_browser.cjs`. Issue 321, PR 328.

## 0.2.0-unified.16.83 (videos download ahead of time, switch off by default)

New switch Background video download (`video-prefetch`, off by default). With it on, the phone also downloads videos up to 25 MB from the newest messages of the newest chats (three per chat, after every photo), on Wi-Fi only unless Always is chosen for the background download, and the chat's bubble plays the kept copy, so one tap starts it at once. Bigger videos stream on tap; GIFs and stickers are not downloaded and still loop on their own. On cellular with Wi-Fi only, or on a phone that can't tell its network, nothing downloads. Guard: `tests/video_prefetch_browser.cjs`. Issue 320, PR 324.

## 0.2.0-unified.16.82 (one tap plays a video)

Tapping a received video used to open Wizard's viewer, a second screen whose plain player waited for another tap on play. Now one tap plays the video right in the chat, with sound; tap again to pause, and the corner button goes full screen. One video plays at a time and it pauses when scrolled away or when the chat is left. GIFs and stickers still loop on their own, muted. Downloading videos ahead of time is a separate feature (issue 320). Issue 319, PR 322. Since issue 379 is on for everyone (its `video-fullscreen` switch is gone), one tap opens the video full screen instead, playing with sound; the in-bubble player and its corner button are gone. Guard: `tests/video_fullscreen_browser.cjs`.

## 0.2.0-unified.16.81 (Create address works in the Mac window)

In the Mac window, Create address and every other change in Messenger were refused, and the screen said "Couldn't connect. Try again when your Wizard is reachable." The window's proxy shows the app another address than the page has (until try-wizard 119 reaches the Mac), and Messenger refused that mix. Messenger now also accepts a change the browser itself marks as coming from the same page (Sec-Fetch-Site: same-origin); the session and its CSRF token still guard it. Error lines now say what went wrong instead of always blaming the Wizard's connection. Guards: `tests/test_proxied_origin.py`, `tests/test_setup_error_words.cjs`. Issue 288, PR 317.

## 0.2.0-unified.16.80 (share a file to Messenger, switch off by default)

Store recipe: pins the image built from main `022ba04`. Ships #315 (Refs humanitylabs-org/wizard-messenger#314): with the new switch `share-files` on, Messenger tells Wizard's share sheet it also takes files (not only text, links and photos). A file shared from another Wizard app (an `.md` from a chat, a PDF) opens the chosen chat, or the Send to… picker, with the file as an attachment chip in the composer and in the chat's draft, exactly like one added with +; the owner taps Send. Over 25 MB says "too big"; a chat whose network can't carry files says so. Off: unchanged. Guards: `tests/share_image_receive.test.cjs`, `tests/share_file_receive_browser.cjs`.

## 0.2.0-unified.16.79 (search finds chats by name)

Store recipe: pins the image built from main `278f555`. Ships #311 (Miguel: typing a person's name in Search only found message text): Search is one field, "Search chats and messages". A Chats section comes first, drawn at once from the loaded chat list: chats and groups whose name, pre-rename name or merged account label contains the query (case- and accent-insensitive, every folder including Medium and Low), at most 5 with "Show all". The existing Messages results and paging follow. A chat result opens like its Inbox row (split pane on desktop, Back returns to the results); Enter opens the first result. No switch. Guard: `tests/search_chats_browser.cjs`.

## 0.2.0-unified.16.78 (messages on your phone, switch off by default)

Store recipe: pins the image built from main `b439b0a`. Ships #309 (Refs humanitylabs-org/wizard-messenger#308): with the new switch `phone-notifications` on, each new incoming message (and each urgent Agent chat ping, at high priority) is posted to the Notifications app tagged `app:messenger`, with the chat name, the start of the message and a link to the chat (`#chat=<id>`), so the Wizard phone app (wizard-ux `wizard/phone-app-notifications`) shows it as a Messenger notification. Muted, Medium and Low priority chats, WhatsApp Status and backlogs stay quiet. wizard.md now uses the `notifications` slot. Guards: `tests/test_phone_notify.py`, `tests/phone_notify_browser.cjs`.

## 0.2.0-unified.16.77 (voice-note notice no longer stays under the composer)

Store recipe: pins the image built from main `c667ad8`. Ships #306 (Refs humanitylabs-org/wizard-ux#1503): sending a message with no recording open clears any voice-note notice still under the composer, and a storage warning that arrives after its take closed is ignored. Bug fix, no switch. Guard: `tests/voice_live_notice_browser.cjs`.

## 0.2.0-unified.16.76 (private chats in the phone icon count, switch off by default)

Store recipe: pins the image built from main `bebf2e9`. Ships #304 (Refs humanitylabs-org/wizard-messenger#302): with the switch `unread-count` on, `GET /api/unread` also counts Messenger's own private chats whose newest message was received and not seen. The view hands the box only a seen message id and a quiet flag (muted, Medium or Low) per private chat through `POST /api/view/private-seen`; a locked engine keeps the last count. Response keys unchanged. Guards: `tests/test_unread_count.py`, `tests/test_view.cjs`.

## 0.2.0-unified.16.75 (unread count for the phone icon, switch off by default)

Store recipe: pins the image built from main `27e762e`. Ships #301 (Refs humanitylabs-org/wizard-messenger#296): new read-only `GET /api/unread` gives `{"unread_total": N}`, the number of chats and groups with an unread incoming message (box-side read mark; muted, Medium and Low priority never count), so the Wizard phone app can draw a count on the Messenger home-screen icon. A number only. Behind the new switch `unread-count` (off: 404). Private Messenger chats are humanitylabs-org/wizard-messenger#302. Guards: `tests/test_unread_count.py`.

## 0.2.0-unified.16.74 (the Agent chat is on for everyone)

Store recipe: pins the image built from main `f20a687`. Ships #299 (Refs humanitylabs-org/wizard-messenger#265): the Agent chat was approved, so its switch `agent-chat` is gone and it is on for every owner. The pinned Agent and Reports chats, notes with a tick, Sweep with one-tap answers, urgent pings, photo and voice notes and agent wake (#266) need no switch any more, and the `messenger_agent_chat_*` tools are always offered to agents. A stored value for the old switch is ignored and dropped. Notifications in Reports and the Hide Agent and Reports button keep their own switches. Guards: `tests/test_agent_chat.py`, `tests/agent_chat_browser.cjs`.

## 0.2.0-unified.16.73 (the emoji panel stays open for several emoji)

Store recipe: pins the image built from main `8c3267d`. Ships #295 (Refs humanitylabs-org/wizard-messenger#294), a bug fix with no switch: the composer's Emoji panel stays open while several emoji are picked in a row. On a phone a pick never brings the keyboard up (also on phones that report a fine pointer), and focus coming back to the text box without a tap no longer closes the panel. The smiley, a tap outside, a tap in the text box and sending still close it. Guard: `tests/emoji_stays_open_browser.cjs`.

## 0.2.0-unified.16.72 (a button to hide the pinned Agent and Reports chats)

Store recipe: pins the image built from main `98614c1`. Ships #292 (Refs humanitylabs-org/wizard-messenger#291), a feature behind the off-by-default switch `agent-rows-toggle` (Hide Agent and Reports button): a button right beside My QR codes (on a phone inside Wizard, a title-bar button after QR) hides the pinned Agent and Reports chats from the list, and a second tap shows them again. It shows only while Agent chat or Notifications in Reports is on, and the choice is remembered on the device. Guard: `tests/agent_rows_toggle_browser.cjs`.

## 0.2.0-unified.16.71 (creating an address while the chat relays are out of reach)

Store recipe: pins the image built from main `4d26372`. Ships #289 (Refs humanitylabs-org/wizard-messenger#288), a bug fix with no switch: creating a Messenger address no longer fails with "Couldn't connect" when the Wizard can't reach the chat relays at that moment. The address made on the Wizard is kept, setup finishes, and its keys are published as soon as the relays answer (also on the next unlock of a Wizard where an earlier try broke off). Try again after such a break now opens Messenger with the same passphrase. Guard: `tests/test_engine_offline_setup.py`.

## 0.2.0-unified.16.70 (attach menu on +)

Store recipe: pins the image built from main `a55803d`. Ships #286 (Refs humanitylabs-org/wizard-messenger#285), a bug fix with no switch: + in a chat's composer (and in the Agent chat) opens an attach menu like Telegram's paperclip, with Camera (touch screens only), Photo or video, and File (Agent chat: Camera, Photo, Voice note file), instead of jumping straight to the phone's photo gallery. Guards: `tests/test_attach_menu.cjs`, `tests/attach_menu_browser.cjs`.

## 0.2.0-unified.16.69 (Agent chat with your agent's name, behind a switch)

Store recipe: pins the image built from main `66f0a47`. Ships #280 (Refs humanitylabs-org/wizard-messenger#277) behind the off-by-default switch `agent-chat-name` (Agent chat with your agent's name): the pinned Agent chat shows the owner's agent's own name (for example Oscar) and its sigil, the Wizard hat mark in that agent's colour, instead of the word Agent. The agent is the one with Draft-only access in Settings > Agents (the main one if several; with none, the only agent, else the main agent); name, privacy and colour come from the Agent Service's agent list. "Agent" stays when no agent is known. Needs `agent-chat` on to show. Guards: `tests/test_agent_chat_name.cjs`, `tests/agent_chat_name_browser.cjs`.

## 0.2.0-unified.16.68 (Notifications in Reports, behind a switch)

Store recipe: pins the image built from main `9c9e401`. Ships #278 (Refs humanitylabs-org/wizard-messenger#276) behind the off-by-default switch `reports-notifications` (Notifications in Reports): the pinned Reports chat also shows a copy of every notification from the Notifications app (title, text, link), mixed with the agent's reports by time, newest at the bottom. Read-only; nothing changes in Notifications. The switch works on its own (Reports is pinned without the Agent chat). Guards: `tests/test_agent_chat_view.cjs`, `tests/test_agent_chat.py`, `tests/reports_notifications_browser.cjs`.

## 0.2.0-unified.16.67 (A stalled voice note shows Retry instead of staying on the clock)

Store recipe: pins the image built from main `4781577`. Ships #274 (Refs humanitylabs-org/wizard-messenger#273), a bug fix that is on for everyone: saving a voice note's original on the box and converting plus uploading it each get a deadline sized for a long take on a slow phone link (1 minute, plus 1 s per 64 KB, plus half the take's length; at most 10 minutes). When it passes, the stalled request is aborted, the bubble shows Retry, and later messages to the same person are sent instead of waiting behind it. Guard: `tests/test_voice_send_deadline.cjs`.

## 0.2.0-unified.16.66 (Agent chat opens like any other chat, behind a switch)

Store recipe: pins the image built from main `e2949df`. Ships #271 (Refs humanitylabs-org/wizard-messenger#265), off by default behind the switch `agent-chat`: the Agent chat and a separate Reports chat are pinned on top of Chats and open in the normal chat pane (header, bubbles, composer) instead of a sheet. The chat's first bubble says how it works, and the header says whether an agent listens.

## 0.2.0-unified.16.65 (Agent chat: photo and voice notes, and waking the agent, behind a switch)

Store recipe: pins the image built from main `d63864e`. Ships #269 (Refs humanitylabs-org/wizard-messenger#266), off by default behind the same switch `agent-chat`: the Agent chat takes a photo or a voice note as a note (kept on the box; Wizard's transcript is kept when there is one), and agents fetch it with `messenger_agent_chat_attachment`. An agent that calls `messenger_agent_chat_wake_me` is woken within seconds of a note, a Sweep tap or a button answer (a signed event with counts only, never words), so it needs no schedule.

## 0.2.0-unified.16.64 (Agent chat, behind a switch)

Store recipe: pins the image built from main `9779ba8`. Ships #267 (Refs humanitylabs-org/wizard-messenger#265), off by default behind switch `agent-chat`: a pinned Agent chat on top of Chats. Notes there are notes to self (the agent ticks them, never replies), Sweep asks the agent for one list of what needs the owner with one-tap answers, an urgent ping is one line that counts on the badge, and longer write-ups sit under Reports. Agents use the new `messenger_agent_chat_*` MCP tools while the switch is on.

## 0.2.0-unified.16.63 (Voice note storage warning no longer sticks)

Store recipe: pins the image built from main `bf28e62`. Ships #263 (Refs humanitylabs-org/wizard-messenger#262): a warning about the voice note being recorded (on-device saving failed, microphone stalled) now goes away when that recording is sent or discarded, instead of staying under the empty message box.

## 0.2.0-unified.16.62 (Try new features shows in Settings)

Store recipe: pins the image built from main `9ba03e7`. Ships #259 (Refs humanitylabs-org/wizard-os#627): the box now serves `wizard-try-features.js`, so the standard Try new features section at the bottom of Settings loads instead of staying hidden (the file used to get a 401 JSON answer from the API).

## 0.2.0-unified.16.61 (Agents read documents is on for everyone)

Store recipe: pins the image built from main `4249500`. Ships #258 (Refs #245): the approved switch **Agents read documents** (`agent-documents`) is removed, so `messenger_get_attachment` always returns a received PDF, Word file or other document up to 10 MB as the file itself (an MCP embedded resource) plus the text of PDFs and .docx files, for agents with Read-only or higher. Larger files still return details only. A stored value for the old switch is dropped.

## 0.2.0-unified.16.60 (Translate on your Wizard is on for everyone)

Store recipe: pins the image built from main `bd4b28a`. Ships #256 (Refs #209): the approved switch **Translate on your Wizard** (`box-translate`) is removed, so auto-translate, the send preview and a tapped Translate the browser can't do itself always use the translator that runs on the box (Argos models, downloaded once per language on first use), on every phone and browser. No message text goes to Tinfoil for translation any more; Catch me up and transcript formatting still use Tinfoil. A stored value for the old switch is dropped.

## 0.2.0-unified.16.59 (Auto-translate on this device is on for everyone)

Store recipe: pins the image built from main `8a0c831`. Ships #254 (Refs #204): the approved switch **Auto-translate on this device** (`device-auto-translate`) is removed, so in an auto-translate chat a browser with a built-in translator (Chrome on a computer) always translates incoming messages and the reply's send preview itself, and Tinfoil only translates what the browser can't or where it has none (Safari, Firefox, phones). A stored value for the old switch is dropped.

## 0.2.0-unified.16.58 (Translate uses the Wizard Tinfoil app)

Store recipe: pins the image built from main `bd8abe4`. Ships #252 (Refs #251), a bug fix, on for everyone: without an install-form `TINFOIL_API_KEY`, Translate, auto-translate, the send preview, Catch me up and transcript formatting now go through the connected Wizard Tinfoil app (a Messenger-only box token the owner's page gets from Tinfoil, kept 0600 in `unified/tinfoil-link.json`), instead of answering "Tinfoil not configured". With Tinfoil not connected the notice says so and offers Open Tinfoil. `wizard.md` now `uses: [contacts, tinfoil-api-key]`.

## 0.2.0-unified.16.57 (Transcripts in paragraphs, switch off)

Store recipe: pins the image built from main `a5f7674`. Ships #249 (Refs #248): new switch **Transcripts in paragraphs** (`transcript-paragraphs`, off by default). While it is on, Transcribe on a voice note sends the raw transcript through one Tinfoil formatting call (the private worker's Catch me up route) that adds paragraph breaks, punctuation and capitals. The result is kept only if its words are exactly the raw transcript's; otherwise, or on any error, the raw transcript is saved. A success is cached, so Retry never calls the model twice. Transcripts already saved stay as they are.

## 0.2.0-unified.16.56 (Agents read documents, switch off)

Store recipe: pins the image built from main `19c7a48`. Ships #246 (Refs #245): new switch **Agents read documents** (`agent-documents`, off by default). While it is on, `messenger_get_attachment` returns a received PDF, Word file or other document up to 10 MB as the file itself (an MCP embedded resource) plus the text of PDFs and .docx files, so an agent can read a contract and attach a filled copy to a draft. The image adds `python3-pypdf`.

## 0.2.0-unified.16.55 (Standard Try new features is on for everyone)

Store recipe: pins the image built from main `2386a9e`. Ships #243 (Refs #217): the approved switch **Standard Try new features** (`kit-try-features`) is removed, so Try new features at the bottom of Settings is always the shared Wizard section (On/Off and thumbs up / down per feature, kept on the box). Messenger's own older section is gone and a stored value is ignored.

## 0.2.0-unified.16.54 (Clean Settings is on for everyone)

Store recipe: pins the image built from main `27f2e44`. Ships #241 (Refs #202): the approved switch **Clean Settings** (`clean-settings`) is removed, so Settings is always Accounts, Agent access (with the drafts line), the one Agent drafts choice, then Try new features at the bottom. Inbox view and Suggested merges are always in the chat list's ⋯ menu and the Catch me up model is under the summary. The old Settings rows are gone and a stored value is ignored.

## 0.2.0-unified.16.53 (Translate on this device is on for everyone)

Store recipe: pins the image built from main `2c2fd1f`. Ships #239 (Refs #199): the approved switch **Translate on this device** (`on-device-translate`) is removed, so a tapped Translate always uses the browser's own built-in translator first and Tinfoil only where the browser has none. Its Settings row is gone and a stored value is ignored.

## 0.2.0-unified.16.52 (Drafts toggle at the top of an open chat)

Store recipe: pins the image built from main `8d3c31c`. Ships #237 (Refs #201): with the switch **Draft ready from the chat list** (`list-draft-ready`) on, an open chat shows a one-tap **Drafts** pill next to Catch me up (filled dot = your agent keeps a draft ready there), and the chat's ⋯ menu drops the old item. The chat list's hold / right-click item stays. Switch off, nothing changes.

## 0.2.0-unified.16.51 (Messenger reports its real version)

Store recipe: pins the image built from main `89f25da`. Ships #235 (Refs #234): `/healthz` and MCP `serverInfo` now report the installed version, set by this recipe as `MESSENGER_VERSION` next to config.json and wizard.md (before, they always said 16.35). A test fails CI when the three disagree.

## 0.2.0-unified.16.50 (Reading a chat can clear the chat app's Android notification)

Store recipe: pins the image built from main `66b5c32`. Ships #231 (Refs humanitylabs-org/wizard-ux#1276): when a bridged chat (LINE, WhatsApp, Telegram...) is marked read, Messenger tells Wizard its network and names through `WizardApp.notifications.chatRead`. With the Wizard switch `wizard/clear-chat-notifications` on and Android's Notification access given, the WizardOS Android app clears that app's own notification from the tray. With the switch off the call does nothing.

## 0.2.0-unified.16.49 (No stuck pending copy after sending a file with a caption)

Store recipe: pins the image built from main `a34a68a`. Ships #230 (Refs #228): a file sent with a caption (for example a PDF in a WhatsApp chat) shows as the file and the text, both sent, with no third copy stuck on the pending clock. The send's answer now also clears its pending bubble when live sync showed the sent message first. Bug fix, no switch.

## 0.2.0-unified.16.48 (Messenger wakes your agent for drafts, behind a switch)

Store recipe: pins the image built from main `3d57d16`. Ships #227 (Refs #223), switch `agent-wake` (off by default): when someone writes in a chat with drafts on, Messenger waits about 20 s and wakes the owner's agents that have Draft-only access and asked to be woken (MCP tool `messenger_wake_me`, a signed Hermes webhook event with only the chat id), so no agent needs a schedule. A chat where no agent could be woken shows "Drafts paused". The messenger service also gets `host.docker.internal` so an agent can name its event inbox on the Wizard.

## 0.2.0-unified.16.47 (Contact sheet shows the profile picture)

Store recipe: pins the image built from main `2eedd66`. Ships #225 (Refs #219): tapping a chat's header opens the Contact sheet with the person's real profile picture in the large circle, the same one the chat list and header show. People without a picture still show their initials. Bug fix, no switch.

## 0.2.0-unified.16.46 (a discarded agent draft stays discarded)

Store recipe: pins the image built from main `7693978`. Ships #222 (Refs #220): in a chat where the agent keeps a draft ready, discarding its draft (or sending it) now counts as the owner's answer, so the agent no longer drafts the same chat again at its next check. It drafts there again only after a new incoming message. Bug fix, no switch.

## 0.2.0-unified.16.45 (standard Try new features section, off by default)

Store recipe: pins the image built from main `563fdec`. Ships #218 (Refs #217): with the new switch `kit-try-features` on, Messenger's Settings ends with the shared Wizard "Try new features" section (the wizard-os kit component, `static/wizard-try-features.js`): one row per feature switch with On/Off and thumbs up / down, kept on the box. Each switch in the `wizard.app-switches/1` listing now also carries `tried` and `vote`, and the switches path takes `{id, vote}`. Off: Settings is unchanged.

## 0.2.0-unified.16.44 (fresh install opens into Create address on every Wizard)

Store recipe: pins the image built from main `74b0523`. Ships #215 (Refs #214): a fresh Messenger on a Wizard without the platform owner proof no longer asks for a setup link nothing can make; it opens straight into Create address (with a passphrase there), as trusted installs already did. Boxes whose operator provisions setup links keep them. Bug fix, no switch.

## 0.2.0-unified.16.43 (Translate on your Wizard, off by default)

Store recipe: pins the image built from main `6966f9c`. Ships #212 (Translate on your Wizard, `box-translate`, Refs #209: auto-translate, the send preview and Translate under a message use a translator that runs on the box itself (Argos models on CTranslate2, downloaded once per language on first use into `data/translation-models`), so no text goes to Tinfoil on any phone or browser). The translation worker's memory limit goes from 256m to 768m. The new switch is off until the owner turns it on from the Tracker.

## 0.2.0-unified.16.42 (Auto-translate on this device, off by default)

Store recipe: pins the image built from main `93c39b1`. Ships #210 (Auto-translate on this device, `device-auto-translate`, Refs #204: in an auto-translate chat, a browser with a built-in translator translates incoming messages to English and the reply's send preview itself, so nothing goes to Tinfoil; other browsers use Tinfoil as before). The new switch is off until the owner turns it on from the Tracker.

## 0.2.0-unified.16.41 (Clean Settings, off by default)

Store recipe: pins the image built from main `f7c55f4`. Ships #207 (Clean Settings, `clean-settings`, Refs #202: Settings shows only Accounts, Agent access and one Agent drafts choice; every test switch moves to Try new features at the bottom with thumbs up / down; Inbox view and Suggested merges move to the chat list's ⋯ menu; the Catch me up model moves to the Catch me up sheet). The new switch is off until the owner turns it on from the Tracker.

## 0.2.0-unified.16.40 (Draft ready from the chat list, off by default)

Store recipe: pins the image built from main `1cef86a`. Ships #205 (Draft ready from the chat list, `list-draft-ready`, Refs #201: holding or right-clicking a chat offers Agent keeps a draft ready / Stop keeping a draft ready). The new switch is off until the owner turns it on from the Tracker.

## 0.2.0-unified.16.39 (Translate on this device, off by default)

Store recipe: pins the image built from main `dcb1f41`. Ships #200 (Translate on this device, `on-device-translate`, Refs #199: a tapped Translate uses the browser's built-in translator, falling back to Tinfoil) and the switch removals #196 (drafts to new contacts, Refs #176), #197 (agent keeps drafts ready, Refs #178) and #198 (LINE photo groups, Refs #188), which are now on for everyone. The new switch is off until the owner turns it on from the Tracker.

## 0.2.0-unified.16.38 (draft and LINE switches ship; all off by default)

Store recipe: pins the image built from main `9f56aae` and the LINE bridge built from `b1c5812`. Ships #177 (drafts to new contacts, `new-contact-drafts`, Refs #176), #179 (agent keeps drafts ready, `agent-drafts`, Refs #178), #183 (`row-tap-menu`), #189/#190 (LINE photo albums both ways, `line-photo-groups`, Refs #187 #188) and the fixes #181 #185 #191 #192 #193 #194. Every new switch is off until the owner turns it on from the Tracker.

## 0.2.0-unified.16.37 (unlock fix)

Store recipe: pins the image built from main `8cafa04` (#174). A Messenger whose Wizard holds no remembered key (restart, `trusted-owner-unlock.json` missing or unreadable) now shows the unlock card once instead of sitting on "Opening your messages…"; unlocking remembers this Wizard again. Refs #162 #164.

## 0.2.0-unified.16.36 (photo-speed switches ship; all off by default)

Store recipe only: pins the image built from main `2590ec2`, which carries the photo-speed work from #163 (photos fetched on the box as they arrive, `photo-warm`), #165 (view-size copies and a thumbnail-first viewer, `photo-instant`), #167 (background photo download on the phone, `photo-prefetch`), #169 (per-stage photo timings in Settings, `photo-timings`) and #171 (ready placeholder in Wizard's viewer, `viewer-placeholder`), plus #172 (Drafts at top always on). Every photo switch is off until the owner turns it on from the Tracker. The version strings inside the image still read 16.35; the recipe version is the one the App Manager compares.

## 0.2.0-unified.16.35 (feature switches flip from the Tracker in any browser)

Messenger declares its feature switches in `wizard.md` (`switches:`), so the App Manager lists them in the box's one switch catalog next to the WizardOS core ones. With Wizard owner access on, the platform's signed owner proof alone lets the owner read and flip a switch at `/api/view/switches`: no Messenger session or unlock is needed, so the App Manager flips Drafts at top server-side when the owner taps Try it on the Tracker card, from any browser or device. Bearers and agent keys are still refused; the write still needs the box's Origin and `X-Wizard-Switch: 1`.

## 0.2.0-unified.16.34 (signing in to a network uses a normal browser, with a Paste step)

Connecting a network (Instagram, Facebook, Slack, X, LinkedIn and the others that sign in on the site itself) now opens the real site in Messenger's own normal Chromium instead of the shared Wizard Browser's stripped-down engine. The browser is a new `signin-browser` service in Messenger's recipe, using the Browser app's engine image (real Chromium on a virtual display). It sits on an internal lane that only Messenger can reach and has its own outbound network, so agents and other apps never get to it, and Messenger no longer needs the Browser app installed (`uses: []`). Each sign-in is a throw-away window: when it ends, finishes or is cancelled, its cookies are cleared and the window is destroyed. The window presents a plain desktop browser (no phone-touch emulation paired with a desktop identity, which is what sites flag as a bot).

The live view gets a **Paste** button next to Back, Tab and Enter: one tap puts what you copied (a code, an email, a link) into the field you have selected. If the phone will not hand over the clipboard, the box above still takes a long-press Paste.
