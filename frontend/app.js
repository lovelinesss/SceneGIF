const themeToggle = document.getElementById('themeToggle');
const themeToggleText = document.getElementById('themeToggleText');
const themeIconSun = document.getElementById('themeIconSun');
const themeIconMoon = document.getElementById('themeIconMoon');
const sidebarThemeFooter = document.getElementById('sidebarThemeFooter');
const html = document.documentElement;

const isMac = navigator.userAgent.indexOf('Mac OS X') !== -1;
const _sysDarkMql = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
let _lastKnownWinSysDark = null;

function updateThemeButtonUI() {
  const isDark = html.getAttribute('data-theme') === 'dark';
  if (themeToggleText) {
    themeToggleText.textContent = isDark ? '深色' : '浅色';
  }
  if (themeIconSun && themeIconMoon) {
    themeIconSun.style.display = isDark ? 'none' : 'block';
    themeIconMoon.style.display = isDark ? 'block' : 'none';
  }
}

function syncNativeTitlebarTheme() {
  const isDark = html.getAttribute('data-theme') === 'dark';
  updateThemeButtonUI();
  try {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.set_window_theme) {
      window.pywebview.api.set_window_theme(isDark);
    }
  } catch (e) {}
}

let _themeTransitionTimer = null;

function setEffectiveTheme(isDark, broadcast = false, animate = false) {
  const curDark = html.getAttribute('data-theme') === 'dark';
  const applyDom = () => {
    if (isDark) {
      html.setAttribute('data-theme', 'dark');
    } else {
      html.removeAttribute('data-theme');
    }
    if (broadcast) {
      try { localStorage.setItem('theme', isDark ? 'dark' : 'light'); } catch (e) {}
    }
    syncNativeTitlebarTheme();
  };

  if (!animate || curDark === Boolean(isDark)) {
    applyDom();
    return;
  }

  // Prefer GPU-composited View Transitions API (true macOS WindowServer-style cross-dissolve)
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!reduceMotion && typeof document.startViewTransition === 'function') {
    try {
      const vt = document.startViewTransition(() => {
        // Freeze scattered 0.18s button transitions so the new snapshot captures 100% final theme colors
        html.classList.add('theme-vt-snap');
        applyDom();
      });
      if (vt && vt.finished && typeof vt.finished.finally === 'function') {
        vt.finished.finally(() => html.classList.remove('theme-vt-snap'));
      } else {
        setTimeout(() => html.classList.remove('theme-vt-snap'), 500);
      }
      return;
    } catch (e) {
      html.classList.remove('theme-vt-snap');
    }
  }

  // Fallback for older WebKit: commit transition rule on Frame 1, switch theme on Frame 2
  clearTimeout(_themeTransitionTimer);
  html.classList.add('theme-transitioning');
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      applyDom();
      _themeTransitionTimer = setTimeout(() => {
        html.classList.remove('theme-transitioning');
      }, 480);
    });
  });
}

// Always initialize following current OS system appearance (no animation on initial load)
setEffectiveTheme(_sysDarkMql ? Boolean(_sysDarkMql.matches) : false, false, false);

// Live browser/WKWebView/WebView2 OS dark-mode listener (instant on macOS & Windows)
if (_sysDarkMql) {
  const _onSysThemeChange = (e) => {
    setEffectiveTheme(Boolean(e.matches), true, true);
  };
  if (typeof _sysDarkMql.addEventListener === 'function') {
    _sysDarkMql.addEventListener('change', _onSysThemeChange);
  } else if (typeof _sysDarkMql.addListener === 'function') {
    _sysDarkMql.addListener(_onSysThemeChange);
  }
}

// Windows native registry sync (AppsUseLightTheme) so Windows follows OS even if WebView2 lags
let _sysThemeSyncBusy = false;
async function syncWindowsSystemTheme(forceApply = false) {
  if (isMac || _sysThemeSyncBusy) return;
  _sysThemeSyncBusy = true;
  try {
    const resp = await fetch('/api/system-theme');
    if (resp.ok) {
      const data = await resp.json();
      if (typeof data.is_dark === 'boolean') {
        const changed = _lastKnownWinSysDark !== null && data.is_dark !== _lastKnownWinSysDark;
        const firstSync = _lastKnownWinSysDark === null;
        _lastKnownWinSysDark = data.is_dark;
        if (forceApply || firstSync || changed) {
          setEffectiveTheme(data.is_dark, true, !firstSync);
        }
      }
    }
  } catch (e) {
  } finally {
    _sysThemeSyncBusy = false;
  }
}

window.addEventListener('pywebviewready', () => {
  syncNativeTitlebarTheme();
  syncWindowsSystemTheme(false);
});
if (!isMac) {
  window.addEventListener('focus', () => syncWindowsSystemTheme(false));
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'hidden') syncWindowsSystemTheme(false);
  });
  setTimeout(() => syncWindowsSystemTheme(false), 180);
  setInterval(() => {
    if (document.visibilityState !== 'hidden') syncWindowsSystemTheme(false);
  }, 3000);
}
setTimeout(syncNativeTitlebarTheme, 350);
setTimeout(syncNativeTitlebarTheme, 1000);

// Sync theme across windows (e.g. main window toggles theme -> open workbench windows update immediately)
window.addEventListener('storage', (e) => {
  if (e.key === 'theme' && (e.newValue === 'dark' || e.newValue === 'light')) {
    setEffectiveTheme(e.newValue === 'dark', false, true);
  }
});

// OS specific styling: on Windows/Linux, native OS titlebar already provides window controls & title,
// so hide the custom HTML .titlebar completely to prevent empty space or overlapping controls.
if (!isMac) {
  const titlebar = document.querySelector('.titlebar');
  if (titlebar) titlebar.style.display = 'none';
  
  const macWindow = document.querySelector('.mac-window');
  if (macWindow) {
    macWindow.style.borderRadius = '0';
    macWindow.style.boxShadow = 'none';
  }
}

if (themeToggle) {
  themeToggle.addEventListener('click', () => {
    const nextDark = html.getAttribute('data-theme') !== 'dark';
    setEffectiveTheme(nextDark, true, true);
  });
}

// Settings Elements
const sensitivityPreset = document.getElementById('sensitivity');
const maxWidth = document.getElementById('max_width');
const fps = document.getElementById('fps');
const outputRoot = document.getElementById('output_root');
const selectFolderBtn = document.getElementById('selectFolderBtn');
const clearFolderBtn = document.getElementById('clearFolderBtn');
const enableAsr = document.getElementById('enableAsr');
const asrModelSelect = document.getElementById('asrModelSelect');
const ocrModeSelect = document.getElementById('ocrModeSelect');
const mergeReports = document.getElementById('mergeReports');

// Navigation & View Elements
const navExtractor = document.getElementById('navExtractor');
const navFavorites = document.getElementById('navFavorites');
const favBadge = document.getElementById('favBadge');
const extractorSettingsSection = document.getElementById('extractorSettingsSection');
const favoritesSettingsSection = document.getElementById('favoritesSettingsSection');
const viewExtractor = document.getElementById('viewExtractor');
const viewFavorites = document.getElementById('viewFavorites');
const viewWorkbench = document.getElementById('viewWorkbench');

// Workbench Elements
const workbenchBackBtn = document.getElementById('workbenchBackBtn');
const wbVideoName = document.getElementById('wbVideoName');
const wbStats = document.getElementById('wbStats');
const wbCopyPureTextBtn = document.getElementById('wbCopyPureTextBtn');
const wbCopyScriptBtn = document.getElementById('wbCopyScriptBtn');
const wbOpenFolderBtn = document.getElementById('wbOpenFolderBtn');
const wbContentList = document.getElementById('wbContentList');
const wbFullScriptSection = document.getElementById('wbFullScriptSection');
const wbFullScriptText = document.getElementById('wbFullScriptText');
const wbFullWordCount = document.getElementById('wbFullWordCount');
const wbCopyFullTextBtn = document.getElementById('wbCopyFullTextBtn');
const wbFavFullTextBtn = document.getElementById('wbFavFullTextBtn');
const wbToggleFullTextCollapseBtn = document.getElementById('wbToggleFullTextCollapseBtn');
const wbFullScriptBody = document.getElementById('wbFullScriptBody');
const wbTagFilterBar = document.getElementById('wbTagFilterBar');

// History Elements
const historyContainer = document.getElementById('history-container');
const historyList = document.getElementById('historyList');
const historyCountTag = document.getElementById('historyCountTag');
const refreshHistoryBtn = document.getElementById('refreshHistoryBtn');
const historySearchInput = document.getElementById('historySearchInput');
const cleanDownloadsCacheBtn = document.getElementById('cleanDownloadsCacheBtn');
const historyBatchToggleBtn = document.getElementById('historyBatchToggleBtn');
const historyBatchBar = document.getElementById('historyBatchBar');
const historySelectAllChk = document.getElementById('historySelectAllChk');
const historyBatchCount = document.getElementById('historyBatchCount');
const historyBatchRetagBtn = document.getElementById('historyBatchRetagBtn');
const historyBatchDeleteBtn = document.getElementById('historyBatchDeleteBtn');

let historyJobsCache = [];
let historySearchQuery = '';
let historyBatchMode = false;
const selectedHistoryJobIds = new Set();
let wbActiveTagFilter = '全部';

// Favorites Elements
const favCategoryFilters = document.getElementById('favCategoryFilters');
const favSearchInput = document.getElementById('favSearchInput');
const favHeaderCount = document.getElementById('favHeaderCount');
const favEmptyState = document.getElementById('favEmptyState');
const favGrid = document.getElementById('favGrid');
const exportFavExcelBtn = document.getElementById('exportFavExcelBtn');
const topExportExcelBtn = document.getElementById('topExportExcelBtn');
const exportFavTxtBtn = document.getElementById('exportFavTxtBtn');
const openFavFolderBtn = document.getElementById('openFavFolderBtn');
const favTypeTabs = document.getElementById('favTypeTabs');

// --- Settings Memory Functionality (Disk-backed via /api/preferences + localStorage cache) ---
const SETTINGS_KEY = 'scenegif_preferences';

function _persistPreferencesToServer(patchObj) {
  if (!patchObj || typeof patchObj !== 'object') return;
  try {
    fetch('/api/preferences', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patchObj),
      keepalive: true
    }).catch(() => {});
  } catch (e) {}
}

function _applyPreferencesObject(prefs) {
  if (!prefs || typeof prefs !== 'object') return;
  try {
    if (prefs.sensitivity && sensitivityPreset) sensitivityPreset.value = prefs.sensitivity;
    if (prefs.max_width && maxWidth) maxWidth.value = prefs.max_width;
    if (prefs.fps && fps) fps.value = prefs.fps;
    if (typeof prefs.output_root === 'string' && outputRoot) {
      outputRoot.value = prefs.output_root;
      if (clearFolderBtn) clearFolderBtn.style.display = prefs.output_root ? 'inline-block' : 'none';
    }
    if (prefs.enableAsr !== undefined && enableAsr) {
      enableAsr.checked = Boolean(prefs.enableAsr);
      const asrPromptContainer = document.getElementById('asrPromptContainer');
      if (asrPromptContainer) asrPromptContainer.style.display = enableAsr.checked ? 'flex' : 'none';
    }
    if (prefs.asrModelSelect && asrModelSelect) asrModelSelect.value = prefs.asrModelSelect;
    if (prefs.ocrModeSelect && ocrModeSelect) ocrModeSelect.value = prefs.ocrModeSelect;
    if (prefs.mergeReports !== undefined && mergeReports) mergeReports.checked = Boolean(prefs.mergeReports);

    if (prefs.hoverAudioMuted !== undefined && typeof setHoverVideoMuted === 'function') {
      setHoverVideoMuted(Boolean(prefs.hoverAudioMuted), true, false);
    }
    if (prefs.favVideoQuality && typeof setFavVideoQuality === 'function') {
      setFavVideoQuality(prefs.favVideoQuality, true, false);
    }
    if (prefs.lang && window.SceneI18n && typeof window.SceneI18n.setLang === 'function') {
      window.SceneI18n.setLang(prefs.lang, false);
    }
    if (typeof syncParamSegmentedControls === 'function') {
      syncParamSegmentedControls();
    }
  } catch (e) {
    console.error("Failed to apply preferences", e);
  }
}

function _collectCurrentPreferences() {
  return {
    sensitivity: sensitivityPreset ? sensitivityPreset.value : '0.3',
    max_width: maxWidth ? maxWidth.value : '480',
    fps: fps ? fps.value : '10',
    output_root: outputRoot && outputRoot.value.trim() !== '视频同级目录' ? outputRoot.value.trim() : '',
    enableAsr: enableAsr ? enableAsr.checked : false,
    asrModelSelect: asrModelSelect ? asrModelSelect.value : 'qwen3_asr',
    ocrModeSelect: ocrModeSelect ? ocrModeSelect.value : 'phonetic',
    mergeReports: mergeReports ? mergeReports.checked : false,
    hoverAudioMuted: typeof _wbHoverUserMuted !== 'undefined' ? Boolean(_wbHoverUserMuted) : false,
    favVideoQuality: typeof getFavVideoQuality === 'function' ? getFavVideoQuality() : '480p',
    lang: window.SceneI18n && typeof window.SceneI18n.getLang === 'function' ? window.SceneI18n.getLang() : 'zh'
  };
}

async function loadPreferences() {
  // 1. Apply localStorage cache immediately for zero flicker
  let localPrefs = null;
  try {
    const saved = localStorage.getItem(SETTINGS_KEY);
    if (saved) {
      localPrefs = JSON.parse(saved);
      _applyPreferencesObject(localPrefs);
    }
  } catch (e) {}

  // 2. Load permanent disk preferences from data/preferences.json (immune to port/WebView2 cache changes)
  try {
    const resp = await fetch('/api/preferences');
    if (resp.ok) {
      const data = await resp.json();
      const diskPrefs = data && data.preferences && typeof data.preferences === 'object' ? data.preferences : {};
      if (Object.keys(diskPrefs).length > 0) {
        _applyPreferencesObject(diskPrefs);
        try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(diskPrefs)); } catch (e) {}
      } else if (localPrefs && Object.keys(localPrefs).length > 0) {
        // First migration from localStorage to permanent disk storage
        _persistPreferencesToServer(_collectCurrentPreferences());
      }
    }
  } catch (e) {}
}

function savePreferences() {
  const prefs = _collectCurrentPreferences();
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(prefs));
  } catch (e) {}
  _persistPreferencesToServer(prefs);
}

function syncParamSegmentedControls(targetId = null) {
  const selector = targetId ? `.param-seg-group[data-target="${targetId}"]` : '.param-seg-group[data-target]';
  document.querySelectorAll(selector).forEach(group => {
    const tid = group.dataset.target;
    const inputEl = tid ? document.getElementById(tid) : null;
    if (!inputEl) return;
    const curVal = String(inputEl.value ?? '');
    let activeHint = '';
    group.querySelectorAll('.param-seg-btn').forEach(btn => {
      const isMatch = String(btn.dataset.value ?? '') === curVal;
      btn.classList.toggle('active', isMatch);
      btn.setAttribute('aria-checked', isMatch ? 'true' : 'false');
      if (isMatch && btn.dataset.hint) activeHint = btn.dataset.hint;
    });
    const hintEl = document.querySelector(`.param-hint-text[data-hint-for="${tid}"]`);
    if (hintEl && activeHint) hintEl.textContent = activeHint;
  });
}

(function initParamSegmentedControls() {
  document.querySelectorAll('.param-seg-group[data-target]').forEach(group => {
    const tid = group.dataset.target;
    group.querySelectorAll('.param-seg-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const inputEl = tid ? document.getElementById(tid) : null;
        if (!inputEl) return;
        const nextVal = String(btn.dataset.value ?? '');
        if (String(inputEl.value) === nextVal) return;
        inputEl.value = nextVal;
        syncParamSegmentedControls(tid);
        inputEl.dispatchEvent(new Event('change', { bubbles: true }));
      });
    });
  });
  syncParamSegmentedControls();
})();

[sensitivityPreset, maxWidth, fps, asrModelSelect, ocrModeSelect].forEach(el => {
  if (el) el.addEventListener('change', savePreferences);
  if (el && el.tagName === 'INPUT') el.addEventListener('input', savePreferences);
});
[enableAsr, mergeReports].forEach(el => {
  if (el) el.addEventListener('change', savePreferences);
});

// Toast Helper
function showToast(msg, duration = 2500) {
  const toast = document.getElementById('toast');
  if (!toast) return;
  toast.textContent = msg;
  toast.classList.add('show');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => {
    toast.classList.remove('show');
  }, duration);
}

// Custom In-App macOS Dialog Helper (Always displays user's own SceneGIF product logo instead of Python rocket icon)
function showAppAlert(message, title = 'SceneGIF 智能分镜提取') {
  return new Promise((resolve) => {
    const overlay = document.getElementById('appDialogOverlay');
    const titleEl = document.getElementById('appDialogTitle');
    const msgEl = document.getElementById('appDialogMessage');
    const cancelBtn = document.getElementById('appDialogCancelBtn');
    const confirmBtn = document.getElementById('appDialogConfirmBtn');
    if (!overlay || !msgEl || !confirmBtn) {
      showToast(message, 3200);
      resolve();
      return;
    }
    if (titleEl) titleEl.textContent = title;
    msgEl.textContent = message;
    if (cancelBtn) cancelBtn.style.display = 'none';
    confirmBtn.textContent = '好';
    confirmBtn.classList.remove('danger');
    overlay.style.display = 'flex';

    const closeDialog = () => {
      overlay.style.display = 'none';
      confirmBtn.onclick = null;
      overlay.onclick = null;
      resolve();
    };
    confirmBtn.onclick = closeDialog;
    overlay.onclick = (e) => {
      if (e.target === overlay) closeDialog();
    };
  });
}

function showAppConfirm(message, { title = 'SceneGIF 智能分镜提取', confirmText = '确定', cancelText = '取消', danger = false } = {}) {
  return new Promise((resolve) => {
    const overlay = document.getElementById('appDialogOverlay');
    const titleEl = document.getElementById('appDialogTitle');
    const msgEl = document.getElementById('appDialogMessage');
    const cancelBtn = document.getElementById('appDialogCancelBtn');
    const confirmBtn = document.getElementById('appDialogConfirmBtn');
    if (!overlay || !msgEl || !confirmBtn || !cancelBtn) {
      resolve(true);
      return;
    }
    if (titleEl) titleEl.textContent = title;
    msgEl.textContent = message;
    cancelBtn.style.display = 'inline-flex';
    cancelBtn.textContent = cancelText;
    confirmBtn.textContent = confirmText;
    if (danger) {
      confirmBtn.classList.add('danger');
    } else {
      confirmBtn.classList.remove('danger');
    }
    overlay.style.display = 'flex';

    const finish = (result) => {
      overlay.style.display = 'none';
      confirmBtn.onclick = null;
      cancelBtn.onclick = null;
      overlay.onclick = null;
      resolve(result);
    };
    confirmBtn.onclick = () => finish(true);
    cancelBtn.onclick = () => finish(false);
    overlay.onclick = (e) => {
      if (e.target === overlay) finish(false);
    };
  });
}

// Override native window.alert so no dialog ever falls back to Python's rocket icon
window.alert = (msg) => { showAppAlert(String(msg || '')); };

// Format Utilities
function formatTime(seconds) {
  const s = Math.max(0, parseFloat(seconds) || 0);
  const mins = Math.floor(s / 60);
  const secs = Math.floor(s % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function escapeHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function escapeJsString(str) {
  if (!str) return '';
  return String(str)
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '\\"')
    .replace(/\n/g, '\\n')
    .replace(/\r/g, '');
}

// Smart Golden Quote Extractor from Dialogue Text
function extractGoldenQuote(text) {
  if (!text) return '';
  const clean = text.trim();
  const sentences = clean.split(/[！!。?？\n]+/).map(s => s.trim()).filter(Boolean);
  if (sentences.length > 0) {
    if (sentences[0].length <= 4 && sentences.length > 1) {
      return sentences[1];
    }
    return sentences[0];
  }
  return clean.slice(0, 32);
}

async function copyToClipboard(text, successMsg = '📋 已复制到剪贴板！') {
  if (!text) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const textarea = document.createElement('textarea');
      textarea.value = text;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
    }
    showToast(successMsg);
  } catch (err) {
    console.error('Copy failed:', err);
    showToast('复制失败，请重试');
  }
}

// Navigation View Switching
function switchView(viewName) {
  if (viewName !== 'workbench' && typeof stopWorkbenchHoverVideo === 'function') {
    stopWorkbenchHoverVideo();
  }
  if (viewName !== 'favorites' && typeof stopFavHoverVideo === 'function') {
    stopFavHoverVideo();
  }
  if (viewExtractor) viewExtractor.style.display = 'none';
  if (viewFavorites) viewFavorites.style.display = 'none';
  if (viewWorkbench) viewWorkbench.style.display = 'none';

  if (viewName === 'extractor') {
    if (viewExtractor) viewExtractor.style.display = 'flex';
    if (extractorSettingsSection) extractorSettingsSection.style.display = 'block';
    if (favoritesSettingsSection) favoritesSettingsSection.style.display = 'none';
    if (sidebarThemeFooter) sidebarThemeFooter.style.display = 'flex';
    if (navExtractor) navExtractor.classList.add('active');
    if (navFavorites) navFavorites.classList.remove('active');
  } else if (viewName === 'favorites') {
    if (viewFavorites) viewFavorites.style.display = 'flex';
    if (extractorSettingsSection) extractorSettingsSection.style.display = 'none';
    if (favoritesSettingsSection) favoritesSettingsSection.style.display = 'block';
    if (sidebarThemeFooter) sidebarThemeFooter.style.display = 'flex';
    if (navExtractor) navExtractor.classList.remove('active');
    if (navFavorites) navFavorites.classList.add('active');
    loadFavorites();
  } else if (viewName === 'workbench') {
    if (viewWorkbench) viewWorkbench.style.display = 'flex';
    if (extractorSettingsSection) extractorSettingsSection.style.display = 'block';
    if (favoritesSettingsSection) favoritesSettingsSection.style.display = 'none';
    if (sidebarThemeFooter) sidebarThemeFooter.style.display = 'flex';
    if (navExtractor) navExtractor.classList.add('active');
    if (navFavorites) navFavorites.classList.remove('active');
  }
}

if (navExtractor) navExtractor.addEventListener('click', () => {
  switchView('extractor');
  fetchHistoryJobs();
});
if (navFavorites) navFavorites.addEventListener('click', () => switchView('favorites'));
if (workbenchBackBtn) workbenchBackBtn.addEventListener('click', () => {
  switchView('extractor');
  fetchHistoryJobs();
});
if (refreshHistoryBtn) refreshHistoryBtn.addEventListener('click', () => fetchHistoryJobs());

// Main Processing Elements
const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('fileInput');
const queueContainer = document.getElementById('queue-container');
const queueList = document.getElementById('queueList');
const startBtn = document.getElementById('startBtn');
const resetBtn = document.getElementById('resetBtn');

// State
let state = {
  selectedFiles: [],
  isProcessing: false,
  stopRequested: false,
  polling: null,
  activeJobId: null,
  activeFavTag: '全部',
  activeFavType: 'all',
  favSearchQuery: ''
};

// Folder Selection
selectFolderBtn.addEventListener('click', async () => {
  try {
    const res = await fetch('/api/select-folder');
    if (res.ok) {
      const data = await res.json();
      if (data.folder) {
        outputRoot.value = data.folder;
        clearFolderBtn.style.display = 'inline-block';
        savePreferences();
      }
    }
  } catch (err) {
    console.error('Folder selection failed:', err);
  }
});

clearFolderBtn.addEventListener('click', () => {
  outputRoot.value = '';
  clearFolderBtn.style.display = 'none';
  savePreferences();
});

// Drag & Drop
dropzone.addEventListener('click', () => {
  if (state.isProcessing) return;
  fileInput.click();
});

fileInput.addEventListener('change', () => {
  if (fileInput.files.length > 0) handleFilesSelected(fileInput.files);
});

dropzone.addEventListener('dragover', (e) => {
  e.preventDefault();
  if (!state.isProcessing) dropzone.classList.add('dragover');
});

dropzone.addEventListener('dragleave', (e) => {
  if (!dropzone.contains(e.relatedTarget)) {
    dropzone.classList.remove('dragover');
  }
});

dropzone.addEventListener('drop', (e) => {
  e.preventDefault();
  dropzone.classList.remove('dragover');
  if (state.isProcessing) return;
  if (e.dataTransfer.files.length > 0) handleFilesSelected(e.dataTransfer.files);
});

function handleFilesSelected(files) {
  const SUPPORTED_EXT = ['.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v'];
  let added = 0;
  
  for (let file of files) {
    const ext = file.name.substring(file.name.lastIndexOf('.')).toLowerCase();
    if (SUPPORTED_EXT.includes(ext)) {
      file.statusClass = 'waiting';
      file.statusText = '等待处理';
      state.selectedFiles.push(file);
      added++;
    }
  }

  if (added > 0) {
    queueContainer.style.display = 'block';
    renderQueue();
    resetBtn.style.display = 'block';
  } else {
    showAppAlert('没有支持的视频文件。请选择 mp4, mov, mkv, avi, webm, m4v 格式。');
  }
}

// ==========================================
// URL / Share Link Direct Download
// ==========================================
const videoUrlInput = document.getElementById('videoUrlInput');
const pasteUrlBtn = document.getElementById('pasteUrlBtn');
const fetchUrlBtn = document.getElementById('fetchUrlBtn');
const fetchUrlBtnText = document.getElementById('fetchUrlBtnText');

if (pasteUrlBtn && videoUrlInput) {
  pasteUrlBtn.addEventListener('click', async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text && text.trim()) {
        videoUrlInput.value = text.trim();
        videoUrlInput.focus();
      } else {
        showToast('剪贴板为空，请先复制视频链接或分享口令');
      }
    } catch (e) {
      videoUrlInput.focus();
      showToast('请直接在输入框内按 Cmd+V 粘贴链接');
    }
  });
}

function parseBatchVideoUrls(rawInput) {
  const rawLines = (rawInput || '')
    .split(/\r?\n/)
    .map(s => s.trim())
    .filter(Boolean);
  if (rawLines.length <= 1) {
    return rawLines;
  }
  // Group consecutive lines so a multi-line share text with only 1 URL stays intact,
  // while multiple URLs/share items split cleanly into individual downloads.
  const urlRe = /https?:\/\/[^\s]+/i;
  const items = [];
  let buffer = '';
  for (const line of rawLines) {
    const hasUrl = urlRe.test(line);
    if (hasUrl && buffer && urlRe.test(buffer)) {
      items.push(buffer.trim());
      buffer = line;
    } else {
      buffer = buffer ? `${buffer} ${line}` : line;
    }
  }
  if (buffer) items.push(buffer.trim());
  return items.length > 0 ? items : rawLines;
}

function autoResizeUrlInput() {
  if (!videoUrlInput || videoUrlInput.tagName !== 'TEXTAREA') return;
  videoUrlInput.style.height = '38px';
  const maxH = 110;
  const contentH = videoUrlInput.scrollHeight;
  const nextH = Math.min(maxH, Math.max(38, contentH));
  videoUrlInput.style.height = `${nextH}px`;
  videoUrlInput.style.overflowY = contentH > maxH ? 'auto' : 'hidden';
}

