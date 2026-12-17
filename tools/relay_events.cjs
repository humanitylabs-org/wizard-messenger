// Issue 884: which relay-list and key-package events an account has on one relay.
// node tools/relay_events.cjs wss://nostr.21crypto.ch <hex pubkey>  ->  one JSON line {relay, events:[{kind, relays|d}]}
const [relay, author] = process.argv.slice(2);
const ws = new WebSocket(relay), events = [];
const done = (error) => { console.log(JSON.stringify({relay, error, events})); try { ws.close(); } catch {} process.exit(0); };
setTimeout(() => done('timeout'), 15000);
ws.onerror = () => done('unreachable');
ws.onopen = () => ws.send(JSON.stringify(['REQ', 'q884', {authors: [author], kinds: [0, 10002, 10050, 30443], limit: 50}]));
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg[0] === 'EVENT') {
    const e = msg[2];
    events.push({kind: e.kind, created_at: e.created_at, ...(e.kind === 0 ? {content: e.content} : {}), relays: e.tags.filter(t => t[0] === 'r' || t[0] === 'relay' || t[0] === 'relays').map(t => t.slice(1).join(' '))});
  } else if (msg[0] === 'EOSE' || msg[0] === 'CLOSED') done(msg[0] === 'CLOSED' ? msg[2] : undefined);
};
