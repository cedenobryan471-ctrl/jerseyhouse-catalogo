"""Carga de camisetas de temporada actual (fuentes FUENTE_E y FUENTE_F) por tandas, sin IA.
El nombre se arma solo con palabras de este archivo; fotos con letras chinas se descartan.

El título público se arma SOLO con palabras de este archivo: equipo (traducido del chino con el
diccionario TEAMS), temporada, local/visita y manga larga. Ningún texto del proveedor llega al
catálogo; fotos con letras chinas se descartan (los números sí se permiten).
"""
import json, os, re, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, 'scripts')
from footwear_import import Site, download, save, opaque, read, SIZE_BUDGET, TERMS, MAX_PHOTOS
from photo_policy import review_image, same_photo
from casual_photos import text_marks
from photo_candidates import album_originals, seller_cover
from sports_import import collect, album_raw
from identities import identity, slug
from retro_teams import TEAMS, SKIP, EXTRA

PILOT = os.environ.get('SEASON_PILOT') == 'true'
BATCH = int(os.environ.get('SEASON_BATCH', '80'))
SCALE = ['XS', 'S', 'M', 'L', 'XL', '2XL', '3XL', '4XL']
COLORS = [('negro', r'黑'), ('blanco', r'白'), ('gris', r'灰'), ('celeste', r'浅蓝|天蓝|浅兰|湖兰|湖蓝'), ('azul', r'蓝|兰'), ('rojo', r'红'),
          ('verde', r'绿'), ('rosado', r'粉'), ('morado', r'紫'), ('amarillo', r'黄'), ('naranja', r'橙'), ('dorado', r'金')]
KITS = [('Tercera', r'第三|三客'), ('Alterna', r'第二客|二客'), ('Portero', r'门将|守门员'), ('Entrenamiento', r'训练'),
        ('Visita', r'客'), ('Local', r'主')]
TEAM_RX = sorted(TEAMS, key=len, reverse=True)


SIZE_SCALE = ['XS', 'S', 'M', 'L', 'XL', '2XL', '3XL', '4XL', '5XL']


def team_of(raw):
    for zh in TEAM_RX:
        if zh in raw:
            team = TEAMS[zh]
            ident = EXTRA.get(team) or identity(team)
            if ident and ident[0]: return ident
    return None


def season_of(raw):
    m = re.search(r'(?<!\d)(\d{2})\s*[-/]?\s*(\d{2})(?!\d)', raw)
    if m and int(m.group(2)) == int(m.group(1)) + 1 and 18 <= int(m.group(1)) <= 30: return f'20{m.group(1)}/{m.group(2)}'
    m = re.search(r'(?<!\d)(2[0-9])(?=\D)', raw)
    if m: return f'20{m.group(1)}'
    return None


def sizes_of(raw, kids):
    if kids: return ['Consultar talla']
    m = re.search(r'(?<![A-Za-z0-9])(XS|S|M|L|XL|[2-5]XL)\s*[-~～]\s*([2-5]XL|XL|S|M|L)(?![A-Za-z])', raw, re.I)
    if m:
        a, b = SIZE_SCALE.index(m.group(1).upper()), SIZE_SCALE.index(m.group(2).upper())
        if a <= b: return SIZE_SCALE[a:b + 1]
    m = re.search(r'(?<![0-9])([2-5])XL', raw, re.I)
    if m: return SIZE_SCALE[1:SIZE_SCALE.index(m.group(1) + 'XL') + 1]
    return ['S', 'M', 'L', 'XL', '2XL']


KITS = [('Tercera', r'三客|第三'), ('Alterna', r'二客|2客|第二客'), ('Portero', r'门将|守门员'), ('Visita', r'客'), ('Local', r'主')]


def dkey(team, season, title, cat, version):
    kit = next((k for k, _ in KITS if re.search(r'\b' + k + r'\b', title)), '')
    flags = tuple(w in title for w in ('Edición especial', '(Niño)', 'Manga larga', 'Mundial'))
    return (team, season, kit, cat, version == 'jugador') + flags