async function handleFetchVideoFromUrl() {
  if (!videoUrlInput || !fetchUrlBtn) return;
  const rawInput = videoUrlInput.value.trim();
  if (!rawInput) {
    showToast('请先粘贴视频链接或分享口令');
    videoUrlInput.focus();
    return;
  }
  if (state.isProcessing) {
    showToast('当前正在执行拆解任务，请稍后再试');
    return;
  }

  const urlItems = parseBatchVideoUrls(rawInput);
  const totalUrls = urlItems.length;
  const progBox = document.getElementById('urlDownloadProgressBox');
  const progStatus = document.getElementById('urlDownloadStatusText');
  const progPct = document.getElementById('urlDownloadPercentText');
  const progBar = document.getElementById('urlDownloadProgressBar');

  fetchUrlBtn.disabled = true;
  if (fetchUrlBtnText) fetchUrlBtnText.textContent = totalUrls > 1 ? `下载中 (0/${totalUrls})` : '下载中...';
  if (progBox) progBox.style.display = 'flex';

  let successCount = 0;
  const failedItems = [];
  let lastAddedName = '';

  try {
    for (let idx = 0; idx < totalUrls; idx++) {
      const singleUrl = urlItems[idx];
      const prefix = totalUrls > 1 ? `[${idx + 1}/${totalUrls}] ` : '';
      const taskId = 'dl_' + Date.now() + '_' + idx + '_' + Math.random().toString(36).slice(2, 6);

      if (fetchUrlBtnText) fetchUrlBtnText.textContent = totalUrls > 1 ? `下载中 (${idx + 1}/${totalUrls})` : '下载中...';
      if (progStatus) progStatus.textContent = `${prefix}正在识别分享链接...`;
      if (progPct) progPct.textContent = '5%';
      if (progBar) progBar.style.width = '5%';

      const pollTimer = setInterval(async () => {
        try {
          const pResp = await fetch(`/api/download-url/progress?task_id=${encodeURIComponent(taskId)}`);
          if (!pResp.ok) return;
          const pData = await pResp.json();
          const pct = Math.max(5, Math.min(99, pData.percent || 5));
          if (progStatus && pData.status_text) progStatus.textContent = `${prefix}${pData.status_text}`;
          if (progPct) progPct.textContent = `${pct}%`;
          if (progBar) progBar.style.width = `${pct}%`;
        } catch (e) {}
      }, 220);

      try {
        const resp = await fetch('/api/download-url', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: singleUrl, task_id: taskId })
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          throw new Error(data.detail || '链接解析失败，请确认该链接是否为公开视频');
        }
        clearInterval(pollTimer);

        const sizeMB = data.file_size ? (data.file_size / (1024 * 1024)).toFixed(1) : '';
        const queueFileItem = {
          name: data.filename || '链接下载视频.mp4',
          size: data.file_size || 0,
          preUploadedVideoId: data.video_id,
          playablePath: data.playable_path || data.save_path || '',
          folderPath: data.downloads_dir || '',
          statusClass: 'waiting',
          statusText: `🔗 已下载${sizeMB ? ` (${sizeMB} MB)` : ''} · 等待拆解`
        };
        state.selectedFiles.push(queueFileItem);
        lastAddedName = queueFileItem.name;
        successCount += 1;
        queueContainer.style.display = 'block';
        renderQueue();
        resetBtn.style.display = 'block';
      } catch (itemErr) {
        clearInterval(pollTimer);
        failedItems.push({ url: singleUrl, reason: itemErr.message || '解析失败' });
      }
    }

    if (successCount > 0) {
      if (progStatus) progStatus.textContent = totalUrls > 1 ? `✅ 批量下载完成（成功 ${successCount}/${totalUrls}）` : '✅ 无水印视频下载完成！';
      if (progPct) progPct.textContent = '100%';
      if (progBar) progBar.style.width = '100%';
      if (failedItems.length === 0) {
        videoUrlInput.value = '';
        autoResizeUrlInput();
      } else {
        videoUrlInput.value = failedItems.map(f => f.url).join('\n');
        autoResizeUrlInput();
      }
      fetchStorageSummary();
      if (totalUrls === 1) {
        showToast(`✅ 已成功下载《${lastAddedName}》，可直接悬停「播放视频」预览，或点击左侧「开始处理」拆解分镜！`);
      } else if (failedItems.length === 0) {
        showToast(`✅ 批量解析完成！已导入 ${successCount} 个视频到处理队列`);
      } else {
        showToast(`⚠️ 已导入 ${successCount}/${totalUrls} 个视频，失败链接已保留在输入框`);
      }
      setTimeout(() => {
        if (progBox) progBox.style.display = 'none';
      }, 1200);
    } else {
      if (progBox) progBox.style.display = 'none';
      const firstErr = failedItems[0] ? failedItems[0].reason : '视频链接解析失败';
      showAppAlert(firstErr);
    }
  } finally {
    fetchUrlBtn.disabled = false;
    if (fetchUrlBtnText) fetchUrlBtnText.textContent = '解析导入';
  }
}

if (fetchUrlBtn) {
  fetchUrlBtn.addEventListener('click', handleFetchVideoFromUrl);
}
if (videoUrlInput) {
  videoUrlInput.addEventListener('input', autoResizeUrlInput);
  videoUrlInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleFetchVideoFromUrl();
    }
  });
}

let _miniVideoPinned = false;
let _miniVideoCurrentPath = '';
let _miniVideoAnchor = null;

function _positionMiniVideoPopover(anchorEl) {
  const popover = document.getElementById('miniVideoPopover');
  if (!popover || !anchorEl) return;
  const rect = anchorEl.getBoundingClientRect();
  const popRect = popover.getBoundingClientRect();
  const popW = popRect.width || 220;
  const popH = popRect.height || 300;
  const margin = 10;

  // Prefer placing to the left of the button so it doesn't cover the button itself
  let left = rect.left - popW - margin;
  if (left < 12) {
    left = Math.min(window.innerWidth - popW - 12, rect.right + margin);
  }
  // Vertically center relative to the button, clamped to viewport
  let top = rect.top + (rect.height / 2) - (popH / 2);
  if (top + popH > window.innerHeight - 12) {
    top = window.innerHeight - popH - 12;
  }
  if (top < 12) top = 12;

  popover.style.left = `${Math.round(left)}px`;
  popover.style.top = `${Math.round(top)}px`;
}

function showMiniVideoPopover(anchorEl, videoPath, pin = false) {
  if (!videoPath) return;
  const popover = document.getElementById('miniVideoPopover');
  const video = document.getElementById('miniVideoElement');
  if (!popover || !video) return;

  // If clicking the same button while already pinned, toggle it closed
  if (pin && _miniVideoPinned && _miniVideoCurrentPath === videoPath && popover.style.display !== 'none') {
    closeMiniVideoPopover(true);
    return;
  }

  // If another video is already pinned and this is just a hover, ignore hover
  if (!pin && _miniVideoPinned) return;

  _miniVideoAnchor = anchorEl;
  const mediaUrl = `/api/media?path=${encodeURIComponent(videoPath)}`;
  if (_miniVideoCurrentPath !== videoPath || !video.getAttribute('src')) {
    _miniVideoCurrentPath = videoPath;
    video.src = mediaUrl;
  }

  if (pin) {
    _miniVideoPinned = true;
    popover.classList.add('is-pinned');
    video.controls = true;
  } else {
    popover.classList.remove('is-pinned');
    video.controls = false;
  }

  popover.style.display = 'block';
  _positionMiniVideoPopover(anchorEl);
  video.onloadedmetadata = () => _positionMiniVideoPopover(anchorEl);
  setTimeout(() => _positionMiniVideoPopover(anchorEl), 30);
  video.play().catch(() => {});
}

function closeMiniVideoPopover(force = false) {
  if (_miniVideoPinned && !force) return;
  const popover = document.getElementById('miniVideoPopover');
  const video = document.getElementById('miniVideoElement');
  _miniVideoPinned = false;
  _miniVideoAnchor = null;
  if (popover) {
    popover.classList.remove('is-pinned');
    popover.style.display = 'none';
  }
  if (video) {
    video.pause();
  }
}

document.addEventListener('mousedown', (e) => {
  if (!_miniVideoPinned) return;
  const popover = document.getElementById('miniVideoPopover');
  if (!popover || popover.style.display === 'none') return;
  if (popover.contains(e.target)) return;
  if (_miniVideoAnchor && _miniVideoAnchor.contains(e.target)) return;
  closeMiniVideoPopover(true);
});

function renderQueue() {
  queueList.innerHTML = '';
  state.selectedFiles.forEach((file, idx) => {
    const div = document.createElement('div');
    div.className = 'file-item has-progress fade-in';
    const hasPlayable = Boolean(file.playablePath);
    const hasFolder = Boolean(file.folderPath);
    const pct = typeof file.progressPct === 'number' ? file.progressPct : 0;
    const showProg = Boolean(file.showProgress);
    const stageText = file.progressMessage || file.statusText || '';
    const fillClass = file.statusClass === 'completed'
      ? 'queue-progress-fill is-completed'
      : (file.statusClass === 'error' ? 'queue-progress-fill is-error' : 'queue-progress-fill');
    div.innerHTML = `
      <div class="file-item-top">
        <div class="name">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>
          ${escapeHtml(file.name)}
        </div>
        <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
          <span class="status-badge ${file.statusClass}" id="queue-status-${idx}">${escapeHtml(file.statusText || '')}</span>
          <button id="play-video-${idx}" class="secondary-btn" style="display: ${hasPlayable ? 'inline-flex' : 'none'}; padding: 4px 9px; font-size: 11px; background: var(--accent-soft); color: var(--text-main); border-color: var(--accent-border);" title="悬停小窗预览，点击固定小窗播放">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" stroke="none"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
            <span>播放视频</span>
          </button>
          <button id="open-workbench-${idx}" class="workbench-btn" style="display: none;" title="在新独立窗口中打开分镜工作台">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M17 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/></svg>
            <span>分镜工作台</span>
          </button>
          <button id="open-folder-${idx}" class="secondary-btn" style="display: ${hasFolder ? 'inline-flex' : 'none'}; padding: 4px 8px; font-size: 11px;">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>
            <span>打开文件夹</span>
          </button>
          <button id="remove-queue-${idx}" class="secondary-btn queue-remove-btn" type="button" style="display: ${state.isProcessing ? 'none' : 'inline-flex'}; padding: 4px 7px; font-size: 11px;" title="从待处理队列移除">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
          </button>
        </div>
      </div>
      <div class="queue-progress-wrap" id="queue-progress-wrap-${idx}" style="display: ${showProg ? 'flex' : 'none'};">
        <div class="queue-progress-meta">
          <span class="queue-progress-msg" id="queue-progress-msg-${idx}">${escapeHtml(stageText)}</span>
          <span class="queue-progress-pct" id="queue-progress-pct-${idx}">${pct}%</span>
        </div>
        <div class="queue-progress-track">
          <div class="${fillClass}" id="queue-progress-bar-${idx}" style="width: ${pct}%;"></div>
        </div>
      </div>
    `;
    queueList.appendChild(div);

    if (hasPlayable) {
      const playBtn = document.getElementById(`play-video-${idx}`);
      if (playBtn) {
        playBtn.onmouseenter = () => showMiniVideoPopover(playBtn, file.playablePath, false);
        playBtn.onmouseleave = () => closeMiniVideoPopover(false);
        playBtn.onclick = (e) => {
          e.stopPropagation();
          showMiniVideoPopover(playBtn, file.playablePath, true);
        };
      }
    }
    if (hasFolder) {
      const folderBtn = document.getElementById(`open-folder-${idx}`);
      if (folderBtn) {
        folderBtn.onclick = () => openPath(file.folderPath);
      }
    }
    const removeBtn = document.getElementById(`remove-queue-${idx}`);
    if (removeBtn) {
      removeBtn.onclick = (e) => {
        e.stopPropagation();
        removeQueueItem(idx);
      };
    }
  });
}

async function removeQueueItem(idx) {
  if (state.isProcessing) {
    showToast('正在拆解处理中，请先停止任务后再移除');
    return;
  }
  if (idx < 0 || idx >= state.selectedFiles.length) return;
  const removed = state.selectedFiles[idx];
  if (typeof closeMiniVideoPopover === 'function') {
    closeMiniVideoPopover(true);
  }
  state.selectedFiles.splice(idx, 1);
  if (state.selectedFiles.length === 0) {
    queueContainer.style.display = 'none';
    queueList.innerHTML = '';
    if (fileInput) fileInput.value = '';
    if (resetBtn) resetBtn.style.display = 'none';
  } else {
    renderQueue();
  }
  if (removed && removed.preUploadedVideoId) {
    try {
      await fetch('/api/pending-downloads/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ video_id: removed.preUploadedVideoId })
      });
      if (typeof fetchStorageSummary === 'function') fetchStorageSummary();
    } catch (e) {}
  }
  showToast(`已从队列移除：${removed ? removed.name : '视频'}`);
}

function updateQueueItem(idx, statusClass, text, pct = null, stageMsg = null) {
  const item = state.selectedFiles[idx];
  if (item) {
    item.statusClass = statusClass;
    item.statusText = text;
    if (pct !== null && !Number.isNaN(Number(pct))) {
      item.progressPct = Math.max(0, Math.min(100, Math.round(Number(pct))));
      item.showProgress = true;
    }
    if (stageMsg !== null) {
      item.progressMessage = stageMsg;
    }
  }
  const badge = document.getElementById(`queue-status-${idx}`);
  if (badge) {
    badge.className = `status-badge ${statusClass}`;
    badge.textContent = text;
  }
  const wrap = document.getElementById(`queue-progress-wrap-${idx}`);
  if (wrap && (pct !== null || stageMsg !== null)) {
    wrap.style.display = 'flex';
  }
  if (pct !== null && !Number.isNaN(Number(pct))) {
    const safePct = Math.max(0, Math.min(100, Math.round(Number(pct))));
    const bar = document.getElementById(`queue-progress-bar-${idx}`);
    const pctEl = document.getElementById(`queue-progress-pct-${idx}`);
    if (bar) {
      bar.style.width = `${safePct}%`;
      bar.className = statusClass === 'completed'
        ? 'queue-progress-fill is-completed'
        : (statusClass === 'error' ? 'queue-progress-fill is-error' : 'queue-progress-fill');
    }
    if (pctEl) {
      pctEl.textContent = `${safePct}%`;
    }
  }
  if (stageMsg !== null) {
    const msgEl = document.getElementById(`queue-progress-msg-${idx}`);
    if (msgEl) {
      msgEl.textContent = stageMsg;
    }
  }
}

function showOpenFolder(idx, path) {
  const btn = document.getElementById(`open-folder-${idx}`);
  if (btn && path) {
    btn.style.display = 'inline-flex';
    btn.onclick = () => openPath(path);
  }
}

function showWorkbenchBtn(idx, jobId, videoName = '') {
  const btn = document.getElementById(`open-workbench-${idx}`);
  if (btn && jobId) {
    btn.style.display = 'inline-flex';
    btn.onclick = () => openWorkbenchInWindow(jobId, videoName || '');
  }
}

// Reset / Abort
resetBtn.addEventListener('click', () => {
  if (state.isProcessing) {
    state.stopRequested = true;
    resetBtn.disabled = true;
    resetBtn.textContent = '正在中止...';
    if (state.activeJobId) {
      fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: 'POST' }).catch(() => {});
    }
    if (state.polling) {
      clearInterval(state.polling);
      state.polling = null;
    }
    if (typeof state._abortReject === 'function') {
      state._abortReject(new Error("已中止"));
      state._abortReject = null;
    }
  } else {
    state.selectedFiles = [];
    queueContainer.style.display = 'none';
    resetBtn.style.display = 'none';
    queueList.innerHTML = '';
    fileInput.value = '';
    fetch('/api/pending-downloads/clear', { method: 'POST' }).catch(() => {});
  }
});

async function loadPendingDownloads() {
  try {
    const resp = await fetch('/api/pending-downloads');
    if (!resp.ok) return;
    const data = await resp.json();
    const items = data.items || [];
    if (items.length > 0 && state.selectedFiles.length === 0) {
      items.forEach(item => {
        const sizeMB = item.file_size ? (item.file_size / (1024 * 1024)).toFixed(1) : '';
        state.selectedFiles.push({
          name: item.filename || '链接下载视频.mp4',
          size: item.file_size || 0,
          preUploadedVideoId: item.video_id,
          playablePath: item.playable_path || item.save_path || '',
          folderPath: item.downloads_dir || '',
          statusClass: 'waiting',
          statusText: `🔗 已下载${sizeMB ? ` (${sizeMB} MB)` : ''} · 等待拆解`
        });
      });
      queueContainer.style.display = 'block';
      renderQueue();
      resetBtn.style.display = 'block';
    }
  } catch (e) {}
}
loadPendingDownloads();

// Processing Logic
startBtn.addEventListener('click', async () => {
  const pendingFiles = state.selectedFiles.filter(f => f.statusClass !== 'completed' && f.statusClass !== 'error');
  if (pendingFiles.length === 0) return showAppAlert('没有需要处理的文件！');
  if (state.isProcessing) return;

  state.isProcessing = true;
  state.stopRequested = false;

  startBtn.disabled = true;
  startBtn.textContent = '处理中...';
  resetBtn.textContent = '中止任务';
  resetBtn.style.display = 'block';

  try {
    const isMerge = mergeReports.checked;
    
    // Sensitivity mapping
    const sens = parseFloat(sensitivityPreset.value);
    let threshold = 27;
    let minSceneLen = 0.5;
    if (sens <= 0.1) {
      threshold = 15;
      minSceneLen = 0.2;
    } else if (sens >= 0.5) {
      threshold = 40;
      minSceneLen = 0.8;
    }

    const reqPayload = {
      gif_height: parseInt(maxWidth.value) || 480,
      gif_fps: parseInt(fps.value) || 10,
      threshold: threshold,
      min_scene_len: minSceneLen,
      enable_asr: enableAsr.checked,
      asr_prompt: "",
      asr_model: asrModelSelect ? asrModelSelect.value : "qwen3_asr",
      ocr_mode: ocrModeSelect ? ocrModeSelect.value : "phonetic",
      detector_type: 'ffmpeg',
      output_root: outputRoot.value.trim() === '视频同级目录' ? '' : outputRoot.value.trim(),
      merge_reports: isMerge,
      videos: []
    };

    // Step 1: Upload files (or reuse pre-downloaded URL video_id)
    for (let i = 0; i < state.selectedFiles.length; i++) {
      if (state.stopRequested) throw new Error("已中止");
      const file = state.selectedFiles[i];
      if (file.statusClass === 'completed' || file.statusClass === 'error') continue;

      if (file.preUploadedVideoId) {
        reqPayload.videos.push({
          video_id: file.preUploadedVideoId,
          video_filename: file.name,
          original_index: i
        });
        updateQueueItem(i, 'processing', '已就绪 1%', 1, '🚀 视频已就位，马上喊 AI 起床干活...');
        continue;
      }

      updateQueueItem(i, 'processing', '搬运中 0%', 0, '📦 正在把视频搬进剪辑室...');
      const formData = new FormData();
      formData.append("file", file);
      
      const uploadResp = await fetch(`/api/upload?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        body: file,
      });

      if (!uploadResp.ok) {
        updateQueueItem(i, 'error', '上传翻车', null, '⚠️ 视频搬运失败，请重试一下');
        throw new Error('上传失败');
      }
      
      const videoId = (await uploadResp.json()).video_id;
      reqPayload.videos.push({
        video_id: videoId,
        video_filename: file.name,
        original_index: i
      });
      updateQueueItem(i, 'processing', '已就位 2%', 2, '🎬 食材上桌，准备起锅拆镜...');
    }

    if (reqPayload.videos.length === 0) throw new Error("没有成功上传的文件");

    // Step 2: Start Job
    const processResp = await fetch('/api/process', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(reqPayload)
    });

    if (!processResp.ok) throw new Error((await processResp.json()).detail || '任务创建失败');
    state.activeJobId = (await processResp.json()).job_id;

    // Step 3: Poll (uses both setInterval & Web Worker heartbeat so minimizing never freezes updates)
    await new Promise((resolve, reject) => {
      state._abortReject = reject;
      let _pollTickBusy = false;
      const pollOnce = async () => {
        if (_pollTickBusy) return;
        _pollTickBusy = true;
        try {
          if (state.stopRequested) {
            clearInterval(state.polling);
            state.polling = null;
            state._activePollOnce = null;
            state._abortReject = null;
            reject(new Error("已中止"));
            return;
          }

          const resp = await fetch(`/api/jobs/${state.activeJobId}`);
          if (!resp.ok) return;
          const data = await resp.json();

          const rawPct = Math.max(0, Math.min(100, Math.round(Number(data.progress ?? 0))));
          const stageMsg = data.progress_message || data.message || '🚀 正在全力拆解视频中...';
          const curVideoIdx = Number(data.current_video_index ?? 0);

          reqPayload.videos.forEach((v, bIdx) => {
            if (reqPayload.videos.length > 1) {
              if (bIdx < curVideoIdx) {
                updateQueueItem(v.original_index, 'completed', '100% 完成', 100, '✅ 这条搞定啦，随时进工作台开看！');
              } else if (bIdx === curVideoIdx) {
                updateQueueItem(v.original_index, 'processing', `进行中 ${rawPct}%`, rawPct, stageMsg);
              } else {
                updateQueueItem(v.original_index, 'waiting', '候场中', 0, '☕ 正在队列候场，上一条搞定立刻开冲...');
              }
            } else {
              updateQueueItem(v.original_index, 'processing', `进行中 ${rawPct}%`, rawPct, stageMsg);
            }
          });

          if (data.status === 'completed') {
            clearInterval(state.polling);
            state.polling = null;
            state._activePollOnce = null;
            state._abortReject = null;
            const videoJobs = data.video_jobs || {};
            const doneIndices = new Set(reqPayload.videos.map(v => v.original_index));
            const completedJobIds = new Set(
              Object.values(videoJobs || {}).filter(Boolean)
            );
            if (state.activeJobId) completedJobIds.add(state.activeJobId);

            // Remove finished items from the upper queue so they move cleanly into history below
            state.selectedFiles = state.selectedFiles.filter((_, idx) => !doneIndices.has(idx));
            if (state.selectedFiles.length === 0) {
              queueContainer.style.display = 'none';
              queueList.innerHTML = '';
              fileInput.value = '';
              resetBtn.style.display = 'none';
            } else {
              renderQueue();
            }

            await fetchHistoryJobs(completedJobIds, true);
            showToast("🎉 分镜拆解完成，已定位到下方「历史已处理视频」");
            resolve();
          } else if (data.status === 'failed') {
            clearInterval(state.polling);
            state.polling = null;
            state._activePollOnce = null;
            state._abortReject = null;
            if (state.stopRequested || data.error === '已中止') {
              reject(new Error("已中止"));
              return;
            }
            reqPayload.videos.forEach(v => {
              updateQueueItem(v.original_index, 'error', '翻车了', null, `⚠️ ${data.message || data.error || '处理意外中断'}`);
            });
            reject(new Error(data.message || data.error || '后端处理失败'));
          }
        } catch (err) {
          console.error("Polling error:", err);
          clearInterval(state.polling);
          state.polling = null;
          state._activePollOnce = null;
          state._abortReject = null;
          reqPayload.videos.forEach(v => {
            updateQueueItem(v.original_index, 'error', '通讯失败', null, '📡 和后台失联了，请检查服务是否还在跑');
          });
          reject(new Error("通讯失败"));
        } finally {
          _pollTickBusy = false;
        }
      };
      state._activePollOnce = pollOnce;
      state.polling = setInterval(pollOnce, 750);
    });

  } catch (err) {
    if (state.polling) {
      clearInterval(state.polling);
      state.polling = null;
    }
    state._activePollOnce = null;
    state._abortReject = null;
    console.error(err);
    if (err.message === "已中止") {
      if (state.activeJobId) {
        fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: 'POST' }).catch(() => {});
        state.activeJobId = null;
      }
      // 中止后自动移除未完成的视频项，若列表为空则隐藏顶部文件列表
      state.selectedFiles = state.selectedFiles.filter(f => f.statusClass === 'completed');
      if (state.selectedFiles.length === 0) {
        queueContainer.style.display = 'none';
        queueList.innerHTML = '';
        fileInput.value = '';
      } else {
        renderQueue();
      }
      showAppAlert("已中止任务");
    } else {
      showAppAlert("处理失败: " + err.message);
    }
  } finally {
    state.isProcessing = false;
    startBtn.disabled = false;
    startBtn.textContent = '开始处理';
    resetBtn.disabled = false;
    resetBtn.textContent = '清空列表';
    if (state.selectedFiles.length === 0) {
      resetBtn.style.display = 'none';
    }
  }
});

async function openPath(path) {
  try {
    await fetch('/api/open-path', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: path })
    });
  } catch (err) {
    console.error("Failed to open path", err);
  }
}

// =========================================================
//  Visual Storyboard Workbench (可视化分镜工作台)
// =========================================================
let currentWorkbenchData = null;
let currentAllFavorites = []; // array of all favorite records from backend
const sceneSelectedTags = {}; // key: scene_index -> current selected tag
const sceneSaveDebounceTimers = {};

async function fetchFavoritesList() {
  try {
    const res = await fetch('/api/favorites');
    if (res.ok) {
      const data = await res.json();
      currentAllFavorites = data.favorites || [];
      if (favBadge) favBadge.textContent = data.count || 0;
      return data;
    }
  } catch (e) {
    console.error("Failed to fetch favorites:", e);
  }
  return { favorites: [], count: 0 };
}

function findFavItem(videoName, sceneIndex, favType) {
  return currentAllFavorites.find(f => 
    (f.source_video === videoName || (f.source_video === '视频' && videoName)) && 
    parseInt(f.scene_index) === parseInt(sceneIndex) && 
    f.fav_type === favType
  );
}

async function openWorkbenchInWindow(jobId, videoName = '') {
  if (!jobId) return;
  const title = videoName ? `🎬 分镜工作台 - ${videoName}` : '🎬 分镜工作台';
  
  // 1. Try pywebview native desktop API
  if (window.pywebview && window.pywebview.api && window.pywebview.api.open_workbench_window) {
    try {
      const res = await window.pywebview.api.open_workbench_window(jobId, title);
      if (res && (res === true || res.status === 'ok')) {
        showToast('🚀 已在新独立窗口中打开分镜工作台');
        return;
      }
    } catch (e) {
      console.warn("pywebview API open window error:", e);
    }
  }

  // 2. Try HTTP backend endpoint /api/open-workbench-window
  try {
    const resp = await fetch('/api/open-workbench-window', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, title: title })
    });
    if (resp.ok) {
      const data = await resp.json();
      if (data.opened_natively) {
        showToast('🚀 已在新独立窗口中打开分镜工作台');
        return;
      }
    }
  } catch (e) {
    console.warn("Backend open window error:", e);
  }

  // 3. Fallback to standard browser window.open
  const url = `/?job_id=${encodeURIComponent(jobId)}&standalone=1`;
  window.open(url, `wb_${jobId}`, 'width=940,height=700,menubar=no,toolbar=no,location=no,status=no');
}

function formatBytesShort(bytes) {
  const b = Number(bytes) || 0;
  if (b < 1024 * 1024) return `${Math.max(1, Math.round(b / 1024))} KB`;
  if (b < 1024 * 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(0)} MB`;
  return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

async function fetchStorageSummary() {
  if (!cleanDownloadsCacheBtn) return;
  try {
    const res = await fetch('/api/storage/summary');
    if (!res.ok) return;
    const data = await res.json();
    const dlBytes = Number(data.downloads_bytes) || 0;
    const dlFiles = Number(data.download_files) || 0;
    if (dlFiles > 0 && dlBytes > 0) {
      cleanDownloadsCacheBtn.style.display = 'inline-flex';
      cleanDownloadsCacheBtn.innerHTML = `<span>清理缓存 (${formatBytesShort(dlBytes)})</span>`;
    } else {
      cleanDownloadsCacheBtn.style.display = 'none';
    }
  } catch (e) {}
}

function getFilteredHistoryJobs() {
  const q = (historySearchQuery || '').trim().toLowerCase();
  if (!q) return historyJobsCache;
  return historyJobsCache.filter(job => {
    const hay = `${job.video_filename || ''} ${job.search_text || ''}`.toLowerCase();
    return hay.includes(q);
  });
}

function updateHistoryBatchUI() {
  if (historyBatchBar) {
    historyBatchBar.style.display = historyBatchMode ? 'flex' : 'none';
  }
  if (historyBatchToggleBtn) {
    historyBatchToggleBtn.classList.toggle('is-active', historyBatchMode);
    historyBatchToggleBtn.innerHTML = historyBatchMode ? '<span>完成管理</span>' : '<span>批量管理</span>';
  }
  const filtered = getFilteredHistoryJobs();
  const validIds = new Set(historyJobsCache.map(j => j.job_id));
  for (const id of Array.from(selectedHistoryJobIds)) {
    if (!validIds.has(id)) selectedHistoryJobIds.delete(id);
  }
  if (historyBatchCount) {
    historyBatchCount.textContent = `已选 ${selectedHistoryJobIds.size} 个`;
  }
  if (historySelectAllChk) {
    const filteredIds = filtered.map(j => j.job_id);
    historySelectAllChk.checked = filteredIds.length > 0 && filteredIds.every(id => selectedHistoryJobIds.has(id));
  }
  if (historyBatchRetagBtn) historyBatchRetagBtn.disabled = selectedHistoryJobIds.size === 0;
  if (historyBatchDeleteBtn) historyBatchDeleteBtn.disabled = selectedHistoryJobIds.size === 0;
}

async function fetchHistoryJobs(highlightJobIds = null, scrollToHistory = false) {
  if (!historyList) return;
  try {
    const res = await fetch('/api/jobs/history');
    if (res.ok) {
      const data = await res.json();
      historyJobsCache = data.jobs || [];
      renderHistoryJobs(getFilteredHistoryJobs(), highlightJobIds, scrollToHistory);
      updateHistoryBatchUI();
    }
  } catch (e) {
    console.error("Failed to fetch history jobs:", e);
  }
}

function renderHistoryJobs(jobs, highlightJobIds = null, scrollToHistory = false) {
  if (!historyList) return;
  if (historyCountTag) {
    if (historySearchQuery.trim()) {
      historyCountTag.textContent = `${jobs.length} / ${historyJobsCache.length} 个视频`;
    } else {
      historyCountTag.textContent = `${jobs.length} 个视频`;
    }
  }
  if (!jobs || jobs.length === 0) {
    const emptyMsg = historySearchQuery.trim()
      ? `没有找到包含「${escapeHtml(historySearchQuery.trim())}」的历史视频。`
      : '暂无历史处理记录。处理完成的视频会在此永久保存，方便随时打开工作台。';
    historyList.innerHTML = `
      <div style="padding: 24px 16px; text-align: center; color: var(--text-secondary); font-size: 13px; background: var(--control-bg); border-radius: var(--radius-card); border: 1px dashed var(--border-color);">
        <span>${emptyMsg}</span>
      </div>
    `;
    return;
  }

  let firstHighlightedEl = null;
  historyList.innerHTML = '';
  jobs.forEach(job => {
    const item = document.createElement('div');
    const isHighlighted = Boolean(highlightJobIds && highlightJobIds.has(job.job_id));
    const isSelected = historyBatchMode && selectedHistoryJobIds.has(job.job_id);
    item.className = `history-item${isHighlighted ? ' is-just-completed' : ''}${isSelected ? ' is-batch-selected' : ''}`;
    item.dataset.jobId = job.job_id || '';
    
    let timeDisplay = '';
    if (job.created_at) {
      try {
        const dt = new Date(job.created_at);
        timeDisplay = `${dt.getMonth() + 1}月${dt.getDate()}日 ${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`;
      } catch (e) {
        timeDisplay = '';
      }
    }
    const metaInfo = [
      `${job.scene_count || 0} 个分镜`,
      timeDisplay
    ].filter(Boolean).join(' · ');

    const checkboxHtml = historyBatchMode
      ? `<input type="checkbox" class="history-item-chk" ${isSelected ? 'checked' : ''} aria-label="选择视频">`
      : '';

    item.innerHTML = `
      ${checkboxHtml}
      <div class="history-meta">
        <div class="history-title" title="${escapeHtml(job.video_filename || '视频')}">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: var(--accent); flex-shrink: 0;"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M17 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/></svg>
          <span>${escapeHtml(job.video_filename || '视频')}</span>
        </div>
        <div class="history-desc">${metaInfo}</div>
      </div>
      <div class="history-actions">
        <button class="workbench-btn open-wb-btn" style="padding: 5px 12px; font-size: 12px;" title="在新独立窗口中打开分镜工作台">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M17 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/></svg>
          <span>分镜工作台</span>
        </button>
        <button class="secondary-btn folder-wb-btn" style="padding: 5px 8px; font-size: 12px;" title="打开该视频分镜文件夹">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>
        </button>
        <button class="secondary-btn del-wb-btn" style="padding: 5px 8px; font-size: 12px; color: #ef4444;" title="移除此历史记录">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
        </button>
      </div>
    `;

    if (historyBatchMode) {
      const chk = item.querySelector('.history-item-chk');
      const toggleSelect = () => {
        if (selectedHistoryJobIds.has(job.job_id)) {
          selectedHistoryJobIds.delete(job.job_id);
        } else {
          selectedHistoryJobIds.add(job.job_id);
        }
        if (chk) chk.checked = selectedHistoryJobIds.has(job.job_id);
        item.classList.toggle('is-batch-selected', selectedHistoryJobIds.has(job.job_id));
        updateHistoryBatchUI();
      };
      if (chk) {
        chk.addEventListener('click', (e) => e.stopPropagation());
        chk.addEventListener('change', toggleSelect);
      }
      item.addEventListener('click', (e) => {
        if (e.target.closest('button')) return;
        toggleSelect();
      });
    }

    const openBtn = item.querySelector('.open-wb-btn');
    if (openBtn) {
      openBtn.onclick = () => openWorkbenchInWindow(job.job_id, job.video_filename);
    }
    const folderBtn = item.querySelector('.folder-wb-btn');
    if (folderBtn) {
      folderBtn.onclick = () => {
        if (job.output_dir) openPath(job.output_dir);
      };
    }
    const delBtn = item.querySelector('.del-wb-btn');
    if (delBtn) {
      delBtn.onclick = async (e) => {
        e.stopPropagation();
        const fname = job.video_filename || '此视频';
        const confirmed = await showAppConfirm(`确定要删除《${fname}》的历史记录与分镜文件吗？\n（已加入爆款素材库的收藏不受任何影响）`, { confirmText: '确定删除', danger: true });
        if (!confirmed) return;
        try {
          item.style.opacity = '0.35';
          item.style.pointerEvents = 'none';
          const res = await fetch(`/api/jobs/${job.job_id}/delete`, { method: 'POST' });
          if (res.ok) {
            selectedHistoryJobIds.delete(job.job_id);
            showToast('已删除记录');
            await fetchHistoryJobs();
            fetchStorageSummary();
          } else {
            showToast('删除失败，请重试');
            item.style.opacity = '1';
            item.style.pointerEvents = 'auto';
          }
        } catch (err) {
          console.error(err);
          showToast('请求异常，请重试');
          item.style.opacity = '1';
          item.style.pointerEvents = 'auto';
        }
      };
    }

    if (isHighlighted && !firstHighlightedEl) {
      firstHighlightedEl = item;
    }
    historyList.appendChild(item);
  });

  if (scrollToHistory && viewExtractor && viewExtractor.classList.contains('active')) {
    requestAnimationFrame(() => {
      const target = firstHighlightedEl || historyContainer;
      if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ behavior: 'smooth', block: firstHighlightedEl ? 'center' : 'start' });
      }
    });
  }
}

if (historySearchInput) {
  historySearchInput.addEventListener('input', () => {
    historySearchQuery = historySearchInput.value || '';
    renderHistoryJobs(getFilteredHistoryJobs());
    updateHistoryBatchUI();
  });
}

if (historyBatchToggleBtn) {
  historyBatchToggleBtn.addEventListener('click', () => {
    historyBatchMode = !historyBatchMode;
    if (!historyBatchMode) selectedHistoryJobIds.clear();
    renderHistoryJobs(getFilteredHistoryJobs());
    updateHistoryBatchUI();
  });
}

if (historySelectAllChk) {
  historySelectAllChk.addEventListener('change', () => {
    const filtered = getFilteredHistoryJobs();
    if (historySelectAllChk.checked) {
      filtered.forEach(j => selectedHistoryJobIds.add(j.job_id));
    } else {
      filtered.forEach(j => selectedHistoryJobIds.delete(j.job_id));
    }
    renderHistoryJobs(filtered);
    updateHistoryBatchUI();
  });
}

if (historyBatchRetagBtn) {
  historyBatchRetagBtn.addEventListener('click', async () => {
    const ids = Array.from(selectedHistoryJobIds);
    if (ids.length === 0) return;
    const origText = historyBatchRetagBtn.innerHTML;
    historyBatchRetagBtn.disabled = true;
    historyBatchRetagBtn.innerHTML = `<span>正在打标 (${ids.length}个)...</span>`;
    try {
      const res = await fetch('/api/jobs/batch-auto-tag', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_ids: ids })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.detail || '批量打标失败');
      showToast(`✨ 已完成 ${data.updated_jobs || 0} 个视频（${data.updated_scenes || 0} 个分镜）的 AI 重新打标！`);
      await fetchHistoryJobs();
    } catch (e) {
      showToast(e.message || '批量打标失败');
    } finally {
      historyBatchRetagBtn.innerHTML = origText;
      updateHistoryBatchUI();
    }
  });
}

