import decimal
import html
import json
import os
import pathlib
import re
import unicodedata
import time
import urllib.error
import urllib.parse
import urllib.request

STATE = pathlib.Path('seen.json')
API = 'https://cssdeals.com/api/index/index'


def request(url, payload=None):
    headers = {'User-Agent': 'Mozilla/5.0 CSSDealsMonitor/1.0'}
    if payload is not None:
        headers['Content-Type'] = 'application/json'
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, data=payload, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(5 * (2 ** attempt))


def save(known):
    temporary = STATE.with_suffix('.tmp')
    temporary.write_text(json.dumps(sorted(known)), encoding='utf-8')
    temporary.replace(STATE)


def gallery(product):
    urls = {}
    for entry in product.get('images') or []:
        url = (entry.get('url') or '').strip()
        parts = urllib.parse.urlsplit(url)
        path = parts.path.lower()
        if (parts.scheme == 'https' and parts.hostname
                and '/skin/img/product/' not in path
                and 'placeholder' not in path and '800x900' not in path):
            urls.setdefault((parts.hostname, parts.path), url)
    return list(urls.values())


def notify(product):
    skus = product.get('skus') or [{}]
    matches = {}
    for variant in skus:
        size = unicodedata.normalize('NFKC', str(variant.get('size') or '')).strip().upper()
        match = re.fullmatch(r'(?:EU\s*)?(44)(?:\.0+)?(?:\s*码)?|(L)(?:\s*码)?', size)
        if match:
            matches.setdefault(match[1] or match[2], variant)
    sku = next(iter(matches.values())) if matches else skus[0]
    identifier = str(product['id'])
    embed = {
        'title': html.unescape(product.get('title') or 'Produto sem nome')[:256],
        'url': 'https://cssdeals.com/product-detail.html?itemid=' + urllib.parse.quote(identifier),
        'color': 5814783,
        'fields': [{'name': 'Preço', 'value': '¥' + str(sku.get('price', 'indisponível')), 'inline': True}],
    }
    title = embed['title'].casefold()
    category = product.get('category') or {}
    label = title + ' ' + str(category.get('name') or '').casefold()
    electronic = re.search(
        r'\b(keyboard|teclado|mouse|headphones?|earbuds?|smartwatch|tablet|monitor|'
        r'webcam|console|laptop|gamepad|controller|speaker|camera|electronics?)\b'
        r'|键盘|鼠标|耳机|显示器|游戏手柄|电子产品', label
    )
    accessory = re.search(
        r'\b(case|cover|protector|keycaps?|sticker|cable|lanyard|socks?|'
        r'capinha|capa|adesivo|cabo|meias?)\b|保护壳|贴纸|数据线|袜子|键帽', title
    )
    alerts = []
    if matches:
        sizes = ' e '.join(size for size in ('L', '44') if size in matches)
        alerts.append(f'🚨 **TAMANHO {sizes} DISPONÍVEL**')
        embed['color'] = 15158332
        embed['fields'][0]['name'] = 'Preço da variante destacada'
        embed['fields'].append({'name': 'Tamanhos em destaque', 'value': sizes, 'inline': True})
    if electronic and not accessory:
        alerts.append('⚡ **ELETRÔNICO DISPONÍVEL**')
        if not matches:
            embed['color'] = 3447003
    if not accessory:
        prices = []
        for variant in skus:
            try:
                price = decimal.Decimal(str(variant.get('price')))
            except decimal.InvalidOperation:
                continue
            if price.is_finite() and 0 < price < 50:
                prices.append(price)
        if prices:
            alerts.append(f'💸 **ACHADO ABAIXO DE ¥50 — a partir de ¥{min(prices):g}**')
            if len(alerts) == 1:
                embed['color'] = 15844367
    content = '\n'.join(alerts) or '🆕 Novo produto na CSSDeals!'
    photos = gallery(product)[:10]
    embed['image'] = {'url': photos[0]}
    embeds = [embed] + [{'url': embed['url'], 'image': {'url': photo}} for photo in photos[1:]]
    payload = json.dumps({
        'content': content,
        'embeds': embeds,
        'allowed_mentions': {'parse': []},
    }).encode('utf-8')
    request(os.environ['DISCORD_WEBHOOK'] + '?wait=true', payload)


def main():
    records = request(API)['data']['newProducts']
    if not isinstance(records, list) or not records or any(not p.get('id') for p in records):
        raise RuntimeError('A lista de novidades está vazia ou inválida.')
    products = {str(product['id']): product for product in records}
    if not STATE.exists():
        save(set(products))
        print(f'Base inicial: {len(products)} produtos da lista de novidades.')
        return

    known = set(json.loads(STATE.read_text(encoding='utf-8')))
    pending = products.keys() - known
    sent = 0
    for identifier in sorted(pending, key=int):
        detail = request('https://cssdeals.com/api/product/' + urllib.parse.quote(identifier))
        if str(detail.get('code')) == '404':
            continue
        product = detail.get('data')
        if str(detail.get('code')) != '0' or not isinstance(product, dict):
            raise RuntimeError('Não foi possível confirmar os detalhes do produto.')
        available = [
            sku for sku in (product.get('skus') or [])
            if str(sku.get('quantity')).isdigit() and int(sku['quantity']) > 0
        ]
        if not available or not gallery(product):
            continue
        notify({**product, 'skus': available})
        known.add(identifier)
        save(known)
        sent += 1
        time.sleep(1)
    print(f'{sent} produtos novos disponíveis enviados.')


if __name__ == '__main__':
    main()

