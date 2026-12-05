"""Checks, politely, whether the /lit/ archives answer this runner without a bot check, and what their search looks like."""
import re
import time
import urllib.error
import urllib.request

UA = 'amznbk-data/1.0 (+https://github.com/UmarPatel77/amznbk-data)'
URLS = ['https://warosu.org/lit/',
        'https://warosu.org/lit/?task=search2&search_text=%22infinite+jest%22',
        'https://archived.moe/_/api/chan/search/?boards=lit&text=%22infinite%20jest%22']
for u in URLS:
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA}), timeout=30)
        code, body = r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:
        code, body = 'error: ' + str(e), ''
    challenged = 'Just a moment' in body or 'cf-chl' in body or 'challenge-platform' in body
    print('==', u, code, 'BOT CHECK' if challenged else '')
    if not challenged:
        print('forms:', re.findall(r'<form[^>]*>', body)[:4])
        print('fields:', sorted(set(re.findall(r'name="([^"]+)"', body)))[:80])
        text = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', body))
        print('text:', text[:2500])
    time.sleep(5)