if (historyBatchDeleteBtn) {
  historyBatchDeleteBtn.addEventListener('click', async () => {
    const ids = Array.from(selectedHistoryJobIds);
    if (ids.length === 0) return;
    const confirmed = await showAppConfirm(`确定要批量删除选中的 ${ids.length} 个历史视频及其分镜文件吗？\n（已加入爆款素材库的收藏不受影响）`, { confirmText: `删除 ${ids.length} 个`, danger: true });
    if (!confirmed) return;
    historyBatchDeleteBtn.disabled = true;
    try {
      const res = await fetch('/api/jobs/batch-delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_ids: ids })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.detail || '批量删除失败');
      selectedHistoryJobIds.clear();
      showToast(`🗑️ 已批量删除 ${data.deleted || ids.length} 个历史视频`);
      await fetchHistoryJobs();
      fetchStorageSummary();
    } catch (e) {
      showToast(e.message || '批量删除失败');
    } finally {
      updateHistoryBatchUI();
    }
  });
}

if (cleanDownloadsCacheBtn) {
  cleanDownloadsCacheBtn.addEventListener('click', async () => {
    const confirmed = await showAppConfirm('确定清理 data/downloads 里的链接原始下载缓存吗？\n（已处理生成的分镜视频、工作台与灵感库均不受任何影响）', { confirmText: '确定清理', danger: false });
    if (!confirmed) return;
    cleanDownloadsCacheBtn.disabled = true;
    try {
      const res = await fetch('/api/storage/cleanup-downloads', { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.detail || '清理失败');
      showToast(`🧹 已清理 ${data.removed_files || 0} 个缓存文件，释放 ${formatBytesShort(data.freed_bytes || 0)}`);
      fetchStorageSummary();
    } catch (e) {
      showToast(e.message || '清理失败');
    } finally {
      cleanDownloadsCacheBtn.disabled = false;
    }
  });
}

async function openWorkbench(jobId) {
  switchView('workbench');
  wbContentList.innerHTML = `
    <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 80px 20px; color: var(--text-secondary); gap: 12px;">
      <div style="width: 24px; height: 24px; border: 3px solid var(--border-color); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.8s linear infinite;"></div>
      <span style="font-size: 13px;">正在加载分镜数据...</span>
    </div>
  `;

  try {
    await fetchFavoritesList();
    const res = await fetch(`/api/jobs/${jobId}/workbench`);
    if (!res.ok) throw new Error('未能获取分镜工作台数据');
    const data = await res.json();
    currentWorkbenchData = data;
    renderWorkbench(data);
  } catch (err) {
    console.error(err);
    wbContentList.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">⚠️</div>
        <h3>加载工作台失败</h3>
        <p>${escapeHtml(err.message)}</p>
      </div>
    `;
  }
}

// =========================================================
//  Style A Minimalist Line Icons (Apple SF / Lucide SVG)
// =========================================================
const UI_ICONS = {
  check: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`,
  hook: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>`,
  zap: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`,
  sparkles: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>`,
  bag: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z"/><path d="M3 6h18"/><path d="M16 10a4 4 0 0 1-8 0"/></svg>`,
  film: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M17 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/></svg>`,
  image: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/></svg>`,
  star: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`,
  bookmark: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>`,
  quote: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`,
  merge: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3v3a2 2 0 0 1-2 2H3"/><path d="M21 8h-3a2 2 0 0 1-2-2V3"/><path d="M3 16h3a2 2 0 0 1 2 2v3"/><path d="M16 21v-3a2 2 0 0 1 2-2h3"/></svg>`,
  trash: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>`,
  copy: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`,
  doc: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>`,
  clock: `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
  mic: `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>`
};

function renderCategoryTagInner(tagStr) {
  const raw = (tagStr || '精选灵感').trim();
  const cleanLabel = raw.replace(/^[^\u4e00-\u9fa5a-zA-Z0-9]+\s*/, '') || raw;
  let iconSvg = UI_ICONS.star;
  if (cleanLabel.includes('钩子')) iconSvg = UI_ICONS.hook;
  else if (cleanLabel.includes('痛点')) iconSvg = UI_ICONS.zap;
  else if (cleanLabel.includes('效果')) iconSvg = UI_ICONS.sparkles;
  else if (cleanLabel.includes('促单') || cleanLabel.includes('转化')) iconSvg = UI_ICONS.bag;
  else if (cleanLabel.includes('趣味') || cleanLabel.includes('情节')) iconSvg = UI_ICONS.film;
  else if (cleanLabel.includes('文案')) iconSvg = UI_ICONS.doc;
  else if (cleanLabel.includes('出镜') || cleanLabel.includes('特写') || cleanLabel.includes('展示') || cleanLabel.includes('质地') || cleanLabel.includes('试用') || cleanLabel.includes('对比') || cleanLabel.includes('背书') || cleanLabel.includes('科研')) iconSvg = UI_ICONS.image;
  return `${iconSvg}<span>${escapeHtml(cleanLabel)}</span>`;
}

function renderMultipleTagChips(tagsStr) {
  const parts = (tagsStr || '精选灵感').split(',').map(s => s.trim()).filter(Boolean);
  if (parts.length === 0) parts.push('精选灵感');
  return parts.map(t => `<span class="tag-chip" style="display: inline-flex; align-items: center; gap: 4px;">${renderCategoryTagInner(t)}</span>`).join('');
}

let currentPresetTags = [
  { tag: '需求', category: 'script', prompt: '01 需求：用户大白话需求', builtin: true },
  { tag: '人群', category: 'script', prompt: '02 人群：精准圈定人群标签', builtin: true },
  { tag: '痛点', category: 'script', prompt: '05 痛点：扎心痛点金句或肌肤焦虑', builtin: true },
  { tag: '场景', category: 'script', prompt: '06 场景：具体生活使用切片', builtin: true },
  { tag: '品类PK', category: 'script', prompt: '07 品类PK：跨代淘汰/跨品类替代/划清界限', builtin: true },
  { tag: 'USP', category: 'script', prompt: '08 USP：硬核成分科技 + 傻瓜化用法 + 价格机制', builtin: true },
  { tag: '权威背书', category: 'script', prompt: '09 权威背书：大品牌信赖、明星同款/代言人、特证报告', builtin: true },
  { tag: '情绪', category: 'script', prompt: '14 情绪：反向凡尔赛、假缺点反转、马后炮骂醒', builtin: true },
  { tag: '同框', category: 'visual', prompt: '10 同框：梳妆台大牌同框、明星同框或后台造型', builtin: true },
  { tag: '超级效果', category: 'visual', prompt: '11 超级效果：素颜水光紧致脸蛋特写或前后对比', builtin: true },
  { tag: '符号动作', category: 'visual', prompt: '12 符号动作：滴管上脸、刮痧板提拉、滚珠打圈、扇形铺开', builtin: true },
  { tag: '实验', category: 'visual', prompt: '13 实验：滴管滴油珠、流动质地微距或乳化对比实验', builtin: true },
  { tag: '特征', category: 'visual', prompt: '04 特征：高价红圈截图、金币特效、梗图或礼盒堆头', builtin: true },
  { tag: '类型', category: 'visual', prompt: '03 类型：真人口播讲解、达人居家实测或多人剧情', builtin: true }
];

async function fetchPresetTags() {
  try {
    const res = await fetch('/api/tags/presets');
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data.tags) && data.tags.length > 0) {
        currentPresetTags = data.tags;
      }
    }
  } catch (e) {
    console.warn('Failed to fetch preset tags:', e);
  }
  renderSidebarPresetFilterPills();
  return currentPresetTags;
}

function renderSidebarPresetFilterPills() {
  if (!favCategoryFilters) return;
  const activeTag = state.activeFavTag || '全部';
  const allBtnHtml = `
    <button class="filter-pill ${activeTag === '全部' ? 'active' : ''}" data-tag="全部">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/></svg>
      <span>全部灵感</span>
    </button>
  `;
  const tagBtnsHtml = currentPresetTags.map(item => {
    const t = item.tag;
    const isAct = activeTag === t;
    return `
      <button class="filter-pill ${isAct ? 'active' : ''}" data-tag="${escapeHtml(t)}">
        ${renderCategoryTagInner(t)}
      </button>
    `;
  }).join('');

  favCategoryFilters.innerHTML = allBtnHtml + tagBtnsHtml;
  const pills = favCategoryFilters.querySelectorAll('.filter-pill');
  pills.forEach(pill => {
    pill.addEventListener('click', () => {
      pills.forEach(p => p.classList.remove('active'));
      pill.classList.add('active');
      state.activeFavTag = pill.getAttribute('data-tag') || '全部';
      loadFavorites();
    });
  });
}

function _isHook3sScene(scene) {
  return scene && Number(scene.start || 0) < 3.0;
}

function copyWorkbenchHook3sText() {
  const scenes = (currentWorkbenchData && currentWorkbenchData.scenes) || [];
  const hookScenes = scenes.filter(_isHook3sScene);
  const texts = hookScenes.map(s => {
    const el = document.getElementById(`scene-text-${s.index}`);
    return (el ? el.value : (s.golden_quote || s.text || '')).trim();
  }).filter(Boolean);
  if (texts.length === 0) {
    showToast('前 3 秒镜头暂无口播台词');
    return;
  }
  copyToClipboard(texts.join(' '), '⚡ 已复制黄金前 3 秒钩子文案！');
}

function _getTagStageClass(tag) {
  const s = String(tag || '');
  if (/情绪|痛点|品类PK|需求|人群/.test(s)) return 'is-stage-hook';
  if (/USP|权威背书|同框|特征/.test(s)) return 'is-stage-sell';
  if (/超级效果|符号动作|实验|场景|类型/.test(s)) return 'is-stage-proof';
  return 'is-stage-sell';
}

function _renderWorkbenchFormulaBanner(jobData) {
  const banner = document.getElementById('wbFormulaBanner');
  const textEl = document.getElementById('wbFormulaText');
  if (!banner || !textEl) return;
  const formula = jobData && jobData.script_analysis && jobData.script_analysis.formula;
  if (formula) {
    textEl.textContent = _cleanAnalysisFieldText(formula);
    banner.style.display = 'flex';
  } else {
    banner.style.display = 'none';
  }
}

function renderWorkbenchTagFilters(scenes) {
  _renderWorkbenchFormulaBanner(currentWorkbenchData);
  renderWorkbenchTimeline(scenes);
  if (!wbTagFilterBar) return;
  if (!scenes || scenes.length === 0) {
    wbTagFilterBar.style.display = 'none';
    return;
  }
  const counts = new Map();
  let untaggedCount = 0;
  let hook3sCount = 0;
  scenes.forEach(s => {
    if (_isHook3sScene(s)) hook3sCount += 1;
    const raw = (s.tags !== undefined && s.tags !== null) ? s.tags : (sceneSelectedTags[s.index] || '');
    const list = raw.split(',').map(x => x.trim()).filter(Boolean);
    if (list.length === 0) {
      untaggedCount += 1;
    } else {
      list.forEach(t => counts.set(t, (counts.get(t) || 0) + 1));
    }
  });

  if (counts.size === 0 && hook3sCount === 0) {
    wbTagFilterBar.style.display = 'none';
    wbActiveTagFilter = '全部';
    return;
  }

  if (
    wbActiveTagFilter !== '全部'
    && wbActiveTagFilter !== '__untagged__'
    && wbActiveTagFilter !== '__hook3s__'
    && !counts.has(wbActiveTagFilter)
  ) {
    wbActiveTagFilter = '全部';
  }
  if (wbActiveTagFilter === '__hook3s__' && hook3sCount === 0) {
    wbActiveTagFilter = '全部';
  }

  const sortedTags = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  const pillsHtml = [
    `<button type="button" class="wb-filter-pill ${wbActiveTagFilter === '全部' ? 'active' : ''}" data-wb-tag="全部">全部 (${scenes.length})</button>`,
    hook3sCount > 0 ? `<button type="button" class="wb-filter-pill is-hook-pill ${wbActiveTagFilter === '__hook3s__' ? 'active' : ''}" data-wb-tag="__hook3s__">⚡ 黄金前3秒 (${hook3sCount})</button>` : '',
    ...sortedTags.map(([tag, cnt]) => `<button type="button" class="wb-filter-pill ${wbActiveTagFilter === tag ? 'active' : ''}" data-wb-tag="${escapeHtml(tag)}">${escapeHtml(tag)} (${cnt})</button>`),
    (counts.size > 0 && untaggedCount > 0) ? `<button type="button" class="wb-filter-pill ${wbActiveTagFilter === '__untagged__' ? 'active' : ''}" data-wb-tag="__untagged__">无标签 (${untaggedCount})</button>` : ''
  ].filter(Boolean).join('');

  wbTagFilterBar.innerHTML = `<span class="wb-filter-label">筛选：</span>${pillsHtml}`;
  wbTagFilterBar.style.display = 'flex';

  wbTagFilterBar.querySelectorAll('.wb-filter-pill').forEach(btn => {
    btn.addEventListener('click', () => {
      wbTimelineFilter = null;
      wbActiveTagFilter = btn.dataset.wbTag || '全部';
      wbTagFilterBar.querySelectorAll('.wb-filter-pill').forEach(b => b.classList.toggle('active', b === btn));
      _syncWorkbenchTimelineFilterUI();
      applyWorkbenchTagFilter();
    });
  });
}

// =========================================================================
// Workbench Cut-Density / Shot-Rhythm Timeline (100% Factual, 0ms Local)
// =========================================================================
const WB_TIMELINE_COLLAPSED_KEY = 'scenegif_wb_timeline_collapsed';
let wbTimelineFilter = null; // null | { type: 'speed', speed: 'fast'|'normal'|'long', label }
let _wbTimelineCollapsed = (() => {
  try {
    return localStorage.getItem(WB_TIMELINE_COLLAPSED_KEY) === '1';
  } catch (e) {
    return false;
  }
})();

