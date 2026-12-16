// Synthetic DOM/API regressions; never logs account credentials or provider traffic.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
class Element {
  constructor(tag) {
    this.tag=tag; this.children=[]; this.attrs={}; this.value=''; this.style={}; this.dataset={}; this.className='';
    const classes=()=>this.className.split(/\s+/).filter(Boolean);
    this.classList={contains:c=>classes().includes(c),add:(...cs)=>{this.className=[...new Set([...classes(),...cs])].join(' ');},remove:(...cs)=>{this.className=classes().filter(c=>!cs.includes(c)).join(' ');},toggle:(c,force)=>{const on=force===undefined?!classes().includes(c):!!force;this.classList[on?'add':'remove'](c);return on;}};
  }
  append(...nodes) { for (const n of nodes) { n.parent=this; this.children.push(n); } }
  replaceChildren(...nodes) { for (const n of this.children) n.parent=null; this.children=[]; this.append(...nodes); }
  contains(n) { return this===n || this.children.some(c => c.contains(n)); }
  remove() { if (this.parent) this.parent.children=this.parent.children.filter(n => n!==this); this.parent=null; }
  setAttribute(k,v) { this.attrs[k]=v; }
  addEventListener() {}
  setPointerCapture() {}
  focus() {}
  getBoundingClientRect() { return {left:0,top:0,width:1,height:1}; }
  getContext() { return {fillRect(){}}; }
  querySelector(selector) {
    const match=n=>selector.startsWith('.') ? n.classList.contains(selector.slice(1)) : n.tag===selector;
    for (const child of this.children) { if (match(child)) return child; const found=child.querySelector(selector); if (found) return found; }
    return null;
  }
}
const window = {ResizeObserver: class { observe(){} disconnect(){} }, setTimeout: (f, ms) => setTimeout(f, ms === 60000 ? ms : 0), clearTimeout, qrcode: () => ({addData(){},make(){},getModuleCount:()=>1,isDark:()=>true})};
vm.runInNewContext(fs.readFileSync('static/connectors.js','utf8'), {window,document:{createElement:t=>new Element(t)}});
const all = root => [root,...root.children.flatMap(all)];
const text = root => all(root).map(n=>n.textContent||'').join('\n');
const button = (root,label) => all(root).find(n=>n.tag==='button'&&n.textContent===label);
const tick = () => new Promise(r=>setTimeout(r,0));
const deferred = () => { let resolve,reject; const promise=new Promise((r,j)=>{resolve=r;reject=j;}); return {promise,resolve,reject}; };
const step = (overrides={}) => ({login_id:'process',step_id:'credentials',txn_id:'bls_first',type:'user_input',user_input:{fields:[{id:'email',type:'email'},{id:'password',type:'password'}]},...overrides});
const submit = root => all(root).find(n=>n.tag==='form').onsubmit({preventDefault(){}});
async function delayedStartClose() {
  const root=new Element('main'), start=deferred(), calls=[];
  const ui=window.MessengerConnectors(root,async (p,m,b)=>{calls.push({p,b}); if(p.endsWith('/start')) return start.promise; return {};});
  const running=ui.start('line','email'); await tick(); await ui.close();
  start.resolve(step()); await running;
  assert.equal(root.children.length,0,'late start must not reopen closed sheet');
  assert.equal(calls.filter(c=>c.p.endsWith('/cancel')).length,1,'orphan start cancelled');
  assert.equal(calls.find(c=>c.p.endsWith('/cancel')).b.login_id,'process');
}
async function competingStartsAndCloseDuringCancel() {
  const root=new Element('main'), calls=[]; let cancel=deferred();
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{ calls.push({p,b}); if(p.endsWith('/start')) return step(); if(p.endsWith('/cancel')) return cancel.promise; return {providers:[]}; });
  await ui.start('line','email');
  const first=ui.start('line','email'); const second=ui.start('slack','email');
  await tick(); cancel.resolve({}); await Promise.all([first,second]);
  assert.equal(calls.filter(c=>c.p.endsWith('/start')).length,2,'superseded start never sent');
  assert.ok(calls.filter(c=>c.p.endsWith('/start')).at(-1).p.includes('/slack/'));
  cancel=deferred(); const cancelling=button(root,'Cancel').onclick(); await tick(); await ui.close();
  cancel.resolve({}); await cancelling;
  assert.equal(root.children.length,0,'late Cancel callback cannot call show after close');
}
async function waitErrorsAreNotExpiry() {
  const root=new Element('main'), calls=[];
  const ui=window.MessengerConnectors(root,async(p)=>{calls.push(p); if(p.endsWith('/start')) return step({type:'display_and_wait',display_and_wait:{type:'nothing'}}); if(p.endsWith('/step')) throw new Error('Private bridge connection interrupted'); return {};});
  await ui.start('line','qr');
  assert.match(text(root),/Private bridge connection interrupted/);
  assert.doesNotMatch(text(root),/That code expired/);
  assert.ok(button(root,'Start again'));
  assert.equal(calls.filter(p=>p.endsWith('/start')).length,1,'restart requires owner click');
  await ui.close();
}
async function pendingPollsDoNotReplaySecrets() {
  const root=new Element('main'), calls=[]; let polls=0;
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{
    calls.push({p,b: b&&JSON.parse(JSON.stringify(b))});
    if(p.endsWith('/start')) return step();
    if(p.endsWith('/step')) return ++polls===1 ? {type:'pending'} : step({step_id:'workspace',txn_id:'bls_second',instructions:'Choose a workspace',user_input:{fields:[{id:'workspace',type:'select',options:['Workspace A','Workspace B'],default_value:'Workspace B'},{id:'optional',type:'username',optional:true}]}});
    return {};
  });
  await ui.start('slack','email');
  for(const n of all(root).filter(n=>n.tag==='input')) n.value='synthetic-private-input';
  const submitting=submit(root); await submit(root); await submitting;
  const steps=calls.filter(c=>c.p.endsWith('/step'));
  assert.equal(steps.length,2,'double submit ignored; one poll follows one submission');
  assert.equal(steps[0].b.fields.password,'synthetic-private-input');
  assert.deepEqual(steps[1].b.fields,{},'poll carries no credentials');
  assert.equal(steps[1].b.txn_id,'bls_first');
  assert.equal(all(root).find(n=>n.tag==='select').value,'Workspace B');
  assert.equal(all(root).find(n=>n.name==='optional').required,false);
  await ui.close();
}
async function lineQRPinAndCloseErrorFence() {
  const root=new Element('main'), pin=deferred(), calls=[];
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{
    calls.push({p,b});
    if(p.endsWith('/start')) return step({type:'display_and_wait',step_id:'qr',display_and_wait:{type:'qr',data:'synthetic-qr'}});
    if(p.endsWith('/step')&&b.step_id==='qr') return step({type:'display_and_wait',step_id:'pin',txn_id:'bls_pin',display_and_wait:{type:'code',data:'123456'}});
    if(p.endsWith('/step')) return pin.promise;
    return {};
  });
  const running=ui.start('line','qr'); await tick(); await tick();
  assert.match(text(root),/123456/,'PIN replaces QR while awaiting phone');
  assert.equal(calls.filter(c=>c.p.endsWith('/step')).at(-1).b.txn_id,'bls_pin');
  await ui.close(); pin.reject(new Error('late synthetic failure')); await running;
  assert.equal(root.children.length,0,'closed view never displays late wait errors');
}
async function challengeIsHumanActionNotBlankFailure() {
  const root=new Element('main'), calls=[];
  const ui=window.MessengerConnectors(root,async(p)=>{calls.push(p); return p.endsWith('/start') ? step({type:'challenge',challenge:'cookies'}) : {};});
  await ui.start('instagram','android');
  assert.match(text(root),/cannot safely complete/); assert.match(text(root),/official app or website/);
  assert.equal(calls.filter(p=>p.endsWith('/step')).length,0,'never bypass browser challenge');
  await ui.close();
}
async function telegramConnectsWithWizardKeys() {
  // Fresh box (Miguel, 16 Dec 2026): Connect on Telegram starts it like any network (enable applies WizardOS's own app
  // keys server-side) and lands on its QR code choices. No my.telegram.org link, no API ID form, no red error.
  const root=new Element('main'), calls=[]; let enabled=false;
  const provider={network:'telegram',label:'Telegram',supported:true,state:'not_configured',flows:[]};
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{
    calls.push({p,m});
    if(p.endsWith('/telegram/enable')) { enabled=true; return {enabled:true,network:'telegram'}; }
    if(p.endsWith('/telegram/status')) return enabled ? {state:'disconnected',flows:[{id:'qr',name:'QR'},{id:'phone',name:'Phone'}]} : {state:'not_configured',flows:[]};
    return {providers:[provider]};
  });
  await ui.show();
  await all(root).find(n=>n.tag==='button'&&n.dataset.network==='telegram').onclick();
  assert.equal(calls.filter(c=>c.p.endsWith('/telegram/enable')).length,1,'Connect starts Telegram');
  assert.doesNotMatch(text(root),/my\.telegram\.org|API ID|API hash|installation settings/);
  assert.ok(all(root).some(n=>n.tag==='button'&&/QR/.test(n.textContent||'')),'Telegram offers its QR code');
  assert.equal(calls.filter(c=>c.p.endsWith('/start')).length,0,'starting the bridge never signs in by itself');
  await ui.close();
}
async function telegramGuidedKeysWithoutWizardKeys() {
  // A build without WizardOS's keys (Miguel, 16 Dec 2026): Telegram is a normal tile; tapping it opens the guided
  // my.telegram.org setup (never Soon, never enable), bad values get a friendly line, good ones save and go to sign-in.
  const root=new Element('main'), calls=[]; let saved=null;
  const tg={network:'telegram',label:'Telegram',supported:true,state:'not_configured',needs_keys:true,flows:[]};
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{
    calls.push({p,m,b:b&&{...b}});
    if(p==='/api/view/telegram/application') { saved=b; return {configured:true}; }
    if(p.endsWith('/telegram/status')) return saved ? {state:'disconnected',flows:[{id:'qr',name:'QR'},{id:'phone',name:'Phone'}]} : tg;
    if(p.endsWith('/telegram/start')) return {login_id:'l1',step_id:'phone',type:'user_input',user_input:{fields:[{id:'phone_number',type:'phone_number',name:'Phone number'}]}};
    return {providers:[{network:'whatsapp',label:'WhatsApp',supported:true,state:'not_configured',flows:[]},tg]};
  });
  await ui.show();
  const t=all(root).find(n=>n.tag==='button'&&n.dataset.network==='telegram');
  assert.ok(!t.classList.contains('c-soon') && !t.disabled,'Telegram is a normal tile'); assert.doesNotMatch(text(root),/Soon/);
  await t.onclick(); await new Promise(r=>setTimeout(r,5));
  assert.match(text(root),/about 2 minutes/); assert.match(text(root),/API development tools/); assert.match(text(root),/ERROR/);
  assert.ok(all(root).some(n=>n.tag==='a'&&n.href==='https://my.telegram.org/auth'),'button opens my.telegram.org');
  assert.equal(calls.filter(c=>c.p.endsWith('/enable')).length,0,'never posts enable');
  const form=all(root).find(n=>n.tag==='form'), id=all(root).find(n=>n.name==='api_id'), hash=all(root).find(n=>n.name==='api_hash');
  id.value='12ab'; hash.value='xyz';
  await form.onsubmit({preventDefault(){}});
  assert.match(text(root),/only digits/); assert.match(text(root),/32 letters and numbers/);
  assert.equal(saved,null,'bad values are not sent');
  id.value=' 1234567 '; hash.value='0123456789abcdef0123456789ABCDEF';
  await form.onsubmit({preventDefault(){}}); await new Promise(r=>setTimeout(r,20));
  assert.deepEqual(calls.find(c=>c.p==='/api/view/telegram/application').b,{api_id:'1234567',api_hash:'0123456789abcdef0123456789ABCDEF'});
  assert.deepEqual(calls.filter(c=>c.p.endsWith('/telegram/start')).map(c=>c.b),[{flow:'phone'}],'straight to phone sign-in');
  assert.ok(all(root).some(n=>n.name==='phone_number'),'phone number step shows');
  await ui.close();
}
async function lineFirstRunSetup() {
  const root=new Element('main'), calls=[], enabled=deferred(); let statusReads=0;
  const provider={network:'line',label:'LINE',supported:true,state:'not_configured',flows:[]};
  const flows=[{id:'dev.highest.matrix.line.qr_login'},{id:'dev.highest.matrix.line.email_login'}];
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{
    calls.push({p,m,b});
    if(p.endsWith('/enable')) return enabled.promise;
    if(p.endsWith('/status')) return ++statusReads===1 ? {state:'unavailable',flows:[]} : {state:'disconnected',flows};
    return {providers:[provider]};
  });
  await ui.show();
  await all(root).find(n=>n.tag==='button'&&n.dataset.network==='line').onclick();
  assert.match(text(root),/Needs one-time setup/);
  assert.ok(button(root,'Set up LINE'),'regression: the exact dead state has an action');
  assert.equal(calls.filter(c=>c.p.endsWith('/enable')).length,0,'picking LINE cannot change installation state');
  const setup=button(root,'Set up LINE').onclick();
  assert.match(text(root),/Starting the private LINE connection/,'click paints before backend');
  enabled.resolve({enabled:true,network:'line'}); await setup;
  assert.equal(calls.filter(c=>c.p.endsWith('/enable')).length,1);
  assert.equal(statusReads,2); assert.ok(button(root,'Show QR code')); assert.ok(button(root,'Sign in with email & password'));
  assert.equal(calls.filter(c=>c.p.endsWith('/start')).length,0,'readiness never signs in');
  assert.ok(button(root,'Back to accounts')); await ui.close();
}
async function lineSetupFailureAndClose() {
  for(const mode of ['missing','offline','no-flows','close','timeout']) {
    const root=new Element('main'), slow=deferred(), calls=[];
    const provider={network:'line',label:'LINE',supported:true,state:'not_configured',flows:[]};
    const ui=window.MessengerConnectors(root,async(p)=>{
      calls.push(p);
      if(p.endsWith('/enable')&&mode==='missing') throw Object.assign(new Error('private provisioning token MUST NOT appear'),{code:'connector_not_configured'});
      if(p.endsWith('/status')) return mode==='close'||mode==='timeout' ? slow.promise : {state:mode==='no-flows'?'disconnected':'unavailable',flows:[]};
      return {providers:[provider]};
    });
    await ui.show(); await all(root).find(n=>n.tag==='button'&&n.dataset.network==='line').onclick();
    const previousTimer=window.setTimeout; let expire;
    if(mode==='timeout') window.setTimeout=(f,ms)=>ms===60000?(expire=f,0):previousTimer(f,ms);
    const setup=button(root,'Set up LINE').onclick(); await tick();
    if(mode==='close') { await ui.close(); slow.resolve({state:'disconnected',flows:[{id:'dev.highest.matrix.line.email_login'}]}); }
    if(mode==='timeout') { expire(); }
    await setup; window.setTimeout=previousTimer;
    if(mode==='close') assert.equal(root.children.length,0,'late setup cannot reopen a closed sheet');
    else {
      assert.ok(button(root,'Retry LINE setup'),mode+' offers explicit recovery');
      assert.ok(button(root,'Back to accounts'));
      assert.doesNotMatch(text(root),/MUST NOT appear|Sign in with email & password/);
      if(mode==='missing'||mode==='no-flows') assert.match(text(root),/installation.*incomplete/);
      else assert.match(text(root),/did not become ready/);
      if(mode==='timeout') { slow.resolve({state:'disconnected',flows:[{id:'dev.highest.matrix.line.email_login'}]}); await tick(); assert.ok(button(root,'Retry LINE setup'),'late readiness cannot overwrite timeout'); }
    }
    assert.equal(calls.filter(p=>p.endsWith('/start')).length,0); await ui.close();
  }
}
async function instagramBrowserAndPasswordSteps() {
  const root=new Element('main'), calls=[]; let phase=0, held=deferred();
  const fields=['sessionid','csrftoken','ds_user_id'].map(id=>({id,required:true,sources:[{type:'cookie',name:id}]}));
  const credentials=step({step_id:'fi.mau.meta.instagram.credentials',user_input:{fields:[{id:'username',type:'username'},{id:'password',type:'password'}]}});
  const ui=window.MessengerConnectors(root,async(p,m,b)=>{
    calls.push({p,b:b&&JSON.parse(JSON.stringify(b))});
    if(p.endsWith('/browser/start')) return {id:'synthetic-browser'};
    if(p.includes('/browser/synthetic-browser/frame')) return {state:'failed',message:'synthetic window closed'};
    if(p.endsWith('/start')) return b.flow==='instagram' ? step({type:'cookies',cookies:{url:'https://www.instagram.com/',fields}}) : credentials;
    if(p.endsWith('/step')) {
      if(b.type==='cookies') return {type:'complete'};
      if(++phase===1) return step({step_id:'totp',txn_id:'bls_code',user_input:{fields:[{id:'code',type:'2fa_code'}]}});
      if(phase===2) return step({type:'display_and_wait',step_id:'afad_wait',txn_id:'bls_approve',instructions:'Approve the request in the Instagram app',display_and_wait:{type:'nothing'}});
      return held.promise;
    }
    return {providers:[{network:'instagram',label:'Instagram DMs',supported:true,state:'disconnected',flows:['android','instagram-password','instagram'].map(id=>({id})),logins:[]}]};
  });
  await ui.show(); await all(root).find(n=>n.tag==='button'&&n.dataset.network==='instagram').onclick();
  const actions=all(root).filter(n=>n.tag==='button');
  assert.equal(actions[0].textContent,'Sign in with browser (recommended)');
  assert.ok(actions.some(n=>n.textContent==='Copy from a computer\u2019s browser'),'cURL form stays as the computer alternative');
  await actions[0].onclick();
  const started=calls.find(c=>c.p.endsWith('/browser/start'));
  assert.deepEqual([started.b.network,started.b.flow],['instagram','instagram'],'recommended sign-in opens the private in-app browser, which works on a phone');
  assert.equal(calls.filter(c=>c.p.endsWith('/instagram/start')).length,0,'no bridge start was made from the page itself');
  await ui.start('instagram','instagram');
  assert.match(text(root),/Network tab/); assert.match(text(root),/never into chat/);
  const paste=all(root).find(n=>n.tag==='textarea');
  paste.value="curl 'https://www.instagram.com/direct/inbox/' -b 'sessionid=synthetic-session; csrftoken=synthetic-csrf; ds_user_id=1234; other=not-forwarded'";
  await submit(root); assert.equal(paste.value,'');
  assert.deepEqual(calls.find(c=>c.p.endsWith('/step')).b.fields,{sessionid:'synthetic-session',csrftoken:'synthetic-csrf',ds_user_id:'1234'});
  await ui.start('instagram','android');
  for(const n of all(root).filter(n=>n.tag==='input')) n.value='synthetic';
  await submit(root); assert.equal(all(root).find(n=>n.name==='code').type,'password');
  all(root).find(n=>n.name==='code').value='123456'; await submit(root);
  const approved=button(root,'I approved it — continue'); assert.ok(approved);
  assert.equal(phase,2,'wait does not advance until owner continues');
  const pending=approved.onclick(); await approved.onclick(); await tick();
  assert.match(text(root),/Checking Instagram approval/); assert.equal(phase,3,'approval double click deduplicated');
  assert.deepEqual(calls.filter(c=>c.p.endsWith('/step')).at(-1).b.fields,{});
  await ui.close(); held.reject(new Error('late approval failure')); await pending;
  assert.equal(root.children.length,0,'late verification cannot reopen closed sheet');
}
async function instagramCaptchaOffersSafeBrowserFallback() {
  const root=new Element('main');
  const ui=window.MessengerConnectors(root,async()=>step({type:'cookies',cookies:{fields:[{id:'captcha_token',sources:[{type:'special',name:'captcha_token'}]}]}}));
  await ui.start('instagram','instagram-password');
  assert.match(text(root),/interactive CAPTCHA/); assert.ok(button(root,'Use browser sign-in'));
  assert.equal(all(root).filter(n=>n.tag==='textarea').length,0,'never ask owner to invent CAPTCHA token');
  await ui.close();
}
(async()=>{
  const tests=[instagramBrowserAndPasswordSteps,instagramCaptchaOffersSafeBrowserFallback,delayedStartClose,competingStartsAndCloseDuringCancel,waitErrorsAreNotExpiry,pendingPollsDoNotReplaySecrets,lineQRPinAndCloseErrorFence,challengeIsHumanActionNotBlankFailure,telegramConnectsWithWizardKeys,telegramGuidedKeysWithoutWizardKeys,lineFirstRunSetup,lineSetupFailureAndClose];
  for(const test of tests) await test();
  console.log(`connector login runtime: ${tests.length} synthetic UI regressions passed`);
})().catch(e=>{console.error(e);process.exitCode=1;});
