const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.value = ''; this.style = {}; this.dataset = {}; this.className = ''; this.classList = {add() {}, remove() {}}; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(k,v) { this.attrs[k] = v; }
  getContext() { return {fillRect() {}}; }
  querySelector() { return null; }
}
const window = {qrcode: () => ({addData() {}, make() {}, getModuleCount: () => 1, isDark: () => true})};
vm.runInNewContext(fs.readFileSync('static/connectors.js','utf8'), {window, document: {createElement: tag => new Element(tag)}});
assert.equal(typeof window.MessengerConnectors.qrCanvas, 'function', 'My QR codes and linking share the exported renderer');
const nodes = root => [root, ...root.children.flatMap(nodes)];
const texts = root => nodes(root).map(x => x.textContent).filter(Boolean);
const tick = () => new Promise(r => setTimeout(r, 0));
(async () => {
  // QR flow: QR first, scan steps visible, waits automatically, never stores QR data.
  const root = new Element('main'), calls = []; let release;
  const api = async (path, method, body) => {
    calls.push({path,method,body});
    if (method === 'GET') return {providers: [
      {network:'whatsapp',label:'WhatsApp',supported:true,state:'disconnected',flows:[{id:'phone',name:'Pairing code'},{id:'qr',name:'QR'}],logins:[]},
      {network:'kakaotalk',label:'KakaoTalk',supported:false,state:'unsupported',message:'No compatible maintained bridge selected',flows:[],logins:[]}
    ]};
    if (path.endsWith('/start')) return {login_id:'synthetic',step_id:'fi.mau.whatsapp.login.qr',type:'display_and_wait',display_and_wait:{type:'qr',data:'synthetic-only'}};
    if (path.endsWith('/step')) return new Promise(r => { release = () => r({type:'complete'}); });
    return {};
  };
  const ui = window.MessengerConnectors(root,api); await ui.show();
  let buttons = nodes(root).filter(x => x.tag === 'button');
  assert.equal(nodes(root).filter(x => /c-card/.test(x.className)).length, 0, 'disconnected networks stay in Add');
  // An unsupported network is the same tile as the others, disabled with "Soon": never a working connect button.
  const soon = buttons.filter(x => /c-soon/.test(x.className));
  assert.equal(buttons.length - soon.length, 1, 'one Add tile, no fake button for an unsupported network');
  assert.equal(soon.length, 1); assert.equal(soon[0].disabled, true, 'the Soon tile cannot be pressed');
  assert.ok(texts(soon[0]).includes('KakaoTalk') && texts(soon[0]).includes('Soon'), 'unsupported networks show as a dimmed Soon tile');
  await buttons.find(x => /c-add/.test(x.className)).onclick();
  buttons = nodes(root).filter(x => x.tag === 'button');
  assert.equal(buttons[0].textContent, 'Show QR code', 'QR remains primary after explicitly selecting the network');
  const started = buttons[0].onclick(); await tick(); await tick(); await tick();
  assert.ok(nodes(root).some(x => x.tag === 'canvas'), 'QR rendered');
  assert.ok(texts(root).some(t => /Linked devices/.test(t)), 'phone scan steps shown');
  assert.ok(texts(root).some(t => /Waiting for your phone/.test(t)), 'waits automatically');
  const step = calls.find(x => x.path.endsWith('/step'));
  assert.equal(step.body.type,'display_and_wait'); assert.equal(step.body.login_id,'synthetic');
  release(); await started; await tick();
  assert.ok(texts(root).some(t => /WhatsApp connected/.test(t)), 'success screen');
  await ui.close(); assert.equal(root.children.length,0);

  // Credential flow: secrets masked, addresses readable, values cleared after submit, select preserved.
  const privateRoot = new Element('main'), submitted = [];
  const privateApi = async (path, method, body) => {
    if (method === 'GET') return {providers:[{network:'line',label:'LINE',supported:true,state:'disconnected',flows:[{id:'dev.highest.matrix.line.email_login',name:'Login'}],logins:[]}]};
    if (path.endsWith('/start')) return {login_id:'local',step_id:'credentials',type:'user_input',user_input:{fields:[{id:'email',type:'email'},{id:'password',type:'password'},{id:'code',type:'2fa_code'},{id:'workspace',type:'select',options:['Workspace A','Workspace B']}]}};
    if (path.endsWith('/step')) { submitted.push(body); return new Promise(() => {}); }
    return {};
  };
  const privateUI = window.MessengerConnectors(privateRoot,privateApi); await privateUI.show();
  await nodes(privateRoot).find(x => /c-add/.test(x.className) && x.tag === 'button').onclick();
  await nodes(privateRoot).find(x => x.tag === 'button').onclick();
  const inputs = nodes(privateRoot).filter(x => x.tag === 'input'); assert.equal(inputs.length,3);
  assert.deepEqual(inputs.map(x => x.type), ['email','password','password']);
  for (const input of inputs) input.value='synthetic-private-input';
  const select = nodes(privateRoot).find(x => x.tag === 'select'); assert.equal(select.children.length,2); select.value='Workspace B';
  nodes(privateRoot).find(x => x.tag === 'form').onsubmit({preventDefault(){}}); await tick();
  assert.ok(inputs.every(x => x.value === ''), 'typed secrets cleared from the DOM');
  assert.equal(submitted[0].fields.workspace,'Workspace B');
  await privateUI.close(); assert.equal(privateRoot.children.length,0);

  // LINE's email sign-in PIN step (beeper/line l10n.go): Markdown bold shows no asterisks, the PIN sits in the large code
  // box, and the "click Continue below" line goes, since that screen waits for the phone on its own (wizard-messenger#599).
  for (const [instructions, prose] of [
    ['Please open the LINE app on your mobile device and enter this PIN code: **482913**\n\nAfter entering the code, click Continue below.', 'Please open the LINE app on your mobile device and enter this PIN code:'],
    ['Open LINE and enter this PIN on your mobile device: 482913', 'Open LINE and enter this PIN on your mobile device:'],
  ]) {
    const pinRoot = new Element('main');
    const pinApi = async (path, method) => {
      if (method === 'GET') return {providers:[{network:'line',label:'LINE',supported:true,state:'disconnected',flows:[{id:'dev.highest.matrix.line.email_login',name:'Login'}],logins:[]}]};
      if (path.endsWith('/start')) return {login_id:'local',step_id:'dev.highest.matrix.line.enter_pin',type:'display_and_wait',instructions,display_and_wait:{type:'nothing'}};
      if (path.endsWith('/step')) return new Promise(() => {});
      return {};
    };
    const pinUI = window.MessengerConnectors(pinRoot,pinApi); await pinUI.show();
    await nodes(pinRoot).find(x => /c-add/.test(x.className) && x.tag === 'button').onclick();
    nodes(pinRoot).find(x => x.tag === 'button').onclick(); await tick(); await tick(); await tick();
    const shown = texts(pinRoot);
    assert.ok(!shown.some(t => /\*/.test(t)), 'no literal asterisks: ' + JSON.stringify(shown));
    assert.ok(!shown.some(t => /click Continue/i.test(t)), 'no Continue button is promised on a screen that waits by itself');
    assert.ok(shown.includes(prose), 'the sentence stays, without the PIN: ' + JSON.stringify(shown));
    const pin = nodes(pinRoot).find(x => x.className === 'c-code');
    assert.ok(pin && pin.textContent === '482913', 'the PIN stands out in the large code box');
    assert.ok(shown.some(t => /Waiting for your phone/.test(t)));
    await pinUI.close();
  }
  // Markdown in other instructions stays text: bold becomes <strong>, never HTML.
  const mdRoot = new Element('main');
  const mdApi = async (path, method) => {
    if (method === 'GET') return {providers:[{network:'line',label:'LINE',supported:true,state:'disconnected',flows:[{id:'f',name:'Login'}],logins:[]}]};
    if (path.endsWith('/start')) return {login_id:'local',step_id:'s',type:'user_input',instructions:'Type your **<b>email</b>** here',user_input:{fields:[{id:'email',type:'email'}]}};
    if (path.endsWith('/step')) return new Promise(() => {});
    return {};
  };
  const mdUI = window.MessengerConnectors(mdRoot,mdApi); await mdUI.show();
  await nodes(mdRoot).find(x => /c-add/.test(x.className) && x.tag === 'button').onclick();
  await nodes(mdRoot).find(x => x.tag === 'button').onclick();
  const strong = nodes(mdRoot).find(x => x.tag === 'strong');
  assert.ok(strong && strong.textContent === '<b>email</b>', 'bold is a <strong> holding plain text');
  assert.ok(!texts(mdRoot).some(t => /\*\*/.test(t)));
  await mdUI.close();
  console.log('connectors UI: QR-first, scan steps, auto-wait, masked secrets, readable address, select, cancel and close passed');
})().catch(e => {console.error(e);process.exitCode=1;});
