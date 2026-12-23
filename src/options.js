const checkbox = document.querySelector("input");
const error = document.querySelector('[role="alert"]');

async function sync(save) {
  checkbox.disabled = true;
  error.textContent = "";
  try {
    if (save) await browser.storage.local.set({download: checkbox.checked});
    else checkbox.checked = (await browser.storage.local.get("download")).download === true;
    checkbox.disabled = false;
  } catch {
    if (save) {
      checkbox.checked = !checkbox.checked;
      checkbox.disabled = false;
    }
    error.textContent = "Could not " + (save ? "save" : "load") + " this setting.";
  }
}

checkbox.addEventListener("change", () => sync(true));
sync(false);
