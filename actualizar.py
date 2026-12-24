import os, json, re, sqlite3, shutil, gzip, unicodedata, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

base = os.path.dirname(os.path.abspath(__file__))

# 1) Datos de la cuenta: variables de entorno (GitHub) o IPTVnator (PC)
tmp = None
if os.environ.get('XT_SERVER'):
    s, u, p = (os.environ[k].strip() for k in ('XT_SERVER', 'XT_USER', 'XT_PASS'))
else:
    src = os.path.join(os.path.expanduser('~'), '.iptvnator', 'databases')
    tmp = os.path.join(base, '_db'); os.makedirs(tmp, exist_ok=True)
    for f in os.listdir(src):
        if f.startswith('iptvnator.db'): shutil.copy2(os.path.join(src, f), tmp)
    c = sqlite3.connect(os.path.join(tmp, 'iptvnator.db'))
    s, u, p = c.execute('select serverUrl, username, password from playlists').fetchone(); c.close()
s = s.rstrip('/')

def fetch(url, timeout=180):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    data = urllib.request.urlopen(req, timeout=timeout).read()
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data)
    return data

def parse_time(x):
    x = x.strip(); dt = datetime.strptime(x[:14], '%Y%m%d%H%M%S')
    m = re.search(r'([+-])(\d\d)(\d\d)', x[14:])
    off = timedelta(hours=int(m[2]), minutes=int(m[3])) * (1 if m[1] == '+' else -1) if m else timedelta()
    return int((dt - off).replace(tzinfo=timezone.utc).timestamp())

def norm(name):
    if not name: return ''
    t = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode('ascii').lower()
    t = re.sub(r'^[\[\(\s]*(eu\s*[|i]\s*)?(es|spain|espana|esp)\s*[:|\-\]\)]*\s*', '', t)
    t = re.sub(r'#\s*\d+\b', ' ', t)
    t = re.sub(r'\b(movistar\s*\+|movistar|m\+)\b', 'm ', t)
    t = re.sub(r'\bm\s+plus\+?\b', 'm plus', t)
    t = re.sub(r'\b(la\s*liga)\b', 'laliga', t)
    t = re.sub(r'\b(tve\s*1|la\s*1)\b', 'la1', t)
    t = re.sub(r'\b(tve\s*2|la\s*2)\b', 'la2', t)
    t = re.sub(r'\b(a3\s*series|atres\s*series)\b', 'atreseries', t)
    t = re.sub(r'\b(24\s*h|24\s*horas)\b', '24h', t)
    t = re.sub(r'\b(4k|uhd|fhd|full\s*hd|hd|sd|hevc|h\.?265|h\.?264|50fps|60fps|raw|vip|backup|bk|opt|multi|es|spain|esp|tv|channel)\b', ' ', t)
    t = re.sub(r'[^a-z0-9]+', ' ', t).strip()
    return t

def norm_loose(name):
    t = norm(name)
    t = re.sub(r'\b(selekt|tvt|internacional|espana|espanol|en|canal|network)\b', ' ', t)
    return re.sub(r'\s+', ' ', t).strip()

# 2) Lista de canales de España desde Xtream API
print('Descargando canales de Espana...')
cats_raw = json.loads(fetch(f'{s}/player_api.php?username={u}&password={p}&action=get_live_categories', 60))
es_cats = {}
cat_list = []
for x in cats_raw:
    cn = x.get('category_name', '')
    if re.search(r'(^|\|)(eu[|i])?es\b|spain', cn, re.I):
        es_cats[str(x['category_id'])] = len(cat_list)
        cat_list.append(cn)

streams_raw = json.loads(fetch(f'{s}/player_api.php?username={u}&password={p}&action=get_live_streams', 120))
es_streams = [x for x in streams_raw if str(x.get('category_id')) in es_cats]
print(f'Canales ES: {len(es_streams)} en {len(cat_list)} categorias.')

