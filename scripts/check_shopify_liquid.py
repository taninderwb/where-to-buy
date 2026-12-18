"""Run with python-liquid 3 installed. Shopify translation and retailer markup are stubbed."""
import json
from pathlib import Path
from liquid import Environment, DictLoader

root = Path(__file__).resolve().parents[1]
def read(name):
    return (root / 'shopify' / (name + '.liquid')).read_text(encoding='utf8')

products = json.loads((root / 'data/products.json').read_text(encoding='utf8'))
env=Environment(loader=DictLoader({'rd-store-locator': read('snippets/rd-store-locator'), 'rd-retailer-list':'retailers'}))
env.filters['t']=lambda ctx,name:'Where to buy'
def template(name):
    markup,schema=read(name).split('{% schema %}')
    json.loads(schema.split('{% endschema %}')[0])
    # Shopify collects stylesheet tags outside the rendered HTML.
    if '{% stylesheet %}' in markup:
        before, styles = markup.split('{% stylesheet %}')
        markup = before + styles.split('{% endstylesheet %}')[1]
    return env.parse(markup)
block=template('blocks/rd-where-to-buy')
def render(sku,widget=''):
    variant=dict(sku=sku,barcode='123')
    return block.render(dict(closest=dict(product=dict(selected_or_first_available_variant=variant,variants=[variant])),block=dict(id='test',settings=dict(widget_id=widget)),settings=dict(rd_mikmak_app_id='app')))
assert 'retailers' in render('') and 'retailers' in render('UNKNOWN')
assert 'rd-wtb--locator' not in render('UNKNOWN')
assert 'data-mm-ids="123"' in render('unknown','abc')
for item in products:
    if item['brand']!="Rudolph's":continue
    for code in [item['sku'],item['handle'].replace('rudolphs-','rd-').upper()]:
        result=render(code)
        assert 'rd-wtb--locator' in result
        assert 'data-sku="'+item['sku']+'"' in result and '<select' not in result,code

page=template('sections/where-to-buy').render()
assert page.count('id="product"') == 1 and page.count('id="store-map"') == 1
print('Liquid mappings, selector and fallbacks passed')
