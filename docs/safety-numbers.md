# Safety numbers for Wizard chats (issue 887)

Contact info › **Verify safety number** shows, for each other member of a Wizard-to-Wizard chat, one 60-digit
number (12 groups of 5) and a QR code. Both people see the same number. If it matches, no NIP-05 host, directory
or relay swapped another key in. Code: `safety_numbers.py` (derivation, verified state), `unified.py`
(`safety_sheet`, `safety_mark`, the mirror's change check), `static/unified.js` (`safetySheet`).

## Input

For each of the two members:

- the Nostr account public key (32 bytes, x-only, from the engine roster `member_id`);
- the member's current MLS leaf signature public key (from the engine roster `signature_key`; engine patch
  `engine/patches/0005-member-signature-keys.patch` adds it to `wn groups members`, read-only from the live MLS tree).

The engine already refuses a leaf whose signature key is not signed by the account's Nostr key (Marmot account
identity proof), so the pair binds both.

## Derivation (version 1)

```
side    = nostr_pubkey (32 bytes) || len(leaf_key) (2 bytes, big-endian) || leaf_key
sides   = the two sides sorted bytewise (so both members build the same input)
data    = "wizard-messenger.safety-number.v1" || 0x01 || sides[0] || sides[1]
h       = SHA-512(data); repeat 5199 more times: h = SHA-512(h || data)
raw     = h[0:60]
number  = for i in 0, 5, ..., 55: int(raw[i:i+5], big-endian) mod 100000, as 5 digits; 12 groups
qr text = "wizard-safety:" || hex(0x01 || raw)
```

A scanned QR text must equal this side's text exactly; a typed or pasted number is compared on its 60 digits.

## Verified state and key changes

`/data/unified/safety-numbers.json` keeps, per chat and per member, a SHA-256 of the key material the owner
verified (both sides). Each mirror pass (and each time the sheet opens) compares it with the live roster. When a
verified member's material changed (new leaf key, new device, re-added member, a new identity in the chat) the
entry is removed and the chat gets the system line "<name>'s safety number changed. Verify again" (or, when only this Wizard's own leaf key
is new and theirs is the same, "Your safety number with <name> changed (this Wizard's chat key is new). Verify
again", so the line never blames them). Chats with
nothing verified never get a line. A verified chat shows a check next to the name in the chat header and the
chat list.

Groups: the sheet lists every other member with their own pairwise number. Messenger does not create Wizard
group chats yet, so today the sheet shows one member.

Owner only: `GET/POST /api/unified/people/<id>/safety` maps to no agent capability (`permissions.py`).
