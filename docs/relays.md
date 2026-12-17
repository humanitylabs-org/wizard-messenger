# Relays for Wizard-to-Wizard chats (issue 884)

Wizard chats (MDK `wnd`) travel through Nostr relays. Until this change both default relays,
`wss://relay.eu.whitenoise.chat` and `wss://relay.us.whitenoise.chat`, were run by one operator, the Internet
Privacy Foundation (IPF). An outage or shutdown there stopped every Wizard chat, and one operator saw all metadata.

## Default list

| Relay | Operator | Where | Why |
|---|---|---|---|
| `wss://relay.eu.whitenoise.chat` | Internet Privacy Foundation (ipf.dev), the White Noise team | Hetzner, Falkenstein, Germany | Built for Marmot / White Noise |
| `wss://relay.nostr.wirednet.jp` | Kirino Minato (wirednet.jp, kirino.minato+relay@gmail.com), not IPF, not AI Wizards | SAKURA Internet, Tokyo, Japan | Independent operator in another jurisdiction; general strfry relay with no kind filter and NIP-40; passed the two-account canary with the EU relay blocked |

`relay.aiwizards.com` is deliberately not a default: AI Wizards must not be the one observer of everyone's metadata.
`relay.us.whitenoise.chat` was dropped from the defaults because it is the same operator as the EU relay.

The owner changes the list in Messenger › Settings › Wizard chats › Relays (add, remove, reset; at most 4; each row
shows a live NIP-11 reachable / unreachable). The list is kept in `/data/relays.json`; without it the defaults above
apply. `MESSENGER_RELAYS` (comma list) still overrides the defaults for test rigs.

## What a change does

1. `wnd` starts again with `--discovery-relays` and `--default-account-relays` set to the new list (new chats carry it
   in their invitation, so both sides publish to the same set). `--relay` names the first relay that answers NIP-11
   right now: wnd reads the current profile and relay lists from that one relay before replacing them, and with the
   first relay down a name or relay-list change failed although the others worked.
2. The account's NIP-65 list (kind 10002) and inbox list (kind 10050) are rewritten to exactly that list
   (`wn relays add/remove`), then a fresh key package (kind 30443 in MDK 0.12, not 443) is published there. While a
   relay does not answer this is retried (30 s, doubling up to 10 min). An address made before this list existed is
   moved onto it once, the same way.
3. Existing chats keep the relays stored in their MLS group, so they keep working; the identity, the vault and the
   history in `/data` are never touched by a relay change.

## Evidence for `wss://relay.nostr.wirednet.jp` (2026-12-17)

NIP-11, fetched 2026-12-17 with `curl -H 'Accept: application/nostr+json' https://relay.nostr.wirednet.jp`:

```json
{
  "contact": "kirino.minato+relay@gmail.com",
  "description": "relay.nostr.wirednet.jp",
  "icon": "https://relay.nostr.wirednet.jp/favicon.ico",
  "limitation": {"max_limit": 200, "max_message_length": 131072, "max_subscriptions": 16},
  "name": "relay.nostr.wirednet.jp",
  "negentropy": 1,
  "pubkey": "634bd19e5c87db216555c814bf88e66ace175805291a6be90b15ac3b2247da9b",
  "software": "git+https://github.com/hoytech/strfry.git",
  "supported_nips": [1, 2, 4, 9, 11, 22, 28, 40, 70, 77],
  "version": "1.0.4-2-gc15be27"
}
```

- Kinds: no kind restriction in NIP-11 (no `restricted_writes`, no kind list, no payment or auth). The two-account
  canary (`tools/relay_canary.py`, EU WhiteNoise relay blocked in both containers) passed over it on 2026-12-17:
  kinds 0, 10002, 10050 and 30443 published and read, the welcome (1059) and group messages (445) delivered,
  invitation, pre-acceptance text, reply, restart of both sides and one more text each way.
- Expiry: NIP-40 listed; strfry drops events whose `expiration` tag has passed.
- Retention / no-logs: none of the relays checked publishes a retention or no-logs statement (no NIP-11 `retention`
  field; relay.nostr.wirednet.jp, relay.nostr.net, nos.lol, relay.primal.net, offchain.pub, nostr.mom,
  nostr.bitcoiner.social and the IPF relays themselves). What limits what a relay keeps is NIP-40 expiry on our own
  events (issue 883) and the MLS encryption of every chat event (kinds 445 and 1059 carry no readable content).
- Jurisdiction: Japan (SAKURA Internet, Tokyo); IPF's relays are in Germany and the US.
- Limits to know: 128 KiB per message and 16 subscriptions per connection. Wizard chat text, invitations and key
  packages are a few KiB; photos and voice notes go to the media server, not the relay.

## Candidates that did not work

- `wss://relay.nostr.net` (aljaz, Slovenia): reading gift wraps (kind 1059) needs NIP-42 sign-in, which MDK's inbox
  read does not do, so the invitation never arrived with the EU relay blocked (canary, 2026-12-17).
- `wss://relay.damus.io`: MDK 0.12 refuses it (`RETIRED_RELAY_HOSTS`), so a new address could not be made.
- `wss://offchain.pub`: a new address could not be made with the EU relay blocked (canary, 2026-12-17).
- `nos.lol`, `nostr.mom`: anonymous operator, same host (Hetzner Falkenstein) as the IPF EU relay.
- `relay.snort.social` (in-memory, NIP 1/9/11 only), `nostr.land` (paid), `auth.nostr1.com` (requires auth).

## IPF relay (for comparison, same date)

```json
{
  "description": "Operated by Internet Privacy Foundation (https://ipf.dev). Purpose-built for White Noise private messaging (https://www.whitenoise.chat), not a general-purpose Nostr relay. Accepted event kinds: 0, 3, 5, 303, 445, 1059, 10000, 10002, 10050, 24133,30443, 10030, 10031, 30030, 30031. Maximum event size: 2 MiB; WebSocket message limit: 4 MiB. Supports NIP-77 (Negentropy) reconciliation.",
  "name": "Internet Privacy Foundation strfry Relay (EU)",
  "software": "git+https://github.com/hoytech/strfry.git",
  "supported_nips": [1, 2, 4, 9, 11, 28, 40, 45, 70, 77],
  "version": "1.1.3"
}
```

## Trying it

`python3 tools/relay_canary.py` (needs Docker and a built image, `IMAGE=...`, default `wizard-messenger:i884`):
two fresh addresses with the blocked relay (`BLOCK=`, default the EU WhiteNoise relay) pointed at 127.0.0.1 in both
containers; invitation, a text before acceptance, accept, reply, restart both, one more text each way; then a third
relay added (its key package checked there), removed and the list reset, with wnd's arguments after each change and
one more text. `RELAYS=` tries another list, `SECOND=` the relay whose events are listed.
