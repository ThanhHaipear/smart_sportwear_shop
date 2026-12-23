import json,os,subprocess,time,uuid,hmac,hashlib,datetime,sys
from pathlib import Path
import httpx,psycopg
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread

root=Path(__file__).resolve().parents[2]
folder=root/'tmp'/'product-fixes-acceptance'
folder.mkdir(exist_ok=True)
dsn='postgresql://postgres:acceptance-local-only@127.0.0.1:55432/checkout_regression'
processes=[]; handles=[]; steps=[]
proxy=None
fail_confirmation=False

class CatalogProxy(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def forward(self):
        global fail_confirmation
        body=b''
        if 'chunked' in self.headers.get('Transfer-Encoding','').lower():
            while True:
                size=int(self.rfile.readline().split(b';')[0],16)
                if not size:self.rfile.readline();break
                body+=self.rfile.read(size);self.rfile.read(2)
        else:body=self.rfile.read(int(self.headers.get('Content-Length','0')))
        if fail_confirmation and self.command=='POST' and self.path.endswith('/confirm'):
            fail_confirmation=False
            status=503;response_body=b'{"error":"simulated-catalog-failure"}'
        else:
            headers={key:value for key,value in self.headers.items() if key.lower() not in {'host','content-length','transfer-encoding','connection','upgrade','http2-settings'}}
            with httpx.Client(trust_env=False,timeout=20) as upstream:
                response=upstream.request(self.command,'http://127.0.0.1:8922'+self.path,headers=headers,content=body)
                status=response.status_code;response_body=response.content
        self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(response_body)));self.end_headers();self.wfile.write(response_body)
    do_GET=forward
    do_POST=forward
    do_DELETE=forward
def record(name,passed,details=''):
    steps.append({'name':name,'passed':passed,'details':details})
    print(('PASS ' if passed else 'FAIL ')+name+(' '+details if details else ''),flush=True)
def stock():
    with psycopg.connect(dsn) as db:
        return db.execute('select stock_quantity,reserved_quantity from catalog.product_variants where id=%s',(variant,)).fetchone()
