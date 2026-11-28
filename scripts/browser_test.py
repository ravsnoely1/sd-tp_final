"""Teste de navegador: interface, serviços, tempo real, histórico e reconexão após falha de réplica."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
import time

from playwright.async_api import async_playwright, expect


def tracker(page):
    state = {"instance": None, "ready": 0, "closed": 0}

    def on_websocket(ws):
        def on_frame(payload):
            try:
                data = json.loads(payload)
            except (TypeError, ValueError):
                return
            if isinstance(data, dict) and data.get("type") == "ready":
                state["instance"] = data["instance"]
                state["ready"] += 1

        def on_close(_):
            state["closed"] += 1

        ws.on("framereceived", on_frame)
        ws.on("close", on_close)

    page.on("websocket", on_websocket)
    return state


async def until(condition, timeout, description):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError(description)
        await asyncio.sleep(0.05)


def exact(text):
    return re.compile(f"^{re.escape(text)}$")


def bubble(page, text):
    return page.locator("#messages article p").filter(has_text=exact(text))


async def register(page, url, username, password):
    await page.goto(url)
    await page.click("#toggle-auth")
    await page.fill("#username", username)
    await page.fill("#password", password)
    await page.click("#auth-submit")
    await expect(page.locator("#connection")).to_have_text("Conectado", timeout=15000)


async def create_room(page, kind, members, name=""):
    await page.click("#new-room")
    await page.select_option("#room-kind", kind)
    if kind == "group":
        await page.fill("#group-name", name)
    for member in members:
        await page.locator("#people label").filter(has_text=exact(member)).locator("input").check()
    await page.click("#room-form button[type=submit]")
    await expect(page.locator("#room-dialog")).not_to_be_visible()
    await expect(page.locator("#room-title")).to_have_text(name or members[0])


async def open_room(page, title):
    await page.locator("#rooms .room-item").filter(has=page.locator("strong", has_text=exact(title))).click()
    await expect(page.locator("#room-title")).to_have_text(title)


async def send(page, text):
    await page.fill("#message", text)
    await page.press("#message", "Enter")


async def delivery(sender, receivers, text):
    started = time.monotonic()
    await send(sender, text)
    result = {}
    for name, page in receivers.items():
        await expect(bubble(page, text)).to_be_visible(timeout=10000)
        result[name] = round((time.monotonic() - started) * 1000, 1)
    return result


async def run(args):
    run_id = secrets.token_hex(4)
    password = secrets.token_urlsafe(12)
    names = {key: f"bt_{run_id}_{key}" for key in "abc"}
    group = f"Grupo {run_id}"
    report = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "run_id": run_id, "target": args.url, "users": names, "steps": [], "deliveries_ms": {}, "screenshots": [], "errors": []}
    args.screens.mkdir(parents=True, exist_ok=True)

    def done(step):
        report["steps"].append(step)
        print(f"ok {step}", flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            pages, states = {}, {}
            for key in "abc":
                context = await browser.new_context(viewport={"width": 1280, "height": 800})
                pages[key] = await context.new_page()
                states[key] = tracker(pages[key])
            a, b, c = pages["a"], pages["b"], pages["c"]

            login = await (await browser.new_context(viewport={"width": 1280, "height": 800})).new_page()
            await login.goto(args.url)
            await expect(login.locator("#auth-form")).to_be_visible()
            path = args.screens / "login-1280.png"
            await login.screenshot(path=path)
            report["screenshots"].append(str(path))

            for key in "abc":
                await register(pages[key], args.url, names[key], password)
            report["instances"] = {key: states[key]["instance"] for key in "abc"}
            done("register, login and WebSocket ready for three users")

            await create_room(a, "direct", [names["b"]])
            await send(a, f"privada-1 {run_id}")
            await open_room(b, names["a"])
            await expect(bubble(b, f"privada-1 {run_id}")).to_be_visible()
            report["deliveries_ms"]["direct_live"] = await delivery(a, {"b": b}, f"privada-2 {run_id}")
            done("direct conversation created, history shown and live delivery")

            await create_room(a, "group", [names["b"], names["c"]], group)
            await open_room(b, group)
            await open_room(c, group)
            await expect(c.locator("#rooms .room-item")).to_have_count(1)
            done("group created; the third user sees only the group")

            report["deliveries_ms"]["group_live"] = await delivery(a, {"b": b, "c": c}, f"grupo-1 {run_id}")
            done("group live delivery to both members")

            await b.reload()
            await expect(b.locator("#connection")).to_have_text("Conectado", timeout=15000)
            await open_room(b, group)
            await expect(bubble(b, f"grupo-1 {run_id}")).to_be_visible()
            done("page reload keeps the session and loads the group history")

            for width, height, label in ((1280, 800, "chat-1280"), (760, 900, "chat-760"), (580, 900, "chat-580")):
                await b.set_viewport_size({"width": width, "height": height})
                path = args.screens / f"{label}.png"
                await b.screenshot(path=path)
                report["screenshots"].append(str(path))
            await b.click("#back")
            path = args.screens / "list-580.png"
            await b.screenshot(path=path)
            report["screenshots"].append(str(path))
            await b.set_viewport_size({"width": 1280, "height": 800})
            await open_room(b, group)
            done("screenshots at 1280, 760 and 580 px")

            target = states["b"]["instance"]
            a_affected = states["a"]["instance"] == target
            b_closed, b_ready, a_ready = states["b"]["closed"], states["b"]["ready"], states["a"]["ready"]
            print(f"KILL {target}", flush=True)
            await until(lambda: states["b"]["closed"] > b_closed, args.kill_timeout, "the WebSocket of the second user was not closed")
            closed_at = time.monotonic()
            await asyncio.sleep(0.5)
            if a_affected:
                await until(lambda: states["a"]["ready"] > a_ready, 60, "the first user did not reconnect")
            await expect(a.locator("#connection")).to_have_text("Conectado", timeout=30000)
            await send(a, f"durante-falha {run_id}")
            await until(lambda: states["b"]["ready"] > b_ready, 60, "the second user did not reconnect")
            reconnect = round(time.monotonic() - closed_at, 3)
            await expect(b.locator("#connection")).to_have_text("Conectado", timeout=15000)
            await expect(bubble(b, f"durante-falha {run_id}")).to_be_visible()
            report["deliveries_ms"]["after_failover"] = await delivery(a, {"b": b}, f"apos-falha {run_id}")
            report["failover"] = {"killed_instance": target, "reconnected_instance": states["b"]["instance"], "reconnect_seconds": reconnect, "first_user_on_killed_instance": a_affected}
            if states["b"]["instance"] == target:
                raise RuntimeError("the second user reconnected to the killed instance")
            done("replica killed: reconnection, message sent during the outage shown, live delivery restored")
        except Exception as exc:
            report["errors"].append(f"{type(exc).__name__}: {exc}")
        finally:
            await browser.close()

    report["passed"] = not report["errors"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost/")
    parser.add_argument("--kill-timeout", type=float, default=120)
    parser.add_argument("--output", type=Path, default=Path("results/browser.json"))
    parser.add_argument("--screens", type=Path, default=Path("results/screens"))
    raise SystemExit(asyncio.run(run(parser.parse_args())))
