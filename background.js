// Runs in the top frame only for the duration of a capture.
async function capturePage() {
  const lazy = [...document.images].filter(img => img.loading === "lazy" && !img.complete);
  const hidden = [];
  const root = document.scrollingElement;
  let pane = root;
  let original = root.scrollTop;
  async function paint() {
    await Promise.race([
      new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))),
      new Promise(resolve => setTimeout(resolve, 500))
    ]);
    if (document.hidden) throw Error("Tab switched");
  }
  try {
    if (lazy.length) {
      for (const img of lazy) img.loading = "eager";
      await Promise.race([
        Promise.allSettled(lazy.map(img => img.decode())),
        new Promise(resolve => setTimeout(resolve, 2000))
      ]);
    }

    if (root.scrollHeight < innerHeight * 2) {
      let area = Math.max(0, root.scrollHeight - innerHeight) * innerWidth;
      for (const el of document.body.querySelectorAll("*")) {
        if (el.scrollHeight <= el.clientHeight || !el.clientHeight || !el.clientWidth ||
            !["auto", "scroll"].includes(getComputedStyle(el).overflowY)) continue;
        const r = el.getBoundingClientRect();
        const visible = Math.max(0, Math.min(innerWidth, r.right) - Math.max(0, r.left)) *
                        Math.max(0, Math.min(innerHeight, r.bottom) - Math.max(0, r.top));
        if (visible > area && el.checkVisibility({checkVisibilityCSS: true})) {
          area = visible;
          pane = el;
        }
      }
    }
    original = pane.scrollTop;
    const inner = pane !== root;
    const scale = devicePixelRatio;
    const width = inner ? pane.clientWidth : root.scrollWidth;
    const height = pane.scrollHeight;
    const pixels = n => Math.floor(n * scale);
    // Align frame origins to physical pixels at fractional zoom.
    let unit = 1;
    while (unit < 100 && !Number.isInteger(unit * scale)) unit++;
    if (!Number.isInteger(unit * scale) || unit >= pane.clientHeight / 2) unit = 1;
    const stride = Math.floor(pane.clientHeight / unit) * unit;
    // Bound both the longest edge and the decoded area of one output.
    const limit = Math.floor(Math.min(32000, 32000000 / pixels(width)) / scale / unit) * unit;
    if (!limit || !pixels(width) || pixels(width) > 32000) throw Error("Page too wide");
    // Firefox paints sticky headers at the current scroll position.
    if (!inner && original) {
      pane.scrollTo({top: 0, behavior: "instant"});
      await paint();
    }
    let overlaysHidden = false;
    for (let start = 0; start < height; start += limit) {
      const end = Math.min(start + limit, height);
      let y = start;
      while (y < end) {
        let rect = {x: 0, y, width, height: end - y};
        let next = end;
        if (inner) {
          if (y && !overlaysHidden) {
            overlaysHidden = true;
            for (const el of document.querySelectorAll("*")) {
              if (el.contains(pane)) continue;
              const position = getComputedStyle(el).position;
              if (position === "fixed" || (position === "sticky" && pane.contains(el))) {
                hidden.push([el, el.style.getPropertyValue("visibility"), el.style.getPropertyPriority("visibility")]);
                el.style.setProperty("visibility", "hidden", "important");
              }
            }
          }
          pane.scrollTo({top: y, behavior: "instant"});
          await paint();
          // Firefox clamps the last scroll. Crop the overlap before rasterizing.
          const trim = y - pane.scrollTop;
          if (trim < 0 || trim >= pane.clientHeight) throw Error("Scroll blocked");
          next = Math.min(y + stride, end);
          if (next - y + trim > pane.clientHeight) throw Error("Scroll snapped");
          const r = pane.getBoundingClientRect();
          rect = {x: Math.round(r.left + scrollX + pane.clientLeft),
                  y: Math.round(r.top + scrollY + pane.clientTop + trim),
                  width, height: next - y};
        }
        if (pixels(next) <= pixels(y) ||
            scale !== devicePixelRatio || pane.scrollHeight !== height) throw Error("Layout changed");
        const ok = await browser.runtime.sendMessage({
          rect, scale, inner, part: height > limit ? Math.floor(start / limit) + 1 : 0,
          dest: pixels(y) - pixels(start),
          outputHeight: pixels(end) - pixels(start), last: next === end
        });
        if (!ok) throw Error("Capture interrupted");
        y = next;
      }
    }
    return true;
  } finally {
    for (const [el, value, priority] of hidden) el.style.setProperty("visibility", value, priority);
    if (pane.scrollTop !== original) pane.scrollTo({top: original, behavior: "instant"});
    for (const img of lazy) img.loading = "lazy";
  }
}

async function save(blob, filename) {
  const url = URL.createObjectURL(blob);
  let cleanup;
  try {
    const id = await browser.downloads.download({url, filename, saveAs: false});
    await new Promise((resolve, reject) => {
      function changed(item) {
        if (item.id !== id || !item.state) return;
        const state = item.state.current ?? item.state;
        if (state === "complete") resolve();
        if (state === "interrupted") reject(Error("Download interrupted"));
      }
      browser.downloads.onChanged.addListener(changed);
      browser.downloads.search({id}).then(([item]) => changed(item)).catch(reject);
      cleanup = () => browser.downloads.onChanged.removeListener(changed);
    });
  } finally {
    cleanup?.();
    URL.revokeObjectURL(url);
  }
}

let busy = false;
async function capture(tab) {
  if (busy || !tab) return;
  busy = true;
  const tabId = tab.id;
  const title = Array.from((tab.title || "Page").replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").replace(/^[. ]+/, "")).slice(0, 50).join("");
  const name = (title || "Page") + " " + new Date().toISOString().replace(/[:.]/g, "-");
  let canvas;
  let cancelled = false;
  function switched(info) {
    if (info.windowId === tab.windowId && info.tabId !== tabId) cancelled = true;
  }
  async function frame({rect, scale, inner, part, dest, outputHeight, last}) {
    if (cancelled || !(await browser.tabs.get(tabId)).active) return false;
    const data = await browser.tabs.captureVisibleTab(tab.windowId, {format: "png", rect, scale});
    if (cancelled || !(await browser.tabs.get(tabId)).active) return false;
    let blob = await (await fetch(data)).blob();
    if (inner) {
      const bitmap = await createImageBitmap(blob);
      try {
        canvas ??= new OffscreenCanvas(bitmap.width, outputHeight);
        canvas.getContext("2d").drawImage(bitmap, 0, dest);
      } finally {
        bitmap.close();
      }
      if (!last) return true;
      blob = await canvas.convertToBlob();
      canvas.height = 0;
      canvas = null;
    }
    await save(blob, name + (part ? "-" + String(part).padStart(3, "0") : "") + ".png");
    return true;
  }
  function receive(message, sender) {
    if (sender.tab?.id === tabId && sender.frameId === 0) return frame(message);
  }
  try {
    await browser.action.setBadgeText({tabId, text: "…"});
    browser.tabs.onActivated.addListener(switched);
    browser.runtime.onMessage.addListener(receive);
    const [result] = await browser.scripting.executeScript({target: {tabId}, func: capturePage});
    if (!result?.result) throw Error("Capture failed");
    await browser.action.setBadgeText({tabId, text: ""});
  } catch {
    await browser.action.setBadgeText({tabId, text: "!"}).catch(() => {});
  } finally {
    browser.runtime.onMessage.removeListener(receive);
    browser.tabs.onActivated.removeListener(switched);
    busy = false;
  }
}

browser.commands.onCommand.addListener((_, tab) => capture(tab));
browser.action.onClicked.addListener(capture);
