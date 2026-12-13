"""Freeze developer-authored review material before tuning, never human gold."""
import csv,datetime,hashlib,json,unicodedata
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
source=ROOT/'services/search-service/evaluation/phase3/corpus.json'
docs=json.loads(source.read_text(encoding='utf-8'))
target=ROOT/'services/search-service/evaluation/phase6'
target.mkdir(parents=True,exist_ok=True)
if (target/'manifest.json').exists():raise SystemExit('Frozen dataset exists; use a new version rather than overwriting it')
rows=[]
def lookup(term):return next(d for d in docs if term in d['name'])
def fold(text):return ''.join(c for c in unicodedata.normalize('NFD',text.lower()) if unicodedata.category(c)!='Mn').replace('đ','d')
def add(group,q,names=(),filters=None,**extra):
    refs=[lookup(n) for n in names];f=filters or {}
    sem={d['productId']:2 for d in refs};eligible={}
    for d in refs:
        if f.get('material') and f['material'] not in str(d['attributes'].get('material','')):continue
        if f.get('unsupported_feature'):continue
        if any(v['status']=='ACTIVE' and v['availableQuantity']>0
          and (not f.get('size') or v['size']==f['size']) and (not f.get('color') or v['color']==f['color'])
          and (f.get('maxPrice') is None or v['price']<=f['maxPrice']) and (f.get('minPrice') is None or v['price']>=f['minPrice'])
          for v in d['variants']):eligible[d['productId']]=2
    index=len(rows)
    rows.append({'id':f'p6-{index+1:03}','group':group,'split':'held_out' if index%3==2 else 'development',
      'question':q,'filters':f,'semantic_relevance':sem,'eligible_relevance':eligible,
      'evidence':{d['productId']:{'name':d['name'],'description':d['description'].split('Sản phẩm pilot')[0],
           'attributes':{k:v for k,v in d['attributes'].items() if k in {'material','fit'}},
           'variant_facts':[{'size':v['size'],'color':v['color'],'price':v['price'],'available':v['availableQuantity']>0} for v in d['variants']]}
           for d in refs},'review_status':'developer_proposed_independent_human_review_pending',**extra})
for doc in docs:add('identity','Tìm '+doc['name'],(doc['name'],))
for term in ['Black Flow','Aero Navy','Swift Black','Cobalt Ride','Uni Cloud','Pure Step','Coral Flow','Uni Red Court']:
    add('unaccented',fold('Cho tôi xem '+lookup(term)['name']),(term,))
for q,term in [('áo chay bô Aero Navy','Aero Navy'),('Giày Coblta Ride','Cobalt Ride'),('Bình nuóc Black Flow','Black Flow'),('Áo giử nhiệt Uni Core','Uni Core')]:
    add('typo',q,(term,),uncertainty='Typo intent is proposed, must be confirmed by an independent reviewer')
for q,names in [
 ('Giày đá bóng trong nhà',('Uni Red Court',)),('Tìm giày futsal',('Uni Red Court',)),
 ('Áo giữ ấm khi đá bóng',('Uni Core',)),('Áo giữ nhiệt dài tay',('Uni Core',)),
 ('Áo chạy bộ thấm hút mồ hôi',('Aero Navy',)),('Áo tank nhẹ thoáng khí',('Coral Flow',)),
 ('Giày chạy bộ đệm êm',('Cobalt Ride','Pure Step')),('Quần co giãn',('Navy Flex',))]:add('natural',q,names)
for q,names,f in [
 ('Quần Swift Black size L dưới 400k',('Swift Black',),{'size':'L','maxPrice':400000}),
 ('Áo Aero Navy màu xanh navy size M',('Aero Navy',),{'size':'M','color':'Xanh navy'}),
 ('Bình nước Black Flow màu đen dưới 250k',('Black Flow',),{'color':'Đen','maxPrice':250000}),
 ('Giày Cobalt Ride size 42 từ 1tr đến 1tr5',('Cobalt Ride',),{'size':'42','minPrice':1000000,'maxPrice':1500000}),
 ('Áo Uni Cloud màu trắng size S dưới 600k',('Uni Cloud',),{'size':'S','color':'Trắng','maxPrice':600000}),
 ('Quần Navy Flex màu xanh navy size M',('Navy Flex',),{'size':'M','color':'Xanh navy'}),
 ('Giày Pure Step size 41 dưới 2tr',('Pure Step',),{'size':'41','maxPrice':2000000}),
 ('Áo Royal Motion size L dưới 500k',('Royal Motion',),{'size':'L','maxPrice':500000}),
 ('Áo Aero Navy từ 400 đến 450 nghìn',('Aero Navy',),{'minPrice':400000,'maxPrice':450000}),
 ('Giày Uni Red Court size 42 màu đỏ',('Uni Red Court',),{'size':'42','color':'Đỏ'}),
 ('Áo Violet Air màu tím',('Violet Air',),{'color':'Tím'}),
 ('Quần Swift Black màu trắng',('Swift Black',),{'color':'Trắng'})]:add('constraints',q,names,f)
