# Relays for Wizard-to-Wizard chats (issue 884)

Wizard chats (MDK `wnd`) travel through Nostr relays. Until this change both default relays,
`wss://relay.eu.whitenoise.chat` and `wss://relay.us.whitenoise.chat`, were run by one operator, the Internet
Privacy Foundation (IPF). An outage or shutdown there stopped every Wizard chat, and one operator saw all metadata.

## Default list

| Relay | Operator | Where | Why |
|---|---|---|---|
| `wss://relay.eu.whitenoise.chat` | Internet Privacy Foundation (ipf.dev), the White Noise team | Hetzner, Falkenstein, Germany | Built for Marmot / White Noise |
| `wss://nostr.21crypto.ch` | 21crypto.ch (relay pubkey `npub1u7xgeusrph4huakap93z8dmetckp42ux9fcgh5w9en8tmus673dsyl7w6d`), not IPF, not AI Wizards | Infomaniak, Carouge (Geneva), Switzerland | Independent operator in another jurisdiction; general strfry relay with no kind filter, NIP-40, a privacy policy named in NIP-11; passed the two-account canary with the EU relay blocked, including relay changes |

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
3. Existing chats keep working: wnd routes every chat over the union of the relays stored in its MLS group and the
   account's current NIP-65 list (engine patch `engine/patches/0004-group-routes-account-relays.patch`), for sending
   and for reading. A chat made on the two IPF relays therefore also travels over the second operator once both
   sides run this version, and keeps working when both IPF relays are gone (`tools/relay_canary.py
   --existing-chat`). The identity, the vault and the history in `/data` are never touched by a relay change.

## Evidence for `wss://nostr.21crypto.ch` (2026-12-17)

NIP-11, fetched 2026-12-17 with `curl -H 'Accept: application/nostr+json' https://nostr.21crypto.ch`:

```json
{
  "description": "main strfry relay provided by 21crypto.ch",
  "icon": "https://image.nostr.build/19b2f3f232b0a962b2cc2bd0d74156235b126102e45a3fc3be93c8528e05e034.png",
  "limitation": {
    "max_limit": 500,
    "max_message_length": 131072,
    "max_subscriptions": 200
  },
  "name": "nostr.21crypto.ch",
  "negentropy": 1,
  "privacy_policy": "https://github.com/kriegalex/k3s-homelab/blob/main/social/nostr-strfry/policies/privacy.md",
  "pubkey": "e78c8cf2030deb7e76dd096223b7795e2c1aab862a708bd1c5cccebdf21af45b",
  "self": "fa6e1b3d29296fe3d0a30f96928061fd28186ea5a32c86bc8f751f995f244517",
  "software": "git+https://github.com/hoytech/strfry.git",
  "supported_nips": [
    1,
    2,
    4,
    9,
    11,
    28,
    40,
    45,
    70,
    77
  ],
  "terms_of_service": "https://github.com/kriegalex/k3s-homelab/blob/main/social/nostr-strfry/policies/posting-policy.md",
  "version": "1.1.0"
}
```

- Kinds: no kind restriction in NIP-11 (no `restricted_writes`, no kind list, no payment or auth), and kind 1059
  gift wraps can be read without NIP-42 sign-in (MDK's inbox read does not sign in). The two-account canary
  (`tools/relay_canary.py`, EU WhiteNoise relay blocked in both containers) passed over it on 2026-12-17: kinds 0,
  10002, 10050 and 30443 published and read, the welcome (1059) and group messages (445) delivered; invitation,
  pre-acceptance text, reply, restart of both sides, one more text each way; then a third relay added (key package
  there, wnd restarted with it), removed and the list reset, identity unchanged, one more text delivered.
- Expiry: NIP-40 listed; strfry drops events whose `expiration` tag has passed.
- Retention / no-logs: NIP-11 names a privacy policy
  (`github.com/kriegalex/k3s-homelab/.../policies/privacy.md`), but that page was not reachable on 2026-12-17 and no
  relay checked publishes a NIP-11 `retention` field (nostr.21crypto.ch, relay.nostr.net, relay.nostr.wirednet.jp,
  nos.lol, relay.primal.net, offchain.pub, nostr.mom, the IPF relays themselves). What limits what a relay keeps is
  NIP-40 expiry on our own events (issue 883) and the MLS encryption of every chat event (kinds 445 and 1059 carry no
  readable content).
- Jurisdiction: Switzerland (Infomaniak, Geneva); IPF's relays are in Germany and the US.
- Limits to know: 128 KiB per message, 200 subscriptions. Wizard chat text, invitations and key packages are a few
  KiB; photos and voice notes go to the media server, not the relay.
- Replaceable lists: MDK 0.12 publishes a kind 10002 / 10050 change to the one relay wnd reads from (`--relay`, the
  first that answers); the key package goes to every relay of the list. The relays a fresh address starts with get
  both lists at setup.

## Candidates that did not work

- `wss://relay.nostr.wirednet.jp` (Japan): passed the canary at first, then refused every connection from this
  test machine within the hour (2026-12-17). Not reliable enough for a default.
- `wss://relay.nostr.net` (aljaz, Slovenia), `wss://yabu.me` (Japan), `wss://relay.nostromo.social`: reading gift
  wraps (kind 1059) needs NIP-42 sign-in, so with the EU relay blocked the invitation never arrived (canary).
- `wss://relay.damus.io`: MDK 0.12 refuses it (`RETIRED_RELAY_HOSTS`), so a new address could not be made.
- `wss://offchain.pub`: a new address could not be made with the EU relay blocked (canary).
- `nos.lol`, `nostr.mom`, `nostr.data.haus`: on Hetzner in Germany like the IPF EU relay.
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

`python3 tools/relay_canary.py --existing-chat`: a chat made while both sides used the two IPF relays, then both
owners move to the new list, then both containers restart with both IPF relays blocked: one text each way still
arrives (needs an image whose wnd carries patch 0004).
