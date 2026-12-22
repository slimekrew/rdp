#!/usr/bin/env python3
"""Event-driven browser control daemon for slimekrew/rdp.

Polls ctl/evcmd.json in the repo, drives a persistent stealth Camoufox browser
on the Windows runner, writes the result to ctl/evout.json.
"""
import asyncio, base64, json, os, sys, threading, time, traceback
import urllib.error, urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TOKEN = os.environ.get("GH_TOKEN", "")
REPO = os.environ.get("REPO", "slimekrew/rdp")
try:
    envf = json.load(open(r"C:\shots\ev_env.json", encoding="utf-8-sig"))
    TOKEN = TOKEN or envf.get("GH_TOKEN", "")
    REPO = envf.get("REPO", REPO)
except Exception:
    pass
os.environ["GH_TOKEN"] = TOKEN
os.environ["REPO"] = REPO

API = "https://api.github.com/repos/%s/contents" % REPO
HDR = {"Authorization": "Bearer " + TOKEN, "User-Agent": "rdp-ev-daemon",
       "Accept": "application/vnd.github+json"}
RAW = "https://raw.githubusercontent.com/%s/main" % REPO

loop = None
cm = None
browser = None
ctx = None
page = None
console = []
launch_opts = None

def log(*a):
    try:
        print(time.strftime("[%H:%M:%S]"), *a, flush=True)
    except Exception:
        pass

def gh_get(path):
    req = urllib.request.Request(API + "/" + path + "?x=" + str(int(time.time() * 1000)), headers=HDR)
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.load(r)
    return base64.b64decode(d["content"]), d.get("sha")

