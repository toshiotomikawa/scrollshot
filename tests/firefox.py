"""Windows headless integration test. Requires Firefox on PATH and Pillow."""

import socket, json, tempfile, subprocess, time, os, sys
from pathlib import Path
from PIL import Image, ImageChops

repo = Path(__file__).resolve().parents[1]
zoom = len(sys.argv) > 1
tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
profile = Path(tmp.name)
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
prefs = {
    "marionette.port": port,
    "browser.download.dir": str(profile),
    "browser.download.folderList": 2,
    "browser.download.useDownloadDir": True,
    "browser.download.alwaysOpenPanel": False,
    "browser.shell.checkDefaultBrowser": False,
    "browser.startup.homepage_override.mstone": "ignore",
    "browser.startup.firstrunSkipsHomepage": True,
    "layout.css.devPixelsPerPx": sys.argv[1] if zoom else "1.0",
}
(profile / "user.js").write_text(
    "".join(f'user_pref("{k}",{json.dumps(v)});\n' for k, v in prefs.items())
)
p = subprocess.Popen(
    [
        "firefox.exe",
        "-headless",
        "-no-remote",
        "-profile",
        str(profile),
        "-marionette",
        "-remote-allow-system-access",
        "about:blank",
    ],
    env=dict(os.environ, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS="1"),
    creationflags=subprocess.CREATE_NO_WINDOW,
)


def receive():
    size = b""
    while (c := f.read(1)) != b":":
        if not c:
            raise EOFError
        size += c
    return json.loads(f.read(int(size)))


idx = 0


def call(method, **args):
    global idx
    idx += 1
    b = json.dumps([0, idx, method, args]).encode()
    s.sendall(str(len(b)).encode() + b":" + b)
    _, _, err, r = receive()
    if err:
        raise Exception(err["message"][:500])
    return r.get("value", r) if isinstance(r, dict) else r


def js(script, async_=False):
    return call(
        "WebDriver:Execute" + ("Async" if async_ else "") + "Script",
        script=script,
        args=[],
        newSandbox=True,
    )


def context(v):
    call("Marionette:SetContext", value=v)


