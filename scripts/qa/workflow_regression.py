"""Financial/stock lifecycle checks; invoked only against the disposable acceptance database."""
import datetime, hashlib, hmac, json, os, re, socketserver, subprocess, time, uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
import httpx, psycopg


def run(ctx):
    client, call, record, dsn = (ctx[k] for k in ('client','call','record','dsn'))
    variant, address = ctx['variant'],ctx['address']
    def sql(query,args=()):
        with psycopg.connect(dsn,autocommit=True) as db:
            result=db.execute(query,args)
            return result.fetchall() if result.description else []
    def wait(predicate):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if predicate():return True
            time.sleep(.15)
        return False
    def order(method='COD',quantity=1):
        return call('POST','/api/v1/orders',expected=(201,),json={'requestId':str(uuid.uuid4()),'addressId':address['id'],'items':[{'variantId':str(variant),'quantity':quantity}],'paymentMethod':method})
    def send_bank(reference,amount,direction='in'):
        payload={'id':int(time.time()*1000000),'gateway':'VCB','transactionDate':datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),'accountNumber':'123456','code':'','content':reference,'description':'Isolated lifecycle test','transferType':direction,'transferAmount':int(amount),'referenceCode':'TEST-'+uuid.uuid4().hex[:12]}
        raw=json.dumps(payload).encode();timestamp=str(int(time.time()))
        signature='sha256='+hmac.new(b'acceptance-sepay',timestamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
        return client.post('/api/v1/webhooks/sepay',headers={'Content-Type':'application/json','X-SePay-Timestamp':timestamp,'X-SePay-Signature':signature},content=raw)
    def transition(order_id,status):
        return call('PATCH',f'/api/v1/admin/orders/{order_id}/status',json={'status':status})
    def new_return(order_id,quantity=1):
        item=str(sql('select id from sales.order_items where order_id=%s',(order_id,))[0][0])
        return call('POST','/api/v1/returns',expected=(201,),json={'orderId':order_id,'reason':'SIZE','items':[{'orderItemId':item,'quantity':quantity,'reason':'Size'}]})
    def returned_status(r,status,items=None):
        return call('PATCH',f"/api/v1/admin/returns/{r['id']}/status",json={'status':status,'items':items})

    before=ctx['stock']()
    exp=order('VIETQR');eid=exp['id']
    reference,amount=sql('select transaction_ref,amount from sales.payments where order_id=%s',(eid,))[0]
    record('unpaid-bank-order-cannot-enter-fulfillment',client.patch(f'/api/v1/admin/orders/{eid}/status',json={'status':'CONFIRMED'}).status_code==409)
    sql("update sales.payments set expires_at=now()-interval '1 second' where order_id=%s",(eid,))
    record('expired-payment-cancels-order-and-restores-stock',wait(lambda:sql('select order_status,payment_status from sales.orders where id=%s',(eid,))[0]==('CANCELLED','CANCELLED') and ctx['stock']()==before))
    late=send_bank(reference,amount)
    record('late-bank-credit-requires-reconciliation',late.status_code==201 and sql('select match_status from sales.bank_transactions order by created_at desc limit 1')[0][0]=='LATE_PAYMENT')
    record('expiry-replay-does-not-duplicate-restoration',sql("select count(*) from sales.integration_outbox where aggregate_id=%s and event_type='sales.inventory.restore-requested.v1'",(eid,))[0][0]==1)

    cod=order(quantity=2);oid=cod['id']
    sql("update sales.payments set expires_at=now()-interval '1 hour' where order_id=%s",(oid,))
    record('order-status-cannot-skip-shipping-stages',client.patch(f'/api/v1/admin/orders/{oid}/status',json={'status':'DELIVERED'}).status_code==409)
    for status in ('CONFIRMED','PACKING','SHIPPING','DELIVERED'):transition(oid,status)
    record('cod-delivery-records-payment-and-return-window',sql("select o.payment_status,p.status,o.delivered_at is not null,o.return_eligible_until>o.delivered_at from sales.orders o join sales.payments p on p.order_id=o.id where o.id=%s",(oid,))[0]==('PAID','PAID',True,True))
    record('delivered-order-cannot-reopen',client.patch(f'/api/v1/admin/orders/{oid}/status',json={'status':'PACKING'}).status_code==409)
    rr=new_return(oid);item=rr['items'][0]
    record('return-quantity-cannot-exceed-remaining',client.post('/api/v1/returns',json={'orderId':oid,'reason':'SIZE','items':[{'orderItemId':item['orderItemId'],'quantity':2}]}).status_code==409)
    returned_status(rr,'APPROVED')
    good={'returnItemId':item['id'],'conditionStatus':'LIKE_NEW','resolution':'REFUND','refundAmount':100000}
    path=f"/api/v1/admin/returns/{rr['id']}/status"
    record('receiving-requires-all-item-resolutions',client.patch(path,json={'status':'RECEIVED','items':[]}).status_code==400)
    record('return-refund-cannot-exceed-line-paid-value',client.patch(path,json={'status':'RECEIVED','items':[dict(good,refundAmount=100001)]}).status_code==400)
    record('unsupported-exchange-is-not-silently-accepted',client.patch(path,json={'status':'RECEIVED','items':[dict(good,resolution='EXCHANGE')]}).status_code==400)
    record('damaged-stock-cannot-be-marked-sellable',client.patch(path,json={'status':'RECEIVED','items':[dict(good,conditionStatus='DAMAGED',restock=True)]}).status_code==400)
    stock_before=ctx['stock']()[0]
    returned_status(rr,'RECEIVED',[good])
    record('received-sellable-return-restocks-once',wait(lambda:ctx['stock']()[0]==stock_before+1 and sql('select restocked from sales.return_items where id=%s',(item['id'],))[0][0]))
    returned_status(rr,'RECEIVED',[good])
    # Catalog response replay simulates the acknowledgement being lost.
    body={'orderId':oid,'returnId':rr['id'],'variantId':str(variant),'quantity':1}
    with httpx.Client(trust_env=False) as catalog:
        replay=catalog.post(f"http://127.0.0.1:8922/internal/v1/inventory/returns/{item['id']}/restock",headers={'X-Internal-Service-Token':'acceptance-catalog'},json=body)
        altered=catalog.post(f"http://127.0.0.1:8922/internal/v1/inventory/returns/{item['id']}/restock",headers={'X-Internal-Service-Token':'acceptance-catalog'},json=dict(body,quantity=2))
    record('restock-replay-idempotent-and-conflicting-input-rejected',replay.status_code==204 and altered.status_code==409 and ctx['stock']()[0]==stock_before+1)
    record('return-cannot-be-marked-refunded-without-payment',client.patch(path,json={'status':'REFUNDED'}).status_code==409)
    refund=call('POST',f"/api/v1/admin/returns/{rr['id']}/refund",expected=(201,),json={});rid=refund['id']
    replay=call('POST',f"/api/v1/admin/returns/{rr['id']}/refund",expected=(201,),json={})
    record('refund-creation-idempotent',replay['id']==rid)
    record('generic-refund-status-cannot-complete-transfer',client.patch(f'/api/v1/admin/refunds/{rid}/status',json={'status':'COMPLETED'}).status_code==400)
    record('refund-processing-requires-bank-destination',client.patch(f'/api/v1/admin/refunds/{rid}/status',json={'status':'PROCESSING'}).status_code==409)
    destination={'bankCode':'VCB','bankName':'Test Bank','accountNumber':'987654321','accountName':'Acceptance Test'}
    call('PUT',f'/api/v1/refunds/{rid}/destination',json=destination)
    record('manual-refund-requires-payment-reference',client.post(f'/api/v1/admin/refunds/{rid}/manual-confirmation',json={'reference':' '}).status_code==400)
    def confirm(_):
        with httpx.Client(base_url=str(client.base_url),headers=dict(client.headers),trust_env=False,timeout=20) as c:
            return c.post(f'/api/v1/admin/refunds/{rid}/manual-confirmation',json={'reference':'ISOLATED-REFUND-1'}).status_code
    with ThreadPoolExecutor(max_workers=3) as pool:responses=list(pool.map(confirm,range(3)))
    record('concurrent-refund-confirmation-is-once-only',responses==[200]*3 and sql("select count(*) from sales.integration_outbox where aggregate_id=%s and event_type='sales.refund.completed.v1'",(rid,))[0][0]==1)
    record('partial-refund-updates-payment-order-and-return',sql('select payment_status from sales.orders where id=%s',(oid,))[0][0]=='PARTIALLY_REFUNDED' and call('GET',f"/api/v1/returns/{rr['id']}")['status']=='REFUNDED')
    second=new_return(oid);returned_status(second,'APPROVED')
    secondline=second['items'][0]
    returned_status(second,'RECEIVED',[{'returnItemId':secondline['id'],'conditionStatus':'DAMAGED','resolution':'REFUND','refundAmount':100000}])
    r2=call('POST',f"/api/v1/admin/returns/{second['id']}/refund",expected=(201,),json={})
    call('PUT',f"/api/v1/refunds/{r2['id']}/destination",json=destination)
    debit=send_bank(r2['refundCode'],r2['amount'],'out')
    record('bank-refund-completes-return-and-full-order-refund',debit.status_code==201 and sql('select payment_status from sales.orders where id=%s',(oid,))[0][0]=='REFUNDED' and call('GET',f"/api/v1/returns/{second['id']}")['status']=='REFUNDED')
    record('damaged-return-does-not-enter-sellable-stock',ctx['stock']()[0]==stock_before+1 and sql('select restocked from sales.return_items where id=%s',(secondline['id'],))[0][0] is False)
    sql("update sales.orders set return_eligible_until=now()-interval '1 day' where id=%s",(oid,))
    record('expired-return-window-rejected',client.post('/api/v1/returns',json={'orderId':oid,'reason':'SIZE','items':[{'orderItemId':item['orderItemId'],'quantity':1}]}).status_code==409)
    mail_checks(ctx,sql,wait)


def mail_checks(ctx,sql,wait):
    messages=[]
    class SMTP(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b'220 local-acceptance-smtp\r\n');data=[];reading=False
            while line:=self.rfile.readline():
                if reading:
                    if line==b'.\r\n':messages.append(b''.join(data).decode('utf-8',errors='replace'));reading=False;self.wfile.write(b'250 accepted\r\n')
                    else:data.append(line)
                elif line.upper().startswith(b'DATA'):reading=True;data=[];self.wfile.write(b'354 send message\r\n')
                elif line.upper().startswith(b'QUIT'):self.wfile.write(b'221 bye\r\n');break
                else:self.wfile.write(b'250 OK\r\n')
    smtp=socketserver.ThreadingTCPServer(('127.0.0.1',2525),SMTP);smtp.daemon_threads=True
    Thread(target=smtp.serve_forever,daemon=True).start()
    root,base,record=ctx['root'],ctx['base'],ctx['record']
    env=base.copy();env.update({'IDENTITY_DATABASE_URL':'jdbc:postgresql://127.0.0.1:55432/checkout_regression?currentSchema=identity','IDENTITY_DB_USERNAME':'identity_app','IDENTITY_DB_PASSWORD':'acceptance-app-only','SERVER_PORT':'8927','IDENTITY_RESET_MAIL_ENABLED':'true','SPRING_MAIL_HOST':'127.0.0.1','SPRING_MAIL_PORT':'2525','SPRING_MAIL_PROPERTIES_MAIL_SMTP_AUTH':'false','SPRING_MAIL_PROPERTIES_MAIL_SMTP_STARTTLS_ENABLE':'false'})
    cp=str(root/'identity-service/target/classes')+';'+(root/'identity-service/target/acceptance-classpath.txt').read_text().strip()
    log=(ctx['folder']/'identity-mail.log').open('w',encoding='utf-8');ctx['handles'].append(log)
    process=subprocess.Popen([str(ctx['Path'](os.environ.get('JAVA_HOME','C:/Program Files/Java/jdk-21'))/'bin/java.exe'),'-cp',cp,'com.dunghaiquyen.identity.IdentityServiceApplication'],cwd=root/'identity-service',env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
    ctx['processes'].append(process)
    try:
        with httpx.Client(base_url='http://127.0.0.1:8927',trust_env=False,timeout=20) as c:
            deadline=time.monotonic()+90
            while True:
                try:
                    if c.get('/actuator/health').status_code==200:break
                except httpx.HTTPError:pass
                if time.monotonic()>deadline:raise RuntimeError('Mail-enabled identity did not start')
                time.sleep(.3)
            email=ctx['user']['email']
            def forgot():
                before=len(messages);response=c.post('/api/v1/auth/forgot-password',json={'email':email})
                if response.status_code!=200 or not wait(lambda:len(messages)>before):raise RuntimeError('Local reset email was not delivered')
                match=re.search(r'token=([a-zA-Z0-9-]+)',messages[-1])
                if not match:raise RuntimeError('Reset email lacks a usable token')
                return match.group(1)
            first=forgot();second=forgot()
            record('smtp-reset-email-delivered-to-local-test-sink',first!=second)
            record('new-reset-link-invalidates-previous-link',c.post('/api/v1/auth/reset-password',json={'token':first,'password':'NewAcceptance12345'}).status_code==422)
            changed=c.post('/api/v1/auth/reset-password',json={'token':second,'password':'NewAcceptance12345'})
            record('reset-password-from-delivered-email',changed.status_code==200)
            record('reset-link-cannot-be-reused',c.post('/api/v1/auth/reset-password',json={'token':second,'password':'OtherAcceptance12345'}).status_code==422)
            old=c.post('/api/v1/auth/login',json={'email':email,'password':ctx['user']['password']})
            new=c.post('/api/v1/auth/login',json={'email':email,'password':'NewAcceptance12345'})
            record('old-password-rejected-new-password-accepted',old.status_code==401 and new.status_code==200)
            refresh=c.post('/api/v1/auth/refresh',json={'refreshToken':ctx['admin']['tokens']['refreshToken']})
            record('password-reset-revokes-existing-refresh-sessions',refresh.status_code==401)
            expired=forgot();sql("update identity.password_reset_tokens set expires_at=now()-interval '1 minute' where used_at is null")
            record('expired-reset-link-rejected',c.post('/api/v1/auth/reset-password',json={'token':expired,'password':'NoAcceptance12345'}).status_code==422)
            record('google-login-disabled-without-client-configuration',c.post('/api/v1/auth/google',json={'credential':'dummy'}).status_code==503)
    finally:
        process.terminate();process.wait(timeout=10);smtp.shutdown();smtp.server_close()