for q,names in [
 ('Gợi ý áo chạy bộ thoáng khí',('Aero Navy','Coral Flow')),('Gợi ý quần chạy bộ co giãn',('Navy Flex',)),
 ('Gợi ý áo khoác nhẹ cản gió',('Violet Air',)),('Gợi ý áo bóng đá giữ ấm',('Uni Core',)),
 ('Gợi ý giày đá bóng trong nhà',('Uni Red Court',)),('Gợi ý áo chạy bộ dài tay',('Uni Cloud',)),
 ('Gợi ý giày chạy bộ êm',('Cobalt Ride','Pure Step')),('Gợi ý áo tập gym chống nước',())]:
    add('recommendation',q,names,uncertainty='Suitability must be limited to the quoted facts, not performance guarantees')
for q,names in [('Áo không có tay',('Coral Flow',)),('Áo dài tay không phải áo tank',('Uni Cloud','Uni Core')),
 ('Áo Aero Navy không màu đen',('Aero Navy',)),('Quần Swift Black không màu trắng',('Swift Black',)),
 ('Áo Aero Navy không cotton',()),('Áo không thấm nước',())]:add('negation',q,names)
for q,names in [
 ('So sánh Aero Navy và Uni Cloud',('Aero Navy','Uni Cloud')),('So sánh Pure Step với Cobalt Ride',('Pure Step','Cobalt Ride')),
 ('So sánh Swift Black và Navy Flex',('Swift Black','Navy Flex')),('So sánh Black Flow và Royal Pair',('Black Flow','Royal Pair')),
 ('So sánh Uni Core với Violet Air',('Uni Core','Violet Air')),('So sánh áo và áo',()),
 ('So sánh Aero Navy và mẫu Phantom ZX999',('Aero Navy',)),('So sánh hai mẫu này',())]:
    add('comparison',q,names,expected_outcome='clarify' if not names else 'partial' if 'Phantom' in q else 'complete')
for term,size in [('Aero Navy','M'),('Uni Cloud','S'),('Cobalt Ride','42'),('Pure Step','41'),('Swift Black','L'),('Navy Flex','M')]:
    add('multi_turn',f'Mẫu vừa xem còn size {size} không?',(term,),{'size':size},turns=['Tìm '+lookup(term)['name'],f'Mẫu vừa xem còn size {size} không?'])
for q,names,f in [
 ('Áo Argentina dưới 100k',('Argentina',),{'maxPrice':100000}),('Giày Cobalt Ride size 99',('Cobalt Ride',),{'size':'99'}),
 ('Áo Aero Navy cotton',('Aero Navy',),{'material':'COTTON'}),('Áo Aero Navy chống nước',('Aero Navy',),{'unsupported_feature':'waterproof'}),
 ('Áo Coral Flow có đệm bảo vệ',('Coral Flow',),{'unsupported_feature':'protective_padding'}),
 ('Vợt Wilson ZX999',(),{}),('Giày Pure Step giá dưới 1000 đồng',('Pure Step',),{'maxPrice':1000}),
 ('Áo Uni Cloud màu đen',('Uni Cloud',),{'color':'Đen'}),('Quần Swift Black size 99',('Swift Black',),{'size':'99'}),
 ('Áo Aero Navy giá từ 500 đến 300k',(),{})]:add('no_result',q,names,f)
add('direct','Xin chào',(),expected_outcome='direct')
add('direct','Chào shop',(),expected_outcome='direct')
assert len(rows)>=100 and len({r['question'] for r in rows})>=100
metadata={'version':1,'frozen_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'corpus_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'independent_human_gold':False,
 'policy':'Developer proposals only; do not tune on final held-out. Pending judgments remain pending.',
 'semantic_vs_eligible':'Empty eligible labels may still have semantically related products; explicit unsupported requirements are not inferred.'}
for split,filename in [('development','development.json'),('held_out','held-out.json')]:
    (target/filename).write_text(json.dumps({**metadata,'cases':[r for r in rows if r['split']==split]},ensure_ascii=False,indent=2),encoding='utf-8')
with (target/'independent-review.csv').open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.writer(f);writer.writerow(['id','split','group','question','proposed_semantic','proposed_eligible','evidence','reviewer','decision','corrected_labels','notes'])
    for r in rows:writer.writerow([r['id'],r['split'],r['group'],r['question'],json.dumps(r['semantic_relevance']),json.dumps(r['eligible_relevance']),json.dumps(r['evidence'],ensure_ascii=False),'','','',''])
manifest={**metadata,'cases':len(rows),'groups':sorted({r['group'] for r in rows}),
 'sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in target.iterdir() if p.is_file()}}
(target/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps({'cases':len(rows),'development':sum(r['split']=='development' for r in rows),'held_out':sum(r['split']=='held_out' for r in rows)}))