try:
    for _ in range(80):
        try:
            s = socket.create_connection(("127.0.0.1", port), 0.25)
            break
        except OSError:
            time.sleep(0.1)
    else:
        raise Exception(("no socket", p.poll()))
    s.settimeout(35)
    f = s.makefile("rb")
    print(receive())
    print(
        call("WebDriver:NewSession", capabilities={"alwaysMatch": {}})["capabilities"][
            "browserVersion"
        ]
    )
    print(call("Addon:Install", path=str(repo), temporary=True))
    time.sleep(0.6)
    context("chrome")
    trigger = """document.querySelector('#ext-keyset-id-scrollshot_extensions_invalid key[key="E"][modifiers="accel,alt"]').dispatchEvent(new CustomEvent('command',{bubbles:true}))"""

    def memory():
        return js(
            """const done=arguments[0], mgr=Cc["@mozilla.org/memory-reporter-manager;1"].getService(Ci.nsIMemoryReporterManager);
  const id=WebExtensionPolicy.getByID('scrollshot@extensions.invalid').mozExtensionHostname;
  let totals={},paths={};
  mgr.getReports((proc,path,kind,units,n)=>{
  if(units!==0||!path.startsWith('explicit/'))return;
  if(proc.toLowerCase().includes('extension'))totals.process=(totals.process||0)+n;
  if(path.includes(id)||path.includes("scrollshot@extensions.invalid")){
   totals.named=(totals.named||0)+n;
   const key=path.split('/')[1];paths[key]=(paths[key]||0)+n;
  }
  },null,()=>done([totals,paths]),null,false)""",
            True,
        )

    im = Image.new("RGB", (1, 251))
    for y in range(251):
        im.putpixel((0, y), (y, 50, 100))
    im.save(profile / "rows.png")
    Image.new("RGB", (400, 120), (50, 220, 80)).save(profile / "lazy.png")
    time.sleep(0.25 if zoom else 34)
    print("idle", memory())
    cases = (
        [("Static", 9031), ("Inner", 9031)]
        if zoom
        else [("Static", 8033), ("Lazy", 12000), ("Inner", 9031), ("Huge", 35003)]
    )
    for kind, h in cases:
        inner = kind == "Inner"
        path = profile / (kind + ".html")
        stripes = (
            "".join(
                f"<div style='height:1px;background:rgb({i % 251},50,100)'></div>"
                for i in range(h - 40)
            )
            if zoom
            else ""
        )
        path.write_text(
            f"""<!DOCTYPE html><title>{kind}</title>
  <style>*{{margin:0;scrollbar-width:none}}header{{position:sticky;top:0;height:40px;background:#abcdef}}main{{background:url(rows.png);height:{h - 40}px}}
  section{{{"margin:40px;width:600px;height:413px;overflow:auto" if inner else ""}}}
  img{{position:absolute;top:11000px}}</style><section><header></header><main>{stripes}</main></section>
  """
            + (
                '<img loading="lazy" width="400" height="120" src="lazy.png">'
                if kind == "Lazy"
                else ""
            )
        )
        context("content")
        call("WebDriver:Navigate", url=path.as_uri())
        state = js(
            "const p=document.querySelector('section');(p.clientHeight<500?p:document.scrollingElement).scrollTop=101;return [innerWidth,devicePixelRatio,document.images[0]?.complete]"
        )
        print(kind, state)
        if kind == "Lazy":
            assert state[2] is False
        context("chrome")
        t = time.monotonic()
        js(trigger)
        if inner:
            time.sleep(0.22)
            print("during", memory())
        for _ in range(120):
            files = sorted(profile.glob(kind + " *.png"))
            if (
                len(files) >= (2 if kind == "Huge" else 1)
                and all(i.stat().st_size for i in files)
                and not list(profile.glob("*.part"))
            ):
                break
            time.sleep(0.05)
        time.sleep(0.08)
        print("elapsed", round(time.monotonic() - t, 3))
        context("content")
        restored = js(
            "return [scrollY,document.querySelector('section').scrollTop,document.images[0]?.loading,getComputedStyle(document.querySelector('header')).visibility]"
        )
        assert restored == [
            0 if inner else 101,
            101 if inner else 0,
            "lazy" if kind == "Lazy" else None,
            "visible",
        ], restored
        context("chrome")
        print(
            js(
                "return Services.console.getMessageArray().filter(x=>x.message?.includes('moz-extension')).map(x=>x.message.slice(0,250)).slice(-2)"
            )
        )
        base = 0
        for file in files:
            img = Image.open(file).convert("RGB")
            if zoom:
                sample = img.crop((0, 0, 500, img.height))
                if not inner:
                    ref = sample
                else:
                    assert (
                        ref.size == sample.size
                        and ImageChops.difference(ref, sample).getbbox() is None
                    )
                    print("Identical", sample.size)
                continue
            errors = []
            for i in range(img.height):
                y = base + i
                expected = (
                    (171, 205, 239)
                    if y < 40
                    else (50, 220, 80)
                    if kind == "Lazy" and 11000 <= y < 11120
                    else ((y - 40) % 251, 50, 100)
                )
                actual = img.getpixel((100, i))
                if actual != expected:
                    errors.append((y, actual, expected))
            print(img.size, len(errors), errors[:2])
            assert not errors
            base += img.height
        assert files and (zoom or base == h)

    # Switching tabs during stitching must cancel and restore the source.
    context("content")
    call("WebDriver:Navigate", url=(profile / "Inner.html").as_uri())
    js("document.querySelector('section').scrollTop=87")
    context("chrome")
    count = len(list(profile.glob("Inner *.png")))
    js(trigger)
    time.sleep(0.12)
    js("gBrowser.selectedTab=gBrowser.addTrustedTab('about:blank')")
    time.sleep(0.8)
    js("gBrowser.removeTab(gBrowser.selectedTab)")
    time.sleep(0.2)
    context("content")
    assert js("return document.querySelector('section').scrollTop") == 87
    assert len(list(profile.glob("Inner *.png"))) == count
    print("Tab switch restored position, no extra file")
finally:
    try:
        call("Marionette:Quit", flags=["eForceQuit"])
    except Exception:
        pass
    try:
        p.wait(6)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    tmp.cleanup()
