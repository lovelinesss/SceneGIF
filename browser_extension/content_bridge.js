// SceneGIF Isolated Content Bridge (auto-initializes card buttons & clears old push list on page refresh)
(function () {
  if (window.__SCENEGIF_ISOLATED_BRIDGE__) return;
  window.__SCENEGIF_ISOLATED_BRIDGE__ = true;

  function isRuntimeAlive() {
    try {
      return Boolean(typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.id);
    } catch (_) {
      return false;
    }
  }

  function safeSendMessage(message, onDone) {
    if (!isRuntimeAlive()) {
      if (typeof onDone === 'function') {
        onDone({ ok: false, error: '插件已更新，请刷新当前网页后重试' });
      }
      return;
    }
    try {
      chrome.runtime.sendMessage(message, (res) => {
        const lastErr = (typeof chrome !== 'undefined' && chrome.runtime) ? chrome.runtime.lastError : null;
        if (typeof onDone === 'function') {
          if (lastErr) {
            onDone({ ok: false, error: '插件连接已重置，请刷新当前网页' });
          } else {
            onDone(res);
          }
        }
      });
    } catch (_) {
      if (typeof onDone === 'function') {
        onDone({ ok: false, error: '插件已更新，请刷新当前网页后重试' });
      }
    }
  }

  // Forward card button push & download-only clicks from MAIN world -> background service worker
  window.addEventListener('message', (event) => {
    if (event.source !== window || !event.data) return;
    if (event.data.type === 'SCENEGIF_CARD_PUSH_REQ') {
      const reqId = event.data.reqId;
      const payload = event.data.payload || {};
      safeSendMessage({ action: 'pushCustomItem', item: payload }, (res) => {
        window.postMessage(
          { type: 'SCENEGIF_CARD_PUSH_RES', reqId, result: res || { ok: false, error: '推送失败' } },
          '*'
        );
      });
    } else if (event.data.type === 'SCENEGIF_CARD_DOWNLOAD_REQ') {
      const reqId = event.data.reqId;
      const payload = event.data.payload || {};
      safeSendMessage({ action: 'downloadCustomItem', item: payload }, (res) => {
        window.postMessage(
          { type: 'SCENEGIF_CARD_DOWNLOAD_RES', reqId, result: res || { ok: false, error: '下载失败' } },
          '*'
        );
      });
    }
  });

  // On page refresh / navigation, clear completed recent push history so list stays fresh
  safeSendMessage({ action: 'clearHistory' });

  // Default ON: auto-enable floating card push buttons unless user explicitly turned it off
  let currentEnabled = true;
  function broadcastSetting(enable) {
    currentEnabled = Boolean(enable);
    window.postMessage({ type: 'SCENEGIF_SET_OVERLAY', enable: currentEnabled }, '*');
  }

  window.addEventListener('message', (event) => {
    if (event.source !== window || !event.data || event.data.type !== 'SCENEGIF_OVERLAY_READY') return;
    broadcastSetting(currentEnabled);
  });

  if (isRuntimeAlive()) {
    try {
      chrome.storage.local.get({ autoShowCardButtons: true }, (data) => {
        if (chrome.runtime && chrome.runtime.lastError) return;
        const enabled = data && data.autoShowCardButtons !== false;
        broadcastSetting(enabled);
        // Re-broadcast once after SPA hydration settles
        setTimeout(() => broadcastSetting(enabled), 1200);
      });
      chrome.storage.onChanged.addListener((changes, area) => {
        if (area === 'local' && changes.autoShowCardButtons) {
          broadcastSetting(Boolean(changes.autoShowCardButtons.newValue));
        }
      });
    } catch (_) {}
  }
})();
