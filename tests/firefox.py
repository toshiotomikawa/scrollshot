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
    print(
        call("Addon:Install", path=str(repo), temporary=True, allowPrivateBrowsing=True)
    )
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
    block = 11 if zoom and sys.argv[1] in ("1.1", "1.36", "2.73") else 1
    length = 3186 if block == 11 else 9031
    cases = (
        [("Static", length), ("Inner", length)]
        if zoom
        else [("Static", 8033), ("Lazy", 12000), ("Inner", 9031), ("Huge", 35003)]
    )
    for kind, h in cases:
        inner = kind == "Inner"
        path = profile / (kind + ".html")
        stripes = (
            "".join(
                f"<div style='height:{block}px;background:rgb({i % 251},50,100)'></div>"
                for i in range((h - 40) // block)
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

    def shot(label, markup, title="", failure=False):
        path = profile / (label + ".html")
        path.write_text(
            f"<!doctype html><meta charset=utf-8><title>{label}{title}</title>"
            "<style>*{margin:0;scrollbar-width:none}</style>" + markup,
            encoding="utf-8",
        )
        context("content")
        call("WebDriver:Navigate", url=path.as_uri())
        context("chrome")
        js(trigger)
        for _ in range(100):
            time.sleep(0.05)
            badge, reason = (
                js("""const {ExtensionParent}=ChromeUtils.importESModule("resource://gre/modules/ExtensionParent.sys.mjs");
                const ext=WebExtensionPolicy.getByID('scrollshot@extensions.invalid').extension;
                const action=ExtensionParent.apiManager.global.browserActionFor(ext).action;
                return ['badgeText','title'].map(k=>action.getProperty(gBrowser.selectedTab,k))""")
            )
            files = list(profile.glob(label + "*.png"))
            if badge == "!" or (files and not badge):
                break
        print(label, badge, reason)
        if failure:
            assert badge == "!" and "Page too wide" in reason and not files
            return
        assert len(files) == 1 and not badge and reason == "Scrollshot"
        return Image.open(files[0]).convert("RGB")

    if not zoom:
        for i, title in enumerate(
            [
                "A\u00a0B",
                "A\u00adB",
                "A\u200bB",
                "A\u200eB",
                "\U0001f469\u200d\U0001f4bb",
            ]
        ):
            shot(f"Title{i}", "text", title)
        red, blue, gray = (255, 0, 0), (0, 0, 255), (204, 204, 204)

        def rows(img):
            return list(img.crop((100, 0, 101, img.height)).get_flattened_data())

        bands = "".join(
            f"<div style='height:7px;background:rgb({i % 251},50,100)'></div>"
            for i in range(286)
        )
        for i, height in enumerate(
            ["412.4px", "500.25px", "calc(100vh - 57.7px)", "412.6px"]
        ):
            img = shot(
                f"Fraction{i}",
                f"<section style='overflow:auto;height:{height}'>{bands}</section>",
            )
            assert rows(img) == [(y // 7 % 251, 50, 100) for y in range(2002)]
        css = """<style>section{height:400px;overflow:auto}header,footer{position:sticky;height:40px;transition:all .3s}
        header{top:0;background:red}footer{bottom:0;background:blue}aside{position:fixed;inset:auto 0 0;height:40px;background:red}
        div{height:260px;background:#ccc}</style>"""
        content = ("<header></header><div></div>" * 12) + "<footer></footer>"
        expected = ([red] * 40 + [gray] * 260) * 12 + [blue] * 40
        assert rows(shot("Normal", css + content + "<aside></aside>")) == expected
        assert (
            rows(shot("Sticky", css + "<section>" + content + "</section>")) == expected
        )
        fixed = (
            css
            + "<section><header style='position:fixed;left:0;right:0'></header>"
            + "<div></div>" * 8
            + "</section>"
        )
        assert rows(shot("Fixed", fixed)) == [red] * 40 + [gray] * 2040
        body = "<style>html{height:100%;overflow:hidden}body{height:100%;overflow:auto}</style>"
        assert shot("Body", body + "<div style='height:4000px'></div>").height == 4000
        for i, (width, height, article) in enumerate(
            [("300px", "100px", "0"), ("200px", "90vh", "0"), ("100%", "70vh", "55vh")]
        ):
            img = shot(
                f"Box{i}",
                f"<div style='height:{article}'></div><pre style='overflow:auto;width:{width};height:{height}'><span style='display:block;height:1440px'></span></pre>",
            )
            context("content")
            assert list(img.size) == js(
                "return [document.documentElement.scrollWidth,document.documentElement.scrollHeight]"
            )
        shot("Error", "<div style='width:33000px;height:10px'></div>", failure=True)
        context("content")
        before = call("WebDriver:GetWindowHandle")
        private = call("WebDriver:NewWindow", type="window", private=True)
        call("WebDriver:SwitchToWindow", handle=private["handle"])
        time.sleep(0.3)
        shot("Private", "test")
        assert js(
            """const done=arguments[0];
          const {Downloads}=ChromeUtils.importESModule('resource://gre/modules/Downloads.sys.mjs');
          Promise.all([Downloads.PUBLIC,Downloads.PRIVATE].map(async t=>
            (await (await Downloads.getList(t)).getAll()).some(d=>d.target.path.includes('Private ')))).then(done)""",
            True,
        ) == [False, True]
        context("content")
        call("WebDriver:SwitchToWindow", handle=before)

    # Switching tabs during stitching must cancel and restore the source.
    context("content")
    call("WebDriver:Navigate", url=(profile / "Inner.html").as_uri())
    js("document.querySelector('section').scrollTop=87")
    context("chrome")
    count = len(list(profile.glob("Inner *.png")))
    js(trigger)
    time.sleep(0.05)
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