function _wbFmtClock(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

function _syncWorkbenchTimelineFilterUI() {
  const panel = document.getElementById('wbTimelinePanel');
  if (!panel) return;
  const badge = document.getElementById('wbTlActiveBadge');
  const resetBtn = document.getElementById('wbTlResetBtn');

  if (wbTimelineFilter) {
    if (badge) {
      badge.textContent = `已筛选：${wbTimelineFilter.label}`;
      badge.style.display = 'inline-block';
    }
    if (resetBtn) resetBtn.style.display = 'inline-block';
  } else {
    if (badge) badge.style.display = 'none';
    if (resetBtn) resetBtn.style.display = 'none';
  }

  const activeSpeed = (wbTimelineFilter && wbTimelineFilter.type === 'speed') ? wbTimelineFilter.speed : null;
  panel.querySelectorAll('.wb-tl-speed-btn').forEach(btn => {
    btn.classList.toggle('is-active', activeSpeed === btn.dataset.speed);
  });
  panel.querySelectorAll('.wb-tl-cut-cell').forEach(cell => {
    if (!wbTimelineFilter) {
      cell.classList.remove('is-dimmed');
    } else if (wbTimelineFilter.type === 'speed') {
      cell.classList.toggle('is-dimmed', cell.dataset.speed !== wbTimelineFilter.speed);
    }
  });
}

function _jumpToWorkbenchSceneCard(sceneIdx) {
  if (!wbContentList) return;
  const card = wbContentList.querySelector(`.scene-card[data-scene-index="${sceneIdx}"]`);
  if (!card) return;
  if (card.style.display === 'none') {
    wbTimelineFilter = null;
    wbActiveTagFilter = '全部';
    if (wbTagFilterBar) {
      wbTagFilterBar.querySelectorAll('.wb-filter-pill').forEach(b => b.classList.toggle('active', b.dataset.wbTag === '全部'));
    }
    _syncWorkbenchTimelineFilterUI();
    applyWorkbenchTagFilter();
  }
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
  card.classList.remove('wb-scene-flash');
  void card.offsetWidth;
  card.classList.add('wb-scene-flash');
  setTimeout(() => card.classList.remove('wb-scene-flash'), 1450);
}

function renderWorkbenchTimeline(scenes) {
  const panel = document.getElementById('wbTimelinePanel');
  if (!panel) return;
  if (!scenes || scenes.length < 2) {
    panel.style.display = 'none';
    return;
  }

  const body = document.getElementById('wbTlBody');
  const collapseBtn = document.getElementById('wbTlCollapseBtn');
  const summaryEl = document.getElementById('wbTlSummary');
  const cutsBar = document.getElementById('wbTlCutsBar');
  const hoverReadout = document.getElementById('wbTlHoverReadout');
  const resetBtn = document.getElementById('wbTlResetBtn');

  panel.style.display = 'block';
  if (body) body.style.display = _wbTimelineCollapsed ? 'none' : 'flex';
  if (collapseBtn) {
    collapseBtn.textContent = _wbTimelineCollapsed ? '展开 ▾' : '收起 ▴';
    collapseBtn.onclick = () => {
      _wbTimelineCollapsed = !_wbTimelineCollapsed;
      try { localStorage.setItem(WB_TIMELINE_COLLAPSED_KEY, _wbTimelineCollapsed ? '1' : '0'); } catch (e) {}
      if (body) body.style.display = _wbTimelineCollapsed ? 'none' : 'flex';
      collapseBtn.textContent = _wbTimelineCollapsed ? '展开 ▾' : '收起 ▴';
    };
  }

  const durs = scenes.map(s => Math.max(0.1, Number(s.duration) || 0.5));
  const totalDur = Math.max(0.5, Number(scenes[scenes.length - 1].end) || durs.reduce((a, b) => a + b, 0));
  const sortedDurs = [...durs].sort((a, b) => a - b);
  const medianDur = sortedDurs[Math.floor(sortedDurs.length / 2)] || 0;
  const fastCount = durs.filter(d => d < 2.5).length;
  const longCount = durs.filter(d => d >= 10.0).length;

  if (summaryEl) {
    const longPart = longCount > 0 ? ` · 长镜 ${longCount} 段` : '';
    summaryEl.textContent = `总长 ${_wbFmtClock(totalDur)} · ${scenes.length} 镜 · 中位 ${medianDur.toFixed(1)}s · 快切 ${fastCount} 镜${longPart}`;
  }

  const sumCutDur = Math.max(0.5, durs.reduce((a, b) => a + b, 0));
  if (cutsBar) {
    cutsBar.innerHTML = scenes.map((s, i) => {
      const d = durs[i];
      const wPct = Math.max(0.65, (d / sumCutDur) * 100);
      const speed = d >= 10.0 ? 'long' : (d < 2.5 ? 'fast' : 'normal');
      const color = speed === 'long' ? '#fb7185' : (speed === 'fast' ? '#4f8df9' : '#10b981');
      const speedLabel = speed === 'long' ? '长镜头' : (speed === 'fast' ? '快切' : '常规');
      const sNum = String(s.index).padStart(2, '0');
      return `<button type="button" class="wb-tl-cut-cell" data-scene-idx="${s.index}" data-dur="${d.toFixed(1)}" data-speed="${speed}" data-speed-label="${speedLabel}" style="width:${wPct.toFixed(3)}%;background:${color};" title="S${sNum} · ${d.toFixed(1)}s (${speedLabel}) · 点击跳转"></button>`;
    }).join('');

    cutsBar.querySelectorAll('.wb-tl-cut-cell').forEach(cell => {
      cell.onmouseenter = () => {
        if (hoverReadout) {
          const sNum = String(cell.dataset.sceneIdx).padStart(2, '0');
          hoverReadout.textContent = `S${sNum} · 时长 ${cell.dataset.dur}s (${cell.dataset.speedLabel})`;
        }
      };
      cell.onclick = () => _jumpToWorkbenchSceneCard(cell.dataset.sceneIdx);
    });
  }

  const r1 = document.getElementById('wbTlRuler1');
  const r2 = document.getElementById('wbTlRuler2');
  const rEnd = document.getElementById('wbTlRulerEnd');
  if (r1) r1.textContent = _wbFmtClock(totalDur / 3);
  if (r2) r2.textContent = _wbFmtClock((totalDur * 2) / 3);
  if (rEnd) rEnd.textContent = _wbFmtClock(totalDur);

  const speedLabels = {
    fast: `快切 <2.5s (${fastCount}镜)`,
    normal: `常规 2.5~10s (${scenes.length - fastCount - longCount}镜)`,
    long: `长镜头 >10s (${longCount}镜)`,
  };
  panel.querySelectorAll('.wb-tl-speed-btn').forEach(btn => {
    btn.onclick = () => {
      const sp = btn.dataset.speed;
      if (wbTimelineFilter && wbTimelineFilter.type === 'speed' && wbTimelineFilter.speed === sp) {
        wbTimelineFilter = null;
      } else {
        wbTimelineFilter = { type: 'speed', speed: sp, label: speedLabels[sp] || sp };
        wbActiveTagFilter = '全部';
        if (wbTagFilterBar) {
          wbTagFilterBar.querySelectorAll('.wb-filter-pill').forEach(b => b.classList.toggle('active', b.dataset.wbTag === '全部'));
        }
      }
      _syncWorkbenchTimelineFilterUI();
      applyWorkbenchTagFilter();
    };
  });

  if (resetBtn) {
    resetBtn.onclick = () => {
      wbTimelineFilter = null;
      _syncWorkbenchTimelineFilterUI();
      applyWorkbenchTagFilter();
    };
  }

  _syncWorkbenchTimelineFilterUI();
}

// --- Inline Hover Video Playback on Workbench Scene Thumbnails ---
let _wbVideoUrl = '';
let _wbVideoJobId = '';
let _wbHoverVideoEl = null;
let _wbHoverActiveContainer = null;
let _wbHoverSegment = { start: 0, end: 0 };
const HOVER_AUDIO_MUTED_KEY = 'scenegif_hover_video_muted';
let _wbHoverUserMuted = (() => {
  try {
    return localStorage.getItem(HOVER_AUDIO_MUTED_KEY) === '1';
  } catch (e) {
    return false;
  }
})();
let _autoplayHintShown = false;

function _syncHoverAudioToggleButtons() {
  const isOn = !_wbHoverUserMuted;
  ['wbHoverAudioToggleBtn', 'favHoverAudioToggleBtn'].forEach(id => {
    const btn = document.getElementById(id);
    if (!btn) return;
    btn.classList.toggle('is-on', isOn);
    const onIcon = btn.querySelector('.audio-icon-on');
    const offIcon = btn.querySelector('.audio-icon-off');
    const label = btn.querySelector('.audio-toggle-text');
    if (onIcon) onIcon.style.display = isOn ? '' : 'none';
    if (offIcon) offIcon.style.display = isOn ? 'none' : '';
    if (label) label.textContent = isOn ? '原声' : '静音';
  });
}

function setHoverVideoMuted(muted, silent = false, persist = true) {
  _wbHoverUserMuted = Boolean(muted);
  try {
    localStorage.setItem(HOVER_AUDIO_MUTED_KEY, _wbHoverUserMuted ? '1' : '0');
  } catch (e) {}
  if (persist && typeof _persistPreferencesToServer === 'function') {
    _persistPreferencesToServer({ hoverAudioMuted: _wbHoverUserMuted });
  }
  if (_wbHoverVideoEl) {
    _wbHoverVideoEl.muted = _wbHoverUserMuted;
    if (!_wbHoverUserMuted && _wbHoverActiveContainer && _wbHoverVideoEl.paused) {
      _wbHoverVideoEl.play().catch(() => {});
    }
  }
  if (_favHoverVideoEl) {
    _favHoverVideoEl.muted = _wbHoverUserMuted;
    if (!_wbHoverUserMuted && _favHoverActiveContainer && _favHoverVideoEl.paused) {
      _favHoverVideoEl.play().catch(() => {});
    }
  }
  _syncHoverAudioToggleButtons();
  if (!silent) {
    showToast(_wbHoverUserMuted ? '已切换为悬停静音播放' : '已开启悬停原声播放');
  }
}

function toggleHoverVideoAudio() {
  setHoverVideoMuted(!_wbHoverUserMuted, false);
}

_syncHoverAudioToggleButtons();

let _wbHoverRafId = 0;

function _getWbHoverSafeBounds(start, end) {
  const dur = Math.max(0, end - start);
  const safeStart = (start > 0.05 && dur >= 0.65) ? start + 0.10 : start;
  const safeEnd = dur >= 0.70 ? end - 0.18 : (dur >= 0.40 ? end - 0.08 : end - 0.03);
  return { safeStart, safeEnd };
}

function _stopWbHoverLoopMonitor() {
  if (_wbHoverRafId) {
    cancelAnimationFrame(_wbHoverRafId);
    _wbHoverRafId = 0;
  }
}

function _startWbHoverLoopMonitor(v) {
  _stopWbHoverLoopMonitor();
  const tick = () => {
    if (!_wbHoverActiveContainer || !_wbHoverVideoEl || _wbHoverVideoEl !== v) {
      _wbHoverRafId = 0;
      return;
    }
    if (!v.paused && !v.seeking) {
      const { safeStart, safeEnd } = _getWbHoverSafeBounds(_wbHoverSegment.start, _wbHoverSegment.end);
      if (safeEnd > safeStart + 0.12 && v.currentTime >= safeEnd) {
        try {
          v.currentTime = safeStart;
        } catch (e) {}
      }
    }
    _wbHoverRafId = requestAnimationFrame(tick);
  };
  _wbHoverRafId = requestAnimationFrame(tick);
}

function _ensureWbHoverVideoEl() {
  if (_wbHoverVideoEl) return _wbHoverVideoEl;
  const v = document.createElement('video');
  v.className = 'scene-inline-video';
  v.playsInline = true;
  v.preload = 'auto';
  // Keep timeupdate as backup alongside 60fps rAF monitor (for background throttling edge cases)
  v.addEventListener('timeupdate', () => {
    if (!_wbHoverActiveContainer || v.paused || v.seeking) return;
    const { safeStart, safeEnd } = _getWbHoverSafeBounds(_wbHoverSegment.start, _wbHoverSegment.end);
    if (safeEnd > safeStart + 0.12 && v.currentTime >= safeEnd) {
      try {
        v.currentTime = safeStart;
      } catch (e) {}
    }
  });
  _wbHoverVideoEl = v;
  return v;
}

function stopWorkbenchHoverVideo() {
  _stopWbHoverLoopMonitor();
  if (_wbHoverActiveContainer) {
    _wbHoverActiveContainer.classList.remove('is-video-playing');
    _wbHoverActiveContainer = null;
  }
  if (_wbHoverVideoEl) {
    _wbHoverVideoEl.classList.remove('is-frame-ready');
    if (_wbHoverVideoEl._revealTimer) {
      clearTimeout(_wbHoverVideoEl._revealTimer);
      _wbHoverVideoEl._revealTimer = null;
    }
    try {
      _wbHoverVideoEl.pause();
    } catch (e) {}
    if (_wbHoverVideoEl.parentElement) {
      _wbHoverVideoEl.parentElement.removeChild(_wbHoverVideoEl);
    }
  }
}

function _prepareWorkbenchHoverVideo(data) {
  stopWorkbenchHoverVideo();
  const jobId = data && data.job_id ? String(data.job_id) : '';
  if (data && data.video_path) {
    _wbVideoUrl = `/api/media?path=${encodeURIComponent(data.video_path)}`;
    _wbVideoJobId = jobId;
  } else if (jobId && jobId === _wbVideoJobId && _wbVideoUrl) {
    // Preserve resolved video URL across partial job updates (merge/delete/auto-tag)
  } else {
    _wbVideoUrl = '';
    _wbVideoJobId = jobId;
  }
  if (_wbVideoUrl) {
    const v = _ensureWbHoverVideoEl();
    if (v.dataset.srcUrl !== _wbVideoUrl) {
      v.dataset.srcUrl = _wbVideoUrl;
      v.src = _wbVideoUrl;
      try { v.load(); } catch (e) {}
    }
  }
}

function handleSceneMediaClick(container, event) {
  if (!_wbVideoUrl || !container) return;
  if (event) event.stopPropagation();
  const v = _ensureWbHoverVideoEl();
  if (_wbHoverActiveContainer !== container) {
    handleSceneMediaHover(container, true, true);
    return;
  }
  setHoverVideoMuted(!v.muted, false);
}

function applyWorkbenchTagFilter() {
  if (!wbContentList) return;
  const cards = wbContentList.querySelectorAll('.scene-card');
  const durByIdx = new Map();
  if (wbTimelineFilter && wbTimelineFilter.type === 'speed' && currentWorkbenchData && Array.isArray(currentWorkbenchData.scenes)) {
    currentWorkbenchData.scenes.forEach(s => durByIdx.set(String(s.index), Number(s.duration) || 0));
  }

  cards.forEach(card => {
    const sIdx = String(card.dataset.sceneIndex || '');
    if (wbTimelineFilter) {
      if (wbTimelineFilter.type === 'phase') {
        card.style.display = wbTimelineFilter.sceneIndices.has(sIdx) ? '' : 'none';
        return;
      }
      if (wbTimelineFilter.type === 'speed') {
        const d = durByIdx.get(sIdx) || 0;
        const ok = wbTimelineFilter.speed === 'long'
          ? d >= 10.0
          : (wbTimelineFilter.speed === 'fast' ? d < 2.5 : (d >= 2.5 && d < 10.0));
        card.style.display = ok ? '' : 'none';
        return;
      }
    }
    if (wbActiveTagFilter === '全部') {
      card.style.display = '';
      return;
    }
    if (wbActiveTagFilter === '__hook3s__') {
      card.style.display = card.dataset.isHook3s === '1' ? '' : 'none';
      return;
    }
    const raw = (sceneSelectedTags[sIdx] || '').trim();
    const list = raw.split(',').map(x => x.trim()).filter(Boolean);
    if (wbActiveTagFilter === '__untagged__') {
      card.style.display = list.length === 0 ? '' : 'none';
    } else {
      card.style.display = list.includes(wbActiveTagFilter) ? '' : 'none';
    }
  });
  const hookDivider = wbContentList.querySelector('.wb-hook-divider');
  if (hookDivider) {
    hookDivider.style.display = (!wbTimelineFilter && wbActiveTagFilter === '全部') ? 'flex' : 'none';
  }
}

function renderWorkbench(data) {
  wbTimelineFilter = null;
  _prepareWorkbenchHoverVideo(data);
  const scenes = data.scenes || [];
  const videoName = data.video_filename || "视频分镜";
  wbVideoName.textContent = videoName;
  document.title = `SceneGIF · ${videoName}`;
  
  const totalDuration = scenes.reduce((acc, s) => acc + (s.duration || 0), 0);
  const hook3sCount = scenes.filter(_isHook3sScene).length;
  const hookStatPart = hook3sCount > 0 ? ` · ⚡ 黄金前3秒 ${hook3sCount} 镜` : '';
  wbStats.textContent = `共 ${scenes.length} 个镜头分镜 · 总时长 ${totalDuration.toFixed(1)} 秒${hookStatPart}`;
  
  wbOpenFolderBtn.onclick = () => {
    if (data.output_dir) openPath(data.output_dir);
  };

  wbCopyPureTextBtn.onclick = () => {
    const texts = scenes.map(s => (s.text || '').trim()).filter(t => t.length > 0);
    if (texts.length === 0) return showToast('当前分镜没有可复制的台词');
    copyToClipboard(texts.join('\n\n'), '📋 已复制全部纯台词文案！');
  };

  wbCopyScriptBtn.onclick = () => {
    if (scenes.length === 0) return showToast('暂无分镜数据');
    const scriptLines = scenes.map(s => {
      const timeStr = `${formatTime(s.start)} - ${formatTime(s.end)}`;
      const durStr = `${(s.duration || 0).toFixed(1)}s`;
      const text = (s.text || '').trim() || '(无台词)';
      return `【分镜 #${String(s.index).padStart(2, '0')}】 ${timeStr} (${durStr})\n台词: ${text}\n`;
    });
    const fullScript = `🎬 《${videoName}》分镜拆解脚本\n\n` + scriptLines.join('\n');
    copyToClipboard(fullScript, '⏱️ 已复制结构化分镜脚本！');
  };

  // Top Full Script Banner (完整口播逐字稿展示与单独收藏)
  const fullText = scenes.map(s => (s.text || s.golden_quote || '').trim()).filter(t => t.length > 0).join('\n\n');
  if (fullText && wbFullScriptSection) {
    wbFullScriptSection.style.display = 'flex';
    wbFullScriptText.value = fullText;
    const charCount = fullText.replace(/\s+/g, '').length;
    if (wbFullWordCount) wbFullWordCount.textContent = `共 ${charCount} 字`;
    
    // Check if full text is already favorited
    const isFullTextFav = !!currentAllFavorites.find(f => f.source_video === videoName && f.fav_type === 'text');
    if (wbFavFullTextBtn) {
      if (isFullTextFav) {
        wbFavFullTextBtn.classList.add('favorited');
        wbFavFullTextBtn.innerHTML = `${UI_ICONS.check}<span>完整文案已收藏</span>`;
      } else {
        wbFavFullTextBtn.classList.remove('favorited');
        wbFavFullTextBtn.innerHTML = `${UI_ICONS.bookmark}<span>单独收藏完整文案</span>`;
      }
      wbFavFullTextBtn.onclick = () => handleToggleFullVideoTextFav(videoName, totalDuration, scenes);
    }

    if (wbCopyFullTextBtn) {
      wbCopyFullTextBtn.onclick = () => copyToClipboard(wbFullScriptText.value, '已复制全部完整口播文案！');
    }

    if (wbFullScriptBody) {
      wbFullScriptBody.style.display = 'none';
    }
    if (wbToggleFullTextCollapseBtn) {
      wbToggleFullTextCollapseBtn.textContent = '展开 ▾';
      wbToggleFullTextCollapseBtn.onclick = () => {
        if (wbFullScriptBody.style.display === 'none') {
          wbFullScriptBody.style.display = 'block';
          wbToggleFullTextCollapseBtn.textContent = '收起 ▴';
        } else {
          wbFullScriptBody.style.display = 'none';
          wbToggleFullTextCollapseBtn.textContent = '展开 ▾';
        }
      };
    }
  } else if (wbFullScriptSection) {
    wbFullScriptSection.style.display = 'none';
  }

  if (scenes.length === 0) {
    wbContentList.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">${UI_ICONS.film}</div>
        <h3>暂无分镜切片</h3>
        <p>可能视频较短或未检测到明显转场镜头。</p>
      </div>
    `;
    return;
  }

  const categoryTags = currentPresetTags.map(t => t.tag);
  let lastHook3sIdx = -1;
  scenes.forEach((sc, i) => {
    if (_isHook3sScene(sc)) lastHook3sIdx = i;
  });

  wbContentList.innerHTML = scenes.map((scene, idx) => {
    const isVisualFav = !!findFavItem(videoName, scene.index, 'visual');
    const isQuoteFav = !!findFavItem(videoName, scene.index, 'quote');
    const isAllFav = !!findFavItem(videoName, scene.index, 'all');
    const isHook3s = _isHook3sScene(scene);

    const currentTag = (scene.tags !== undefined && scene.tags !== null) ? scene.tags : (sceneSelectedTags[scene.index] || '');
    sceneSelectedTags[scene.index] = currentTag;
    const selectedTagList = currentTag.split(',').map(s => s.trim()).filter(Boolean);

    const cacheBust = scene.updated_at || data.job_id || data.created_at || '';
    const ts = cacheBust ? `&t=${encodeURIComponent(cacheBust)}` : '';
    const frameUrl = scene.frame_path ? `/api/media?path=${encodeURIComponent(scene.frame_path)}${ts}` : '';
    const gifUrl = scene.gif_path ? `/api/media?path=${encodeURIComponent(scene.gif_path)}${ts}` : (scene.webp_path ? `/api/media?path=${encodeURIComponent(scene.webp_path)}${ts}` : '');
    const initialImgSrc = frameUrl || gifUrl;
    const nextScene = idx < scenes.length - 1 ? scenes[idx + 1] : null;
    const hookDividerHtml = (idx === lastHook3sIdx && lastHook3sIdx >= 0 && lastHook3sIdx < scenes.length - 1) ? `
      <div class="wb-hook-divider">
        <span class="wb-hook-divider-line"></span>
        <span class="wb-hook-divider-pill">
          <span>⚡ 以上为黄金前 3 秒（共 ${hook3sCount} 镜 · 完播钩子区）</span>
          <button type="button" class="wb-hook-copy-btn" onclick="copyWorkbenchHook3sText()" title="一键复制前 3 秒全部钩子台词">复制前3秒钩子</button>
        </span>
        <span class="wb-hook-divider-line"></span>
      </div>
    ` : '';

    return `
      <div class="scene-card ${isHook3s ? 'is-hook-3s' : ''}" id="scene-card-${scene.index}" data-scene-index="${scene.index}" data-is-hook-3s="${isHook3s ? '1' : '0'}">
        <!-- 1. Visual Column: Natural Aspect Ratio (9:16 portrait or 16:9 landscape) with zero black bars -->
        <div class="scene-media-col">
          <div class="scene-media" 
               data-start="${Number(scene.start || 0)}"
               data-end="${Number(scene.end || 0)}"
               onmouseenter="handleSceneMediaHover(this, true)" 
               onmouseleave="handleSceneMediaHover(this, false)"
               onclick="handleSceneMediaClick(this, event)"
               title="${_wbVideoUrl ? '鼠标悬停直接播放该分镜原声视频 · 点击切换静音/原声' : '鼠标悬停预览分镜动图'}">
            <img src="${initialImgSrc}" 
                 data-static="${frameUrl || gifUrl}"
                 data-animated="${gifUrl || frameUrl}"
                 onload="handleWorkbenchMediaLoad(this)"
                 alt="分镜 #${scene.index}"
                 loading="lazy"
                 decoding="async">
            <span class="time-pill">#${scene.index} · ${(scene.duration || 0).toFixed(1)}s (${formatTime(scene.start)}-${formatTime(scene.end)})</span>
          </div>
        </div>

        <!-- 2. Scene Editor: Unified Scene Speech & Golden Quote, Tags & Notes -->
        <div class="scene-editor">
          <!-- Unified 分镜台词 / 爆款金句 -->
          <div class="scene-speech-box">
            <div class="box-header-row">
              <span class="box-title-quote" style="display: inline-flex; align-items: center; gap: 5px;">
                ${UI_ICONS.quote}
                <span>分镜 #${scene.index} 台词 / 爆款金句</span>
                ${isHook3s ? '<span class="scene-hook-badge" title="位于视频前 3 秒黄金完播钩子区">⚡ 黄金前3秒</span>' : ''}
              </span>
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                <span id="save-status-${scene.index}" style="font-size: 11px; color: #34c759; display: none; font-weight: 600;">✓ 已同步至表格</span>
                ${nextScene ? `
                  <button class="mini-tool-btn merge-scene-btn" 
                          title="分镜切碎或误判时，将当前 #${scene.index} 与下一镜 #${nextScene.index} 合并为一个完整分镜（动图、时长与台词自动拼接并同步更新表格）"
                          onclick="handleMergeWithNextScene(${scene.index}, ${nextScene.index}, this)">
                    ${UI_ICONS.merge}
                    <span>向下合并 (#${scene.index}+#${nextScene.index})</span>
                  </button>
                ` : ''}
                ${scenes.length > 1 ? `
                  <button class="mini-tool-btn delete-scene-btn"
                          title="删除此多余/误判分镜，自动重排后续序号并同步更新表格"
                          onclick="handleDeleteSingleScene(${scene.index}, this)">
                    ${UI_ICONS.trash}
                    <span>删除此镜</span>
                  </button>
                ` : ''}
                <button class="mini-tool-btn" onclick="copyToClipboard(document.getElementById('scene-text-${scene.index}').value, '台词已复制！')">
                  ${UI_ICONS.copy}
                  <span>复制</span>
                </button>
                <button class="quote-fav-btn ${isQuoteFav ? 'favorited' : ''}" 
                        id="btn-fav-quote-${scene.index}"
                        onclick="handleToggleQuoteFav(${scene.index})">
                  ${isQuoteFav ? `${UI_ICONS.check}<span>金句已收藏</span>` : `${UI_ICONS.star}<span>单独收藏金句</span>`}
                </button>
              </div>
            </div>
            <textarea class="scene-text-edit" 
                      id="scene-text-${scene.index}"
                      placeholder="此分镜台词，可精修打磨为爆款金句，修改后实时自动同步到 Excel 表格与报告..."
                      oninput="handleSceneTextInput(${scene.index}, this.value)">${escapeHtml(scene.golden_quote || scene.text || '')}</textarea>
          </div>

          <!-- Tag Toolbar & All-in-one Favorite -->
          <div class="scene-card-toolbar">
            <div class="tag-pills-row" id="tags-row-${scene.index}">
              <span style="font-size: 11px; color: var(--text-secondary); margin-right: 4px;">AI 标签:</span>
              ${selectedTagList.length > 0 ? selectedTagList.map(tag => `
                <button class="scene-tag-btn selected ${_getTagStageClass(tag)}" 
                        data-tag-val="${escapeHtml(tag)}"
                        title="点击可移除此标签"
                        onclick="handleSelectSceneTag(${scene.index}, '${escapeJsString(tag)}')">${escapeHtml(tag)} <span style="opacity:0.6;font-size:10px;margin-left:2px;">×</span></button>
              `).join('') : '<span style="font-size: 11px; color: var(--text-tertiary, var(--text-secondary));">暂无标签</span>'}
              <button class="scene-tag-btn scene-tag-add-btn" onclick="openSceneTagPicker(event, ${scene.index})" title="为当前镜头选择或新增标签">+</button>
            </div>

            <div style="display: flex; align-items: center; gap: 6px; flex-shrink: 0;">
              <button class="scene-fav-btn ${isVisualFav ? 'favorited' : ''}" 
                      id="btn-fav-visual-${scene.index}"
                      title="单独收藏该分镜画面到灵感库"
                      onclick="handleToggleVisualFav(${scene.index})">
                ${isVisualFav ? `${UI_ICONS.check}<span>画面已收藏</span>` : `${UI_ICONS.image}<span>收藏画面</span>`}
              </button>
              <button class="scene-fav-btn ${isAllFav ? 'favorited' : ''}" 
                      id="btn-fav-all-${scene.index}"
                      onclick="handleToggleAllFav(${scene.index})">
                ${isAllFav ? `${UI_ICONS.check}<span>整体已收藏</span>` : `${UI_ICONS.sparkles}<span>画面+金句整体收藏</span>`}
              </button>
            </div>
          </div>

          <!-- Note Input -->
          <div style="display: flex; gap: 6px; align-items: center;">
            <span style="font-size: 11px; color: var(--text-secondary); white-space: nowrap;">拆解心得:</span>
            <input type="text" 
                   class="scene-note-input" 
                   id="scene-note-${scene.index}"
                   placeholder="记录此镜头的亮点、构图或话术技巧（自动同步至表格备注列）..." 
                   value="${escapeHtml(scene.notes || '')}"
                   oninput="handleSceneNoteChange(${scene.index}, this.value)">
          </div>
        </div>
      </div>
      ${hookDividerHtml}
    `;
  }).join('');

  renderWorkbenchTagFilters(scenes);
  applyWorkbenchTagFilter();
}

// Hover to play inline original video segment (with audio) right on the scene thumbnail,
// falling back to animated GIF when original MP4 is unavailable.
function handleSceneMediaHover(container, isEnter, immediate = false) {
  const img = container.querySelector('img');
  if (!img) return;
  if (container._hoverTimer) {
    clearTimeout(container._hoverTimer);
    container._hoverTimer = null;
  }

  if (_wbVideoUrl) {
    if (!isEnter) {
      if (_wbHoverActiveContainer === container) {
        stopWorkbenchHoverVideo();
      }
      return;
    }

    const startPlay = () => {
      const startSec = Math.max(0, Number(container.dataset.start) || 0);
      const endSec = Math.max(startSec + 0.3, Number(container.dataset.end) || (startSec + 3));
      const v = _ensureWbHoverVideoEl();

      if (_wbHoverActiveContainer && _wbHoverActiveContainer !== container) {
        stopWorkbenchHoverVideo();
      }
      _wbHoverActiveContainer = container;
      _wbHoverSegment = { start: startSec, end: endSec };

      v.classList.remove('is-frame-ready');
      if (v._revealTimer) {
        clearTimeout(v._revealTimer);
        v._revealTimer = null;
      }
      if (v.dataset.srcUrl !== _wbVideoUrl) {
        v.dataset.srcUrl = _wbVideoUrl;
        v.src = _wbVideoUrl;
      }
      if (v.parentElement !== container) {
        container.appendChild(v);
      }
      container.classList.add('is-video-playing');

      const revealWhenReady = () => {
        if (_wbHoverActiveContainer !== container) return;
        const doReveal = () => {
          if (_wbHoverActiveContainer !== container) return;
          if (v._revealTimer) {
            clearTimeout(v._revealTimer);
            v._revealTimer = null;
          }
          v.classList.add('is-frame-ready');
        };
        if (typeof v.requestVideoFrameCallback === 'function') {
          v.requestVideoFrameCallback(() => doReveal());
        } else {
          requestAnimationFrame(() => doReveal());
        }
        // Safety fallback in case video frame callback doesn't fire on paused/short clips
        v._revealTimer = setTimeout(doReveal, 260);
      };

      const seekAndPlay = () => {
        if (_wbHoverActiveContainer !== container) return;
        const { safeStart: safeStartSec } = _getWbHoverSafeBounds(startSec, endSec);
        const needsSeek = Math.abs(v.currentTime - safeStartSec) > 0.06;
        if (needsSeek) {
          v.addEventListener('seeked', revealWhenReady, { once: true });
          try {
            v.currentTime = safeStartSec;
          } catch (e) {
            revealWhenReady();
          }
        } else {
          revealWhenReady();
        }
        v.muted = _wbHoverUserMuted;
        _startWbHoverLoopMonitor(v);
        const p = v.play();
        if (p && typeof p.then === 'function') {
          p.catch(() => {
            if (_wbHoverActiveContainer !== container) return;
            // Browser blocked unmuted hover before first gesture: play muted seamlessly
            v.muted = true;
            v.play().catch(() => {});
            if (!_autoplayHintShown && !_wbHoverUserMuted) {
              _autoplayHintShown = true;
              showToast('点击画面或顶部「原声」按钮即可开启声音');
            }
          });
        }
      };

      if (v.readyState >= 1) {
        seekAndPlay();
      } else {
        v.addEventListener('loadedmetadata', seekAndPlay, { once: true });
      }
    };

    if (immediate) {
      startPlay();
    } else {
      container._hoverTimer = setTimeout(startPlay, 70);
    }
    return;
  }

  // Fallback for legacy jobs without saved original video: animated GIF hover
  if (isEnter) {
    container._hoverTimer = setTimeout(() => {
      const animatedSrc = img.getAttribute('data-animated');
      if (animatedSrc && animatedSrc !== img.src) {
        img.src = animatedSrc;
      }
    }, 45);
  } else {
    const staticSrc = img.getAttribute('data-static');
    if (staticSrc && staticSrc !== img.src) {
      img.src = staticSrc;
    }
  }
}

// Sync scene text and update top full script
function updateTopFullScriptFromScenes() {
  if (!currentWorkbenchData || !wbFullScriptText) return;
  const scenes = currentWorkbenchData.scenes || [];
  const fullText = scenes.map(s => (s.text || s.golden_quote || '').trim()).filter(t => t.length > 0).join('\n\n');
  if (fullText) {
    wbFullScriptText.value = fullText;
    const charCount = fullText.replace(/\s+/g, '').length;
    if (wbFullWordCount) wbFullWordCount.textContent = `共 ${charCount} 字`;
  }
}

// Debounced Scene Text & Note Editing -> Real-time Sync to Excel / HTML / TXT Reports
function triggerSceneSync(sceneIndex, payload) {
  if (!currentWorkbenchData) return;
  clearTimeout(sceneSaveDebounceTimers[`sync_${sceneIndex}`]);
  const statusEl = document.getElementById(`save-status-${sceneIndex}`);
  if (statusEl) {
    statusEl.style.display = 'inline';
    statusEl.textContent = '⏳ 正在同步至表格...';
    statusEl.style.color = 'var(--text-secondary)';
  }

  sceneSaveDebounceTimers[`sync_${sceneIndex}`] = setTimeout(async () => {
    try {
      const res = await fetch('/api/scenes/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: currentWorkbenchData.job_id,
          scene_index: sceneIndex,
          ...payload
        })
      });
      if (!res.ok) throw new Error('Update failed');
      if (statusEl) {
        statusEl.textContent = '✓ 已同步至表格';
        statusEl.style.color = '#34c759';
        setTimeout(() => { statusEl.style.display = 'none'; }, 2400);
      }
    } catch (e) {
      console.error("Failed to update scene:", e);
      if (statusEl) {
        statusEl.textContent = '同步失败';
        statusEl.style.color = '#ff3b30';
      }
    }
  }, 550);
}

function handleSceneTextInput(sceneIndex, newText) {
  if (!currentWorkbenchData) return;
  const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
  if (scene) {
    scene.text = newText;
    scene.golden_quote = newText;
  }
  updateTopFullScriptFromScenes();
  triggerSceneSync(sceneIndex, {
    text: newText,
    golden_quote: newText,
    notes: scene ? (scene.notes || '') : undefined
  });
}

// Select / Toggle Tag for a scene (supports multi-tag: e.g. script tag + AI visual tag)
function handleSelectSceneTag(sceneIndex, tag) {
  const prevRaw = sceneSelectedTags[sceneIndex] || '';
  let list = prevRaw.split(',').map(s => s.trim()).filter(Boolean);
  if (list.includes(tag)) {
    list = list.filter(t => t !== tag);
  } else {
    list.push(tag);
  }
  const newTagsStr = list.join(', ');
  sceneSelectedTags[sceneIndex] = newTagsStr;
  if (currentWorkbenchData) {
    const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
    if (scene) scene.tags = newTagsStr;
    renderWorkbenchTagFilters(currentWorkbenchData.scenes || []);
    applyWorkbenchTagFilter();
  }
  _rerenderSceneTagRow(sceneIndex);
  triggerSceneSync(sceneIndex, { tags: newTagsStr });
}

// Visual description input change (real-time debounced sync to Excel report column G '画面描述')
function handleSceneVisualDescChange(sceneIndex, desc) {
  if (!currentWorkbenchData) return;
  const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
  if (scene) scene.visual_desc = desc;
  triggerSceneSync(sceneIndex, { visual_desc: desc });
}

// Note input change (real-time debounced sync to Excel report column I)
function handleSceneNoteChange(sceneIndex, note) {
  if (!currentWorkbenchData) return;
  const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
  if (scene) scene.notes = note;
  triggerSceneSync(sceneIndex, {
    notes: note,
    text: scene ? (scene.text || '') : undefined,
    golden_quote: scene ? (scene.golden_quote || '') : undefined
  });
}

// Merge two adjacent scenes when scene cut was false-positive / over-segmented
async function handleMergeWithNextScene(sceneIndexA, sceneIndexB, btnEl) {
  if (!currentWorkbenchData) return;
  if (btnEl && btnEl.disabled) return;

  const originalHtml = btnEl ? btnEl.innerHTML : '';
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '⏳ 正在合并动图与表格...';
  }

  try {
    const res = await fetch('/api/scenes/merge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: currentWorkbenchData.job_id,
        scene_index_a: sceneIndexA,
        scene_index_b: sceneIndexB
      })
    });
    const data = await res.json();
    if (!res.ok || !data.success || !data.job) {
      throw new Error(data.detail || '合并失败');
    }

    currentWorkbenchData = data.job;
    renderWorkbench(currentWorkbenchData);
    if (typeof fetchHistoryJobs === 'function') fetchHistoryJobs();
    showToast(`✅ 已合并分镜 #${sceneIndexA}+#${sceneIndexB}，动图与 Excel 表格已同步更新！`);
  } catch (e) {
    console.error('Merge scenes error:', e);
    showToast(`❌ 合并失败: ${e.message}`);
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = originalHtml;
    }
  }
}

