"""Shared local workspace session. Only the search surface is anonymous."""
import hashlib
import secrets
import time
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse


SECRET = secrets.token_bytes(32)
COOKIE = 'rich_workspace'
PUBLIC = {'/assets/vue.global.prod.js', '/assets/workspace.css', '/search', '/api/search', '/assets/app.css'}
MODULES = {'/processing','/extraction','/classification','/', '/documents', '/sources', '/assistant', '/rules', '/files', '/library', '/training'}
PASSWORD_HASH = 'b03ddf3ca2e714a6548e7495e2a03f5e824eaac9837cd7f159c67b90fb4b7342'


def signature(expires):
    import hmac
    return hmac.digest(SECRET, expires.encode(), 'sha256').hex()


def unlocked(request):
    expires, _, mac = request.cookies.get(COOKIE, '').partition('.')
    return (expires.isascii() and expires.isdigit() and len(expires) <= 12
            and int(expires) > time.time() and secrets.compare_digest(mac.encode(), signature(expires).encode()))


async def gate(request, call_next):
    path = request.url.path
    request.state.unlocked = unlocked(request)
    if request.method == 'GET' and path == '/' and 'rename' not in request.query_params:
        return RedirectResponse('/search')
    if request.method == 'POST' and path == '/lock':
        response = RedirectResponse('/search', 303)
        response.delete_cookie(COOKIE)
        return response
    if request.method == 'POST' and path == '/unlock':
        form = await request.form()
        digest = hashlib.sha256(str(form.get('password', '')).encode()).hexdigest()
        if not secrets.compare_digest(digest, PASSWORD_HASH):
            return login('Incorrect password. Try again.', str(form.get('next','')))
        target = str(form.get('next', '')).split('?')[0]
        if target not in MODULES:
            target = '/documents'
        response = RedirectResponse('/?rename=1' if target == '/' else target, 303)
        expires = str(int(time.time()) + 28800)
        response.set_cookie(COOKIE, expires + '.' + signature(expires),
                            max_age=28800, httponly=True, samesite='strict')
        return response
    if not request.state.unlocked and not (request.method == 'GET' and path in PUBLIC):
        if request.method == 'GET' and path in MODULES:
            return login(target=path)
        return JSONResponse({'detail': 'Unlock the workspace first.'}, 403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    return response


def login(message='', target=''):
    from html import escape
    return HTMLResponse('''<!doctype html><title>Unlock Project RICH</title>
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <link rel="stylesheet" href="/assets/workspace.css"><body>
    <main class="panel stack" style="max-width:420px;background:white;margin:12vh auto;padding:32px">
    <a class="brand" href="/search" style="padding:0"><span class="mark">R</span> Project RICH</a>
    <h2>Unlock workspace</h2>
    <form class="stack" method="post" action="/unlock">
    <input type="hidden" name="next" value="''' + escape(target) + '''"><label>Password <input name="password" type="password" required autofocus></label>
    <button class="solid">Unlock</button></form><p role="alert">''' + message + '''</p>
    <a class="link" href="/search">Back to public search</a></main></body>''')
