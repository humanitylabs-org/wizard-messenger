# Photos and files in Wizard-to-Wizard chats

The pinned engine (`wn`/`wnd` from MDK 0.12.0, `122bd90`) already implements Marmot encrypted media
(MIP-04, `encrypted-media-v2`). Nothing in Rust was rebuilt for this feature.

## Engine surface used

- `Media.Upload {group, file_paths, send: true, message, media_type: null, server: null}`: encrypts each file
  with a key derived from the group's MLS epoch, uploads the ciphertext to the group's Blossom endpoints
  (fallback order) and publishes one kind-9 message with one `imeta` tag per file. Result:
  `attachments[].media.{plaintext_sha256, media_type, file_name, ...}` and `sent.{message_ids, published}`.
- `Media.Download {group, file_hash, output}`: resolves the reference from group history by plaintext SHA-256,
  fetches and decrypts it, then writes `output` (0600).
- The timeline (`Timeline.List`) carries `media.imeta` on each message. `engine.timeline_attachments` passes
  only `plaintext_sha256`, `m` (mime), `filename` and `dim` to the app. Locators, nonces and ciphertext hashes stay in wnd.

## Blossom servers (issue 886)

Uploads go to the AI Wizards media server, `https://blossom.aiwizards.com` (DECISIONS #87), which deletes blobs after
30 days, never MDK's built-in defaults (`DEFAULT_BLOSSOM_SERVER_URLS` in marmot-app `media/mod.rs`:
blossom.divine.video, blossom.ditto.pub, cdn.hzrd149.com, which keep them for good under unknown policies).

- Every `Media.Upload` passes `server: <the owner's server>` (`media_servers.load`), MDK's per-request override, so
  this Wizard's uploads go there in every chat, old ones included. No engine patch: `engine/provenance.json` is
  unchanged.
- A chat this Wizard starts gets `Media.SetEndpoints` (MDK `wn media set-endpoints`, admin only, one MLS commit) right
  after it is created, so its `marmot.group.encrypted-media.v2` component names the same server and the other
  member's app (White Noise or another Messenger) uploads there too.
- The owner may use their own Blossom server: Settings › Wizard chats › Media server (`GET/POST
  /api/view/media-server`, owner browser session only). Test uploads 512 random bytes as `application/octet-stream`
  (exactly how wnd sends encrypted media) with a kind-24242 auth event signed by a throwaway key, reads them back by
  hash (BUD-01) and deletes them (BUD-02). Use is refused until the test passes. Reset goes back to AI Wizards. "Use
  for existing chats" runs `Media.SetEndpoints` on every chat this account administers; the others keep theirs.
  Kept in `/data/media-servers.json`; `MESSENGER_MEDIA_SERVERS` (comma list) overrides the default for test rigs.
- Fetching stays by hash from the message's locator. When the server answers 404/410 (the blob was deleted after 30
  days) the media route answers 410 "No longer available (over 30 days old)", remembered in the private media cache
  (`<key>.gone`), and the photo says so without a retry; a voice note shows the same sentence (`mediaError`); a file
  opens to the media route's 410 answer.

## Privacy

- Blossom operators only ever see ciphertext. They can still see:
  - its size and SHA-256;
  - upload and download times;
  - the Wizard server's IP address;
  - the uploader's Nostr pubkey, because the BUD-02 kind-24242 upload authorization is signed with the account key.
- File names, types and captions travel only inside the MLS-encrypted kind-9 message.
- Blobs stay on the media server for 30 days (AI Wizards) or the owner's server's own policy. Without the group key they
  cannot be decrypted.
- Messenger keeps the plaintext:
  - in `unified/marmot-outbox/<upload>/` (0700/0600) until the send succeeds or the upload expires after 1 h;
  - in the private media cache after a download, verified against the plaintext SHA-256.
- Inline display is decided by sniffed bytes, never by the sender's declared type.

## Limits and follow-ups

- Voice notes are still refused in Wizard chats. An Ogg file would send as a plain file, but there is no
  waveform/voice metadata.
- `imeta` from wn has no size or `dim`, so received photos and files show without a size until they load.
- A reply quote is not attached to media sends; the Upload command has no `reply_to`.
- The engine mutex is held for the whole upload, up to 300 s for 25 MB, so other engine calls wait meanwhile.
- The native private thread (`app.js`) still has its own composer without attachments. Media works through the
  unified Inbox thread.

## One Inbox row per Wizard chat

The native engine row (`private:<group>`) and the mirrored unified chat (network `messenger`, identity
address = group) are the same conversation. Once the mirror exists, the Inbox lists only the mirrored row
(attachments, server drafts) and opening that group from anywhere (resume, native row hooks) goes to the
mirrored thread. The native row's per-device mute/Low priority still apply and are kept in step. Unread is
counted once. A pending invite keeps its native row (Accept lives there) and hides the mirror until accepted.
Before a mirror exists, the native row behaves as before. Browser guard: `tests/wizard_chat_row_browser.cjs`.
