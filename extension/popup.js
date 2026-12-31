const tokenInput = document.getElementById("tokenInput");
const pauseToggle = document.getElementById("pauseToggle");
const saveBtn = document.getElementById("saveBtn");
const syncBtn = document.getElementById("syncBtn");
const statusText = document.getElementById("statusText");

async function loadState() {
  const { flowbackToken, flowbackPaused, lastStatus } = await chrome.storage.local.get([
    "flowbackToken",
    "flowbackPaused",
    "lastStatus",
  ]);
  if (flowbackToken) tokenInput.value = flowbackToken;
  pauseToggle.checked = Boolean(flowbackPaused);
  if (lastStatus) statusText.textContent = lastStatus;
}

saveBtn.addEventListener("click", async () => {
  await chrome.storage.local.set({ flowbackToken: tokenInput.value.trim() });
  statusText.textContent = "Token saved locally.";
});

pauseToggle.addEventListener("change", async () => {
  await chrome.storage.local.set({ flowbackPaused: pauseToggle.checked });
  statusText.textContent = pauseToggle.checked ? "Paused." : "Resumed.";
});

syncBtn.addEventListener("click", async () => {
  const tok = tokenInput.value.trim();
  if (tok) {
    await chrome.storage.local.set({ flowbackToken: tok });
  }
  chrome.runtime.sendMessage({ type: "SYNC_NOW" }, async () => {
    if (chrome.runtime.lastError) {
      statusText.textContent = "Extension worker waking up—click Sync again.";
      return;
    }
    const { lastStatus } = await chrome.storage.local.get(["lastStatus"]);
    statusText.textContent = lastStatus || "Sync triggered.";
  });
});

loadState();
