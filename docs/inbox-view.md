# Inbox view (0.2.0-unified.16.27; Compact removed in issue 711)

James (6 Nov 2026): the 16.x list had no message preview line, which broke the chat feel, so the list's rows show
picture, name, last message (a group names the sender, your own reads "You:"), time and unread badge.

16.27 added Settings > Inbox view with a denser Compact row. The Messages list (issues 640, 655) then became the one
row design, and issue 711 (one list UI at every size) removed the Compact choice: there is no Inbox view setting any
more, and the old `messenger.inboxView` key is dropped on load.

## Drafts at top (#133, always on since #150)

Miguel (7 Nov 2026): an agent draft in a weeks-old chat sat far down the list. It first shipped as a switch (Settings > Drafts at top, then a box switch in #150). Miguel approved it (11 Nov 2026), so it is now always on for everyone: there is no Settings row and no `drafts-first` entry in `api/view/switches` any more. A `drafts-first` value still stored in `switches.json` is ignored, and the old localStorage `messenger.draftsFirst` key is dropped on load. Chats with a waiting draft (yours or your Wizard's, from `api/drafts` or this device's composer) lead the Inbox, newest draft first, then the usual pinned/last-message order. The row keeps its existing "Draft: <first line>" marker. Folders and filters (Low priority, Unread, networks) still apply. Order lives in `chatOrder()` (unified.js; tests/test_drafts_first.cjs, tests/drafts_first_browser.cjs). Not yet: a Drafts filter chip and naming who wrote the draft.
