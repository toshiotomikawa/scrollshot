// Runs in the top frame only for the duration of a capture.
async function capturePage(download) {
  document.querySelector(":root > div#scrollshot-notice[role=alert]")?.remove();
  const lazy = [...document.images].filter(img => img.loading === "lazy" && !img.complete);
  const changed = [];
  function override(el, properties) {
    for (const [name, value] of Object.entries(properties)) {
      changed.push([el, name, el.style.getPropertyValue(name), el.style.getPropertyPriority(name)]);
      el.style.setProperty(name, value, "important");
    }
  }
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

    const body = document.body;
    const overflow = Math.max(0, root.scrollHeight - innerHeight);
    let area = 0;
    const elements = document.querySelectorAll("body, body *");
    for (const el of elements) {
      if (el === root || el.scrollHeight - el.clientHeight <= overflow ||
          !el.clientHeight || !el.clientWidth ||
          !["auto", "scroll"].includes(getComputedStyle(el).overflowY)) continue;
      const r = el.getBoundingClientRect();
      const visible = Math.max(0, Math.min(innerWidth, r.right) - Math.max(0, r.left)) *
                      Math.max(0, Math.min(innerHeight, r.bottom) - Math.max(0, r.top));
      const share = visible / (innerWidth * innerHeight);
      const standalone = body?.childElementCount === 1 && el === body.firstElementChild;
      // A full-height app can still scroll the document by a header or margin.
      const app = overflow <= innerHeight * 0.15 &&
                  el.clientHeight >= innerHeight * 0.75 && share >= 0.4;
      if (visible > area && (app || (standalone && share >= 0.25) ||
          (overflow <= 1 && share >= 0.5)) && el.checkVisibility({checkVisibilityCSS: true, checkOpacity: true})) {
        area = visible;
        pane = el;
      }
    }
    original = pane.scrollTop;
    const inner = pane !== root;
    const sticky = [], fixed = [], lower = [];
    for (const el of elements) {
      if (el.contains(pane)) continue;
      const position = getComputedStyle(el).position;
      if (position === "sticky" && pane.contains(el)) {
        // A nested scroll box keeps its own visible header.
        let parent = el.parentElement;
        while (parent !== pane && (parent === body || parent.scrollHeight <= parent.clientHeight ||
               ["visible", "clip"].includes(getComputedStyle(parent).overflowY))) {
          parent = parent.parentElement;
        }
        if (parent === pane) sticky.push(el);
      }
      if (position === "fixed") {
        const {top, bottom} = el.getBoundingClientRect();
        (top > innerHeight * 0.25 && top > innerHeight - bottom ? lower : fixed).push(el);
      }
    }
    // Keep sticky content in flow, including headings below the first frame.
    for (const el of sticky) {
      override(el, {"transition-property": "none", position: "relative",
                    top: "auto", bottom: "auto", left: "auto", right: "auto"});
    }
    const hide = el => override(el, {"transition-property": "none", visibility: "hidden", opacity: "0"});
    lower.forEach(hide);
    const scale = devicePixelRatio;
    const width = inner ? pane.clientWidth : root.scrollWidth;
    const height = pane.scrollHeight;
    const pixels = n => Math.floor(n * scale + 1e-6);
    // Align frame origins to physical pixels at fractional zoom.
    let unit = 1;
    while (unit < 100 && !Number.isInteger(unit * scale)) unit++;
    if (!Number.isInteger(unit * scale) || unit >= pane.clientHeight / 2) unit = 1;
    const stride = Math.floor(pane.clientHeight / unit) * unit;
    // Bound both the longest edge and the decoded area of one output.
    const limit = Math.floor(Math.min(32000, 32000000 / pixels(width)) / scale / unit) * unit;
    if (!limit || !pixels(width) || pixels(width) > 32000) throw Error("Page too wide");
    // Discord remounts the list when it jumps between history and the newest messages.
    const list = () => pane.querySelector('ol[data-list-id="chat-messages"]');
    if (inner && location.hostname === "discord.com" && list()) {
      // Discord replaces batches of rows and pads unloaded history with skeletons.
      const rows = () => list()?.querySelectorAll(':scope > li[id^="chat-messages-"]') ?? [];
      const top = () => pane.getBoundingClientRect().top + pane.clientTop;
      const offset = el => el.getBoundingClientRect().top - top() + pane.scrollTop;
      const bottom = el => el.getBoundingClientRect().bottom - top() + pane.scrollTop;
      const first = rows()[0];
      if (!first) throw Error("No messages in view");
      // Unloaded history above the first row is a placeholder, never part of the image.
      const start = Math.max(original, offset(first));
      const initial = Array.from(rows()).find(el => bottom(el) > start);
      if (!initial) throw Error("No messages in view");
      const readerY = offset(initial) - original;
      let anchor = initial.id, delta = start - offset(initial), total = 0, retries = 0;
      // Banners, a typing gradient and the composer float over the list. Hit testing
      // finds raised banners; later elements, gradients included, paint above it, while
      // earlier ones, like the app background, sit behind.
      const covered = new Set();
      function uncover() {
        const r = pane.getBoundingClientRect();
        for (let y = r.top + 2; y < r.bottom; y += 8) {
          for (const x of [r.left + 8, r.left + r.width / 2, r.right - 24]) {
            let el = document.elementFromPoint(x, y);
            if (!el || pane.contains(el)) continue;
            while (el.parentElement && !el.parentElement.contains(pane)) el = el.parentElement;
            if (!el.contains(pane) && !covered.has(el)) {
              covered.add(el);
              hide(el);
            }
          }
        }
        for (const el of document.querySelectorAll("body *")) {
          if (covered.has(el) || covered.has(el.parentElement)) {
            covered.add(el);
            continue;
          }
          if (!(pane.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) || pane.contains(el)) continue;
          const b = el.getBoundingClientRect();
          if (b.width && b.height && b.bottom > r.top + 1 && b.top < r.bottom - 1 &&
              b.right > r.left + 1 && b.left < r.right - 1) {
            covered.add(el);
            hide(el);
          }
        }
      }
      async function loadMore(up) {
        const edge = () => up ? rows()[0] : rows()[rows().length - 1];
        const id = edge()?.id;
        // Discord loads on scroll events, and none fire at an edge the pane already touches.
        const away = up ? 2 : pane.scrollHeight - pane.clientHeight - 2;
        if (up ? pane.scrollTop < away : pane.scrollTop > away) {
          pane.scrollTo({top: away, behavior: "instant"});
          await paint();
        }
        pane.scrollTo({top: up ? 0 : pane.scrollHeight, behavior: "instant"});
        for (let i = 0; i < 50; i++) {
          await new Promise(resolve => setTimeout(resolve, 100));
          if (document.hidden) throw Error("Tab switched");
          if (!pane.isConnected) throw Error("Layout changed");
          if (edge() && edge().id !== id) {
            await paint();
            return true;
          }
        }
        return false;
      }
      try {
        while (total < limit) {
          const row = document.getElementById(anchor);
          if (!row || !pane.contains(row)) throw Error("Layout changed");
          const y = Math.round(offset(row) + delta);
          const messages = rows();
          const last = messages[messages.length - 1];
          const end = Math.ceil(bottom(last));
          if (end - y < stride && pane.scrollHeight - end > pane.clientHeight) {
            if (!await loadMore(false)) throw Error("History unavailable");
            continue;
          }
          const size = Math.min(stride, end - y, limit - total);
          if (size <= 0) break;
          pane.scrollTo({top: y, behavior: "instant"});
          await paint();
          if (!row.isConnected || !last.isConnected || Math.abs(offset(row) + delta - y) > 1) {
            if (++retries > 20) throw Error("Layout changed");
            continue;
          }
          retries = 0;
          uncover();
          const trim = y - pane.scrollTop;
          if (trim < -0.5 || trim + size > pane.clientHeight + 1 || devicePixelRatio !== scale) {
            throw Error("Scroll blocked");
          }
          const rect = {x: Math.round(pane.getBoundingClientRect().left + scrollX + pane.clientLeft),
                        y: Math.round(top() + scrollY + trim), width, height: size};
          const next = Array.from(messages).find(el => bottom(el) > y + size) || last;
          anchor = next.id;
          delta = y + size - offset(next);
          if (!await browser.runtime.sendMessage({rect, scale, tile: true, dest: pixels(total)})) throw Error("Capture interrupted");
          total += size;
          if (y + size >= end && pane.scrollHeight - end <= pane.clientHeight) break;
        }
        if (!total || !await browser.runtime.sendMessage({finish: pixels(total)})) throw Error("Capture interrupted");
        return true;
      } finally {
        // Discord unloads older rows on its own while scrolling down.
        try {
          for (let i = 0; i < 40 && !document.hidden && !document.getElementById(initial.id); i++) {
            if (!await loadMore(true)) break;
          }
        } catch {}
        const reader = document.getElementById(initial.id);
        if (reader) original = offset(reader) - readerY;
      }
    }
    if (height > limit && !download) {
      throw Error("Page too tall to copy. Enable downloads in Scrollshot settings for numbered PNGs.");
    }
    let origin = 0;
    let measuredHeight = height;
    let oldest;
    function accountForHistory(before) {
      const growth = pane.scrollHeight - measuredHeight;
      const shift = pane.scrollTop - before;
      if (!growth) {
        if (shift) throw Error("Scroll blocked");
        return;
      }
      // Older siblings above a reversed list leave bottom-relative coordinates intact.
      if (growth > 0 && !shift && oldest?.parentElement === pane && oldest.nextElementSibling) {
        oldest = pane.lastElementChild;
        measuredHeight += growth;
        return;
      }
      // scrollHeight rounds to CSS pixels, while scrollTop preserves fractions.
      if (growth < 0 || Math.abs(shift - growth) >= 1) {
        throw Error("Layout changed");
      }
      measuredHeight += growth;
      origin += shift;
      original += shift;
    }
    if (inner) {
      // Reversed chats have zero at the bottom and negative offsets above it.
      pane.scrollTo({top: -height, behavior: "instant"});
      origin = Math.min(0, pane.scrollTop);
      if (origin < 0) oldest = pane.lastElementChild;
    } else if (original) {
      // Firefox paints sticky headers at the current scroll position.
      pane.scrollTo({top: 0, behavior: "instant"});
      await paint();
    }
    for (let start = 0; start < height; start += limit) {
      const end = Math.min(start + limit, height);
      let y = start;
      while (y < end) {
        let rect = {x: 0, y, width, height: end - y};
        let next = end;
        let frameTop;
        if (inner) {
          if (y) fixed.splice(0).forEach(hide);
          pane.scrollTo({top: origin + y, behavior: "instant"});
          const before = pane.scrollTop;
          await paint();
          accountForHistory(before);
          frameTop = pane.scrollTop;
          // Firefox clamps the last scroll. Crop the overlap before rasterizing.
          const trim = origin + y - frameTop;
          if (Math.round(trim * scale) < 0 || trim >= pane.clientHeight) throw Error("Scroll blocked");
          next = Math.min(y + stride, end);
          if (next - y + trim >= pane.clientHeight + 1) throw Error("Scroll snapped");
          const r = pane.getBoundingClientRect();
          rect = {x: Math.round(r.left + scrollX + pane.clientLeft),
                  y: Math.round(r.top + scrollY + pane.clientTop + trim),
                  width, height: next - y};
        }
        if (pixels(next) <= pixels(y) ||
            scale !== devicePixelRatio || (!inner && pane.scrollHeight !== height)) throw Error("Layout changed");
        const ok = await browser.runtime.sendMessage({
          rect, scale, inner, part: height > limit ? Math.floor(start / limit) + 1 : 0,
          dest: pixels(y) - pixels(start),
          outputHeight: pixels(end) - pixels(start), last: next === end
        });
        if (inner) accountForHistory(frameTop);
        if (!ok) throw Error("Capture interrupted");
        y = next;
      }
    }
    if (height > limit) throw Error("Page too tall to copy. Saved numbered PNGs instead.");
    return true;
  } catch (error) {
    if (!document.hidden) {
      const notice = document.createElement("div");
      notice.id = "scrollshot-notice";
      notice.setAttribute("role", "alert");
      notice.textContent = "Scrollshot: " + error.message;
      notice.style.cssText = "position:fixed;inset:12px auto auto 12px;z-index:2147483647;padding:12px;background:#1a1a1a;color:white;font:16px/1.5 system-ui";
      document.documentElement.append(notice);
      setTimeout(() => notice.remove(), 6000);
    }
    throw error;
  } finally {
    for (const [el, name, value, priority] of changed.reverse()) el.style.setProperty(name, value, priority);
    if (pane.scrollTop !== original) pane.scrollTo({top: original, behavior: "instant"});
    for (const img of lazy) img.loading = "lazy";
  }
}

