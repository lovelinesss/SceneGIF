const statusPill = document.getElementById('statusPill');
const statusText = document.getElementById('statusText');
const singleModeBox = document.getElementById('singleModeBox');
const pageTitleEl = document.getElementById('pageTitle');
const detectTagEl = document.getElementById('detectTag');
const pushBtn = document.getElementById('pushBtn');
const downloadOnlyBtn = document.getElementById('downloadOnlyBtn');
const waterfallSection = document.getElementById('waterfallSection');
const toggleOverlayBtn = document.getElementById('toggleOverlayBtn');
const wfCountLabel = document.getElementById('wfCountLabel');
const wfSelectAllBtn = document.getElementById('wfSelectAllBtn');
const wfClearBtn = document.getElementById('wfClearBtn');
const wfListEl = document.getElementById('wfList');
const batchPushBtn = document.getElementById('batchPushBtn');
const batchDownloadBtn = document.getElementById('batchDownloadBtn');
const autoToggle = document.getElementById('autoProcessToggle');
const feedbackEl = document.getElementById('feedback');
const openDownloadsBtn = document.getElementById('openDownloadsBtn');
const clearHistoryBtn = document.getElementById('clearHistoryBtn');
const historyListEl = document.getElementById('historyList');
const downloadDirText = document.getElementById('downloadDirText');
const chooseDownloadDirBtn = document.getElementById('chooseDownloadDirBtn');
const resetDownloadDirBtn = document.getElementById('resetDownloadDirBtn');

let isConnected = false;
let waterfallItems = [];
let selectedIndices = new Set();
let overlayActive = false;

