const LOCAL_API_URL = "http://127.0.0.1:8000/api/v1/browser/tabs";
const ALARM_NAME = "flowback-tab-sync";

function detectBrowserName() {
  return navigator.userAgent.includes("Edg/") ? "edge" : "chrome";
}

function isSafeHttpUrl(url) {
  if (!url) return false;
  return url.startsWith("https://") || url.startsWith("http://");
}

async function syncOpenTabs() {
  const { flowbackToken, flowbackPaused } = await chrome.storage.local.get([
    "flowbackToken",
    "flowbackPaused",
  ]);

  if (flowbackPaused) {
    await chrome.storage.local.set({ lastStatus: "Paused by user" });
    return;
  }
  if (!flowbackToken) {
    await chrome.storage.local.set({ lastStatus: "Waiting for local API token" });
    return;
  }

  const allTabs = await chrome.tabs.query({});
  const safeTabs = allTabs
    .filter((t) => !t.incognito && isSafeHttpUrl(t.url))
    .map((t) => ({
      title: t.title || t.url,
      url: t.url,
      incognito: false,
      active: Boolean(t.active),
    }));

  try {
    const res = await fetch(LOCAL_API_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-FlowBack-Token": flowbackToken,
      },
      body: JSON.stringify({
        browser: detectBrowserName(),
        tabs: safeTabs,
      }),
    });
    if (!res.ok) {
      await chrome.storage.local.set({ lastStatus: `API error (${res.status})` });
      return;
    }
    const data = await res.json();
    await chrome.storage.local.set({
      lastStatus: `Synced ${data.stored_count} tabs at ${new Date().toLocaleTimeString()}`,
    });
  } catch (err) {
    await chrome.storage.local.set({ lastStatus: "Local FlowBack API unreachable" });
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(ALARM_NAME, { periodInMinutes: 1 });
  syncOpenTabs();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    syncOpenTabs();
  }
});

chrome.tabs.onActivated.addListener(() => syncOpenTabs());
chrome.tabs.onRemoved.addListener(() => syncOpenTabs());
chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  if (changeInfo.status === "complete") {
    syncOpenTabs();
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "SYNC_NOW") {
    syncOpenTabs().then(() => sendResponse({ ok: true }));
    return true;
  }
});