# 3) Cargar guias EPG (dobleM + epgshare01 + tdtchannels + proveedor)
now = datetime.now(timezone.utc).timestamp()
lim = now + 3 * 86400

epg_sources = [
    ('dobleM', 'https://raw.githubusercontent.com/davidmuma/EPG_dobleM/master/guiatv.xml.gz'),
    ('epgshare01', 'https://epgshare01.online/epgshare01/epg_ripper_ES1.xml.gz'),
    ('tdtchannels', 'https://www.tdtchannels.com/epg/TV.xml.gz'),
    ('proveedor', f'{s}/xmltv.php?username={u}&password={p}'),
]

# name_to_key: normalized name -> epg_key; raw_id_to_key: provider epg_channel_id -> epg_key
name_to_key = {}
loose_to_key = {}
prov_id_to_key = {}
all_progs = {}   # epg_key -> list of [start, stop, title, desc, cat]
key_display = {} # epg_key -> clean display name

for src_name, url in epg_sources:
    try:
        print(f'Descargando guia {src_name}...')
        raw = fetch(url, 180)
        root = ET.fromstring(raw)
    except Exception as e:
        print(f'Aviso: no se pudo cargar {src_name}: {e}')
        continue

    local_progs = {}
    for pr in root.findall('programme'):
        try:
            a, b = parse_time(pr.get('start')), parse_time(pr.get('stop'))
        except Exception:
            continue
        if b < now - 3600 or a > lim:
            continue
        ti = (pr.findtext('title') or '').strip()
        de = (pr.findtext('desc') or '').strip()[:220]
        cat = ' '.join(x.text or '' for x in pr.findall('category'))
        local_progs.setdefault(pr.get('channel'), []).append([a, b, ti, de, cat])

    for ch in root.findall('channel'):
        cid = ch.get('id')
        plist = local_progs.get(cid)
        if not plist:
            continue
        ekey = f'{src_name}:{cid}'
        dnames = [dn.text.strip() for dn in ch.findall('display-name') if dn.text and dn.text.strip()]
        if not dnames:
            dnames = [cid]
        plist.sort()
        all_progs[ekey] = plist
        key_display[ekey] = dnames[0]
        if src_name == 'proveedor':
            prov_id_to_key[cid] = ekey
        for dn in dnames:
            nk = norm(dn)
            if nk and nk not in name_to_key:
                name_to_key[nk] = ekey
            lk = norm_loose(dn)
            if lk and lk not in loose_to_key:
                loose_to_key[lk] = ekey
        # also index cid itself normalized
        n_cid = norm(cid.split('.')[0])
        if n_cid and n_cid not in name_to_key:
            name_to_key[n_cid] = ekey

# 4) Emparejar cada canal español con su EPG
channels = []
used_keys = {}  # epg_key -> first clean Spanish channel name
matched = 0
for st in es_streams:
    cname = (st.get('name') or '').strip()
    cid_idx = es_cats[str(st.get('category_id'))]
    icon = st.get('stream_icon') or ''
    epg_id = (st.get('epg_channel_id') or '').strip()

    ekey = ''
    if epg_id and epg_id in prov_id_to_key:
        ekey = prov_id_to_key[epg_id]
    if not ekey:
        nk = norm(cname)
        lk = norm_loose(cname)
        if nk in name_to_key:
            ekey = name_to_key[nk]
        elif lk in loose_to_key:
            ekey = loose_to_key[lk]
        elif epg_id:
            n_eid = norm(epg_id.split('.')[0])
            if n_eid in name_to_key:
                ekey = name_to_key[n_eid]
    if ekey:
        matched += 1
        used_keys.setdefault(ekey, cname)
    channels.append([cname, cid_idx, icon, ekey])

# Compactar claves de EPG a índices numéricos para ahorrar espacio
key_list = sorted(used_keys.keys())
key_to_idx = {k: i for i, k in enumerate(key_list)}
P = []
for k in key_list:
    # quitar campo category (índice 4) para el JSON final
    P.append([[a, b, ti, de] for a, b, ti, de, _ in all_progs[k]])