function setFeedback(text, type = '') {
  feedbackEl.textContent = text;
  feedbackEl.className = `feedback ${type}`;
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

function updateOverlayButtonUI() {
  if (!toggleOverlayBtn) return;
  if (overlayActive) {
    toggleOverlayBtn.classList.add('is-active');
    toggleOverlayBtn.innerHTML = '<span>✓ 页面卡片已开启「⚡ 推送」角标（点击关闭）</span>';
  } else {
    toggleOverlayBtn.classList.remove('is-active');
    toggleOverlayBtn.innerHTML = '<span>✨ 在页面每张卡片上显示「悬浮推送按钮」</span>';
  }
}

function updateBatchPushBtn() {
  const n = selectedIndices.size;
  batchPushBtn.textContent = `⚡ 批量推送已选视频 (${n} 条)`;
  batchPushBtn.disabled = !isConnected || n === 0;
  if (batchDownloadBtn) {
    batchDownloadBtn.textContent = `⬇ 批量仅下载已选原片/原图 (${n} 条)`;
    batchDownloadBtn.disabled = !isConnected || n === 0;
  }
}

function renderWaterfallList(items) {
  waterfallItems = items || [];
  selectedIndices.clear();
  wfCountLabel.textContent = `当前页扫描到 ${waterfallItems.length} 条视频（勾选推送）`;

  wfListEl.innerHTML = waterfallItems.map((it, idx) => `
    <label class="wf-item" data-idx="${idx}">
      <input type="checkbox" class="wf-checkbox" data-idx="${idx}">
      ${it.cover ? `<img class="wf-thumb" src="${escapeHtml(it.cover)}" alt="">` : `<div class="wf-thumb"></div>`}
      <div class="wf-meta">
        <div class="wf-title" title="${escapeHtml(it.title)}">${escapeHtml(it.title)}</div>
        <div class="wf-sub">${escapeHtml(it.sourceTag || '视频')}</div>
      </div>
    </label>
  `).join('');

  wfListEl.querySelectorAll('.wf-checkbox').forEach(cb => {
    cb.addEventListener('change', () => {
      const idx = Number(cb.dataset.idx);
      if (cb.checked) selectedIndices.add(idx);
      else selectedIndices.delete(idx);
      updateBatchPushBtn();
    });
  });

  updateBatchPushBtn();
}

function renderHistory(items) {
  if (!items || items.length === 0) {
    historyListEl.innerHTML = '<div class="muted" style="font-size: 11px; text-align: center; padding: 8px 0;">暂无记录</div>';
    return;
  }
  historyListEl.innerHTML = items.slice(0, 5).map(it => {
    const name = it.filename || it.title || '网页素材';
    const isDlOnly = it.mode === 'download_only';
    let stateLabel = '⏳ 下载中';
    let cls = 'downloading';
    if (it.status === 'downloading') {
      stateLabel = `⏬ ${it.percent || 10}%`;
      cls = 'downloading';
    } else if (it.status === 'ready') {
      if (isDlOnly) {
        stateLabel = it.media_kind === 'images' && it.item_count > 1
          ? `💾 已下 ${it.item_count}图`
          : '💾 已下载';
      } else {
        stateLabel = '✅ 已入队';
      }
      cls = 'ready';
    } else if (it.status === 'failed') {
      stateLabel = '❌ 失败';
      cls = 'failed';
    }
    return `
      <div class="history-item" title="${escapeHtml(it.error || it.saved_path || name)}">
        <span class="history-name">${escapeHtml(name)}</span>
        <span class="history-state ${cls}">${stateLabel}</span>
      </div>
    `;
  }).join('');
}

async function refreshStatus() {
  chrome.runtime.sendMessage({ action: 'getStatus' }, (res) => {
    if (res && res.ok) {
      renderHistory(res.items || []);
    }
  });
}

async function initPopup() {
  try {
    const vTag = document.getElementById('extVersionTag');
    if (vTag && chrome.runtime && chrome.runtime.getManifest) {
      vTag.textContent = `v${chrome.runtime.getManifest().version}`;
    }
  } catch (_) {}

  try {
    const saved = await chrome.storage.local.get({ autoProcess: true, autoShowCardButtons: true });
    autoToggle.checked = Boolean(saved.autoProcess);
    overlayActive = saved.autoShowCardButtons !== false;
    updateOverlayButtonUI();
  } catch (_) {}

  autoToggle.addEventListener('change', () => {
    chrome.storage.local.set({ autoProcess: autoToggle.checked }).catch(() => {});
  });

  chrome.runtime.sendMessage({ action: 'ping' }, (res) => {
    isConnected = Boolean(res && res.ok);
    if (isConnected) {
      statusPill.classList.remove('offline');
      statusText.textContent = '已连接本地软件';
      pushBtn.disabled = false;
      if (openDownloadsBtn) openDownloadsBtn.style.display = 'inline-block';
      loadDownloadDirSetting();
      refreshStatus();
    } else {
      statusPill.classList.add('offline');
      statusText.textContent = '未检测到桌面端';
      pushBtn.disabled = true;
      if (openDownloadsBtn) openDownloadsBtn.style.display = 'none';
      setFeedback('未连接软件：推送拆解需打开桌面端，详情页可直接点「仅下载」', 'err');
    }

    const det = res && res.detected;
    if (!det) return;

    if (typeof det.overlayActive === 'boolean' && det.overlayActive) {
      overlayActive = true;
      updateOverlayButtonUI();
    }
    if (toggleOverlayBtn) {
      toggleOverlayBtn.style.display = isConnected ? 'inline-flex' : 'none';
    }

    const wfItems = Array.isArray(det.waterfallItems) ? det.waterfallItems : [];
    const imgUrls = Array.isArray(det.imageUrls) ? det.imageUrls : [];
    const showWaterfall = det.isWaterfallPage || (wfItems.length >= 2 && !det.mediaUrl && !det.awemeId && !det.isImageNote);

    if (showWaterfall && wfItems.length > 0) {
      singleModeBox.style.display = 'none';
      waterfallSection.style.display = 'block';
      renderWaterfallList(wfItems);
    } else {
      singleModeBox.style.display = 'block';
      // Still show waterfall toggle if page also has multiple cards behind a modal
      if (wfItems.length >= 2 && !det.isImageNote) {
        waterfallSection.style.display = 'block';
        renderWaterfallList(wfItems);
      } else {
        waterfallSection.style.display = 'none';
      }

      pageTitleEl.textContent = det.title || det.pageUrl || '当前标签页';
      pageTitleEl.classList.remove('muted');
      const canDownloadOffline = Boolean(det.mediaUrl || imgUrls.length > 0);
      if (downloadOnlyBtn) {
        downloadOnlyBtn.disabled = !(isConnected || canDownloadOffline);
      }

      if (det.isImageNote && imgUrls.length > 0) {
        detectTagEl.textContent = `🖼️ 检测到无水印图文（共 ${imgUrls.length} 张高清原图）`;
        detectTagEl.className = 'detect-tag';
        pushBtn.disabled = true;
        if (downloadOnlyBtn) {
          downloadOnlyBtn.innerHTML = `<span>⬇ 仅下载全部 ${imgUrls.length} 张无水印原图（自动转JPG）</span>`;
        }
      } else if (det.mediaUrl) {
        detectTagEl.textContent = '🎯 已直连捕获无水印原片流（秒下）';
        detectTagEl.className = 'detect-tag';
        if (downloadOnlyBtn) {
          downloadOnlyBtn.innerHTML = '<span>⬇ 仅下载无水印原片到本地</span>';
        }
      } else if (det.awemeId) {
        const isTk = /tiktok\.com/i.test(det.pageUrl || '');
        detectTagEl.textContent = isTk
          ? `🎬 已定位 TikTok 视频 #${det.awemeId.slice(-6)}`
          : `🎬 已定位抖音视频 #${det.awemeId.slice(-6)}`;
        detectTagEl.className = 'detect-tag';
      } else if (det.isNonVideoPage) {
        detectTagEl.textContent = det.debugSummary ? `⚠️ ${det.debugSummary}` : '⚠️ 未扫到卡片，请向下滚动或点开视频';
        detectTagEl.className = 'detect-tag fallback';
        pushBtn.disabled = true;
        if (downloadOnlyBtn) downloadOnlyBtn.disabled = true;
      } else if (det.hasVideoElement) {
        detectTagEl.textContent = '🔗 检测到网页视频（自动解析）';
        detectTagEl.className = 'detect-tag';
      } else {
        detectTagEl.textContent = '🔗 网页链接模式（支持抖音/TikTok/小红书/B站）';
        detectTagEl.className = 'detect-tag fallback';
      }
    }
  });
}

pushBtn.addEventListener('click', () => {
  if (!isConnected) return;
  pushBtn.disabled = true;
  setFeedback('正在推送到 SceneGIF...', '');
  chrome.runtime.sendMessage({ action: 'pushActiveTab', autoProcess: autoToggle.checked }, (res) => {
    pushBtn.disabled = false;
    if (res && res.ok) {
      setFeedback(
        res.usedDirectStream ? '✅ 已推送直连视频流，后台高速下载中！' : '✅ 已推送链接，SceneGIF 正在解析！',
        'ok'
      );
      refreshStatus();
    } else {
      setFeedback((res && res.error) || '推送失败，请重试', 'err');
    }
  });
});

wfSelectAllBtn.addEventListener('click', () => {
  wfListEl.querySelectorAll('.wf-checkbox').forEach(cb => {
    cb.checked = true;
    selectedIndices.add(Number(cb.dataset.idx));
  });
  updateBatchPushBtn();
});

wfClearBtn.addEventListener('click', () => {
  wfListEl.querySelectorAll('.wf-checkbox').forEach(cb => {
    cb.checked = false;
  });
  selectedIndices.clear();
  updateBatchPushBtn();
});

batchPushBtn.addEventListener('click', () => {
  if (!isConnected || selectedIndices.size === 0) return;
  const chosen = Array.from(selectedIndices)
    .sort((a, b) => a - b)
    .map(i => waterfallItems[i])
    .filter(Boolean);
  if (chosen.length === 0) return;

  batchPushBtn.disabled = true;
  setFeedback(`正在批量推送 ${chosen.length} 条视频...`, '');
  chrome.runtime.sendMessage({ action: 'pushBatchItems', items: chosen, autoProcess: autoToggle.checked }, (res) => {
    if (res && res.ok) {
      setFeedback(`✅ 已推送 ${res.count} 条视频到 SceneGIF 后台下载！`, 'ok');
      wfListEl.querySelectorAll('.wf-checkbox').forEach(cb => { cb.checked = false; });
      selectedIndices.clear();
      updateBatchPushBtn();
      refreshStatus();
    } else {
      batchPushBtn.disabled = false;
      setFeedback((res && res.error) || '批量推送失败', 'err');
    }
  });
});

toggleOverlayBtn.addEventListener('click', () => {
  const nextState = !overlayActive;
  chrome.runtime.sendMessage({ action: 'toggleCardOverlay', enable: nextState }, (res) => {
    if (res && res.ok) {
      overlayActive = Boolean(res.active);
      updateOverlayButtonUI();
      setFeedback(
        overlayActive
          ? `✅ 已为当前页 ${res.count || ''} 张卡片加上「⚡ 推送」按钮，可直接边刷边点！`
          : '已关闭页面卡片悬浮推送按钮',
        'ok'
      );
    } else {
      setFeedback('开启悬浮按钮失败，请刷新网页后重试', 'err');
    }
  });
});

if (downloadOnlyBtn) {
  downloadOnlyBtn.addEventListener('click', () => {
    downloadOnlyBtn.disabled = true;
    setFeedback('正在提取并下载无水印原片/原图...', '');
    chrome.runtime.sendMessage({ action: 'downloadActiveTab' }, (res) => {
      downloadOnlyBtn.disabled = false;
      if (res && res.ok) {
        const msg = res.usedChromeFallback
          ? `✅ 已调用浏览器保存 ${res.count || 1} 项至「下载/SceneGIF下载」`
          : (res.mediaKind === 'images'
              ? `✅ 已保存 ${res.count || 1} 张无水印原图至「下载/SceneGIF下载」`
              : `✅ 已保存无水印原片：《${res.filename || res.title || '视频'}》`);
        setFeedback(msg, 'ok');
        if (isConnected) refreshStatus();
      } else {
        setFeedback((res && res.error) || '下载失败，请重试', 'err');
      }
    });
  });
}

if (batchDownloadBtn) {
  batchDownloadBtn.addEventListener('click', () => {
    if (!isConnected || selectedIndices.size === 0) return;
    const chosen = Array.from(selectedIndices)
      .sort((a, b) => a - b)
      .map(i => waterfallItems[i])
      .filter(Boolean);
    if (chosen.length === 0) return;

    batchDownloadBtn.disabled = true;
    setFeedback(`正在批量下载 ${chosen.length} 条无水印原片/原图...`, '');
    chrome.runtime.sendMessage({ action: 'downloadBatchItems', items: chosen }, (res) => {
      if (res && res.ok) {
        setFeedback(`✅ 已开始下载 ${res.count} 条素材至「下载/SceneGIF下载」`, 'ok');
        wfListEl.querySelectorAll('.wf-checkbox').forEach(cb => { cb.checked = false; });
        selectedIndices.clear();
        updateBatchPushBtn();
        refreshStatus();
      } else {
        batchDownloadBtn.disabled = false;
        setFeedback((res && res.error) || '批量下载失败', 'err');
      }
    });
  });
}

function updateDownloadDirUI(downloadDir, customDir) {
  if (!downloadDirText) return;
  const eff = (downloadDir || '').trim();
  const isCustom = Boolean((customDir || '').trim());
  downloadDirText.textContent = eff ? (isCustom ? eff : `默认：${eff}`) : '默认：下载/SceneGIF下载';
  downloadDirText.title = eff || '';
  if (resetDownloadDirBtn) {
    resetDownloadDirBtn.style.display = isCustom ? 'inline-block' : 'none';
  }
}

function loadDownloadDirSetting() {
  chrome.runtime.sendMessage({ action: 'getDownloadDirSetting' }, (res) => {
    if (res && res.ok) {
      updateDownloadDirUI(res.download_dir, res.custom_download_dir);
    }
  });
}

if (chooseDownloadDirBtn) {
  chooseDownloadDirBtn.addEventListener('click', () => {
    chooseDownloadDirBtn.disabled = true;
    setFeedback('请在弹出的系统窗口中选择下载文件夹...', '');
    chrome.runtime.sendMessage({ action: 'setDownloadDirSetting', subAction: 'pick' }, (res) => {
      chooseDownloadDirBtn.disabled = false;
      if (res && res.ok) {
        updateDownloadDirUI(res.download_dir, res.custom_download_dir);
        if (!res.cancelled) {
          setFeedback(`已更改下载目录为：${res.download_dir}`, 'ok');
        } else {
          setFeedback('', '');
        }
      } else {
        setFeedback((res && res.error) || '请先打开 SceneGIF 桌面端后再选择目录', 'err');
      }
    });
  });
}

if (resetDownloadDirBtn) {
  resetDownloadDirBtn.addEventListener('click', () => {
    chrome.runtime.sendMessage({ action: 'setDownloadDirSetting', subAction: 'reset' }, (res) => {
      if (res && res.ok) {
        updateDownloadDirUI(res.download_dir, '');
        setFeedback('已恢复默认下载目录（下载/SceneGIF下载）', 'ok');
      } else {
        setFeedback((res && res.error) || '恢复默认失败', 'err');
      }
    });
  });
}

if (openDownloadsBtn) {
  openDownloadsBtn.addEventListener('click', () => {
    chrome.runtime.sendMessage({ action: 'openDownloadsFolder' }, (res) => {
      if (res && res.ok) {
        setFeedback(`已打开下载目录：${res.downloads_dir || ''}`, 'ok');
      } else {
        setFeedback((res && res.error) || '打开下载目录失败，请确认 SceneGIF 桌面端已启动', 'err');
      }
    });
  });
}

if (clearHistoryBtn) {
  clearHistoryBtn.addEventListener('click', () => {
    chrome.runtime.sendMessage({ action: 'clearHistory' }, () => {
      renderHistory([]);
      setFeedback('已清空推送记录', 'ok');
    });
  });
}

initPopup();
setInterval(() => {
  if (isConnected) refreshStatus();
}, 1400);
