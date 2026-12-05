"""Self-contained sign-in surface, available before authentication."""

from fastapi import Response


def login_page(error: bool = False) -> Response:
    message = (
        '<p class="error" role="alert">That password wasn’t accepted. Try again.</p>'
        if error
        else ""
    )
    return Response(
        """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · SJN Grammar</title><style>
*{box-sizing:border-box}body{margin:0;background:#f6f5ef;color:#192c27;
font:16px/1.6 'Segoe UI',system-ui,sans-serif;min-height:100vh}
header{padding:24px 6vw;border-bottom:1px solid #c9d1c6;font-size:24px;
font-weight:750}header span{font-size:16px;font-weight:400;margin-left:8px}
main{max-width:1100px;margin:auto;padding:90px 32px;display:grid;
grid-template-columns:1.2fr 1fr;gap:100px;align-items:center}
h1{font-size:clamp(36px,5vw,62px);line-height:1.08;letter-spacing:-.03em;
font-weight:650;margin:0 0 24px}p{color:#4d635b;max-width:42ch}
form{padding:36px;background:#fffef9;border:1px solid #c9d1c6;border-radius:12px}
h2{font-size:24px;line-height:1.3;margin:0 0 8px}form p{margin:0 0 24px}
label{display:block;font-weight:600;font-size:14px;margin:0 0 8px}
input{width:100%;font:inherit;padding:13px;border:1px solid #80958a;
border-radius:6px;background:white;color:#192c27}
button{font:600 16px/1.5 'Segoe UI',sans-serif;width:100%;margin-top:20px;
padding:13px;background:#1f5a44;color:white;border:0;border-radius:6px;cursor:pointer}
button:hover{background:#164232}:focus-visible{outline:3px solid #37866a;
outline-offset:3px}.note{font-size:13px;margin:20px 0 0}.error{color:#942e23;
font-size:14px;margin:16px 0 0}footer{padding:24px 6vw;color:#4d635b;font-size:13px}
@media(max-width:760px){main{grid-template-columns:1fr;gap:32px;padding:40px 24px}
form{padding:24px}h1{font-size:40px}header{padding:20px 24px}}
</style></head><body><header>SJN<span>Grammar</span></header><main>
<section><h1>Good structure.<br>Starts here.</h1>
<p>Turn source material into structured JSON,
with schema checks built into your workflow.</p></section>
<form method="post" action="/playground/login"><h2>Enter your workspace</h2>
<p>This workspace is password protected.</p>
<label for="password">Workspace password</label>
<input id="password" type="password" name="password" autocomplete="current-password"
required autofocus aria-describedby="help">"""
        + message
        + """<button type="submit">Enter workspace</button><p class="note" id="help">
Need access? Ask the workspace owner for the password.</p></form></main>
<footer>SJN Grammar · Structured generation with Tinsel Alpha</footer></body></html>""",
        status_code=401 if error else 200,
        media_type="text/html",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                "frame-ancestors 'none'; base-uri 'none'"
            ),
        },
    )