def build(raw, ctx=''):
    t = ctx + ' ' + raw
    if re.search(r'尺码|尺寸|羽毛球|光板', t): return None
    ident = team_of(raw) or team_of(ctx)
    if not ident: return None
    name, league = ident
    kids = bool(re.search(r'童装|儿童|kids', raw, re.I)) and not re.search(r'大人', raw)
    training = bool(re.search(r'训练', raw))
    player = bool(re.search(r'球员', t)) and not re.search(r'球迷', raw)
    special = bool(re.search(r'特别版|纪念版|暗夜|龙纹|周年|迷彩', raw))
    long = bool(re.search(r'长袖', raw))
    wc = bool(re.search(r'世界杯', raw))
    if re.search(r'风衣', raw): cat, label = 'chaquetas', 'Rompevientos' + (' con gorro' if re.search(r'连帽', raw) else '')
    elif re.search(r'套装', raw): cat, label = 'conjuntos', 'Conjunto de entrenamiento' if training else 'Conjunto'
    elif re.search(r'短裤', raw): cat, label = 'shorts', 'Pantaloneta'
    elif training: cat, label = 'camisetas', 'Camiseta de entrenamiento'
    else: cat, label = 'camisetas', 'Camiseta'
    season = season_of(raw)
    kit = None if training or cat != 'camisetas' else next((k for k, rx in KITS if re.search(rx, raw)), None)
    parts = [label, name] + ([kit] if kit else []) + (['Edición especial'] if special else []) + (['Mundial'] if wc else []) + \
            ([season] if season else []) + (['Jugador'] if player else []) + (['Manga larga'] if long else []) + (['(Niño)'] if kids else [])
    colors = [c for c, rx in COLORS if re.search(rx, raw)][:2]
    version = 'entrenamiento' if training else 'retro' if re.search(r'复古', t) else 'jugador' if player else 'fan'
    return dict(title=' '.join(parts), team=name, league=league, season=season, cat=cat, kids=kids, version=version,
                sizes=sizes_of(raw, kids), colors=colors)


def clean_photo(im):
    chinese, _ = text_marks(im)
    return chinese == 0


CATS = {'camisetas': 'Camisetas', 'conjuntos': 'Conjuntos', 'chaquetas': 'Chaquetas', 'shorts': 'Shorts y pantalones'}
SPECIAL = {'Selecciones': 'selecciones', 'NBA': 'nba'}
# dedupe: compara con la tienda por (equipo, temporada, tipo, versión, niño)