async function save(blob, filename, incognito) {
  const url = URL.createObjectURL(blob);
  let id;
  const done = Promise.withResolvers();
  function changed(item) {
    if (item.id !== id || !item.state) return;
    const state = item.state.current ?? item.state;
    if (state === "complete") done.resolve();
    if (state === "interrupted") done.reject(Error("Download interrupted"));
  }
  browser.downloads.onChanged.addListener(changed);
  try {
    id = await browser.downloads.download({
      url, filename, incognito, saveAs: false, conflictAction: "uniquify"
    });
    // Tiny PNGs can finish before Firefox returns the download ID.
    browser.downloads.search({id}).then(([item]) => changed(item)).catch(done.reject);
    await done.promise;
  } finally {
    browser.downloads.onChanged.removeListener(changed);
    URL.revokeObjectURL(url);
  }
}

let busy = false;
async function capture(tab) {
  if (busy || !tab) return;
  busy = true;
  const tabId = tab.id;
  const title = Array.from((tab.title || "Page")
    .replace(/\p{C}/gu, "").replace(/\s+/g, " ").replace(/[<>:"/\\|?*]/g, "_").replace(/^[. ]+/, "")).slice(0, 50).join("");
  const name = (title || "Page") + " " + new Date().toISOString().replace(/[:.]/g, "-");
  let canvas, download;
  let cancelled = false;
  function switched(info) {
    if (info.windowId === tab.windowId && info.tabId !== tabId) cancelled = true;
  }
  const history = [];
  async function frame({rect, scale, inner, part, dest, outputHeight, last, tile, finish}) {
    if (cancelled || !(await browser.tabs.get(tabId)).active) return false;
    let blob;
    if (finish) {
      for (const tile of history) {
        const bitmap = await createImageBitmap(tile.blob);
        try {
          canvas ??= new OffscreenCanvas(bitmap.width, finish);
          canvas.getContext("2d").drawImage(bitmap, 0, tile.dest);
        } finally {
          bitmap.close();
        }
      }
      blob = await canvas.convertToBlob();
    } else {
      const data = await browser.tabs.captureVisibleTab(tab.windowId, {format: "png", rect, scale});
      if (cancelled || !(await browser.tabs.get(tabId)).active) return false;
      blob = await (await fetch(data)).blob();
      if (tile) {
        history.push({blob, dest});
        return true;
      }
    }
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
    if (cancelled) return false;
    let copyFailed = false;
    if (!part) {
      try {
        await browser.clipboard.setImageData(await blob.arrayBuffer(), "png");
      } catch {
        copyFailed = true;
      }
    }
    if (cancelled) return false;
    if (download) {
      const suffix = part ? "-" + String(part).padStart(3, "0") : "";
      try {
        await save(blob, name + suffix + ".png", tab.incognito);
      } catch {
        throw Error(part || copyFailed ? "Capture could not be saved." : "Copied, but download failed.");
      }
    }
    if (copyFailed) throw Error(download ? "Saved PNG, but clipboard copy failed." : "Clipboard copy failed.");
    return true;
  }
  function receive(message, sender) {
    if (sender.tab?.id === tabId && sender.frameId === 0) return frame(message);
  }
  try {
    await browser.action.setTitle({tabId, title: null});
    await browser.action.setBadgeText({tabId, text: "…"});
    browser.tabs.onActivated.addListener(switched);
    browser.runtime.onMessage.addListener(receive);
    download = (await browser.storage.local.get("download")).download === true;
    const [result] = await browser.scripting.executeScript({
      target: {tabId}, func: capturePage, args: [download]
    });
    if (!result?.result) throw Error(result?.error?.message || "Capture failed");
    await browser.action.setBadgeText({tabId, text: ""});
  } catch (error) {
    await browser.action.setTitle({tabId, title: "Scrollshot: " + error.message}).catch(() => {});
    await browser.action.setBadgeText({tabId, text: "!"}).catch(() => {});
  } finally {
    browser.runtime.onMessage.removeListener(receive);
    browser.tabs.onActivated.removeListener(switched);
    busy = false;
  }
}

browser.commands.onCommand.addListener((_, tab) => capture(tab));
browser.action.onClicked.addListener(capture);