// Delete a single erroneous scene and re-index remaining scenes
async function handleDeleteSingleScene(sceneIndex, btnEl) {
  if (!currentWorkbenchData) return;
  const confirmed = await showAppConfirm(`确定要删除分镜 #${sceneIndex} 吗？\n删除后后续分镜将自动重新编号，并同步更新 Excel 与网页报告。`, { confirmText: '删除分镜', danger: true });
  if (!confirmed) return;

  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '⏳ 删除中...';
  }

  try {
    const res = await fetch('/api/scenes/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: currentWorkbenchData.job_id,
        scene_index: sceneIndex
      })
    });
    const data = await res.json();
    if (!res.ok || !data.success || !data.job) {
      throw new Error(data.detail || '删除失败');
    }

    currentWorkbenchData = data.job;
    renderWorkbench(currentWorkbenchData);
    if (typeof fetchHistoryJobs === 'function') fetchHistoryJobs();
    showToast(`🗑️ 已删除分镜 #${sceneIndex}，后续序号及 Excel 表格已自动同步！`);
  } catch (e) {
    console.error('Delete scene error:', e);
    showToast(`❌ 删除失败: ${e.message}`);
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = `${UI_ICONS.trash}<span>删除此镜</span>`;
    }
  }
}

// 1. Toggle Favorite: Visual (单独收藏画面)
async function handleToggleVisualFav(sceneIndex) {
  if (!currentWorkbenchData) return;
  const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
  if (!scene) return;

  const videoName = currentWorkbenchData.video_filename;
  const existingFav = findFavItem(videoName, sceneIndex, 'visual');
  const btn = document.getElementById(`btn-fav-visual-${sceneIndex}`);

  if (existingFav) {
    try {
      const res = await fetch('/api/favorites/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: existingFav.id })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.remove('favorited');
          btn.innerHTML = `${UI_ICONS.image}<span>收藏画面</span>`;
        }
        showToast('已取消收藏该画面');
      }
    } catch (e) {
      console.error(e);
    }
  } else {
    try {
      const tag = sceneSelectedTags[sceneIndex] || '🌟 效果展示';
      const noteInput = document.getElementById(`scene-note-${sceneIndex}`);
      const notes = noteInput ? noteInput.value.trim() : '';

      const res = await fetch('/api/favorites/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_video: videoName,
          scene_index: scene.index,
          start_time: scene.start,
          end_time: scene.end,
          duration: scene.duration,
          gif_path: scene.gif_path || scene.webp_path,
          frame_path: scene.frame_path,
          video_path: currentWorkbenchData.video_path || '',
          video_quality: getFavVideoQuality(),
          text: (scene.text || '').trim(),
          golden_quote: (scene.golden_quote || '').trim(),
          fav_type: "visual",
          tags: tag,
          notes: notes
        })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.add('favorited');
          btn.innerHTML = `${UI_ICONS.check}<span>画面已收藏</span>`;
        }
        showToast('视觉画面已收藏到灵感库！');
      }
    } catch (e) {
      console.error(e);
      showToast('收藏失败，请重试');
    }
  }
}

// 2. Toggle Favorite: Golden Quote (单独收藏爆款金句)
async function handleToggleQuoteFav(sceneIndex) {
  if (!currentWorkbenchData) return;
  const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
  if (!scene) return;

  const videoName = currentWorkbenchData.video_filename;
  const existingFav = findFavItem(videoName, sceneIndex, 'quote');
  const btn = document.getElementById(`btn-fav-quote-${sceneIndex}`);

  if (existingFav) {
    try {
      const res = await fetch('/api/favorites/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: existingFav.id })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.remove('favorited');
          btn.innerHTML = `${UI_ICONS.star}<span>单独收藏金句</span>`;
        }
        showToast('已取消收藏该金句');
      }
    } catch (e) {
      console.error(e);
    }
  } else {
    const textInput = document.getElementById(`scene-text-${sceneIndex}`);
    const quote = textInput ? textInput.value.trim() : (scene.golden_quote || scene.text || '');
    if (!quote) return showToast('金句内容为空，请先输入金句');

    try {
      const tag = sceneSelectedTags[sceneIndex] || '🪝 黄金钩子';
      const noteInput = document.getElementById(`scene-note-${sceneIndex}`);
      const notes = noteInput ? noteInput.value.trim() : '';

      const res = await fetch('/api/favorites/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_video: videoName,
          scene_index: scene.index,
          start_time: scene.start,
          end_time: scene.end,
          duration: scene.duration,
          gif_path: "",
          frame_path: "",
          text: quote,
          golden_quote: quote,
          fav_type: "quote",
          tags: tag,
          notes: notes
        })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.add('favorited');
          btn.innerHTML = `${UI_ICONS.check}<span>金句已收藏</span>`;
        }
        showToast('爆款金句已收藏到灵感库！');
      }
    } catch (e) {
      console.error(e);
      showToast('收藏失败，请重试');
    }
  }
}

// 3. Toggle Favorite: Full Video Script (单独收藏视频完整文案)
async function handleToggleFullVideoTextFav(videoName, totalDuration, scenes) {
  if (!currentWorkbenchData) return;
  const vName = videoName || currentWorkbenchData.video_filename;
  const existingFav = currentAllFavorites.find(f => f.source_video === vName && f.fav_type === 'text');
  const btn = document.getElementById('wbFavFullTextBtn');

  if (existingFav) {
    try {
      const res = await fetch('/api/favorites/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: existingFav.id })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.remove('favorited');
          btn.innerHTML = `${UI_ICONS.bookmark}<span>单独收藏完整文案</span>`;
        }
        showToast('已取消收藏完整文案');
      }
    } catch (e) {
      console.error(e);
    }
  } else {
    const fullTextArea = document.getElementById('wbFullScriptText');
    const fullText = fullTextArea ? fullTextArea.value.trim() : '';
    if (!fullText) return showToast('完整文案内容为空');

    try {
      const firstScene = (scenes && scenes[0]) || (currentWorkbenchData.scenes && currentWorkbenchData.scenes[0]) || {};
      const res = await fetch('/api/favorites/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_video: vName,
          scene_index: 0,
          start_time: 0.0,
          end_time: totalDuration || 0.0,
          duration: totalDuration || 0.0,
          gif_path: firstScene.gif_path || '',
          frame_path: firstScene.frame_path || '',
          text: fullText,
          golden_quote: "",
          fav_type: "text",
          tags: "📑 完整文案",
          notes: `视频《${vName}》完整口播逐字稿`
        })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.add('favorited');
          btn.innerHTML = `${UI_ICONS.check}<span>完整文案已收藏</span>`;
        }
        showToast('视频完整文案已成功收藏到灵感库！');
      }
    } catch (e) {
      console.error(e);
      showToast('收藏失败，请重试');
    }
  }
}

// 4. Toggle Favorite: Comprehensive (画面+金句整体收藏)
async function handleToggleAllFav(sceneIndex) {
  if (!currentWorkbenchData) return;
  const scene = (currentWorkbenchData.scenes || []).find(s => s.index === sceneIndex);
  if (!scene) return;

  const videoName = currentWorkbenchData.video_filename;
  const existingFav = findFavItem(videoName, sceneIndex, 'all');
  const btn = document.getElementById(`btn-fav-all-${sceneIndex}`);

  if (existingFav) {
    try {
      const res = await fetch('/api/favorites/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: existingFav.id })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.remove('favorited');
          btn.innerHTML = `${UI_ICONS.sparkles}<span>画面+金句整体收藏</span>`;
        }
        showToast('已取消整体收藏');
      }
    } catch (e) {
      console.error(e);
    }
  } else {
    try {
      const textInput = document.getElementById(`scene-text-${sceneIndex}`);
      const textVal = textInput ? textInput.value.trim() : (scene.golden_quote || scene.text || '');
      const tag = sceneSelectedTags[sceneIndex] || '🪝 黄金钩子';
      const noteInput = document.getElementById(`scene-note-${sceneIndex}`);
      const notes = noteInput ? noteInput.value.trim() : '';

      const res = await fetch('/api/favorites/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_video: videoName,
          scene_index: scene.index,
          start_time: scene.start,
          end_time: scene.end,
          duration: scene.duration,
          gif_path: scene.gif_path || scene.webp_path,
          frame_path: scene.frame_path,
          video_path: currentWorkbenchData.video_path || '',
          video_quality: getFavVideoQuality(),
          text: textVal,
          golden_quote: textVal,
          fav_type: "all",
          tags: tag,
          notes: notes
        })
      });
      if (res.ok) {
        await fetchFavoritesList();
        if (btn) {
          btn.classList.add('favorited');
          btn.innerHTML = `${UI_ICONS.check}<span>整体已收藏</span>`;
        }
        showToast('画面与金句已整体收藏到灵感库！');
      }
    } catch (e) {
      console.error(e);
      showToast('收藏失败，请重试');
    }
  }
}

// =========================================================
//  Inspiration Library Gallery View (爆款灵感素材库 - 真瀑布流 + 9:16/16:9 自适应无黑边 + 窗口缩放重排)
// =========================================================
let favDebounceTimer = null;
let lastMasonryColCount = 0;

function getMasonryColCount() {
  const w = (favGrid && favGrid.clientWidth) ? favGrid.clientWidth : Math.max(320, window.innerWidth - 250);
  if (state.activeFavType === 'visual') {
    if (w >= 1100) return 6;
    if (w >= 820) return 5;
    if (w >= 580) return 4;
    if (w >= 380) return 3;
    return 2;
  }
  if (w >= 1060) return 4;
  if (w >= 680) return 3;
  if (w >= 410) return 2;
  return 1;
}

function handleWorkbenchMediaLoad(img) {
  if (!img) return;
  const mediaCol = img.closest('.scene-media-col');
  const sceneCard = img.closest('.scene-card');
  const isLandscape = img.naturalWidth >= img.naturalHeight * 1.05;
  if (mediaCol) mediaCol.classList.toggle('is-landscape', isLandscape);
  if (sceneCard) sceneCard.classList.toggle('is-landscape', isLandscape);
}

function handleFavMediaLoad(img, favId) {
  if (!img) return;
  const splitBody = img.closest('.fav-media-split-body');
  const isLandscape = img.naturalWidth >= img.naturalHeight * 1.05;
  if (splitBody) {
    splitBody.classList.toggle('is-landscape', isLandscape);
  }
  if (favId && Array.isArray(currentAllFavorites)) {
    const item = currentAllFavorites.find(f => f.id === favId);
    if (item) item._isLandscape = isLandscape;
  }
}

function getOrCreateFavSideZoomEl() {
  let el = document.getElementById('favSideZoomPreview');
  if (!el) {
    el = document.createElement('div');
    el.id = 'favSideZoomPreview';
    el.className = 'fav-side-zoom-preview';
    el.innerHTML = '<img src="" alt="">';
    document.body.appendChild(el);
    if (favGrid) {
      favGrid.addEventListener('scroll', () => {
        el.classList.remove('visible');
        if (_favHoverActiveContainer && _favHoverActiveContainer.classList.contains('fav-split-media')) {
          stopFavHoverVideo();
        }
      }, { passive: true });
    }
  }
  return el;
}

function positionAndShowFavSideZoom(mediaEl, img, imgSrc, isVideoMode = false) {
  const previewEl = getOrCreateFavSideZoomEl();
  const previewImg = previewEl.querySelector('img');
  if (previewImg && imgSrc && previewImg.src !== imgSrc) {
    previewImg.src = imgSrc;
  }

  const isLandscape = img.naturalWidth >= img.naturalHeight * 1.05;
  const previewWidth = isVideoMode ? (isLandscape ? 300 : 210) : (isLandscape ? 230 : 168);
  const ratio = (img.naturalWidth && img.naturalHeight) ? (img.naturalHeight / img.naturalWidth) : (isLandscape ? 0.5625 : 1.777);
  const estHeight = previewWidth * ratio;

  const rect = mediaEl.getBoundingClientRect();
  let left = rect.left - previewWidth - 12;
  let originX = 'right';
  if (left < 12) {
    if (rect.right + 12 + previewWidth <= window.innerWidth - 12) {
      left = rect.right + 12;
      originX = 'left';
    } else {
      left = 12;
    }
  }

  let top = rect.top + (rect.height - estHeight) / 2;
  top = Math.max(44, Math.min(window.innerHeight - estHeight - 14, top));

  previewEl.style.width = `${previewWidth}px`;
  previewEl.style.left = `${Math.round(left)}px`;
  previewEl.style.top = `${Math.round(top)}px`;
  previewEl.style.transformOrigin = `${originX} center`;
  previewEl.classList.toggle('is-video-mode', isVideoMode);
  previewEl.classList.add('visible');
  return previewEl;
}

let _favSideZoomTimer = null;

// Synced Favorite Video Quality Preference (Workbench Toolbar <-> Inspiration Library Sidebar)
const FAV_VIDEO_QUALITY_KEY = 'scenegif_fav_video_quality';
const FAV_VIDEO_QUALITY_LABELS = {
  '360p': '360P 省空间 (~250KB/2秒)',
  '480p': '480P 标准 (~430KB/2秒)',
  '720p': '720P 高清 (~760KB/2秒)',
  'original': '原画质 (~1.2MB/2秒)'
};

function getFavVideoQuality() {
  try {
    const saved = localStorage.getItem(FAV_VIDEO_QUALITY_KEY);
    if (saved && FAV_VIDEO_QUALITY_LABELS[saved]) return saved;
  } catch (e) {}
  return '480p';
}

function setFavVideoQuality(val, silent = false, persist = true) {
  const normalized = FAV_VIDEO_QUALITY_LABELS[val] ? val : '480p';
  try {
    localStorage.setItem(FAV_VIDEO_QUALITY_KEY, normalized);
  } catch (e) {}
  if (persist && typeof _persistPreferencesToServer === 'function') {
    _persistPreferencesToServer({ favVideoQuality: normalized });
  }
  const wbSel = document.getElementById('wbFavVideoQuality');
  const favSel = document.getElementById('favVideoQualitySelect');
  if (wbSel && wbSel.value !== normalized) wbSel.value = normalized;
  if (favSel && favSel.value !== normalized) favSel.value = normalized;
  if (typeof syncParamSegmentedControls === 'function') {
    syncParamSegmentedControls('favVideoQualitySelect');
  }
  if (!silent) {
    showToast(`收藏视频分辨率已设为：${FAV_VIDEO_QUALITY_LABELS[normalized]}`);
  }
}

(function initFavVideoQualityControls() {
  const initial = getFavVideoQuality();
  setFavVideoQuality(initial, true, false);
  ['wbFavVideoQuality', 'favVideoQualitySelect'].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('change', () => setFavVideoQuality(el.value, false));
    }
  });
})();

// Dedicated reusable inline video player for Inspiration Library (hover to play MP4 with sound)
let _favHoverVideoEl = null;
let _favHoverActiveContainer = null;
let _favHoverSegment = null; // null for clipped standalone MP4, or { start, end } for full source video

function _ensureFavHoverVideoEl() {
  if (_favHoverVideoEl) return _favHoverVideoEl;
  const v = document.createElement('video');
  v.className = 'scene-inline-video';
  v.playsInline = true;
  v.preload = 'auto';
  v.addEventListener('timeupdate', () => {
    if (_favHoverSegment && _favHoverActiveContainer && v.currentTime >= _favHoverSegment.end - 0.04) {
      v.currentTime = _favHoverSegment.start;
      if (v.paused) v.play().catch(() => {});
    }
  });
  _favHoverVideoEl = v;
  return v;
}

function stopFavHoverVideo() {
  if (_favHoverActiveContainer) {
    _favHoverActiveContainer.classList.remove('is-video-playing');
    _favHoverActiveContainer = null;
  }
  const previewEl = document.getElementById('favSideZoomPreview');
  if (previewEl) {
    previewEl.classList.remove('visible');
    previewEl.classList.remove('is-video-mode');
  }
  _favHoverSegment = null;
  if (_favHoverVideoEl) {
    try {
      _favHoverVideoEl.pause();
    } catch (e) {}
    if (_favHoverVideoEl.parentElement) {
      _favHoverVideoEl.parentElement.removeChild(_favHoverVideoEl);
    }
  }
}

function handleFavInlineMediaHover(container, isEnter, immediate = false) {
  if (!container) return;
  const img = container.querySelector('img');
  if (container._favHoverTimer) {
    clearTimeout(container._favHoverTimer);
    container._favHoverTimer = null;
  }

  const videoUrl = container.dataset.videoUrl || '';
  if (videoUrl) {
    const useSidePopup = container.classList.contains('fav-split-media');

    if (!isEnter) {
      if (_favHoverActiveContainer === container) {
        stopFavHoverVideo();
      }
      return;
    }

    const startPlay = () => {
      const isFull = container.dataset.videoFull === '1';
      const startSec = isFull ? Math.max(0, Number(container.dataset.start) || 0) : 0;
      const endSec = isFull ? Math.max(startSec + 0.3, Number(container.dataset.end) || (startSec + 3)) : 0;
      const v = _ensureFavHoverVideoEl();

      if (_favHoverActiveContainer && _favHoverActiveContainer !== container) {
        stopFavHoverVideo();
      }
      _favHoverActiveContainer = container;
      _favHoverSegment = isFull ? { start: startSec, end: endSec } : null;
      v.loop = !isFull;

      let mountTarget = container;
      if (useSidePopup && img) {
        const posterSrc = img.getAttribute('data-static') || img.src;
        mountTarget = positionAndShowFavSideZoom(container, img, posterSrc, true);
      } else {
        const previewEl = document.getElementById('favSideZoomPreview');
        if (previewEl) previewEl.classList.remove('visible');
      }

      if (v.dataset.srcUrl !== videoUrl) {
        v.dataset.srcUrl = videoUrl;
        v.src = videoUrl;
      }
      if (v.parentElement !== mountTarget) {
        mountTarget.appendChild(v);
      }
      container.classList.add('is-video-playing');

      const seekAndPlay = () => {
        if (_favHoverActiveContainer !== container) return;
        try {
          if (Math.abs(v.currentTime - startSec) > 0.08) {
            v.currentTime = startSec;
          }
        } catch (e) {}
        v.muted = _wbHoverUserMuted;
        const p = v.play();
        if (p && typeof p.then === 'function') {
          p.catch(() => {
            if (_favHoverActiveContainer !== container) return;
            v.muted = true;
            v.play().catch(() => {});
            if (!_autoplayHintShown && !_wbHoverUserMuted) {
              _autoplayHintShown = true;
              showToast('点击画面或顶部「原声」按钮即可开启声音');
            }
          });
        }
      };

      if (v.readyState >= 1) {
        seekAndPlay();
      } else {
        v.addEventListener('loadedmetadata', seekAndPlay, { once: true });
      }
    };

    if (immediate) {
      startPlay();
    } else {
      container._favHoverTimer = setTimeout(startPlay, 60);
    }
    return;
  }

  // Fallback for legacy favorites whose original video is no longer on disk: GIF preview
  if (container.classList.contains('fav-split-media')) {
    handleFavSplitMediaHover(container, isEnter);
    return;
  }
  if (!img) return;
  if (isEnter) {
    container._favHoverTimer = setTimeout(() => {
      const animatedSrc = img.getAttribute('data-animated');
      if (animatedSrc && animatedSrc !== img.src) {
        img.src = animatedSrc;
      }
    }, 45);
  } else {
    const staticSrc = img.getAttribute('data-static');
    if (staticSrc && staticSrc !== img.src) {
      img.src = staticSrc;
    }
  }
}

function handleFavInlineMediaClick(container, event) {
  if (!container || !container.dataset.videoUrl) return;
  if (event) event.stopPropagation();
  const v = _ensureFavHoverVideoEl();
  if (_favHoverActiveContainer !== container) {
    handleFavInlineMediaHover(container, true, true);
    return;
  }
  setHoverVideoMuted(!v.muted, false);
}

function handleFavSplitMediaHover(mediaEl, isEnter) {
  const previewEl = getOrCreateFavSideZoomEl();
  if (_favSideZoomTimer) {
    clearTimeout(_favSideZoomTimer);
    _favSideZoomTimer = null;
  }
  if (!isEnter || !mediaEl) {
    previewEl.classList.remove('visible');
    return;
  }

  _favSideZoomTimer = setTimeout(() => {
    const img = mediaEl.querySelector('img');
    if (!img) return;
    const animSrc = img.getAttribute('data-animated') || img.src;
    positionAndShowFavSideZoom(mediaEl, img, animSrc, false);
  }, 45);
}

async function handleUpdateFavNote(favId, newNote) {
  try {
    await fetch('/api/favorites/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: favId, notes: (newNote || '').trim() })
    });
    const item = currentAllFavorites.find(f => f.id === favId);
    if (item) item.notes = (newNote || '').trim();
    showToast('💡 镜头拆解心得已保存');
  } catch (e) {
    console.error('Failed to update note:', e);
  }
}