def main():
    urls = [u.strip() for u in (os.environ.get('FUENTE_E'), os.environ.get('FUENTE_F')) if u and u.strip()]
    from casual_photos import _ocr
    _ocr()  # si el lector de texto no carga, se detiene aquí
    items = read('catalog.json', []); seen = set(read('season-seen.json', []))
    extras = Path('gallery-extra/images'); extras.mkdir(parents=True, exist_ok=True)
    counter = max(int(p['id']) for p in items) + 1; size_now = sum(p.stat().st_size for p in Path('images').glob('*.webp'))
    report = {'added': 0, 'skipped': {}, 'by_category': {}, 'remaining': 0}
    pilot_dir = Path('season-pilot')
    states = read('estado.json', {})
    # Solo se compara con lo que ya estaba antes de esta carga (desde el id 23227 es de esta fuente).
    existing = {dkey(p.get('teamSlug'), p.get('season'), p['title'], p.get('categorySlug'), p.get('version'))
                for p in items if states.get(p['id']) != 'hidden' and p.get('team')}
    todo = []  # (site, key, entry)
    for url in urls:
        if len(todo) >= BATCH and not PILOT: break
        site = Site(url)
        albums = collect(site, 'season')
        pending = [(site, opaque(site.host, 'season', a[0]), a) for a in albums if opaque(site.host, 'season', a[0]) not in seen]
        report.setdefault('albums', []).append(len(albums))
        todo += pending[::max(1, len(pending) // 20)][:20] if PILOT else pending
    if not todo:
        Path('season-result.json').write_text(json.dumps(report)); return
    batch = todo[:20] if PILOT else todo[:BATCH]

    def work(task):
        site, k, entry = task
        aid, aurl, ctx = entry
        try:
            page = site.page(aurl); raw = album_raw(page)
            data = build(raw, ctx)
            if not data: return task, None, 'no_reconocido'
            if dkey(slug(data['team']), data['season'], data['title'], data['cat'], data['version']) in existing: return task, None, 'ya_en_tienda'
            urls = album_originals(page, aurl)[:10]; cover = seller_cover(page, aurl)
            if cover and cover in urls: urls.remove(cover)
            images = download(site, ([cover] if cover else []) + urls, aurl)
            if not images: return task, None, 'sin_fotos'
            approved = []
            for i, im in enumerate(images[:10]):
                if review_image(im, TERMS)[0] == 'rejected' or any(same_photo(im, images[j]) for j in approved): continue
                approved.append(i)
            clean = []
            for i in approved:
                if clean_photo(images[i]): clean.append(i)
                if len(clean) >= MAX_PHOTOS: break
            if not clean: return task, None, 'fotos_con_chino'
            data['images'] = []
            for i in clean:
                im = images[i].copy(); im.thumbnail((600, 600)); data['images'].append(im)
            return task, data, 'ok'
        except Exception as e:
            return task, None, 'error_' + type(e).__name__

    with ThreadPoolExecutor(max_workers=6) as pool: results = list(pool.map(work, batch))
    for task, data, status in results:
        k = task[1]
        if status == 'ok':
            k2 = dkey(slug(data['team']), data['season'], data['title'], data['cat'], data['version'])
            if k2 in existing: status = 'ya_en_tienda'
            else: existing.add(k2)
        if status != 'ok':
            report['skipped'][status] = report['skipped'].get(status, 0) + 1
            if not status.startswith('error'): seen.add(k)
            continue
        if size_now > SIZE_BUDGET: report['status'] = 'size_budget_reached'; break
        ident = str(counter); counter += 1
        cat = data['cat']; report['by_category'][cat] = report['by_category'].get(cat, 0) + 1
        selected = list(range(len(data['images'])))
        if PILOT:
            pilot_dir.mkdir(exist_ok=True); im = data['images'][0].copy(); im.thumbnail((300, 300))
            im.save(pilot_dir / f'{ident}.webp', 'WEBP', quality=60)
            (pilot_dir / f'{ident}.json').write_text(json.dumps({k2: data[k2] for k2 in ('title', 'team', 'league', 'cat', 'colors')} | {'photos': len(selected)}, ensure_ascii=False))
        else:
            keys = save(ident, data['images'], selected, extras)
            items.insert(0, {'id': ident, 'slug': ident, 'title': data['title'], 'brand': 'Otras marcas', 'team': data['team'],
                'teamSlug': slug(data['team']), 'league': data['league'], 'leagueSlug': slug(data['league']),
                'categorySlug': cat, 'category': CATS[cat], 'sizes': data['sizes'], 'season': data['season'],
                'version': data['version'], 'audiences': ['nino'] if data['kids'] else ['hombre'], 'colors': data['colors'],
                'price': None, 'status': 'active', 'cover': f'{ident}.webp',
                'sectionSlug': SPECIAL.get(data['league'], 'futbol'), 'gallery': keys})
            size_now += (Path('images') / f'{ident}.webp').stat().st_size
            seen.add(k)
        report['added'] += 1
    report['remaining'] = 0 if PILOT else max(0, len(todo) - len(batch))
    report.setdefault('status', 'ok')
    if not PILOT:
        Path('catalog.json').write_text(json.dumps(items, ensure_ascii=False, separators=(',', ':')))
        Path('season-seen.json').write_text(json.dumps(sorted(seen)))
    Path('season-result.json').write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    try: main()
    except Exception as e:
        Path('season-result.json').write_text(json.dumps({'fatal': type(e).__name__, 'remaining': 0}))
