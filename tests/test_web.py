import re
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from engine import EngineError
from web import ViewServer
from web import BrowserAuth
import messenger_addresses as addresses

TOKEN='a'*48
ORIGIN='https://wizard.example.com'
KEY='1'*64

class FakeEngine:
    relays=['wss://relay.example.com']
    def __init__(self): self.ready=False; self.calls=0; self.unlocks=0; self.delay=None
    def status(self): return {'state':'ready' if self.ready else 'setup_required','account_configured':self.ready}
    def setup(self,data): return self.setup_with_proof(data)[0]
    def setup_with_proof(self,data):
        self.calls+=1
        if data.get('action')=='lock': self.ready=False; return self.status(),False
        proved=False
        if not self.ready:
            if self.delay: self.delay()
            self.ready=True; self.unlocks+=1; proved=True
        return self.status(),proved
    def identity(self): return {'identity':{'account_id':KEY,'npub':addresses.npub_encode(KEY)}}
    def contacts(self): return {'contacts':[]}
    def lock(self): pass

class ViewBoundary(unittest.TestCase):
    def setUp(self):
        self.server=ViewServer(('127.0.0.1',0),FakeEngine(),TOKEN,[ORIGIN])
        self.temp=tempfile.TemporaryDirectory()
        self.server.static_root=Path(self.temp.name)
        (self.server.static_root/'index.html').write_text('<h1>Messenger</h1>')
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); self.temp.cleanup()
    def request(self,method,path,body=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        h={'Connection':'close', **(headers or {})}
        if body is not None and not isinstance(body,bytes): h['Content-Type']='application/json'; body=json.dumps(body)
        conn.request(method,path,body,headers=h); response=conn.getresponse()
        result=response.read(); status=response.status; result_headers=dict(response.getheaders()); conn.close()
        return status,result_headers,json.loads(result) if result_headers.get('Content-Type','').startswith('application/json') else result
    def ticket(self):
        s,_,d=self.request('POST','/api/view/ticket',{}, {'Authorization':'Bearer '+TOKEN})
        self.assertEqual(s,200); return d['result']['ticket']
    def session(self):
        # A fixture owner session, NOT a machine-issued launcher ticket.
        token, session = self.server.auth.create()
        return 'wizard_messenger_session=' + token, session['csrf']
    def owner_headers(self):
        cookie, csrf = self.session()
        return {'Cookie': cookie, 'Origin': ORIGIN, 'X-Messenger-CSRF': csrf}
    def test_unified_routes_keep_owner_cookie_csrf_and_origin_boundary(self):
        from unittest.mock import Mock
        unified = Mock()
        unified.dispatch.return_value = {'people': []}
        self.server.unified = unified
        status, _, _ = self.request('GET', '/api/unified/people')
        self.assertEqual(status, 401)
        unified.dispatch.assert_not_called()
        cookie, csrf = self.session()
        status, _, _ = self.request('POST', '/api/unified/people/id/merge', {'source_id': 'x'}, {'Cookie': cookie, 'Origin': ORIGIN})
        self.assertEqual(status, 403)
        unified.dispatch.assert_not_called()
        status, _, body = self.request('GET', '/api/unified/people', headers={'Cookie': cookie})
        self.assertEqual(status, 200)
        self.assertEqual(body['result'], {'people': []})
        status, _, _ = self.request('POST', '/api/unified/sync', {}, {'Cookie': cookie, 'Origin': ORIGIN, 'X-Messenger-CSRF': csrf})
        self.assertEqual(status, 200)
        unified.dispatch.assert_called_with('POST', '/api/unified/sync', {}, {}, None)

    def test_james_owner_any_file_raw_upload_send_and_attachment_download(self):
        import io
        from urllib.parse import quote
        from unittest.mock import Mock
        from unified import UnifiedInbox
        inbox=UnifiedInbox(Path(self.temp.name)/'unified',self.server.engine)
        self.server.unified=inbox
        inbox.matrix_token=lambda:'test-token'
        inbox.matrix_upload=Mock(return_value={'content_uri':'mxc://messenger.internal/file'})
        peer=inbox.store.identity('telegram','!peer','Peer')
        path='/api/unified/people/%s/upload?kind=file&name='%peer['person_id']+quote('../../... final\x00  report.pdf',safe='')
        data=b'%PDF-1.7\ncontent'
        self.assertEqual(self.request('PUT',path,data,{'Origin':ORIGIN})[0],401)
        cookie,csrf=self.session()
        self.assertEqual(self.request('PUT',path,data,{'Cookie':cookie,'Origin':ORIGIN})[0],403)
        headers={'Cookie':cookie,'Origin':ORIGIN,'X-Messenger-CSRF':csrf,'Content-Type':'image/png'}
        status,_,body=self.request('PUT',path,data,headers)
        self.assertEqual(status,200)
        up=body['result']
        self.assertEqual((up['mime'],up['name'],up['size']),('application/pdf','final report.pdf',len(data)))
        inbox.matrix_upload.assert_called_once_with(data,'attachment','application/pdf')
        inbox.mx=Mock(return_value={'event_id':'$file'})
        status,_,sent=self.request('POST','/api/unified/people/%s/send'%peer['person_id'],
                                   {'upload_id':up['upload_id'],'client_id':'http-file-12345678'},headers)
        self.assertEqual(status,200)
        self.assertEqual(sent['result']['message']['msgtype'],'m.file')
        response=io.BytesIO(data)
        response.headers={'Content-Type':'application/pdf'}
        with patch('unified.urlopen',return_value=response):
            status,download_headers,content=self.request('GET','/api/unified/media/%24file',headers={'Cookie':cookie})
        self.assertEqual((status,content),(200,data))
        self.assertTrue(download_headers['Content-Disposition'].startswith('attachment;'))
        self.assertEqual(download_headers['Content-Type'],'application/pdf')
        self.assertEqual(download_headers['X-Content-Type-Options'],'nosniff')
        self.assertIn('sandbox',download_headers['Content-Security-Policy'])
        status,_,body=self.request('PUT',path,b'<html>not a PDF',dict(headers,**{'Content-Type':'application/pdf'}))
        self.assertEqual((status,body['result']['mime']),(200,'application/octet-stream'))
        # View rejects oversized or empty raw bodies before calling the transport.
        for payload,h in [(b'',headers),(b'x',dict(headers,**{'Content-Length':str(25*1024*1024+1)}))]:
            status,_,body=self.request('PUT',path,payload,h)
            self.assertEqual((status,body['error']['code']),(413,'too_large'))
        self.assertEqual(inbox.matrix_upload.call_count,2)

    def test_download_header_keeps_pdf_extension_for_long_and_unicode_names(self):
        import io
        from unified import Blob
        calls=[]
        class Fake:
            wfile=io.BytesIO()
            headers={}
            def send_response(self,code): pass
            def send_header(self,k,v): calls.append((k,v))
            def end_headers(self): pass
        path=Path(self.temp.name)/'f.pdf'; path.write_bytes(b'%PDF-1.7\nx')
        for name in ('wizardos-desktop-phone-v3-2026-11-05.pdf','Résumé '+'long-'*40+'.pdf'):
            calls.clear()
            from web import ViewHandler as H
            H._blob(Fake(),Blob(path,'application/pdf',name,False))
            disposition=dict(calls)['Content-Disposition']
            self.assertTrue(disposition.startswith('attachment; filename="'),disposition)
            quoted=disposition.split('filename="')[1].split('"')[0]
            self.assertTrue(quoted.endswith('.pdf') and len(quoted)<=80,disposition)
            self.assertEqual(dict(calls)['Content-Type'],'application/pdf')

    def test_machine_key_cannot_read_or_send_messages_without_owner_grant(self):
        bearer={'Authorization':'Bearer '+TOKEN}
        for method,path,body in [('GET','/api/dms',None),('GET','/api/contacts',None),('POST','/api/dms/abc/messages',{'text':'x'}),('GET','/api/unified/people',None),('POST','/api/unified/people/p1/send',{})]:
            s,_,d=self.request(method,path,body,bearer)
            self.assertEqual((path,s,d['error']['code']),(path,403,'agent_access_off'))
        self.assertEqual(self.request('GET','/api/status',headers=bearer)[0],200)
        self.assertEqual(self.request('POST','/api/view/ticket',{},bearer)[0],200)
        log=self.server.agent_access.recent()
        self.assertTrue(log and all(e['outcome']=='blocked' for e in log))
        self.assertNotIn('abc',json.dumps(log))
    def test_only_owner_session_can_grant_and_grant_expires_to_off(self):
        bearer={'Authorization':'Bearer '+TOKEN}
        self.assertEqual(self.request('POST','/api/view/agent-access',{'mode':'read_only','minutes':60},bearer)[0],403)
        cookie,csrf=self.session()
        self.assertEqual(self.request('POST','/api/view/agent-access',{'mode':'read_only','minutes':60},{'Cookie':cookie,'Origin':ORIGIN})[0],403)
        self.assertEqual(self.request('POST','/api/view/agent-access',{'minutes':99999},{'Cookie':cookie,'Origin':ORIGIN,'X-Messenger-CSRF':csrf})[0],400)
        s,_,d=self.request('POST','/api/view/agent-access',{'mode':'read_only','minutes':60},{'Cookie':cookie,'Origin':ORIGIN,'X-Messenger-CSRF':csrf})
        self.assertEqual(s,200); self.assertTrue(d['result']['enabled'])
        self.assertNotEqual(self.request('GET','/api/dms',headers=bearer)[0],403)
        self.assertEqual(self.server.agent_access.recent()[0]['outcome'],'allowed')
        self.server.agent_access.until=0
        self.assertEqual(self.request('GET','/api/dms',headers=bearer)[0],403)
        s,_,d=self.request('GET','/api/view/agent-access',headers={'Cookie':cookie})
        self.assertEqual(s,200); self.assertFalse(d['result']['enabled'])
    def test_owner_cookie_reads_are_not_gated_or_logged(self):
        cookie,_=self.session()
        self.assertNotEqual(self.request('GET','/api/dms',headers={'Cookie':cookie})[0],403)
        self.assertEqual(self.server.agent_access.recent(),[])
    def test_static_contains_no_api_capability(self):
        s,h,b=self.request('GET','/')
        self.assertEqual(s,200); self.assertNotIn(TOKEN.encode(),b); self.assertNotIn('Set-Cookie',h)
        self.assertIn("frame-ancestors 'self'",h['Content-Security-Policy'])
    def test_every_local_file_the_page_loads_is_served(self):
        # wizard-os issue 627: index.html loaded wizard-try-features.js, but the static allow-list had no entry for it,
        # so it fell through to the API (401 JSON) and Try new features never showed.
        page=(Path(__file__).resolve().parent.parent/'static'/'index.html').read_text()
        names=[n for n in re.findall(r'(?:src|href)="([^"/:][^":]*)"',page)]
        self.assertIn('wizard-try-features.js',names)
        for name in names: (self.server.static_root/name).write_text('ok')
        for name in names:
            s,h,_=self.request('GET','/'+name)
            self.assertEqual(s,200,name); self.assertFalse(h['Content-Type'].startswith('application/json'),name)
    def test_listing_and_about(self):
        # Issue 966: the sample pictures are public files like the page; the words come with the owner's own answer.
        self.server.static_root=Path(__file__).resolve().parent.parent/'static'
        self.assertEqual(self.request('GET','/api/view/about')[0],401)
        s,_,body=self.request('GET','/api/view/about',headers={'Cookie':self.session()[0]})
        self.assertEqual((s,body['result']['maker']),(200,'Humanity Labs'))
        for shot in body['result']['listing']['screenshots']:
            s,h,_=self.request('GET','/listing/'+shot['file']); self.assertEqual((s,h['Content-Type']),(200,'image/png'))
        for path in ('/listing/','/listing/none.png','/listing/../icon.png','/listing/%2e%2e/icon.png','/listing/a/b.png','/listing/inbox.png.bak'):
            self.assertNotEqual(self.request('GET',path)[0],200,path)
    def test_offline_worker_keeps_the_page_and_follows_its_bytes(self):
        # Issue 912: sw.js is the shared WizOffline worker over Messenger's own page files; its version is their
        # content keys, so new bytes install a new shell. A missing page file means no worker (never a partial shell).
        import web
        root=self.server.static_root
        s,h,_=self.request('GET','/sw.js'); self.assertEqual(s,404)
        for name in web.OFFLINE_SHELL: (root/name).write_text('/* '+name+' */')
        s,h,body=self.request('GET','/sw.js')
        self.assertEqual(s,200); self.assertTrue(h['Content-Type'].startswith('application/javascript')); self.assertEqual(h['Cache-Control'],'no-cache')
        self.assertTrue(body.decode().rstrip().endswith('importScripts("./offline-sw.js");'))
        config=json.loads(re.search(r'WIZ_OFFLINE_CONFIG = (\{.*\});',body.decode()).group(1))
        self.assertEqual(config['prefix'],'messenger-'); self.assertEqual(config['shell'][0],'./')
        self.assertIn('unified.js',config['shell']); self.assertIn('offline-kit.js',config['shell'])
        self.assertIn('/wizard-os-home/core/app-client.js',config['data'])  # network first, kept for no connection
        self.assertEqual(config['stamped']['param'],'v')
        (root/'unified.js').write_text('/* changed */')
        changed=json.loads(re.search(r'WIZ_OFFLINE_CONFIG = (\{.*\});',self.request('GET','/sw.js')[2].decode()).group(1))
        self.assertNotEqual(changed['version'],config['version'])
        for name in ('offline-kit.js','offline-sw.js'): self.assertEqual(self.request('GET','/'+name)[0],200)
        # A box with push on: the one worker on the app's scope also carries the push handlers.
        self.assertNotIn(b'push-service-worker.js',body)
        self.assertTrue(web.offline_worker(root,push=True).decode().rstrip().endswith('importScripts("./push-service-worker.js");'))

    def test_vendored_offline_kit_matches_wizard_ux(self):
        # Issue 912: static/offline-kit.js and offline-sw.js are wizard-ux's files byte for byte; a change goes through
        # wizard-ux first, then both copies and tests/fixtures/offline-kit-source.json move together.
        import hashlib
        source=json.loads((Path(__file__).parent/'fixtures'/'offline-kit-source.json').read_text())
        self.assertEqual(source['repo'],'humanitylabs-org/wizard-ux')
        for name,digest in source['files'].items():
            self.assertEqual(hashlib.sha256((Path(__file__).parent.parent/'static'/name).read_bytes()).hexdigest(),digest,name)

    def test_static_files_are_compressed_versioned_and_cached(self):
        # Issue 482: every open downloaded ~1 MB of uncompressed script again (no-store, no encoding).
        import gzip
        root=self.server.static_root
        (root/'index.html').write_text('<link rel="stylesheet" href="unified.css">\n<script src="/wizard-os-home/core/app-client.js" defer></script>\n<script src="unified.js" defer></script>')
        script=('function hello() { return "messenger"; }\n'*400).encode(); (root/'unified.js').write_bytes(script)
        (root/'unified.css').write_text('.u-row { color: red; }\n'*200)
        s,h,page=self.request('GET','/',headers={'Accept-Encoding':'gzip, deflate, br'})
        self.assertEqual(s,200); self.assertEqual(h['Content-Encoding'],'gzip'); self.assertEqual(h['Cache-Control'],'no-cache')
        self.assertIn('Accept-Encoding',h['Vary'])
        page=gzip.decompress(page).decode()
        key=re.search(r'src="unified\.js\?v=([0-9a-f]{16})"',page).group(1)
        self.assertRegex(page,r'href="unified\.css\?v=[0-9a-f]{16}"')
        self.assertIn('src="/wizard-os-home/core/app-client.js"',page)  # Wizard's own files are not Messenger's to key
        # The keyed file: gzip, cached for a year, the same bytes once decoded.
        s,h,body=self.request('GET','/unified.js?v='+key,headers={'Accept-Encoding':'gzip'})
        self.assertEqual(s,200); self.assertEqual(h['Content-Encoding'],'gzip')
        self.assertEqual(h['Cache-Control'],'public, max-age=31536000, immutable')
        self.assertEqual(gzip.decompress(body),script); self.assertLess(len(body),len(script)//4)
        self.assertEqual(int(h['Content-Length']),len(body))
        # No gzip asked (or refused): the plain bytes.
        for accept in (None,'identity','gzip;q=0'):
            s,h,body=self.request('GET','/unified.js?v='+key,headers={'Accept-Encoding':accept} if accept else {})
            self.assertEqual(s,200); self.assertNotIn('Content-Encoding',h); self.assertEqual(body,script)
        # An unchanged page is answered 304 with nothing to download.
        etag=self.request('GET','/',headers={'Accept-Encoding':'gzip'})[1]['ETag']
        s,h,body=self.request('GET','/',headers={'Accept-Encoding':'gzip','If-None-Match':etag})
        self.assertEqual(s,304); self.assertEqual(body,b'')
        # A stale or missing key is checked again every open, never kept for a year.
        for path in ('/unified.js','/unified.js?v=0000000000000000'):
            self.assertEqual(self.request('GET',path)[1]['Cache-Control'],'no-cache')
        # A release (new bytes) gives the page a new key, so the next open runs the new code.
        time.sleep(0.01); (root/'unified.js').write_bytes(script+b'// next release\n')
        s,_,page=self.request('GET','/')
        self.assertEqual(s,200)
        new=re.search(r'src="unified\.js\?v=([0-9a-f]{16})"',page.decode()).group(1)
        self.assertNotEqual(new,key)
        self.assertEqual(self.request('GET','/unified.js?v='+new)[2],script+b'// next release\n')
    def test_session_cannot_be_created_without_ticket(self):
        for body in [{},{'ticket':None},{'ticket':''},{'ticket':'unknown'}]:
            self.assertEqual(self.request('POST','/api/view/session',body,{'Origin':ORIGIN})[0],401)
    def test_tickets_require_api_authority_and_are_one_use(self):
        self.assertEqual(self.request('POST','/api/view/ticket',{})[0],401)
        ticket=self.ticket()
        self.assertEqual(self.request('POST','/api/view/session',{'ticket':ticket},{'Origin':ORIGIN})[0],200)
        self.assertEqual(self.request('POST','/api/view/session',{'ticket':ticket},{'Origin':ORIGIN})[0],401)
    def test_ticket_exchange_requires_allowed_origin(self):
        ticket=self.ticket()
        self.assertEqual(self.request('POST','/api/view/session',{'ticket':ticket})[0],403)
        self.assertEqual(self.request('POST','/api/view/session',{'ticket':ticket},{'Origin':'https://evil.example'})[0],403)
    def test_cookie_status_and_identity(self):
        cookie,csrf=self.session()
        self.assertEqual(self.request('GET','/api/status',headers={'Cookie':cookie})[0],200)
        s,_,d=self.request('GET','/api/view/session',headers={'Cookie':cookie})
        self.assertEqual(s,200); self.assertEqual(d['result']['csrf_token'],csrf)
        s,_,d=self.request('GET','/api/identity',headers={'Cookie':cookie})
        self.assertEqual(s,200); self.assertEqual(addresses.decode_address(d['result']['identity']['nprofile'])['pubkey'],KEY)
    def test_cookie_write_requires_csrf_and_origin(self):
        cookie,csrf=self.session()
        self.assertEqual(self.request('POST','/api/setup',{}, {'Cookie':cookie,'Origin':ORIGIN})[0],403)
        self.assertEqual(self.request('POST','/api/setup',{}, {'Cookie':cookie,'X-Messenger-CSRF':csrf})[0],403)
        self.assertEqual(self.request('POST','/api/setup',{'action':'lock'}, {'Cookie':cookie,'Origin':ORIGIN,'X-Messenger-CSRF':csrf})[0],200)
    def test_bad_bearer_does_not_fall_back_to_cookie(self):
        cookie,_=self.session()
        self.assertEqual(self.request('GET','/api/status',headers={'Cookie':cookie,'Authorization':'Bearer bad'})[0],401)
    def test_cookie_cannot_mint_tickets(self):
        cookie,csrf=self.session()
        self.assertEqual(self.request('POST','/api/view/ticket',{}, {'Cookie':cookie,'Origin':ORIGIN,'X-Messenger-CSRF':csrf})[0],401)
    def test_cross_site_and_traversal_rejected(self):
        cookie,_=self.session()
        self.assertEqual(self.request('GET','/api/status',headers={'Cookie':cookie,'Sec-Fetch-Site':'cross-site'})[0],403)
        for path in ['/../engine.py','/%2e%2e/engine.py','/engine.py']:
            self.assertNotEqual(self.request('GET',path)[0],200)
    def test_gateway_html_never_mints_owner_cookie_or_exposes_token(self):
        s,h,b=self.request('GET','/',headers={'Authorization':'Bearer '+TOKEN})
        self.assertEqual(s,200); self.assertNotIn('Set-Cookie',h); self.assertNotIn(TOKEN.encode(),b)
    def test_resolve_contact_uses_same_boundary(self):
        cookie,csrf=self.session()
        s,_,d=self.request('POST','/api/resolve-contact',{'address':addresses.npub_encode(KEY)},{'Cookie':cookie,'Origin':ORIGIN,'X-Messenger-CSRF':csrf})
        self.assertEqual(s,200); self.assertEqual(d['result']['pubkey'],KEY)
    def test_standard_mcp_needs_no_capability_but_cannot_read_or_send_messages(self):
        s,_,d=self.request('POST','/mcp',{'jsonrpc':'2.0','id':1,'method':'tools/list'})
        self.assertEqual(s,200)
        self.assertEqual({t['name'] for t in d['result']['tools']},{'messenger_status','messenger_public_identity'})
        s,_,d=self.request('POST','/mcp',{'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'messenger_send','arguments':{}}})
        self.assertEqual(s,200); self.assertIn('error',d)
        self.assertEqual(self.request('GET','/api/dms')[0],401)
    def test_first_open_without_owner_proof_opens_setup_not_a_setup_link(self):
        # Issue 214: a fresh install on a Wizard with no platform owner proof used to ask for a setup link nothing
        # could produce. It now gets a setup-only session that can create the first address and nothing else.
        s,h,d=self.request('GET','/api/view/session',headers={'Origin':ORIGIN})
        self.assertEqual(s,200,d); self.assertIn('HttpOnly',h['Set-Cookie'])
        owner={'Cookie':h['Set-Cookie'].split(';')[0],'Origin':ORIGIN,'X-Messenger-CSRF':d['result']['csrf_token']}
        self.assertNotIn('media_ticket',d['result'])
        self.assertEqual(self.request('GET','/api/dms',headers=owner)[0],403)
        self.assertEqual(self.request('GET','/api/status',headers=owner)[0],200)
        password='fresh-install-fixture-passphrase'
        self.assertEqual(self.request('POST','/api/setup',{'action':'create','vault_password':password},owner)[0],200)
        self.server.auth.verify_password(password)
        # The setup cookie never becomes an owner session, and the next browser must use the passphrase.
        self.assertEqual(self.request('GET','/api/dms',headers=owner)[0],403)
        s,_,d=self.request('GET','/api/view/session',headers={'Origin':ORIGIN})
        self.assertEqual((s,d['error']['code']),(401,'session_unlock_required'))
        s,_,d=self.request('POST','/api/view/unlock',{'vault_password':password},{'Origin':ORIGIN})
        self.assertEqual(s,200); self.assertIn('csrf_token',d['result'])
    def test_first_setup_session_is_never_given_to_a_bearer_or_another_site(self):
        s,h,_=self.request('GET','/api/view/session',headers={'Authorization':'Bearer '+TOKEN})
        self.assertNotIn('Set-Cookie',h)
        s,h,d=self.request('GET','/api/view/session',headers={'Origin':'https://evil.example'})
        self.assertEqual(s,403); self.assertNotIn('Set-Cookie',h)
        s,h,d=self.request('GET','/api/view/session',headers={'Sec-Fetch-Site':'cross-site'})
        self.assertEqual(s,403); self.assertNotIn('Set-Cookie',h)
    def test_second_first_setup_cannot_replace_the_first_address(self):
        a=self.request('GET','/api/view/session',headers={'Origin':ORIGIN})
        b=self.request('GET','/api/view/session',headers={'Origin':ORIGIN})
        first={'Cookie':a[1]['Set-Cookie'].split(';')[0],'Origin':ORIGIN,'X-Messenger-CSRF':a[2]['result']['csrf_token']}
        second={'Cookie':b[1]['Set-Cookie'].split(';')[0],'Origin':ORIGIN,'X-Messenger-CSRF':b[2]['result']['csrf_token']}
        self.assertEqual(self.request('POST','/api/setup',{'action':'create','vault_password':'first-owner-passphrase-1'},first)[0],200)
        self.assertEqual(self.request('POST','/api/setup',{'action':'create','vault_password':'second-guess-passphrase'},second)[0],403)
        self.server.auth.verify_password('first-owner-passphrase-1')
    def test_operator_setup_links_still_require_the_link(self):
        with patch.dict(os.environ,{'MESSENGER_PROVISION_OWNER_ENROLLMENT':'1'}):
            s,h,d=self.request('GET','/api/view/session')
        self.assertEqual(s,401); self.assertEqual(d['error']['code'],'setup_link_required'); self.assertNotIn('Set-Cookie',h)
        self.assertEqual(self.request('GET','/api/identity')[0],401)
    def test_existing_account_can_sign_in_without_install_ticket(self):
        password='test-fixture-passphrase-123'
        self.assertEqual(self.request('POST','/api/setup',{'action':'create','vault_password':password},self.owner_headers())[0],200)
        s,_,d=self.request('GET','/api/view/session')
        self.assertEqual(s,401); self.assertEqual(d['error']['code'],'session_unlock_required')
        self.assertEqual(self.request('POST','/api/view/unlock',{'vault_password':'wrong-fixture-passphrase'},{'Origin':ORIGIN})[0],401)
        s,h,d=self.request('POST','/api/view/unlock',{'vault_password':password},{'Origin':ORIGIN})
        self.assertEqual(s,200); self.assertIn('HttpOnly',h['Set-Cookie']); self.assertIn('csrf_token',d['result'])
    def test_signup_and_import_do_not_have_anonymous_bypasses(self):
        self.assertEqual(self.request('POST','/api/view/unlock',{'vault_password':'some-test-fixture-passphrase'},{'Origin':ORIGIN})[0],401)
        self.assertEqual(self.request('POST','/api/setup',{'action':'create','vault_password':'some-test-fixture-passphrase'},{'Origin':ORIGIN})[0],401)
        self.assertEqual(self.request('POST','/api/setup',{'action':'import'},self.owner_headers())[0],400)
    def test_owner_verifier_does_not_change_when_provider_is_unlocked(self):
        password='test-fixture-passphrase-123'
        self.server.auth.remember_password(password)
        self.assertEqual(self.request('POST','/api/setup',{'action':'unlock','vault_password':'a-different-test-passphrase'},self.owner_headers())[0],401)
        self.server.auth.verify_password(password)
    def test_lock_with_password_never_records_a_verifier(self):
        s,_,_=self.request('POST','/api/setup',{'action':'lock','vault_password':'chosen-but-never-provider-proved'},self.owner_headers())
        self.assertEqual(s,200); self.assertIsNone(self.server.auth.credential)
        self.assertEqual(self.request('POST','/api/view/unlock',{'vault_password':'chosen-but-never-provider-proved'},{'Origin':ORIGIN})[0],401)
    def test_invalid_password_is_rejected_before_any_engine_side_effect(self):
        s,_,d=self.request('POST','/api/setup',{'action':'create','vault_password':'line-one-passphrase\nline-two'},self.owner_headers())
        self.assertEqual(s,400); self.assertEqual(d['error']['code'],'invalid_vault_password')
        self.assertEqual(self.server.engine.calls,0); self.assertIsNone(self.server.auth.credential)
    def test_concurrent_initial_setup_records_only_the_proved_password(self):
        gate=threading.Event(); started=threading.Event()
        def delay(): started.set(); gate.wait(3)
        self.server.engine.delay=delay
        results={}
        def setup(name,password):
            results[name]=self.request('POST','/api/setup',{'action':'create','vault_password':password},self.owner_headers())[0]
        a=threading.Thread(target=setup,args=('a','proved-first-passphrase-123')); a.start(); started.wait(3)
        b=threading.Thread(target=setup,args=('b','unproved-second-passphrase')); b.start()
        gate.set(); a.join(5); b.join(5)
        self.assertEqual(results,{'a':200,'b':401}); self.assertEqual(self.server.engine.unlocks,1)
        self.server.auth.verify_password('proved-first-passphrase-123')
        with self.assertRaises(EngineError): self.server.auth.verify_password('unproved-second-passphrase')

    def test_fingerprint_reopens_a_ready_vault_but_never_a_locked_one(self):
        from test_passkey import Phone
        import passkey
        rp='wizard.example.com'; phone=Phone()
        self.assertEqual(self.request('POST','/api/view/passkey/register-options',{},{'Origin':ORIGIN})[0],401)
        self.assertEqual(self.request('POST','/api/view/passkey/register-options',{},{'Authorization':'Bearer '+TOKEN})[0],403)
        cookie,csrf=self.session(); self.server.engine.ready=True
        h={'Origin':ORIGIN,'Cookie':cookie,'X-Messenger-CSRF':csrf}
        s,_,d=self.request('POST','/api/view/passkey/register-options',{},h); self.assertEqual(s,200)
        s,_,d=self.request('POST','/api/view/passkey/register',phone.create(d['result']),h)
        self.assertEqual(s,200); self.assertTrue(d['result']['enabled'])
        s,_,d=self.request('GET','/api/view/passkey',headers={'Origin':ORIGIN}); self.assertTrue(d['result']['enabled'])
        s,_,d=self.request('POST','/api/view/passkey/unlock-options',{},{'Origin':ORIGIN}); self.assertEqual(s,200)
        s,hdr,d=self.request('POST','/api/view/passkey/unlock',phone.get(d['result']),{'Origin':ORIGIN})
        self.assertEqual(s,200); self.assertIn('Max-Age=2592000',hdr['Set-Cookie']); self.assertTrue(d['result']['csrf_token'])
        self.assertEqual(self.request('GET','/api/status',headers={'Cookie':hdr['Set-Cookie'].split(';')[0]})[0],200)
        self.assertEqual(self.request('POST','/api/view/passkey/unlock-options',{},{'Origin':'https://evil.example'})[0],403)
        self.server.engine.ready=False  # restart or Lock: only the passphrase opens the vault
        s,_,d=self.request('POST','/api/view/passkey/unlock-options',{},{'Origin':ORIGIN})
        s,_,d=self.request('POST','/api/view/passkey/unlock',phone.get(d['result']),{'Origin':ORIGIN})
        self.assertEqual((s,d['error']['code']),(401,'passkey_vault_locked'))

class PersistentBrowserAuth(unittest.TestCase):
    def test_long_bootstrap_ticket_cannot_open_a_configured_account(self):
        auth=BrowserAuth(); ticket=auth.ticket(bootstrap=True)
        with self.assertRaises(EngineError): auth.create(ticket)
        ticket=auth.ticket(bootstrap=True)
        cookie,session=auth.create(ticket,allow_bootstrap=True)
        self.assertIsNotNone(auth.lookup(cookie))
    def test_restart_preserves_hashes_without_password_or_cookie_plaintext(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'auth.json'; auth=BrowserAuth(path)
            password='test-fixture-passphrase-123'; auth.remember_password(password)
            ticket=auth.ticket(); cookie,session=auth.create(ticket)
            raw=path.read_text()
            self.assertNotIn(password,raw); self.assertNotIn(cookie,raw); self.assertNotIn(ticket,raw)
            reloaded=BrowserAuth(path); reloaded.verify_password(password)
            self.assertEqual(reloaded.lookup(cookie)['csrf'],session['csrf'])
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
    def test_full_session_table_drops_the_oldest_instead_of_locking_the_owner_out(self):
        auth=BrowserAuth(); first,_=auth.create()
        for _ in range(300): newest,_=auth.create()
        self.assertEqual(len(auth.sessions),256)
        self.assertIsNone(auth.lookup(first)); self.assertIsNotNone(auth.lookup(newest))
    def test_sessions_in_use_slide_forward(self):
        import web
        auth=BrowserAuth(); token,session=auth.create()
        self.assertFalse(auth.renew(token))  # fresh: nothing to do
        session['expires']=time.time()+3600
        self.assertTrue(auth.renew(token)); self.assertGreater(auth.lookup(token)['expires'],time.time()+web.SESSION_SECONDS-60)
        self.assertFalse(auth.renew('unknown'))
    def test_guessing_is_rate_limited(self):
        auth=BrowserAuth(); auth.remember_password('test-fixture-passphrase-123')
        for _ in range(6):
            with self.assertRaises(EngineError) as exc: auth.verify_password('a-different-test-passphrase',True)
            self.assertEqual(exc.exception.code,'vault_unlock_failed')
        with self.assertRaises(EngineError) as exc: auth.verify_password('test-fixture-passphrase-123',True)
        self.assertEqual(exc.exception.code,'login_rate_limited')

class AddressCodec(unittest.TestCase):
    def test_npub_round_trip_and_nprofile_hints(self):
        code=addresses.npub_encode(KEY)
        self.assertEqual(addresses.decode_address(code)['pubkey'],KEY)
        profile=addresses.nprofile_encode(KEY,['wss://relay.example.com'])
        self.assertEqual(addresses.decode_address(profile),{'pubkey':KEY,'npub':code,'relays':['wss://relay.example.com']})
    def test_bad_checksum_and_secret_inputs_rejected(self):
        code=addresses.npub_encode(KEY)
        for value in [code[:-1]+'x','nsec1anything',' '+code,code.upper(),'https://example.com/','A'*64]:
            with self.assertRaises(EngineError): addresses.resolve(value)
    def test_nip05_private_dns_never_connects(self):
        answers=[(2,1,6,'',('127.0.0.1',443))]
        with patch('socket.getaddrinfo',return_value=answers),patch('socket.socket') as sock:
            with self.assertRaises(EngineError) as exc: addresses.resolve('user@example.com')
            self.assertEqual(exc.exception.code,'address_lookup_forbidden'); sock.assert_not_called()
    def test_nip05_mixed_public_private_answers_rejected(self):
        answers=[(2,1,6,'',('1.1.1.1',443)),(2,1,6,'',('169.254.169.254',443))]
        with patch('socket.getaddrinfo',return_value=answers):
            with self.assertRaises(EngineError): addresses.resolve('user@example.com')
    def test_nip05_does_not_follow_redirects(self):
        with patch('messenger_addresses.PinnedHTTPS') as http:
            response=http.return_value.getresponse.return_value; response.status=302
            with self.assertRaises(EngineError) as exc: addresses.resolve('user@example.com')
            self.assertEqual(exc.exception.code,'address_not_found')
            http.return_value.request.assert_called_once()
    def test_nip05_existing_mapping(self):
        with patch('messenger_addresses.PinnedHTTPS') as http:
            response=http.return_value.getresponse.return_value; response.status=200
            response.read.return_value=json.dumps({'names':{'user':KEY},'relays':{KEY:['wss://relay.example.com']}}).encode()
            result=addresses.resolve('user@example.com')
            self.assertTrue(result['nip05_verified']); self.assertEqual(result['pubkey'],KEY)

if __name__=='__main__': unittest.main()

class SameHostOrigin(unittest.TestCase):
    def test_no_configured_origin_accepts_only_the_page_own_address(self):
        server=ViewServer(('127.0.0.1',0),FakeEngine(),TOKEN,[])
        t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
        try:
            def post(origin,host):
                c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
                c.request('POST','/api/view/session',json.dumps({'ticket':'x'}),{'Content-Type':'application/json','Origin':origin,'Host':host})
                r=c.getresponse(); r.read(); c.close(); return r.status
            self.assertEqual(post('https://box.example','box.example'),401)  # origin passes; bad ticket
            self.assertEqual(post('https://evil.example','box.example'),403)
            self.assertEqual(post('https://box.example:8443','box.example'),403)
        finally:
            server.shutdown(); server.server_close()
