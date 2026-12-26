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
    // At high zoom a chat can occupy less than half the window.
    if (location.hostname === "discord.com") {
      let chat = document.querySelector('ol[data-list-id="chat-messages"]');
      while (chat && chat !== root) {
        if (chat.scrollHeight > chat.clientHeight && chat.clientHeight &&
            ["auto", "scroll"].includes(getComputedStyle(chat).overflowY) &&
            chat.checkVisibility({checkVisibilityCSS: true, checkOpacity: true})) {
          pane = chat;
          break;
        }
        chat = chat.parentElement;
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
        // The unread banner can sit before the list and ignore pointer events.
        for (const bar of document.querySelectorAll('[class*="newMessagesBar"]')) {
          if (!covered.has(bar)) {
            covered.add(bar);
            hide(bar);
          }
        }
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
      // Discord loads only on scroll events near an edge, and ignores some while it is
      // busy or has just remounted the list, so nudge again until a batch arrives.
      async function loadMore(up) {
        const edge = () => up ? rows()[0] : rows()[rows().length - 1];
        const id = edge()?.id;
        for (let i = 0; i < 150; i++) {
          if (i % 2 === 0) {
            // Cross the loading threshold in steps. Discord clamps jumps into its placeholder.
            const max = pane.scrollHeight - pane.clientHeight;
            const step = pane.clientHeight * 0.8;
            const distance = i % 16 === 0 ? Math.min(Math.max(1600, step * 4), max / 2) :
              Math.max(0, (up ? pane.scrollTop : max - pane.scrollTop) - step);
            pane.scrollTo({top: up ? distance : max - distance, behavior: "instant"});
          }
          await new Promise(resolve => setTimeout(resolve, 100));
          if (document.hidden) throw Error("Tab switched");
          if (!pane.isConnected) throw Error("Layout changed");
          // The placeholder can disappear without a new message arriving.
          if (edge() && (edge().id !== id || (!up && !unloaded(bottom(edge()))))) {
            await paint();
            return true;
          }
        }
        return false;
      }
      // Discord sometimes stops loading by scroll, while its own Jump To Present still fetches
      // the newest messages. Load back up from there until the capture's next message returns.
      async function rejoin() {
        const jump = Array.from(document.querySelectorAll('[class*="jumpToPresentBar"] button')).pop();
        if (!jump || document.hidden) return false;
        const id = rows()[rows().length - 1]?.id;
        jump.click();
        const deadline = Date.now() + 60000;
        for (let i = 0; i < 100 && rows()[rows().length - 1]?.id === id; i++) {
          await new Promise(resolve => setTimeout(resolve, 100));
          if (document.hidden) throw Error("Tab switched");
        }
        while (!document.getElementById(anchor) && Date.now() < deadline) {
          if (!await loadMore(true)) return false;
        }
        return !!document.getElementById(anchor);
      }
      // Pictures load and fade in only once they scroll into view.
      async function settle(y, size) {
        for (let i = 0; i < 50; i++) {
          const media = list()?.querySelectorAll('.imageWrapper, img:not([class*="imagePlaceholder"])');
          const pending = Array.from(media ?? []).some(el => {
            if (bottom(el) <= y || offset(el) >= y + size || !el.clientWidth) return false;
            // Discord's blur preview is itself a complete, successfully decoded image.
            if (el.querySelector('[class*="imagePlaceholderVisible"]')) return true;
            const img = el.matches("img") ? el : el.querySelector('img:not([class*="imagePlaceholder"])');
            if (!img) return !el.querySelector("video, canvas");
            return !img.complete || !img.naturalWidth || !img.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) ||
              el.getAnimations({subtree: true}).some(a => a.playState === "running" && a.effect?.getTiming().iterations !== Infinity);
          });
          if (!pending) return true;
          await new Promise(resolve => setTimeout(resolve, 100));
          if (document.hidden) throw Error("Tab switched");
        }
      }
      // A placeholder about a screen tall stands in for unloaded newer messages.
      const unloaded = end => pane.scrollHeight - end > 200;
      let part = 0, stamp = "the starting position", stalledAt, missingImages = false, restored = false;
      async function flush(last) {
        if (!total) return;
        if (!await browser.runtime.sendMessage({finish: pixels(total), part: last && !part ? 0 : ++part})) {
          throw Error("Capture interrupted");
        }
        total = 0;
      }
      override(pane, {"scrollbar-color": "transparent transparent"});
      let failure;
      try {
        try {
          while (true) {
            const row = document.getElementById(anchor);
            if (!row || !pane.contains(row)) throw Error("Layout changed");
            const y = Math.round(offset(row) + delta);
            const messages = rows();
            const last = messages[messages.length - 1];
            const end = Math.ceil(bottom(last));
            if (end - y < stride && unloaded(end)) {
              if (!await loadMore(false)) {
                if (stalledAt === anchor || !await rejoin()) throw Error("Discord stopped loading newer messages");
                stalledAt = anchor;
              }
              continue;
            }
            if (total === limit) {
              if (!download) {
                await flush(true);
                throw Error("Page too tall to copy. Copied up to " + stamp +
                  ". Enable downloads in Scrollshot settings for numbered PNGs.");
              }
              await flush(false);
            }
            const size = Math.min(stride, end - y, limit - total);
            if (size <= 0) break;
            pane.scrollTo({top: y, behavior: "instant"});
            await paint();
            if (!await settle(y, size)) missingImages = true;
            uncover();
            await paint();
            const trim = y - pane.scrollTop;
            // Discord adds and drops rows on its own; start again from the anchor when it does.
            if (!row.isConnected || !last.isConnected || Math.abs(offset(row) + delta - y) > 1 ||
                trim < -0.5 || trim + size > pane.clientHeight + 1) {
              if (++retries > 20) throw Error("Scroll blocked");
              await new Promise(resolve => setTimeout(resolve, 100));
              continue;
            }
            if (devicePixelRatio !== scale) throw Error("Layout changed");
            retries = 0;
            const rect = {x: Math.round(pane.getBoundingClientRect().left + scrollX + pane.clientLeft),
                          y: Math.round(top() + scrollY + trim), width, height: size};
            const next = Array.from(messages).find(el => bottom(el) > y + size) || last;
            anchor = next.id;
            delta = y + size - offset(next);
            if (!await browser.runtime.sendMessage({rect, scale, tile: true, dest: pixels(total)})) throw Error("Capture interrupted");
            total += size;
            const done = Array.from(messages).filter(el => bottom(el) <= y + size + 1).pop();
            const time = done?.querySelector("time")?.getAttribute("datetime");
            if (time) stamp = "the message from " + new Date(time).toLocaleString([], {dateStyle: "short", timeStyle: "short"});
            if (y + size >= end && !unloaded(end)) break;
          }
        } catch (error) {
          if (!total && !part) throw error;
          failure = error;
        }
        await flush(true);
        if (failure) throw Error(failure.message + ", so Scrollshot " +
          (download ? "saved" : "copied") + " up to " + stamp + ".");
      } catch (error) {
        failure = error;
      } finally {
        // Discord unloads older rows on its own while scrolling down.
        try {
          const deadline = Date.now() + 60000;
          while (!document.hidden && !document.getElementById(initial.id) && Date.now() < deadline) {
            if (!await loadMore(true)) break;
          }
        } catch {}
        const reader = document.getElementById(initial.id);
        if (reader) {
          original = offset(reader) - readerY;
          restored = true;
        }
      }
      if (!restored) throw Error((failure?.message.replace(/([^.!?])$/, "$1.") ?? (part ? "Saved numbered PNGs." : "Captured the chat.")) +
        " Discord could not reload your reading position.");
      if (failure) throw failure;
      if (missingImages) throw Error((part ? "Saved numbered PNGs." : "Captured the chat.") +
        " Some pictures did not finish loading.");
      if (part > 1) throw Error("Page too tall to copy. Saved numbered PNGs instead.");
      return true;
    }
    if (!inner && height > limit && !download) {
      const fit = Math.min(31999 / height, Math.sqrt(31900000 / (width * height)));
      if (Math.floor(width * fit) < 1) throw Error("Page too tall to copy");
      const rect = {x: 0, y: 0, width, height};
      if (!await browser.runtime.sendMessage({rect, scale: fit})) throw Error("Capture interrupted");
      if (fit < 0.5) throw Error("Copied at less than half size. Enable downloads in Scrollshot settings for full resolution.");
      return true;
    }
    if (height > limit && !download) {
      throw Error("Page too tall to copy. Enable downloads in Scrollshot settings for numbered PNGs.");
    }
    let origin = 0;
    let measuredHeight = height;
    let oldest, probe, probeAt = 0;
    const at = el => el.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop;
    // Remember the content at a seam, so growth elsewhere can be told from a shift.
    function mark(edge) {
      const r = pane.getBoundingClientRect();
      const y = edge ? r.top + pane.clientTop + pane.clientHeight - 2 : r.top + pane.clientTop + 2;
      probe = null;
      for (const x of [0.5, 0.25, 0.75].map(f => r.left + r.width * f)) {
        probe = document.elementsFromPoint(x, y).find(el => el !== pane && pane.contains(el) &&
          (!el.childElementCount || el.getBoundingClientRect().height <= pane.clientHeight));
        if (probe) break;
      }
      if (probe) probeAt = at(probe);
    }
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
      // A reply streaming in or a picture loading below the seam leaves captured content in place.
      if (Math.abs(shift) < 1 && probe?.isConnected && Math.abs(at(probe) - probeAt) < 1) {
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
      mark(false);
    } else if (original) {
      // Firefox paints sticky headers at the current scroll position.
      pane.scrollTo({top: 0, behavior: "instant"});
      await paint();
    }
    let y = 0, from = 0;
    try {
      for (let start = 0; start < height; start += limit) {
        const end = Math.min(start + limit, height);
        from = y = start;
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
              scale !== devicePixelRatio || (!inner && pane.scrollHeight < end)) throw Error("Layout changed");
          const ok = await browser.runtime.sendMessage({
            rect, scale, inner, part: height > limit ? Math.floor(start / limit) + 1 : 0,
            dest: pixels(y) - pixels(start),
            outputHeight: pixels(end) - pixels(start), last: next === end
          });
          if (!ok) throw Error("Capture interrupted");
          if (inner && next < end) accountForHistory(frameTop);
          y = next;
          if (inner) mark(true);
        }
      }
    } catch (error) {
      // Keep the slices already taken.
      if (!inner || y <= from || !await browser.runtime.sendMessage({
        truncate: pixels(y) - pixels(from), part: height > limit ? Math.floor(from / limit) + 1 : 0
      }).catch(() => false)) throw error;
      throw Error(error.message + (download ? ". Saved" : ". Copied") + " what was captured before it.");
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
  async function frame({rect, scale, inner, part, dest, outputHeight, last, tile, finish, truncate}) {
    if (cancelled || !(await browser.tabs.get(tabId)).active) return false;
    let blob;
    if (truncate) {
      if (!canvas) return false;
      const cut = new OffscreenCanvas(canvas.width, truncate);
      cut.getContext("2d").drawImage(canvas, 0, 0);
      canvas = null;
      blob = await cut.convertToBlob();
    } else if (finish) {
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
      history.length = 0;
      canvas = null;
    } else {
      // Firefox multiplies the requested raster scale by the tab zoom.
      const zoom = await browser.tabs.getZoom(tabId);
      if (cancelled) return false;
      const data = await browser.tabs.captureVisibleTab(tab.windowId, {format: "png", rect, scale: scale / zoom});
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
