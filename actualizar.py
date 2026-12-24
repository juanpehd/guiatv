import os, json, re, sqlite3, shutil, gzip, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
base = os.path.dirname(os.path.abspath(__file__))

# 1) datos de la cuenta: de variables de entorno (web) o desde IPTVnator (PC)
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
url = f"{s.rstrip('/')}/xmltv.php?username={u}&password={p}"

# 2) descargar guia
print('Descargando guia...')
data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=300).read()
if data[:2] == b'\x1f\x8b': data = gzip.decompress(data)
root = ET.fromstring(data)

def t(x):
    x = x.strip(); dt = datetime.strptime(x[:14], '%Y%m%d%H%M%S')
    m = re.search(r'([+-])(\d\d)(\d\d)', x[14:])
    off = timedelta(hours=int(m[2]), minutes=int(m[3])) * (1 if m[1] == '+' else -1) if m else timedelta()
    return int((dt - off).replace(tzinfo=timezone.utc).timestamp())

FUT = ['laliga', 'la liga', 'hypermotion', 'primera rfef', 'segunda rfef', '1ª rfef', '2ª rfef', 'primera federación',
       'segunda federación', 'copa del rey', 'supercopa', 'champions', 'europa league', 'conference league', 'premier league',
       'serie a', 'bundesliga', 'ligue 1', 'mundial de clubes', 'liga f', 'fútbol', 'futbol', 'football', 'soccer', 'eurocopa', 'nations league']
BAS = ['acb', 'liga endesa', 'euroliga', 'euroleague', 'eurocup', 'nba', 'baloncesto', 'basket', 'basketball', 'copa del rey de baloncesto', 'bcl']
BAD = ['sem emiss', 'resum', 'magazyn', 'stories', 'informe', 'nascar', 'highlights', 'previa', 'programa', 'noticias', 'sin emisi', 'fighting', 'magazine', 'review']
NOFUT = ['fútbol americano', 'futbol americano', 'nfl', 'fútbol sala', 'futbol sala']

names, icons = {}, {}
for ch in root.findall('channel'):
    i = ch.get('id'); dn = ch.find('display-name'); ic = ch.find('icon')
    names[i] = dn.text if dn is not None and dn.text else i
    if ic is not None: icons[i] = ic.get('src')
now = datetime.now(timezone.utc).timestamp(); lim = now + 4 * 86400
progs, sport = {}, []
for pr in root.findall('programme'):
    try: a, b = t(pr.get('start')), t(pr.get('stop'))
    except Exception: continue
    if b < now - 3600 or a > lim: continue
    ti = (pr.findtext('title') or '').strip(); de = (pr.findtext('desc') or '').strip()
    cat = ' '.join(x.text or '' for x in pr.findall('category'))
    ch = pr.get('channel')
    progs.setdefault(ch, []).append([a, b, ti, de[:300]])
    txt = f'{ti} {cat}'.lower(); tl = ti.lower()
    kind = None
    if re.match(r'^(m\+|dazn|movistar)(\s|$)', tl) or any(k in tl for k in BAD): txt = ''
    if any(k in txt for k in BAS) and not re.search(r'\bbasket(ball)? 3x3\b', txt): kind = 'B'
    if any(k in txt for k in FUT) and not any(k in txt for k in NOFUT): kind = kind or 'F'
    if kind and b - a >= 45 * 60:  # descarta resúmenes cortos
        live = bool(re.search(r'directo|en vivo|\blive\b|\(d\)', txt))
        sport.append([a, b, ti, names.get(ch, ch), kind, live])

# quitar duplicados (mismo partido, misma hora, mismo canal)
seen = set(); sp = []
for x in sorted(sport):
    k = (x[0], x[2].lower(), x[3])
    if k not in seen: seen.add(k); sp.append(x)

D = sorted([{'n': names.get(k, k), 'i': icons.get(k, ''), 'p': sorted(v)} for k, v in progs.items()], key=lambda x: x['n'].lower())
html = open(os.path.join(base, 'plantilla.html'), encoding='utf-8').read()
html = (html.replace('__DATA__', json.dumps(D, ensure_ascii=False))
            .replace('__SPORT__', json.dumps(sp, ensure_ascii=False))
            .replace('__GEN__', datetime.now().strftime('%d/%m/%Y %H:%M')))
if os.environ.get('WEB_PASS'):
    # cifrar la pagina con contraseña (AES-GCM + PBKDF2), se descifra en el navegador
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(hashes.SHA256(), 32, salt, 200000).derive(os.environ['WEB_PASS'].strip().encode())
    ct = AESGCM(key).encrypt(iv, html.encode('utf-8'), None)
    b = lambda x: base64.b64encode(x).decode()
    html = open(os.path.join(base, 'candado.html'), encoding='utf-8').read() \
        .replace('__SALT__', b(salt)).replace('__IV__', b(iv)).replace('__CT__', b(ct))
open(os.path.join(base, 'GuiaTV.html'), 'w', encoding='utf-8').write(html)
if tmp: shutil.rmtree(tmp, ignore_errors=True)
print(f'Listo: {len(D)} canales, {len(sp)} partidos.')