def gh_put(path, data, msg, sha=None):
    body = {"message": msg, "content": base64.b64encode(data).decode(), "branch": "main"}
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(API + "/" + path, data=json.dumps(body).encode(), method="PUT",
                                 headers={**HDR, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)

def put_text(path, text, msg):
    for i in range(5):
        try:
            sha = None
            try:
                _, sha = gh_get(path)
            except Exception:
                pass
            return gh_put(path, text.encode("utf-8"), msg, sha)
        except Exception as e:
            log("put_text err", type(e).__name__, str(e)[:140])
            time.sleep(1)
    return None

def upload_png(local, name):
    for i in range(5):
        try:
            sha = None
            try:
                _, sha = gh_get("shots/" + name)
            except Exception:
                pass
            return gh_put("shots/" + name, open(local, "rb").read(), "ev shot " + name, sha)
        except Exception as e:
            log("upload_png err", type(e).__name__, str(e)[:140])
            time.sleep(1)
    return None

def hook(p):
    p.on("console", lambda m: console.append((m.type + ": " + m.text)[:400]))
    p.on("pageerror", lambda e: console.append(("pageerror: " + str(e))[:400]))

BASE_KW = dict(headless=True, os="windows", locale="en-US", humanize=True, geoip=True,
               block_webrtc=True, i_know_what_im_doing=True)
EXTRA_KW = dict(fingerprint_preset=True, canvas_noise=True, pin_cpu_cores=True, disable_coop=True)

async def launch(vp=None):
    global cm, browser, ctx, page, console
    from camoufox.async_api import AsyncCamoufox
    await close()
    opts = dict(BASE_KW)
    if launch_opts:
        opts.update(launch_opts)
    try:
        cm = AsyncCamoufox(**opts, **EXTRA_KW)
        browser = await cm.__aenter__()
    except TypeError as e:
        log("extra kwargs rejected:", e)
        cm = AsyncCamoufox(**opts)
        browser = await cm.__aenter__()
    vp = vp or {"width": 1366, "height": 768}
    ctx = await browser.new_context(viewport=vp, reduced_motion="no-preference")
    page = await ctx.new_page()
    console = []
    hook(page)
    return await state_info()

async def close():
    global cm, browser, ctx, page
    if cm is not None:
        try:
            await cm.__aexit__(None, None, None)
        except Exception as e:
            log("close err", e)
    cm = None; browser = None; ctx = None; page = None

async def state_info():
    info = {"url": page.url if page else None}
    try:
        info["title"] = await page.title()
    except Exception:
        pass
    try:
        info["viewport"] = page.viewport_size
        info["scroll"] = await page.evaluate("()=>({w:document.documentElement.scrollWidth,h:document.documentElement.scrollHeight,iw:window.innerWidth,ih:window.innerHeight,sy:window.scrollY})")
    except Exception as e:
        info["serr"] = str(e)[:120]
    try:
        info["cookies"] = [c["name"] for c in await ctx.cookies()]
    except Exception:
        pass
    return info

async def shot_upload(name, full=False):
    if not name.endswith(".png"):
        name += ".png"
    path = r"C:\shots" + "\\" + name
    await page.screenshot(path=path, full_page=full)
    upload_png(path, name)
    return name

async def human_pause(lo=350, hi=1100):
    import random
    await page.wait_for_timeout(random.randint(lo, hi))

async def dispatch(cmd):
    global page, console, launch_opts
    a = cmd.get("action", "state")
    if a == "shell":
        import subprocess
        pre = "$OutputEncoding=[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", pre + cmd.get("cmd", "")],
                           capture_output=True, text=True, timeout=int(cmd.get("timeout", 120)),
                           encoding="utf-8", errors="replace")
        return {"rc": r.returncode, "out": (r.stdout or "")[-4000:], "err": (r.stderr or "")[-2000:]}
    if a == "launch":
        if cmd.get("opts"):
            launch_opts = cmd["opts"]
        return await launch(cmd.get("viewport"))
    if a == "close":
        await close()
        return {"closed": True}
    if cmd.get("fresh"):
        await launch(cmd.get("viewport"))
    if browser is None:
        await launch(cmd.get("viewport"))
    if a == "newpage":
        page = await ctx.new_page(); console = []; hook(page)
        return await state_info()
    if a == "newcontext":
        # fresh fingerprint profile (new browser launch)
        return await launch(cmd.get("viewport"))
    if a == "viewport":
        await page.set_viewport_size({"width": int(cmd["width"]), "height": int(cmd["height"])})
        await human_pause(200, 500)
        return await state_info()
    if a == "open":
        await page.goto(cmd["url"], wait_until=cmd.get("until", "domcontentloaded"), timeout=int(cmd.get("timeout", 90000)))
        await page.wait_for_timeout(int(cmd.get("wait", 3000)))
        return await state_info()
    if a == "type":
        loc = page.locator(cmd["selector"]).first
        await loc.click(timeout=int(cmd.get("timeout", 15000)))
        await human_pause(150, 450)
        await page.keyboard.press(cmd.get("clear", "Control+A"))
        await page.keyboard.press("Backspace")
        await human_pause(100, 300)
        await page.keyboard.type(cmd.get("text", ""), delay=int(cmd.get("delay", 85)))
        await human_pause(200, 600)
        return await state_info()
    if a == "fill":
        await page.locator(cmd["selector"]).first.fill(cmd.get("text", ""), timeout=15000)
        await page.wait_for_timeout(int(cmd.get("wait", 300)))
        return await state_info()
    if a == "click":
        loc = page.locator(cmd["selector"])
        if "nth" in cmd:
            loc = loc.nth(int(cmd["nth"]))
        await loc.click(timeout=int(cmd.get("timeout", 12000)))
        await page.wait_for_timeout(int(cmd.get("wait", 800)))
        return await state_info()
    if a == "clicktext":
        text = cmd["text"]
        loc = page.get_by_text(text, exact=bool(cmd.get("exact", False)))
        if "nth" in cmd:
            loc = loc.nth(int(cmd["nth"]))
        await loc.first.click(timeout=int(cmd.get("timeout", 12000)))
        await page.wait_for_timeout(int(cmd.get("wait", 800)))
        return await state_info()
    if a == "press":
        await page.keyboard.press(cmd["key"])
        await page.wait_for_timeout(int(cmd.get("wait", 400)))
        return await state_info()
    if a == "wait":
        await page.wait_for_timeout(int(cmd.get("ms", 1000)))
        return await state_info()
    if a == "scroll":
        if "selector" in cmd:
            await page.locator(cmd["selector"]).first.scroll_into_view_if_needed(timeout=8000)
        else:
            await page.evaluate("(y)=>window.scrollTo({top:y,behavior:'smooth'})", cmd.get("y", 0))
        await page.wait_for_timeout(int(cmd.get("wait", 600)))
        return await state_info()
    if a == "eval":
        res = await page.evaluate(cmd["js"], cmd.get("arg"))
        return {"eval": res}
    if a == "console":
        res = {"console": console[-int(cmd.get("n", 30)):]}
        console = []
        return res
    if a == "page_html":
        h = await page.content()
        if cmd.get("file"):
            open(r"C:\shots\\" + cmd["file"], "w", encoding="utf-8").write(h)
            return {"file": cmd["file"], "len": len(h)}
        return {"html": h[:int(cmd.get("len", 2000))]}
    if a == "shot":
        name = await shot_upload(cmd.get("name", "shot"), bool(cmd.get("full", False)))
        return {"shot": name, **await state_info()}
    if a == "frames":
        out = []
        for fr in page.frames:
            try:
                txt = await fr.evaluate("()=>document.body?document.body.innerText.slice(0,300):''")
            except Exception as e:
                txt = "ERR " + str(e)[:80]
            out.append({"url": fr.url, "name": fr.name, "text": txt})
        return {"frames": out}
    if a == "frame_eval":
        for fr in page.frames:
            if cmd.get("url", "") in fr.url:
                return {"eval": await fr.evaluate(cmd["js"], cmd.get("arg"))}
        raise RuntimeError("frame not found")
    if a == "frame_click":
        for fr in page.frames:
            if cmd.get("url", "") in fr.url:
                await fr.locator(cmd["selector"]).first.click(timeout=int(cmd.get("timeout", 8000)))
                await page.wait_for_timeout(int(cmd.get("wait", 1000)))
                return await state_info()
        raise RuntimeError("frame not found")
    if a == "mouseclick":
        import random
        x = float(cmd["x"]) + random.uniform(-3, 3)
        y = float(cmd["y"]) + random.uniform(-3, 3)
        await page.mouse.move(x - 40, y - 20)
        await page.wait_for_timeout(random.randint(60, 160))
        await page.mouse.click(x, y, delay=random.randint(40, 120))
        await page.wait_for_timeout(int(cmd.get("wait", 800)))
        return await state_info()
    if a == "frames_click_xy":
        # click at page coords inside first matching iframe offset
        for fr in page.frames:
            if cmd.get("url", "") in fr.url and fr.frame_element:
                el = await fr.frame_element()
                box = await el.bounding_box()
                if box:
                    await page.mouse.click(box["x"] + box["width"] * float(cmd.get("rx", 0.5)),
                                           box["y"] + box["height"] * float(cmd.get("ry", 0.5)))
                    await page.wait_for_timeout(int(cmd.get("wait", 1000)))
                    return {"box": box, **await state_info()}
        raise RuntimeError("frame not found")
    if a == "cookies":
        return {"cookies": await ctx.cookies()}
    if a == "storage":
        return {"storage": await page.evaluate("()=>Object.fromEntries(Object.entries(localStorage).map(([k,v])=>[k,String(v).slice(0,200)]))")}
    raise RuntimeError("unknown action " + a)

