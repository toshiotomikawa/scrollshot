"""Windows headless integration test. Requires Firefox on PATH and Pillow."""

from io import BytesIO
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
    "browser.shell.skipDefaultBrowserCheckOnFirstRun": True,
    "browser.aboutwelcome.enabled": False,
    "startup.homepage_welcome_url": "",
    "startup.homepage_welcome_url.additional": "",
    "browser.messaging-system.whatsNewPanel.enabled": False,
    "browser.newtabpage.activity-stream.asrouter.userprefs.cfr.features": False,
    "browser.newtabpage.activity-stream.asrouter.userprefs.cfr.addons": False,
    "messaging-system.rsexperimentloader.enabled": False,
    "app.normandy.enabled": False,
    "app.shield.optoutstudies.enabled": False,
    "datareporting.policy.dataSubmissionEnabled": False,
    "toolkit.telemetry.reportingpolicy.firstRun": False,
    "browser.startup.upgradeDialog.enabled": False,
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
    env=dict(os.environ, MOZ_HEADLESS="1", MOZ_REMOTE_ALLOW_SYSTEM_ACCESS="1"),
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
        call(
            "Addon:Install",
            path=str(repo / "src"),
            temporary=True,
            allowPrivateBrowsing=True,
        )
    )
    time.sleep(0.6)

    def trigger():
        context("chrome")
        keys = ["\ue009", "\ue008", "y"]
        call(
            "WebDriver:PerformActions",
            actions=[
                {
                    "type": "key",
                    "id": "shortcut",
                    "actions": [{"type": "keyDown", "value": k} for k in keys]
                    + [{"type": "keyUp", "value": k} for k in reversed(keys)],
                }
            ],
        )

    def memory():
        context("chrome")
        return js(
            """const done=arguments[0], mgr=Cc["@mozilla.org/memory-reporter-manager;1"].getService(Ci.nsIMemoryReporterManager);
  const id=WebExtensionPolicy.getByID('scrollshot@toshiotomikawa.github.io').mozExtensionHostname;
  let totals={},paths={};
  mgr.getReports((proc,path,kind,units,n)=>{
  if(units!==0||!path.startsWith('explicit/'))return;
  if(proc.toLowerCase().includes('extension'))totals.process=(totals.process||0)+n;
  if(path.includes(id)||path.includes("scrollshot@toshiotomikawa.github.io")){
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
    context("chrome")
    assert js(
        'return Cc["@mozilla.org/gfx/info;1"].getService(Ci.nsIGfxInfo).isHeadless'
    )
    options = js(
        """return WebExtensionPolicy.getByID('scrollshot@toshiotomikawa.github.io').getURL('options.html')"""
    )

    def checked():
        for _ in range(100):
            value = js("return document.querySelector('input:enabled')?.checked")
            if value is not None:
                return value
            time.sleep(0.05)
        raise AssertionError("Download checkbox did not become ready")

    def setting(enabled):
        context("content")
        call("WebDriver:Navigate", url=options)
        assert checked() != enabled
        js("document.querySelector('input').click()")
        assert checked() == enabled
        call("WebDriver:Refresh")
        assert checked() == enabled

    def clipboard(full=False):
        context("chrome")
        return js(
            """const t = Cc["@mozilla.org/widget/transferable;1"].createInstance(Ci.nsITransferable);
          t.init(null);
          t.addDataFlavor("image/png");
          Services.clipboard.getData(t, Ci.nsIClipboard.kGlobalClipboard);
          const data={};
          t.getTransferData("image/png",data);
          const stream=data.value.QueryInterface(Ci.nsIInputStream);
          const bin=Cc["@mozilla.org/binaryinputstream;1"].createInstance(Ci.nsIBinaryInputStream);
          bin.setInputStream(stream);
          return bin.readByteArray(SIZE);""".replace(
                "SIZE", "bin.available()" if full else "24"
            )
        )

    if not zoom:
        path = profile / "copy.html"
        path.write_text(
            "<!doctype html><title>Copy</title><body style='margin:0;height:2200px;background:red'>"
        )
        context("content")
        call("WebDriver:Navigate", url=path.as_uri())
        trigger()
        time.sleep(0.7)
        png = bytes(clipboard(True))
        assert (
            png.startswith(b"\x89PNG")
            and int.from_bytes(png[20:24], "big") == 2200
            and not list(profile.glob("Copy*.png"))
        )
        print("Clipboard default, no download")
        context("content")
        js("document.body.style.height='35003px';document.body.style.background='linear-gradient(red 99%,blue 99%)'")
        trigger()
        for _ in range(60):
            time.sleep(0.1)
            if int.from_bytes(bytes(clipboard())[20:24], "big") > 2200:
                break
        scaled = Image.open(BytesIO(bytes(clipboard(True))))
        assert 2200 < scaled.height <= 32000 and scaled.width * scaled.height <= 32000000
        assert not list(profile.glob("Copy*.png"))
        assert scaled.convert("RGB").getpixel((10, scaled.height - 10)) == (0, 0, 255)
        print("Scaled clipboard", scaled.size)
        context("content")
        assert not js("return !!document.querySelector('#scrollshot-notice')")
        js("document.body.style.height='150000px'")
        trigger()
        context("content")
        for _ in range(60):
            time.sleep(0.1)
            notice = js("return document.querySelector('#scrollshot-notice')?.textContent")
            if notice:
                break
        assert notice and "half size" in notice and "downloads" in notice
        assert int.from_bytes(bytes(clipboard())[20:24], "big") == 31999
        context("content")
        js("document.body.style.cssText='margin:0;height:2100px;width:33000px;background:red'")
        trigger()
        time.sleep(0.5)
        context("content")
        assert js("return document.querySelector('#scrollshot-notice').checkVisibility()")
        js("document.body.style.width=''")
        trigger()
        time.sleep(0.7)
        retry = Image.open(BytesIO(bytes(clipboard(True)))).convert("RGB")
        assert retry.height == 2100 and retry.getcolors(1) == [
            (retry.width * retry.height, (255, 0, 0))
        ]
        print("Immediate retry: every pixel red, no warning in image")
    if not zoom:
        context("chrome")
        js("gBrowser.selectedBrowser.fullZoom=1.75")
        time.sleep(0.3)
        context("content")
        ratio = js("return devicePixelRatio")
        trigger()
        time.sleep(1)
        assert abs(Image.open(BytesIO(bytes(clipboard(True)))).height - 2100 * ratio) <= 1
        js("gBrowser.selectedBrowser.fullZoom=1")

        # Exercise the actual injected function with a local chat and a recording transport.
        capture = (repo / "src/background.js").read_text(encoding="utf8").split("async function save(")[0]
        path = profile / "chat.html"
        path.write_text('''<!doctype html><style>*{margin:0;padding:0;scrollbar-width:none}
            main{height:320px;width:600px;overflow:auto}li{height:100px}</style>
            <main><ol data-list-id="chat-messages"></ol></main>''')
        for mode in ("copy", "parts", "stall", "rejoin", "placeholder"):
            context("content")
            call("WebDriver:Navigate", url=path.as_uri())
            if mode == "placeholder":
                js("""const img=new Image();img.src="rows.png";img.className="imagePlaceholderVisible";
                    document.body.append(img);img.decode().then(()=>arguments[0](true))""", True)
            result = js('''const done=arguments[0], mode="MODE";
              const location={hostname:"discord.com"}, list=document.querySelector("ol");
              const cap=["copy","parts"].includes(mode), stalled=["stall","rejoin"].includes(mode);
              const row=i=>'<li id="chat-messages-'+i+'"></li>';
              list.innerHTML=Array.from({length:cap?330:8},(_,i)=>row(i)).join("");
              let clicks=0, finishes=[], tiles=0;
              if(stalled){
                list.style.paddingBottom="500px";
                list.parentNode.insertAdjacentHTML("afterend",'<div class="jumpToPresentBar"><button></button></div>');
                document.querySelector("button").onclick=()=>{
                  clicks++;
                  if(mode==="rejoin"){list.style.paddingBottom="0";list.insertAdjacentHTML("beforeend",row(8))}
                };
              }
              if(mode==="placeholder"){
                list.firstChild.className="imageWrapper";
                list.firstChild.append(document.querySelector("img"));
              }
              const browser={runtime:{sendMessage:async msg=>{
                if(msg.finish){
                  finishes.push([msg.finish,msg.part]);
                  if(mode==="copy" || mode==="stall")list.firstChild.remove();
                }
                if(msg.tile)tiles++;
                return true;
              }}};
              const setTimeout=(fn,ms)=>ms===100?queueMicrotask(fn):window.setTimeout(fn,ms);
              const requestAnimationFrame=fn=>queueMicrotask(fn);
            '''.replace("MODE",mode) + capture + '''
              capturePage(mode==="parts").then(()=>done([finishes,clicks,tiles,""]),
                e=>done([finishes,clicks,tiles,e.message]))''', True)
            parts, clicks, tiles, notice = result
            print(mode, result)
            assert ("reading position" in notice) == (mode in ("copy", "stall"))
            if mode == "copy":
                assert parts == [[32000, 0]] and "Copied" in notice
            elif mode == "parts":
                assert parts == [[32000, 1], [1000, 2]] and "numbered" in notice
            elif mode == "stall":
                assert clicks == 1 and parts == [[640, 0]] and "stopped loading" in notice and "copied" in notice
            elif mode == "rejoin":
                assert clicks == 1 and parts == [[900, 0]] and tiles == 3 and not notice
            else:
                assert parts == [[800, 0]] and "pictures" in notice

    setting(True)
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
        trigger()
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
        if kind == "Static":
            png = bytes(clipboard())
            assert int.from_bytes(png[20:24], "big") == Image.open(files[0]).height
        if kind == "Huge":
            context("content")
            assert "numbered" in js(
                "return document.querySelector('[role=alert]').textContent"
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

    def shot(label, markup, title="", failure=None):
        svg = label == "Vector"
        path = profile / (label + (".svg" if svg else ".html"))
        path.write_text(
            markup
            if svg
            else f"<!doctype html><meta charset=utf-8><title>{label}{title}</title>"
            "<style>*{margin:0;scrollbar-width:none}</style>" + markup,
            encoding="utf-8",
        )
        context("content")
        call("WebDriver:Navigate", url=path.as_uri())
        context("chrome")
        trigger()
        for _ in range(100):
            time.sleep(0.05)
            badge, reason = (
                js("""const {ExtensionParent}=ChromeUtils.importESModule("resource://gre/modules/ExtensionParent.sys.mjs");
                const ext=WebExtensionPolicy.getByID('scrollshot@toshiotomikawa.github.io').extension;
                const action=ExtensionParent.apiManager.global.browserActionFor(ext).action;
                return ['badgeText','title'].map(k=>action.getProperty(gBrowser.selectedTab,k))""")
            )
            files = list(profile.glob(label + "*.png"))
            if badge == "!" or (files and not badge):
                break
        print(label, badge, reason)
        if failure:
            assert badge == "!" and failure in reason
            if label in ("Partial", "MarginGrowth"):
                assert "Saved what was captured" in reason and len(files) == 1
                with Image.open(files[0]) as partial:
                    assert 0 < partial.height < 3000 * float(sys.argv[1] if zoom else 1)
            else:
                assert not files
            return
        assert len(files) == 1 and not badge and reason == "Scrollshot"
        return Image.open(files[0]).convert("RGB")

    chat = """<style>body{position:fixed;inset:0;display:flex}
    nav,main,aside{overflow:auto}nav,aside{flex:1}main{width:46%;display:flex}
    header,footer{height:40px;position:sticky}header{top:0;background:red}
    footer{bottom:0;background:blue}main>*{flex:none}</style>
    <nav><div style="height:4000px"></div></nav>
    <main style="flex-direction:DIRECTION">CONTENT</main>
    <aside><div style="height:5000px"></div></aside>
    <script>const list=document.querySelector('main');list.scrollTop=START</script>"""
    parts = [
        "<header></header>",
        "<div style='height:2008px;background:url(rows.png)'></div>",
        "<footer></footer>",
    ]
    for reverse in (False, True):
        start = -87 if reverse else 87
        layout = (
            chat.replace("DIRECTION", "column-reverse" if reverse else "column")
            .replace("CONTENT", "".join(parts[::-1] if reverse else parts))
            .replace("START", str(start))
        )
        img = shot("ChatReverse" if reverse else "Chat", layout)
        context("content")
        assert js("return document.querySelector('main').scrollTop") == start
        if not zoom:
            assert list(img.crop((100, 0, 101, img.height)).get_flattened_data()) == (
                [(255, 0, 0)] * 40 + [(y % 251, 50, 100) for y in range(2008)] + [(0, 0, 255)] * 40
            )

    img_before_history = img
    history = """<main style="height:100vh;overflow:auto;overflow-anchor:none">
        <div style="height:3000px;background:url(rows.png)"></div></main>
        <script>
        const list=document.querySelector('main');
        list.scrollTop=1100;
        list.dataset.start=list.scrollTop;
        function prepend() {
            const top=list.scrollTop;
            const older=document.createElement('div');
            older.style.height='2000px';
            list.prepend(older);
            list.scrollTop=top+2000;
        }
        list.onscroll=()=>{
            if(list.scrollTop===0){list.onscroll=null;LOAD}
        };
        </script>"""
    loads = [("Sync", "prepend()"), ("Timer", "setTimeout(prepend,0)")]
    if not zoom:
        loads.extend([("Loaded", ""), ("Late", "setTimeout(prepend,400)"),
                      ("Slow", "setTimeout(prepend,3000)")])
    for label, load in loads:
        img = shot("History" + label, history.replace("LOAD", load))
        context("content")
        if not zoom:
            assert list(img.crop((100, 0, 101, img.height)).get_flattened_data()) == [
                (y % 251, 50, 100) for y in range(3000)
            ]
        if load:
            for _ in range(70):
                if js("return document.querySelector('main').scrollHeight") == 5000:
                    break
                time.sleep(0.05)
        assert js("const m=document.querySelector('main');return m.scrollTop-m.dataset.start") == (
            2000 if load else 0
        )

    if zoom and sys.argv[1] in ("1.5", "1.75"):
        for size in ("100.43", "100.47", "100.57"):
            fractional = history.replace("LOAD", "prepend()").replace(
                "older.style.height='2000px';",
                f"""older.innerHTML='<div style="height:{size}px"></div>'.repeat(20);""",
            ).replace("top+2000", "top+older.getBoundingClientRect().height")
            shot("FractionalHistory" + size.replace(".", ""), fractional)
            context("content")
            assert js("""const m=document.querySelector('main');
                return Math.abs(m.scrollTop-m.dataset.start-m.firstElementChild.getBoundingClientRect().height)""") < 1

    stream = history.replace("LOAD", """const reply=document.createElement('div');
        list.append(reply);
        setInterval(()=>reply.style.height=reply.offsetHeight+24+'px', 20)""")
    streamed = shot("Streaming", stream)
    context("content")
    assert js("return document.querySelector('main').scrollHeight") > 3000
    if not zoom:
        assert [streamed.getpixel((100, y)) for y in range(3000)] == [
            (y % 251, 50, 100) for y in range(3000)
        ]

    partial = history.replace("LOAD", "list.onscroll=()=>{list.onscroll=null;list.scrollTop=0}")
    shot("Partial", partial, failure="Scroll blocked")

    if not zoom:
        margin = history.replace("LOAD", """list.onscroll=()=>{
            list.onscroll=null;list.firstElementChild.firstElementChild.style.height=(innerHeight+192)+'px'
        }""").replace('<div style="height:3000px;background:url(rows.png)"></div>',
            '<section><div style="height:calc(100vh - 8px);margin-bottom:16px"></div>'
            '<div style="height:2400px"></div></section>')
        shot("MarginGrowth", margin, failure="Layout changed")

    eviction = history.replace("LOAD", """requestAnimationFrame(()=>requestAnimationFrame(()=>{
        list.firstElementChild.style.height='1000px';
        prepend();
    }))""")
    shot("Eviction", eviction, failure="Scroll blocked")
    reverse_history = layout + """<script>list.onscroll=()=>{
        if(list.scrollTop < -100){
            list.onscroll=null;
            list.insertAdjacentHTML('beforeend','<div style="height:2000px"></div>');
        }
    }</script>"""
    older = shot("ReversedHistory", reverse_history)
    assert older.size == img_before_history.size
    assert ImageChops.difference(older, img_before_history).getbbox() is None
    context("content")
    assert js("return document.querySelector('main').scrollTop") == -87

    if not zoom:
        for label, action, error in [
            ("ChatGrowth", "list.children[1].style.height='2500px'", "Layout changed"),
            ("ChatJump", "list.scrollTop=0", "Scroll blocked"),
        ]:
            jump = """<script>list.onscroll=()=>{
                if(list.scrollTop < -100){list.onscroll=null;ACTION}
            }</script>"""
            shot(label, layout + jump.replace("ACTION", action), failure=error)
            context("content")
            assert js("return document.querySelector('main').scrollTop") == -87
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
        app = "<main style='overflow:auto;height:100vh'><div style='height:5000px;background:#ccc'></div></main>"
        for i, layout in enumerate(
            [
                "<header style='height:60px'></header>" + app,
                "<style>body{margin:8px}</style>" + app,
                "<div style='height:calc(100vh + 4px)'>" + app + "</div>",
                app,
                "<div style='display:flex;height:100vh'><nav style='flex:1'></nav><style>main{width:45%}</style>"
                + app
                + "<aside style='flex:1'></aside></div>",
            ]
        ):
            assert rows(shot(f"App{i}", layout + "<script></script>")) == [gray] * 5000
        nested = """<div style="height:200px"></div><div id="box" style="height:200px;overflow:auto">
          <div style="position:sticky;top:0;height:30px;background:red"></div>
          <div style="height:1000px"></div></div><div style="height:1500px"></div>
          <script>document.getElementById("box").scrollTop=300</script>"""
        assert rows(shot("Nested", nested))[200:230] == [red] * 30
        page = "<div style='height:3000px;background:#ccc'></div>"
        docs = """<div style="display:flex;align-items:flex-start">
          <article style="width:55%;height:4000px;background:red"></article>
          <aside style="width:45%;position:sticky;top:0;height:100vh;overflow:auto">
          <div style="height:6000px;background:#ccc"></div></aside></div>"""
        assert rows(shot("Docs", docs)) == [red] * 4000
        terms = """<div style="height:100px;background:green"></div>
          <div style="height:80vh;width:90%;overflow:auto">
          <div style="height:3000px;background:#ccc"></div></div>
          <footer style="height:200px;background:blue"></footer>"""
        terms_rows = rows(shot("Terms", terms))
        assert (
            terms_rows[:100] == [(0, 128, 0)] * 100
            and terms_rows[-200:] == [blue] * 200
        )
        sidebar = """<header style="position:fixed;top:0;left:0;right:0;height:56px;background:green"></header>
          <nav style="position:fixed;top:56px;bottom:0;left:0;width:200px;background:blue"></nav>"""
        side = rows(shot("Sidebar", sidebar + page))
        context("content")
        viewport = js("return innerHeight")
        assert side == [(0, 128, 0)] * 56 + [blue] * (viewport - 56) + [gray] * (
            3000 - viewport
        )
        menu = """<div style="position:fixed;inset:0;opacity:0;pointer-events:none;overflow:auto">
          <div style="height:4000px"></div></div>"""
        for height in (1500, viewport):
            article = f"<div style='height:{height}px;background:#ccc'></div>"
            assert rows(shot(f"Closed{height}", article + menu)) == [gray] * height
        bar = "<footer style='position:sticky;bottom:0;height:40px;background:blue'></footer>"
        body_x = "<style>body{overflow-x:hidden}</style>" + page + bar
        assert rows(shot("OverflowX", body_x)) == [gray] * 3000 + [blue] * 40
        banner = "<aside style='position:fixed;bottom:0;left:0;width:400px;"
        assert (
            rows(shot("Tall", page + banner + "height:60vh;background:blue'></aside>"))
            == [gray] * 3000
        )
        child = "height:50px'><div style='visibility:visible;height:50px;background:blue'></div></aside>"
        assert rows(shot("Visible", page + banner + child)) == [gray] * 3000
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="400" height="3000"><title>Vector</title>
            <rect width="400" height="3000" fill="#ccc"/></svg>"""
        assert rows(shot("Vector", svg)) == [gray] * 3000
        shot("Error", "<div style='width:33000px;height:10px'></div>", failure="Page too wide")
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
    trigger()
    time.sleep(0.05)
    js("gBrowser.selectedTab=gBrowser.addTrustedTab('about:blank')")
    time.sleep(0.8)
    js("gBrowser.removeTab(gBrowser.selectedTab)")
    time.sleep(0.2)
    context("content")
    assert js("return document.querySelector('section').scrollTop") == 87
    assert len(list(profile.glob("Inner *.png"))) == count
    print("Tab switch restored position, no extra file")
    setting(False)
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