try:
    with psycopg.connect(dsn,autocommit=True) as db:
        for service in ('catalog','identity','sales'):
            for migration in sorted((root/f'{service}-service/src/main/resources/db/migration').glob('V*.sql'),key=lambda p:int(p.name.split('__')[0][1:])):
                db.execute(migration.read_text(encoding='utf-8'))
            db.execute(f"alter role {service}_app login password 'acceptance-app-only'")
        product=uuid.uuid4();variant=uuid.uuid4()
        db.execute("insert into catalog.products(id,name,slug,description,status,version) values(%s,'Acceptance Shirt',%s,'Isolated test','ACTIVE',1)",(product,'acceptance-shirt-'+product.hex))
        db.execute("insert into catalog.product_variants(id,product_id,sku,size_label,color_label,price,stock_quantity,reserved_quantity,status) values(%s,%s,%s,'M','Blue',100000,10,0,'ACTIVE')",(variant,product,'ACCEPTANCE-'+variant.hex))
    record('fresh-postgresql-migrations',True)
    proxy=ThreadingHTTPServer(('127.0.0.1',8926),CatalogProxy)
    proxy.daemon_threads=True
    Thread(target=proxy.serve_forever,daemon=True).start()
    base=os.environ.copy()
    base.update({'JWT_ACCESS_SECRET':'acceptance-access-secret-at-least-32-bytes','JWT_REFRESH_SECRET':'acceptance-refresh-secret-at-least-32-bytes','CATALOG_INTERNAL_TOKEN':'acceptance-catalog','SALES_INTERNAL_TOKEN':'acceptance-sales','CATALOG_API_BASE_URL':'http://127.0.0.1:8922','IDENTITY_API_BASE_URL':'http://127.0.0.1:8923','SALES_API_BASE_URL':'http://127.0.0.1:8924','SPRING_FLYWAY_ENABLED':'false','MANAGEMENT_HEALTH_RABBIT_ENABLED':'false','SALES_OUTBOX_DELAY_MS':'250','LOGGING_LEVEL_ROOT':'WARN','CATALOG_EVENTS_ENABLED':'false','IDENTITY_EVENTS_ENABLED':'false','SALES_EVENTS_ENABLED':'false','VIETQR_ACCOUNT_NUMBER':'123456','VIETQR_BANK_BIN':'970436','VIETQR_ACCOUNT_NAME':'ACCEPTANCE ONLY'})
    base.update({'SALES_SHIPPING_FEE':'0','SEPAY_WEBHOOK_ENABLED':'true','SEPAY_WEBHOOK_SECRET':'acceptance-sepay','SALES_ORDER_EXPIRY_ENABLED':'true','SALES_ORDER_EXPIRY_DELAY_MS':'250'})
    for service,port in [('catalog',8922),('identity',8923),('sales',8924)]:
        env=base.copy();env.update({f'{service.upper()}_DATABASE_URL':f'jdbc:postgresql://127.0.0.1:55432/checkout_regression?currentSchema={service}',f'{service.upper()}_DB_USERNAME':f'{service}_app',f'{service.upper()}_DB_PASSWORD':'acceptance-app-only','SERVER_PORT':str(port)})
        if service=='sales':env['CATALOG_API_BASE_URL']='http://127.0.0.1:8926'
        classpath=str(root/f'{service}-service/target/classes')+';'+(root/f'{service}-service/target/acceptance-classpath.txt').read_text().strip()
        log=(folder/f'{service}.log').open('w',encoding='utf-8');handles.append(log)
        processes.append(subprocess.Popen([str(Path(os.environ.get('JAVA_HOME','C:/Program Files/Java/jdk-21'))/'bin/java.exe'),'-cp',classpath,f'com.dunghaiquyen.{service}.{service.title()}ServiceApplication'],cwd=root/f'{service}-service',env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW))
    env=base.copy();env.update({'IDENTITY_UPSTREAM':'http://127.0.0.1:8923','CATALOG_UPSTREAM':'http://127.0.0.1:8922','SALES_UPSTREAM':'http://127.0.0.1:8924','GATEWAY_RATE_LIMIT_PER_MINUTE':'1000'})
    log=(folder/'gateway.log').open('w',encoding='utf-8');handles.append(log)
    processes.append(subprocess.Popen([str(root/'.tools/python-runtime/Scripts/python.exe'),'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8925'],cwd=root/'gateway',env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW))
    with httpx.Client(base_url='http://127.0.0.1:8925',trust_env=False,timeout=25) as client:
        for port in (8922,8923,8924,8925):
            deadline=time.monotonic()+90
            while True:
                try:
                    if client.get(f'http://127.0.0.1:{port}/'+('health/ready' if port==8925 else 'actuator/health')).status_code==200:break
                except httpx.HTTPError:pass
                if time.monotonic()>deadline:raise RuntimeError(f'Service on port {port} did not become ready')
                time.sleep(.5)
        record('isolated-services-ready',True)
        def call(method,path,expected=(200,),**kwargs):
            response=client.request(method,path,**kwargs)
            if response.status_code not in expected:raise RuntimeError(f'{method} {path}: HTTP {response.status_code}: {response.text[:500]}')
            return response.json().get('data')
        user={'fullName':'Acceptance Test','email':f'acceptance-{uuid.uuid4().hex[:8]}@example.invalid','phone':'0900000000','password':'Acceptance12345'}
        registered=call('POST','/api/v1/auth/register',expected=(201,),json=user)
        record('register-customer',True)
        login=call('POST','/api/v1/auth/login',json={'email':user['email'],'password':user['password']})
        client.headers['Authorization']='Bearer '+login['tokens']['accessToken']
        record('password-login-and-profile',call('GET','/api/v1/users/me')['email']==user['email'])
        address=call('POST','/api/v1/users/me/addresses',expected=(200,201),json={'receiverName':'Acceptance Test','phone':'0900000000','province':'HCM','district':'District 1','ward':'Ward 1','addressLine':'Acceptance test only','isDefault':True})
        cart=call('POST','/api/v1/cart/items',expected=(201,),json={'variantId':str(variant),'quantity':2})
        record('cart-add-and-read',bool(cart['items']))
        preview=call('POST','/api/v1/checkout/preview',json={'addressId':address['id']})
        record('checkout-preview',True)
        request_id=str(uuid.uuid4())
        order_body={'requestId':request_id,'addressId':address['id'],'paymentMethod':'COD','shippingFee':0}
        order=call('POST','/api/v1/orders',expected=(201,),json=order_body)
        order_id=order.get('id') or order.get('orderId')
        record('create-cod-order-and-deduct-stock',stock()==(8,0),str(stock()))
        remaining=call('GET','/api/v1/cart')
        record('cart-cleared-after-checkout',not remaining['items'],f"remaining_items={len(remaining['items'])}")
        replay=call('POST','/api/v1/orders',expected=(201,),json=order_body)
        record('checkout-replay-after-cart-clear',replay['id']==order_id and stock()==(8,0))
        changed=dict(order_body,note='different request')
        response=client.post('/api/v1/orders',json=changed)
        record('checkout-key-cannot-be-reused-for-different-input',response.status_code==409)

        other=uuid.uuid4()
        with psycopg.connect(dsn,autocommit=True) as db:
            db.execute("insert into catalog.product_variants(id,product_id,sku,size_label,color_label,price,stock_quantity,reserved_quantity,status) values(%s,%s,%s,'L','Blue',100000,10,0,'ACTIVE')",(other,product,'OTHER-'+other.hex))
        call('POST','/api/v1/cart/items',expected=(201,),json={'variantId':str(variant),'quantity':3})
        cart=call('POST','/api/v1/cart/items',expected=(201,),json={'variantId':str(other),'quantity':1})
        selected=next(row['id'] for row in cart['items'] if row['variantId']==str(variant))
        buy=call('POST','/api/v1/orders',expected=(201,),json={'requestId':str(uuid.uuid4()),'addressId':address['id'],'buyNowVariantId':str(variant),'buyNowQuantity':1,'paymentMethod':'COD'})
        cart=call('GET','/api/v1/cart')
        record('buy-now-preserves-cart',len(cart['items'])==2 and sum(row['quantity'] for row in cart['items'])==4)
        call('POST',f"/api/v1/orders/{buy['id']}/cancel",json={'reason':'Regression test'})
        deadline=time.monotonic()+12
        while stock()!=(8,0) and time.monotonic()<deadline:time.sleep(.2)
        partial=call('POST','/api/v1/orders',expected=(201,),json={'requestId':str(uuid.uuid4()),'addressId':address['id'],'cartItemIds':[selected],'paymentMethod':'COD'})
        cart=call('GET','/api/v1/cart')
        record('selected-checkout-keeps-unpurchased-item',len(cart['items'])==1 and cart['items'][0]['variantId']==str(other))
        call('POST',f"/api/v1/orders/{partial['id']}/cancel",json={'reason':'Regression test'})
        deadline=time.monotonic()+12
        while stock()!=(8,0) and time.monotonic()<deadline:time.sleep(.2)
        call('DELETE',f"/api/v1/cart/items/{cart['items'][0]['id']}")

        from concurrent.futures import ThreadPoolExecutor
        parallel_body={'requestId':str(uuid.uuid4()),'addressId':address['id'],'items':[{'variantId':str(variant),'quantity':1}],'paymentMethod':'COD'}
        def concurrent_order(_):
            return client.post('/api/v1/orders',json=parallel_body)
        with ThreadPoolExecutor(max_workers=4) as pool:parallel=list(pool.map(concurrent_order,range(4)))
        ids={r.json().get('data',{}).get('id') for r in parallel}
        record('parallel-checkout-retries-create-only-one-order',all(r.status_code==201 for r in parallel) and len(ids)==1 and stock()==(7,0),str([r.status_code for r in parallel]))
        if len(ids)==1 and None not in ids:
            call('POST',f"/api/v1/orders/{next(iter(ids))}/cancel",json={'reason':'Regression test'})
            deadline=time.monotonic()+12
            while stock()!=(8,0) and time.monotonic()<deadline:time.sleep(.2)
        expensive=call('POST','/api/v1/orders',expected=(201,),json={'addressId':address['id'],'items':[{'variantId':str(variant),'quantity':1}],'paymentMethod':'COD','shippingFee':999999})
        record('client-positive-shipping-does-not-override-server-price',float(expensive['total'])==100000)
        call('POST',f"/api/v1/orders/{expensive['id']}/cancel",json={'reason':'Regression test'})
        deadline=time.monotonic()+12
        while stock()!=(8,0) and time.monotonic()<deadline:time.sleep(.2)
        call('POST',f'/api/v1/orders/{order_id}/cancel',json={'reason':'Isolated acceptance test'})
        deadline=time.monotonic()+12
        while stock()!=(10,0) and time.monotonic()<deadline:time.sleep(.3)
        record('cancel-order-and-restore-stock',stock()==(10,0),str(stock()))
        # Only the isolated database is touched by this deliberately invalid checkout.
        response=client.post('/api/v1/orders',json={'addressId':address['id'],'items':[{'variantId':str(variant),'quantity':1}],'paymentMethod':'COD','shippingFee':-50000})
        amount=None
        if response.status_code==201:
            tampered=response.json()['data'];tampered_id=tampered.get('id') or tampered.get('orderId')
            with psycopg.connect(dsn) as db:amount=str(db.execute('select total_amount from sales.orders where id=%s',(tampered_id,)).fetchone()[0])
            call('POST',f'/api/v1/orders/{tampered_id}/cancel',json={'reason':'Isolated negative fee test'})
        record('server-rejects-negative-shipping-fee',response.status_code in (400,409,422),f'HTTP {response.status_code}; total={amount}')
        online=call('POST','/api/v1/orders',expected=(201,),json={'addressId':address['id'],'items':[{'variantId':str(variant),'quantity':1}],'paymentMethod':'VIETQR','shippingFee':0})
        online_id=online.get('id') or online.get('orderId')
        with psycopg.connect(dsn) as db:
            payment_id,reference,amount=db.execute('select id,transaction_ref,amount from sales.payments where order_id=%s',(online_id,)).fetchone()
        payload={'id':int(time.time()*1000),'gateway':'VCB','transactionDate':datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),'accountNumber':'123456','code':'','content':reference,'description':'Acceptance only','transferType':'in','transferAmount':int(amount),'referenceCode':'ACCEPTANCE-ONLY'}
        raw=json.dumps(payload).encode();timestamp=str(int(time.time()))
        signature='sha256='+hmac.new(b'acceptance-sepay',timestamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
        headers={'Content-Type':'application/json','X-SePay-Timestamp':timestamp,'X-SePay-Signature':signature}
        paid=client.post('/api/v1/webhooks/sepay',headers=headers,content=raw)
        replay=client.post('/api/v1/webhooks/sepay',headers=headers,content=raw)
        with psycopg.connect(dsn) as db:
            payment_status=db.execute('select status from sales.payments where id=%s',(payment_id,)).fetchone()[0]
        record('signed-payment-webhook-simulation',paid.status_code==201 and payment_status=='PAID',f'HTTP {paid.status_code}; payment={payment_status}')
        record('payment-webhook-replay-idempotent',replay.status_code==200 and replay.json().get('alreadyProcessed') is True,f'HTTP {replay.status_code}')
        refresh=call('POST','/api/v1/auth/refresh',json={'refreshToken':login['tokens']['refreshToken']})
        record('refresh-token',bool(refresh.get('accessToken')))
        # A signed customer token must not reach admin data. Direct Sales currently has no equivalent guard.
        response=client.get('/api/v1/admin/orders')
        record('gateway-customer-denied-admin',response.status_code==403)
        direct=client.get('http://127.0.0.1:8924/api/v1/admin/orders',headers={'Authorization':''})
        record('direct-sales-admin-requires-auth',direct.status_code in (401,403),f'HTTP {direct.status_code}')
        fractional=client.post('/api/v1/cart/items',json={'variantId':str(variant),'quantity':1.5})
        record('fractional-cart-quantity-rejected',fractional.status_code==400)
        with psycopg.connect(dsn,autocommit=True) as db:
            db.execute("update identity.users set role_code='ADMIN' where email=%s",(user['email'],))
        admin=call('POST','/api/v1/auth/login',json={'email':user['email'],'password':user['password']})
        client.headers['Authorization']='Bearer '+admin['tokens']['accessToken']
        direct=client.get('http://127.0.0.1:8924/api/v1/admin/orders')
        record('direct-sales-verified-admin-allowed',direct.status_code==200)
        report=call('GET','/api/v1/admin/reports/inventory')
        with psycopg.connect(dsn) as db:
            actual=db.execute('select sum(stock_quantity),sum(reserved_quantity),sum(stock_quantity-reserved_quantity) from catalog.product_variants').fetchone()
        record('inventory-report-matches-database',tuple(int(report[key]) for key in ['totalStockQuantity','totalReservedQuantity','totalAvailableQuantity'])==tuple(actual))
        fractional=client.post('/api/v1/admin/inventory/import',json={'requestId':str(uuid.uuid4()),'variantId':str(variant),'quantity':1.5})
        record('fractional-stock-quantity-rejected',fractional.status_code==400)
        unavailable=client.post('/api/v1/auth/forgot-password',json={'email':user['email']})
        record('unconfigured-email-reports-unavailable',unavailable.status_code==503)
        before=stock()
        call('POST','/api/v1/cart/items',expected=(201,),json={'variantId':str(variant),'quantity':2})
        failed_id=str(uuid.uuid4())
        fail_confirmation=True
        failed=client.post('/api/v1/orders',json={'requestId':failed_id,'addressId':address['id'],'paymentMethod':'COD'})
        restored=call('GET','/api/v1/cart')
        with psycopg.connect(dsn) as db:
            state=db.execute('select order_status from sales.orders where id=%s',(failed_id,)).fetchone()
        record('failed-stock-confirmation-restores-cart',failed.status_code>=500 and state==('CANCELLED',) and sum(row['quantity'] for row in restored['items'])==2)
        deadline=time.monotonic()+12
        while stock()!=before and time.monotonic()<deadline:time.sleep(.2)
        record('failed-stock-confirmation-does-not-lose-inventory',stock()==before)
        from workflow_regression import run
        run(globals())
except Exception as error:
    record('execution',False,str(error))
finally:
    for process in processes:
        process.terminate()
    for process in processes:
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill()
    for handle in handles:handle.close()
    if proxy:proxy.shutdown();proxy.server_close()
    (folder/'results.json').write_text(json.dumps(steps,ensure_ascii=False,indent=2),encoding='utf-8')
    print('RESULTS '+str(folder/'results.json'),flush=True)

if not steps or any(not step["passed"] for step in steps):
    sys.exit(1)