def write_out(cid, ok, result=None, error=None):
    body = {"id": cid, "ok": ok, "result": result, "error": error,
            "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    put_text("ctl/evout.json", json.dumps(body, ensure_ascii=False, indent=1), "evout " + str(cid))

def worker():
    global loop
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_forever()

print("boot start v5", flush=True)
threading.Thread(target=worker, daemon=True).start()
time.sleep(0.5)
write_out("boot", True, {"msg": "daemon up v5", "repo": REPO})
print("boot done", flush=True)
last = "boot"
try:
    raw, sha = gh_get("ctl/evcmd.json")
    last = str(json.loads(raw.decode("utf-8-sig")).get("id", "boot"))
    print("boot last", last, flush=True)
except Exception:
    pass
while True:
    try:
        raw, sha = gh_get("ctl/evcmd.json")
        cmd = json.loads(raw.decode("utf-8-sig"))
        cid = str(cmd.get("id", ""))
        if cid and cid != last:
            last = cid
            print("run", cid, cmd.get("action"), flush=True)
            try:
                fut = asyncio.run_coroutine_threadsafe(dispatch(cmd), loop)
                res = fut.result(timeout=float(cmd.get("timeout_s", 240)))
                write_out(cid, True, res, None)
            except Exception as e:
                write_out(cid, False, None, type(e).__name__ + ": " + str(e)[:800] + "\n" + traceback.format_exc()[-1200:])
            print("done", cid, flush=True)
    except urllib.error.HTTPError as e:
        if e.code not in (404,):
            time.sleep(2)
    except Exception as e:
        print("poll err", type(e).__name__, str(e)[:200], flush=True)
    time.sleep(2)
