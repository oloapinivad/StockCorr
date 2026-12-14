"""Immagini del README (docs/img) dalla cartella demo: apre l'app in Chrome senza interfaccia e ritaglia le sezioni.

    python tools/make_demo.py
    STOCKCORR_HOME=demo streamlit run app.py --server.port 8598 --server.headless true &
    python tools/make_screenshots.py http://localhost:8598

Serve Google Chrome (percorso predefinito di macOS, o variabile CHROME) e le librerie `websockets`, `requests` e `Pillow` (già nell'ambiente dell'app).
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests
import websockets
from PIL import Image

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8598").rstrip("/")
OUT = Path(__file__).resolve().parents[1] / "docs" / "img"
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
WIDTH, DPR = 1280, 1.5
PORT = 9333

# (file, percorso, testo da attendere, azioni JS prima dello scatto, [(testo di inizio, testo di fine o None)] sezioni da ritagliare)
SHOTS = [
    ("recap-valore.png", "/recap", "Valore nel tempo", None, [("Valore attuale", "Come è composto")]),
    ("recap-composizione.png", "/recap", "Come è composto", None, [("Come è composto", "Rischio dichiarato")]),
    ("recap-rischio.png", "/recap", "Contributo al rischio", None, [("Contributo al rischio", "Profilo ESG")]),
    ("interventi-controlli.png", "/interventi", "Che portafoglio vuoi?", None, [("1 · Che portafoglio vuoi?", "3 · Cosa cambierebbe")]),
    ("interventi-risultato.png", "/interventi", "Operazioni suggerite", None, [("3 · Cosa cambierebbe", "5 · Sovrapposizione")]),
    ("valuta-giudizio.png", "/", "Cerca un titolo", "ISIN:IE00BJ5JNZ06", [("Ha senso nel tuo portafoglio?", "Grafici")]),
]


class Cdp:
    def __init__(self, ws):
        self.ws, self.n = ws, 0

    async def call(self, method: str, **params):
        self.n += 1
        i = self.n
        await self.ws.send(json.dumps({"id": i, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == i:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})

    async def js(self, expr: str):
        r = await self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")


async def wait_ready(c: Cdp, text: str, timeout: float = 150) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        ok = await c.js(f"""(() => {{ const m = document.querySelector('[data-testid="stMain"]'); if (!m) return false;
            const busy = !!document.querySelector('[data-testid="stStatusWidget"]');
            return m.innerText.includes({json.dumps(text)}) && !busy; }})()""")
        if ok:
            await asyncio.sleep(2.5)                 # grafici Plotly: lascia finire il disegno
            return
        await asyncio.sleep(1)
    raise TimeoutError(text)


async def y_of(c: Cdp, text: str, after: float = 0) -> float | None:
    return await c.js(f"""(() => {{ const m = document.querySelector('[data-testid="stMain"]');
        const w = document.createTreeWalker(m, NodeFilter.SHOW_TEXT); let n;
        while ((n = w.nextNode())) {{ if (n.textContent.trim().startsWith({json.dumps(text)})) {{
            const y = n.parentElement.getBoundingClientRect().top + window.scrollY; if (y > {after}) return y; }} }}
        return null; }})()""")


async def shoot(c: Cdp, name: str, path: str, wait: str, action: str | None, sections) -> None:
    await c.call("Page.navigate", url=BASE + path)
    await asyncio.sleep(2)
    await wait_ready(c, wait)
    if action and action.startswith("ISIN:"):
        isin = action[5:]
        await c.js("""(() => { const i = document.querySelector('input[aria-label^="ISIN o ticker"]'); i.focus(); })()""")
        await c.call("Input.insertText", text=isin)
        await c.call("Input.dispatchKeyEvent", type="keyDown", key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r")
        await c.call("Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter", windowsVirtualKeyCode=13)
        await wait_ready(c, "Ha senso nel tuo portafoglio?")
    h = int(await c.js("document.querySelector('[data-testid=\"stMain\"]').scrollHeight") or 3000)
    await c.call("Emulation.setDeviceMetricsOverride", width=WIDTH, height=min(h + 200, 12000), deviceScaleFactor=DPR, mobile=False)
    await asyncio.sleep(2.5)
    for start, end in sections:
        y0 = await y_of(c, start)
        y1 = await y_of(c, end, after=(y0 or 0) + 40) if end else None
        if y0 is None:
            print(f"  ! {name}: sezione «{start}» non trovata")
            continue
        top = max(y0 - 24, 0)
        bottom = (y1 - 8) if y1 else top + 900
        x = await c.js("document.querySelector('[data-testid=\"stMain\"] .block-container, [data-testid=\"stMainBlockContainer\"]').getBoundingClientRect().left")
        w = await c.js("document.querySelector('[data-testid=\"stMain\"] .block-container, [data-testid=\"stMainBlockContainer\"]').getBoundingClientRect().width")
        shot = await c.call("Page.captureScreenshot", format="png", clip=dict(x=x or 0, y=top, width=w or WIDTH, height=max(bottom - top, 200), scale=1),
                            captureBeyondViewport=True)
        im = Image.open(io.BytesIO(base64.b64decode(shot["data"])))
        OUT.mkdir(parents=True, exist_ok=True)
        im.save(OUT / name, optimize=True)
        print(f"  {name}: {im.size[0]}x{im.size[1]}")


async def main() -> None:
    prof = tempfile.mkdtemp(prefix="stockcorr-shots-")
    proc = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}", "--hide-scrollbars",
                             "--force-color-profile=srgb", f"--window-size={WIDTH},1000", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                tabs = requests.get(f"http://127.0.0.1:{PORT}/json", timeout=1).json()
                break
            except Exception:
                time.sleep(0.5)
        ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
        async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
            c = Cdp(ws)
            await c.call("Page.enable")
            for name, path, wait, action, sections in SHOTS:
                print(name)
                await shoot(c, name, path, wait, action, sections)
    finally:
        proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
