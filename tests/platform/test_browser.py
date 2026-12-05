"""Browser and SDK acceptance against the local PostgreSQL API."""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

import pytest

pytest.importorskip("psycopg")
from .test_workflows import platform as platform_fixture

platform = platform_fixture

ROOT = Path(__file__).resolve().parents[2]


def free_port():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.skipif(
    os.environ.get("SJN_BROWSER_TEST") != "1",
    reason="Set SJN_BROWSER_TEST=1 with web dependencies and Chromium installed",
)
def test_console_onboarding_and_sdk(platform, monkeypatch):
    import jwt
    import uvicorn
    from playwright.sync_api import expect, sync_playwright

    from sjn_client import SJN
    from sjn_grammar.server import openrouter
    from sjn_platform.api import app

    _, sign = platform
    token = sign()["Authorization"].split()[1]
    subject = jwt.decode(token, options={"verify_signature": False})["sub"]
    monkeypatch.setattr(openrouter, "generate", lambda *a, **kw: '{"answer":"yes"}')
    api_port, web_port = free_port(), free_port()
    base = f"http://127.0.0.1:{api_port}"
    origin = f"http://127.0.0.1:{web_port}"
    api = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="error")
    )
    thread = threading.Thread(target=api.run, daemon=True)
    thread.start()
    env = {
        **os.environ,
        "VITE_SUPABASE_URL": "https://sjn-test.supabase.invalid",
        "VITE_SUPABASE_PUBLISHABLE_KEY": "sb_publishable_test",
        "SJN_DEV_API_URL": base,
    }
    web = subprocess.Popen(
        [
            shutil.which("node"),
            "node_modules/vite/bin/vite.js",
            "--port",
            str(web_port),
            "--strictPort",
            "--host",
            "127.0.0.1",
        ],
        cwd=ROOT / "apps/web",
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                with urlopen(origin, timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as pw:
            launch = {}
            if os.getenv("SJN_CHROMIUM_PATH"):
                launch["executable_path"] = os.environ["SJN_CHROMIUM_PATH"]
            browser = pw.chromium.launch(**launch)
            page = browser.new_page()
            session = {
                "access_token": token,
                "token_type": "bearer",
                "refresh_token": "test-refresh",
                "expires_in": 3600,
                "user": {
                    "id": subject,
                    "email": "developer@example.invalid",
                    "aud": "authenticated",
                    "role": "authenticated",
                    "app_metadata": {},
                    "user_metadata": {},
                    "created_at": datetime.now(UTC).isoformat(),
                },
            }

            def auth(route):
                headers = {
                    "access-control-allow-origin": origin,
                    "access-control-allow-headers": "*",
                    "access-control-allow-methods": "GET,POST,OPTIONS",
                }
                if route.request.method == "OPTIONS":
                    route.fulfill(status=204, headers=headers)
                elif "/token" in route.request.url:
                    route.fulfill(json=session, headers=headers)
                else:
                    route.fulfill(json=session["user"], headers=headers)

            page.route("https://sjn-test.supabase.invalid/**", auth)
            page.goto(origin)
            page.get_by_label("Email", exact=True).fill("developer@example.invalid")
            page.get_by_label("Password", exact=True).fill("synthetic-test")
            page.get_by_role("button", name="Sign in", exact=True).click()
            page.get_by_label("Workspace name").fill("Browser acceptance")
            page.get_by_role("button", name="Create workspace", exact=True).click()
            expect(page.get_by_text("No requests in this workspace.")).to_be_visible()
            page.get_by_role("button", name="Providers", exact=True).click()
            page.get_by_label("Name", exact=True).fill("Synthetic provider")
            page.get_by_label("Model ID").fill("synthetic/model")
            page.get_by_label("Provider API key").fill("synthetic")
            page.get_by_role("button", name="Save provider").click()
            expect(page.get_by_role("cell", name="Synthetic provider")).to_be_visible()
            page.get_by_role("button", name="Schemas", exact=True).click()
            page.get_by_label("Name", exact=True).fill("Answer")
            page.get_by_role("button", name="Save draft").click()
            page.get_by_role("button", name="Compile and publish").click()
            expect(page.locator("#view pre")).to_contain_text("content_hash")
            page.get_by_role("button", name="Deployments", exact=True).click()
            page.get_by_label("Name", exact=True).fill("Answer API")
            page.get_by_role("button", name="Create deployment").click()
            deployment = page.get_by_role("combobox", name="Deployment", exact=True)
            expect(deployment).to_be_visible()
            dep_id = deployment.input_value()
            page.get_by_label("Input", exact=True).fill("Say yes")
            page.get_by_role("button", name="Generate", exact=True).click()
            expect(page.locator("#view pre")).to_contain_text('"status": "completed"')
            page.get_by_role("button", name="API keys", exact=True).click()
            page.get_by_label("Name", exact=True).fill("External SDK")
            page.get_by_label("Expires on").fill(
                (datetime.now(UTC) + timedelta(days=5)).date().isoformat()
            )
            page.get_by_role("button", name="Create key", exact=True).click()
            expect(page.locator("#view pre")).to_contain_text("sjn_test_")
            key = page.locator("#view pre").inner_text()
            assert SJN(base, key).invoke(dep_id, "Browser to Python SDK")["data"] == {
                "answer": "yes"
            }
            script = """import {SJN} from './packages/typescript-client/index.js';
const chunks=[];
for await (const chunk of process.stdin) chunks.push(chunk);
const config=JSON.parse(Buffer.concat(chunks));
const client=new SJN(config.base,config.key);
const reply=await client.invoke(config.id,'Browser to TypeScript client');
if(reply.data.answer!=='yes')process.exit(1);"""
            subprocess.run(
                [shutil.which("node"), "--input-type=module", "-e", script],
                cwd=ROOT,
                input=json.dumps({"base": base, "key": key, "id": dep_id}),
                text=True,
                check=True,
            )
            page.get_by_role("button", name="Overview", exact=True).click()
            expect(
                page.locator("#view table").first.get_by_role(
                    "cell", name="3", exact=True
                )
            ).to_be_visible()
            browser.close()
    finally:
        web.terminate()
        web.wait(timeout=10)
        api.should_exit = True
        thread.join(timeout=10)