function buildFavCardHtml(fav) {
  const frameUrl = fav.frame_path ? `/api/media?path=${encodeURIComponent(fav.frame_path)}` : '';
  const gifUrl = fav.gif_path ? `/api/media?path=${encodeURIComponent(fav.gif_path)}` : '';
  const videoUrl = fav.video_path ? `/api/media?path=${encodeURIComponent(fav.video_path)}` : '';
  const videoIsFull = fav.video_is_full ? '1' : '0';
  const videoStart = Number(fav.start_time) || 0;
  const videoEnd = Number(fav.end_time) || (videoStart + (Number(fav.duration) || 3));
  const initialSrc = frameUrl || gifUrl;
  const fType = fav.fav_type || 'all';

  const typeTagMap = {
    'quote': `<span class="type-chip type-quote" style="display: inline-flex; align-items: center; gap: 3px;">${UI_ICONS.hook}<span>爆款金句</span></span>`,
    'visual': `<span class="type-chip type-visual" style="display: inline-flex; align-items: center; gap: 3px;">${UI_ICONS.image}<span>视觉画面</span></span>`,
    'combo': `<span class="type-chip type-all" style="display: inline-flex; align-items: center; gap: 3px;">${UI_ICONS.sparkles}<span>综合分镜</span></span>`,
    'all': `<span class="type-chip type-all" style="display: inline-flex; align-items: center; gap: 3px;">${UI_ICONS.sparkles}<span>综合分镜</span></span>`,
    'text': `<span class="type-chip type-text" style="display: inline-flex; align-items: center; gap: 3px;">${UI_ICONS.doc}<span>完整文案</span></span>`
  };

  const isQuote = fType === 'quote';
  const isVisual = fType === 'visual' || state.activeFavType === 'visual';
  const isText = fType === 'text';
  const isCombo = !isVisual && (fType === 'all' || fType === 'combo');

  // Pure quote & text favorites strictly never render media
  const hasMedia = Boolean(initialSrc) && !isQuote && !isText;

  // Pure Visual Waterfall Card: clean edge-to-edge masonry image with hover inline video & audio
  if (isVisual && hasMedia) {
    return `
      <div class="fav-card card-type-visual-pure"
           id="fav-card-${fav.id}">
        <div class="fav-pure-media-wrap ${videoUrl ? 'has-inline-video' : ''}"
             data-video-url="${videoUrl}"
             data-video-full="${videoIsFull}"
             data-start="${videoStart}"
             data-end="${videoEnd}"
             title="${videoUrl ? '悬停自动播放原声视频 · 点击切换静音/原声' : ''}"
             onmouseenter="handleFavInlineMediaHover(this, true)"
             onmouseleave="handleFavInlineMediaHover(this, false)"
             onclick="handleFavInlineMediaClick(this, event)">
          <img src="${initialSrc}"
               data-static="${frameUrl || gifUrl}"
               data-animated="${gifUrl || frameUrl}"
               onload="handleFavMediaLoad(this, ${fav.id})"
               alt=""
               loading="lazy"
               decoding="async">
          <div class="fav-pure-hover-bar">
            <button class="pure-visual-icon-btn danger" title="移出灵感库" onclick="event.stopPropagation(); deleteFavoriteItem(${fav.id})">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
            </button>
          </div>
        </div>
      </div>
    `;
  }

  const quoteText = fav.golden_quote || (isQuote ? fav.text : '');
  const scriptText = fav.text && fav.text !== quoteText ? fav.text : '';
  const copyTarget = quoteText || fav.text || fav.notes || fav.source_video || '';

  return `
    <div class="fav-card ${isQuote ? 'card-type-quote' : (isCombo ? 'card-type-combo' : 'card-type-text')}"
         id="fav-card-${fav.id}">
      <!-- 1. Unified Card Header -->
      <div class="fav-card-header">
        <div class="fav-card-header-left" style="flex-wrap: wrap;">
          ${renderMultipleTagChips(fav.tags || '精选灵感')}
          ${typeTagMap[fType] || typeTagMap['all']}
        </div>
        ${fav.scene_index ? `<span class="scene-num-badge">#${fav.scene_index}</span>` : ''}
      </div>

      <!-- 2. Type-specific Harmonious Content -->
      ${isQuote ? `
        <div class="fav-quote-body">
          <div class="fav-quote-icon">“</div>
          <div class="fav-quote-text" title="${escapeHtml(quoteText)}">
            ${escapeHtml(quoteText)}
          </div>
          ${fav.notes ? `<div class="fav-notes">${escapeHtml(fav.notes)}</div>` : ''}
        </div>
      ` : ''}

      ${isCombo ? `
        <div class="fav-media-split-body ${fav._isLandscape ? 'is-landscape' : ''}">
          ${hasMedia ? `
            <div class="fav-split-media ${videoUrl ? 'has-inline-video' : ''}"
                 data-video-url="${videoUrl}"
                 data-video-full="${videoIsFull}"
                 data-start="${videoStart}"
                 data-end="${videoEnd}"
                 title="${videoUrl ? '悬停播放原声视频 · 点击切换静音/原声' : ''}"
                 onmouseenter="handleFavInlineMediaHover(this, true)"
                 onmouseleave="handleFavInlineMediaHover(this, false)"
                 onclick="handleFavInlineMediaClick(this, event)">
              <img src="${initialSrc}" 
                   data-static="${frameUrl || gifUrl}"
                   data-animated="${gifUrl || frameUrl}"
                   onload="handleFavMediaLoad(this, ${fav.id})"
                   alt="${escapeHtml(fav.tags || '分镜画面')}"
                   loading="lazy"
                   decoding="async">
              ${fav.duration ? `<span class="time-pill">▶ ${(fav.duration || 0).toFixed(1)}s</span>` : ''}
            </div>
          ` : ''}

          <div class="fav-split-info">
            <div class="fav-combo-dialogue-box">
              ${quoteText ? `
                <div class="fav-combo-quote" title="${escapeHtml(quoteText)}">
                  <span class="quote-symbol">“</span>${escapeHtml(quoteText)}<span class="quote-symbol">”</span>
                </div>
              ` : ''}
              ${scriptText ? `
                <div class="fav-combo-script" title="${escapeHtml(scriptText)}">
                  ${escapeHtml(scriptText)}
                </div>
              ` : ''}
            </div>
            ${fav.notes ? `
              <div class="fav-notes">${escapeHtml(fav.notes)}</div>
            ` : `
              <textarea class="fav-inline-note"
                        style="min-height: 38px;"
                        placeholder="补充画面与文案配合亮点..."
                        onchange="handleUpdateFavNote(${fav.id}, this.value)"></textarea>
            `}
          </div>
        </div>
      ` : ''}

      ${isText ? `
        <div class="fav-quote-body">
          <div class="fav-text-title" style="font-size: 11px; color: var(--text-secondary); font-weight: 600; margin-bottom: 2px; display: inline-flex; align-items: center; gap: 4px;">${UI_ICONS.doc}<span>视频完整文案</span></div>
          <div class="fav-text" style="-webkit-line-clamp: 6;" title="${escapeHtml(fav.text)}">
            ${escapeHtml(fav.text)}
          </div>
          ${fav.notes ? `<div class="fav-notes">${escapeHtml(fav.notes)}</div>` : ''}
        </div>
      ` : ''}

      <!-- 3. Unified Card Footer (Pinned to bottom) -->
      <div class="fav-card-footer">
        <span class="fav-source-title" title="${escapeHtml(fav.source_video || '')}" style="display: inline-flex; align-items: center; gap: 4px;">
          ${UI_ICONS.film}
          <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(fav.source_video || '视频')}</span>
        </span>
        <div class="fav-footer-btns">
          ${copyTarget ? `
            <button class="card-action-icon" title="复制文案" onclick="copyToClipboard('${escapeJsString(copyTarget)}', '📋 已复制文案！')">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
            </button>
          ` : ''}
          <button class="card-action-icon delete-fav-btn" title="移出灵感库" onclick="deleteFavoriteItem(${fav.id})" style="color: #ff3b30;">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
          </button>
        </div>
      </div>
    </div>
  `;
}

function estimateFavCardHeight(fav) {
  const fType = fav.fav_type || 'all';
  if (fType === 'visual' || state.activeFavType === 'visual') {
    return fav._isLandscape ? 145 : 320;
  }
  if (fType === 'quote') {
    const len = (fav.golden_quote || fav.text || '').length;
    return 125 + Math.ceil(len / 14) * 20 + (fav.notes ? 28 : 0);
  }
  if (fType === 'text') {
    const len = (fav.text || '').length;
    return 140 + Math.min(6, Math.ceil(len / 14)) * 19;
  }
  if (fav._isLandscape) {
    return 295;
  }
  // Combo card in Left-Media + Right-Info split layout
  return 235;
}

function renderFavoritesWaterfall(favs) {
  stopFavHoverVideo();
  if (!favGrid) return;
  if (!favs || favs.length === 0) {
    favEmptyState.style.display = 'flex';
    favGrid.style.display = 'none';
    favGrid.innerHTML = '';
    return;
  }

  favEmptyState.style.display = 'none';
  favGrid.style.display = 'flex';
  favGrid.classList.toggle('is-visual-gallery', state.activeFavType === 'visual');

  const colCount = getMasonryColCount();
  lastMasonryColCount = colCount;

  const cols = Array.from({ length: colCount }, () => []);
  const colHeights = Array.from({ length: colCount }, () => 0);

  favs.forEach(fav => {
    // Find shortest column for true waterfall packing
    let minIdx = 0;
    for (let i = 1; i < colCount; i++) {
      if (colHeights[i] < colHeights[minIdx]) {
        minIdx = i;
      }
    }
    cols[minIdx].push(buildFavCardHtml(fav));
    colHeights[minIdx] += estimateFavCardHeight(fav) + 14;
  });

  favGrid.innerHTML = cols
    .map(colCards => `<div class="fav-masonry-col">${colCards.join('')}</div>`)
    .join('');
}

function checkMasonryReflow() {
  if (favGrid && favGrid.style.display !== 'none' && currentAllFavorites.length > 0) {
    const newCols = getMasonryColCount();
    if (newCols !== lastMasonryColCount) {
      renderFavoritesWaterfall(currentAllFavorites);
    }
  }
}

// Automatically re-layout waterfall columns when container or window width crosses breakpoints (1 / 2 / 3 / 4 cols)
if (typeof ResizeObserver !== 'undefined' && favGrid) {
  const favResizeObserver = new ResizeObserver(() => {
    checkMasonryReflow();
  });
  favResizeObserver.observe(favGrid);
}
window.addEventListener('resize', () => {
  checkMasonryReflow();
});

async function loadFavorites() {
  const search = state.favSearchQuery;
  const tag = state.activeFavTag;
  const favType = state.activeFavType;

  try {
    const url = `/api/favorites?search=${encodeURIComponent(search)}&tag=${encodeURIComponent(tag)}&fav_type=${encodeURIComponent(favType)}`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('获取灵感数据失败');
    const data = await res.json();
    let favs = data.favorites || [];
    const totalCount = data.count || 0;

    // 「全部」页面不显示单独收藏的纯视觉画面（单独图片仅在「视觉画面」标签页中展示）
    if (!favType || favType === 'all') {
      favs = favs.filter(f => f.fav_type !== 'visual');
    }

    if (favBadge) favBadge.textContent = totalCount;
    if (favHeaderCount) favHeaderCount.textContent = `${favs.length} 条灵感`;

    currentAllFavorites = favs;
    renderFavoritesWaterfall(favs);

  } catch (err) {
    console.error(err);
    favGrid.innerHTML = `<div style="width: 100%; text-align: center; color: var(--text-secondary); padding: 40px;">加载灵感库失败: ${err.message}</div>`;
  }
}

// Delete Favorite from Gallery
async function deleteFavoriteItem(favId) {
  stopFavHoverVideo();
  const confirmed = await showAppConfirm('确定要将该条目从灵感库中移除吗？', { confirmText: '移除', danger: true });
  if (!confirmed) return;
  try {
    const res = await fetch('/api/favorites/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: favId })
    });
    if (res.ok) {
      showToast('已从灵感库移除');
      loadFavorites();
    }
  } catch (e) {
    console.error(e);
    showToast('删除失败');
  }
}

// Category filter pills in sidebar
if (favCategoryFilters) {
  const pills = favCategoryFilters.querySelectorAll('.filter-pill');
  pills.forEach(pill => {
    pill.addEventListener('click', () => {
      pills.forEach(p => p.classList.remove('active'));
      pill.classList.add('active');
      state.activeFavTag = pill.getAttribute('data-tag') || '全部';
      loadFavorites();
    });
  });
}

// Material Type Tabs filter
if (favTypeTabs) {
  const tabs = favTypeTabs.querySelectorAll('.type-tab-btn');
  tabs.forEach(tab => {
    tab.addEventListener('click', () => {
      tabs.forEach(t => {
        t.classList.remove('active');
        t.style.background = 'transparent';
        t.style.fontWeight = '500';
        t.style.color = 'var(--text-secondary)';
        t.style.boxShadow = 'none';
      });
      tab.classList.add('active');
      tab.style.background = 'var(--card-bg)';
      tab.style.fontWeight = '600';
      tab.style.color = 'var(--text-main)';
      tab.style.boxShadow = '0 1px 3px rgba(0,0,0,0.08)';

      state.activeFavType = tab.getAttribute('data-type') || 'all';
      loadFavorites();
    });
  });
}

// Search input
if (favSearchInput) {
  favSearchInput.addEventListener('input', (e) => {
    clearTimeout(favDebounceTimer);
    favDebounceTimer = setTimeout(() => {
      state.favSearchQuery = e.target.value.trim();
      loadFavorites();
    }, 300);
  });
}

// Export Favorites Handler
async function exportFavoritesData(format) {
  try {
    showToast(format === 'excel' ? '正在生成 Excel 灵感表...' : '正在生成纯文案集...');
    const res = await fetch('/api/favorites/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        format: format,
        tag: state.activeFavTag === '全部' ? null : state.activeFavTag,
        fav_type: state.activeFavType === 'all' ? null : state.activeFavType,
        open: true
      })
    });
    if (!res.ok) throw new Error('导出失败');
    const data = await res.json();
    showToast(`🎉 已成功导出: ${data.filename} 并自动打开`);
  } catch (err) {
    console.error(err);
    showToast('导出失败，请重试');
  }
}

if (exportFavExcelBtn) exportFavExcelBtn.addEventListener('click', () => exportFavoritesData('excel'));
if (topExportExcelBtn) topExportExcelBtn.addEventListener('click', () => exportFavoritesData('excel'));
if (exportFavTxtBtn) exportFavTxtBtn.addEventListener('click', () => exportFavoritesData('txt'));
if (openFavFolderBtn) openFavFolderBtn.addEventListener('click', () => openPath('library_media'));

// =========================================================
//  Preset Tag Dictionary Modal & AI Visual Auto-Tagging
// =========================================================
async function openTagPresetModal() {
  await fetchPresetTags();
  renderPresetTagsModalList();
  const modal = document.getElementById('tagPresetModal');
  if (modal) modal.style.display = 'flex';
}

function closeTagPresetModal() {
  const modal = document.getElementById('tagPresetModal');
  if (modal) modal.style.display = 'none';
}

function renderPresetTagsModalList() {
  const listEl = document.getElementById('presetTagsModalList');
  if (!listEl) return;
  listEl.innerHTML = currentPresetTags.map(item => {
    const isVisual = item.category !== 'script';
    const catBadge = isVisual
      ? `<span style="font-size: 10px; padding: 1px 6px; border-radius: 4px; background: var(--accent-soft); color: var(--text-main); border: 1px solid var(--border-color); font-weight: 600; flex-shrink: 0;">视觉画面</span>`
      : `<span style="font-size: 10px; padding: 1px 6px; border-radius: 4px; background: transparent; color: var(--text-secondary); border: 1px solid var(--border-color); font-weight: 600; flex-shrink: 0;">文案脚本</span>`;
    return `
      <div class="tag-preset-row">
        <div class="tag-preset-row-main">
          <div style="display: flex; align-items: center; gap: 6px; min-width: 0;">
            <span style="font-size: 13px; font-weight: 600; color: var(--text-main); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(item.tag)}</span>
            ${catBadge}
          </div>
          <span class="tag-preset-row-desc" title="${escapeHtml(item.prompt || item.keywords || '')}">
            AI 识别特征: ${escapeHtml(item.prompt || item.keywords || '自动匹配')}
          </span>
        </div>
        <button type="button" onclick="handleDeleteCustomPresetTag('${escapeJsString(item.tag)}')" style="background: transparent; border: 1px solid rgba(239, 68, 68, 0.3); color: #ef4444; border-radius: 6px; padding: 3px 8px; font-size: 11px; cursor: pointer; flex-shrink: 0;">移除</button>
      </div>
    `;
  }).join('');
}

async function handleAddCustomPresetTag() {
  const nameInput = document.getElementById('newTagNameInput');
  const promptInput = document.getElementById('newTagPromptInput');
  const catSelect = document.getElementById('newTagCategorySelect');
  const tag = (nameInput ? nameInput.value : '').trim();
  const desc = (promptInput ? promptInput.value : '').trim();
  const category = catSelect ? catSelect.value : 'visual';

  if (!tag) {
    showToast('请输入新标签名称');
    return;
  }

  try {
    const res = await fetch('/api/tags/presets/add', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tag: tag,
        prompt: desc,
        keywords: category === 'script' ? desc : '',
        category: category
      })
    });
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data.tags)) currentPresetTags = data.tags;
      if (nameInput) nameInput.value = '';
      if (promptInput) promptInput.value = '';
      renderPresetTagsModalList();
      renderSidebarPresetFilterPills();
      if (currentWorkbenchData && viewWorkbench && viewWorkbench.style.display !== 'none') {
        renderWorkbench(currentWorkbenchData);
      }
      showToast(`✅ 已添加预设标签「${tag}」，AI 视觉模型已即时生效！`);
    }
  } catch (e) {
    console.error(e);
    showToast('添加标签失败');
  }
}

async function handleDeleteCustomPresetTag(tagName) {
  try {
    const res = await fetch('/api/tags/presets/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tag: tagName })
    });
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data.tags)) currentPresetTags = data.tags;
      renderPresetTagsModalList();
      renderSidebarPresetFilterPills();
      if (currentWorkbenchData && viewWorkbench && viewWorkbench.style.display !== 'none') {
        renderWorkbench(currentWorkbenchData);
      }
      showToast(`已移除标签「${tagName}」`);
    }
  } catch (e) {
    console.error(e);
    showToast('移除标签失败');
  }
}

async function handleAutoTagAllFavorites(btnEl) {
  if (btnEl && btnEl.disabled) return;
  const origHtml = btnEl ? btnEl.innerHTML : '';
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '<span>⏳ AI 视觉识别中...</span>';
  }
  try {
    showToast('🧠 正在使用本地 Chinese-CLIP 视觉模型识别全库画面...');
    const res = await fetch('/api/favorites/auto-tag', { method: 'POST' });
    if (!res.ok) throw new Error('自动打标失败');
    const data = await res.json();
    await loadFavorites();
    showToast(`✨ AI 视觉自动打标完成！共更新 ${data.updated || 0} 条素材标签`);
  } catch (e) {
    console.error(e);
    showToast('AI 自动打标失败，请重试');
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
    }
  }
}

async function handleAutoTagCurrentWorkbench(btnEl) {
  if (!currentWorkbenchData || !currentWorkbenchData.job_id) return;
  if (btnEl && btnEl.disabled) return;
  const origHtml = btnEl ? btnEl.innerHTML : '';
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '<span>⏳ AI 视觉识别中...</span>';
  }
  try {
    showToast('🧠 正在使用本地 Qwen3.5-0.8B 结合画面与文案精准打标（纯本地离线）...');
    const res = await fetch('/api/jobs/auto-tag', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: currentWorkbenchData.job_id,
      })
    });
    const data = await res.json();
    if (!res.ok || !data.success || !data.job) throw new Error('打标失败');
    currentWorkbenchData = data.job;
    renderWorkbench(currentWorkbenchData);
    showToast('✨ 本地 Qwen3.5-0.8B 画面+文案双维度打标完成，已同步至分镜与 Excel 表格！');
  } catch (e) {
    console.error(e);
    showToast('AI 打标失败，请重试');
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
    }
  }
}

async function handleVisualAnalysisCurrentWorkbench(btnEl) {
  if (!currentWorkbenchData || !currentWorkbenchData.job_id) return;
  if (btnEl && btnEl.disabled) return;
  const origHtml = btnEl ? btnEl.innerHTML : '';
  const totalScenes = (currentWorkbenchData.scenes || []).length;
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '<span>⏳ 本地 Qwen3.5 看图中...</span>';
  }
  try {
    showToast(`🎬 本地 Qwen3.5-0.8B 正在逐镜分析 ${totalScenes} 个画面（纯本地离线，约 ${Math.max(3, totalScenes)} 秒）...`);
    const res = await fetch('/api/jobs/visual-analysis', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: currentWorkbenchData.job_id,
        force: true,
      })
    });
    const data = await res.json();
    if (!res.ok || !data.success) {
      throw new Error(data.detail || '画面分析失败');
    }
    const descMap = {};
    (data.scenes || []).forEach(item => {
      descMap[item.index] = item.visual_desc || '';
    });
    (currentWorkbenchData.scenes || []).forEach(sc => {
      if (Object.prototype.hasOwnProperty.call(descMap, sc.index)) {
        sc.visual_desc = descMap[sc.index];
        const inp = document.getElementById(`scene-visual-desc-${sc.index}`);
        if (inp) inp.value = sc.visual_desc;
      }
    });
    showToast(`🎬 画面分析完成！已为 ${data.updated || 0} 个分镜写入画面描述，并自动同步至 Excel 表格！`);
  } catch (e) {
    console.error(e);
    showToast(`画面分析失败：${e.message || '请重试'}`);
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
    }
  }
}

// Check URL Parameters for Standalone Workbench Window Mode
function checkUrlParameters() {
  const urlParams = new URLSearchParams(window.location.search);
  const initialJobId = urlParams.get('job_id');
  const isStandalone = urlParams.get('standalone') === '1' || urlParams.get('standalone') === 'true';

  if (isStandalone) {
    document.body.classList.add('standalone-mode');
  }

  const viewParam = urlParams.get('view');
  if (viewParam === 'favorites') {
    switchView('favorites');
  } else if (initialJobId) {
    openWorkbench(initialJobId);
  } else {
    fetchHistoryJobs();
  }
}

// Browser Extension Auto-Receive Inbox Poller
let _extInboxTimer = null;
let _extInboxBusy = false;

function _renderExtensionDownloadingBar(downloadingList) {
  let box = document.getElementById('extDownloadingProgressHost');
  if (!downloadingList || downloadingList.length === 0) {
    if (box) box.style.display = 'none';
    return;
  }
  if (queueContainer) queueContainer.style.display = 'block';
  if (!box && queueList && queueList.parentElement) {
    box = document.createElement('div');
    box.id = 'extDownloadingProgressHost';
    box.style.cssText = 'display:flex;flex-direction:column;gap:8px;margin-bottom:10px;';
    queueList.parentElement.insertBefore(box, queueList);
  }
  if (!box) return;
  box.style.display = 'flex';
  box.innerHTML = downloadingList.map(it => {
    const pct = Math.max(5, Math.min(99, Number(it.percent || 15)));
    const title = escapeHtml((it.title || '浏览器推送视频').slice(0, 34));
    const st = escapeHtml(it.status_text || '正在高速下载视频...');
    return `
      <div class="file-item has-progress" style="border: 1px solid var(--accent-border); background: var(--accent-soft);">
        <div class="file-item-top">
          <span class="file-name">🧩 正在接收：${title}</span>
          <span class="queue-progress-pct">${pct}%</span>
        </div>
        <div class="queue-progress-wrap">
          <div class="queue-progress-meta">
            <span class="queue-progress-msg">${st}</span>
          </div>
          <div class="url-dl-progress-track">
            <div class="url-dl-progress-fill" style="width:${pct}%;"></div>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function pollExtensionInbox() {
  if (_extInboxBusy || document.body.classList.contains('standalone-mode')) return;
  _extInboxBusy = true;
  try {
    const resp = await fetch('/api/extension/inbox');
    if (!resp.ok) return;
    const data = await resp.json();
    _renderExtensionDownloadingBar(Array.isArray(data.downloading_items) ? data.downloading_items : []);
    const items = Array.isArray(data.items) ? data.items : [];
    if (items.length === 0) return;

    const ackIds = [];
    let addedCount = 0;
    let shouldAutoStart = false;
    let lastAddedName = '';

    for (const item of items) {
      ackIds.push(item.push_id);
      if (item.status === 'ready' && item.video_id) {
        const exists = state.selectedFiles.some(f => f.preUploadedVideoId === item.video_id);
        if (!exists) {
          const sizeMB = item.file_size ? (item.file_size / (1024 * 1024)).toFixed(1) : '';
          state.selectedFiles.push({
            name: item.filename || '浏览器推送视频.mp4',
            size: item.file_size || 0,
            preUploadedVideoId: item.video_id,
            playablePath: item.playable_path || '',
            folderPath: item.downloads_dir || '',
            statusClass: 'waiting',
            statusText: `🧩 浏览器推送${sizeMB ? ` (${sizeMB} MB)` : ''} · 等待拆解`
          });
          addedCount += 1;
          lastAddedName = item.filename || '浏览器推送视频.mp4';
        }
        if (item.auto_process) {
          shouldAutoStart = true;
        }
      } else if (item.status === 'failed') {
        showToast(`⚠️ 浏览器推送解析失败：${item.error || '未能提取视频流'}`);
      }
    }

    if (ackIds.length > 0) {
      fetch('/api/extension/ack', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ push_ids: ackIds })
      }).catch(() => {});
    }

    if (addedCount > 0) {
      if (queueContainer) queueContainer.style.display = 'block';
      if (resetBtn) resetBtn.style.display = 'block';
      if (startBtn && !state.isProcessing) startBtn.disabled = false;
      renderQueue();
      fetchStorageSummary();
      showToast(
        addedCount > 1
          ? `🧩 已从浏览器接收 ${addedCount} 条视频并加入队列`
          : `🧩 已从浏览器接收：《${lastAddedName}》`
      );
      if (shouldAutoStart && !state.isProcessing && startBtn && !startBtn.disabled) {
        setTimeout(() => {
          if (!state.isProcessing && state.selectedFiles.length > 0 && startBtn && !startBtn.disabled) {
            startBtn.click();
          }
        }, 380);
      }
    }
  } catch (e) {
    // Ignore transient polling errors
  } finally {
    _extInboxBusy = false;
  }
}

function startExtensionInboxPoller() {
  if (_extInboxTimer || document.body.classList.contains('standalone-mode')) return;
  _extInboxTimer = setInterval(pollExtensionInbox, 900);

  // Dedicated Web Worker heartbeat: resists Chromium/WebView2 minimized-window timer throttling
  try {
    const workerSrc = 'setInterval(function(){ postMessage(1); }, 1000);';
    const blob = new Blob([workerSrc], { type: 'application/javascript' });
    const workerUrl = URL.createObjectURL(blob);
    const hbWorker = new Worker(workerUrl);
    let tickCount = 0;
    hbWorker.onmessage = () => {
      tickCount += 1;
      if (typeof state._activePollOnce === 'function') {
        state._activePollOnce();
      }
      if (tickCount % 2 === 0) {
        pollExtensionInbox();
      }
    };
    window._scenegifHeartbeatWorker = hbWorker;
  } catch (e) {}

  // Immediately refresh active job & extension inbox when restoring a minimized window
  const onResume = () => {
    if (document.visibilityState === 'hidden') return;
    if (typeof state._activePollOnce === 'function') {
      state._activePollOnce();
    }
    pollExtensionInbox();
  };
  document.addEventListener('visibilitychange', onResume);
  window.addEventListener('focus', onResume);
}

// ==========================================
// Hot-Update Center (Online Gitee & Offline Zip)
// ==========================================
let _updateBusy = false;
let _lastUpdateCheckData = null;