D = [[n, c, ic, key_to_idx[e] if e else -1] for n, c, ic, e in channels]

# 5) Apartado de deportes (Fútbol hasta 2ª RFEF + Baloncesto)
FUT = ['laliga', 'la liga', 'hypermotion', 'primera rfef', 'segunda rfef', '1a rfef', '2a rfef', '1ª rfef', '2ª rfef',
       'primera federacion', 'segunda federacion', 'primera federación', 'segunda federación',
       'copa del rey', 'supercopa', 'champions', 'europa league', 'conference league', 'premier league',
       'serie a', 'bundesliga', 'ligue 1', 'mundial de clubes', 'liga f', 'fútbol', 'futbol', 'football', 'soccer',
       'eurocopa', 'nations league', 'clasificacion mundial', 'selección española', 'seleccion espanola']
BAS = ['acb', 'liga endesa', 'euroliga', 'euroleague', 'eurocup', 'nba', 'baloncesto', 'basket', 'basketball',
       'copa del rey de baloncesto', 'bcl', 'feb', 'primera feb', 'leb oro']
BAD = ['sem emiss', 'resum', 'magazyn', 'stories', 'informe', 'nascar', 'highlights', 'previa', 'programa',
       'noticias', 'sin emisi', 'fighting', 'magazine', 'review', 'documental', 'tertulia', 'el dia despues',
       'el día después', 'estudio estadio', 'chiringuito', 'golazo']
NOFUT = ['fútbol americano', 'futbol americano', 'nfl', 'fútbol sala', 'futbol sala', 'futsal']

sport = []
seen = set()
for k in key_list:
    ch_name = key_display.get(k, used_keys[k])
    for a, b, ti, de, cat in all_progs[k]:
        if b - a < 45 * 60:
            continue
        tl = ti.lower()
        if re.match(r'^(m\+|dazn|movistar)(\s|$)', tl) or any(x in tl for x in BAD):
            continue
        txt = f'{ti} {cat}'.lower()
        kind = None
        if any(w in txt for w in BAS) and not re.search(r'\bbasket(ball)? 3x3\b', txt):
            kind = 'B'
        if any(w in txt for w in FUT) and not any(w in txt for w in NOFUT):
            kind = kind or 'F'
        if kind:
            sig = (a, tl, ch_name.lower())
            if sig not in seen:
                seen.add(sig)
                sport.append([a, b, ti, ch_name, kind])
sport.sort()

# 6) Generar HTML
html = open(os.path.join(base, 'plantilla.html'), encoding='utf-8').read()
html = (html.replace('__CATS__', json.dumps(cat_list, ensure_ascii=False))
            .replace('__DATA__', json.dumps(D, ensure_ascii=False))
            .replace('__PROGS__', json.dumps(P, ensure_ascii=False))
            .replace('__SPORT__', json.dumps(sport, ensure_ascii=False))
            .replace('__GEN__', datetime.now().strftime('%d/%m/%Y %H:%M')))

if os.environ.get('WEB_PASS'):
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(hashes.SHA256(), 32, salt, 200000).derive(os.environ['WEB_PASS'].strip().encode())
    ct = AESGCM(key).encrypt(iv, html.encode('utf-8'), None)
    b64 = lambda x: base64.b64encode(x).decode()
    html = open(os.path.join(base, 'candado.html'), encoding='utf-8').read() \
        .replace('__SALT__', b64(salt)).replace('__IV__', b64(iv)).replace('__CT__', b64(ct))

out_path = os.path.join(base, 'GuiaTV.html')
open(out_path, 'w', encoding='utf-8').write(html)
if tmp: shutil.rmtree(tmp, ignore_errors=True)
print(f'Listo: {len(D)} canales ES ({matched} con guia, {len(P)} guias unicas), {len(sport)} partidos. Tamano: {os.path.getsize(out_path)//1024} KB')