function _formatPatchSize(bytes) {
  const n = Number(bytes || 0);
  if (!n || n <= 0) return '';
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

async function fetchLocalVersionInfo() {
  if (document.body.classList.contains('standalone-mode')) return;
  try {
    const resp = await fetch('/api/update/info');
    if (!resp.ok) return;
    const data = await resp.json();
    const cur = data.current || {};
    const verText = `v${cur.version || '1.0.0'}`;
    const badge = document.getElementById('sidebarVersionBadge');
    const curLabel = document.getElementById('updateCurrentVerText');
    if (badge) badge.textContent = verText;
    if (curLabel) {
      const modeTag = cur.hotfix_active ? ' · 已启用热更新' : '';
      curLabel.textContent = `当前版本：${verText}${modeTag}`;
    }
    const extTag = document.getElementById('updateExtVerTag');
    if (extTag && cur.extension_version) {
      extTag.textContent = `当前内置 v${cur.extension_version}`;
    }
  } catch (e) {}
}

let _selectedUpdateSource = (() => {
  try {
    const saved = localStorage.getItem('scenegif_update_source');
    if (saved === 'gitee' || saved === 'github') return saved;
  } catch (e) {}
  return 'gitee';
})();

function _updateSourceLabel(src) {
  return src === 'github' ? 'GitHub 镜像源' : 'Gitee 国内源';
}

function _renderUpdateSourceSelection() {
  const gBtn = document.getElementById('updateSourceBtnGitee');
  const ghBtn = document.getElementById('updateSourceBtnGithub');
  const tag = document.getElementById('updateChannelTag');
  if (gBtn) gBtn.classList.toggle('active', _selectedUpdateSource === 'gitee');
  if (ghBtn) ghBtn.classList.toggle('active', _selectedUpdateSource === 'github');
  if (tag) tag.textContent = _updateSourceLabel(_selectedUpdateSource);
}

function _renderUpdateSourceProbes(sources, isChecking = false) {
  const map = [
    { key: 'gitee', dotId: 'updateDotGitee', latId: 'updateLatencyGitee' },
    { key: 'github', dotId: 'updateDotGithub', latId: 'updateLatencyGithub' },
  ];
  for (const item of map) {
    const dot = document.getElementById(item.dotId);
    const lat = document.getElementById(item.latId);
    if (!dot || !lat) continue;
    dot.classList.remove('is-fast', 'is-mid', 'is-err');
    lat.classList.remove('is-fast', 'is-mid', 'is-err');
    if (isChecking) {
      lat.textContent = '测速中...';
      continue;
    }
    const info = sources && sources[item.key];
    if (!info) {
      lat.textContent = '--';
      continue;
    }
    if (info.ok && typeof info.latency_ms === 'number') {
      const ms = info.latency_ms;
      const cls = ms < 600 ? 'is-fast' : (ms < 1800 ? 'is-mid' : 'is-err');
      dot.classList.add(cls);
      lat.classList.add(cls);
      lat.textContent = `${ms} ms`;
    } else {
      dot.classList.add('is-err');
      lat.classList.add('is-err');
      lat.textContent = '不可达';
    }
  }
}

function selectUpdateSource(src) {
  if (_updateBusy) return;
  if (src !== 'gitee' && src !== 'github') return;
  _selectedUpdateSource = src;
  try { localStorage.setItem('scenegif_update_source', src); } catch (e) {}
  _renderUpdateSourceSelection();
  runUpdateCheck(false);
}

function openUpdateModal() {
  const overlay = document.getElementById('updateModalOverlay');
  if (!overlay) return;
  overlay.style.display = 'flex';
  _renderUpdateSourceSelection();
  fetchLocalVersionInfo();
  if (_lastUpdateCheckData && _lastUpdateCheckData.sources) {
    _renderUpdateSourceProbes(_lastUpdateCheckData.sources, false);
  }
  if (!_updateBusy) {
    runUpdateCheck(false);
  }
}

function closeUpdateModal() {
  if (_updateBusy) return;
  const overlay = document.getElementById('updateModalOverlay');
  if (overlay) overlay.style.display = 'none';
}

function _setUpdateModalProgress(visible, pct = 0, text = '') {
  const wrap = document.getElementById('updateProgressWrap');
  const bar = document.getElementById('updateProgressBar');
  const txt = document.getElementById('updateProgressText');
  if (wrap) wrap.style.display = visible ? 'flex' : 'none';
  if (bar) bar.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  if (txt) txt.textContent = text;
}

async function runUpdateCheck(silent = false) {
  if (_updateBusy) return;
  const headline = document.getElementById('updateStatusHeadline');
  const notesBox = document.getElementById('updateNotesBox');
  const applyBtn = document.getElementById('updateApplyBtn');
  const dot = document.getElementById('updateAvailDot');
  const btnLabel = document.getElementById('updateBtnLabel');
  const checkBtn = document.getElementById('updateCheckNowBtn');

  if (!silent) {
    _renderUpdateSourceSelection();
    _renderUpdateSourceProbes(null, true);
    if (headline) headline.textContent = `正在连接 ${_updateSourceLabel(_selectedUpdateSource)} 并测速...`;
    if (checkBtn) checkBtn.disabled = true;
    _setUpdateModalProgress(true, 30, '检查中...');
  }

  try {
    const querySource = silent ? 'auto' : _selectedUpdateSource;
    const resp = await fetch(`/api/update/check?source=${encodeURIComponent(querySource)}`);
    const data = await resp.json();
    _lastUpdateCheckData = data;
    if (data.sources) {
      _renderUpdateSourceProbes(data.sources, false);
    }
    if (data.used_source && (data.used_source === 'gitee' || data.used_source === 'github')) {
      const tag = document.getElementById('updateChannelTag');
      if (tag) tag.textContent = _updateSourceLabel(data.used_source);
    }
    if (data.current) {
      const verText = `v${data.current.version || '1.0.0'}`;
      const badge = document.getElementById('sidebarVersionBadge');
      const curLabel = document.getElementById('updateCurrentVerText');
      if (badge) badge.textContent = verText;
      if (curLabel) curLabel.textContent = `当前版本：${verText}${data.current.hotfix_active ? ' · 已启用热更新' : ''}`;
    }

    if (!data.ok) {
      if (!silent) {
        if (headline) headline.textContent = '暂未检测到远端更新包';
        if (notesBox) notesBox.textContent = `提示：${data.error || '无法连接更新源'}\n\n你也可以点击左下角「导入离线补丁 (.zip)」直接本地更新。`;
        if (applyBtn) applyBtn.style.display = 'none';
        _setUpdateModalProgress(false);
      }
      return;
    }

    if (data.has_update && data.remote) {
      const sz = _formatPatchSize(data.remote.patch_size);
      if (dot) dot.style.display = 'inline-block';
      if (btnLabel) {
        btnLabel.textContent = '新版';
        btnLabel.style.display = 'inline';
      }
      const badge = document.getElementById('sidebarVersionBadge');
      if (badge) badge.textContent = `v${data.remote.version}`;
      if (headline) headline.textContent = `发现新版本 v${data.remote.version}${sz ? `（补丁仅 ${sz}）` : ''}`;
      if (notesBox) {
        const timeStr = data.remote.released_at ? `发布时间：${data.remote.released_at}\n` : '';
        notesBox.textContent = `${timeStr}${data.remote.notes || '包含最新功能优化与问题修复。'}`;
      }
      if (applyBtn) {
        applyBtn.style.display = 'inline-flex';
        applyBtn.disabled = false;
      }
    } else {
      if (dot) dot.style.display = 'none';
      if (btnLabel) btnLabel.style.display = 'none';
      if (!silent) {
        const curV = (data.current && data.current.version) || '1.0.0';
        if (headline) headline.textContent = `当前已是最新版本 (v${curV})`;
        if (notesBox && data.remote) {
          notesBox.textContent = data.remote.notes || '所有核心功能与热更代码均已是最新状态。';
        }
        if (applyBtn) applyBtn.style.display = 'none';
      }
    }
    if (!silent) _setUpdateModalProgress(false);
  } catch (e) {
    if (!silent) {
      if (headline) headline.textContent = '检查更新失败';
      if (notesBox) notesBox.textContent = '请检查网络连接，或使用「导入离线补丁 (.zip)」本地更新。';
      _setUpdateModalProgress(false);
    }
  } finally {
    if (checkBtn) checkBtn.disabled = false;
  }
}

async function _finishUpdateAndRestart(newVersion, filesCount) {
  const headline = document.getElementById('updateStatusHeadline');
  if (headline) headline.textContent = `✅ v${newVersion} 安装完成（${filesCount} 个文件），正在自动重启...`;
  _setUpdateModalProgress(true, 100, '正在重启 SceneGIF，请稍候 2 秒...');
  showToast(`已升级至 v${newVersion}，软件即将自动重启`);
  try {
    await fetch('/api/update/restart', { method: 'POST' });
  } catch (e) {}
}

async function runOnlineHotUpdate() {
  if (_updateBusy) return;
  if (state.isProcessing) {
    showToast('当前有视频正在拆解，请等待处理完成后再更新');
    return;
  }
  _updateBusy = true;
  const applyBtn = document.getElementById('updateApplyBtn');
  const checkBtn = document.getElementById('updateCheckNowBtn');
  const offlineBtn = document.getElementById('updateOfflineBtn');
  const headline = document.getElementById('updateStatusHeadline');
  if (applyBtn) applyBtn.disabled = true;
  if (checkBtn) checkBtn.disabled = true;
  if (offlineBtn) offlineBtn.disabled = true;
  if (headline) headline.textContent = `正在从 ${_updateSourceLabel(_selectedUpdateSource)} 下载并校验补丁...`;
  _setUpdateModalProgress(true, 45, '下载与安装中，请勿关闭窗口...');

  try {
    const resp = await fetch('/api/update/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source: _selectedUpdateSource }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error(data.error || '更新安装失败');
    }
    await _finishUpdateAndRestart(data.new_version || '最新版', data.files_count || 0);
  } catch (e) {
    _updateBusy = false;
    if (applyBtn) applyBtn.disabled = false;
    if (checkBtn) checkBtn.disabled = false;
    if (offlineBtn) offlineBtn.disabled = false;
    if (headline) headline.textContent = '更新失败（原版本未受任何影响）';
    _setUpdateModalProgress(false);
    showToast(`更新失败：${e.message || e}`);
  }
}

async function openExtensionFolderFromUpdate() {
  try {
    const resp = await fetch('/api/update/open-extension-dir', { method: 'POST' });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error(data.error || '无法打开插件目录');
    }
    showToast('已定位 browser_extension 文件夹，直接拖入浏览器扩展页即可');
  } catch (e) {
    showToast(`打开插件目录失败：${e.message || e}`);
  }
}

async function copyExtensionsUrlFromUpdate() {
  const url = 'chrome://extensions/';
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(url);
    } else {
      const ta = document.createElement('textarea');
      ta.value = url;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    showToast('已复制 chrome://extensions/，粘贴到浏览器地址栏打开即可');
  } catch (e) {
    showToast('请在浏览器地址栏输入 chrome://extensions/');
  }
}

function triggerOfflinePatchPicker() {
  if (_updateBusy) return;
  if (state.isProcessing) {
    showToast('当前有视频正在拆解，请等待处理完成后再导入补丁');
    return;
  }
  const input = document.getElementById('offlinePatchFileInput');
  if (input) {
    input.value = '';
    input.click();
  }
}

function initOfflinePatchInput() {
  const input = document.getElementById('offlinePatchFileInput');
  if (!input) return;
  input.addEventListener('change', async () => {
    const file = input.files && input.files[0];
    if (!file || _updateBusy) return;
    _updateBusy = true;
    const headline = document.getElementById('updateStatusHeadline');
    if (headline) headline.textContent = `正在安装离线补丁：${file.name}`;
    _setUpdateModalProgress(true, 60, '正在校验语法与安全性...');
    try {
      const resp = await fetch('/api/update/import-zip', {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || '离线补丁无效');
      }
      await _finishUpdateAndRestart(data.new_version || '最新版', data.files_count || 0);
    } catch (e) {
      _updateBusy = false;
      if (headline) headline.textContent = '离线补丁安装失败';
      _setUpdateModalProgress(false);
      showToast(`导入失败：${e.message || e}`);
    }
  });
}

// =========================================================
// Viral Script Rewrite Studio (v2: Product Profiles + Clean Left/Right Copywriting)
// =========================================================
const DEFAULT_FREE_RELAY_URL = 'https://scenegif-ai.tcylike.workers.dev/v1';
const REWRITE_PRESETS = {
  builtin_free: { label: '内置免费通道', base_url: DEFAULT_FREE_RELAY_URL, model: 'glm-4-flash' },
  zhipu: { label: '智谱 glm-4-flash', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-flash' },
  siliconflow: { label: '硅基流动 Qwen2.5-7B', base_url: 'https://api.siliconflow.cn/v1', model: 'Qwen/Qwen2.5-7B-Instruct' },
  deepseek: { label: 'DeepSeek', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  ollama: { label: '本地 Ollama', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:3b' },
};

let _rewriteStyle = 'light';
let _rewriteBusy = false;
let _rewriteProducts = [];
let _activeRewriteProductName = '';
let _rewriteVersions = [];
let _activeRewriteVerIdx = -1;

function _loadRewriteConfig() {
  try {
    const raw = localStorage.getItem('scenegif_rewrite_cfg');
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && (parsed.api_key || /127\.0\.0\.1|localhost|scenegif-ai\.tcylike\.workers\.dev/i.test(parsed.base_url || ''))) {
        return parsed;
      }
    }
  } catch (e) {}
  return {
    provider: 'builtin_free',
    base_url: DEFAULT_FREE_RELAY_URL,
    model: 'glm-4-flash',
    api_key: '',
  };
}

function saveRewriteConfig() {
  const keyEl = document.getElementById('rewriteApiKeyInput');
  const modelEl = document.getElementById('rewriteModelInput');
  const baseEl = document.getElementById('rewriteBaseUrlInput');
  const cfg = _loadRewriteConfig();
  cfg.api_key = keyEl ? keyEl.value.trim() : cfg.api_key;
  cfg.model = modelEl ? modelEl.value.trim() : cfg.model;
  cfg.base_url = baseEl ? baseEl.value.trim() : cfg.base_url;
  try { localStorage.setItem('scenegif_rewrite_cfg', JSON.stringify(cfg)); } catch (e) {}
  _updateRewriteApiBadge(cfg);
}

function _updateRewriteApiBadge(cfg) {
  const badge = document.getElementById('rewriteApiStatusBadge');
  if (!badge) return;
  const isBuiltIn = /scenegif-ai\.tcylike\.workers\.dev/i.test(cfg.base_url || '');
  const isLocal = /127\.0\.0\.1|localhost/i.test(cfg.base_url || '');
  if (isBuiltIn) {
    badge.textContent = '内置免费';
  } else if (cfg.api_key || isLocal) {
    badge.textContent = cfg.model || '已配置';
  } else {
    badge.textContent = '配置模型';
  }
}

function toggleRewriteApiPanel(forceOpen) {
  const panel = document.getElementById('rewriteApiPanel');
  if (!panel) return;
  const show = typeof forceOpen === 'boolean' ? forceOpen : (panel.style.display === 'none');
  panel.style.display = show ? 'flex' : 'none';
}

function applyRewritePreset(provider) {
  const p = REWRITE_PRESETS[provider];
  if (!p) return;
  const cfg = _loadRewriteConfig();
  cfg.provider = provider;
  cfg.base_url = p.base_url;
  cfg.model = p.model;
  try { localStorage.setItem('scenegif_rewrite_cfg', JSON.stringify(cfg)); } catch (e) {}
  const modelEl = document.getElementById('rewriteModelInput');
  const baseEl = document.getElementById('rewriteBaseUrlInput');
  if (modelEl) modelEl.value = p.model;
  if (baseEl) baseEl.value = p.base_url;
  document.querySelectorAll('.rewrite-preset-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.provider === provider);
  });
  _updateRewriteApiBadge(cfg);
}

function selectRewriteStyle(style) {
  _rewriteStyle = style || 'light';
  document.querySelectorAll('#rewriteStylePills .rewrite-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.style === _rewriteStyle);
  });
}

// --- Product Profile Library (5 rich fields persisted in preferences.json + localStorage) ---
function _loadRewriteProductsLocal() {
  try {
    const raw = localStorage.getItem('scenegif_rewrite_products');
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed;
    }
  } catch (e) {}
  return [];
}

function _persistRewriteProducts(list, activeName = '') {
  _rewriteProducts = Array.isArray(list) ? list : [];
  _activeRewriteProductName = activeName;
  try {
    localStorage.setItem('scenegif_rewrite_products', JSON.stringify(_rewriteProducts));
    localStorage.setItem('scenegif_rewrite_last_prod', _activeRewriteProductName || '');
  } catch (e) {}
  try {
    fetch('/api/preferences', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        rewrite_products: _rewriteProducts,
        rewrite_last_product: _activeRewriteProductName || '',
      }),
    }).catch(() => {});
  } catch (e) {}
}

async function _syncRewriteProductsFromServer() {
  _rewriteProducts = _loadRewriteProductsLocal();
  try {
    _activeRewriteProductName = localStorage.getItem('scenegif_rewrite_last_prod') || '';
  } catch (e) {}
  try {
    const resp = await fetch('/api/preferences');
    if (resp.ok) {
      const data = await resp.json();
      const prefs = (data && data.preferences) || {};
      if (Array.isArray(prefs.rewrite_products) && prefs.rewrite_products.length > 0) {
        const byName = new Map();
        prefs.rewrite_products.forEach(p => { if (p && p.name) byName.set(p.name, p); });
        _rewriteProducts.forEach(p => { if (p && p.name && !byName.has(p.name)) byName.set(p.name, p); });
        _rewriteProducts = Array.from(byName.values());
        try { localStorage.setItem('scenegif_rewrite_products', JSON.stringify(_rewriteProducts)); } catch (e) {}
      }
      if (prefs.rewrite_last_product && !_activeRewriteProductName) {
        _activeRewriteProductName = prefs.rewrite_last_product;
      }
    }
  } catch (e) {}
}

function _readProductForm() {
  return {
    name: (document.getElementById('rewriteProductInput')?.value || '').trim(),
    price: (document.getElementById('rewritePriceInput')?.value || '').trim(),
    audience: (document.getElementById('rewriteAudienceInput')?.value || '').trim(),
    forbidden: (document.getElementById('rewriteForbiddenInput')?.value || '').trim(),
    points: (document.getElementById('rewritePointsInput')?.value || '').trim(),
  };
}

function _fillProductForm(prod) {
  const p = prod || {};
  const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v || ''; };
  setVal('rewriteProductInput', p.name);
  setVal('rewritePriceInput', p.price);
  setVal('rewriteAudienceInput', p.audience);
  setVal('rewriteForbiddenInput', p.forbidden);
  setVal('rewritePointsInput', p.points);
}

function _renderProfileSummary() {
  const sumEl = document.getElementById('rewriteProfileSummary');
  if (!sumEl) return;
  const p = _readProductForm();
  if (!p.name) {
    sumEl.style.display = 'none';
    return;
  }
  const bits = [`当前产品：${p.name}`];
  if (p.audience) bits.push(`人群：${p.audience}`);
  if (p.points) bits.push(`卖点：${p.points}`);
  if (p.price) bits.push(`价格：${p.price}`);
  if (p.forbidden) bits.push(`禁用词：${p.forbidden}`);
  sumEl.textContent = bits.join('  ·  ');
}

function toggleProductProfileEditor(forceOpen) {
  const editor = document.getElementById('rewriteProfileEditor');
  const sumEl = document.getElementById('rewriteProfileSummary');
  const btn = document.getElementById('rewriteToggleProfileBtn');
  if (!editor) return;
  const show = typeof forceOpen === 'boolean' ? forceOpen : (editor.style.display === 'none');
  editor.style.display = show ? 'block' : 'none';
  if (sumEl) {
    _renderProfileSummary();
    sumEl.style.display = (!show && _readProductForm().name) ? 'block' : 'none';
  }
  if (btn) btn.textContent = show ? '收起档案' : '编辑档案';
}

function startNewProductProfile() {
  _activeRewriteProductName = '';
  _fillProductForm({});
  renderRewriteProductChips();
  toggleProductProfileEditor(true);
  document.getElementById('rewriteProductInput')?.focus();
}

function renderRewriteProductChips() {
  const container = document.getElementById('rewriteProductsChips');
  const searchEl = document.getElementById('rewriteProductSearch');
  if (!container) return;
  if (searchEl) {
    searchEl.style.display = _rewriteProducts.length >= 6 ? 'inline-block' : 'none';
  }
  const kw = (searchEl && searchEl.value || '').trim().toLowerCase();
  const list = kw
    ? _rewriteProducts.filter(p =>
        (p.name || '').toLowerCase().includes(kw) ||
        (p.points || '').toLowerCase().includes(kw) ||
        (p.audience || '').toLowerCase().includes(kw)
      )
    : _rewriteProducts;

  if (list.length === 0) {
    container.innerHTML = `<span class="rewrite-products-empty">${_rewriteProducts.length === 0 ? '暂无已存产品，填好下方档案保存即可一键复用' : '无匹配产品'}</span>`;
    return;
  }
  container.innerHTML = '';
  list.forEach(prod => {
    const chip = document.createElement('div');
    chip.className = `rewrite-prod-chip${prod.name === _activeRewriteProductName ? ' active' : ''}`;
    chip.title = [prod.name, prod.audience && `人群：${prod.audience}`, prod.points && `卖点：${prod.points}`, prod.price && `价格：${prod.price}`, prod.forbidden && `禁用词：${prod.forbidden}`].filter(Boolean).join('\n');
    chip.innerHTML = `
      <span class="rewrite-prod-chip-name">${escapeHtml(prod.name)}</span>
      <span class="rewrite-prod-chip-del" title="删除此产品">×</span>
    `;
    chip.addEventListener('click', (ev) => {
      if (ev.target && ev.target.classList.contains('rewrite-prod-chip-del')) {
        ev.stopPropagation();
        deleteProductFromLibrary(prod.name);
        return;
      }
      selectProductFromLibrary(prod.name);
    });
    container.appendChild(chip);
  });
}

function selectProductFromLibrary(name) {
  const found = _rewriteProducts.find(p => p.name === name);
  if (!found) return;
  _activeRewriteProductName = found.name;
  _fillProductForm(found);
  try { localStorage.setItem('scenegif_rewrite_last_prod', found.name); } catch (e) {}
  renderRewriteProductChips();
  toggleProductProfileEditor(false);
  _checkForbiddenWordsLive();
}

function saveCurrentProductToLibrary(showFeedback = true) {
  const p = _readProductForm();
  if (!p.name) {
    if (showFeedback) showToast('请先填写「产品名称」再保存');
    document.getElementById('rewriteProductInput')?.focus();
    return false;
  }
  const next = _rewriteProducts.filter(item => item.name !== p.name);
  next.unshift({ ...p, updated_at: Date.now() });
  _persistRewriteProducts(next.slice(0, 50), p.name);
  renderRewriteProductChips();
  if (showFeedback) {
    toggleProductProfileEditor(false);
    showToast(`💾 已保存产品档案：${p.name}`);
  }
  return true;
}

function deleteProductFromLibrary(name) {
  const next = _rewriteProducts.filter(p => p.name !== name);
  const nextActive = _activeRewriteProductName === name ? (next[0] ? next[0].name : '') : _activeRewriteProductName;
  _persistRewriteProducts(next, nextActive);
  renderRewriteProductChips();
  if (nextActive) {
    selectProductFromLibrary(nextActive);
  } else {
    _fillProductForm({});
    toggleProductProfileEditor(true);
  }
  showToast(`已移除产品：${name}`);
}

// --- Original Text Assembly, Word Stats & Multi-Version History ---
function _buildWorkbenchFullScriptText() {
  const fullEl = document.getElementById('wbFullScriptText');
  if (fullEl && fullEl.value && fullEl.value.trim()) {
    return fullEl.value.trim();
  }
  const scenes = (currentWorkbenchData && currentWorkbenchData.scenes) || [];
  const lines = [];
  scenes.forEach((s, idx) => {
    const num = s.index || (idx + 1);
    const el = document.getElementById(`scene-text-${num}`);
    const t = (el ? el.value : (s.golden_quote || s.text || '')).trim();
    if (t) lines.push(t);
  });
  return lines.join('\n');
}

function _countChars(str) {
  return (str || '').replace(/\s+/g, '').length;
}

function updateRewriteWordStats() {
  const orig = document.getElementById('rewriteOrigTextarea')?.value || '';
  const nw = document.getElementById('rewriteNewTextarea')?.value || '';
  const origLen = _countChars(orig);
  const newLen = _countChars(nw);
  const origSec = Math.max(1, Math.round(origLen / 4.5));
  const origStat = document.getElementById('rewriteOrigStat');
  const newStat = document.getElementById('rewriteNewStat');
  if (origStat) origStat.textContent = origLen ? `${origLen} 字 · 约 ${origSec} 秒` : '0 字';
  if (newStat) {
    if (!newLen) {
      newStat.textContent = '等待生成';
    } else {
      const diff = newLen - origLen;
      const diffStr = diff === 0 ? '字数一致' : (diff > 0 ? `+${diff} 字` : `${diff} 字`);
      const newSec = Math.max(1, Math.round(newLen / 4.5));
      newStat.textContent = `${newLen} 字（${diffStr}）· 约 ${newSec} 秒`;
    }
  }
}

function _checkForbiddenWordsLive() {
  const warnEl = document.getElementById('rewriteForbiddenWarn');
  if (!warnEl) return;
  const forbiddenRaw = (document.getElementById('rewriteForbiddenInput')?.value || '').trim();
  const nw = (document.getElementById('rewriteNewTextarea')?.value || '').toLowerCase();
  if (!forbiddenRaw || !nw) {
    warnEl.style.display = 'none';
    return;
  }
  const words = forbiddenRaw.split(/[,，、;；\n\s]+/).map(w => w.trim()).filter(Boolean);
  const hits = words.filter(w => nw.includes(w.toLowerCase()));
  if (hits.length > 0) {
    warnEl.textContent = `⚠️ 检测到禁用词红线：${hits.join('、')}（建议直接修改或再生成一版）`;
    warnEl.style.display = 'block';
  } else {
    warnEl.style.display = 'none';
  }
}

function onRewriteNewTextEdit() {
  const ta = document.getElementById('rewriteNewTextarea');
  if (ta && _activeRewriteVerIdx >= 0 && _rewriteVersions[_activeRewriteVerIdx]) {
    _rewriteVersions[_activeRewriteVerIdx].text = ta.value;
  }
  updateRewriteWordStats();
  _checkForbiddenWordsLive();
}

function _renderRewriteVersionTabs() {
  const wrap = document.getElementById('rewriteVersionTabs');
  if (!wrap) return;
  wrap.innerHTML = '';
  if (_rewriteVersions.length <= 1) return;
  _rewriteVersions.forEach((ver, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `rewrite-ver-tab${idx === _activeRewriteVerIdx ? ' active' : ''}`;
    btn.textContent = `第${idx + 1}版`;
    btn.onclick = () => {
      _activeRewriteVerIdx = idx;
      const ta = document.getElementById('rewriteNewTextarea');
      if (ta) ta.value = ver.text || '';
      _renderRewriteVersionTabs();
      updateRewriteWordStats();
      _checkForbiddenWordsLive();
    };
    wrap.appendChild(btn);
  });
}

async function openRewriteModal() {
  if (!currentWorkbenchData || !Array.isArray(currentWorkbenchData.scenes) || currentWorkbenchData.scenes.length === 0) {
    showToast('当前工作台暂无可仿写的文案');
    return;
  }
  const overlay = document.getElementById('rewriteModalOverlay');
  if (!overlay) return;
  overlay.style.display = 'flex';

  const cfg = _loadRewriteConfig();
  const keyEl = document.getElementById('rewriteApiKeyInput');
  const modelEl = document.getElementById('rewriteModelInput');
  const baseEl = document.getElementById('rewriteBaseUrlInput');
  if (keyEl) keyEl.value = cfg.api_key || '';
  if (modelEl) modelEl.value = cfg.model || REWRITE_PRESETS.zhipu.model;
  if (baseEl) baseEl.value = cfg.base_url || REWRITE_PRESETS.zhipu.base_url;
  document.querySelectorAll('.rewrite-preset-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.provider === (cfg.provider || 'zhipu'));
  });
  _updateRewriteApiBadge(cfg);

  const sub = document.getElementById('rewriteModalSub');
  if (sub) {
    sub.textContent = `参考原片：${currentWorkbenchData.video_filename || '视频'} · 左原爆款文案 ↔ 右仿写新文案`;
  }

  const origTa = document.getElementById('rewriteOrigTextarea');
  if (origTa) origTa.value = _buildWorkbenchFullScriptText();
  const newTa = document.getElementById('rewriteNewTextarea');

  // Restore saved rewrite versions for this exact video if any exist
  _rewriteVersions = [];
  _activeRewriteVerIdx = -1;
  try {
    const savedHist = localStorage.getItem(`scenegif_rw_hist_${currentWorkbenchData.job_id}`);
    if (savedHist) {
      const arr = JSON.parse(savedHist);
      if (Array.isArray(arr) && arr.length > 0) {
        _rewriteVersions = arr;
        _activeRewriteVerIdx = arr.length - 1;
      }
    }
  } catch (e) {}
  if (newTa) {
    newTa.value = (_activeRewriteVerIdx >= 0 && _rewriteVersions[_activeRewriteVerIdx])
      ? (_rewriteVersions[_activeRewriteVerIdx].text || '')
      : '';
  }
  _renderRewriteVersionTabs();
  const runBtn = document.getElementById('rewriteRunBtn');
  if (runBtn) runBtn.textContent = _rewriteVersions.length > 0 ? '↻ 再生成一版' : '✨ 开始仿写';

  await _syncRewriteProductsFromServer();
  renderRewriteProductChips();
  if (_rewriteProducts.length > 0) {
    const target = _rewriteProducts.find(p => p.name === _activeRewriteProductName) || _rewriteProducts[0];
    if (target) {
      selectProductFromLibrary(target.name);
    }
  } else {
    _fillProductForm({});
    toggleProductProfileEditor(true);
  }
  updateRewriteWordStats();
  _checkForbiddenWordsLive();
}

function closeRewriteModal() {
  if (_rewriteBusy) return;
  const overlay = document.getElementById('rewriteModalOverlay');
  if (overlay) overlay.style.display = 'none';
}

async function runAiScriptRewrite() {
  if (_rewriteBusy) return;
  const origText = (document.getElementById('rewriteOrigTextarea')?.value || '').trim();
  if (!origText) {
    showToast('左侧原爆款文案为空，请先输入或提取文案');
    return;
  }
  const product = _readProductForm();
  if (!product.name) {
    toggleProductProfileEditor(true);
    showToast('请先填写「产品名称」');
    document.getElementById('rewriteProductInput')?.focus();
    return;
  }
  // Auto-save/update product profile silently
  saveCurrentProductToLibrary(false);
  toggleProductProfileEditor(false);
  saveRewriteConfig();

  const cfg = _loadRewriteConfig();
  const isNoKeyOk = /127\.0\.0\.1|localhost|scenegif-ai\.tcylike\.workers\.dev/i.test(cfg.base_url || '');
  if (!cfg.api_key && !isNoKeyOk) {
    toggleRewriteApiPanel(true);
    showToast('请先在顶部「⚙️ 模型接口」填入 API Key');
    return;
  }

  const runBtn = document.getElementById('rewriteRunBtn');
  const newStat = document.getElementById('rewriteNewStat');
  _rewriteBusy = true;
  if (runBtn) {
    runBtn.disabled = true;
    runBtn.textContent = '⏳ 正在仿写...';
  }
  if (newStat) newStat.textContent = `正在调用 ${cfg.model || 'AI'} 生成...`;

  try {
    const resp = await fetch('/api/script/rewrite', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        original_text: origText,
        product,
        style: _rewriteStyle,
        base_url: cfg.base_url,
        api_key: cfg.api_key,
        model: cfg.model,
      }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error(data.error || '仿写失败');
    }
    const newText = data.rewritten_text || '';
    _rewriteVersions.push({ text: newText, model: data.model || 'glm-4-flash' });
    if (_rewriteVersions.length > 5) _rewriteVersions.shift();
    _activeRewriteVerIdx = _rewriteVersions.length - 1;
    try {
      if (currentWorkbenchData && currentWorkbenchData.job_id) {
        localStorage.setItem(`scenegif_rw_hist_${currentWorkbenchData.job_id}`, JSON.stringify(_rewriteVersions));
      }
    } catch (e) {}

    const newTa = document.getElementById('rewriteNewTextarea');
    if (newTa) newTa.value = newText;
    _renderRewriteVersionTabs();
    updateRewriteWordStats();
    _checkForbiddenWordsLive();
    showToast(`✨ 第 ${_rewriteVersions.length} 版仿写已生成！`);
  } catch (e) {
    if (newStat) newStat.textContent = '生成失败';
    showToast(`仿写失败：${e.message || e}`);
  } finally {
    _rewriteBusy = false;
    if (runBtn) {
      runBtn.disabled = false;
      runBtn.textContent = _rewriteVersions.length > 0 ? '↻ 再生成一版' : '✨ 开始仿写';
    }
  }
}

function copyRewrittenFullScript() {
  const txt = (document.getElementById('rewriteNewTextarea')?.value || '').trim();
  if (!txt) {
    showToast('右侧暂无可复制的新文案');
    return;
  }
  copyToClipboard(txt, '📋 已复制仿写新文案！');
}

async function exportRewrittenExcel() {
  const origText = (document.getElementById('rewriteOrigTextarea')?.value || '').trim();
  const newText = (document.getElementById('rewriteNewTextarea')?.value || '').trim();
  if (!newText) {
    showToast('请先生成仿写新文案再导出');
    return;
  }
  const product = _readProductForm();
  try {
    const resp = await fetch('/api/script/export-excel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        video_name: (currentWorkbenchData && currentWorkbenchData.video_filename) || '',
        product,
        original_text: origText,
        rewritten_text: newText,
      }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || '导出失败');
    showToast(`📊 已导出：${data.filename}`);
  } catch (e) {
    showToast(`导出 Excel 失败：${e.message || e}`);
  }
}

// =========================================================
// Viral Script Breakdown Analysis Modal (VLM Grid + Script)
// =========================================================
let _lastScriptAnalysisReport = null;
let _scriptAnalysisBusy = false;

function openScriptAnalysisModal() {
  if (!currentWorkbenchData || !currentWorkbenchData.job_id) {
    showToast('当前工作台暂无可分析的视频');
    return;
  }
  const overlay = document.getElementById('scriptAnalysisModalOverlay');
  if (!overlay) return;
  overlay.style.display = 'flex';
  const sub = document.getElementById('scriptAnalysisSub');
  if (sub) {
    sub.textContent = `当前分析：${currentWorkbenchData.video_filename || '视频'}（共 ${(currentWorkbenchData.scenes || []).length} 镜）`;
  }
  // If already analyzed and cached on this video, display immediately without re-running!
  if (currentWorkbenchData.script_analysis && currentWorkbenchData.script_analysis.formula) {
    _lastScriptAnalysisReport = currentWorkbenchData.script_analysis;
    _renderScriptAnalysisReport(_lastScriptAnalysisReport);
    return;
  }
  runScriptAnalysis(false);
}

function closeScriptAnalysisModal() {
  if (_scriptAnalysisBusy) return;
  const overlay = document.getElementById('scriptAnalysisModalOverlay');
  if (overlay) overlay.style.display = 'none';
}

function _cleanAnalysisFieldText(rawVal) {
  if (!rawVal) return '';
  if (typeof rawVal === 'object') {
    const vals = Array.isArray(rawVal) ? rawVal : Object.values(rawVal);
    return vals.map((v, i) => `${i + 1}. ${String(v || '').trim()}`).filter(Boolean).join('\n');
  }
  const s = String(rawVal).trim();
  // Clean previously cached Python-dict string like {'step1': '...', 'step2': '...'}
  if (/^\{['"]step\d+['"]\s*:/i.test(s) || /^\{['"].+['"]\s*:\s*['"]/.test(s)) {
    const matches = Array.from(s.matchAll(/:\s*['"]([^'"]+)['"]/g)).map(m => m[1].trim()).filter(Boolean);
    if (matches.length > 0) {
      return matches.map((m, i) => `${i + 1}. ${m}`).join('\n');
    }
  }
  return s;
}

function _renderScriptAnalysisReport(rep) {
  const body = document.getElementById('scriptAnalysisBody');
  if (!body) return;
  if (!rep) {
    body.innerHTML = '<div class="analysis-loading">暂无分析结果</div>';
    return;
  }
  const sections = [
    { key: 'formula', title: '🔥 核心爆款公式', cls: 'is-formula' },
    { key: 'hook_3s', title: '⚡ 黄金前 3 秒留人拆解', cls: '' },
    { key: 'structure', title: '📈 全片情绪与转化节奏', cls: '' },
    { key: 'selling_strategy', title: '💎 核心说服力与信任背书', cls: '' },
    { key: 'reusable_template', title: '🎯 换自己产品的可复用拍摄套路', cls: '' },
  ];
  body.innerHTML = sections
    .map(s => ({ ...s, text: _cleanAnalysisFieldText(rep[s.key]) }))
    .filter(s => s.text)
    .map(s => `
      <div class="analysis-card ${s.cls}">
        <div class="analysis-card-title">${s.title}</div>
        <div class="analysis-card-text">${escapeHtml(s.text)}</div>
      </div>
    `).join('');
}

async function runScriptAnalysis(force = false) {
  if (_scriptAnalysisBusy || !currentWorkbenchData || !currentWorkbenchData.job_id) return;
  const body = document.getElementById('scriptAnalysisBody');
  const rerunBtn = document.getElementById('scriptAnalysisRerunBtn');
  const cfg = _loadRewriteConfig();

  _scriptAnalysisBusy = true;
  if (rerunBtn) rerunBtn.disabled = true;
  if (body) body.innerHTML = '<div class="analysis-loading">⏳ 正在结合全片画面拼图与口播台词深度拆解，约需 10–15 秒...</div>';

  try {
    const resp = await fetch('/api/jobs/script-analysis', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: currentWorkbenchData.job_id,
        base_url: cfg.base_url || '',
        api_key: cfg.api_key || '',
        model: cfg.model || '',
        force: Boolean(force),
      }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error(data.error || '脚本分析失败');
    }
    _lastScriptAnalysisReport = data.report;
    if (currentWorkbenchData) {
      currentWorkbenchData.script_analysis = data.report;
      _renderWorkbenchFormulaBanner(currentWorkbenchData);
    }
    _renderScriptAnalysisReport(data.report);
  } catch (e) {
    if (body) {
      body.innerHTML = `<div class="analysis-loading" style="color:#ef4444;">❌ ${escapeHtml(e.message || String(e))}</div>`;
    }
  } finally {
    _scriptAnalysisBusy = false;
    if (rerunBtn) rerunBtn.disabled = false;
  }
}

function copyScriptAnalysisReport() {
  if (!_lastScriptAnalysisReport) {
    showToast('暂无可复制的拆解报告');
    return;
  }
  const r = _lastScriptAnalysisReport;
  const txt = [
    `【爆款脚本拆解】${(currentWorkbenchData && currentWorkbenchData.video_filename) || ''}`,
    '',
    `🔥 核心爆款公式：\n${r.formula || ''}`,
    '',
    `⚡ 黄金前 3 秒留人拆解：\n${r.hook_3s || ''}`,
    '',
    `📈 全片情绪与转化节奏：\n${r.structure || ''}`,
    '',
    `💎 核心说服力与信任背书：\n${r.selling_strategy || ''}`,
    '',
    `🎯 可复用拍摄套路：\n${r.reusable_template || ''}`,
  ].join('\n');
  copyToClipboard(txt, '📋 已复制完整爆款脚本拆解报告！');
}

// =========================================================
// Per-Scene Tag Picker Popover (Select existing / AI / custom tags)
// =========================================================
let _activeTagPickerSceneIdx = null;

function closeSceneTagPicker() {
  const existing = document.getElementById('sceneTagPickerPopover');
  if (existing) existing.remove();
  _activeTagPickerSceneIdx = null;
}

function _rerenderSceneTagRow(sceneIndex) {
  const row = document.getElementById(`tags-row-${sceneIndex}`);
  if (!row) return;
  const raw = (sceneSelectedTags[sceneIndex] || '').trim();
  const list = raw ? raw.split(',').map(x => x.trim()).filter(Boolean) : [];
  const pillsHtml = list.length > 0
    ? list.map(tag => `
        <button class="scene-tag-btn selected ${_getTagStageClass(tag)}"
                data-tag-val="${escapeHtml(tag)}"
                title="点击可移除此标签"
                onclick="handleSelectSceneTag(${sceneIndex}, '${escapeJsString(tag)}')">${escapeHtml(tag)} <span style="opacity:0.6;font-size:10px;margin-left:2px;">×</span></button>
      `).join('')
    : '<span style="font-size: 11px; color: var(--text-tertiary, var(--text-secondary));">暂无标签</span>';
  row.innerHTML = `
    <span style="font-size: 11px; color: var(--text-secondary); margin-right: 4px;">AI 标签:</span>
    ${pillsHtml}
    <button class="scene-tag-btn scene-tag-add-btn" onclick="openSceneTagPicker(event, ${sceneIndex})" title="为当前镜头选择或新增标签">+</button>
  `;
}

function _collectAvailableTagsForPicker() {
  const videoTags = [];
  const seenVideo = new Set();
  if (currentWorkbenchData && Array.isArray(currentWorkbenchData.scenes)) {
    currentWorkbenchData.scenes.forEach(s => {
      const raw = (s.tags !== undefined && s.tags !== null) ? String(s.tags) : (sceneSelectedTags[s.index] || '');
      raw.split(',').map(x => x.trim()).filter(Boolean).forEach(t => {
        if (!seenVideo.has(t)) {
          seenVideo.add(t);
          videoTags.push(t);
        }
      });
    });
  }
  const rawPresets = (typeof currentPresetTags !== 'undefined' && Array.isArray(currentPresetTags)) ? currentPresetTags : [];
  const presetList = rawPresets
    .map(item => (typeof item === 'string' ? item : (item && item.tag) || ''))
    .filter(t => t && !seenVideo.has(t));
  return { videoTags, presetList };
}

function _toggleTagForSceneFromPicker(sceneIndex, tag, btnEl) {
  handleSelectSceneTag(sceneIndex, tag);
  _rerenderSceneTagRow(sceneIndex);
  if (btnEl) {
    const curList = (sceneSelectedTags[sceneIndex] || '').split(',').map(x => x.trim()).filter(Boolean);
    btnEl.classList.toggle('selected', curList.includes(tag));
  }
}

async function _addCustomTagFromPicker(sceneIndex) {
  const input = document.getElementById('sceneTagPickerInput');
  if (!input) return;
  const val = input.value.trim().replace(/[,，]/g, '');
  if (!val) return;
  const curList = (sceneSelectedTags[sceneIndex] || '').split(',').map(x => x.trim()).filter(Boolean);
  if (!curList.includes(val)) {
    handleSelectSceneTag(sceneIndex, val);
    _rerenderSceneTagRow(sceneIndex);
  }
  // Persist to user's preset dictionary if not already present
  const existingNames = (typeof currentPresetTags !== 'undefined' && Array.isArray(currentPresetTags))
    ? currentPresetTags.map(x => (typeof x === 'string' ? x : (x && x.tag) || ''))
    : [];
  if (!existingNames.includes(val)) {
    try {
      const res = await fetch('/api/tags/presets/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tag: val }),
      });
      if (res.ok) {
        const d = await res.json();
        if (Array.isArray(d.tags)) currentPresetTags = d.tags;
      }
    } catch (_) {}
  }
  input.value = '';
  // Re-open refreshed picker in place
  const addBtn = document.querySelector(`#tags-row-${sceneIndex} .scene-tag-add-btn`);
  if (addBtn) {
    openSceneTagPicker({ stopPropagation: () => {}, currentTarget: addBtn }, sceneIndex, true);
  }
}

function openSceneTagPicker(ev, sceneIndex, forceKeepOpen = false) {
  if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
  const anchorBtn = ev && ev.currentTarget;
  if (!forceKeepOpen && _activeTagPickerSceneIdx === sceneIndex && document.getElementById('sceneTagPickerPopover')) {
    closeSceneTagPicker();
    return;
  }
  closeSceneTagPicker();
  _activeTagPickerSceneIdx = sceneIndex;

  const curList = (sceneSelectedTags[sceneIndex] || '').split(',').map(x => x.trim()).filter(Boolean);
  const { videoTags, presetList } = _collectAvailableTagsForPicker();

  const pop = document.createElement('div');
  pop.id = 'sceneTagPickerPopover';
  pop.className = 'scene-tag-picker-popover';
  pop.addEventListener('click', (e) => e.stopPropagation());

  const renderGroup = (title, tags) => {
    if (!tags || tags.length === 0) return '';
    return `
      <div class="scene-tag-picker-group">
        <div class="scene-tag-picker-group-title">${title}</div>
        <div class="scene-tag-picker-chips">
          ${tags.map(t => `
            <button type="button" class="scene-tag-btn ${curList.includes(t) ? `selected ${_getTagStageClass(t)}` : ''}"
                    data-picker-tag="${escapeHtml(t)}">${escapeHtml(t)}</button>
          `).join('')}
        </div>
      </div>
    `;
  };

  pop.innerHTML = `
    <div class="scene-tag-picker-top">
      <input type="text" id="sceneTagPickerInput" class="scene-tag-picker-input" placeholder="输入新标签按回车添加..." autocomplete="off">
      <button type="button" class="scene-tag-picker-add-ok" id="sceneTagPickerAddOk">添加</button>
    </div>
    ${renderGroup('本视频已用标签', videoTags)}
    ${renderGroup('常用词库标签', presetList)}
    <div class="scene-tag-picker-footer">
      <button type="button" class="scene-tag-picker-manage" onclick="closeSceneTagPicker(); openTagPresetModal();">管理词库</button>
      <button type="button" class="scene-tag-picker-close" onclick="closeSceneTagPicker()">完成</button>
    </div>
  `;

  document.body.appendChild(pop);

  // Position cleanly near the "+" button within viewport bounds
  if (anchorBtn && typeof anchorBtn.getBoundingClientRect === 'function') {
    const r = anchorBtn.getBoundingClientRect();
    const popW = 300;
    const popH = pop.offsetHeight || 220;
    let left = r.left;
    if (left + popW > window.innerWidth - 14) left = window.innerWidth - popW - 14;
    if (left < 12) left = 12;
    let top = r.bottom + 6;
    if (top + popH > window.innerHeight - 14) top = Math.max(12, r.top - popH - 6);
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
  }

  pop.querySelectorAll('[data-picker-tag]').forEach(btn => {
    btn.addEventListener('click', () => {
      const tag = btn.getAttribute('data-picker-tag');
      _toggleTagForSceneFromPicker(sceneIndex, tag, btn);
    });
  });

  const inp = pop.querySelector('#sceneTagPickerInput');
  const addOk = pop.querySelector('#sceneTagPickerAddOk');
  if (addOk) addOk.addEventListener('click', () => _addCustomTagFromPicker(sceneIndex));
  if (inp) {
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        _addCustomTagFromPicker(sceneIndex);
      } else if (e.key === 'Escape') {
        closeSceneTagPicker();
      }
    });
    setTimeout(() => inp.focus(), 30);
  }
}

document.addEventListener('click', () => {
  if (document.getElementById('sceneTagPickerPopover')) {
    closeSceneTagPicker();
  }
});

// Initialize on Startup
let hasInitialized = false;
function initializeApp() {
  if (hasInitialized) return;
  hasInitialized = true;
  loadPreferences();
  fetchPresetTags();
  fetchFavoritesList();
  fetchStorageSummary();
  checkUrlParameters();
  startExtensionInboxPoller();
  initOfflinePatchInput();
  fetchLocalVersionInfo();
  if (!document.body.classList.contains('standalone-mode')) {
    setTimeout(() => runUpdateCheck(true), 2600);
  }
}

document.addEventListener('DOMContentLoaded', initializeApp);
if (document.readyState !== 'loading') {
  initializeApp();
}


// ================= Local AI Model Manager (Domestic Mirrors) =================
let _modelPollTimer = null;

function _renderSidebarModelBadge(data) {
  const badge = document.getElementById('sidebarModelBadge');
  if (!badge || !data) return;
  const models = data.models || [];
  const installedCnt = models.filter(m => m.installed).length;
  const missingRec = Number(data.missing_recommended || 0);
  const anyDownloading = models.some(m => m.download && (m.download.status === 'downloading' || m.download.status === 'extracting'));
  if (anyDownloading) {
    badge.textContent = '下载中...';
    badge.style.background = 'rgba(37,99,235,0.16)';
    badge.style.color = '#3b82f6';
  } else if (missingRec > 0) {
    badge.textContent = `缺 ${missingRec} 个`;
    badge.style.background = 'rgba(245,158,11,0.18)';
    badge.style.color = '#f59e0b';
  } else {
    badge.textContent = `${installedCnt}/${models.length} 就绪`;
    badge.style.background = 'rgba(52,199,89,0.14)';
    badge.style.color = '#22c55e';
  }
}

function _renderModelManagerModal(data) {
  const listEl = document.getElementById('modelManagerList');
  const diskEl = document.getElementById('modelManagerDiskSummary');
  const dlAllBtn = document.getElementById('modelDownloadAllBtn');
  const legacyBanner = document.getElementById('modelLegacyBanner');
  const legacyText = document.getElementById('modelLegacyText');
  if (!listEl || !data) return;

  const models = data.models || [];
  const installedCnt = models.filter(m => m.installed).length;
  const missingRec = Number(data.missing_recommended || 0);
  if (diskEl) {
    diskEl.innerHTML = `已安装 <b>${installedCnt}/${models.length}</b> 个模型 · 占用 <b>${data.total_disk_mb || 0} MB</b>`;
  }
  if (dlAllBtn) {
    dlAllBtn.style.display = missingRec > 0 ? 'inline-flex' : 'none';
  }
  if (legacyBanner && legacyText) {
    const leg = data.legacy || { items: [], total_mb: 0 };
    if (leg.items && leg.items.length > 0) {
      legacyBanner.style.display = 'flex';
      legacyText.textContent = `检测到 ${leg.items.length} 个旧版遗留模型（共 ${leg.total_mb} MB），可一键清理释放空间`;
    } else {
      legacyBanner.style.display = 'none';
    }
  }

  listEl.innerHTML = models.map(m => {
    const dl = m.download || {};
    const isBusy = dl.status === 'downloading' || dl.status === 'extracting';
    const isErr = dl.status === 'error';
    const pct = Math.max(0, Math.min(100, Number(dl.percent || 0)));
    const badgeColor = m.recommended ? 'background:rgba(37,99,235,0.14);color:#3b82f6;' : 'background:rgba(128,128,128,0.14);color:var(--text-secondary);';
    const statusHtml = m.installed
      ? `<span style="font-size:11px;color:#22c55e;font-weight:600;">已安装 (${m.disk_mb || m.size_mb} MB)</span>`
      : isBusy
        ? `<span style="font-size:11px;color:#3b82f6;font-weight:600;">${dl.status === 'extracting' ? '解压校验中...' : `下载中 ${pct.toFixed(1)}% · ${dl.speed_mbps || 0} MB/s`}</span>`
        : isErr
          ? `<span style="font-size:11px;color:#ef4444;font-weight:600;">下载中断（支持断点续传）</span>`
          : `<span style="font-size:11px;color:var(--text-secondary);">未安装 · 约 ${m.size_mb} MB</span>`;

    const actionHtml = isBusy
      ? `<button type="button" class="mini-tool-btn" onclick="handleCancelModelDownload('${m.id}')">取消</button>`
      : m.installed
        ? `<button type="button" class="mini-tool-btn" onclick="handleDeleteModel('${m.id}', '${escapeJsString(m.name)}')" title="删除此模型释放磁盘空间">删除</button>`
        : `<button type="button" class="app-dialog-btn primary" style="padding:5px 12px;font-size:12px;" onclick="handleDownloadModel('${m.id}')">${isErr ? '继续下载' : '国内源下载'}</button>`;

    const progressHtml = isBusy ? `
      <div style="margin-top:8px;">
        <div style="height:6px;border-radius:999px;background:rgba(128,128,128,0.18);overflow:hidden;">
          <div style="height:100%;width:${pct}%;background:linear-gradient(90deg,#2563eb,#38bdf8);transition:width 0.3s ease;"></div>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-secondary);margin-top:4px;">
          <span>${escapeHtml(dl.mirror_used || m.mirror_label)} · ${escapeHtml(dl.current_file || '')}</span>
          <span>${dl.downloaded_mb || 0} / ${dl.total_mb || m.size_mb} MB</span>
        </div>
      </div>
    ` : (isErr && dl.error ? `<div style="margin-top:6px;font-size:11px;color:#ef4444;">${escapeHtml(dl.error)}</div>` : '');

    return `
      <div style="padding:12px 14px;border-radius:11px;border:1px solid var(--border-color);background:var(--bg-card, var(--bg-primary));text-align:left;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span style="font-size:13.5px;font-weight:700;color:var(--text-primary);">${escapeHtml(m.name)}</span>
            <span style="font-size:10.5px;padding:1px 7px;border-radius:999px;font-weight:600;${badgeColor}">${escapeHtml(m.badge)}</span>
            <span style="font-size:10.5px;padding:1px 7px;border-radius:999px;background:rgba(16,185,129,0.12);color:#10b981;">${escapeHtml(m.mirror_label)}</span>
          </div>
          <div style="flex-shrink:0;">${actionHtml}</div>
        </div>
        <div style="font-size:12px;color:var(--text-secondary);margin-top:5px;line-height:1.45;">${escapeHtml(m.description)}</div>
        <div style="margin-top:6px;">${statusHtml}</div>
        ${progressHtml}
      </div>
    `;
  }).join('');
}

async function refreshModelManagerStatus(showMissingToast = false) {
  try {
    const res = await fetch('/api/models/status');
    if (!res.ok) return null;
    const data = await res.json();
    _renderSidebarModelBadge(data);
    const modal = document.getElementById('updateModalOverlay');
    const modelsTab = document.getElementById('updateTabPanelModels');
    const isModelsVisible = modal && modal.style.display !== 'none' && modelsTab && modelsTab.style.display !== 'none';
    if (isModelsVisible) {
      _renderModelManagerModal(data);
    }
    const anyBusy = (data.models || []).some(m => m.download && (m.download.status === 'downloading' || m.download.status === 'extracting'));
    if (!anyBusy && !isModelsVisible && _modelPollTimer) {
      clearInterval(_modelPollTimer);
      _modelPollTimer = null;
    }
    if (showMissingToast && Number(data.missing_recommended || 0) > 0) {
      showToast(`当前为轻量版（缺少 ${data.missing_recommended} 个推荐模型），点击左下角版本号进入「AI 模型管理」可一键通过国内源下载`);
    }
    return data;
  } catch (e) {
    return null;
  }
}

function _ensureModelPoll() {
  if (_modelPollTimer) return;
  _modelPollTimer = setInterval(() => { refreshModelManagerStatus(false); }, 1000);
}

function switchUpdateCenterTab(tab) {
  const appPanel = document.getElementById('updateTabPanelApp');
  const modelsPanel = document.getElementById('updateTabPanelModels');
  const btnApp = document.getElementById('updateTabBtnApp');
  const btnModels = document.getElementById('updateTabBtnModels');
  const showModels = tab === 'models';
  if (appPanel) appPanel.style.display = showModels ? 'none' : 'block';
  if (modelsPanel) modelsPanel.style.display = showModels ? 'flex' : 'none';
  if (btnApp) btnApp.classList.toggle('active', !showModels);
  if (btnModels) btnModels.classList.toggle('active', showModels);
  if (showModels) {
    refreshModelManagerStatus(false);
    _ensureModelPoll();
  }
}

async function openModelManagerModal() {
  if (typeof openUpdateModal === 'function') {
    await openUpdateModal();
  }
  switchUpdateCenterTab('models');
}

function closeModelManagerModal() {
  if (typeof closeUpdateModal === 'function') closeUpdateModal();
}

async function handleDownloadModel(modelId) {
  try {
    const res = await fetch('/api/models/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: modelId }),
    });
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || '启动下载失败');
    _ensureModelPoll();
    await refreshModelManagerStatus(false);
  } catch (e) {
    showToast(`下载启动失败：${e.message}`);
  }
}

async function handleDownloadAllModels() {
  try {
    const res = await fetch('/api/models/download-all', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ only_recommended: true }),
    });
    const d = await res.json();
    showToast(d.message || '已启动国内源队列下载');
    _ensureModelPoll();
    await refreshModelManagerStatus(false);
  } catch (e) {
    showToast('批量下载启动失败');
  }
}

async function handleCancelModelDownload(modelId) {
  await fetch('/api/models/cancel', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model_id: modelId }),
  });
  await refreshModelManagerStatus(false);
}

async function handleDeleteModel(modelId, modelName) {
  if (!confirm(`确定删除本地模型「${modelName}」以释放磁盘空间吗？之后随时可以重新下载。`)) return;
  await fetch('/api/models/delete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model_id: modelId }),
  });
  showToast(`已删除 ${modelName}`);
  await refreshModelManagerStatus(false);
}

async function handleCleanLegacyModels() {
  const res = await fetch('/api/models/clean-legacy', { method: 'POST' });
  const d = await res.json();
  showToast(`已清理旧版模型，释放 ${d.freed_mb || 0} MB 空间`);
  await refreshModelManagerStatus(false);
}

async function handleOpenModelsDir() {
  await fetch('/api/models/open-dir', { method: 'POST' });
}

document.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => { refreshModelManagerStatus(true); }, 1400);
});
