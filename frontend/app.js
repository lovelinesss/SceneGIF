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
const enableVisualTag = document.getElementById('enableVisualTag');

function _setAsrSubpanelOpen(isOpen) {
  const container = document.getElementById('asrPromptContainer');
  if (!container) return;
  container.classList.toggle('is-open', Boolean(isOpen));
  if (isOpen && typeof _positionSegThumb === 'function') {
    const seg = container.querySelector('.param-seg-group');
    if (seg) _positionSegThumb(seg, '.param-seg-btn.active', true);
  }
}

// Navigation & View Elements
const navExtractor = document.getElementById('navExtractor');
const navDownloads = document.getElementById('navDownloads');
const navFavorites = document.getElementById('navFavorites');
const navScripts = document.getElementById('navScripts');
const dlBadge = document.getElementById('dlBadge');
const favBadge = document.getElementById('favBadge');
const scriptsBadge = document.getElementById('scriptsBadge');
const extractorSettingsSection = document.getElementById('extractorSettingsSection');
const downloadsSettingsSection = document.getElementById('downloadsSettingsSection');
const favoritesSettingsSection = document.getElementById('favoritesSettingsSection');
const scriptsSettingsSection = document.getElementById('scriptsSettingsSection');
const viewExtractor = document.getElementById('viewExtractor');
const viewDownloads = document.getElementById('viewDownloads');
const viewFavorites = document.getElementById('viewFavorites');
const viewScripts = document.getElementById('viewScripts');
const viewWorkbench = document.getElementById('viewWorkbench');
const viewCompare = document.getElementById('viewCompare');
const viewScriptExport = document.getElementById('viewScriptExport');

// Workbench Elements
const workbenchBackBtn = document.getElementById('workbenchBackBtn');
const wbVideoName = document.getElementById('wbVideoName');
const wbStats = document.getElementById('wbStats');
const wbCopyMcpPromptBtn = document.getElementById('wbCopyMcpPromptBtn');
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
const historyScriptExportToggleBtn = document.getElementById('historyScriptExportToggleBtn');
const historyBatchBar = document.getElementById('historyBatchBar');
const historySelectAllChk = document.getElementById('historySelectAllChk');
const historyBatchCount = document.getElementById('historyBatchCount');
const historyBatchCompareBtn = document.getElementById('historyBatchCompareBtn');
const historyBatchScriptExportBtn = document.getElementById('historyBatchScriptExportBtn');
const historyBatchRetagBtn = document.getElementById('historyBatchRetagBtn');
const historyBatchDeleteBtn = document.getElementById('historyBatchDeleteBtn');

let historyJobsCache = [];
let historySearchQuery = '';
let historyBatchMode = false;
let historySelectionPurpose = 'manage'; // 'manage' | 'script_export'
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

let _onboardingDone = false;
const ONBOARDING_STORAGE_KEY = 'scenegif_onboarding_done_v1';
try {
  if (localStorage.getItem(ONBOARDING_STORAGE_KEY) === '1') {
    _onboardingDone = true;
  }
} catch (e) {}

function _applyPreferencesObject(prefs) {
  if (!prefs || typeof prefs !== 'object') return;
  try {
    if (prefs.onboardingDone === true) {
      _onboardingDone = true;
      try { localStorage.setItem(ONBOARDING_STORAGE_KEY, '1'); } catch (e) {}
    }
    if (prefs.sensitivity && sensitivityPreset) sensitivityPreset.value = prefs.sensitivity;
    if (prefs.max_width && maxWidth) maxWidth.value = prefs.max_width;
    if (prefs.fps && fps) fps.value = prefs.fps;
    if (typeof prefs.output_root === 'string' && outputRoot) {
      outputRoot.value = prefs.output_root;
      if (clearFolderBtn) clearFolderBtn.style.display = prefs.output_root ? 'inline-block' : 'none';
    }
    if (prefs.enableAsr !== undefined && enableAsr) {
      enableAsr.checked = Boolean(prefs.enableAsr);
      _setAsrSubpanelOpen(enableAsr.checked);
    }
    if (prefs.asrModelSelect && asrModelSelect) asrModelSelect.value = prefs.asrModelSelect;
    if (prefs.enableVisualTag !== undefined && enableVisualTag) {
      enableVisualTag.checked = Boolean(prefs.enableVisualTag);
    }

    if (prefs.hoverAudioMuted !== undefined && typeof setHoverVideoMuted === 'function') {
      setHoverVideoMuted(Boolean(prefs.hoverAudioMuted), true, false);
    }
    if (prefs.favAudioMuted !== undefined && typeof setFavVideoMuted === 'function') {
      setFavVideoMuted(Boolean(prefs.favAudioMuted), true, false);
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
    enableVisualTag: enableVisualTag ? enableVisualTag.checked : true,
    hoverAudioMuted: typeof _wbHoverUserMuted !== 'undefined' ? Boolean(_wbHoverUserMuted) : false,
    favAudioMuted: typeof _favHoverUserMuted !== 'undefined' ? Boolean(_favHoverUserMuted) : false,
    favVideoQuality: typeof getFavVideoQuality === 'function' ? getFavVideoQuality() : '480p',
    lang: window.SceneI18n && typeof window.SceneI18n.getLang === 'function' ? window.SceneI18n.getLang() : 'zh',
    onboardingDone: Boolean(_onboardingDone)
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

  // 3. Auto-launch first-run interactive spotlight tour once (identical on macOS & Windows)
  if (!_onboardingDone && !document.body.classList.contains('standalone-mode')) {
    setTimeout(() => {
      if (_onboardingDone) return;
      if (_currentViewName !== 'extractor') return;
      const updateModal = document.getElementById('updateModalOverlay');
      if (updateModal && updateModal.style.display !== 'none') return;
      if (typeof startOnboardingTour === 'function') {
        startOnboardingTour(false);
      }
    }, 480);
  }
}

function savePreferences() {
  const prefs = _collectCurrentPreferences();
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(prefs));
  } catch (e) {}
  _persistPreferencesToServer(prefs);
}

// Universal Cross-Platform (macOS WKWebView & Windows WebView2) GPU Sliding Pill Thumb
let _segThumbResizeObserver = null;

function _getSegThumbActiveSelector(group) {
  if (!group) return '.param-seg-btn.active';
  return group.classList.contains('script-export-mode-group')
    ? '.script-export-mode-btn.is-active'
    : '.param-seg-btn.active';
}

function _ensureSegThumbObserver() {
  if (_segThumbResizeObserver || typeof ResizeObserver !== 'function') return _segThumbResizeObserver;
  _segThumbResizeObserver = new ResizeObserver(entries => {
    entries.forEach(entry => {
      const group = entry.target;
      if (!group) return;
      _positionSegThumb(group, _getSegThumbActiveSelector(group), true);
    });
  });
  return _segThumbResizeObserver;
}

function _positionSegThumb(group, activeSelector = null, instant = false) {
  if (!group) return;
  const selector = activeSelector || _getSegThumbActiveSelector(group);
  let thumb = group.querySelector(':scope > .seg-sliding-thumb');
  if (!thumb) {
    thumb = document.createElement('span');
    thumb.className = 'seg-sliding-thumb no-anim';
    thumb.setAttribute('aria-hidden', 'true');
    group.insertBefore(thumb, group.firstChild);
    group.classList.add('has-sliding-thumb');
    const ro = _ensureSegThumbObserver();
    if (ro) ro.observe(group);
  }
  const activeBtn = group.querySelector(selector);
  if (!activeBtn) {
    thumb.classList.remove('is-ready');
    thumb.dataset.placed = '0';
    return;
  }
  const w = activeBtn.offsetWidth;
  const x = activeBtn.offsetLeft;
  if (w <= 0) {
    // Container is hidden (display: none); mark unplaced so it snaps cleanly on first reveal
    thumb.dataset.placed = '0';
    return;
  }
  const prevX = thumb.dataset.lastX;
  const prevW = thumb.dataset.lastW;
  const wasPlaced = thumb.dataset.placed === '1';
  if (wasPlaced && prevX === String(x) && prevW === String(w)) {
    // Already targeting the exact same coordinates — do not interrupt an in-flight transition
    return;
  }
  const shouldSnap = instant || !wasPlaced;
  thumb.dataset.lastX = String(x);
  thumb.dataset.lastW = String(w);
  if (shouldSnap) {
    thumb.classList.add('no-anim');
    thumb.style.width = `${w}px`;
    thumb.style.transform = `translate3d(${x}px, 0, 0)`;
    thumb.classList.add('is-ready');
    thumb.dataset.placed = '1';
    void thumb.offsetWidth;
    thumb.classList.remove('no-anim');
  } else {
    thumb.classList.remove('no-anim');
    thumb.style.width = `${w}px`;
    thumb.style.transform = `translate3d(${x}px, 0, 0)`;
    thumb.classList.add('is-ready');
    thumb.dataset.placed = '1';
  }
}

function _syncAllVisibleSegThumbs(instant = true) {
  document.querySelectorAll('.param-seg-group, .script-export-mode-group').forEach(group => {
    _positionSegThumb(group, _getSegThumbActiveSelector(group), instant);
  });
}

function syncParamSegmentedControls(targetId = null, animate = false) {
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
    _positionSegThumb(group, '.param-seg-btn.active', !animate);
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
        syncParamSegmentedControls(tid, true);
        inputEl.dispatchEvent(new Event('change', { bubbles: true }));
      });
    });
  });
  syncParamSegmentedControls(null, false);
  _syncAllVisibleSegThumbs(true);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => _syncAllVisibleSegThumbs(true)).catch(() => {});
  }
  window.addEventListener('resize', () => _syncAllVisibleSegThumbs(true));
})();

[sensitivityPreset, maxWidth, fps, asrModelSelect].forEach(el => {
  if (el) el.addEventListener('change', savePreferences);
  if (el && el.tagName === 'INPUT') el.addEventListener('input', savePreferences);
});
if (enableAsr) {
  enableAsr.addEventListener('change', () => {
    _setAsrSubpanelOpen(enableAsr.checked);
    savePreferences();
  });
}
if (enableVisualTag) {
  enableVisualTag.addEventListener('change', savePreferences);
}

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

// Dynamic Modal Z-Index Stack Manager:
// Whenever any second modal (.app-dialog-overlay) opens on top of an existing modal,
// automatically lift the newly opened modal above all previously opened ones (while keeping
// #appDialogOverlay at 100800 and #toast at 200000 always on top).
let _dynamicModalZTop = 100000;
(function _initModalStackManager() {
  const overlays = Array.from(document.querySelectorAll('.app-dialog-overlay')).filter(
    el => el.id !== 'appDialogOverlay'
  );
  if (!overlays.length || typeof MutationObserver === 'undefined') return;
  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      const el = m.target;
      if (!el || !el.style) continue;
      const shown = el.style.display && el.style.display !== 'none';
      const wasShown = el.dataset._modalShown === '1';
      if (shown && !wasShown) {
        el.dataset._modalShown = '1';
        _dynamicModalZTop = Math.min(_dynamicModalZTop + 1, 100450);
        if (_dynamicModalZTop >= 100450) {
          _dynamicModalZTop = 100001;
        }
        el.style.zIndex = String(_dynamicModalZTop);
      } else if (!shown && wasShown) {
        el.dataset._modalShown = '0';
      }
    }
  });
  overlays.forEach(el => {
    el.dataset._modalShown = (el.style.display && el.style.display !== 'none') ? '1' : '0';
    observer.observe(el, { attributes: true, attributeFilter: ['style'] });
  });
})();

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
  if (!text) return false;
  let copied = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      copied = true;
    }
  } catch (clipErr) {
    console.warn('Clipboard API rejected, falling back to execCommand:', clipErr);
  }
  if (!copied) {
    try {
      const textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.left = '-9999px';
      document.body.appendChild(textarea);
      textarea.focus();
      textarea.select();
      copied = Boolean(document.execCommand && document.execCommand('copy'));
      document.body.removeChild(textarea);
    } catch (fallbackErr) {
      console.error('Fallback copy failed:', fallbackErr);
      copied = false;
    }
  }
  if (copied) {
    if (successMsg) showToast(successMsg);
    return true;
  }
  showToast('复制失败，请手动全选复制');
  return false;
}

let _currentViewName = 'extractor';
const _VIEW_DEPTH = { extractor: 0, downloads: 0, favorites: 0, workbench: 1, script_export: 1, compare: 2 };

function _playViewEnterMotion(el) {
  if (!el) return;
  el.classList.remove('is-view-entering');
  void el.offsetWidth;
  el.classList.add('is-view-entering');
  const onDone = () => el.classList.remove('is-view-entering');
  el.addEventListener('animationend', onDone, { once: true });
}

// Navigation View Switching (with native GPU View Transitions push/pop animation)
function switchView(viewName, opts = {}) {
  if (viewName === 'downloads') viewName = 'extractor';
  const prevView = _currentViewName;
  const beforeShow = typeof opts.beforeShow === 'function' ? opts.beforeShow : null;
  const animate = opts.animate !== false && prevView !== viewName;

  const applyViewDom = () => {
    if (viewName !== 'workbench') {
      if (typeof stopWorkbenchHoverVideo === 'function') stopWorkbenchHoverVideo();
      if (typeof stopWorkbenchFullPlayer === 'function') stopWorkbenchFullPlayer();
    }
    if (viewName !== 'favorites' && typeof stopFavHoverVideo === 'function') {
      stopFavHoverVideo();
    }
    if (viewName !== 'extractor' && typeof stopDownloadsHoverVideo === 'function') {
      stopDownloadsHoverVideo();
    }
    if (viewExtractor) viewExtractor.style.display = 'none';
    if (viewFavorites) viewFavorites.style.display = 'none';
    if (viewScripts) viewScripts.style.display = 'none';
    if (viewWorkbench) viewWorkbench.style.display = 'none';
    if (viewScriptExport) viewScriptExport.style.display = 'none';

    const isImmersiveFull = (viewName === 'workbench' || viewName === 'script_export');
    document.body.classList.toggle('immersive-full-view', isImmersiveFull);

    let activeEl = null;
    if (viewName === 'extractor') {
      activeEl = viewExtractor;
      if (viewExtractor) viewExtractor.style.display = 'flex';
      if (extractorSettingsSection) extractorSettingsSection.style.display = 'flex';
      if (favoritesSettingsSection) favoritesSettingsSection.style.display = 'none';
      if (scriptsSettingsSection) scriptsSettingsSection.style.display = 'none';
      if (sidebarThemeFooter) sidebarThemeFooter.style.display = 'flex';
      if (navExtractor) navExtractor.classList.add('active');
      if (navFavorites) navFavorites.classList.remove('active');
      if (navScripts) navScripts.classList.remove('active');
    } else if (viewName === 'favorites') {
      activeEl = viewFavorites;
      if (viewFavorites) viewFavorites.style.display = 'flex';
      if (extractorSettingsSection) extractorSettingsSection.style.display = 'none';
      if (favoritesSettingsSection) favoritesSettingsSection.style.display = 'block';
      if (scriptsSettingsSection) scriptsSettingsSection.style.display = 'none';
      if (sidebarThemeFooter) sidebarThemeFooter.style.display = 'flex';
      if (navExtractor) navExtractor.classList.remove('active');
      if (navFavorites) navFavorites.classList.add('active');
      if (navScripts) navScripts.classList.remove('active');
      loadFavorites();
    } else if (viewName === 'scripts') {
      activeEl = viewScripts;
      if (viewScripts) viewScripts.style.display = 'flex';
      if (extractorSettingsSection) extractorSettingsSection.style.display = 'none';
      if (favoritesSettingsSection) favoritesSettingsSection.style.display = 'none';
      if (scriptsSettingsSection) scriptsSettingsSection.style.display = 'block';
      if (sidebarThemeFooter) sidebarThemeFooter.style.display = 'flex';
      if (navExtractor) navExtractor.classList.remove('active');
      if (navFavorites) navFavorites.classList.remove('active');
      if (navScripts) navScripts.classList.add('active');
      if (typeof refreshMcpProducts === 'function') refreshMcpProducts();
      if (typeof refreshMcpScripts === 'function') refreshMcpScripts();
      if (typeof renderScriptsRefVideoPicker === 'function') renderScriptsRefVideoPicker();
      if (typeof _syncScriptsPromptBarUI === 'function') _syncScriptsPromptBarUI();
      if ((!Array.isArray(historyJobsCache) || historyJobsCache.length === 0) && typeof fetchHistoryJobs === 'function') {
        fetchHistoryJobs();
      }
    } else if (viewName === 'workbench') {
      activeEl = viewWorkbench;
      if (viewWorkbench) viewWorkbench.style.display = 'flex';
    } else if (viewName === 'compare') {
      activeEl = viewCompare;
      if (viewCompare) viewCompare.style.display = 'flex';
    } else if (viewName === 'script_export') {
      activeEl = viewScriptExport;
      if (viewScriptExport) viewScriptExport.style.display = 'flex';
    }

    if (beforeShow) beforeShow();
    _currentViewName = viewName;
    if (typeof _syncAllVisibleSegThumbs === 'function') {
      _syncAllVisibleSegThumbs(true);
    }
    return activeEl;
  };

  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (animate && !reduceMotion && typeof document.startViewTransition === 'function') {
    const prevDepth = _VIEW_DEPTH[prevView] ?? 0;
    const nextDepth = _VIEW_DEPTH[viewName] ?? 0;
    const kind = nextDepth > prevDepth ? 'nav-forward' : (nextDepth < prevDepth ? 'nav-back' : 'nav-tab');
    const html = document.documentElement;
    html.setAttribute('data-vt-kind', kind);
    try {
      const vt = document.startViewTransition(() => {
        applyViewDom();
      });
      const cleanup = () => {
        if (html.getAttribute('data-vt-kind') === kind) {
          html.removeAttribute('data-vt-kind');
        }
      };
      if (vt && vt.finished && typeof vt.finished.finally === 'function') {
        vt.finished.finally(cleanup);
      } else {
        setTimeout(cleanup, 360);
      }
      return;
    } catch (e) {
      html.removeAttribute('data-vt-kind');
    }
  }

  const activeEl = applyViewDom();
  if (animate) _playViewEnterMotion(activeEl);
}

let _workbenchReturnView = 'extractor';

function _updateWorkbenchBackLabel() {
  const lbl = document.getElementById('workbenchBackLabel');
  if (!lbl) return;
  if (_workbenchReturnView === 'favorites') {
    lbl.textContent = '返回灵感库';
  } else {
    lbl.textContent = '返回素材库';
  }
}

function goBackFromWorkbench() {
  const target = _workbenchReturnView || 'extractor';
  if (target === 'favorites') {
    switchView('favorites');
  } else {
    switchView('extractor');
    fetchHistoryJobs();
    if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
  }
}

if (navExtractor) navExtractor.addEventListener('click', () => {
  switchView('extractor');
  fetchHistoryJobs();
  if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
});
if (navFavorites) navFavorites.addEventListener('click', () => switchView('favorites'));
if (navScripts) navScripts.addEventListener('click', () => switchView('scripts'));
if (workbenchBackBtn) workbenchBackBtn.addEventListener('click', () => {
  goBackFromWorkbench();
});
if (refreshHistoryBtn) refreshHistoryBtn.addEventListener('click', () => {
  fetchHistoryJobs();
  if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
});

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

async function handleFilesSelected(files) {
  const SUPPORTED_EXT = ['.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v'];
  const validFiles = [];
  for (const file of files) {
    const dot = file.name.lastIndexOf('.');
    const ext = dot >= 0 ? file.name.substring(dot).toLowerCase() : '';
    if (SUPPORTED_EXT.includes(ext)) validFiles.push(file);
  }
  if (!validFiles.length) {
    showAppAlert('没有支持的视频文件。请选择 mp4, mov, mkv, avi, webm, m4v 格式。');
    return;
  }

  let uploaded = 0;
  const autoExtractEntries = [];
  for (const file of validFiles) {
    const tempId = 'up_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6);
    const cleanTitle = file.name.replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '') || file.name;
    const uploadMtime = Date.now() / 1000;
    _extLiveDownloadingMap.set(tempId, {
      id: tempId,
      kind: 'video',
      status: 'downloading',
      filename: file.name,
      title: cleanTitle,
      percent: 25,
      status_text: '正在导入本地视频...',
      platform: 'local',
      created_at: _formatShortDateTime(new Date(uploadMtime * 1000).toISOString()),
      mtime: uploadMtime,
    });
    renderUnifiedHomeLibrary();
    try {
      const resp = await fetch(`/api/upload?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        body: file,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.video_id) {
        throw new Error(data.detail || '导入失败');
      }
      _extLiveDownloadingMap.delete(tempId);
      const savedPath = data.save_path || '';
      const exKey = savedPath || `vid_${data.video_id}`;
      const entryMeta = {
        extractKey: exKey,
        video_id: data.video_id,
        filename: data.filename || file.name,
        title: cleanTitle,
        file_path: savedPath,
        playable_path: savedPath,
        file_size: data.file_size || file.size || 0,
        platform: 'local',
        mtime: uploadMtime,
      };
      _upsertStagedUploadCard(entryMeta);
      autoExtractEntries.push(entryMeta);
      uploaded += 1;
    } catch (err) {
      _extLiveDownloadingMap.delete(tempId);
      showToast(`⚠️ 导入《${cleanTitle}》失败：${err.message || '请重试'}`);
    }
  }

  if (fileInput) fileInput.value = '';
  if (autoExtractEntries.length > 0) {
    // Automatically start card-based in-place disassembling as soon as videos are dropped in
    _enqueueInPlaceDownloadExtract(autoExtractEntries);
  } else {
    renderUnifiedHomeLibrary();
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

  const urlItems = parseBatchVideoUrls(rawInput);
  const totalUrls = urlItems.length;

  fetchUrlBtn.disabled = true;
  if (fetchUrlBtnText) fetchUrlBtnText.textContent = totalUrls > 1 ? `下载中 (0/${totalUrls})` : '下载中...';

  let successCount = 0;
  const failedItems = [];
  let lastAddedName = '';

  try {
    for (let idx = 0; idx < totalUrls; idx++) {
      const singleUrl = urlItems[idx];
      const taskId = 'dl_' + Date.now() + '_' + idx + '_' + Math.random().toString(36).slice(2, 6);
      const lowUrl = singleUrl.toLowerCase();
      const guessPlatform = lowUrl.includes('douyin') ? 'douyin' : (lowUrl.includes('xiaohongshu') || lowUrl.includes('xhslink') ? 'xhs' : (lowUrl.includes('bilibili') || lowUrl.includes('b23.tv') ? 'bilibili' : 'web'));

      if (fetchUrlBtnText) fetchUrlBtnText.textContent = totalUrls > 1 ? `下载中 (${idx + 1}/${totalUrls})` : '下载中...';

      // Show a live downloading video card right inside the unified card grid (zero horizontal progress bar)
      _extLiveDownloadingMap.set(taskId, {
        id: taskId,
        kind: 'video',
        status: 'downloading',
        filename: '链接解析视频',
        title: totalUrls > 1 ? `链接解析视频 (${idx + 1}/${totalUrls})` : '正在解析无水印链接...',
        percent: 8,
        status_text: '正在识别分享链接...',
        platform: guessPlatform,
        source_url: singleUrl,
        created_at: _formatShortDateTime(new Date().toISOString()),
        mtime: Date.now() / 1000,
      });
      renderUnifiedHomeLibrary();

      const pollTimer = setInterval(async () => {
        try {
          const pResp = await fetch(`/api/download-url/progress?task_id=${encodeURIComponent(taskId)}`);
          if (!pResp.ok) return;
          const pData = await pResp.json();
          const pct = Math.max(5, Math.min(99, pData.percent || 5));
          const cardObj = _extLiveDownloadingMap.get(taskId);
          if (cardObj) {
            cardObj.percent = pct;
            if (pData.status_text) cardObj.status_text = pData.status_text;
            _patchLiveDownloadCardDom(taskId);
          }
        } catch (e) {}
      }, 280);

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
        _extLiveDownloadingMap.delete(taskId);

        const fname = data.filename || '链接下载视频.mp4';
        const cleanTitle = fname.replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '') || fname;
        const playable = data.playable_path || data.save_path || '';
        const dlMtime = Number(data.mtime || (Date.now() / 1000));
        const exKey = playable || (data.video_id ? `vid_${data.video_id}` : `dl_${Date.now()}`);
        const entryMeta = {
          extractKey: exKey,
          video_id: data.video_id,
          filename: fname,
          title: cleanTitle,
          file_path: playable,
          playable_path: playable,
          file_size: data.file_size || 0,
          platform: (data.social_metrics && data.social_metrics.platform) || guessPlatform,
          source_url: singleUrl,
          social_metrics: data.social_metrics || {},
          mtime: dlMtime,
        };
        _upsertStagedUploadCard(entryMeta);
        // Automatically start in-place card disassembling right after URL download finishes
        _enqueueInPlaceDownloadExtract([entryMeta]);
        lastAddedName = cleanTitle;
        successCount += 1;
      } catch (itemErr) {
        clearInterval(pollTimer);
        _extLiveDownloadingMap.delete(taskId);
        renderUnifiedHomeLibrary();
        failedItems.push({ url: singleUrl, reason: itemErr.message || '解析失败' });
      }
    }

    if (successCount > 0) {
      if (failedItems.length === 0) {
        videoUrlInput.value = '';
        autoResizeUrlInput();
      } else {
        videoUrlInput.value = failedItems.map(f => f.url).join('\n');
        autoResizeUrlInput();
      }
      if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
      fetchStorageSummary();
      if (totalUrls > 1 && failedItems.length > 0) {
        showToast(`⚠️ 已导入并开始拆解 ${successCount}/${totalUrls} 个视频，失败链接已保留在输入框`);
      }
    } else {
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

// Reset / Abort (sidebar CTA removed; guard kept safe if element absent)
if (resetBtn) {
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
      if (typeof _stagedUploadCards !== 'undefined') _stagedUploadCards.clear();
      if (queueContainer) queueContainer.style.display = 'none';
      resetBtn.style.display = 'none';
      if (queueList) queueList.innerHTML = '';
      if (fileInput) fileInput.value = '';
      fetch('/api/pending-downloads/clear', { method: 'POST' }).catch(() => {});
      if (typeof renderUnifiedHomeLibrary === 'function') renderUnifiedHomeLibrary();
    }
  });
}

async function loadPendingDownloads() {
  try {
    const resp = await fetch('/api/pending-downloads');
    if (!resp.ok) return;
    const data = await resp.json();
    const items = data.items || [];
    if (items.length > 0) {
      items.forEach(item => {
        const fname = item.filename || '链接下载视频.mp4';
        const playable = item.playable_path || item.save_path || '';
        const realMtime = Number(item.mtime || 0);
        if (typeof _upsertStagedUploadCard === 'function') {
          _upsertStagedUploadCard({
            video_id: item.video_id,
            filename: fname,
            title: fname.replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '') || fname,
            file_path: playable,
            playable_path: playable,
            file_size: item.file_size || 0,
            platform: item.platform || 'local',
            source_url: item.source_url || '',
            social_metrics: item.social_metrics || {},
            mtime: realMtime,
            created_at: item.created_at || '',
          });
        }
      });
      if (typeof renderUnifiedHomeLibrary === 'function') renderUnifiedHomeLibrary();
    }
  } catch (e) {}
}
setTimeout(() => loadPendingDownloads(), 300);

// Processing Logic (Unified Card-Based In-Place Extraction; sidebar button removed)
if (startBtn) {
  startBtn.addEventListener('click', async () => {
    const all = typeof _getUnifiedVideoLibraryItems === 'function' ? _getUnifiedVideoLibraryItems() : [];
    let targets = all.filter(x => x.status === 'pending' && x.kind === 'video' && _dlSelectedIds.has(x.id) && !_dlExtractStates.has(x._extractKey || x.file_path || ''));
    if (!targets.length && typeof _stagedUploadCards !== 'undefined' && _stagedUploadCards.size > 0) {
      targets = Array.from(_stagedUploadCards.values()).filter(x => !_dlExtractStates.has(x._extractKey || x.file_path || ''));
    }
    if (!targets.length) {
      targets = all.filter(x => x.status === 'pending' && x.kind === 'video' && !_dlExtractStates.has(x._extractKey || x.file_path || ''));
    }
    if (!targets.length) {
      return showToast('暂无待拆解视频，请先拖入本地视频、粘贴链接或用插件下载');
    }
    _dlSelectedIds.clear();
    updateHistoryBatchUI();
    _enqueueInPlaceDownloadExtract(targets.map(item => ({
      extractKey: item._extractKey || item.file_path || (item.video_id ? `vid_${item.video_id}` : item.id),
      file_path: item.file_path || item.playable_path || '',
      video_id: item.video_id || '',
      filename: item.filename || `${item.title || '视频'}.mp4`,
      title: item.title || item.filename || '视频',
      file_size: item.file_size || 0,
      platform: item.platform || 'local',
      social_metrics: item.social_metrics || {},
      mtime: item.mtime || (Date.now() / 1000),
    })));
  });
}

// Legacy batch processor placeholder kept inactive (replaced by unified card extraction above)
async function _legacyStartBtnUnused() {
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
    const isMerge = false;
    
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
      enable_visual_tagging: enableVisualTag ? Boolean(enableVisualTag.checked) : true,
      asr_prompt: "",
      asr_model: asrModelSelect ? asrModelSelect.value : "qwen3_asr",
      ocr_mode: "phonetic",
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
}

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
  // Unified single-window full-bleed workbench (no stray popout OS windows)
  return openWorkbench(jobId);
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
  const isScriptExportMode = historyBatchMode && historySelectionPurpose === 'script_export';
  const isManageMode = historyBatchMode && historySelectionPurpose === 'manage';

  const validJobIds = new Set(historyJobsCache.map(j => j.job_id));
  for (const id of Array.from(selectedHistoryJobIds)) {
    if (!validJobIds.has(id)) selectedHistoryJobIds.delete(id);
  }
  const allUnified = typeof _getUnifiedVideoLibraryItems === 'function' ? _getUnifiedVideoLibraryItems() : [];
  const validPendingIds = new Set(
    allUnified.filter(x => x.status === 'pending' && x.kind === 'video' && (x._extractKey || x.file_path)).map(x => x.id)
  );
  if (typeof _dlSelectedIds !== 'undefined') {
    for (const id of Array.from(_dlSelectedIds)) {
      if (!validPendingIds.has(id)) _dlSelectedIds.delete(id);
    }
  }
  const pendingSelCount = typeof _dlSelectedIds !== 'undefined' ? _dlSelectedIds.size : 0;
  const analyzedSelCount = selectedHistoryJobIds.size;
  const totalSelCount = analyzedSelCount + pendingSelCount;

  if (historyList) {
    historyList.classList.toggle('is-batch-mode', historyBatchMode || totalSelCount > 0);
  }
  if (historyBatchBar) {
    historyBatchBar.style.display = (historyBatchMode || totalSelCount > 0) ? 'flex' : 'none';
  }

  if (historyScriptExportToggleBtn) {
    historyScriptExportToggleBtn.classList.toggle('is-active', isScriptExportMode);
    historyScriptExportToggleBtn.innerHTML = isScriptExportMode
      ? '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg><span>退出脚本导出</span>'
      : '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M3 15h18"/><path d="M9 3v18"/></svg><span>脚本导出</span>';
  }
  if (historyBatchToggleBtn) {
    historyBatchToggleBtn.classList.toggle('is-active', isManageMode);
    historyBatchToggleBtn.innerHTML = isManageMode ? '<span>完成管理</span>' : '<span>批量管理</span>';
  }

  if (historyBatchCount) {
    if (isScriptExportMode) {
      historyBatchCount.textContent = `脚本导出模式 · 已选 ${analyzedSelCount} 个已拆解视频`;
    } else if (pendingSelCount > 0 && analyzedSelCount > 0) {
      historyBatchCount.textContent = `已选 ${analyzedSelCount} 个已拆解 + ${pendingSelCount} 个待拆解`;
    } else if (pendingSelCount > 0) {
      historyBatchCount.textContent = `已选 ${pendingSelCount} 个待拆解视频`;
    } else {
      historyBatchCount.textContent = `已选 ${analyzedSelCount} 个视频`;
    }
  }

  const visibleItems = typeof _getFilteredUnifiedLibraryItems === 'function' ? _getFilteredUnifiedLibraryItems() : [];
  if (historySelectAllChk) {
    const selectableAnalyzed = visibleItems.filter(x => x.status === 'analyzed' && x.job_id);
    const selectablePending = isScriptExportMode
      ? []
      : visibleItems.filter(x => x.status === 'pending' && x.kind === 'video' && (x._extractKey || x.file_path) && !_dlExtractStates.has(x._extractKey || x.file_path));
    const totalSelectable = selectableAnalyzed.length + selectablePending.length;
    const allAnalyzedChecked = selectableAnalyzed.every(x => selectedHistoryJobIds.has(x.job_id));
    const allPendingChecked = selectablePending.every(x => _dlSelectedIds.has(x.id));
    historySelectAllChk.checked = totalSelectable > 0 && allAnalyzedChecked && allPendingChecked;
  }

  const homeBatchExtractBtn = document.getElementById('homeBatchExtractBtn');
  if (homeBatchExtractBtn) {
    homeBatchExtractBtn.style.display = (!isScriptExportMode && pendingSelCount > 0) ? 'inline-flex' : 'none';
    const sp = homeBatchExtractBtn.querySelector('span');
    if (sp) sp.textContent = `批量立即拆解 (${pendingSelCount})`;
  }
  if (historyBatchScriptExportBtn) {
    historyBatchScriptExportBtn.style.display = (isScriptExportMode || analyzedSelCount > 0 || pendingSelCount === 0) ? '' : 'none';
    historyBatchScriptExportBtn.disabled = analyzedSelCount === 0;
    const countSuffix = analyzedSelCount > 0 ? ` (${analyzedSelCount})` : '';
    const span = historyBatchScriptExportBtn.querySelector('span');
    if (span) span.textContent = `生成脚本总表${countSuffix}`;
  }
  const vpBtn = document.getElementById('historyBatchViralPatternsBtn');
  if (vpBtn) {
    vpBtn.style.display = (!isScriptExportMode && analyzedSelCount > 0) ? 'inline-flex' : 'none';
    vpBtn.disabled = analyzedSelCount === 0;
    const sp = vpBtn.querySelector('span');
    if (sp) sp.textContent = `爆款规律 (${analyzedSelCount})`;
  }
  if (historyBatchRetagBtn) {
    historyBatchRetagBtn.style.display = (isScriptExportMode || analyzedSelCount === 0) ? 'none' : '';
    historyBatchRetagBtn.disabled = analyzedSelCount === 0;
  }
  if (historyBatchDeleteBtn) {
    historyBatchDeleteBtn.style.display = (isScriptExportMode || totalSelCount === 0) ? 'none' : '';
    historyBatchDeleteBtn.disabled = totalSelCount === 0;
  }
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
      if (typeof renderScriptsRefVideoPicker === 'function') renderScriptsRefVideoPicker();
    }
  } catch (e) {
    console.error("Failed to fetch history jobs:", e);
  }
}

function renderHistoryJobs(jobs, highlightJobIds = null, scrollToHistory = false) {
  if (typeof renderUnifiedHomeLibrary === 'function') {
    renderUnifiedHomeLibrary(highlightJobIds, scrollToHistory);
  }
}

let _historySearchDebounceTimer = null;
if (historySearchInput) {
  historySearchInput.addEventListener('input', () => {
    historySearchQuery = historySearchInput.value || '';
    if (_historySearchDebounceTimer) clearTimeout(_historySearchDebounceTimer);
    _historySearchDebounceTimer = setTimeout(() => {
      _historySearchDebounceTimer = null;
      renderHistoryJobs(getFilteredHistoryJobs());
      updateHistoryBatchUI();
    }, 110);
  });
}

let _preScriptExportFilter = null;

if (historyScriptExportToggleBtn) {
  historyScriptExportToggleBtn.addEventListener('click', () => {
    if (historyBatchMode && historySelectionPurpose === 'script_export') {
      historyBatchMode = false;
      selectedHistoryJobIds.clear();
      if (_preScriptExportFilter !== null) {
        if (typeof setHomeLibraryFilter === 'function') setHomeLibraryFilter(_preScriptExportFilter, false);
        _preScriptExportFilter = null;
      }
    } else {
      historyBatchMode = true;
      historySelectionPurpose = 'script_export';
      if (typeof _dlSelectedIds !== 'undefined') _dlSelectedIds.clear();
      if (typeof _dlFilter !== 'undefined' && _dlFilter !== 'analyzed') {
        _preScriptExportFilter = _dlFilter;
        if (typeof setHomeLibraryFilter === 'function') setHomeLibraryFilter('analyzed', false);
      }
    }
    renderHistoryJobs(getFilteredHistoryJobs());
    updateHistoryBatchUI();
  });
}

if (historyBatchToggleBtn) {
  historyBatchToggleBtn.addEventListener('click', () => {
    if (historyBatchMode && historySelectionPurpose === 'manage') {
      historyBatchMode = false;
      selectedHistoryJobIds.clear();
      if (typeof _dlSelectedIds !== 'undefined') _dlSelectedIds.clear();
    } else {
      historyBatchMode = true;
      historySelectionPurpose = 'manage';
      if (_preScriptExportFilter !== null) {
        if (typeof setHomeLibraryFilter === 'function') setHomeLibraryFilter(_preScriptExportFilter, false);
        _preScriptExportFilter = null;
      }
    }
    renderHistoryJobs(getFilteredHistoryJobs());
    updateHistoryBatchUI();
  });
}

if (historyBatchCompareBtn) {
  historyBatchCompareBtn.addEventListener('click', () => {
    const ids = Array.from(selectedHistoryJobIds);
    if (ids.length !== 2) {
      showToast('请勾选 2 个历史视频进行双片对比');
      return;
    }
    openCompareView(ids[0], ids[1]);
  });
}

if (historyBatchScriptExportBtn) {
  historyBatchScriptExportBtn.addEventListener('click', () => {
    openScriptExportModal();
  });
}

// =========================================================================
// Full-Window 50/50 Split Video Comparison View (Zero AI Latency, SQLite-Backed)
// =========================================================================
const compareState = {
  leftJobId: '',
  rightJobId: '',
  leftTagFilter: '全部',
  rightTagFilter: '全部',
  cache: new Map(), // jobId -> workbench response payload
};

async function _loadCompareJobData(jobId) {
  if (!jobId) return null;
  if (compareState.cache.has(jobId)) return compareState.cache.get(jobId);
  const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/workbench`);
  if (!res.ok) throw new Error('加载对比视频失败');
  const data = await res.json();
  compareState.cache.set(jobId, data);
  return data;
}

async function openCompareFromWorkbench() {
  const curId = currentWorkbenchData && currentWorkbenchData.job_id;
  if (!curId) {
    showToast('请先打开一个视频');
    return;
  }
  if (!historyJobsCache || historyJobsCache.length < 2) {
    await fetchHistoryJobs();
  }
  const other = (historyJobsCache || []).find(j => j.job_id !== curId);
  if (!other) {
    showToast('至少需要 2 条历史视频才能进行双片对比');
    return;
  }
  if (currentWorkbenchData) {
    compareState.cache.set(curId, currentWorkbenchData);
  }
  openCompareView(curId, other.job_id);
}

async function openCompareView(leftJobId, rightJobId) {
  if (!historyJobsCache || historyJobsCache.length === 0) {
    await fetchHistoryJobs();
  }
  compareState.leftJobId = leftJobId || (historyJobsCache[0] && historyJobsCache[0].job_id) || '';
  compareState.rightJobId = rightJobId || (historyJobsCache.find(j => j.job_id !== compareState.leftJobId)?.job_id) || '';
  compareState.leftTagFilter = '全部';
  compareState.rightTagFilter = '全部';

  // Preload both SQLite payloads (~4ms) before triggering GPU View Transition so the split pane slides in fully rendered!
  await Promise.all([
    compareState.leftJobId ? _loadCompareJobData(compareState.leftJobId).catch(() => null) : Promise.resolve(null),
    compareState.rightJobId ? _loadCompareJobData(compareState.rightJobId).catch(() => null) : Promise.resolve(null),
  ]);

  switchView('compare', {
    beforeShow: () => {
      _renderCompareSide('left', true);
      _renderCompareSide('right', true);
    }
  });
}

function exitCompareToWorkbench() {
  const targetId = compareState.leftJobId || (currentWorkbenchData && currentWorkbenchData.job_id);
  if (targetId) {
    openWorkbench(targetId);
  } else {
    switchView('extractor');
    fetchHistoryJobs();
  }
}

async function swapCompareVideos() {
  const tmpId = compareState.leftJobId;
  const tmpTag = compareState.leftTagFilter;
  compareState.leftJobId = compareState.rightJobId;
  compareState.leftTagFilter = compareState.rightTagFilter;
  compareState.rightJobId = tmpId;
  compareState.rightTagFilter = tmpTag;
  await Promise.all([
    _renderCompareSide('left'),
    _renderCompareSide('right'),
  ]);
}

async function selectCompareVideo(side, newJobId) {
  if (side === 'left') {
    compareState.leftJobId = newJobId;
    compareState.leftTagFilter = '全部';
  } else {
    compareState.rightJobId = newJobId;
    compareState.rightTagFilter = '全部';
  }
  await _renderCompareSide(side);
}

function setCompareSideTagFilter(side, tag) {
  if (side === 'left') compareState.leftTagFilter = tag || '全部';
  else compareState.rightTagFilter = tag || '全部';
  _renderCompareSide(side);
}

function jumpToCompareScene(side, sceneIndex) {
  const bodyEl = document.getElementById(side === 'left' ? 'compareBodyLeft' : 'compareBodyRight');
  if (!bodyEl) return;
  const card = bodyEl.querySelector(`.cmp-scene-card[data-scene-idx="${sceneIndex}"]`);
  if (!card) {
    // If filtered out by tag, reset filter to All and jump
    setCompareSideTagFilter(side, '全部');
    requestAnimationFrame(() => {
      const c2 = bodyEl.querySelector(`.cmp-scene-card[data-scene-idx="${sceneIndex}"]`);
      if (c2) {
        c2.scrollIntoView({ behavior: 'smooth', block: 'center' });
        c2.classList.add('is-flash');
        setTimeout(() => c2.classList.remove('is-flash'), 900);
      }
    });
    return;
  }
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
  card.classList.add('is-flash');
  setTimeout(() => card.classList.remove('is-flash'), 900);
}

async function _renderCompareSide(side, skipPaneAnim = false) {
  const isLeft = side === 'left';
  const headEl = document.getElementById(isLeft ? 'compareHeadLeft' : 'compareHeadRight');
  const bodyEl = document.getElementById(isLeft ? 'compareBodyLeft' : 'compareBodyRight');
  if (!headEl || !bodyEl) return;

  const jobId = isLeft ? compareState.leftJobId : compareState.rightJobId;
  const activeTag = isLeft ? compareState.leftTagFilter : compareState.rightTagFilter;
  const sideLabel = isLeft ? '视频 A' : '视频 B';

  const optionsHtml = (historyJobsCache || []).map(j => {
    const label = `${(j.video_filename || '未命名视频').replace(/\.[^/.]+$/, '')} (${j.scene_count || 0}镜)`;
    return `<option value="${escapeHtml(j.job_id)}" ${j.job_id === jobId ? 'selected' : ''}>${escapeHtml(label)}</option>`;
  }).join('');

  if (!jobId) {
    headEl.innerHTML = `
      <div class="cmp-selector-row">
        <span class="cmp-side-badge">${sideLabel}</span>
        <select class="cmp-video-select" onchange="selectCompareVideo('${side}', this.value)">
          <option value="">选择历史视频...</option>
          ${optionsHtml}
        </select>
      </div>
    `;
    bodyEl.innerHTML = '<div class="script-export-empty">请在上方选择一条历史视频进行对比</div>';
    return;
  }

  let data = compareState.cache.get(jobId) || null;
  if (!data) {
    bodyEl.innerHTML = '<div class="script-export-empty">正在加载分镜数据...</div>';
    try {
      data = await _loadCompareJobData(jobId);
    } catch (err) {
      bodyEl.innerHTML = `<div class="script-export-empty" style="color: #ef4444;">${escapeHtml(err.message || '加载失败')}</div>`;
      return;
    }
  }

  const scenes = Array.isArray(data && data.scenes) ? data.scenes : [];
  const durs = scenes.map(s => Math.max(0.1, Number(s.duration) || (Number(s.end || 0) - Number(s.start || 0)) || 0.1));
  const totalDur = scenes.length > 0
    ? Math.max(Number(scenes[scenes.length - 1].end || 0), durs.reduce((a, b) => a + b, 0))
    : 0;
  const sortedDurs = [...durs].sort((a, b) => a - b);
  const medianDur = sortedDurs.length ? sortedDurs[Math.floor(sortedDurs.length / 2)] : 0;
  const fastCnt = durs.filter(d => _getShotSpeedTier(d) === 'fast').length;

  const SPEED_COLORS = { fast: '#4f8df9', brisk: '#10b981', normal: '#f59e0b', long: '#fb7185' };
  const segsHtml = scenes.map((s, idx) => {
    const d = durs[idx];
    const tier = _getShotSpeedTier(d);
    const flexVal = Math.max(0.008, d / Math.max(0.1, totalDur));
    return `<button type="button" class="cmp-tl-seg" style="flex:${flexVal.toFixed(4)}; background:${SPEED_COLORS[tier]};" title="S${String(s.index).padStart(2, '0')} · ${d.toFixed(1)}s（点击定位）" onclick="jumpToCompareScene('${side}', ${s.index})"></button>`;
  }).join('');

  // Tag distribution counts
  const tagCounts = new Map();
  scenes.forEach(s => {
    const list = String(s.tags || '').split(',').map(x => x.trim()).filter(Boolean);
    list.forEach(t => tagCounts.set(t, (tagCounts.get(t) || 0) + 1));
  });
  const topTags = Array.from(tagCounts.entries()).sort((a, b) => b[1] - a[1]);
  const tagFilterHtml = topTags.length > 0
    ? `<div class="cmp-tag-strip">
         <button type="button" class="cmp-tag-pill ${activeTag === '全部' ? 'is-active' : ''}" onclick="setCompareSideTagFilter('${side}', '全部')">全部 (${scenes.length})</button>
         ${topTags.map(([tg, cnt]) => `<button type="button" class="cmp-tag-pill ${activeTag === tg ? 'is-active' : ''}" onclick="setCompareSideTagFilter('${side}', '${escapeHtml(tg).replace(/'/g, "\\'")}')">${escapeHtml(tg)} (${cnt})</button>`).join('')}
       </div>`
    : '';

  headEl.innerHTML = `
    <div class="cmp-selector-row">
      <span class="cmp-side-badge">${sideLabel}</span>
      <select class="cmp-video-select" onchange="selectCompareVideo('${side}', this.value)">
        ${optionsHtml}
      </select>
      <button type="button" class="secondary-btn cmp-open-single-btn" onclick="openWorkbench('${escapeHtml(jobId)}')" title="切到单窗工作台编辑这条视频">编辑</button>
    </div>
    <div class="cmp-stats-grid">
      <div class="cmp-stat-cell"><span class="cmp-stat-k">总时长</span><span class="cmp-stat-v">${_wbFmtClock(totalDur)}</span></div>
      <div class="cmp-stat-cell"><span class="cmp-stat-k">分镜数</span><span class="cmp-stat-v">${scenes.length} 镜</span></div>
      <div class="cmp-stat-cell"><span class="cmp-stat-k">中位镜长</span><span class="cmp-stat-v">${medianDur.toFixed(1)}s</span></div>
      <div class="cmp-stat-cell"><span class="cmp-stat-k">快切(&lt;1.5s)</span><span class="cmp-stat-v">${fastCnt} 镜</span></div>
    </div>
    <div class="cmp-tl-bar">${segsHtml}</div>
    ${tagFilterHtml}
  `;

  const visibleScenes = activeTag === '全部'
    ? scenes
    : scenes.filter(s => String(s.tags || '').split(',').map(x => x.trim()).includes(activeTag));

  if (!visibleScenes.length) {
    bodyEl.innerHTML = '<div class="script-export-empty">当前筛选标签下没有匹配分镜</div>';
    return;
  }

  bodyEl.innerHTML = visibleScenes.map(s => {
    const frameUrl = s.frame_path ? `${_seMediaUrl(s.frame_path)}&t=${encodeURIComponent(jobId)}` : '';
    const gifUrl = (s.webp_path || s.gif_path) ? `${_seMediaUrl(s.webp_path || s.gif_path)}&t=${encodeURIComponent(jobId)}` : '';
    const tagsList = String(s.tags || '').split(',').map(x => x.trim()).filter(Boolean);
    const tagsHtml = tagsList.length
      ? tagsList.map(t => `<span class="cmp-scene-tag ${_getTagStageClass(t)}">${escapeHtml(t)}</span>`).join('')
      : '<span class="cmp-scene-tag is-empty">无标签</span>';
    const durVal = (Number(s.duration) || (Number(s.end || 0) - Number(s.start || 0)) || 0).toFixed(1);
    const txt = (s.text || '').trim();
    const isHook3s = Number(s.start || 0) < 3.0;

    return `
      <article class="cmp-scene-card${isHook3s ? ' is-hook-3s' : ''}" data-scene-idx="${s.index}">
        <div class="cmp-scene-thumb" ${gifUrl && frameUrl ? `data-frame="${escapeHtml(frameUrl)}" data-gif="${escapeHtml(gifUrl)}"` : ''}>
          ${frameUrl ? `<img src="${escapeHtml(frameUrl)}" alt="S${s.index}" loading="lazy">` : '<span class="se-cover-placeholder">无图</span>'}
          <span class="cmp-scene-idx-badge">S${String(s.index).padStart(2, '0')}</span>
          <span class="cmp-scene-dur-badge">${durVal}s</span>
        </div>
        <div class="cmp-scene-info">
          <div class="cmp-scene-meta-row">
            <span class="cmp-scene-clock">${_wbFmtClock(s.start)}–${_wbFmtClock(s.end)}${isHook3s ? ' · 前3秒' : ''}</span>
            <div class="cmp-scene-tags">${tagsHtml}</div>
          </div>
          <div class="cmp-scene-text">${txt ? escapeHtml(txt).replace(/\n/g, '<br>') : '<span class="cmp-scene-muted">（无口播文案）</span>'}</div>
          ${txt ? `<div class="cmp-scene-actions"><button type="button" class="se-mini-link-btn cmp-copy-scene-btn" data-copy-text="${escapeHtml(txt)}">复制台词</button></div>` : ''}
        </div>
      </article>
    `;
  }).join('');

  // Subtle GPU enter motion when compare pane content updates (skip when parent view is already transitioning)
  if (!skipPaneAnim) {
    bodyEl.classList.remove('is-pane-entering');
    void bodyEl.offsetWidth;
    bodyEl.classList.add('is-pane-entering');
    bodyEl.addEventListener('animationend', () => bodyEl.classList.remove('is-pane-entering'), { once: true });
  }

  // Lightweight hover GIF preview & copy handlers
  bodyEl.querySelectorAll('.cmp-scene-thumb[data-gif]').forEach(box => {
    const img = box.querySelector('img');
    if (!img) return;
    box.addEventListener('mouseenter', () => {
      if (box.dataset.gif) img.src = box.dataset.gif;
    });
    box.addEventListener('mouseleave', () => {
      if (box.dataset.frame) img.src = box.dataset.frame;
    });
  });
  bodyEl.querySelectorAll('.cmp-copy-scene-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      copyToClipboard(btn.dataset.copyText || '', '已复制该镜台词');
    });
  });
}

// =========================================================================
// Script Export Mode (1 Row = 1 Video Preview, Edit & Excel Export)
// =========================================================================
let scriptExportRows = [];
let scriptExportTextMode = 'paragraph'; // 'paragraph' | 'lines'
let scriptExportOpenPickerRowIdx = -1;
let scriptExportLastSaved = null;

function _seMediaUrl(filePath) {
  if (!filePath) return '';
  return `/api/media?path=${encodeURIComponent(filePath)}`;
}

function _seFormatDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

let scriptExportExportKind = 'script'; // 'script' (left) | 'storyboard' (right)
let scriptExportActiveSheet = 0;       // numeric row index (0..N-1)

function _seMakePreviewSheetName(videoName, orderIdx) {
  const base = String(videoName || `视频${orderIdx}`)
    .replace(/\.(mp4|mov|mkv|avi|webm|m4v|flv|wmv)$/i, '')
    .replace(/[\[\]:*?/\\\r\n\t]+/g, '_')
    .trim();
  const prefix = `${String(orderIdx).padStart(2, '0')}_`;
  const trimmed = (base || `视频${orderIdx}`).slice(0, Math.max(1, 31 - prefix.length));
  return `${prefix}${trimmed}`;
}

function _seGetRowSceneStats(row) {
  const scenes = Array.isArray(row && row.scenes) ? row.scenes : [];
  let selectedCount = 0;
  let selectedDur = 0;
  scenes.forEach(sc => {
    if (sc && sc.selected !== false) {
      selectedCount += 1;
      selectedDur += Number(sc.duration || 0);
    }
  });
  return {
    total: scenes.length,
    selected: selectedCount,
    selectedDur: Math.round(selectedDur * 10) / 10,
  };
}

function _seGetAllStoryboardStats() {
  let totalScenes = 0;
  let selectedScenes = 0;
  let activeSheets = 0;
  scriptExportRows.forEach(row => {
    const st = _seGetRowSceneStats(row);
    totalScenes += st.total;
    selectedScenes += st.selected;
    if (st.selected > 0) activeSheets += 1;
  });
  return { totalScenes, selectedScenes, activeSheets, totalVideos: scriptExportRows.length };
}

function _seUpdateModalHeaderSummary() {
  const sub = document.getElementById('scriptExportModalSub');
  const exportBtn = document.getElementById('scriptExportExcelBtn');
  const exportBtnText = document.getElementById('scriptExportExcelBtnText');
  const copyBtn = document.getElementById('scriptExportCopyAllBtn');
  const n = scriptExportRows.length;
  const sbStats = _seGetAllStoryboardStats();

  if (sub) {
    if (scriptExportExportKind === 'storyboard') {
      sub.textContent = n > 0
        ? `共 ${sbStats.activeSheets} 个视频子表 · 已选 ${sbStats.selectedScenes}/${sbStats.totalScenes} 镜（可取消勾选不需要的分镜）`
        : '每个视频独立一个子工作表，包含分镜动图、静图、时间轴、台词与 AI 标签';
    } else {
      sub.textContent = n > 0
        ? `共 ${n} 个视频 · 一行一个视频（序号 / 产品 / 视频封面 / 视频名称 / 完整口播脚本）`
        : '一行一个视频（序号 / 产品 / 视频封面 / 视频名称 / 完整口播脚本）';
    }
  }
  if (exportBtn) {
    exportBtn.disabled = scriptExportExportKind === 'storyboard'
      ? (sbStats.selectedScenes === 0)
      : (n === 0);
  }
  if (exportBtnText) {
    if (scriptExportExportKind === 'storyboard') {
      exportBtnText.textContent = sbStats.activeSheets >= 2
        ? `导出分镜多表 Excel (${sbStats.activeSheets} 子表)`
        : (sbStats.activeSheets === 1 ? `导出分镜 Excel (${sbStats.selectedScenes} 镜)` : '导出分镜 Excel');
    } else {
      exportBtnText.textContent = n > 0 ? `导出完整脚本 Excel (${n} 条)` : '导出 Excel (.xlsx)';
    }
  }
  if (copyBtn) copyBtn.disabled = n === 0;
}

function _seRenderFooterInfo() {
  const infoEl = document.getElementById('scriptExportResultInfo');
  if (!infoEl) return;
  if (scriptExportLastSaved && scriptExportLastSaved.path && scriptExportLastSaved.export_kind === scriptExportExportKind) {
    const dirSafe = scriptExportLastSaved.dir || '';
    infoEl.innerHTML = `
      <span>已导出：<strong>${escapeHtml(scriptExportLastSaved.filename || '导出表格.xlsx')}</strong></span>
      ${dirSafe ? `<button type="button" class="script-export-folder-link" id="seOpenSavedDirBtn">打开所在文件夹</button>` : ''}
    `;
    const openDirBtn = document.getElementById('seOpenSavedDirBtn');
    if (openDirBtn) {
      openDirBtn.onclick = () => openPath(dirSafe);
    }
  } else if (scriptExportExportKind === 'storyboard') {
    const sbStats = _seGetAllStoryboardStats();
    infoEl.textContent = sbStats.activeSheets >= 2
      ? `将导出 1 份 Excel（共 ${sbStats.activeSheets} 个独立视频子表 · 已选 ${sbStats.selectedScenes}/${sbStats.totalScenes} 个分镜，内嵌动图与高清静图）`
      : (sbStats.activeSheets === 1
        ? `将导出 1 个视频子表 · 已选 ${sbStats.selectedScenes}/${sbStats.totalScenes} 个分镜（自动重排连续序号，内嵌动图与高清静图）`
        : '请至少勾选 1 个分镜后再导出');
  } else {
    const totalChars = scriptExportRows.reduce((acc, r) => acc + (r.script || '').replace(/\s+/g, '').length, 0);
    infoEl.textContent = scriptExportRows.length > 0
      ? `共 ${scriptExportRows.length} 行 · 合计 ${totalChars} 字 · 导出时自动内嵌高清封面并自适应行高`
      : '';
  }
}

function _playSePanelMotion(panel, direction) {
  if (!panel) return;
  panel.classList.remove('is-slide-from-right', 'is-slide-from-left');
  if (!direction) return;
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduceMotion) return;
  const cls = direction === 'right' ? 'is-slide-from-right' : 'is-slide-from-left';
  void panel.offsetWidth;
  panel.classList.add(cls);
  panel.addEventListener('animationend', () => panel.classList.remove(cls), { once: true });
}

function setScriptExportKind(kind, animate = true) {
  const nextKind = kind === 'storyboard' ? 'storyboard' : 'script';
  const prevKind = scriptExportExportKind;
  scriptExportExportKind = nextKind;

  const panelScript = document.getElementById('sePanelScript');
  const panelSb = document.getElementById('sePanelStoryboard');
  const btnScript = document.getElementById('seKindBtnScript');
  const btnSb = document.getElementById('seKindBtnStoryboard');
  const isSb = nextKind === 'storyboard';

  if (panelScript) panelScript.style.display = isSb ? 'none' : 'flex';
  if (panelSb) panelSb.style.display = isSb ? 'flex' : 'none';
  if (btnScript) {
    btnScript.classList.toggle('active', !isSb);
    btnScript.setAttribute('aria-selected', !isSb ? 'true' : 'false');
  }
  if (btnSb) {
    btnSb.classList.toggle('active', isSb);
    btnSb.setAttribute('aria-selected', isSb ? 'true' : 'false');
  }

  const kindGroup = document.getElementById('scriptExportKindGroup');
  if (kindGroup && typeof _positionSegThumb === 'function') {
    _positionSegThumb(kindGroup, '.param-seg-btn.active', !animate);
  }

  if (isSb) {
    if (typeof scriptExportActiveSheet !== 'number' || scriptExportActiveSheet < 0 || scriptExportActiveSheet >= scriptExportRows.length) {
      scriptExportActiveSheet = 0;
    }
    renderStoryboardExportPreview();
  } else {
    renderScriptExportTable();
    const modeGroup = document.querySelector('.script-export-mode-group');
    if (modeGroup && typeof _positionSegThumb === 'function') {
      _positionSegThumb(modeGroup, '.script-export-mode-btn.is-active', true);
    }
  }

  const shouldSlide = animate && prevKind !== nextKind;
  _playSePanelMotion(isSb ? panelSb : panelScript, shouldSlide ? (isSb ? 'right' : 'left') : '');
  _seUpdateModalHeaderSummary();
  _seRenderFooterInfo();
}

function selectStoryboardPreviewSheet(idx) {
  scriptExportActiveSheet = Number(idx) || 0;
  renderStoryboardExportPreview();
}

function _seSyncStoryboardSelectionUI(rowIdx) {
  const row = scriptExportRows[rowIdx];
  if (!row) return;
  const st = _seGetRowSceneStats(row);
  const allStats = _seGetAllStoryboardStats();

  // Update tab count pill & empty-sheet cue in place (zero scroll jump)
  const tabEl = document.querySelector(`#seSheetTabsBar .se-sheet-tab[data-sheet-idx="${rowIdx}"]`);
  if (tabEl) {
    tabEl.classList.toggle('is-empty-sheet', st.selected === 0);
    const cntEl = tabEl.querySelector('.se-sheet-tab-count');
    if (cntEl) {
      cntEl.textContent = st.selected === st.total ? `${st.total}镜` : `${st.selected}/${st.total}镜`;
    }
  }
  const summaryBadge = document.getElementById('seStoryboardSummaryBadge');
  if (summaryBadge) {
    summaryBadge.textContent = `${allStats.activeSheets} 个子表 · 已选 ${allStats.selectedScenes}/${allStats.totalScenes} 镜`;
  }
  const sheetStatEl = document.getElementById('seSbCurrentSheetStat');
  if (sheetStatEl) {
    sheetStatEl.textContent = `已选 ${st.selected} / ${st.total} 镜 · ${st.selectedDur.toFixed(1)}s`;
  }
  const resetBtn = document.getElementById('seSbSelectAllBtn');
  if (resetBtn) {
    resetBtn.style.display = st.selected < st.total ? 'inline-flex' : 'none';
  }
  const headChk = document.getElementById('seSbHeaderSelectAllChk');
  if (headChk) {
    headChk.checked = st.total > 0 && st.selected === st.total;
    headChk.indeterminate = st.selected > 0 && st.selected < st.total;
  }

  scriptExportLastSaved = null;
  _seUpdateModalHeaderSummary();
  _seRenderFooterInfo();
}

function toggleStoryboardSceneSelected(rowIdx, scenePos, checked) {
  const row = scriptExportRows[rowIdx];
  if (!row || !Array.isArray(row.scenes) || !row.scenes[scenePos]) return;
  row.scenes[scenePos].selected = Boolean(checked);
  const rowEl = document.querySelector(`#seStoryboardStage .se-sb-scene-row[data-scene-pos="${scenePos}"]`);
  if (rowEl) {
    rowEl.classList.toggle('is-excluded', !row.scenes[scenePos].selected);
    const chk = rowEl.querySelector('.se-sb-chk');
    if (chk && chk.checked !== row.scenes[scenePos].selected) {
      chk.checked = row.scenes[scenePos].selected;
    }
  }
  _seSyncStoryboardSelectionUI(rowIdx);
}

function toggleStoryboardSheetSelectAll(rowIdx, checked) {
  const row = scriptExportRows[rowIdx];
  if (!row || !Array.isArray(row.scenes)) return;
  const nextVal = Boolean(checked);
  row.scenes.forEach(sc => {
    if (sc) sc.selected = nextVal;
  });
  document.querySelectorAll('#seStoryboardStage .se-sb-scene-row').forEach(rowEl => {
    rowEl.classList.toggle('is-excluded', !nextVal);
    const chk = rowEl.querySelector('.se-sb-chk');
    if (chk) chk.checked = nextVal;
  });
  _seSyncStoryboardSelectionUI(rowIdx);
}

function renderStoryboardExportPreview() {
  const tabsBar = document.getElementById('seSheetTabsBar');
  const badge = document.getElementById('seStoryboardSummaryBadge');
  const stage = document.getElementById('seStoryboardStage');
  if (!tabsBar || !stage) return;

  const n = scriptExportRows.length;
  const allStats = _seGetAllStoryboardStats();
  if (badge) {
    badge.textContent = n > 0
      ? `${allStats.activeSheets} 个子表 · 已选 ${allStats.selectedScenes}/${allStats.totalScenes} 镜`
      : '';
  }

  if (!n) {
    tabsBar.innerHTML = '';
    stage.innerHTML = '<div class="script-export-empty">当前列表为空，请返回列表勾选历史视频。</div>';
    return;
  }

  if (typeof scriptExportActiveSheet !== 'number' || scriptExportActiveSheet < 0 || scriptExportActiveSheet >= n) {
    scriptExportActiveSheet = 0;
  }

  tabsBar.innerHTML = scriptExportRows.map((row, idx) => {
    const shName = _seMakePreviewSheetName(row.video_name, idx + 1);
    const st = _seGetRowSceneStats(row);
    const isAct = scriptExportActiveSheet === idx;
    const cntText = st.selected === st.total ? `${st.total}镜` : `${st.selected}/${st.total}镜`;
    return `
      <button type="button" class="se-sheet-tab${isAct ? ' is-active' : ''}${st.selected === 0 ? ' is-empty-sheet' : ''}" data-sheet-idx="${idx}" title="${escapeHtml(shName)}" onclick="selectStoryboardPreviewSheet(${idx})">
        <span style="overflow:hidden;text-overflow:ellipsis;">${escapeHtml(shName)}</span>
        <span class="se-sheet-tab-count">${cntText}</span>
      </button>
    `;
  }).join('');

  const rowIdx = scriptExportActiveSheet;
  const row = scriptExportRows[rowIdx];
  if (!row) return;
  const scenes = Array.isArray(row.scenes) ? row.scenes : [];
  const st = _seGetRowSceneStats(row);
  const shName = _seMakePreviewSheetName(row.video_name, rowIdx + 1);
  const prodPrefix = row.product ? `[${row.product}] ` : '';

  const sceneRowsHtml = scenes.length
    ? scenes.map((sc, sIdx) => {
      const isChecked = sc.selected !== false;
      const frameUrl = sc.frame_path ? _seMediaUrl(sc.frame_path) : '';
      const gifUrl = sc.gif_path ? _seMediaUrl(sc.gif_path) : '';
      const thumbImg = (frameUrl || gifUrl)
        ? `<img src="${frameUrl || gifUrl}" data-still="${frameUrl || gifUrl}" data-gif="${gifUrl}" alt="分镜 ${sIdx + 1}" loading="lazy"${gifUrl && frameUrl && gifUrl !== frameUrl ? ' onmouseenter="this.src=this.dataset.gif" onmouseleave="this.src=this.dataset.still"' : ''}>`
        : '<span class="se-sb-muted">无图</span>';
      const tagsList = String(sc.tags || '').split(/[,，、|]+/).map(t => t.trim()).filter(Boolean);
      const tagsHtml = tagsList.length
        ? tagsList.map(t => `<span class="se-sb-tag-chip">${escapeHtml(t)}</span>`).join('')
        : '<span class="se-sb-muted">—</span>';
      return `
        <div class="se-sb-scene-row${isChecked ? '' : ' is-excluded'}" data-scene-pos="${sIdx}">
          <label class="se-sb-chk-cell" title="勾选/取消导出此分镜">
            <input type="checkbox" class="se-sb-chk"${isChecked ? ' checked' : ''} onchange="toggleStoryboardSceneSelected(${rowIdx}, ${sIdx}, this.checked)">
          </label>
          <div class="se-sb-idx-num" style="text-align:center;font-weight:700;color:var(--text-secondary);font-variant-numeric:tabular-nums;">${sIdx + 1}</div>
          <div>
            <div class="se-sb-thumb">
              ${thumbImg}
              ${gifUrl ? '<span class="se-sb-thumb-badge">GIF</span>' : ''}
            </div>
          </div>
          <div class="se-sb-time">
            <div>${Number(sc.start || 0).toFixed(1)}s - ${Number(sc.end || 0).toFixed(1)}s</div>
            <div style="opacity:0.78;">时长 ${Number(sc.duration || 0).toFixed(1)}s</div>
          </div>
          <div class="se-sb-dialogue">${sc.text ? escapeHtml(sc.text) : '<span class="se-sb-muted">（无口播台词）</span>'}</div>
          <div class="se-sb-tags">${tagsHtml}</div>
          <div class="se-sb-notes">${sc.notes || sc.visual_desc ? escapeHtml(sc.notes || sc.visual_desc) : '<span class="se-sb-muted">—</span>'}</div>
        </div>
      `;
    }).join('')
    : '<div class="script-export-empty">该视频暂无分镜记录</div>';

  stage.innerHTML = `
    <div class="se-sb-sheet-banner">
      <div class="se-sb-sheet-banner-title">子工作表「${escapeHtml(shName)}」 · ${escapeHtml(prodPrefix + (row.video_name || ''))}</div>
      <div class="se-sb-sheet-banner-actions">
        <span class="se-sb-sheet-stat" id="seSbCurrentSheetStat">已选 ${st.selected} / ${st.total} 镜 · ${st.selectedDur.toFixed(1)}s</span>
        <button type="button" class="secondary-btn" id="seSbSelectAllBtn" onclick="toggleStoryboardSheetSelectAll(${rowIdx}, true)" style="padding: 3px 9px; font-size: 11px; display: ${st.selected < st.total ? 'inline-flex' : 'none'};">恢复全选</button>
      </div>
    </div>
    <div class="se-sb-scene-head">
      <label class="se-sb-chk-cell" title="全选 / 取消全选当前视频分镜">
        <input type="checkbox" class="se-sb-chk" id="seSbHeaderSelectAllChk"${st.total > 0 && st.selected === st.total ? ' checked' : ''} onchange="toggleStoryboardSheetSelectAll(${rowIdx}, this.checked)">
      </label>
      <div style="text-align:center;">序号</div>
      <div>分镜画面（悬停看动图）</div>
      <div>时间轴</div>
      <div>旁白 / 台词</div>
      <div>标签</div>
      <div>备注 / 画面描述</div>
    </div>
    <div class="script-export-table-body">${sceneRowsHtml}</div>
  `;

  const headChk = document.getElementById('seSbHeaderSelectAllChk');
  if (headChk) {
    headChk.indeterminate = st.selected > 0 && st.selected < st.total;
  }
}

function renderScriptExportTable() {
  const body = document.getElementById('scriptExportTableBody');
  if (!body) return;
  _seUpdateModalHeaderSummary();
  _seRenderFooterInfo();

  if (!scriptExportRows.length) {
    body.innerHTML = '<div class="script-export-empty">当前列表为空，请关闭后重新勾选历史视频。</div>';
    return;
  }

  body.innerHTML = scriptExportRows.map((row, idx) => {
    const cands = Array.isArray(row.cover_candidates) ? row.cover_candidates : [];
    const curCandIdx = Math.max(0, cands.findIndex(c => c.path === row.cover_path));
    const coverHtml = row.cover_path
      ? `<img src="${_seMediaUrl(row.cover_path)}" alt="封面" loading="lazy">`
      : '<span class="se-cover-placeholder">无封面</span>';
    const switchBtnHtml = cands.length > 1
      ? `<button type="button" class="se-cover-switch-btn${scriptExportOpenPickerRowIdx === idx ? ' is-open' : ''}" data-se-action="toggle-picker" data-row-idx="${idx}">换封面 (${curCandIdx + 1}/${cands.length})</button>`
      : '';

    const pickerHtml = (scriptExportOpenPickerRowIdx === idx && cands.length > 1)
      ? `<div class="se-cover-picker">
           <div class="se-cover-picker-head">
             <span>选择该视频的任意分镜作为导出封面（共 ${cands.length} 帧可选）</span>
             <button type="button" class="se-mini-link-btn" data-se-action="close-picker" data-row-idx="${idx}">收起</button>
           </div>
           <div class="se-cover-picker-strip">
             ${cands.map(c => `
               <button type="button" class="se-picker-thumb${c.path === row.cover_path ? ' is-selected' : ''}" data-se-action="pick-cover" data-row-idx="${idx}" data-cover-path="${escapeHtml(c.path)}" title="分镜 S${String(c.scene_index).padStart(2, '0')} (${_seFormatDuration(c.start)})">
                 <img src="${_seMediaUrl(c.path)}" alt="S${c.scene_index}" loading="lazy">
                 <span class="se-picker-thumb-tag">S${String(c.scene_index).padStart(2, '0')}</span>
               </button>
             `).join('')}
           </div>
         </div>`
      : '';

    const charCount = (row.script || '').replace(/\s+/g, '').length;
    const metaText = `${row.scene_count || 0} 镜 · ${_seFormatDuration(row.duration)}`;

    return `
      <div class="se-row-block" data-row-idx="${idx}">
        <div class="se-row-grid">
          <div class="se-cell-idx">${idx + 1}</div>
          <div class="se-cell-product">
            <textarea class="se-product-input" data-row-idx="${idx}" placeholder="填写产品名...">${escapeHtml(row.product || '')}</textarea>
          </div>
          <div class="se-cell-cover">
            <div class="se-cover-box" data-se-action="toggle-picker" data-row-idx="${idx}" title="${cands.length > 1 ? '点击切换该视频其他分镜作为封面' : '视频首镜封面'}">
              ${coverHtml}
            </div>
            ${switchBtnHtml}
          </div>
          <div class="se-cell-name">
            <textarea class="se-name-input" data-row-idx="${idx}" placeholder="输入视频名称...">${escapeHtml(row.video_name || '')}</textarea>
            <div class="se-name-meta">${metaText}</div>
          </div>
          <div class="se-cell-script">
            <textarea class="se-script-textarea" data-row-idx="${idx}" placeholder="该视频暂无识别到的口播文案，可手动补充...">${escapeHtml(row.script || '')}</textarea>
            <div class="se-script-meta">
              <span class="se-char-count" data-char-count-idx="${idx}">${charCount} 字</span>
              <button type="button" class="se-mini-link-btn" data-se-action="copy-row" data-row-idx="${idx}">
                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>
                <span>复制文案</span>
              </button>
            </div>
          </div>
          <div class="se-cell-ops">
            <button type="button" class="se-op-btn" data-se-action="move-up" data-row-idx="${idx}" ${idx === 0 ? 'disabled' : ''} title="上移一行">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="18 15 12 9 6 15"/></svg>
            </button>
            <button type="button" class="se-op-btn" data-se-action="move-down" data-row-idx="${idx}" ${idx === scriptExportRows.length - 1 ? 'disabled' : ''} title="下移一行">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>
            </button>
            <button type="button" class="se-op-btn is-danger" data-se-action="remove-row" data-row-idx="${idx}" title="从本次导出移除">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
            </button>
          </div>
        </div>
        ${pickerHtml}
      </div>
    `;
  }).join('');

  body.querySelectorAll('.se-product-input').forEach(el => {
    el.addEventListener('input', () => {
      const i = Number(el.dataset.rowIdx);
      if (scriptExportRows[i]) {
        scriptExportRows[i].product = el.value;
      }
    });
  });

  body.querySelectorAll('.se-name-input').forEach(el => {
    el.addEventListener('input', () => {
      const i = Number(el.dataset.rowIdx);
      if (scriptExportRows[i]) {
        scriptExportRows[i].video_name = el.value;
      }
    });
  });

  body.querySelectorAll('.se-script-textarea').forEach(el => {
    el.addEventListener('input', () => {
      const i = Number(el.dataset.rowIdx);
      if (scriptExportRows[i]) {
        scriptExportRows[i].script = el.value;
        scriptExportRows[i].edited = true;
        const cntEl = body.querySelector(`[data-char-count-idx="${i}"]`);
        if (cntEl) cntEl.textContent = `${el.value.replace(/\s+/g, '').length} 字`;
        scriptExportLastSaved = null;
        _seRenderFooterInfo();
      }
    });
  });

  body.querySelectorAll('[data-se-action]').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const action = btn.dataset.seAction;
      const i = Number(btn.dataset.rowIdx);
      if (Number.isNaN(i) || !scriptExportRows[i]) return;

      if (action === 'toggle-picker') {
        const cands = scriptExportRows[i].cover_candidates || [];
        if (cands.length <= 1) return;
        scriptExportOpenPickerRowIdx = scriptExportOpenPickerRowIdx === i ? -1 : i;
        renderScriptExportTable();
      } else if (action === 'close-picker') {
        scriptExportOpenPickerRowIdx = -1;
        renderScriptExportTable();
      } else if (action === 'pick-cover') {
        const chosen = btn.dataset.coverPath || '';
        if (chosen) {
          scriptExportRows[i].cover_path = chosen;
          scriptExportOpenPickerRowIdx = -1;
          renderScriptExportTable();
        }
      } else if (action === 'copy-row') {
        const txt = (scriptExportRows[i].script || '').trim();
        if (!txt) {
          showToast('该视频暂无可复制的文案');
          return;
        }
        copyToClipboard(txt, '已复制该视频完整口播脚本');
      } else if (action === 'move-up' && i > 0) {
        const tmp = scriptExportRows[i - 1];
        scriptExportRows[i - 1] = scriptExportRows[i];
        scriptExportRows[i] = tmp;
        scriptExportOpenPickerRowIdx = -1;
        renderScriptExportTable();
      } else if (action === 'move-down' && i < scriptExportRows.length - 1) {
        const tmp = scriptExportRows[i + 1];
        scriptExportRows[i + 1] = scriptExportRows[i];
        scriptExportRows[i] = tmp;
        scriptExportOpenPickerRowIdx = -1;
        renderScriptExportTable();
      } else if (action === 'remove-row') {
        scriptExportRows.splice(i, 1);
        scriptExportOpenPickerRowIdx = -1;
        scriptExportLastSaved = null;
        renderScriptExportTable();
      }
    });
  });
}

function setScriptExportTextMode(mode) {
  scriptExportTextMode = mode === 'lines' ? 'lines' : 'paragraph';
  document.querySelectorAll('.script-export-mode-btn').forEach(btn => {
    btn.classList.toggle('is-active', btn.dataset.scriptMode === scriptExportTextMode);
  });
  const modeGroup = document.querySelector('.script-export-mode-group');
  if (modeGroup && typeof _positionSegThumb === 'function') {
    _positionSegThumb(modeGroup, '.script-export-mode-btn.is-active', false);
  }
  let skippedEdited = 0;
  scriptExportRows.forEach(row => {
    if (row.edited) {
      skippedEdited += 1;
      return;
    }
    row.script = scriptExportTextMode === 'lines' ? (row.line_script || '') : (row.full_script || '');
  });
  renderScriptExportTable();
  if (skippedEdited > 0) {
    showToast(`已切换排版（保留了 ${skippedEdited} 条已手动编辑的脚本）`);
  }
}

function applyBatchProductToScriptRows() {
  const input = document.getElementById('seBatchProductInput');
  const val = (input ? input.value : '').trim();
  if (!val) {
    showToast('请先输入要批量填入的产品名称');
    if (input) input.focus();
    return;
  }
  if (!scriptExportRows.length) return;
  scriptExportRows.forEach(row => {
    row.product = val;
  });
  renderScriptExportTable();
  showToast(`已将「${val}」填入全部 ${scriptExportRows.length} 行`);
}

function copyAllScriptExportRows() {
  if (!scriptExportRows.length) return;
  const text = scriptExportRows
    .map((r, idx) => {
      const prod = (r.product || '').trim();
      const head = prod ? `${idx + 1}. [${prod}] ${r.video_name || '未命名视频'}` : `${idx + 1}. ${r.video_name || '未命名视频'}`;
      return `${head}\n${(r.script || '（无口播文案）').trim()}`;
    })
    .join('\n\n');
  copyToClipboard(text, `已复制全部 ${scriptExportRows.length} 条视频脚本`);
}

async function openScriptExportModal() {
  const ids = Array.from(selectedHistoryJobIds);
  if (ids.length === 0) {
    showToast('请先勾选至少一个历史视频');
    return;
  }
  const body = document.getElementById('scriptExportTableBody');
  if (!viewScriptExport || !body) return;

  scriptExportRows = [];
  scriptExportTextMode = 'paragraph';
  scriptExportExportKind = 'script';
  scriptExportActiveSheet = 0;
  scriptExportOpenPickerRowIdx = -1;
  scriptExportLastSaved = null;

  try {
    // Fetch preview from SQLite (~5ms) BEFORE triggering View Transition so table slides in populated with zero spinner flash
    const res = await fetch('/api/jobs/script-export/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_ids: ids })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      throw new Error(data.detail || '加载脚本总表失败');
    }
    scriptExportRows = (data.rows || []).map(r => ({
      ...r,
      product: r.product || '',
      script: r.full_script || '',
      edited: false,
      scenes: Array.isArray(r.scenes) ? r.scenes.map(sc => ({ ...sc, selected: true })) : []
    }));
    switchView('script_export', {
      beforeShow: () => {
        document.querySelectorAll('.script-export-mode-btn').forEach(btn => {
          btn.classList.toggle('is-active', btn.dataset.scriptMode === 'paragraph');
        });
        setScriptExportKind('script', false);
      }
    });
  } catch (err) {
    switchView('script_export', {
      beforeShow: () => {
        body.innerHTML = `<div class="script-export-empty" style="color: #ef4444;">加载失败：${escapeHtml(err.message || '未知错误')}</div>`;
        _seUpdateModalHeaderSummary();
        _seRenderFooterInfo();
      }
    });
  }
}

function closeScriptExportModal() {
  scriptExportOpenPickerRowIdx = -1;
  switchView('extractor');
  fetchHistoryJobs();
}

async function runBatchScriptExcelExport() {
  if (!scriptExportRows.length) return;
  const kind = scriptExportExportKind === 'storyboard' ? 'storyboard' : 'script';
  const sbStats = _seGetAllStoryboardStats();
  if (kind === 'storyboard' && sbStats.selectedScenes === 0) {
    showToast('请至少勾选 1 个分镜后再导出');
    return;
  }

  const btn = document.getElementById('scriptExportExcelBtn');
  const btnText = document.getElementById('scriptExportExcelBtnText');
  if (btn) btn.disabled = true;
  if (btnText) {
    btnText.textContent = kind === 'storyboard'
      ? `正在装订分镜多表 (${sbStats.activeSheets} 子表 · ${sbStats.selectedScenes} 镜)...`
      : `正在生成 Excel (${scriptExportRows.length} 条)...`;
  }

  try {
    const payload = {
      export_kind: kind,
      open: true,
      rows: scriptExportRows.map(r => {
        const base = {
          job_id: r.job_id,
          product: r.product || '',
          video_name: r.video_name,
          script: r.script,
          cover_path: r.cover_path
        };
        if (kind === 'storyboard' && Array.isArray(r.scenes)) {
          base.selected_scene_positions = r.scenes
            .map((sc, pos) => (sc && sc.selected !== false ? pos : -1))
            .filter(pos => pos >= 0);
        }
        return base;
      })
    };
    const res = await fetch('/api/jobs/script-export/excel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      throw new Error(data.detail || '导出 Excel 失败');
    }
    scriptExportLastSaved = {
      export_kind: kind,
      path: data.path,
      dir: data.dir,
      filename: data.filename
    };
    _seRenderFooterInfo();
    if (kind === 'storyboard') {
      const cnt = data.sheet_count || data.count || sbStats.activeSheets;
      const scCnt = data.scene_count || sbStats.selectedScenes;
      showToast(cnt >= 2
        ? `已导出分镜多表 Excel（共 ${cnt} 个视频子表 · ${scCnt} 镜）并打开`
        : `已导出分镜脚本 Excel（${scCnt} 镜）并打开`);
    } else {
      showToast(`已导出 ${data.count || scriptExportRows.length} 条视频脚本总表并打开 Excel`);
    }
  } catch (err) {
    showToast(err.message || '导出 Excel 失败');
  } finally {
    _seUpdateModalHeaderSummary();
  }
}

document.addEventListener('keydown', (e) => {
  if (typeof _isOnboardingWelcomeOpen === 'function' && _isOnboardingWelcomeOpen()) {
    if (e.key === 'Escape') {
      e.preventDefault();
      finishOnboardingTour(true);
    } else if (e.key === 'Enter' || e.key === 'ArrowRight') {
      e.preventDefault();
      beginSpotlightFromWelcome();
    }
    return;
  }
  if (typeof _isOnboardingActive === 'function' && _isOnboardingActive()) {
    if (e.key === 'Escape') {
      e.preventDefault();
      finishOnboardingTour(true);
    } else if (e.key === 'ArrowRight' || e.key === 'Enter') {
      e.preventDefault();
      stepOnboardingTour(1);
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      stepOnboardingTour(-1);
    }
    return;
  }
  if (e.key === 'Escape') {
    const _isShown = (id) => {
      const el = document.getElementById(id);
      return Boolean(el && el.style.display && el.style.display !== 'none');
    };
    // 1. Topmost dialogs / popovers / modals close first (never accidentally exit view underneath)
    if (_isShown('appDialogOverlay')) {
      const cancelBtn = document.querySelector('#appDialogOverlay .app-dialog-btn.secondary, #appDialogOverlay .app-dialog-btn');
      if (cancelBtn) { e.preventDefault(); cancelBtn.click(); }
      return;
    }
    if (document.querySelector('.scene-tag-picker-popover')) {
      e.preventDefault();
      if (typeof closeSceneTagPicker === 'function') closeSceneTagPicker();
      return;
    }
    const modalClosers = [
      { id: 'tagPresetModal', fn: () => typeof closeTagPresetModal === 'function' && closeTagPresetModal() },
      { id: 'updateModalOverlay', fn: () => typeof closeUpdateModal === 'function' && closeUpdateModal() },
      { id: 'extGuideModalOverlay', fn: () => typeof closeExtensionGuideModal === 'function' && closeExtensionGuideModal() },
      { id: 'mcpModalOverlay', fn: () => typeof closeMcpModal === 'function' && closeMcpModal() },
      { id: 'rewriteModalOverlay', fn: () => typeof closeRewriteModal === 'function' && closeRewriteModal() },
      { id: 'scriptAnalysisModalOverlay', fn: () => typeof closeScriptAnalysisModal === 'function' && closeScriptAnalysisModal() },
    ];
    const openModals = modalClosers
      .filter(m => _isShown(m.id))
      .map(m => {
        const el = document.getElementById(m.id);
        const z = el ? (parseInt(window.getComputedStyle(el).zIndex, 10) || 0) : 0;
        return { ...m, z };
      })
      .sort((a, b) => b.z - a.z);
    if (openModals.length > 0) {
      e.preventDefault();
      openModals[0].fn();
      return;
    }
    if (_isShown('miniVideoPopover')) {
      e.preventDefault();
      if (typeof closeMiniVideoPopover === 'function') closeMiniVideoPopover(true);
      return;
    }

    // 2. If user is actively typing in an input/textarea, first Esc cleanly exits editing
    const activeEl = document.activeElement;
    const activeTag = (activeEl && activeEl.tagName) || '';
    if (activeTag === 'INPUT' || activeTag === 'TEXTAREA' || activeTag === 'SELECT' || activeEl?.isContentEditable) {
      e.preventDefault();
      try { activeEl.blur(); } catch (err) {}
      return;
    }

    // 3. Return from full-window views (Script Export / Storyboard Workbench -> origin page)
    if (viewScriptExport && viewScriptExport.style.display === 'flex') {
      e.preventDefault();
      closeScriptExportModal();
    } else if (_currentViewName === 'workbench') {
      e.preventDefault();
      goBackFromWorkbench();
    }
    return;
  }
  if (e.code === 'Space' && _currentViewName === 'workbench') {
    const tag = (document.activeElement && document.activeElement.tagName) || '';
    if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT' && !document.activeElement?.isContentEditable) {
      e.preventDefault();
      if (typeof toggleWorkbenchVideoPlay === 'function') toggleWorkbenchVideoPlay();
    }
  }
});

if (historySelectAllChk) {
  historySelectAllChk.addEventListener('change', () => {
    const isScriptExportMode = historyBatchMode && historySelectionPurpose === 'script_export';
    const visible = typeof _getFilteredUnifiedLibraryItems === 'function' ? _getFilteredUnifiedLibraryItems() : [];
    const analyzedItems = visible.filter(x => x.status === 'analyzed' && x.job_id);
    const pendingItems = isScriptExportMode
      ? []
      : visible.filter(x => x.status === 'pending' && x.kind === 'video' && (x._extractKey || x.file_path) && !_dlExtractStates.has(x._extractKey || x.file_path));
    if (historySelectAllChk.checked) {
      analyzedItems.forEach(x => selectedHistoryJobIds.add(x.job_id));
      pendingItems.forEach(x => _dlSelectedIds.add(x.id));
    } else {
      analyzedItems.forEach(x => selectedHistoryJobIds.delete(x.job_id));
      pendingItems.forEach(x => _dlSelectedIds.delete(x.id));
    }
    renderHistoryJobs(getFilteredHistoryJobs());
    updateHistoryBatchUI();
  });
}

if (historyBatchRetagBtn) {
  historyBatchRetagBtn.addEventListener('click', async () => {
    const ids = Array.from(selectedHistoryJobIds);
    if (ids.length === 0) return;
    const origText = historyBatchRetagBtn.innerHTML;
    const modelLabel = _getActiveVisionModelLabel();
    historyBatchRetagBtn.disabled = true;
    historyBatchRetagBtn.innerHTML = `<span>正在打标 (${ids.length}个)...</span>`;
    try {
      showToast(`🧠 正在使用本地 ${modelLabel} 批量重新打标 ${ids.length} 个视频（纯本地离线）...`);
      const res = await fetch('/api/jobs/batch-auto-tag', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_ids: ids })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.detail || '批量打标失败');
      const doneModel = data.model_name || modelLabel;
      showToast(`✨ 本地 ${doneModel} 已完成 ${data.updated_jobs || 0} 个视频（${data.updated_scenes || 0} 个分镜）的 AI 重新打标！`);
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
    const jobIds = Array.from(selectedHistoryJobIds);
    const allUnified = typeof _getUnifiedVideoLibraryItems === 'function' ? _getUnifiedVideoLibraryItems() : [];
    const pendingTargets = allUnified.filter(
      x => x.status === 'pending' && x.kind === 'video' && _dlSelectedIds.has(x.id) && !_dlExtractStates.has(x._extractKey || x.file_path || '')
    );
    const totalCount = jobIds.length + pendingTargets.length;
    if (totalCount === 0) return;

    let confirmMsg = '';
    if (jobIds.length > 0 && pendingTargets.length > 0) {
      confirmMsg = `确定要批量删除选中的 ${jobIds.length} 个已拆解视频与 ${pendingTargets.length} 个待拆解视频吗？\n（本地原片及分镜文件将被移除，已加入爆款灵感库的收藏不受影响）`;
    } else if (pendingTargets.length > 0) {
      confirmMsg = `确定要批量删除选中的 ${pendingTargets.length} 个待拆解视频吗？\n（本地对应的待拆解原片文件将被一并删除）`;
    } else {
      confirmMsg = `确定要批量删除选中的 ${jobIds.length} 个历史视频及其分镜文件吗？\n（已加入爆款素材库的收藏不受影响）`;
    }
    const confirmed = await showAppConfirm(confirmMsg, { confirmText: `删除 ${totalCount} 个`, danger: true });
    if (!confirmed) return;

    historyBatchDeleteBtn.disabled = true;
    stopDownloadsHoverVideo(true);
    try {
      let deletedAnalyzed = 0;
      let deletedPending = 0;
      if (jobIds.length > 0) {
        const res = await fetch('/api/jobs/batch-delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ job_ids: jobIds })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.success) throw new Error(data.detail || '批量删除拆解记录失败');
        deletedAnalyzed = data.deleted || jobIds.length;
        selectedHistoryJobIds.clear();
      }
      if (pendingTargets.length > 0) {
        const filePaths = pendingTargets.map(x => x.file_path).filter(Boolean);
        const videoIds = pendingTargets.map(x => x.video_id).filter(Boolean);
        if (filePaths.length > 0 || videoIds.length > 0) {
          const res = await fetch('/api/downloads/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ file_paths: filePaths, video_ids: videoIds })
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data.ok) throw new Error(data.detail || '批量删除待拆解视频失败');
        }
        const rmIds = new Set(pendingTargets.map(x => x.id));
        const rmPaths = new Set(filePaths);
        const rmVids = new Set(videoIds);
        for (const t of pendingTargets) {
          _dlSelectedIds.delete(t.id);
          if (t._extractKey) _stagedUploadCards.delete(t._extractKey);
        }
        for (const [k, stg] of Array.from(_stagedUploadCards.entries())) {
          if (rmIds.has(stg.id) || (stg.file_path && rmPaths.has(stg.file_path)) || (stg.video_id && rmVids.has(stg.video_id))) {
            _stagedUploadCards.delete(k);
          }
        }
        if (Array.isArray(_dlRawItems)) {
          _dlRawItems = _dlRawItems.filter(it => !rmIds.has(it.id) && !(it.file_path && rmPaths.has(it.file_path)));
        }
        if (_stagedUploadCards.size === 0 && resetBtn && !state.isProcessing) {
          resetBtn.style.display = 'none';
        }
        deletedPending = pendingTargets.length;
      }
      const deletedTotal = deletedAnalyzed + deletedPending;
      showToast(`🗑️ 已批量删除 ${deletedTotal} 个视频`);
      if (jobIds.length > 0) await fetchHistoryJobs();
      if (typeof loadDownloadsBox === 'function') await loadDownloadsBox(true);
      renderUnifiedHomeLibrary();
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

async function openWorkbench(jobId, opts = {}) {
  const fromView = opts.fromView || (
    (_currentViewName === 'downloads' || _currentViewName === 'favorites' || _currentViewName === 'extractor')
      ? _currentViewName
      : _workbenchReturnView
  );
  _workbenchReturnView = fromView || 'extractor';
  _updateWorkbenchBackLabel();
  if (typeof compareState !== 'undefined' && compareState.cache) {
    compareState.cache.delete(jobId);
  }
  try {
    // Fetch data from local SQLite (~5ms) BEFORE triggering View Transition so the populated workbench glides in cleanly without a loading-spinner flash
    const [, res] = await Promise.all([
      fetchFavoritesList(),
      fetch(`/api/jobs/${jobId}/workbench`)
    ]);
    if (!res.ok) throw new Error('未能获取分镜工作台数据');
    const data = await res.json();
    currentWorkbenchData = data;
    switchView('workbench', {
      beforeShow: () => {
        renderWorkbench(data);
      }
    });
  } catch (err) {
    console.error(err);
    switchView('workbench', {
      beforeShow: () => {
        wbContentList.innerHTML = `
          <div class="empty-state">
            <div class="empty-icon">⚠️</div>
            <h3>加载工作台失败</h3>
            <p>${escapeHtml(err.message)}</p>
          </div>
        `;
      }
    });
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
  else if (cleanLabel.includes('口播')) iconSvg = UI_ICONS.mic;
  else if (cleanLabel.includes('出镜') || cleanLabel.includes('特写') || cleanLabel.includes('展示') || cleanLabel.includes('质地') || cleanLabel.includes('试用') || cleanLabel.includes('使用动作') || cleanLabel.includes('对比') || cleanLabel.includes('背书') || cleanLabel.includes('科研')) iconSvg = UI_ICONS.image;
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
  { tag: 'USP', category: 'script', prompt: '08 USP：核心成分、独家配方或专研专利科技', builtin: true },
  { tag: '机制', category: 'script', prompt: '价格对比、买赠福利、赠品礼盒与活动机制', builtin: true },
  { tag: '权威背书', category: 'script', prompt: '09 权威背书：大品牌信赖、明星同款/代言人、特证报告', builtin: true },
  { tag: '情绪', category: 'script', prompt: '14 情绪：反向凡尔赛、假缺点反转、马后炮骂醒', builtin: true },
  { tag: '同框', category: 'visual', prompt: '10 同框：梳妆台大牌同框、明星同框或后台造型', builtin: true },
  { tag: '超级效果', category: 'visual', prompt: '11 超级效果：素颜水光紧致脸蛋特写或前后对比', builtin: true },
  { tag: '使用动作', category: 'visual', prompt: '使用动作：上脸/眼周/手部涂抹推开、按压轻拍、滚珠打圈或提拉等使用动作', builtin: true },
  { tag: '实验', category: 'visual', prompt: '13 实验：实测对比实验（碎纸屑/吸油纸/乳化/仪器测值）', builtin: true },
  { tag: '产品展示', category: 'visual', prompt: '手持产品瓶身/礼盒开箱或静物堆头展示', builtin: true },
  { tag: '效果质地', category: 'visual', prompt: '滴管滴液、倒出精华水感流动性或膏体微距特写', builtin: true },
  { tag: '特征', category: 'visual', prompt: '04 特征：高价红圈截图、金币特效、梗图或证书卡片', builtin: true },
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

function _sliceTextByRatioClient(text, ratio) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  if (!clean || ratio >= 0.96) return clean;
  const target = Math.max(1, Math.round(clean.length * Math.max(0.05, Math.min(1, ratio))));
  if (target >= clean.length) return clean;
  const punc = /[，,。！？!?；;、\n ]/;
  let bestPos = -1;
  let bestDist = 999;
  const lo = Math.max(1, target - 4);
  const hi = Math.min(clean.length - 1, target + 5);
  for (let i = lo; i <= hi; i++) {
    if (punc.test(clean[i])) {
      const d = Math.abs(i - target);
      if (d < bestDist) {
        bestDist = d;
        bestPos = i;
      }
    }
  }
  const cutIdx = bestPos >= 0 ? bestPos + 1 : target;
  return clean.slice(0, cutIdx).replace(/[，,、;； ]+$/, '') || clean.slice(0, target);
}

function _getPreciseHook3sForScene(scene, liveTextOverride = null) {
  if (!scene || Number(scene.start || 0) >= 3.0) return '';
  const raw = String(liveTextOverride !== null ? liveTextOverride : (scene.golden_quote || scene.text || '')).trim();
  if (!raw) return '';
  const st = Number(scene.start || 0);
  const et = Number(scene.end || (st + Number(scene.duration || 0)));
  if (et <= 3.15) return raw;
  const savedHook = String(scene.hook_3s_text || '').trim();
  if (savedHook && raw.includes(savedHook)) return savedHook;
  const ratio = (typeof scene.hook_3s_ratio === 'number' && scene.hook_3s_ratio > 0)
    ? scene.hook_3s_ratio
    : ((3.0 - st) / Math.max(0.2, et - st));
  return _sliceTextByRatioClient(raw, ratio);
}

function _getPreciseWorkbenchHook3sText(scenes) {
  return (scenes || [])
    .filter(_isHook3sScene)
    .map(s => {
      const el = document.getElementById(`scene-text-${s.index}`);
      const liveTxt = el ? el.value : null;
      return _getPreciseHook3sForScene(s, liveTxt);
    })
    .filter(Boolean)
    .join(' ')
    .trim();
}

function copyWorkbenchHook3sText() {
  const scenes = (currentWorkbenchData && currentWorkbenchData.scenes) || [];
  const preciseText = _getPreciseWorkbenchHook3sText(scenes);
  if (!preciseText) {
    showToast('前 3 秒镜头暂无口播台词');
    return;
  }
  copyToClipboard(preciseText, '⚡ 已复制精准前 3 秒钩子文案！');
}

function toggleWorkbenchMontageGroup(groupId) {
  const grpEl = document.getElementById(`wb-montage-group-${groupId}`);
  if (!grpEl) return;
  const collapsed = grpEl.classList.toggle('is-collapsed');
  const btn = grpEl.querySelector('.wb-montage-toggle-btn');
  if (btn) btn.textContent = collapsed ? '展开快切 ▾' : '折叠快切 ▴';
}

function _expandMontageGroupForScene(sceneIndex) {
  const card = document.getElementById(`scene-card-${sceneIndex}`);
  if (!card) return;
  const grp = card.closest('.wb-montage-group.is-collapsed');
  if (grp) {
    grp.classList.remove('is-collapsed');
    const btn = grp.querySelector('.wb-montage-toggle-btn');
    if (btn) btn.textContent = '折叠快切 ▴';
  }
}

function _computeWorkbenchMontageMeta(scenes) {
  const meta = new Map();
  let i = 0;
  let gid = 0;
  while (i < scenes.length) {
    if (Number(scenes[i].duration || 0) <= 1.15) {
      let j = i;
      while (j < scenes.length && Number(scenes[j].duration || 0) <= 1.15) j++;
      if (j - i >= 3) {
        gid += 1;
        const slice = scenes.slice(i, j);
        const totalDur = slice.reduce((acc, s) => acc + Number(s.duration || 0), 0);
        slice.forEach((sc, pos) => {
          meta.set(sc.index, {
            groupId: gid,
            isStart: pos === 0,
            isEnd: pos === slice.length - 1,
            count: slice.length,
            totalDur,
            scenes: slice,
          });
        });
        i = j;
        continue;
      }
    }
    i += 1;
  }
  return meta;
}

function _getTagStageClass(tag) {
  const s = String(tag || '');
  if (/情绪|痛点|品类PK|需求|人群/.test(s)) return 'is-stage-hook';
  if (/USP|权威背书|同框|特征/.test(s)) return 'is-stage-sell';
  if (/超级效果|使用动作|实验|场景|类型/.test(s)) return 'is-stage-proof';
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

function _getTagDimension(tag) {
  const raw = String(tag || '').trim();
  const clean = raw.replace(/^[^\u4e00-\u9fffA-Za-z0-9]+/, '').trim();
  if (!clean) return 'visual';
  if (typeof allPresetTags !== 'undefined' && Array.isArray(allPresetTags)) {
    const found = allPresetTags.find(item => {
      const n = String(item && item.tag || '').trim();
      return n === raw || n === clean;
    });
    if (found && found.category === 'script') return 'script';
    if (found && found.category === 'visual') return 'visual';
  }
  if (/使用动作/.test(clean)) return 'visual';
  if (/^(需求|人群|痛点|场景|品类PK|USP|机制|权威背书|情绪)$/.test(clean)) return 'script';
  return 'visual';
}

function _splitTagsVisualAndScript(list) {
  const visual = [];
  const script = [];
  (list || []).forEach(t => {
    const s = String(t || '').trim();
    if (!s) return;
    if (_getTagDimension(s) === 'script') {
      if (!script.includes(s)) script.push(s);
    } else {
      if (!visual.includes(s)) visual.push(s);
    }
  });
  return { visual, script };
}

function _buildSceneTagRowInnerHtml(sceneIndex, list) {
  const { visual, script } = _splitTagsVisualAndScript(list);
  const renderChips = (arr, kind) => arr.map(tag => `
    <button class="scene-tag-btn selected ${_getTagStageClass(tag)} is-dim-${kind}"
            data-tag-val="${escapeHtml(tag)}"
            title="点击可移除此${kind === 'visual' ? '画面' : '文案'}标签"
            onclick="handleSelectSceneTag(${sceneIndex}, '${escapeJsString(tag)}')">${escapeHtml(tag)} <span style="opacity:0.6;font-size:10px;margin-left:2px;">×</span></button>
  `).join('');

  const groups = [];
  if (visual.length > 0) {
    groups.push(`<span class="scene-tag-dim-group"><span class="scene-tag-dim-label is-visual">画面：</span>${renderChips(visual, 'visual')}</span>`);
  }
  if (script.length > 0) {
    groups.push(`<span class="scene-tag-dim-group"><span class="scene-tag-dim-label is-script">文案：</span>${renderChips(script, 'script')}</span>`);
  }

  return `
    ${groups.length > 0 ? groups.join('') : '<span class="scene-tag-empty-hint">暂无标签</span>'}
    <button class="scene-tag-btn scene-tag-add-btn" onclick="openSceneTagPicker(event, ${sceneIndex})" title="为当前镜头选择或新增标签">+</button>
  `;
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
  scenes.forEach(s => {
    const raw = (s.tags !== undefined && s.tags !== null) ? s.tags : (sceneSelectedTags[s.index] || '');
    const list = raw.split(',').map(x => x.trim()).filter(Boolean);
    if (list.length === 0) {
      untaggedCount += 1;
    } else {
      list.forEach(t => counts.set(t, (counts.get(t) || 0) + 1));
    }
  });

  if (counts.size === 0) {
    wbTagFilterBar.style.display = 'none';
    wbActiveTagFilter = '全部';
    return;
  }

  if (
    wbActiveTagFilter !== '全部'
    && wbActiveTagFilter !== '__untagged__'
    && !counts.has(wbActiveTagFilter)
  ) {
    wbActiveTagFilter = '全部';
  }

  const visualEntries = [];
  const scriptEntries = [];
  Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1])
    .forEach(entry => {
      if (_getTagDimension(entry[0]) === 'script') scriptEntries.push(entry);
      else visualEntries.push(entry);
    });

  const mkPill = ([tag, cnt], kind) =>
    `<button type="button" class="wb-filter-pill is-dim-${kind} ${wbActiveTagFilter === tag ? 'active' : ''}" data-wb-tag="${escapeHtml(tag)}">${escapeHtml(tag)} (${cnt})</button>`;

  const parts = [
    `<button type="button" class="wb-filter-pill ${wbActiveTagFilter === '全部' ? 'active' : ''}" data-wb-tag="全部">全部 (${scenes.length})</button>`,
  ];
  if (visualEntries.length > 0) {
    parts.push(`<span class="wb-filter-group-label">画面：</span>`);
    parts.push(...visualEntries.map(e => mkPill(e, 'visual')));
  }
  if (scriptEntries.length > 0) {
    if (visualEntries.length > 0) parts.push(`<span class="wb-filter-sep"></span>`);
    parts.push(`<span class="wb-filter-group-label">文案：</span>`);
    parts.push(...scriptEntries.map(e => mkPill(e, 'script')));
  }
  if (counts.size > 0 && untaggedCount > 0) {
    parts.push(`<button type="button" class="wb-filter-pill ${wbActiveTagFilter === '__untagged__' ? 'active' : ''}" data-wb-tag="__untagged__">无标签 (${untaggedCount})</button>`);
  }

  wbTagFilterBar.innerHTML = `<span class="wb-filter-label">筛选：</span>${parts.join('')}`;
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
let wbTimelineFilter = null; // null | { type: 'speed', speed: 'fast'|'brisk'|'normal'|'long', label }
let _wbTimelineCollapsed = (() => {
  try {
    return localStorage.getItem(WB_TIMELINE_COLLAPSED_KEY) === '1';
  } catch (e) {
    return false;
  }
})();

const WB_SHOT_SPEED_META = {
  fast:   { name: '快切',   shortName: '快切', range: '<1.5s',  color: '#4f8df9' },
  brisk:  { name: '偏快',   shortName: '偏快', range: '1.5~3s', color: '#10b981' },
  normal: { name: '常规',   shortName: '常规', range: '3~5s',   color: '#f59e0b' },
  long:   { name: '长镜头', shortName: '长镜', range: '>5s',    color: '#fb7185' },
};

function _getShotSpeedTier(dur) {
  const d = Number(dur) || 0;
  if (d < 1.5) return 'fast';
  if (d < 3.0) return 'brisk';
  if (d <= 5.0) return 'normal';
  return 'long';
}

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
  const cutsBar = document.getElementById('wbTlCutsBar');
  const hoverReadout = document.getElementById('wbTlHoverReadout');
  const resetBtn = document.getElementById('wbTlResetBtn');

  if (!scenes || scenes.length === 0) {
    if (cutsBar) cutsBar.innerHTML = '';
    return;
  }

  const durs = scenes.map(s => Math.max(0.1, Number(s.duration) || 0.5));
  const totalDur = Math.max(0.5, Number(scenes[scenes.length - 1].end) || durs.reduce((a, b) => a + b, 0));
  _wbPlayerMetaDuration = totalDur;
  const speedCounts = { fast: 0, brisk: 0, normal: 0, long: 0 };
  const tiers = durs.map(d => {
    const t = _getShotSpeedTier(d);
    speedCounts[t] += 1;
    return t;
  });

  const sumCutDur = Math.max(0.5, durs.reduce((a, b) => a + b, 0));
  if (cutsBar) {
    if (typeof _resetWorkbenchDockMagnification === 'function') {
      _resetWorkbenchDockMagnification(true);
    }
    cutsBar.innerHTML = scenes.map((s, i) => {
      const d = durs[i];
      const baseW = Math.max(0.75, (d / sumCutDur) * 100);
      const speed = tiers[i];
      const meta = WB_SHOT_SPEED_META[speed];
      const sNum = String(s.index).padStart(2, '0');
      const sStart = Number(s.start || 0);
      const sEnd = Math.max(sStart, Number(s.end || (sStart + d)));
      return `<button type="button" class="wb-tl-cut-cell" data-scene-idx="${s.index}" data-start="${sStart.toFixed(3)}" data-end="${sEnd.toFixed(3)}" data-dur="${d.toFixed(1)}" data-base-w="${baseW.toFixed(4)}" data-speed="${speed}" data-speed-label="${meta.name}" style="flex:${baseW.toFixed(4)} 1 0%;background:${meta.color};" title="#${sNum} · ${d.toFixed(1)}s (${meta.name}) · 点击锁定第一帧"></button>`;
    }).join('');

    if (typeof _initWorkbenchDockMagnification === 'function') {
      _initWorkbenchDockMagnification(cutsBar, hoverReadout);
    }
  }

  const speedLabels = {};
  Object.keys(WB_SHOT_SPEED_META).forEach(k => {
    const m = WB_SHOT_SPEED_META[k];
    speedLabels[k] = `${m.name} ${m.range} (${speedCounts[k]}镜)`;
  });
  panel.querySelectorAll('.wb-tl-speed-btn').forEach(btn => {
    const sp = btn.dataset.speed;
    const m = WB_SHOT_SPEED_META[sp];
    const lblEl = btn.querySelector('.wb-tl-speed-label');
    if (m && lblEl) {
      lblEl.textContent = `${m.shortName || m.name} ${speedCounts[sp]}`;
    }
    btn.onclick = () => {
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
  _updateWorkbenchTimelineVisual(0, false);
}

// =========================================================================
// macOS Dock Fisheye Magnification Wave for Rhythm Track (#wbTlCutsBar)
// Uses cached rest centers (zero feedback jitter) + 60fps spring-lerp RAF
// =========================================================================
let _wbDockRafId = 0;
let _wbDockActive = false;
let _wbDockPointerX = -9999;
let _wbDockSmoothX = -9999;
let _wbDockWaveAmt = 0; // 0..1 continuous master enter/exit envelope
let _wbDockBarRef = null;
let _wbDockCells = [];
let _wbDockRestLefts = [];
let _wbDockRestRights = [];
let _wbDockRestCenters = [];
let _wbDockRestWidths = [];
let _wbDockLensLefts = [];
let _wbDockLensRights = [];
let _wbDockLensCenters = [];
let _wbDockBoostCoeffs = [];
let _wbDockLensTotal = 0;
let _wbDockBaseWeights = [];
let _wbDockBarWidth = 0;
let _wbDockFocusIdx = -1;
let _wbDockBoundBar = null;
let _wbDockResizeObserver = null;
let _wbDockLastTipText = '';

function _fastErf(x) {
  const sign = x < 0 ? -1 : 1;
  const ax = x < 0 ? -x : x;
  const t = 1 / (1 + 0.3275911 * ax);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-ax * ax);
  return sign * y;
}

function _cacheWorkbenchDockGeometry(cutsBar) {
  if (!cutsBar) return;
  const barRect = cutsBar.getBoundingClientRect();
  if (barRect.width <= 0) return;
  const prevBarW = _wbDockBarWidth;
  _wbDockBarWidth = barRect.width;
  _wbDockCells = Array.from(cutsBar.querySelectorAll('.wb-tl-cut-cell'));
  _wbDockBaseWeights = _wbDockCells.map(c => parseFloat(c.dataset.baseW) || 1);

  const n = _wbDockCells.length;
  const totalW = _wbDockBaseWeights.reduce((a, b) => a + b, 0) || 1;
  const gap = 1.5;
  const availW = Math.max(1, barRect.width - gap * Math.max(0, n - 1));

  // Normalize rest widths so sum(_wbDockRestWidths) === availW exactly
  const rawRestW = [];
  let rawSum = 0;
  for (let i = 0; i < n; i++) {
    const rw = Math.max(1, (_wbDockBaseWeights[i] / totalW) * availW);
    rawRestW.push(rw);
    rawSum += rw;
  }
  const restScale = rawSum > 1e-6 ? (availW / rawSum) : 1;

  _wbDockRestLefts = [];
  _wbDockRestRights = [];
  _wbDockRestCenters = [];
  _wbDockRestWidths = [];
  _wbDockLensLefts = [];
  _wbDockLensRights = [];
  _wbDockLensCenters = [];
  _wbDockBoostCoeffs = [];

  const boostAmp = 2.9;
  let accX = 0;
  let accS = 0;
  for (let i = 0; i < n; i++) {
    const w = rawRestW[i] * restScale;
    _wbDockRestLefts.push(accX);
    _wbDockRestRights.push(accX + w);
    _wbDockRestCenters.push(accX + w * 0.5);
    _wbDockRestWidths.push(w);
    accX += w + gap;

    // Warped lens coordinate s: every ultra-short sliver gets >= 7.5px of lens span
    // so even 0.4s cuts expand cleanly to ~16-20px, while wide shots keep their full span.
    const slotW = Math.max(7.5, w);
    _wbDockLensLefts.push(accS);
    _wbDockLensRights.push(accS + slotW);
    _wbDockLensCenters.push(accS + slotW * 0.5);
    _wbDockBoostCoeffs.push(w <= 18 ? boostAmp : boostAmp * Math.max(0.35, 18 / w));
    accS += slotW + (i < n - 1 ? gap : 0);
  }
  _wbDockLensTotal = accS;

  if (_wbDockWaveAmt <= 0.001) {
    for (let i = 0; i < n; i++) {
      const bw = _wbDockBaseWeights[i] || 1;
      _wbDockCells[i].style.flex = `${bw.toFixed(4)} 1 0%`;
    }
  }
}

function _findWorkbenchDockCellAtX(localX) {
  const n = _wbDockCells.length;
  if (!n) return -1;
  let bestIdx = 0;
  let bestDist = Infinity;
  for (let i = 0; i < n; i++) {
    const l = _wbDockRestLefts[i];
    const r = _wbDockRestRights[i];
    if (localX >= l && localX <= r) return i;
    const d = localX < l ? (l - localX) : (localX - r);
    if (d < bestDist) {
      bestDist = d;
      bestIdx = i;
    }
  }
  return bestIdx;
}

function _hideWorkbenchDockTooltip() {
  const tip = document.getElementById('wbDockTooltip');
  if (tip) tip.classList.remove('is-visible');
}

function _resetWorkbenchDockMagnification(instant = false) {
  _wbDockActive = false;
  _wbDockPointerX = -9999;
  _wbDockLastTipText = '';
  _hideWorkbenchDockTooltip();
  if (_wbDockFocusIdx >= 0 && _wbDockCells[_wbDockFocusIdx]) {
    _wbDockCells[_wbDockFocusIdx].classList.remove('is-dock-focus');
  }
  _wbDockFocusIdx = -1;
  if (instant) {
    if (_wbDockRafId) {
      cancelAnimationFrame(_wbDockRafId);
      _wbDockRafId = 0;
    }
    _wbDockWaveAmt = 0;
    _wbDockSmoothX = -9999;
    if (_wbDockBarRef) _wbDockBarRef.classList.remove('is-dock-active');
    for (let i = 0; i < _wbDockCells.length; i++) {
      const cell = _wbDockCells[i];
      const bw = _wbDockBaseWeights[i] || parseFloat(cell.dataset.baseW) || 1;
      cell.style.transform = '';
      cell.style.zIndex = '';
      cell.style.opacity = '';
      cell.style.flex = `${bw.toFixed(4)} 1 0%`;
      cell.classList.remove('is-dock-focus');
    }
  }
}

function _tickWorkbenchDockWave() {
  _wbDockRafId = 0;
  const cutsBar = _wbDockBarRef;
  const n = _wbDockCells.length;
  if (!cutsBar || !n) return;

  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const active = _wbDockActive && !_wbTimelineScrubbing && !reduceMotion;

  // 1. Master smooth enter/exit envelope (0 -> 1 on enter, 1 -> 0 on leave)
  const targetAmt = active ? 1 : 0;
  const envLerp = active ? 0.28 : 0.22;
  _wbDockWaveAmt += (targetAmt - _wbDockWaveAmt) * envLerp;
  if (!active && _wbDockWaveAmt < 0.004) _wbDockWaveAmt = 0;
  if (active && _wbDockWaveAmt > 0.996) _wbDockWaveAmt = 1;

  // 2. Smooth continuous pointer X (snappy tracking + eliminates mouse micro-jitter)
  if (active) {
    if (_wbDockSmoothX < -1000) {
      _wbDockSmoothX = _wbDockPointerX;
    } else {
      _wbDockSmoothX += (_wbDockPointerX - _wbDockSmoothX) * 0.48;
      if (Math.abs(_wbDockPointerX - _wbDockSmoothX) < 0.12) _wbDockSmoothX = _wbDockPointerX;
    }
  }

  const amt = _wbDockWaveAmt;
  if (amt <= 0.001) {
    for (let i = 0; i < n; i++) {
      const cell = _wbDockCells[i];
      const bw = _wbDockBaseWeights[i] || parseFloat(cell.dataset.baseW) || 1;
      cell.style.flex = `${bw.toFixed(4)} 1 0%`;
      cell.style.transform = '';
      cell.style.zIndex = '';
      if (!cell.classList.contains('is-dimmed') && !cell.classList.contains('is-current')) {
        cell.style.opacity = '';
      }
    }
    _wbDockSmoothX = -9999;
    _hideWorkbenchDockTooltip();
    cutsBar.classList.remove('is-dock-active');
    return;
  }

  const gap = 1.5;
  const availW = Math.max(10, _wbDockBarWidth - gap * Math.max(0, n - 1));
  const px = Math.max(0, Math.min(_wbDockBarWidth, _wbDockSmoothX));
  const totalS = _wbDockLensTotal > 1e-4 ? _wbDockLensTotal : _wbDockBarWidth;

  // Analytic Gaussian fisheye integral with a SINGLE uniform scale factor alpha:
  // - Guarantees the bar under the cursor NEVER shrinks (even at edges or beside long shots)
  // - Strictly monotone F(u) from 0..W -> 14-step bisection pins wave peak directly under px (<0.04px error)
  const sigmaS = 11.2;
  const invSqrt2Sig = 1 / (Math.SQRT2 * sigmaS);
  const erfScale = sigmaS * 1.2533141373155001; // sigmaS * sqrt(pi/2)
  const sigmaH = 9.5;
  const inv2SigH2 = 1 / (2 * sigmaH * sigmaH);

  let uStar = (px / Math.max(1, _wbDockBarWidth)) * totalS;
  if (n > 1 && amt > 0.005) {
    let lo = 0;
    let hi = totalS;
    for (let it = 0; it < 14; it++) {
      const mid = 0.5 * (lo + hi);
      let sumRaw = 0;
      let leftRaw = 0;
      let gapsBefore = 0;
      let extraGap = 0;
      for (let i = 0; i < n; i++) {
        const l = _wbDockLensLefts[i];
        const r = _wbDockLensRights[i];
        const rw = _wbDockRestWidths[i];
        const ai = _wbDockBoostCoeffs[i];
        const g = rw + ai * erfScale * (_fastErf((r - mid) * invSqrt2Sig) - _fastErf((l - mid) * invSqrt2Sig)) * amt;
        sumRaw += g;
        if (mid >= r) {
          leftRaw += g;
          if (i < n - 1) {
            const nextL = _wbDockLensLefts[i + 1];
            if (mid >= nextL) {
              gapsBefore += gap;
            } else {
              extraGap = mid - r;
            }
          }
        } else if (mid > l) {
          const tLin = r > l ? (mid - l) / (r - l) : 0.5;
          leftRaw += rw * tLin + ai * erfScale * (-_fastErf((l - mid) * invSqrt2Sig)) * amt;
        }
      }
      const alpha = sumRaw > 1e-6 ? (availW / sumRaw) : 1;
      const fx = leftRaw * alpha + gapsBefore + extraGap;
      if (fx < px) lo = mid;
      else hi = mid;
    }
    uStar = 0.5 * (lo + hi);
  }

  // Final single uniform-alpha pass at solved wave center uStar
  const rawG = new Array(n);
  const hBells = new Array(n);
  let sumRawFinal = 0;
  for (let i = 0; i < n; i++) {
    const l = _wbDockLensLefts[i];
    const r = _wbDockLensRights[i];
    const c = _wbDockLensCenters[i];
    const rw = _wbDockRestWidths[i];
    const ai = _wbDockBoostCoeffs[i];
    const g = rw + ai * erfScale * (_fastErf((r - uStar) * invSqrt2Sig) - _fastErf((l - uStar) * invSqrt2Sig)) * amt;
    rawG[i] = g;
    sumRawFinal += g;

    // Height bell in lens space: narrow bars peak crisply at center; wide bars lift evenly anywhere hovered
    const dEdgeS = uStar < l ? (l - uStar) : (uStar > r ? (uStar - r) : 0);
    const dH = rw <= 18 ? (dEdgeS * 0.35 + Math.abs(uStar - c) * 0.65) : dEdgeS;
    hBells[i] = Math.exp(-(dH * dH) * inv2SigH2);
  }
  const alphaFinal = sumRawFinal > 1e-6 ? (availW / sumRawFinal) : 1;

  // Determine exact live focused bar directly from the rendered bar intervals under pointer X
  const ptrX = Math.max(0, Math.min(_wbDockBarWidth, _wbDockPointerX));
  let bestIdx = -1;
  let bestDist = Infinity;
  let liveAccX = 0;
  const liveWidths = new Array(n);
  const liveCenters = new Array(n);

  for (let i = 0; i < n; i++) {
    const curW = rawG[i] * alphaFinal;
    liveWidths[i] = curW;
    liveCenters[i] = liveAccX + curW * 0.5;
    if (active) {
      const segL = liveAccX;
      const segR = liveAccX + curW;
      if (ptrX >= segL && ptrX <= segR) {
        bestIdx = i;
        bestDist = 0;
      } else if (bestDist > 0) {
        const d = ptrX < segL ? (segL - ptrX) : (ptrX - segR);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = i;
        }
      }
    }
    liveAccX += curW + gap;
  }

  const focusLiveCenterX = (bestIdx >= 0 && liveCenters[bestIdx] != null) ? liveCenters[bestIdx] : px;

  for (let i = 0; i < n; i++) {
    const curW = liveWidths[i];
    const b = hBells[i] * amt;
    const cell = _wbDockCells[i];

    // Direct fixed flex-basis (skips CSS flex-grow solver pass -> fast in WKWebView)
    cell.style.flex = `0 0 ${curW.toFixed(2)}px`;
    if (b > 0.005) {
      const b2 = b * b;
      const scaleY = 1 + 0.52 * b;
      const liftY = -1.8 * b2;
      cell.style.transform = `translate3d(0,${liftY.toFixed(2)}px,0) scaleY(${scaleY.toFixed(3)})`;
      cell.style.zIndex = i === bestIdx ? '12' : String(2 + Math.round(b * 4));
      if (!cell.classList.contains('is-dimmed')) {
        cell.style.opacity = (0.82 + 0.18 * b).toFixed(2);
      }
    } else {
      cell.style.transform = '';
      cell.style.zIndex = '';
      if (!cell.classList.contains('is-dimmed') && !cell.classList.contains('is-current')) {
        cell.style.opacity = '';
      }
    }
  }

  if (bestIdx !== _wbDockFocusIdx) {
    if (_wbDockFocusIdx >= 0 && _wbDockCells[_wbDockFocusIdx]) {
      _wbDockCells[_wbDockFocusIdx].classList.remove('is-dock-focus');
    }
    _wbDockFocusIdx = bestIdx;
    if (bestIdx >= 0 && _wbDockCells[bestIdx]) {
      _wbDockCells[bestIdx].classList.add('is-dock-focus');
    }
  }

  if (active && bestIdx >= 0 && _wbDockCells[bestIdx]) {
    const focusCell = _wbDockCells[bestIdx];
    const sNum = String(focusCell.dataset.sceneIdx || '').padStart(2, '0');
    const tipText = `#${sNum} · ${focusCell.dataset.dur}s ${focusCell.dataset.speedLabel}`;
    if (tipText !== _wbDockLastTipText) {
      _wbDockLastTipText = tipText;
      const hoverReadout = document.getElementById('wbTlHoverReadout');
      if (hoverReadout) hoverReadout.textContent = `#${sNum} · ${focusCell.dataset.dur}s (${focusCell.dataset.speedLabel})`;
      const tip = document.getElementById('wbDockTooltip');
      if (tip) tip.textContent = tipText;
    }
    const tip = document.getElementById('wbDockTooltip');
    if (tip) {
      const clampedX = Math.max(44, Math.min(_wbDockBarWidth - 44, focusLiveCenterX));
      // Pure GPU translate3d positioning (zero layout reflow, zero backdrop-filter blur penalty!)
      tip.style.transform = `translate3d(${clampedX.toFixed(1)}px, 0, 0) translateX(-50%)`;
      tip.classList.add('is-visible');
    }
  } else if (!active) {
    _hideWorkbenchDockTooltip();
  }

  const stillMoving = active
    ? (Math.abs(targetAmt - _wbDockWaveAmt) > 0.002 || Math.abs(_wbDockPointerX - _wbDockSmoothX) > 0.15)
    : (_wbDockWaveAmt > 0);
  if (stillMoving) {
    _wbDockRafId = requestAnimationFrame(_tickWorkbenchDockWave);
  }
}

function _initWorkbenchDockMagnification(cutsBar, hoverReadout) {
  _wbDockBarRef = cutsBar;
  _cacheWorkbenchDockGeometry(cutsBar);
  if (_wbDockBoundBar === cutsBar) return;
  _wbDockBoundBar = cutsBar;

  if (typeof ResizeObserver !== 'undefined') {
    if (_wbDockResizeObserver) {
      try { _wbDockResizeObserver.disconnect(); } catch (e) {}
    }
    _wbDockResizeObserver = new ResizeObserver(() => {
      if (_wbDockBarRef === cutsBar) {
        _cacheWorkbenchDockGeometry(cutsBar);
      }
    });
    _wbDockResizeObserver.observe(cutsBar);
  }

  const startWave = (clientX) => {
    const rect = cutsBar.getBoundingClientRect();
    if (rect.width <= 0) return;
    if (Math.abs(rect.width - _wbDockBarWidth) > 2 || _wbDockCells.length === 0) {
      _cacheWorkbenchDockGeometry(cutsBar);
    }
    _wbDockPointerX = Math.max(0, Math.min(rect.width, clientX - rect.left));
    _wbDockActive = true;
    cutsBar.classList.add('is-dock-active');
    if (!_wbDockRafId) {
      _wbDockRafId = requestAnimationFrame(_tickWorkbenchDockWave);
    }
  };

  cutsBar.addEventListener('pointerenter', (e) => {
    if (e.pointerType === 'touch') return;
    _cacheWorkbenchDockGeometry(cutsBar);
    startWave(e.clientX);
  });

  cutsBar.addEventListener('pointermove', (e) => {
    if (e.pointerType === 'touch') return;
    startWave(e.clientX);
  });

  cutsBar.addEventListener('pointerleave', () => {
    // Parent #wbUnifiedTimeline.setPointerCapture fires a synthetic pointerleave on click;
    // keep the Dock wave rock-solid open while clicking a magnified cut cell.
    if (_wbTimelineDragging && !_wbTimelineScrubbing) return;
    _wbDockActive = false;
    _hideWorkbenchDockTooltip();
    if (_wbDockFocusIdx >= 0 && _wbDockCells[_wbDockFocusIdx]) {
      _wbDockCells[_wbDockFocusIdx].classList.remove('is-dock-focus');
    }
    _wbDockFocusIdx = -1;
    if (!_wbDockRafId) {
      _wbDockRafId = requestAnimationFrame(_tickWorkbenchDockWave);
    }
  });
}

// =========================================================================
// Left Full-Video Studio Player + Unified Scrubber/Rhythm + Metrics Box
// =========================================================================
let _wbPlayerRafId = 0;
let _wbPlayerMetaDuration = 0;
let _wbPlayerActiveSceneIdx = -1;
let _wbPlayerPlaybackRateIdx = 0;
const _WB_PLAYBACK_RATES = [1, 1.25, 1.5, 2, 0.75];
let _wbTimelineDragging = false;
let _wbTimelineScrubbing = false;
let _wbTimelineBound = false;
let _wbPlayerBound = false;
let _wbMetricsRefreshing = false;
let _wbLayoutObserver = null;
let _wbLayoutRafId = 0;
let _wbLastGeometryKey = '';

function _getWbFullPlayerEl() {
  return document.getElementById('wbFullVideoPlayer');
}

function _getWbActiveVideoAspectRatio() {
  const v = _getWbFullPlayerEl();
  if (v && v.style.display !== 'none' && v.videoWidth > 0 && v.videoHeight > 0) {
    return v.videoWidth / v.videoHeight;
  }
  const fallbackImg = document.getElementById('wbPlayerFallbackImg');
  if (fallbackImg && fallbackImg.style.display !== 'none' && fallbackImg.naturalWidth > 0 && fallbackImg.naturalHeight > 0) {
    return fallbackImg.naturalWidth / fallbackImg.naturalHeight;
  }
  return 0;
}

function _syncWorkbenchPlayerGeometry(force = false) {
  const viewWb = document.getElementById('viewWorkbench');
  if (!viewWb || viewWb.style.display === 'none') return;
  const grid = viewWb.querySelector('.wb-studio-grid');
  const leftStage = viewWb.querySelector('.wb-left-stage');
  const stage = document.getElementById('wbPlayerStage');
  const frame = document.getElementById('wbPlayerFrame');
  const timelineBox = document.getElementById('wbTimelinePanel');
  const metricsBox = document.getElementById('wbMetricsBox');
  if (!grid || !leftStage || !stage || !frame) return;

  const v = _getWbFullPlayerEl();
  const isFallback = !v || v.style.display === 'none';
  frame.classList.toggle('is-fallback', isFallback);

  const ar = _getWbActiveVideoAspectRatio();
  if (!ar || !Number.isFinite(ar) || ar <= 0.1 || ar >= 8) {
    frame.classList.remove('has-exact-fit');
    stage.classList.remove('is-natural-height');
    frame.style.width = '';
    frame.style.height = '';
    return;
  }

  const isLandscape = ar > 1.05;
  grid.classList.toggle('is-landscape-video', isLandscape);

  const gridW = grid.clientWidth;
  const stageTotalH = leftStage.clientHeight;
  if (gridW < 200 || stageTotalH < 200) return;

  // Stacked mobile/ultra-narrow layout (<= 860px)
  if (window.innerWidth <= 860) {
    grid.style.removeProperty('--wb-left-col-w');
    const maxW = Math.max(160, gridW);
    const maxH = Math.max(180, Math.round(window.innerHeight * 0.36));
    let fw = Math.round(maxH * ar);
    let fh = maxH;
    if (fw > maxW) {
      fw = maxW;
      fh = Math.round(maxW / ar);
    }
    const key = `m:${fw}x${fh}`;
    if (!force && key === _wbLastGeometryKey) return;
    _wbLastGeometryKey = key;
    stage.classList.add('is-natural-height');
    frame.style.width = `${fw}px`;
    frame.style.height = `${fh}px`;
    frame.classList.toggle('has-exact-fit', !isFallback);
    return;
  }

  // Exact available height for the video stage above Box 1 + Box 2
  const styleGap = parseFloat(window.getComputedStyle(leftStage).rowGap || window.getComputedStyle(leftStage).gap) || 7;
  const box1H = timelineBox ? timelineBox.offsetHeight : 108;
  const box2H = metricsBox ? metricsBox.offsetHeight : 84;
  const availH = Math.max(180, Math.floor(stageTotalH - box1H - box2H - styleGap * 2));

  // Keep bottom two boxes crisp (minColW=264) while ensuring right storyboard keeps generous width
  const minColW = isLandscape ? Math.min(380, Math.round(gridW * 0.42)) : 264;
  const maxColW = isLandscape
    ? Math.min(Math.round(gridW * 0.46), 540)
    : Math.min(Math.round(gridW * 0.44), 480);

  const idealW = Math.round(availH * ar);
  const colW = Math.max(minColW, Math.min(maxColW, idealW));

  // Pixel-exact aspect-fitted video frame inside (colW, availH) -> ZERO black bars on all 4 sides
  let frameW = colW;
  let frameH = Math.round(frameW / ar);
  if (frameH > availH) {
    frameH = availH;
    frameW = Math.round(frameH * ar);
  }
  frameW = Math.max(140, Math.min(colW, frameW));
  frameH = Math.max(120, Math.min(availH, frameH));

  // If video is naturally shorter than availH (e.g., 16:9 landscape), hug tightly so Box 1 sits right below
  const useNaturalHeight = frameH < (availH - 6);
  const key = `${colW}:${frameW}x${frameH}:${useNaturalHeight ? 1 : 0}:${isFallback ? 1 : 0}`;
  if (!force && key === _wbLastGeometryKey) return;
  _wbLastGeometryKey = key;

  grid.style.setProperty('--wb-left-col-w', `${colW}px`);
  stage.classList.toggle('is-natural-height', useNaturalHeight);
  frame.style.width = `${frameW}px`;
  frame.style.height = `${frameH}px`;
  frame.classList.toggle('has-exact-fit', !isFallback);
}

function _scheduleWorkbenchGeometrySync(force = false) {
  if (_wbLayoutRafId) cancelAnimationFrame(_wbLayoutRafId);
  _wbLayoutRafId = requestAnimationFrame(() => {
    _wbLayoutRafId = 0;
    _syncWorkbenchPlayerGeometry(force);
  });
}

function _ensureWorkbenchLayoutObserver() {
  if (_wbLayoutObserver || typeof ResizeObserver === 'undefined') return;
  const viewWb = document.getElementById('viewWorkbench');
  if (!viewWb) return;
  const grid = viewWb.querySelector('.wb-studio-grid');
  const timelineBox = document.getElementById('wbTimelinePanel');
  const metricsBox = document.getElementById('wbMetricsBox');
  if (!grid) return;

  _wbLayoutObserver = new ResizeObserver(() => {
    _scheduleWorkbenchGeometrySync(false);
  });
  _wbLayoutObserver.observe(grid);
  if (timelineBox) _wbLayoutObserver.observe(timelineBox);
  if (metricsBox) _wbLayoutObserver.observe(metricsBox);
}

function _getWbEffectiveDuration() {
  const v = _getWbFullPlayerEl();
  if (v && Number.isFinite(v.duration) && v.duration > 0.1) {
    return v.duration;
  }
  return Math.max(0.5, _wbPlayerMetaDuration || 0);
}

function _findWorkbenchSceneAtTime(sec) {
  const scenes = (currentWorkbenchData && Array.isArray(currentWorkbenchData.scenes)) ? currentWorkbenchData.scenes : [];
  if (!scenes.length) return null;
  const t = Math.max(0, Number(sec) || 0);
  for (let i = 0; i < scenes.length; i++) {
    const s = scenes[i];
    const st = Number(s.start || 0);
    const en = Number(s.end || (st + (Number(s.duration) || 0)));
    if (t >= st - 0.05 && t < en) return s;
  }
  return t <= Number(scenes[0].start || 0) ? scenes[0] : scenes[scenes.length - 1];
}

function _syncWbPlayerControlsUI() {
  const v = _getWbFullPlayerEl();
  const isPlaying = Boolean(v && !v.paused && !v.ended);
  const playBtn = document.getElementById('wbPlayPauseBtn');
  const centerBtn = document.getElementById('wbPlayerCenterPlay');
  if (playBtn) {
    const icPlay = playBtn.querySelector('.wb-icon-play');
    const icPause = playBtn.querySelector('.wb-icon-pause');
    if (icPlay) icPlay.style.display = isPlaying ? 'none' : '';
    if (icPause) icPause.style.display = isPlaying ? '' : 'none';
  }
  if (centerBtn) {
    const hasVideo = Boolean(_wbVideoUrl);
    centerBtn.classList.toggle('is-hidden', isPlaying || !hasVideo);
  }
  const muteBtn = document.getElementById('wbPlayerMuteBtn');
  if (muteBtn) {
    const mOn = muteBtn.querySelector('.wb-mute-on');
    const mOff = muteBtn.querySelector('.wb-mute-off');
    const isMuted = v ? v.muted : _wbHoverUserMuted;
    if (mOn) mOn.style.display = isMuted ? 'none' : '';
    if (mOff) mOff.style.display = isMuted ? '' : 'none';
  }
}

function _updateWorkbenchTimelineVisual(curSec, autoScrollCard = false) {
  const dur = _getWbEffectiveDuration();
  const clamped = Math.max(0, Math.min(dur, Number(curSec) || 0));
  const ratio = dur > 0 ? (clamped / dur) : 0;
  const pct = Math.max(0, Math.min(100, ratio * 100));

  const fillEl = document.getElementById('wbScrubFill');
  const knobEl = document.getElementById('wbScrubKnob');
  const headEl = document.getElementById('wbUnifiedPlayhead');
  const tlEl = document.getElementById('wbUnifiedTimeline');
  const timeEl = document.getElementById('wbTimeReadout');
  const pillEl = document.getElementById('wbPlayerScenePill');

  if (fillEl) fillEl.style.width = `${pct.toFixed(3)}%`;
  if (knobEl) knobEl.style.left = `${pct.toFixed(3)}%`;
  if (headEl && tlEl) {
    const w = tlEl.clientWidth || 0;
    headEl.style.transform = `translate3d(${(w * ratio).toFixed(2)}px, 0, 0)`;
  }
  if (timeEl) {
    timeEl.textContent = `${_wbFmtClock(clamped)} / ${_wbFmtClock(dur)}`;
  }

  const activeScene = _findWorkbenchSceneAtTime(clamped);
  const nextIdx = activeScene ? Number(activeScene.index) : -1;
  if (pillEl) {
    if (activeScene && _wbVideoUrl) {
      const sNum = String(activeScene.index).padStart(2, '0');
      pillEl.textContent = `#${sNum} · ${_wbFmtClock(clamped)} / ${_wbFmtClock(dur)}`;
      pillEl.style.display = 'inline-flex';
    } else {
      pillEl.style.display = 'none';
    }
  }

  if (nextIdx !== _wbPlayerActiveSceneIdx) {
    _wbPlayerActiveSceneIdx = nextIdx;
    const cutsBar = document.getElementById('wbTlCutsBar');
    if (cutsBar) {
      cutsBar.querySelectorAll('.wb-tl-cut-cell').forEach(cell => {
        cell.classList.toggle('is-current', Number(cell.dataset.sceneIdx) === nextIdx);
      });
    }
    if (wbContentList) {
      wbContentList.querySelectorAll('.scene-card.is-playing-now').forEach(c => c.classList.remove('is-playing-now'));
      if (nextIdx > 0) {
        const card = wbContentList.querySelector(`.scene-card[data-scene-index="${nextIdx}"]`);
        if (card) {
          card.classList.add('is-playing-now');
          const activeTag = (document.activeElement && document.activeElement.tagName) || '';
          const isEditing = activeTag === 'TEXTAREA' || activeTag === 'INPUT';
          if (autoScrollCard && !isEditing && card.style.display !== 'none') {
            card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          }
        }
      }
    }
  }
}

function _stopWorkbenchPlayerRaf() {
  if (_wbPlayerRafId) {
    cancelAnimationFrame(_wbPlayerRafId);
    _wbPlayerRafId = 0;
  }
}

function _startWorkbenchPlayerRaf() {
  _stopWorkbenchPlayerRaf();
  const tick = () => {
    const v = _getWbFullPlayerEl();
    if (!v || v.paused || v.ended || _currentViewName !== 'workbench') {
      _wbPlayerRafId = 0;
      return;
    }
    if (!_wbTimelineDragging) {
      _updateWorkbenchTimelineVisual(v.currentTime || 0, true);
    }
    _wbPlayerRafId = requestAnimationFrame(tick);
  };
  _wbPlayerRafId = requestAnimationFrame(tick);
}

function stopWorkbenchFullPlayer() {
  _stopWorkbenchPlayerRaf();
  const v = _getWbFullPlayerEl();
  if (v) {
    try { v.pause(); } catch (e) {}
  }
  _syncWbPlayerControlsUI();
}

function wbSeekToTime(sec, autoPlay = false) {
  if (autoPlay && typeof stopWorkbenchHoverVideo === 'function') {
    stopWorkbenchHoverVideo();
  }
  const v = _getWbFullPlayerEl();
  const dur = _getWbEffectiveDuration();
  const target = Math.max(0, Math.min(dur, Number(sec) || 0));
  _updateWorkbenchTimelineVisual(target, false);
  if (v && _wbVideoUrl) {
    try {
      v.currentTime = target;
    } catch (e) {}
    if (autoPlay) {
      v.muted = _wbHoverUserMuted;
      v.play().catch(() => {
        v.muted = true;
        v.play().catch(() => {});
      });
    }
  }
}

function toggleWorkbenchVideoPlay() {
  const v = _getWbFullPlayerEl();
  if (!v || !_wbVideoUrl) {
    showToast('当前记录未找到原视频文件');
    return;
  }
  if (v.paused || v.ended) {
    if (typeof stopWorkbenchHoverVideo === 'function') stopWorkbenchHoverVideo();
    v.muted = _wbHoverUserMuted;
    v.play().catch(() => {
      v.muted = true;
      v.play().catch(() => {});
    });
  } else {
    v.pause();
  }
}

function _getSceneFirstFrameSec(startSec, endSec) {
  const st = Math.max(0, Number(startSec) || 0);
  const en = Math.max(st, Number(endSec) || st);
  // Nudge +0.02s inside scene boundary when st > 0 so macOS WKWebView & Windows WebView2
  // decode the exact first frame of this shot rather than the last frame of the previous shot.
  if (st > 0 && (en - st) > 0.08) return st + 0.02;
  return st;
}

function stepWorkbenchPlayerScene(delta) {
  const scenes = (currentWorkbenchData && Array.isArray(currentWorkbenchData.scenes)) ? currentWorkbenchData.scenes : [];
  if (!scenes.length) return;
  const v = _getWbFullPlayerEl();
  const curScene = _findWorkbenchSceneAtTime(v ? v.currentTime : 0);
  const curPos = curScene ? scenes.findIndex(s => Number(s.index) === Number(curScene.index)) : 0;
  const nextPos = Math.max(0, Math.min(scenes.length - 1, curPos + delta));
  const targetScene = scenes[nextPos];
  if (targetScene) {
    const firstFrame = _getSceneFirstFrameSec(targetScene.start, targetScene.end || (Number(targetScene.start || 0) + Number(targetScene.duration || 0)));
    wbSeekToTime(firstFrame, Boolean(v && !v.paused));
    _jumpToWorkbenchSceneCard(targetScene.index);
  }
}

function cycleWorkbenchPlaybackRate() {
  _wbPlayerPlaybackRateIdx = (_wbPlayerPlaybackRateIdx + 1) % _WB_PLAYBACK_RATES.length;
  const rate = _WB_PLAYBACK_RATES[_wbPlayerPlaybackRateIdx];
  const v = _getWbFullPlayerEl();
  if (v) v.playbackRate = rate;
  const btn = document.getElementById('wbSpeedBtn');
  if (btn) btn.textContent = `${rate}x`;
}

function _bindWorkbenchUnifiedTimeline() {
  if (_wbTimelineBound) return;
  const tl = document.getElementById('wbUnifiedTimeline');
  if (!tl) return;
  _wbTimelineBound = true;

  let pointerDownX = 0;
  let movedEnough = false;
  let wasPlayingBeforeDrag = false;
  let downCell = null;

  const clientXToTime = (clientX) => {
    const rect = tl.getBoundingClientRect();
    const ratio = rect.width > 0 ? Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)) : 0;
    return ratio * _getWbEffectiveDuration();
  };

  const getCellFirstFrame = (cell) => {
    return _getSceneFirstFrameSec(cell.dataset.start, cell.dataset.end);
  };

  tl.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    _wbTimelineDragging = true;
    pointerDownX = e.clientX;
    movedEnough = false;
    if (e.target.closest('#wbTlCutsBar') && _wbDockActive && _wbDockFocusIdx >= 0 && _wbDockCells[_wbDockFocusIdx]) {
      downCell = _wbDockCells[_wbDockFocusIdx];
    } else {
      downCell = e.target.closest('.wb-tl-cut-cell');
    }
    // Only collapse Dock magnification when dragging the top scrub bar, NOT when clicking a magnified cut cell
    _wbTimelineScrubbing = !downCell;
    if (_wbTimelineScrubbing && _wbDockBarRef && !_wbDockRafId) {
      _wbDockRafId = requestAnimationFrame(_tickWorkbenchDockWave);
    }
    const v = _getWbFullPlayerEl();
    wasPlayingBeforeDrag = Boolean(v && !v.paused);
    try { tl.setPointerCapture(e.pointerId); } catch (err) {}

    if (downCell) {
      const firstFrameSec = getCellFirstFrame(downCell);
      wbSeekToTime(firstFrameSec, false);
      const hoverReadout = document.getElementById('wbTlHoverReadout');
      if (hoverReadout) {
        const sNum = String(downCell.dataset.sceneIdx).padStart(2, '0');
        hoverReadout.textContent = `#${sNum} · ${_wbFmtClock(firstFrameSec)}`;
      }
    } else {
      wbSeekToTime(clientXToTime(e.clientX), false);
    }
  });

  tl.addEventListener('pointermove', (e) => {
    if (!_wbTimelineDragging) return;
    if (Math.abs(e.clientX - pointerDownX) > 6) {
      movedEnough = true;
      if (!_wbTimelineScrubbing) {
        _wbTimelineScrubbing = true;
        if (_wbDockBarRef && !_wbDockRafId) {
          _wbDockRafId = requestAnimationFrame(_tickWorkbenchDockWave);
        }
      }
    }
    // Keep locked on the clicked shot's first frame unless user deliberately drags (>6px)
    if (downCell && !movedEnough) return;

    const t = clientXToTime(e.clientX);
    wbSeekToTime(t, false);
    const sc = _findWorkbenchSceneAtTime(t);
    const hoverReadout = document.getElementById('wbTlHoverReadout');
    if (sc && hoverReadout) {
      const sNum = String(sc.index).padStart(2, '0');
      hoverReadout.textContent = `#${sNum} · ${_wbFmtClock(t)}`;
    }
  });

  const endDrag = (e) => {
    if (!_wbTimelineDragging) return;
    _wbTimelineDragging = false;
    _wbTimelineScrubbing = false;
    if (_wbDockBarRef) {
      const r = _wbDockBarRef.getBoundingClientRect();
      const inside = e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
      if (!inside) {
        _wbDockActive = false;
        _hideWorkbenchDockTooltip();
      }
      if (!_wbDockRafId) {
        _wbDockRafId = requestAnimationFrame(_tickWorkbenchDockWave);
      }
    }
    const clickedCell = !movedEnough ? downCell : null;
    downCell = null;
    try { tl.releasePointerCapture(e.pointerId); } catch (err) {}

    if (clickedCell) {
      const firstFrameSec = getCellFirstFrame(clickedCell);
      wbSeekToTime(firstFrameSec, wasPlayingBeforeDrag);
      _jumpToWorkbenchSceneCard(clickedCell.dataset.sceneIdx);
    } else {
      const t = clientXToTime(e.clientX);
      wbSeekToTime(t, wasPlayingBeforeDrag);
      const sc = _findWorkbenchSceneAtTime(t);
      if (sc) _jumpToWorkbenchSceneCard(sc.index);
    }
  };

  tl.addEventListener('pointerup', endDrag);
  tl.addEventListener('pointercancel', endDrag);
}

function _bindWorkbenchFullPlayerEvents() {
  if (_wbPlayerBound) return;
  const v = _getWbFullPlayerEl();
  if (!v) return;
  _wbPlayerBound = true;

  v.addEventListener('click', () => toggleWorkbenchVideoPlay());
  v.addEventListener('loadedmetadata', () => {
    if (Number.isFinite(v.duration) && v.duration > 0) {
      _wbPlayerMetaDuration = v.duration;
    }
    _scheduleWorkbenchGeometrySync(true);
    _updateWorkbenchTimelineVisual(v.currentTime || 0, false);
    _syncWbPlayerControlsUI();
  });
  v.addEventListener('resize', () => {
    _scheduleWorkbenchGeometrySync(true);
  });
  v.addEventListener('play', () => {
    _syncWbPlayerControlsUI();
    _startWorkbenchPlayerRaf();
  });
  v.addEventListener('pause', () => {
    _stopWorkbenchPlayerRaf();
    _syncWbPlayerControlsUI();
  });
  v.addEventListener('ended', () => {
    _stopWorkbenchPlayerRaf();
    _syncWbPlayerControlsUI();
  });
  v.addEventListener('timeupdate', () => {
    if (!_wbTimelineDragging) {
      _updateWorkbenchTimelineVisual(v.currentTime || 0, !v.paused);
    }
  });
}

function _initWorkbenchFullPlayer(data) {
  _bindWorkbenchFullPlayerEvents();
  _bindWorkbenchUnifiedTimeline();
  _ensureWorkbenchLayoutObserver();
  stopWorkbenchFullPlayer();
  _wbPlayerActiveSceneIdx = -1;
  _wbPlayerPlaybackRateIdx = 0;
  _wbLastGeometryKey = '';

  const v = _getWbFullPlayerEl();
  const grid = document.querySelector('#viewWorkbench .wb-studio-grid');
  if (grid) {
    grid.classList.remove('is-landscape-video');
    grid.style.removeProperty('--wb-left-col-w');
  }
  const fallback = document.getElementById('wbPlayerFallback');
  const fallbackImg = document.getElementById('wbPlayerFallbackImg');
  const speedBtn = document.getElementById('wbSpeedBtn');
  if (speedBtn) speedBtn.textContent = '1x';

  const scenes = (data && Array.isArray(data.scenes)) ? data.scenes : [];
  _wbPlayerMetaDuration = scenes.length
    ? Math.max(0.5, Number(scenes[scenes.length - 1].end || 0), scenes.reduce((a, s) => a + (Number(s.duration) || 0), 0))
    : 0;

  if (v && _wbVideoUrl) {
    v.style.display = 'block';
    if (fallback) fallback.style.display = 'none';
    v.muted = _wbHoverUserMuted;
    v.playbackRate = 1;
    if (v.dataset.srcUrl !== _wbVideoUrl) {
      v.dataset.srcUrl = _wbVideoUrl;
      v.src = _wbVideoUrl;
      try { v.load(); } catch (e) {}
    } else {
      try { v.currentTime = 0; } catch (e) {}
      if (v.readyState >= 1 && v.videoWidth > 0) {
        _scheduleWorkbenchGeometrySync(true);
      }
    }
  } else {
    if (v) {
      v.style.display = 'none';
      v.removeAttribute('src');
      v.dataset.srcUrl = '';
    }
    if (fallback) {
      fallback.style.display = 'flex';
      const firstFrame = scenes[0] && (scenes[0].frame_path || scenes[0].gif_path);
      if (fallbackImg && firstFrame) {
        fallbackImg.onload = () => _scheduleWorkbenchGeometrySync(true);
        fallbackImg.src = `/api/media?path=${encodeURIComponent(firstFrame)}`;
        fallbackImg.style.display = 'block';
      } else if (fallbackImg) {
        fallbackImg.style.display = 'none';
      }
    }
  }
  _syncWbPlayerControlsUI();
  _updateWorkbenchTimelineVisual(0, false);
  _scheduleWorkbenchGeometrySync(true);
}

// --- Box 2: Video Social Engagement Metrics (Likes / Comments / Collects / Shares + Timestamp + Source Link + Refresh) ---
function _formatMetricsRecordedShort(rawTime) {
  const s = String(rawTime || '').trim().replace('T', ' ');
  if (!s) return { short: '', full: '' };
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[\sT](\d{2}:\d{2}))?/);
  if (!m) return { short: s.slice(0, 16), full: s };
  const year = m[1];
  const md = `${m[2]}-${m[3]}`;
  const hm = m[4] || '';
  const curYear = String(new Date().getFullYear());
  const shortStr = year === curYear ? (hm ? `${md} ${hm}` : md) : `${year.slice(2)}-${md}`;
  const fullStr = hm ? `${year}-${md} ${hm}` : `${year}-${md}`;
  return { short: shortStr, full: fullStr };
}

function _renderWorkbenchMetrics(data, flashUpdated = false) {
  const m = (data && data.social_metrics && typeof data.social_metrics === 'object') ? data.social_metrics : {};
  const likes = String(m.likes || '').trim();
  const comments = String(m.comments || '').trim();
  const collects = String(m.collects || '').trim();
  const shares = String(m.shares || '').trim();
  const sourceUrl = String(m.source_url || '').trim();
  const rawRecorded = String(m.recorded_at || (data && data.created_at) || '').trim();

  const likesEl = document.getElementById('wbMetricLikesVal');
  const commentsEl = document.getElementById('wbMetricCommentsVal');
  const collectsEl = document.getElementById('wbMetricCollectsVal');
  const sharesEl = document.getElementById('wbMetricSharesVal');
  const titleEl = document.getElementById('wbMetricsTitle');
  const timeEl = document.getElementById('wbMetricsRecordedAt');
  const linkBtn = document.getElementById('wbMetricsSourceLink');
  const refreshBtn = document.getElementById('wbMetricsRefreshBtn');

  if (likesEl) likesEl.textContent = likes || '—';
  if (commentsEl) commentsEl.textContent = comments || '—';
  if (collectsEl) collectsEl.textContent = collects || '—';
  if (sharesEl) sharesEl.textContent = shares || '—';

  const platNames = {
    douyin: '抖音',
    xhs: '小红书',
    tiktok: 'TikTok',
    bilibili: 'B站',
    oceanengine: '巨量',
    chanmama: '蝉妈妈',
    kaogujia: '考古加',
  };
  const platKey = String(m.platform || m.source || '').toLowerCase();
  const platLabel = platNames[platKey] || '';
  if (titleEl) {
    titleEl.title = [platLabel, m.author].filter(Boolean).join(' · ') || '视频互动数据';
  }

  if (timeEl) {
    const tf = _formatMetricsRecordedShort(rawRecorded);
    if (tf.short) {
      timeEl.textContent = tf.short;
      timeEl.title = `互动数据记录时间：${tf.full}`;
      timeEl.style.display = 'inline-block';
    } else {
      timeEl.style.display = 'none';
    }
  }

  const hasValidUrl = /^https?:\/\//i.test(sourceUrl);
  if (linkBtn) {
    linkBtn.style.display = hasValidUrl ? 'inline-flex' : 'none';
    linkBtn.dataset.url = hasValidUrl ? sourceUrl : '';
    linkBtn.title = hasValidUrl
      ? `打开${platLabel || ''}原视频：${sourceUrl}`
      : '';
  }

  if (refreshBtn) {
    refreshBtn.style.display = hasValidUrl ? 'inline-flex' : 'none';
    refreshBtn.disabled = _wbMetricsRefreshing;
    refreshBtn.classList.toggle('is-refreshing', _wbMetricsRefreshing);
  }

  if (flashUpdated) {
    document.querySelectorAll('#wbMetricsDisplayGrid .wb-metric-item').forEach(card => {
      card.classList.remove('is-fresh-flash');
      void card.offsetWidth;
      card.classList.add('is-fresh-flash');
      setTimeout(() => card.classList.remove('is-fresh-flash'), 650);
    });
  }
}

async function openWorkbenchSourceUrl() {
  const linkBtn = document.getElementById('wbMetricsSourceLink');
  const url = String(
    (linkBtn && linkBtn.dataset && linkBtn.dataset.url) ||
    (currentWorkbenchData && currentWorkbenchData.social_metrics && currentWorkbenchData.social_metrics.source_url) ||
    ''
  ).trim();
  if (!/^https?:\/\//i.test(url)) {
    showToast('当前视频暂无可打开的原视频链接');
    return;
  }
  try {
    const res = await fetch('/api/open-url', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || !d.ok) throw new Error(d.detail || '打开失败');
  } catch (err) {
    try { window.open(url, '_blank', 'noopener'); } catch (_) {}
  }
}

async function refreshWorkbenchMetrics() {
  if (_wbMetricsRefreshing || !currentWorkbenchData || !currentWorkbenchData.job_id) return;
  const sourceUrl = String((currentWorkbenchData.social_metrics && currentWorkbenchData.social_metrics.source_url) || '').trim();
  if (!/^https?:\/\//i.test(sourceUrl)) {
    showToast('当前视频暂无来源链接，无法一键更新');
    return;
  }
  _wbMetricsRefreshing = true;
  const refreshBtn = document.getElementById('wbMetricsRefreshBtn');
  if (refreshBtn) {
    refreshBtn.disabled = true;
    refreshBtn.classList.add('is-refreshing');
  }
  try {
    const res = await fetch(`/api/jobs/${encodeURIComponent(currentWorkbenchData.job_id)}/metrics/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_url: sourceUrl })
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || !d.success) {
      throw new Error(d.detail || '未能拉取到最新互动数据');
    }
    const updated = d.social_metrics || {};
    currentWorkbenchData.social_metrics = updated;
    _wbMetricsRefreshing = false;
    _renderWorkbenchMetrics(currentWorkbenchData, true);
    if (typeof loadDownloadsBox === 'function' && _currentViewName !== 'downloads') {
      try { loadDownloadsBox(true); } catch (_) {}
    }
    const parts = [];
    if (updated.likes) parts.push(`赞 ${updated.likes}`);
    if (updated.comments) parts.push(`评 ${updated.comments}`);
    if (updated.collects) parts.push(`藏 ${updated.collects}`);
    if (updated.shares) parts.push(`转 ${updated.shares}`);
    showToast(parts.length ? `已更新实时数据（${parts.join(' · ')}）` : '已更新互动数据');
  } catch (err) {
    _wbMetricsRefreshing = false;
    _renderWorkbenchMetrics(currentWorkbenchData, false);
    showToast(err.message || '一键更新失败');
  }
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
const FAV_AUDIO_MUTED_KEY = 'scenegif_fav_video_muted';
let _favHoverUserMuted = (() => {
  try {
    return localStorage.getItem(FAV_AUDIO_MUTED_KEY) === '1';
  } catch (e) {
    return false;
  }
})();
let _autoplayHintShown = false;

function _applyAudioToggleButtonState(btnId, isOn) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  btn.classList.toggle('is-on', isOn);
  const onIcon = btn.querySelector('.audio-icon-on');
  const offIcon = btn.querySelector('.audio-icon-off');
  const label = btn.querySelector('.audio-toggle-text');
  if (onIcon) onIcon.style.display = isOn ? '' : 'none';
  if (offIcon) offIcon.style.display = isOn ? 'none' : '';
  if (label) label.textContent = isOn ? '原声' : '静音';
}

function _syncHoverAudioToggleButtons() {
  _applyAudioToggleButtonState('wbHoverAudioToggleBtn', !_wbHoverUserMuted);
  _applyAudioToggleButtonState('favHoverAudioToggleBtn', !_favHoverUserMuted);
}

// Workbench-only mute toggle (scoped strictly to workbench full player & storyboard hover;
// never mutes Home video wall or Favorites Inspiration Library).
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
  const fullPlayer = typeof _getWbFullPlayerEl === 'function' ? _getWbFullPlayerEl() : null;
  if (fullPlayer) {
    fullPlayer.muted = _wbHoverUserMuted;
  }
  if (typeof _syncWbPlayerControlsUI === 'function') _syncWbPlayerControlsUI();
  _syncHoverAudioToggleButtons();
  if (!silent) {
    showToast(_wbHoverUserMuted ? '工作台已切换为静音播放' : '工作台已开启原声播放');
  }
}

function toggleHoverVideoAudio() {
  setHoverVideoMuted(!_wbHoverUserMuted, false);
}

// Independent Favorites Inspiration Library mute toggle (does not affect Workbench or Home video wall).
function setFavVideoMuted(muted, silent = false, persist = true) {
  _favHoverUserMuted = Boolean(muted);
  try {
    localStorage.setItem(FAV_AUDIO_MUTED_KEY, _favHoverUserMuted ? '1' : '0');
  } catch (e) {}
  if (persist && typeof _persistPreferencesToServer === 'function') {
    _persistPreferencesToServer({ favAudioMuted: _favHoverUserMuted });
  }
  if (_favHoverVideoEl) {
    _favHoverVideoEl.muted = _favHoverUserMuted;
    if (!_favHoverUserMuted && _favHoverActiveContainer && _favHoverVideoEl.paused) {
      _favHoverVideoEl.play().catch(() => {});
    }
  }
  _syncHoverAudioToggleButtons();
  if (!silent) {
    showToast(_favHoverUserMuted ? '灵感库已切换为静音播放' : '灵感库已开启原声播放');
  }
}

function toggleFavVideoAudio() {
  setFavVideoMuted(!_favHoverUserMuted, false);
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
  if (!container) return;
  if (event) event.stopPropagation();
  stopWorkbenchHoverVideo();
  const firstFrameSec = _getSceneFirstFrameSec(container.dataset.start, container.dataset.end);
  if (_wbVideoUrl && typeof wbSeekToTime === 'function') {
    wbSeekToTime(firstFrameSec, true);
  }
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
        const ok = _getShotSpeedTier(d) === wbTimelineFilter.speed;
        card.style.display = ok ? '' : 'none';
        return;
      }
    }
    if (wbActiveTagFilter === '全部') {
      card.style.display = '';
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
  if (typeof _initWorkbenchFullPlayer === 'function') _initWorkbenchFullPlayer(data);
  if (typeof _renderWorkbenchMetrics === 'function') _renderWorkbenchMetrics(data);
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

  if (wbCopyMcpPromptBtn) {
    wbCopyMcpPromptBtn.classList.remove('is-copied');
    const lbl = wbCopyMcpPromptBtn.querySelector('span');
    if (lbl) lbl.textContent = 'AI 仿写提示词';
    wbCopyMcpPromptBtn.onclick = async () => {
      if (typeof copyWorkbenchMcpPrompt === 'function') {
        await copyWorkbenchMcpPrompt(data, wbCopyMcpPromptBtn);
      }
    };
  }

  const wbCopyRhythmBtn = document.getElementById('wbCopyRhythmBtn');
  if (wbCopyRhythmBtn) {
    wbCopyRhythmBtn.classList.remove('is-copied');
    const lbl = wbCopyRhythmBtn.querySelector('span');
    if (lbl) lbl.textContent = '导出节奏';
    wbCopyRhythmBtn.onclick = async () => {
      if (typeof copyWorkbenchEditingRhythm === 'function') {
        await copyWorkbenchEditingRhythm(data, wbCopyRhythmBtn);
      }
    };
  }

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
      const vfxPart = (s.vfx_tag || '').trim() ? ` · ✨ 特效: ${s.vfx_tag}` : '';
      return `【分镜 #${String(s.index).padStart(2, '0')}】 ${timeStr} (${durStr}${vfxPart})\n台词: ${text}\n`;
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
  const montageMeta = _computeWorkbenchMontageMeta(scenes);
  let lastHook3sIdx = -1;
  scenes.forEach((sc, i) => {
    if (_isHook3sScene(sc)) lastHook3sIdx = i;
  });
  const preciseHook3sPreview = _getPreciseWorkbenchHook3sText(scenes);

  wbContentList.innerHTML = scenes.map((scene, idx) => {
    const isVisualFav = !!findFavItem(videoName, scene.index, 'visual');
    const isAllFav = !!findFavItem(videoName, scene.index, 'all');
    const isHook3s = _isHook3sScene(scene);
    const mInfo = montageMeta.get(scene.index) || null;
    const preciseSceneHook = (isHook3s && Number(scene.end || 0) > 3.25)
      ? _getPreciseHook3sForScene(scene, scene.golden_quote || scene.text || '')
      : '';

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
          <span>⚡ 以上为黄金前 3 秒（共 ${hook3sCount} 镜${preciseHook3sPreview ? ` · 精准 ${preciseHook3sPreview.replace(/\s+/g, '').length} 字` : ''}）</span>
          <button type="button" class="wb-hook-copy-btn" onclick="copyWorkbenchHook3sText()" title="按词级时间戳精确复制 0~3.0s 钩子台词">复制精准前3秒</button>
        </span>
        <span class="wb-hook-divider-line"></span>
      </div>
    ` : '';

    let montageOpenHtml = '';
    if (mInfo && mInfo.isStart) {
      const avgD = (mInfo.totalDur / Math.max(1, mInfo.count)).toFixed(2);
      const thumbsHtml = mInfo.scenes.map(ms => {
        const mf = ms.frame_path ? `/api/media?path=${encodeURIComponent(ms.frame_path)}${ts}` : '';
        return `<span class="wb-montage-mini-chip" onclick="toggleWorkbenchMontageGroup(${mInfo.groupId})" title="点击展开查看 #${ms.index}">
          ${mf ? `<img src="${mf}" alt="#${ms.index}">` : ''}
          <span>#${ms.index} · ${Number(ms.duration || 0).toFixed(1)}s</span>
        </span>`;
      }).join('');
      montageOpenHtml = `
        <div class="wb-montage-group" id="wb-montage-group-${mInfo.groupId}" data-group-id="${mInfo.groupId}">
          <div class="wb-montage-bar">
            <span class="wb-montage-title">⚡ 密集快切组 · ${mInfo.count} 镜连续快切（共 ${mInfo.totalDur.toFixed(1)}s · 均 ${avgD}s/镜）</span>
            <button type="button" class="wb-montage-toggle-btn" onclick="toggleWorkbenchMontageGroup(${mInfo.groupId})">折叠快切 ▴</button>
          </div>
          <div class="wb-montage-collapsed-strip">${thumbsHtml}</div>
          <div class="wb-montage-cards">
      `;
    }
    const montageCloseHtml = (mInfo && mInfo.isEnd) ? `</div></div>` : '';

    return `
      ${montageOpenHtml}
      <div class="scene-card ${isHook3s ? 'is-hook-3s' : ''}" id="scene-card-${scene.index}" data-scene-index="${scene.index}" data-is-hook-3s="${isHook3s ? '1' : '0'}">
        <!-- 1. Visual Column: Natural Aspect Ratio (9:16 portrait or 16:9 landscape) with zero black bars -->
        <div class="scene-media-col">
          <div class="scene-media" 
               data-start="${Number(scene.start || 0)}"
               data-end="${Number(scene.end || 0)}"
               onmouseenter="handleSceneMediaHover(this, true)" 
               onmouseleave="handleSceneMediaHover(this, false)"
               onclick="handleSceneMediaClick(this, event)">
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

        <!-- 2. Scene Editor: Scene Speech, Tags & Notes -->
        <div class="scene-editor">
          <!-- Scene Speech Box -->
          <div class="scene-speech-box">
            <div class="box-header-row">
              <span class="box-title-quote" style="display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap;">
                ${UI_ICONS.quote}
                <span>分镜 #${scene.index} 台词</span>
                ${isHook3s ? '<span class="scene-hook-badge" title="位于视频前 3 秒黄金完播钩子区">⚡ 黄金前3秒</span>' : ''}
                ${scene.vfx_tag ? `<span class="scene-vfx-badge" title="AI 识别到的镜头内后期特效${scene.vfx_peak_time ? `（约 ${Number(scene.vfx_peak_time).toFixed(1)}s 处）` : ''}">✨ ${escapeHtml(scene.vfx_tag)}</span>` : ''}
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
              </div>
            </div>
            <textarea class="scene-text-edit" 
                      id="scene-text-${scene.index}"
                      placeholder="此分镜台词，修改后实时自动同步到 Excel 表格与报告..."
                      oninput="handleSceneTextInput(${scene.index}, this.value)">${escapeHtml(scene.golden_quote || scene.text || '')}</textarea>
            ${preciseSceneHook ? `<div class="scene-hook3s-slice-hint" title="该镜头超过 3 秒，已按词级时间戳精确截出前 3.0 秒完播钩子">⚡ 0–3.0s 精准钩子：${escapeHtml(preciseSceneHook)}</div>` : ''}
          </div>

          <!-- Tag Toolbar & All-in-one Favorite -->
          <div class="scene-card-toolbar">
            <div class="tag-pills-row" id="tags-row-${scene.index}">
              ${_buildSceneTagRowInnerHtml(scene.index, selectedTagList)}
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
                ${isAllFav ? `${UI_ICONS.check}<span>整体已收藏</span>` : `${UI_ICONS.sparkles}<span>画面+台词收藏</span>`}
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
      ${montageCloseHtml}
      ${hookDividerHtml}
    `;
  }).join('');

  renderWorkbenchTagFilters(scenes);
  applyWorkbenchTagFilter();
}

// Hover to play inline original video segment (with audio) right on the scene thumbnail,
// falling back to animated GIF when original MP4 is unavailable.
const _WB_HOVER_HINT_KEY = 'scenegif_media_hover_hint_shown_v1';
let _wbHoverHintShown = (() => {
  try { return localStorage.getItem(_WB_HOVER_HINT_KEY) === '1'; } catch (e) { return false; }
})();

function _showMediaHoverHintOnce() {
  if (_wbHoverHintShown) return;
  _wbHoverHintShown = true;
  try { localStorage.setItem(_WB_HOVER_HINT_KEY, '1'); } catch (e) {}
  showToast(_wbVideoUrl ? '悬停播放该镜原声 · 点击在左侧大屏定位播放' : '悬停预览分镜动图', 2600);
}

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

    _showMediaHoverHintOnce();

    const startPlay = () => {
      // Auto-pause left big player when hovering a storyboard clip so audio never overlaps
      const fullV = typeof _getWbFullPlayerEl === 'function' ? _getWbFullPlayerEl() : null;
      if (fullV && !fullV.paused) {
        try { fullV.pause(); } catch (e) {}
      }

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

// Debounced Scene Text, Tag & Note Editing -> Real-time Sync to Excel / HTML / TXT Reports
// Merges pending fields per (job_id, scene_index) and binds targetJobId at edit time so
// rapid multi-field edits never drop earlier fields and switching videos never writes cross-job.
const scenePendingSyncPayloads = {};

function triggerSceneSync(sceneIndex, payload) {
  if (!currentWorkbenchData || !currentWorkbenchData.job_id) return;
  const targetJobId = currentWorkbenchData.job_id;
  const syncKey = `${targetJobId}::${sceneIndex}`;

  scenePendingSyncPayloads[syncKey] = Object.assign(
    scenePendingSyncPayloads[syncKey] || {},
    payload || {}
  );

  clearTimeout(sceneSaveDebounceTimers[syncKey]);
  const statusEl = document.getElementById(`save-status-${sceneIndex}`);
  if (statusEl) {
    statusEl.style.display = 'inline';
    statusEl.textContent = '⏳ 正在同步至表格...';
    statusEl.style.color = 'var(--text-secondary)';
  }

  sceneSaveDebounceTimers[syncKey] = setTimeout(async () => {
    const mergedPayload = scenePendingSyncPayloads[syncKey];
    delete scenePendingSyncPayloads[syncKey];
    delete sceneSaveDebounceTimers[syncKey];
    if (!mergedPayload || !Object.keys(mergedPayload).length) return;

    try {
      const res = await fetch('/api/scenes/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: targetJobId,
          scene_index: sceneIndex,
          ...mergedPayload
        })
      });
      if (!res.ok) throw new Error('Update failed');
      if (currentWorkbenchData && currentWorkbenchData.job_id === targetJobId) {
        const curStatusEl = document.getElementById(`save-status-${sceneIndex}`);
        if (curStatusEl) {
          curStatusEl.textContent = '✓ 已同步至表格';
          curStatusEl.style.color = '#34c759';
          setTimeout(() => {
            if (currentWorkbenchData && currentWorkbenchData.job_id === targetJobId && !sceneSaveDebounceTimers[syncKey]) {
              curStatusEl.style.display = 'none';
            }
          }, 2400);
        }
      }
    } catch (e) {
      console.error("Failed to update scene:", e);
      // Restore failed fields only if user hasn't already superseded them
      scenePendingSyncPayloads[syncKey] = Object.assign(
        {},
        mergedPayload,
        scenePendingSyncPayloads[syncKey] || {}
      );
      if (currentWorkbenchData && currentWorkbenchData.job_id === targetJobId) {
        const curStatusEl = document.getElementById(`save-status-${sceneIndex}`);
        if (curStatusEl) {
          curStatusEl.textContent = '同步失败';
          curStatusEl.style.color = '#ff3b30';
        }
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
          btn.innerHTML = `${UI_ICONS.sparkles}<span>画面+台词收藏</span>`;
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
        showToast('画面与台词已整体收藏到灵感库！');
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
    syncParamSegmentedControls('favVideoQualitySelect', !silent);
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
        v.muted = _favHoverUserMuted;
        const p = v.play();
        if (p && typeof p.then === 'function') {
          p.catch(() => {
            if (_favHoverActiveContainer !== container) return;
            v.muted = true;
            v.play().catch(() => {});
            if (!_autoplayHintShown && !_favHoverUserMuted) {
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
  setFavVideoMuted(!v.muted, false);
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

function _getActiveVisionModelLabel() {
  const st = typeof _lastModelStatusData !== 'undefined' ? _lastModelStatusData : null;
  if (st && st.active_vision_model) return st.active_vision_model;
  if (st && Array.isArray(st.models)) {
    const hasVp2 = st.models.some(m => m.id === 'visionpsy2-850m-gguf' && m.installed);
    if (hasVp2) return 'VisionPsy2-850M (GPU)';
    const hasQwenGpu = st.models.some(m => m.id === 'qwen3.5-0.8b-gguf' && m.installed);
    if (hasQwenGpu) return 'Qwen3.5-0.8B (GPU)';
    const hasQwenCpu = st.models.some(m => m.id === 'qwen3.5-0.8b-onnx' && m.installed);
    if (hasQwenCpu) return 'Qwen3.5-0.8B (CPU)';
  }
  return '本地视觉 AI';
}

async function handleAutoTagCurrentWorkbench(btnEl) {
  if (!currentWorkbenchData || !currentWorkbenchData.job_id) return;
  if (btnEl && btnEl.disabled) return;
  const origHtml = btnEl ? btnEl.innerHTML : '';
  const modelLabel = _getActiveVisionModelLabel();
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '<span>⏳ AI 视觉识别中...</span>';
  }
  try {
    showToast(`🧠 正在使用本地 ${modelLabel} 结合画面与文案精准打标（纯本地离线）...`);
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
    const doneModel = data.model_name || modelLabel;
    showToast(`✨ 本地 ${doneModel} 画面+文案双维度打标完成，已同步至分镜与 Excel 表格！`);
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
  const modelLabel = _getActiveVisionModelLabel();
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = `<span>⏳ ${modelLabel.split(' ')[0]} 看图中...</span>`;
  }
  try {
    showToast(`🎬 本地 ${modelLabel} 正在逐镜分析 ${totalScenes} 个画面（纯本地离线，约 ${Math.max(3, Math.ceil(totalScenes * 0.45))} 秒）...`);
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
    const doneModel = data.model_name || modelLabel;
    showToast(`🎬 本地 ${doneModel} 画面分析完成！已为 ${data.updated || 0} 个分镜写入画面描述，并自动同步至 Excel 表格！`);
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
let _lastExtDownloadOnlySeq = -1;
// Live downloading cards (from browser extension push OR top URL import OR local upload)
const _extLiveDownloadingMap = new Map();
// Staged local drops / URL imports awaiting extraction (rendered as normal pending video cards)
const _stagedUploadCards = new Map();

function _upsertStagedUploadCard(meta) {
  if (!meta) return;
  const exKey = meta.file_path || (meta.video_id ? `vid_${meta.video_id}` : `stg_${Date.now()}`);
  const id = `stg_${meta.video_id || Math.abs(Array.from(exKey).reduce((a, c) => ((a << 5) - a + c.charCodeAt(0)) | 0, 0))}`;
  const rawMtime = Number(meta.mtime);
  const effectiveMtime = (Number.isFinite(rawMtime) && rawMtime > 0) ? rawMtime : 0;
  const createdLabel = meta.created_at
    || (effectiveMtime > 0 ? _formatShortDateTime(new Date(effectiveMtime * 1000).toISOString()) : '');
  _stagedUploadCards.set(exKey, {
    id,
    _extractKey: exKey,
    kind: 'video',
    status: 'pending',
    video_id: meta.video_id || '',
    filename: meta.filename || `${meta.title || '视频'}.mp4`,
    title: meta.title || (meta.filename || '视频').replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, ''),
    file_path: meta.file_path || meta.playable_path || '',
    playable_path: meta.playable_path || meta.file_path || '',
    cover_path: meta.cover_path || '',
    file_size: Number(meta.file_size || 0),
    duration: 0,
    mtime: effectiveMtime,
    created_at: createdLabel,
    platform: meta.platform || 'local',
    source_url: meta.source_url || '',
    author: (meta.social_metrics && meta.social_metrics.author) || '',
    social_metrics: meta.social_metrics || {},
  });
}

function _patchLiveDownloadCardDom(dlId) {
  const item = _extLiveDownloadingMap.get(dlId);
  if (!item || _currentViewName !== 'extractor') return;
  const pct = Math.max(5, Math.min(99, Math.round(Number(item.percent || 15))));
  const note = item.status_text || '正在下载视频...';
  const nodes = document.querySelectorAll('#viewExtractor [data-dl-id]');
  nodes.forEach(el => {
    if (el.getAttribute('data-dl-id') !== dlId) return;
    const pctEl = el.querySelector('.dl-dl-percent');
    const fillEl = el.querySelector('.dl-dl-fill');
    const noteEl = el.querySelector('.dl-dl-note');
    const pillEl = el.querySelector('.dl-status-pill, .dl-list-badge');
    if (pctEl) pctEl.textContent = `${pct}%`;
    if (fillEl) fillEl.style.width = `${pct}%`;
    if (noteEl) noteEl.textContent = note;
    if (pillEl) pillEl.textContent = `下载中 ${pct}%`;
  });
}

function _renderExtensionDownloadingBar(downloadingList) {
  const incoming = Array.isArray(downloadingList) ? downloadingList : [];
  const incomingIds = new Set(incoming.map(it => it.push_id).filter(Boolean));
  let structureChanged = false;

  // Remove completed/stale extension push downloading cards (preserve local URL/upload cards prefixed dl_/up_)
  for (const [key, val] of Array.from(_extLiveDownloadingMap.entries())) {
    if (val._fromExtPush && !incomingIds.has(key)) {
      _extLiveDownloadingMap.delete(key);
      structureChanged = true;
    }
  }

  for (const it of incoming) {
    if (!it || !it.push_id) continue;
    const lowUrl = (it.page_url || '').toLowerCase();
    const platform = lowUrl.includes('douyin') ? 'douyin' : (lowUrl.includes('xiaohongshu') ? 'xhs' : (lowUrl.includes('bilibili') ? 'bilibili' : 'web'));
    const existing = _extLiveDownloadingMap.get(it.push_id);
    if (!existing) {
      _extLiveDownloadingMap.set(it.push_id, {
        id: it.push_id,
        _fromExtPush: true,
        kind: 'video',
        status: 'downloading',
        filename: it.filename || it.title || '浏览器推送视频',
        title: it.title || it.filename || '浏览器推送视频',
        percent: Math.max(5, Math.min(99, Number(it.percent || 15))),
        status_text: it.status_text || '正在高速下载视频...',
        platform,
        source_url: it.page_url || '',
        social_metrics: it.social_metrics || {},
        created_at: it.created_at || _formatShortDateTime(new Date().toISOString()),
        mtime: Number(it.created_ts || (Date.now() / 1000)),
      });
      structureChanged = true;
    } else {
      existing.percent = Math.max(5, Math.min(99, Number(it.percent || existing.percent || 15)));
      existing.status_text = it.status_text || existing.status_text;
      if (it.title) existing.title = it.title;
      _patchLiveDownloadCardDom(it.push_id);
    }
  }

  if (structureChanged) {
    // Ensure a newly pushed video from the browser extension is never hidden behind an "analyzed" or "images" filter
    if (incoming.length > 0 && (_dlFilter === 'analyzed' || _dlFilter === 'images')) {
      setHomeLibraryFilter('all', false);
    }
    if (_currentViewName === 'extractor' && typeof renderUnifiedHomeLibrary === 'function') {
      renderUnifiedHomeLibrary();
    } else if (typeof _updateDownloadsBadges === 'function') {
      _updateDownloadsBadges();
    }
  }
}

async function pollExtensionInbox() {
  if (_extInboxBusy || document.body.classList.contains('standalone-mode')) return;
  _extInboxBusy = true;
  try {
    const resp = await fetch('/api/extension/inbox');
    if (!resp.ok) return;
    const data = await resp.json();
    _renderExtensionDownloadingBar(Array.isArray(data.downloading_items) ? data.downloading_items : []);
    // Auto-refresh unified library immediately whenever browser extension starts/finishes a download or push
    const nextDlSeq = Number(data.download_only_seq || 0);
    const nextDlActive = Number(data.download_only_active || 0);
    if (nextDlSeq !== _lastExtDownloadOnlySeq || nextDlActive > 0) {
      _lastExtDownloadOnlySeq = nextDlSeq;
      if (typeof loadDownloadsBox === 'function') {
        loadDownloadsBox(true);
      }
    }
    const items = Array.isArray(data.items) ? data.items : [];
    if (items.length === 0) return;

    const ackIds = [];
    const autoExtractEntries = [];
    let stagedCount = 0;
    let lastAddedName = '';

    for (const item of items) {
      ackIds.push(item.push_id);
      _extLiveDownloadingMap.delete(item.push_id);
      if (item.status === 'ready' && item.video_id) {
        const fname = item.filename || '浏览器推送视频.mp4';
        const cleanTitle = fname.replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '') || item.title || fname;
        const lowUrl = (item.page_url || '').toLowerCase();
        const platform = (item.social_metrics && item.social_metrics.platform)
          || (lowUrl.includes('douyin') ? 'douyin' : (lowUrl.includes('xiaohongshu') ? 'xhs' : (lowUrl.includes('bilibili') ? 'bilibili' : 'web')));
        const playable = item.playable_path || '';
        const exKey = playable || `vid_${item.video_id}`;
        const itemMtime = Number(item.created_ts || (Date.now() / 1000));
        lastAddedName = cleanTitle;

        const cardMeta = {
          extractKey: exKey,
          file_path: playable,
          playable_path: playable,
          video_id: item.video_id,
          filename: fname,
          title: cleanTitle,
          file_size: item.file_size || 0,
          platform,
          source_url: item.page_url || '',
          social_metrics: item.social_metrics || {},
          mtime: itemMtime,
        };
        // Always stage the card first so even if extraction fails or is stopped by the user,
        // the pushed video remains visible on the Home Video Wall instead of vanishing.
        _upsertStagedUploadCard(cardMeta);

        if (item.auto_process !== false) {
          autoExtractEntries.push(cardMeta);
        } else {
          stagedCount += 1;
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

    // If the user was filtering on "analyzed" or "images", switch back to "all" so pushed videos show immediately
    if ((autoExtractEntries.length > 0 || stagedCount > 0) && (_dlFilter === 'analyzed' || _dlFilter === 'images')) {
      setHomeLibraryFilter('all', false);
    }

    if (autoExtractEntries.length > 0) {
      fetchStorageSummary();
      _enqueueInPlaceDownloadExtract(autoExtractEntries);
      if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
    } else if (stagedCount > 0) {
      fetchStorageSummary();
      renderUnifiedHomeLibrary();
      if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
      showToast(
        stagedCount > 1
          ? `🧩 已接收 ${stagedCount} 条浏览器视频到素材库`
          : `🧩 已接收：《${lastAddedName}》`
      );
    } else {
      renderUnifiedHomeLibrary();
    }
  } catch (e) {
    console.warn('pollExtensionInbox error:', e);
  } finally {
    _extInboxBusy = false;
  }
}

function startExtensionInboxPoller() {
  if (_extInboxTimer || document.body.classList.contains('standalone-mode')) return;
  setTimeout(pollExtensionInbox, 150);
  _extInboxTimer = setInterval(pollExtensionInbox, 1800);

  // Dedicated Web Worker heartbeat: resists Chromium/WebView2 occluded & minimized window timer throttling
  // (Crucial on Windows when SceneGIF sits behind Chrome/Edge while user clicks Push in the browser!)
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
      // Poll unconditionally every 2s from Web Worker (even when window is behind Chrome where document.hidden===false)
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
    const sbExtVer = document.getElementById('sidebarExtVerTag');
    if (sbExtVer && cur.extension_version) {
      sbExtVer.textContent = `v${cur.extension_version}`;
    }
    const modalExtVer = document.getElementById('extGuideVerTag');
    if (modalExtVer && cur.extension_version) {
      modalExtVer.textContent = `v${cur.extension_version}`;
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

let _lastUpdateCheckTs = 0;

function _renderUpdateSourceSelection() {
  const gBtn = document.getElementById('updateSourceBtnGitee');
  const ghBtn = document.getElementById('updateSourceBtnGithub');
  if (gBtn) gBtn.classList.toggle('active', _selectedUpdateSource === 'gitee');
  if (ghBtn) ghBtn.classList.toggle('active', _selectedUpdateSource === 'github');
  _renderUpdateSourceProbes(_lastUpdateCheckData && _lastUpdateCheckData.sources);
}

function _renderUpdateSourceProbes(sources) {
  const dot = document.getElementById('updateActiveDot');
  const lat = document.getElementById('updateActiveLatency');
  if (!dot || !lat) return;
  const info = sources && sources[_selectedUpdateSource];
  dot.classList.remove('is-fast', 'is-mid', 'is-err');
  lat.classList.remove('is-fast', 'is-mid', 'is-err');
  if (!info) {
    lat.textContent = '';
    return;
  }
  if (info.ok && typeof info.latency_ms === 'number') {
    const ms = info.latency_ms;
    const cls = ms < 600 ? 'is-fast' : (ms < 1800 ? 'is-mid' : 'is-err');
    dot.classList.add(cls);
    lat.classList.add(cls);
    lat.textContent = `${ms}ms`;
  } else {
    dot.classList.add('is-err');
    lat.classList.add('is-err');
    lat.textContent = '不可达';
  }
}

function _applyUpdateCheckDataToUI(data, showOfflineHint = false) {
  if (!data) return;
  const headline = document.getElementById('updateStatusHeadline');
  const notesBox = document.getElementById('updateNotesBox');
  const applyBtn = document.getElementById('updateApplyBtn');
  const dot = document.getElementById('updateAvailDot');
  const btnLabel = document.getElementById('updateBtnLabel');

  if (data.sources) {
    _renderUpdateSourceProbes(data.sources);
  }
  if (data.current) {
    const verText = `v${data.current.version || '1.0.0'}`;
    const badge = document.getElementById('sidebarVersionBadge');
    const curLabel = document.getElementById('updateCurrentVerText');
    if (badge) badge.textContent = verText;
    if (curLabel) curLabel.textContent = `当前版本：${verText}${data.current.hotfix_active ? ' · 已启用热更新' : ''}`;
  }

  if (!data.ok) {
    if (showOfflineHint) {
      if (headline) headline.textContent = '暂未检测到远端更新包';
      if (notesBox) notesBox.textContent = `提示：${data.error || '无法连接更新源'}\n\n你也可以点击左下角「导入离线补丁 (.zip)」直接本地更新。`;
      if (applyBtn) applyBtn.style.display = 'none';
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
    const curV = (data.current && data.current.version) || '1.0.0';
    if (headline) headline.textContent = `当前已是最新版本 (v${curV})`;
    if (notesBox && data.remote && data.remote.notes) {
      notesBox.textContent = data.remote.notes;
    }
    if (applyBtn) applyBtn.style.display = 'none';
  }
}

function selectUpdateSource(src) {
  if (_updateBusy) return;
  if (src !== 'gitee' && src !== 'github') return;
  if (_selectedUpdateSource === src) return;
  _selectedUpdateSource = src;
  try { localStorage.setItem('scenegif_update_source', src); } catch (e) {}
  _renderUpdateSourceSelection();
  // Quietly refresh from chosen source without popping any progress bar or flashing text
  runUpdateCheck(true);
}

function openUpdateModal(initialTab = 'app') {
  const overlay = document.getElementById('updateModalOverlay');
  if (!overlay) return;
  overlay.style.display = 'flex';
  _setUpdateModalProgress(false);
  _renderUpdateSourceSelection();
  fetchLocalVersionInfo();
  if (_lastUpdateCheckData) {
    _applyUpdateCheckDataToUI(_lastUpdateCheckData, false);
  }
  // Pre-render cached AI model list immediately so switching to AI Models tab is 0ms with zero flicker
  if (_lastModelStatusData) {
    _renderModelManagerModal(_lastModelStatusData);
  }
  const targetTab = initialTab === 'models' ? 'models' : 'app';
  switchUpdateCenterTab(targetTab, false);
  const tabGroup = document.getElementById('updateCenterTabGroup');
  if (tabGroup && typeof _positionSegThumb === 'function') {
    _positionSegThumb(tabGroup, '.param-seg-btn.active', true);
  }
  // Quietly warm model cache if never loaded or >30s stale (no spinner jump)
  if (!_lastModelStatusData || (Date.now() - _lastModelStatusTs > 30000)) {
    refreshModelManagerStatus(false);
  }
  // Never pop a check bar on open; only refresh silently in background if never checked or >5 min stale
  const isStale = !_lastUpdateCheckData || (Date.now() - _lastUpdateCheckTs > 300000);
  if (!_updateBusy && isStale) {
    runUpdateCheck(true);
  }
}

function closeUpdateModal() {
  if (_updateBusy) return;
  const overlay = document.getElementById('updateModalOverlay');
  if (overlay) overlay.style.display = 'none';
  if (_modelPollTimer && !_hasActiveModelDownload(_lastModelStatusData)) {
    clearInterval(_modelPollTimer);
    _modelPollTimer = null;
  }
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
  const checkBtn = document.getElementById('updateCheckNowBtn');

  if (!silent) {
    _renderUpdateSourceSelection();
    if (checkBtn) {
      checkBtn.disabled = true;
      checkBtn.textContent = '检查中...';
    }
  }

  try {
    const querySource = silent ? (_selectedUpdateSource || 'auto') : _selectedUpdateSource;
    const resp = await fetch(`/api/update/check?source=${encodeURIComponent(querySource)}`);
    const data = await resp.json();
    _lastUpdateCheckData = data;
    _lastUpdateCheckTs = Date.now();
    _applyUpdateCheckDataToUI(data, !silent);
  } catch (e) {
    if (!silent) {
      if (headline) headline.textContent = '检查更新失败';
      if (notesBox) notesBox.textContent = '请检查网络连接，或使用「导入离线补丁 (.zip)」本地更新。';
    }
  } finally {
    if (!silent && checkBtn) {
      checkBtn.disabled = false;
      checkBtn.textContent = '检查更新';
    }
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

let _extGuideBrowser = 'chrome';

function openExtensionGuideModal() {
  const overlay = document.getElementById('extGuideModalOverlay');
  if (!overlay) return;
  overlay.style.display = 'flex';
  selectExtensionGuideBrowser(_extGuideBrowser, true);
}

function closeExtensionGuideModal() {
  const overlay = document.getElementById('extGuideModalOverlay');
  if (overlay) overlay.style.display = 'none';
}

function selectExtensionGuideBrowser(browserKey, instant = false) {
  _extGuideBrowser = browserKey === 'edge' ? 'edge' : 'chrome';
  const url = _extGuideBrowser === 'edge' ? 'edge://extensions/' : 'chrome://extensions/';
  const urlEl = document.getElementById('extGuideUrlText');
  if (urlEl) urlEl.textContent = url;
  const inp = document.getElementById('extGuideBrowserInput');
  if (inp) inp.value = _extGuideBrowser;
  const seg = document.getElementById('extGuideBrowserSeg');
  if (seg) {
    seg.querySelectorAll('.param-seg-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.value === _extGuideBrowser);
    });
    if (typeof _positionSegThumb === 'function') {
      requestAnimationFrame(() => _positionSegThumb(seg, '.param-seg-btn.active', instant));
    }
  }
}

async function copyExtGuideUrl(btnEl) {
  const url = _extGuideBrowser === 'edge' ? 'edge://extensions/' : 'chrome://extensions/';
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
    if (btnEl) {
      btnEl.classList.add('is-copied');
      const sp = btnEl.querySelector('span');
      if (sp) sp.textContent = '已复制 ✓';
      setTimeout(() => {
        btnEl.classList.remove('is-copied');
        if (sp) sp.textContent = '复制地址';
      }, 1800);
    }
    showToast(`已复制 ${url}，请粘贴到浏览器地址栏打开`);
  } catch (e) {
    showToast(`请手动在浏览器地址栏输入 ${url}`);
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
  row.innerHTML = _buildSceneTagRowInnerHtml(sceneIndex, list);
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
let _lastModelStatusData = null;
let _lastModelStatusTs = 0;
let _lastModelRenderSig = '';
let _activeUpdateCenterTab = 'app';
let _pendingAutoOpenModelGuide = false;
const MODEL_FIRST_RUN_SESSION_KEY = 'scenegif_model_guide_shown';

function _hasActiveModelDownload(data) {
  if (!data || !Array.isArray(data.models)) return false;
  return data.models.some(m => m.download && (m.download.status === 'downloading' || m.download.status === 'extracting'));
}

function _formatDiskSizeMb(mb) {
  const v = Number(mb || 0);
  if (!Number.isFinite(v) || v <= 0) return '0 MB';
  if (v >= 1024) return `${(v / 1024).toFixed(2)} GB`;
  return `${Math.round(v * 10) / 10} MB`;
}

function _renderSidebarModelBadge(data) {
  const badge = document.getElementById('sidebarModelBadge');
  if (!badge || !data) return;
  const models = data.models || [];
  const installedCnt = models.filter(m => m.installed).length;
  const missingRec = Number(data.missing_recommended || 0);
  const anyDownloading = _hasActiveModelDownload(data);
  badge.classList.remove('is-ready', 'is-warn', 'is-busy');
  if (anyDownloading) {
    badge.textContent = '下载中';
    badge.classList.add('is-busy');
  } else if (missingRec > 0) {
    badge.textContent = `缺 ${missingRec} 个`;
    badge.classList.add('is-warn');
  } else {
    badge.textContent = `${installedCnt}/${models.length}`;
    badge.classList.add('is-ready');
  }
}

function _buildModelRenderSignature(data) {
  if (!data) return '';
  const leg = data.legacy || { items: [], total_mb: 0 };
  const parts = (data.models || []).map(m => {
    const dl = m.download || {};
    return `${m.id}|${m.installed ? 1 : 0}|${m.group_satisfied ? 1 : 0}|${m.disk_mb || 0}|${dl.status || ''}|${Math.round(Number(dl.percent || 0) * 10)}|${dl.speed_mbps || 0}|${dl.downloaded_mb || 0}|${dl.current_file || ''}|${dl.error || ''}`;
  });
  return `${data.total_disk_mb || 0}#${data.missing_recommended || 0}#${(leg.items || []).length}#${leg.total_mb || 0}#${parts.join(';')}`;
}

function _renderModelManagerModal(data, force = false) {
  const listEl = document.getElementById('modelManagerList');
  const diskEl = document.getElementById('modelManagerDiskSummary');
  const dlAllBtn = document.getElementById('modelDownloadAllBtn');
  const firstRunBanner = document.getElementById('modelFirstRunBanner');
  const firstRunTitle = document.getElementById('modelFirstRunTitle');
  const legacyBanner = document.getElementById('modelLegacyBanner');
  const legacyText = document.getElementById('modelLegacyText');
  if (!listEl || !data) return;

  const sig = _buildModelRenderSignature(data);
  if (!force && sig === _lastModelRenderSig && listEl.children.length > 0) {
    return;
  }
  _lastModelRenderSig = sig;

  const models = data.models || [];
  const installedCnt = models.filter(m => m.installed).length;
  const missingRec = Number(data.missing_recommended || 0);
  const anyDownloading = _hasActiveModelDownload(data);
  if (diskEl) {
    diskEl.innerHTML = `已安装 <b>${installedCnt}</b> 个本地模型 · 占用 <b>${_formatDiskSizeMb(data.total_disk_mb)}</b>`;
  }
  if (dlAllBtn) {
    dlAllBtn.style.display = missingRec > 0 ? 'inline-flex' : 'none';
  }
  if (firstRunBanner) {
    const showFirstRun = missingRec > 0 && !anyDownloading;
    firstRunBanner.style.display = showFirstRun ? 'flex' : 'none';
    if (showFirstRun && firstRunTitle) {
      firstRunTitle.textContent = `首次使用轻量版 · 还需下载 ${missingRec} 个推荐本地模型`;
    }
  }
  if (legacyBanner && legacyText) {
    const leg = data.legacy || { items: [], total_mb: 0 };
    if (leg.items && leg.items.length > 0) {
      legacyBanner.style.display = 'flex';
      legacyText.textContent = `检测到 ${leg.items.length} 个旧版遗留模型（共 ${_formatDiskSizeMb(leg.total_mb)}），可一键清理释放空间`;
    } else {
      legacyBanner.style.display = 'none';
    }
  }

  listEl.innerHTML = models.map(m => {
    const dl = m.download || {};
    const isBusy = dl.status === 'downloading' || dl.status === 'extracting';
    const isErr = dl.status === 'error';
    const pct = Math.max(0, Math.min(100, Number(dl.percent || 0)));

    const isOptionalAlt = !m.installed && Boolean(m.group_satisfied);
    const dotClass = m.installed ? 'is-fast' : (isBusy ? 'is-mid' : (isErr ? 'is-err' : ''));
    const statusText = m.installed
      ? `已安装 · ${_formatDiskSizeMb(m.disk_mb || m.size_mb)}`
      : isBusy
        ? (dl.status === 'extracting' ? '解压校验中...' : `下载中 ${pct.toFixed(1)}% · ${dl.speed_mbps || 0} MB/s`)
        : isErr
          ? '下载中断（支持断点续传）'
          : isOptionalAlt
            ? `无需安装（已装同系列替代版 · 约 ${_formatDiskSizeMb(m.size_mb)}）`
            : `未安装 · 约 ${_formatDiskSizeMb(m.size_mb)}`;

    const actionHtml = isBusy
      ? `<button type="button" class="model-card-btn" onclick="handleCancelModelDownload('${m.id}')">取消</button>`
      : m.installed
        ? `<button type="button" class="model-card-btn" onclick="handleDeleteModel('${m.id}', '${escapeJsString(m.name)}')" title="删除此模型释放磁盘空间">删除</button>`
        : `<button type="button" class="model-card-btn${isOptionalAlt ? '' : ' is-primary'}" onclick="handleDownloadModel('${m.id}')">${isErr ? '继续下载' : '下载'}</button>`;

    const progressHtml = isBusy ? `
      <div class="update-progress-wrap">
        <div class="update-progress-track">
          <div class="update-progress-bar" style="width:${pct}%;"></div>
        </div>
        <div class="model-card-progress-meta">
          <span>${escapeHtml(dl.mirror_used || m.mirror_label)}${dl.current_file ? ` · ${escapeHtml(dl.current_file)}` : ''}</span>
          <span>${dl.downloaded_mb || 0} / ${dl.total_mb || m.size_mb} MB</span>
        </div>
      </div>
    ` : (isErr && dl.error ? `<div class="model-card-err">${escapeHtml(dl.error)}</div>` : '');

    return `
      <div class="model-card">
        <div class="model-card-head">
          <div class="model-card-title-wrap">
            <span class="model-card-title">${escapeHtml(m.name)}</span>
            <span class="model-card-tag${m.recommended ? ' is-rec' : ''}">${escapeHtml(m.badge)}</span>
          </div>
          <div class="model-card-action">${actionHtml}</div>
        </div>
        <div class="model-card-desc">${escapeHtml(m.description)}</div>
        ${progressHtml}
        <div class="update-card-footer-meta">
          <span class="update-meta-dot ${dotClass}"></span>
          <span>${escapeHtml(statusText)}</span>
          <span class="update-meta-sep">/</span>
          <span>${escapeHtml(m.mirror_label || '国内源')}</span>
        </div>
      </div>
    `;
  }).join('');
}

function dismissFirstRunModelGuide() {
  try { sessionStorage.setItem(MODEL_FIRST_RUN_SESSION_KEY, '1'); } catch (e) {}
  _pendingAutoOpenModelGuide = false;
  if (typeof closeUpdateModal === 'function') closeUpdateModal();
  showToast('随时可点击左下角版本号进入「AI 模型管理」下载推荐模型');
}

function _maybeAutoOpenFirstRunModelGuide(data) {
  if (!data || document.body.classList.contains('standalone-mode')) return false;
  const missingRec = Number(data.missing_recommended || 0);
  if (missingRec <= 0 || _hasActiveModelDownload(data)) return false;
  try {
    if (sessionStorage.getItem(MODEL_FIRST_RUN_SESSION_KEY) === '1') return false;
  } catch (e) {}

  // If the welcome splash / interactive spotlight tour is running or about to start,
  // defer opening the AI Model Center until the tour finishes or is skipped.
  if (_onboardingWelcomeOpen || _onboardingActive || !_onboardingDone) {
    _pendingAutoOpenModelGuide = true;
    return true;
  }

  try { sessionStorage.setItem(MODEL_FIRST_RUN_SESSION_KEY, '1'); } catch (e) {}
  setTimeout(() => {
    const updateModal = document.getElementById('updateModalOverlay');
    if (updateModal && updateModal.style.display !== 'none') return;
    if (_onboardingWelcomeOpen || _onboardingActive) {
      _pendingAutoOpenModelGuide = true;
      return;
    }
    if (typeof openUpdateModal === 'function') {
      openUpdateModal('models');
    }
  }, 360);
  return true;
}

async function refreshModelManagerStatus(showMissingToast = false) {
  try {
    const res = await fetch('/api/models/status');
    if (!res.ok) return null;
    const data = await res.json();
    _lastModelStatusData = data;
    _lastModelStatusTs = Date.now();
    const autoTagBtn = document.getElementById('wbAutoTagBtn');
    if (autoTagBtn && data && data.active_vision_model) {
      autoTagBtn.title = `使用本地 ${data.active_vision_model} 结合画面与文案自动识别当前视频所有分镜标签`;
    }
    const paraBtn = document.querySelector('.param-seg-btn[data-value="paraformer"]');
    const asrInput = document.getElementById('asrModelInput');
    if (paraBtn && data && typeof data.paraformer_installed === 'boolean') {
      paraBtn.disabled = !data.paraformer_installed;
      paraBtn.style.opacity = data.paraformer_installed ? '' : '0.42';
      paraBtn.style.cursor = data.paraformer_installed ? '' : 'not-allowed';
      paraBtn.title = data.paraformer_installed
        ? 'Paraformer：极速轻量语音识别'
        : '当前轻量版未包含 Paraformer，请使用主力 Qwen3-ASR';
      if (!data.paraformer_installed && asrInput && asrInput.value === 'paraformer') {
        asrInput.value = 'qwen3_asr';
        const qwenBtn = document.querySelector('.param-seg-btn[data-value="qwen3_asr"]');
        paraBtn.classList.remove('active');
        if (qwenBtn) qwenBtn.classList.add('active');
        if (typeof _syncAllVisibleSegThumbs === 'function') _syncAllVisibleSegThumbs(true);
      }
    }
    _renderSidebarModelBadge(data);
    // Keep DOM warm even before the user switches to Tab 2 so tab switching is 0ms
    _renderModelManagerModal(data);
    const anyBusy = _hasActiveModelDownload(data);
    if (anyBusy) {
      _ensureModelPoll();
    } else if (_modelPollTimer) {
      clearInterval(_modelPollTimer);
      _modelPollTimer = null;
    }
    if (showMissingToast && Number(data.missing_recommended || 0) > 0) {
      const guided = _maybeAutoOpenFirstRunModelGuide(data);
      if (!guided) {
        showToast(`当前为轻量版（缺少 ${data.missing_recommended} 个推荐模型），点击左下角版本号进入「AI 模型管理」可一键通过国内源下载`);
      }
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

function _playUpdateTabMotion(panel, direction) {
  if (!panel) return;
  panel.classList.remove('is-slide-from-right', 'is-slide-from-left');
  if (!direction) return;
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduceMotion) return;
  const cls = direction === 'right' ? 'is-slide-from-right' : 'is-slide-from-left';
  void panel.offsetWidth;
  panel.classList.add(cls);
  panel.addEventListener('animationend', () => panel.classList.remove(cls), { once: true });
}

function switchUpdateCenterTab(tab, animate = true) {
  const nextTab = tab === 'models' ? 'models' : 'app';
  const prevTab = _activeUpdateCenterTab;
  const appPanel = document.getElementById('updateTabPanelApp');
  const modelsPanel = document.getElementById('updateTabPanelModels');
  const btnApp = document.getElementById('updateTabBtnApp');
  const btnModels = document.getElementById('updateTabBtnModels');
  const showModels = nextTab === 'models';

  if (showModels && _lastModelStatusData) {
    _renderModelManagerModal(_lastModelStatusData);
  }
  if (appPanel) appPanel.style.display = showModels ? 'none' : 'flex';
  if (modelsPanel) modelsPanel.style.display = showModels ? 'flex' : 'none';
  if (btnApp) {
    btnApp.classList.toggle('active', !showModels);
    btnApp.setAttribute('aria-selected', !showModels ? 'true' : 'false');
  }
  if (btnModels) {
    btnModels.classList.toggle('active', showModels);
    btnModels.setAttribute('aria-selected', showModels ? 'true' : 'false');
  }

  const tabGroup = document.getElementById('updateCenterTabGroup');
  if (tabGroup && typeof _positionSegThumb === 'function') {
    _positionSegThumb(tabGroup, '.param-seg-btn.active', !animate);
  }

  const shouldSlide = animate && prevTab !== nextTab;
  const shown = showModels ? modelsPanel : appPanel;
  _playUpdateTabMotion(shown, shouldSlide ? (showModels ? 'right' : 'left') : '');
  _activeUpdateCenterTab = nextTab;

  if (showModels) {
    const isStale = !_lastModelStatusData || (Date.now() - _lastModelStatusTs > 15000);
    if (isStale || _hasActiveModelDownload(_lastModelStatusData)) {
      refreshModelManagerStatus(false);
    }
  }
}

async function openModelManagerModal() {
  if (typeof openUpdateModal === 'function') {
    openUpdateModal('models');
  } else {
    switchUpdateCenterTab('models', false);
  }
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
  const ok = await showAppConfirm(
    `确定删除本地模型「${modelName}」以释放磁盘空间吗？\n之后随时可以重新下载。`,
    { confirmText: '删除模型', danger: true }
  );
  if (!ok) return;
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

(function initModelStatusWarmup() {
  const run = () => setTimeout(() => { refreshModelManagerStatus(true); }, 1200);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
})();

// ================= Cross-Platform Interactive Spotlight Onboarding (macOS & Windows) =================
let _onboardingStepIdx = -1;
let _onboardingActive = false;
let _onboardingWelcomeOpen = false;

function _isOnboardingActive() {
  return _onboardingActive;
}

function _isOnboardingWelcomeOpen() {
  return _onboardingWelcomeOpen;
}

function _renderOnboardingWelcomeCopy() {
  const isEn = window.SceneI18n && typeof window.SceneI18n.getLang === 'function' && window.SceneI18n.getLang() === 'en';
  const copy = isEn ? {
    eyebrow: 'SceneGIF · Local AI Storyboard & Script Studio',
    title: 'Welcome to SceneGIF',
    lead: 'Break down viral short videos into reusable GIF storyboards, clean voiceover scripts, and structured AI tags — 100% locally and offline.',
    p1t: 'Smart Scene Cuts & GIFs',
    p1d: 'Accurately detects true scene changes and exports crisp GIFs & HD keyframes in batches.',
    p2t: 'Local Multimodal AI Tagging',
    p2d: 'Tags both visuals and script, while fusing OCR subtitles to auto-correct speech typos.',
    p3t: 'Full-Window Workbench & Multi-Sheet Export',
    p3d: 'Watch the full video with synced rhythm track beside storyboards, and export scripts or multi-sheet Excel.',
    start: 'Start Quick Tour',
    skip: 'Enter Workspace',
    foot: '100% offline local engine · Consistent on macOS & Windows · Click "?" anytime to replay'
  } : {
    eyebrow: 'SceneGIF · 本地 AI 视频分镜与脚本工作室',
    title: '欢迎使用 SceneGIF',
    lead: '把爆款短视频一键拆解为可复用的分镜动图、精准口播脚本与多维度结构标签，全程本地离线处理。',
    p1t: '智能切镜与动图提取',
    p1d: '精准识别画面切换点，批量生成高清 GIF 与关键静帧',
    p2t: '本地多模态 AI 打标与纠错',
    p2d: '画面 + 台词双维度打标，自动融合字幕校对口播错字',
    p3t: '全画幅拉片与多表导出',
    p3d: '左大屏视频同步节奏轨拉片，一键导出脚本总表与多分镜子表',
    start: '开始快速引导',
    skip: '直接进入软件',
    foot: '纯本地离线运行 · 数据仅保存在本机 · 随时可点左下角「?」重看引导'
  };
  const setText = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  };
  setText('obWelcomeEyebrow', copy.eyebrow);
  setText('obWelcomeTitle', copy.title);
  setText('obWelcomeLead', copy.lead);
  setText('obPillarTitle1', copy.p1t);
  setText('obPillarDesc1', copy.p1d);
  setText('obPillarTitle2', copy.p2t);
  setText('obPillarDesc2', copy.p2d);
  setText('obPillarTitle3', copy.p3t);
  setText('obPillarDesc3', copy.p3d);
  setText('obWelcomeStartText', copy.start);
  setText('obWelcomeSkipBtn', copy.skip);
  setText('obWelcomeFootnote', copy.foot);
}

const _ONBOARDING_STEPS = [
  {
    selector: '#dropzone',
    placement: 'bottom',
    pad: 6,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    zh: {
      title: '拖入本地视频，一键智能切镜',
      desc: '将 MP4 / MOV / MKV 拖入此处或点击选择（支持批量）。软件会自动按真实画面切换拆解分镜、导出高清动图与关键帧，并用本地 AI 自动打标。',
      tip: '纯本地离线分析，视频素材不会上传到任何云端服务器。'
    },
    en: {
      title: 'Drop Videos for Smart Scene Splitting',
      desc: 'Drag and drop MP4, MOV, or MKV files here (batch supported). SceneGIF detects true scene cuts, exports GIFs and keyframes, and runs local AI tagging.',
      tip: '100% local & offline processing — your videos never leave your computer.'
    }
  },
  {
    selector: '#urlImportCard',
    placement: 'bottom',
    pad: 6,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>',
    zh: {
      title: '粘贴短视频链接，无水印直达队列',
      desc: '直接粘贴抖音、小红书、B站分享口令或 MP4 直链（支持多行批量粘贴），一键无水印解析下载并自动加入拆解队列。',
      tip: '搭配内置 Chrome / Edge 浏览器插件，刷到爆款也可一键推送到软件。'
    },
    en: {
      title: 'Paste Links for Watermark-Free Import',
      desc: 'Paste Douyin, Xiaohongshu, Bilibili share links or direct MP4 URLs (multi-line batch supported) to download and queue automatically.',
      tip: 'Pair with the built-in Chrome/Edge extension for one-click video push.'
    }
  },
  {
    selector: '#extractorSettingsSection',
    placement: 'right',
    pad: 6,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>',
    zh: {
      title: '三组清晰参数，按需一键调节',
      desc: '左侧依次配置「动图 GIF 画质帧率」「AI 识别与打标（口播提取 / 画面智能打标）」与「导出与下载目录」。调好后在右侧视频卡片点「立即拆解」即可。',
      tip: '关闭「画面智能打标」可跳过视觉模型进一步提速；需要时随时可对已拆解视频一键重打标。'
    },
    en: {
      title: 'Three Clean Parameter Groups',
      desc: 'Configure GIF resolution & FPS, AI speech & visual tagging toggles, and export/download folders here, then click Extract directly on any video card.',
      tip: 'Turn off Visual Auto-Tagging for even faster splits; you can always batch re-tag later.'
    }
  },
  {
    selector: '#sidebarExtGuideCard',
    placement: 'right',
    pad: 5,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19.439 7.85c-.049.322.059.648.289.878l1.568 1.568c.47.47.706 1.087.706 1.704s-.235 1.233-.706 1.704l-1.611 1.611a.98.98 0 0 1-.837.276c-.47-.07-.802-.48-.968-.925a2.501 2.501 0 1 0-3.214 3.214c.446.166.855.497.925.968a.979.979 0 0 1-.276.837l-1.61 1.61a2.404 2.404 0 0 1-1.705.707 2.402 2.402 0 0 1-1.704-.706l-1.568-1.568a1.026 1.026 0 0 0-.877-.29c-.493.074-.84.504-1.02.968a2.5 2.5 0 1 1-3.237-3.237c.464-.18.894-.527.967-1.02a1.026 1.026 0 0 0-.289-.877l-1.568-1.568A2.402 2.402 0 0 1 1.998 12c0-.617.236-1.234.706-1.704L4.23 8.77c.24-.24.581-.353.917-.303.515.077.877.528 1.073 1.01a2.5 2.5 0 1 0 3.259-3.259c-.482-.196-.933-.558-1.01-1.073-.05-.336.062-.676.303-.917l1.525-1.525A2.402 2.402 0 0 1 12 1.998c.617 0 1.234.236 1.704.706l1.568 1.568c.23.23.556.338.877.29.493-.074.84-.504 1.02-.968a2.5 2.5 0 1 1 3.237 3.237c-.464.18-.894.527-.967 1.02Z"/></svg>',
    zh: {
      title: '内置浏览器插件，刷爆款一键下载',
      desc: '点击这里即可打开 3 步安装引导（支持 Chrome / Edge）。装好后在抖音、小红书、巨量创意、蝉妈妈等网页可直接一键无水印下载或推送拆解，并自动采集赞评藏转数据。',
      tip: '支持软件热更新自动同步，30 秒即可完成安装。'
    },
    en: {
      title: 'Companion Browser Extension (Chrome / Edge)',
      desc: 'Click here for the 3-step visual setup guide. Download watermark-free videos & engagement stats with one click on Douyin, Xiaohongshu, TikTok, and more.',
      tip: 'Stays synced automatically with every hot update.'
    }
  },
  {
    selector: '#history-container .home-lib-header',
    placement: 'top',
    pad: 8,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M9 21V9"/></svg>',
    zh: {
      title: '统一视频素材库、工作台与多表导出',
      desc: '拆解完成的视频与插件下载的原片都会以封面卡片整齐汇聚在此，悬停即可原声预览；待拆解原片支持一键开始拆解，已拆解视频点击即进工作台，也可点「脚本导出」导出完整脚本表或多子表分镜 Excel。',
      tip: '支持按「全部 / 已拆解 / 待拆解」切换筛选，并支持按视频名、博主、口播台词或 AI 标签搜索。'
    },
    en: {
      title: 'Unified Video Library, Workbench & Multi-Sheet Export',
      desc: 'Both downloaded originals and analyzed videos appear here as hover-playable video cards. Extract pending videos in place, open analyzed ones in the Workbench, or export full scripts and multi-sheet storyboards to Excel.',
      tip: 'Filter by All / Analyzed / Pending or search by title, creator, transcript, or AI tags.'
    }
  },
  {
    selector: '#navFavorites',
    placement: 'right',
    pad: 5,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>',
    zh: {
      title: '爆款灵感库，沉淀高转化镜头',
      desc: '在分镜工作台看到好钩子、好痛点画面或精彩表达时，一键收藏即可存入「爆款灵感库」；支持按标签词库分类筛选，并可一键导出 Excel 灵感表或纯文案集。',
      tip: '收藏的镜头会独立沉淀素材片段与动图，随时复盘调用不怕原片丢失。'
    },
    en: {
      title: 'Inspiration Library for Standout Shots',
      desc: 'Bookmark winning hooks, pain points, or visual demonstrations directly from the workbench. Filter by tags and export curated Excel inspiration sheets or clean copy decks.',
      tip: 'Bookmarked shots keep their own media clips and GIFs independently.'
    }
  },
  {
    selector: '#sidebarThemeFooter',
    placement: 'right',
    pad: 5,
    icon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 16h5v5"/></svg>',
    zh: {
      title: '热更新、本地模型管理与外观切换',
      desc: '点击左下角版本号可在线增量热更新或下载管理本地 AI 模型；右侧依次可切换浅色/深色主题、中英文界面，以及随时点「?」重看本引导。',
      tip: '提示：按键盘 ← / → 方向键或回车即可快速切换引导步骤。'
    },
    en: {
      title: 'Updates, Local AI Models & Preferences',
      desc: 'Click the version pill for hot updates and local AI model downloads. Switch Light/Dark theme, toggle language, or click "?" anytime to replay this guide.',
      tip: 'Tip: Use Left / Right arrow keys or Enter to step through this tour.'
    }
  }
];

function _positionOnboardingStep(idx, instant = false) {
  const overlay = document.getElementById('onboardingOverlay');
  const spotlight = document.getElementById('onboardingSpotlight');
  const popover = document.getElementById('onboardingPopover');
  if (!overlay || !spotlight || !popover) return;
  const step = _ONBOARDING_STEPS[idx];
  if (!step) return;

  const target = document.querySelector(step.selector);
  if (!target) return;

  try {
    target.scrollIntoView({ behavior: 'instant', block: 'nearest', inline: 'nearest' });
  } catch (e) {}

  const rect = target.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = Number(step.pad || 6);

  // Clamp spotlight rect cleanly inside viewport
  const sLeft = Math.max(4, Math.round(rect.left - pad));
  const sTop = Math.max(4, Math.round(rect.top - pad));
  const sRight = Math.min(vw - 4, Math.round(rect.right + pad));
  const sBottom = Math.min(vh - 4, Math.round(rect.bottom + pad));
  const sWidth = Math.max(24, sRight - sLeft);
  const sHeight = Math.max(24, sBottom - sTop);

  // Measure popover after text has been rendered
  const popRect = popover.getBoundingClientRect();
  const popW = Math.min(336, vw - 24);
  const popH = Math.max(150, Math.round(popRect.height || 200));
  const gap = 14;
  const margin = 12;

  let pLeft = sLeft;
  let pTop = sBottom + gap;

  const canPlaceRight = (sRight + gap + popW + margin) <= vw;
  const canPlaceBottom = (sBottom + gap + popH + margin) <= vh;
  const canPlaceTop = (sTop - gap - popH - margin) >= 0;
  const canPlaceLeft = (sLeft - gap - popW - margin) >= 0;

  if (step.placement === 'right' && canPlaceRight) {
    pLeft = sRight + gap;
    pTop = sTop + Math.min(24, Math.max(0, (sHeight - popH) / 2));
  } else if (step.placement === 'bottom' && canPlaceBottom) {
    pLeft = sLeft + (sWidth - popW) / 2;
    pTop = sBottom + gap;
  } else if (step.placement === 'top' && canPlaceTop) {
    pLeft = sLeft + (sWidth - popW) / 2;
    pTop = sTop - gap - popH;
  } else if (canPlaceRight) {
    pLeft = sRight + gap;
    pTop = sTop;
  } else if (canPlaceBottom) {
    pLeft = sLeft + (sWidth - popW) / 2;
    pTop = sBottom + gap;
  } else if (canPlaceTop) {
    pLeft = sLeft + (sWidth - popW) / 2;
    pTop = sTop - gap - popH;
  } else if (canPlaceLeft) {
    pLeft = sLeft - gap - popW;
    pTop = sTop;
  } else {
    pLeft = (vw - popW) / 2;
    pTop = (vh - popH) / 2;
  }

  // Final strict viewport clamping so card never clips on 720p Windows laptops or narrow windows
  pLeft = Math.round(Math.max(margin, Math.min(vw - popW - margin, pLeft)));
  pTop = Math.round(Math.max(margin, Math.min(vh - popH - margin, pTop)));

  const computedRadius = (() => {
    try {
      const br = parseFloat(window.getComputedStyle(target).borderRadius || '10');
      return Number.isFinite(br) && br > 0 ? Math.min(18, Math.round(br + 3)) : 10;
    } catch (e) {
      return 10;
    }
  })();

  if (instant) {
    spotlight.classList.add('no-anim');
    popover.classList.add('no-anim');
  }
  spotlight.style.width = `${sWidth}px`;
  spotlight.style.height = `${sHeight}px`;
  spotlight.style.borderRadius = `${computedRadius}px`;
  spotlight.style.transform = `translate3d(${sLeft}px, ${sTop}px, 0)`;
  popover.style.transform = `translate3d(${pLeft}px, ${pTop}px, 0)`;

  if (instant) {
    void spotlight.offsetWidth;
    spotlight.classList.remove('no-anim');
    popover.classList.remove('no-anim');
  }
}

function _renderOnboardingStep(idx, instant = false) {
  const step = _ONBOARDING_STEPS[idx];
  if (!step) return;
  const isEn = window.SceneI18n && typeof window.SceneI18n.getLang === 'function' && window.SceneI18n.getLang() === 'en';
  const copy = isEn ? step.en : step.zh;
  const total = _ONBOARDING_STEPS.length;

  const iconEl = document.getElementById('onboardingStepIcon');
  const badgeEl = document.getElementById('onboardingStepBadge');
  const titleEl = document.getElementById('onboardingTitle');
  const descEl = document.getElementById('onboardingDesc');
  const tipEl = document.getElementById('onboardingTip');
  const dotsEl = document.getElementById('onboardingDots');
  const skipBtn = document.getElementById('onboardingSkipBtn');
  const prevBtn = document.getElementById('onboardingPrevBtn');
  const nextBtn = document.getElementById('onboardingNextBtn');

  if (iconEl) iconEl.innerHTML = step.icon;
  if (badgeEl) badgeEl.textContent = isEn ? `Step ${idx + 1} / ${total}` : `步骤 ${idx + 1} / ${total}`;
  if (titleEl) titleEl.textContent = copy.title;
  if (descEl) descEl.textContent = copy.desc;
  if (tipEl) {
    if (copy.tip) {
      tipEl.textContent = copy.tip;
      tipEl.style.display = 'block';
    } else {
      tipEl.style.display = 'none';
    }
  }
  if (skipBtn) skipBtn.textContent = isEn ? 'Skip' : '跳过';
  if (prevBtn) {
    prevBtn.textContent = isEn ? 'Back' : '上一步';
    prevBtn.style.display = idx > 0 ? 'inline-flex' : 'none';
  }
  if (nextBtn) {
    nextBtn.textContent = idx >= total - 1
      ? (isEn ? 'Get Started' : '开始使用')
      : (isEn ? 'Next' : '下一步');
  }
  if (dotsEl) {
    dotsEl.innerHTML = _ONBOARDING_STEPS.map((_, di) => (
      `<button type="button" class="onboarding-dot${di === idx ? ' is-active' : ''}" aria-label="${di + 1}" onclick="jumpOnboardingStep(${di})"></button>`
    )).join('');
  }

  _positionOnboardingStep(idx, instant);
}

function jumpOnboardingStep(idx) {
  if (!_onboardingActive) return;
  if (idx < 0 || idx >= _ONBOARDING_STEPS.length || idx === _onboardingStepIdx) return;
  _onboardingStepIdx = idx;
  _renderOnboardingStep(_onboardingStepIdx, false);
}

function stepOnboardingTour(delta) {
  if (!_onboardingActive) return;
  const next = _onboardingStepIdx + delta;
  if (next < 0) return;
  if (next >= _ONBOARDING_STEPS.length) {
    finishOnboardingTour(true);
    return;
  }
  _onboardingStepIdx = next;
  _renderOnboardingStep(_onboardingStepIdx, false);
}

function beginSpotlightFromWelcome() {
  const welcome = document.getElementById('onboardingWelcome');
  const overlay = document.getElementById('onboardingOverlay');
  _onboardingWelcomeOpen = false;
  if (welcome) {
    welcome.classList.add('is-closing');
    setTimeout(() => {
      if (!_onboardingWelcomeOpen) {
        welcome.classList.remove('is-visible', 'is-closing');
        welcome.style.display = 'none';
      }
    }, 430);
  }
  if (!overlay) return;
  if (_currentViewName !== 'extractor' && typeof switchView === 'function') {
    switchView('extractor', { animate: false });
  }
  _onboardingActive = true;
  _onboardingStepIdx = 0;
  overlay.style.display = 'block';
  _renderOnboardingStep(0, true);
  setTimeout(() => {
    if (_onboardingActive) {
      overlay.classList.add('is-visible');
      _positionOnboardingStep(_onboardingStepIdx, true);
    }
  }, 160);
}

function startOnboardingTour(manual = true) {
  const welcome = document.getElementById('onboardingWelcome');
  const overlay = document.getElementById('onboardingOverlay');
  if (typeof closeUpdateModal === 'function') closeUpdateModal();
  if (_currentViewName !== 'extractor' && typeof switchView === 'function') {
    switchView('extractor', { animate: false });
  }
  if (overlay) {
    overlay.classList.remove('is-visible');
    overlay.style.display = 'none';
  }
  _onboardingActive = false;
  _onboardingStepIdx = -1;

  if (welcome) {
    _renderOnboardingWelcomeCopy();
    _onboardingWelcomeOpen = true;
    welcome.classList.remove('is-visible', 'is-closing');
    welcome.style.display = 'flex';
    void welcome.offsetWidth;
    requestAnimationFrame(() => {
      if (_onboardingWelcomeOpen) welcome.classList.add('is-visible');
    });
    return;
  }
  beginSpotlightFromWelcome();
}

function finishOnboardingTour(markDone = true) {
  const welcome = document.getElementById('onboardingWelcome');
  const overlay = document.getElementById('onboardingOverlay');
  _onboardingWelcomeOpen = false;
  _onboardingActive = false;
  _onboardingStepIdx = -1;
  if (markDone && !_onboardingDone) {
    _onboardingDone = true;
    try { localStorage.setItem(ONBOARDING_STORAGE_KEY, '1'); } catch (e) {}
    if (typeof savePreferences === 'function') savePreferences();
  }
  if (welcome && welcome.style.display !== 'none') {
    welcome.classList.add('is-closing');
    setTimeout(() => {
      if (!_onboardingWelcomeOpen) {
        welcome.classList.remove('is-visible', 'is-closing');
        welcome.style.display = 'none';
      }
    }, 430);
  }
  if (overlay && overlay.style.display !== 'none') {
    overlay.classList.remove('is-visible');
    setTimeout(() => {
      if (!_onboardingActive) overlay.style.display = 'none';
    }, 360);
  }
  if (_pendingAutoOpenModelGuide) {
    _pendingAutoOpenModelGuide = false;
    const d = _lastModelStatusData;
    let alreadyShown = false;
    try { alreadyShown = sessionStorage.getItem(MODEL_FIRST_RUN_SESSION_KEY) === '1'; } catch (e) {}
    if (!alreadyShown && d && Number(d.missing_recommended || 0) > 0 && !_hasActiveModelDownload(d)) {
      try { sessionStorage.setItem(MODEL_FIRST_RUN_SESSION_KEY, '1'); } catch (e) {}
      setTimeout(() => {
        if (!_onboardingWelcomeOpen && !_onboardingActive && typeof openUpdateModal === 'function') {
          openUpdateModal('models');
        }
      }, 480);
    }
  }
}

window.addEventListener('resize', () => {
  if (_onboardingActive && _onboardingStepIdx >= 0) {
    _positionOnboardingStep(_onboardingStepIdx, true);
  }
  if (_currentViewName === 'workbench' && typeof _updateWorkbenchTimelineVisual === 'function') {
    const v = typeof _getWbFullPlayerEl === 'function' ? _getWbFullPlayerEl() : null;
    _updateWorkbenchTimelineVisual(v ? (v.currentTime || 0) : 0, false);
  }
});

// =========================================================================
// Downloads Inbox (素材下载箱 — Live Local Disk Sync)
// =========================================================================
let _dlRawItems = [];
let _dlDirPath = '';
let _dlFilter = 'all';
let _dlViewMode = 'grid';
const DL_SORT_ORDER_KEY = 'scenegif_dl_sort_order';
let _dlSortOrder = (() => {
  try {
    return localStorage.getItem(DL_SORT_ORDER_KEY) === 'asc' ? 'asc' : 'desc';
  } catch (e) {
    return 'desc';
  }
})();
let _dlSelectedIds = new Set();
let _dlHoverVideoEl = null;
let _dlHoverHostEl = null;
let _dlHoverDelayTimer = null;
let _dlScrollResumeTimer = null;
let _dlIsScrolling = false;
let _lastHomeGridRenderSig = '';
const HOME_HOVER_VIDEO_PAUSED_KEY = 'scenegif_home_hover_video_paused';
let _homeHoverVideoPaused = (() => {
  try {
    return localStorage.getItem(HOME_HOVER_VIDEO_PAUSED_KEY) === '1';
  } catch (e) {
    return false;
  }
})();

function _syncHomeHoverPreviewToggleBtn() {
  const btn = document.getElementById('dlHoverPreviewToggleBtn');
  if (!btn) return;
  const isPlaying = !_homeHoverVideoPaused;
  btn.classList.toggle('is-on', isPlaying);
  const playIcon = btn.querySelector('.preview-icon-play');
  const pauseIcon = btn.querySelector('.preview-icon-pause');
  const label = btn.querySelector('.preview-toggle-text');
  if (playIcon) playIcon.style.display = isPlaying ? '' : 'none';
  if (pauseIcon) pauseIcon.style.display = isPlaying ? 'none' : '';
  if (label) label.textContent = isPlaying ? '播放' : '暂停';
  btn.title = isPlaying
    ? '当前：悬停卡片自动播放视频（点击暂停，滚动更流畅）'
    : '当前：已暂停悬停播放视频（点击恢复播放）';
}

function toggleHomeHoverVideoPreview() {
  _homeHoverVideoPaused = !_homeHoverVideoPaused;
  try {
    localStorage.setItem(HOME_HOVER_VIDEO_PAUSED_KEY, _homeHoverVideoPaused ? '1' : '0');
  } catch (e) {}
  if (_homeHoverVideoPaused) {
    stopDownloadsHoverVideo(true);
  }
  _syncHomeHoverPreviewToggleBtn();
  showToast(_homeHoverVideoPaused ? '已暂停悬停播放视频' : '已开启悬停播放视频');
}

_syncHomeHoverPreviewToggleBtn();

// Scroll-aware smoothness guard: cancel pending/active hover video & skip card hover repaints while scrolling
if (viewExtractor) {
  viewExtractor.addEventListener('scroll', () => {
    if (_dlHoverDelayTimer) {
      clearTimeout(_dlHoverDelayTimer);
      _dlHoverDelayTimer = null;
    }
    if (_dlHoverHostEl) {
      stopDownloadsHoverVideo(false);
    }
    if (!_dlIsScrolling) {
      _dlIsScrolling = true;
      const g = document.getElementById('dlCardGrid');
      if (g) g.classList.add('is-scrolling');
    }
    if (_dlScrollResumeTimer) clearTimeout(_dlScrollResumeTimer);
    _dlScrollResumeTimer = setTimeout(() => {
      _dlScrollResumeTimer = null;
      _dlIsScrolling = false;
      const g = document.getElementById('dlCardGrid');
      if (g) g.classList.remove('is-scrolling');
    }, 140);
  }, { passive: true });
}
// In-place background extraction state keyed by absolute file_path
const _dlExtractStates = new Map();
const _dlExtractQueue = [];
let _dlExtractWorkerBusy = false;

function _dlFormatSize(bytes) {
  const n = Number(bytes) || 0;
  if (n <= 0) return '';
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function _dlFormatDur(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  if (!s) return '';
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

function _dlPlatformLabel(p) {
  if (p === 'douyin') return '抖音';
  if (p === 'xhs') return '小红书';
  if (p === 'tiktok') return 'TikTok';
  if (p === 'bilibili') return 'B站';
  if (p === 'oceanengine') return '巨量创意';
  if (p === 'chanmama') return '蝉妈妈';
  if (p === 'web') return '网页插件';
  return '本地素材';
}

function _getEffectiveDownloadItems() {
  return Array.isArray(_dlRawItems) ? _dlRawItems : [];
}

function stopDownloadsHoverVideo(releaseSrc = false) {
  if (_dlHoverDelayTimer) {
    clearTimeout(_dlHoverDelayTimer);
    _dlHoverDelayTimer = null;
  }
  if (_dlHoverVideoEl) {
    try { _dlHoverVideoEl.pause(); } catch (e) {}
    if (releaseSrc) {
      try {
        _dlHoverVideoEl.removeAttribute('src');
        _dlHoverVideoEl.dataset.srcUrl = '';
        _dlHoverVideoEl.load();
      } catch (e) {}
    }
    _dlHoverVideoEl.classList.remove('is-ready');
    if (_dlHoverVideoEl.parentNode) _dlHoverVideoEl.parentNode.removeChild(_dlHoverVideoEl);
  }
  _dlHoverHostEl = null;
}

function handleDownloadCardHover(hostEl, filePath, isEnter) {
  if (!isEnter) {
    if (_dlHoverDelayTimer) {
      clearTimeout(_dlHoverDelayTimer);
      _dlHoverDelayTimer = null;
    }
    if (_dlHoverHostEl === hostEl) stopDownloadsHoverVideo();
    return;
  }
  if (_homeHoverVideoPaused || _dlIsScrolling || !hostEl || !filePath) return;
  if (_dlHoverDelayTimer) {
    clearTimeout(_dlHoverDelayTimer);
    _dlHoverDelayTimer = null;
  }
  _dlHoverDelayTimer = setTimeout(() => {
    _dlHoverDelayTimer = null;
    if (_homeHoverVideoPaused || _dlIsScrolling || !hostEl.isConnected) return;
    stopDownloadsHoverVideo(false);
    if (!_dlHoverVideoEl) {
      _dlHoverVideoEl = document.createElement('video');
      _dlHoverVideoEl.className = 'dl-card-hover-video';
      _dlHoverVideoEl.playsInline = true;
      _dlHoverVideoEl.loop = true;
      _dlHoverVideoEl.preload = 'metadata';
    }
    const url = `/api/media?path=${encodeURIComponent(filePath)}`;
    _dlHoverHostEl = hostEl;
    // Home video wall hover playback always uses unmuted audio independently of Workbench mute state
    _dlHoverVideoEl.muted = false;
    _dlHoverVideoEl.classList.remove('is-ready');
    if (_dlHoverVideoEl.dataset.srcUrl !== url) {
      _dlHoverVideoEl.dataset.srcUrl = url;
      _dlHoverVideoEl.src = url;
    }
    hostEl.appendChild(_dlHoverVideoEl);
    const showWhenReady = () => {
      if (_dlHoverHostEl === hostEl && _dlHoverVideoEl && !_homeHoverVideoPaused) {
        _dlHoverVideoEl.classList.add('is-ready');
      }
    };
    _dlHoverVideoEl.onplaying = showWhenReady;
    _dlHoverVideoEl.onloadeddata = showWhenReady;
    try { _dlHoverVideoEl.currentTime = 0; } catch (e) {}
    _dlHoverVideoEl.play().catch(() => {
      if (_dlHoverVideoEl && !_homeHoverVideoPaused) {
        _dlHoverVideoEl.muted = true;
        _dlHoverVideoEl.play().catch(() => {});
      }
    });
  }, 180);
}

function handleDownloadPosterMeta(videoEl, itemId) {
  if (!videoEl || !Number.isFinite(videoEl.duration) || videoEl.duration <= 0) return;
  const durStr = _dlFormatDur(videoEl.duration);
  const badge = document.getElementById(`dl-dur-${itemId}`);
  if (badge && durStr && !badge.dataset.hasDur) {
    badge.dataset.hasDur = '1';
    const cur = badge.textContent.trim();
    badge.textContent = cur ? `${durStr} · ${cur}` : durStr;
  }
}

async function loadDownloadsBox(silent = false) {
  try {
    const resp = await fetch('/api/downloads/list');
    if (!resp.ok) return;
    const data = await resp.json();
    _dlRawItems = Array.isArray(data.items) ? data.items : [];
    _dlDirPath = data.downloads_dir || '';
    const dirEl = document.getElementById('dlDirPathDisplay');
    if (dirEl) {
      dirEl.textContent = _dlDirPath || '默认下载目录';
      dirEl.title = _dlDirPath || '';
    }
    _updateDownloadsBadges();
    if (_currentViewName === 'extractor') {
      renderUnifiedHomeLibrary();
    }
  } catch (e) {
    if (!silent) console.warn('loadDownloadsBox failed:', e);
  }
}

function _normPathKey(p) {
  if (!p) return '';
  return String(p).trim().replace(/\\/g, '/').toLowerCase();
}

function _normVideoStemKey(name) {
  if (!name) return '';
  return String(name)
    .replace(/^.*[\\/]/, '')
    .replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '')
    .trim()
    .toLowerCase()
    .replace(/[._…\s]+$/g, '');
}

function _formatShortDateTime(isoOrStr) {
  if (!isoOrStr) return '';
  const raw = String(isoOrStr).trim();
  if (/^\d{2}-\d{2}\s+\d{2}:\d{2}/.test(raw)) return raw;
  try {
    const norm = /^\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}/.test(raw)
      ? raw.replace(/\//g, '-').replace(/\s+/, 'T')
      : raw;
    const dt = new Date(norm);
    if (!Number.isNaN(dt.getTime())) {
      const mo = String(dt.getMonth() + 1).padStart(2, '0');
      const dy = String(dt.getDate()).padStart(2, '0');
      const hh = String(dt.getHours()).padStart(2, '0');
      const mm = String(dt.getMinutes()).padStart(2, '0');
      return `${mo}-${dy} ${hh}:${mm}`;
    }
  } catch (e) {}
  return '';
}

function _parseSortTs(isoOrMtime) {
  if (typeof isoOrMtime === 'number' && Number.isFinite(isoOrMtime)) {
    if (isoOrMtime <= 0) return 0;
    return isoOrMtime > 1e12 ? isoOrMtime : isoOrMtime * 1000;
  }
  if (!isoOrMtime) return 0;
  const raw = String(isoOrMtime).trim();
  if (!raw) return 0;
  // Numeric timestamp string
  if (/^\d+(?:\.\d+)?$/.test(raw)) {
    const n = Number(raw);
    return n > 1e12 ? n : n * 1000;
  }
  // Ignore yearless MM-DD HH:MM display strings so WebView2 never parses them as year 2001
  if (/^\d{2}-\d{2}\s+\d{2}:\d{2}$/.test(raw)) return 0;
  const norm = /^\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}/.test(raw)
    ? raw.replace(/\//g, '-').replace(/\s+/, 'T')
    : raw.replace(/\//g, '-');
  const t = Date.parse(norm);
  return Number.isFinite(t) ? t : 0;
}

function _findExtractStateEntry(extractKey, filePath = '') {
  if (extractKey && _dlExtractStates.has(extractKey)) {
    return { key: extractKey, state: _dlExtractStates.get(extractKey) };
  }
  const nk = _normPathKey(extractKey);
  const np = _normPathKey(filePath);
  for (const [k, st] of _dlExtractStates.entries()) {
    const kNorm = _normPathKey(k);
    const sNorm = _normPathKey(st && st.file_path);
    if ((nk && (kNorm === nk || sNorm === nk)) || (np && (kNorm === np || sNorm === np))) {
      return { key: k, state: st };
    }
  }
  return null;
}

function _getUnifiedVideoLibraryItems() {
  const dlItems = _getEffectiveDownloadItems();
  const dlByJobId = new Map();
  const seenDownloadingIds = new Set();
  const seenExtractKeys = new Set();
  const seenFilePaths = new Set();
  const analyzedStems = new Set();
  const combined = [];

  for (const job of (historyJobsCache || [])) {
    if (job && job.video_filename) {
      const st = _normVideoStemKey(job.video_filename);
      if (st) analyzedStems.add(st);
    }
  }

  // 1. Live in-memory downloading cards (extension push / URL import / local upload)
  for (const [id, liveIt] of _extLiveDownloadingMap.entries()) {
    seenDownloadingIds.add(id);
    combined.push(Object.assign({}, liveIt, {
      id,
      _extractKey: '',
      playable_path: '',
      _sortTs: _parseSortTs(liveIt.mtime) || Date.now(),
    }));
  }

  // 2. Items from /api/downloads/list (active download_only, pending disk videos, analyzed links, image sets)
  for (const it of dlItems) {
    if (!it) continue;
    const normFp = _normPathKey(it.file_path);
    if (it.status === 'downloading') {
      if (seenDownloadingIds.has(it.id)) continue;
      seenDownloadingIds.add(it.id);
      combined.push(Object.assign({}, it, {
        _extractKey: '',
        playable_path: '',
        _sortTs: _parseSortTs(it.mtime) || Date.now(),
      }));
    } else if (it.kind === 'images') {
      if (normFp) seenFilePaths.add(normFp);
      combined.push(Object.assign({}, it, {
        _extractKey: '',
        playable_path: '',
        _sortTs: _parseSortTs(it.mtime),
      }));
    } else if (it.status === 'analyzed' && it.job_id) {
      if (!dlByJobId.has(it.job_id)) dlByJobId.set(it.job_id, it);
      if (normFp) seenFilePaths.add(normFp);
    } else {
      const rawKey = it.file_path || it.id;
      const matchedEx = _findExtractStateEntry(rawKey, it.file_path);
      const exKey = matchedEx ? matchedEx.key : rawKey;
      const exState = matchedEx ? matchedEx.state : null;
      if (exState) seenExtractKeys.add(exKey);
      if (normFp) seenFilePaths.add(normFp);
      combined.push(Object.assign({}, it, {
        status: 'pending',
        _extractKey: exKey,
        playable_path: it.file_path || '',
        _sortTs: _parseSortTs(it.mtime) || (exState && exState.startedAt) || 0,
      }));
    }
  }

  // 3. Staged local drops / URL imports awaiting extraction (deduped against disk downloads & analyzed jobs)
  for (const [rawExKey, stg] of _stagedUploadCards.entries()) {
    const normFp = _normPathKey(stg.file_path);
    const matchedEx = _findExtractStateEntry(rawExKey, stg.file_path);
    const exKey = matchedEx ? matchedEx.key : rawExKey;
    const exState = matchedEx ? matchedEx.state : null;
    if (normFp && seenFilePaths.has(normFp)) continue;
    const stgStem = _normVideoStemKey(stg.filename || stg.title);
    if (!exState && stgStem && analyzedStems.has(stgStem)) continue;
    if (exState) seenExtractKeys.add(exKey);
    if (normFp) seenFilePaths.add(normFp);
    combined.push(Object.assign({}, stg, {
      _extractKey: exKey,
      _sortTs: _parseSortTs(stg.mtime) || (exState && exState.startedAt) || 0,
    }));
  }

  // 4. Standalone in-place extracting cards (ALWAYS show active extracting/queued cards,
  //    even if a previous analyzed copy of the same file already existed in Downloads)
  for (const [exKey, exState] of _dlExtractStates.entries()) {
    if (seenExtractKeys.has(exKey)) continue;
    seenExtractKeys.add(exKey);
    const exTs = exState.startedAt || Date.now();
    combined.push({
      id: `ex_${exKey}`,
      _extractKey: exKey,
      kind: 'video',
      status: 'pending',
      video_id: exState.video_id || '',
      filename: exState.filename || `${exState.title || '视频'}.mp4`,
      title: exState.title || exState.filename || '正在拆解视频',
      file_path: exState.file_path || '',
      playable_path: exState.file_path || '',
      cover_path: '',
      file_size: Number(exState.file_size || 0),
      duration: 0,
      mtime: exTs / 1000,
      created_at: _formatShortDateTime(new Date(exTs).toISOString()),
      platform: exState.platform || 'web',
      source_url: exState.source_url || '',
      author: (exState.social_metrics && exState.social_metrics.author) || '',
      social_metrics: exState.social_metrics || {},
      _sortTs: exTs,
    });
  }

  // 5. All analyzed jobs from SQLite history (merged with matched download metadata)
  const seenJobIds = new Set();
  for (const job of (historyJobsCache || [])) {
    if (!job || !job.job_id || seenJobIds.has(job.job_id)) continue;
    seenJobIds.add(job.job_id);
    const matchedDl = dlByJobId.get(job.job_id) || null;
    const rawName = job.video_filename || (matchedDl && matchedDl.filename) || '视频';
    const cleanTitle = rawName.replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '') || rawName;
    const mergedSm = Object.assign(
      {},
      (matchedDl && matchedDl.social_metrics) || {},
      job.social_metrics || {}
    );
    const playablePath = job.video_path || (matchedDl && matchedDl.file_path) || '';
    const coverPath = job.cover_path || (matchedDl && matchedDl.cover_path) || '';
    const platform = mergedSm.platform || (matchedDl && matchedDl.platform) || 'local';
    const author = mergedSm.author || (matchedDl && matchedDl.author) || '';
    const duration = Number(job.duration || (matchedDl && matchedDl.duration) || 0);
    // Preserve original download/file timestamp so analyzing or refreshing metrics never jumps a video forward
    const dlTs = _parseSortTs(matchedDl && matchedDl.mtime);
    const recTs = _parseSortTs(mergedSm && mergedSm.recorded_at);
    const jobTs = _parseSortTs(job.created_at);
    let stableSortTs = dlTs || jobTs || recTs;
    if (!dlTs && jobTs && recTs && (jobTs - recTs) > 120000) {
      stableSortTs = recTs;
    }
    const displayCreatedAt = (matchedDl && matchedDl.created_at)
      || (stableSortTs ? _formatShortDateTime(new Date(stableSortTs).toISOString()) : '')
      || _formatShortDateTime(job.created_at)
      || '';
    combined.push({
      id: `job_${job.job_id}`,
      _extractKey: '',
      kind: 'video',
      status: 'analyzed',
      job_id: job.job_id,
      filename: rawName,
      title: cleanTitle,
      file_path: (matchedDl && matchedDl.file_path) || playablePath,
      playable_path: playablePath,
      cover_path: coverPath,
      output_dir: job.output_dir || '',
      file_size: (matchedDl && matchedDl.file_size) || 0,
      duration,
      scene_count: Number(job.scene_count || 0),
      created_at: displayCreatedAt,
      search_text: job.search_text || '',
      product_name: job.product_name || '',
      platform,
      author,
      social_metrics: mergedSm,
      _sortTs: stableSortTs,
    });
  }

  // Fallback for analyzed items reported by downloads endpoint before historyJobsCache finishes loading
  for (const [jid, dlIt] of dlByJobId.entries()) {
    if (seenJobIds.has(jid)) continue;
    seenJobIds.add(jid);
    combined.push(Object.assign({}, dlIt, {
      _extractKey: '',
      playable_path: dlIt.file_path || '',
      output_dir: '',
      search_text: '',
      _sortTs: _parseSortTs(dlIt.mtime),
    }));
  }

  // Strictly ordered by original download/file timestamp (desc = newest first, asc = oldest first)
  combined.sort((a, b) => {
    const diff = _dlSortOrder === 'asc'
      ? (a._sortTs || 0) - (b._sortTs || 0)
      : (b._sortTs || 0) - (a._sortTs || 0);
    if (diff !== 0) return diff;
    return String(a.title || '').localeCompare(String(b.title || ''));
  });
  return combined;
}

function _updateDownloadsBadges() {
  const items = _getUnifiedVideoLibraryItems();
  const total = items.length;
  const pending = items.filter(x => x.status === 'pending' || x.status === 'downloading').length;
  const analyzed = items.filter(x => x.status === 'analyzed').length;
  const images = items.filter(x => x.kind === 'images').length;
  const downloading = items.filter(x => x.status === 'downloading').length;
  const extracting = _dlExtractStates.size;
  const activeCount = downloading + extracting;

  if (dlBadge) {
    if (activeCount > 0) {
      dlBadge.style.display = 'inline-flex';
      dlBadge.classList.add('is-busy');
      dlBadge.innerHTML = `<span class="dl-badge-ring"></span><span>${activeCount}</span>`;
      dlBadge.title = extracting > 0 ? `正在拆解 ${extracting} 条素材` : `正在下载 ${downloading} 条素材`;
    } else if (pending > 0) {
      dlBadge.style.display = 'inline-flex';
      dlBadge.classList.remove('is-busy');
      dlBadge.textContent = String(pending);
      dlBadge.title = `${pending} 条待拆解原片`;
    } else {
      dlBadge.classList.remove('is-busy');
      dlBadge.style.display = 'none';
    }
  }

  const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = String(v); };
  setTxt('dlCountAll', total);
  setTxt('dlCountPending', pending);
  setTxt('dlCountAnalyzed', analyzed);
  setTxt('dlCountImages', images);

  const imgFilterBtn = document.getElementById('homeFilterImagesBtn');
  if (imgFilterBtn) {
    imgFilterBtn.style.display = (images > 0 || _dlFilter === 'images') ? 'inline-flex' : 'none';
  }
}

function _getFilteredUnifiedLibraryItems() {
  const all = _getUnifiedVideoLibraryItems();
  const q = (historySearchQuery || '').trim().toLowerCase();
  const isScriptExportMode = historyBatchMode && historySelectionPurpose === 'script_export';
  return all.filter(item => {
    if (isScriptExportMode && item.status !== 'analyzed') return false;
    if (_dlFilter === 'pending' && item.status !== 'pending' && item.status !== 'downloading') return false;
    if (_dlFilter === 'analyzed' && item.status !== 'analyzed') return false;
    if (_dlFilter === 'images' && item.kind !== 'images') return false;
    if (q) {
      const hay = `${item.title || ''} ${item.filename || ''} ${item.author || ''} ${item.search_text || ''} ${item.product_name || ''} ${_dlPlatformLabel(item.platform)}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function _getFilteredDownloadItems() {
  return _getFilteredUnifiedLibraryItems();
}

function setHomeLibraryFilter(filterKey, shouldRender = true) {
  _dlFilter = filterKey || 'all';
  if (historyBatchMode && historySelectionPurpose === 'script_export' && _dlFilter !== 'analyzed') {
    historyBatchMode = false;
    selectedHistoryJobIds.clear();
    _preScriptExportFilter = null;
  }
  document.querySelectorAll('#homeLibFilters .home-filter-pill').forEach(btn => {
    btn.classList.toggle('active', (btn.dataset.homeFilter || 'all') === _dlFilter);
  });
  if (shouldRender) {
    renderUnifiedHomeLibrary();
    updateHistoryBatchUI();
  }
}

function toggleUnifiedItemSelect(kind, idOrJobId) {
  if (kind === 'analyzed') {
    if (selectedHistoryJobIds.has(idOrJobId)) selectedHistoryJobIds.delete(idOrJobId);
    else selectedHistoryJobIds.add(idOrJobId);
  } else {
    if (_dlSelectedIds.has(idOrJobId)) _dlSelectedIds.delete(idOrJobId);
    else _dlSelectedIds.add(idOrJobId);
  }
  renderUnifiedHomeLibrary();
  updateHistoryBatchUI();
}

async function deleteSingleHistoryJobCard(jobId, title, btnEl) {
  if (!jobId) return;
  const confirmed = await showAppConfirm(
    `确定要删除《${title || '此视频'}》的拆解记录与分镜文件吗？\n（已加入爆款灵感库的收藏不受任何影响）`,
    { confirmText: '确定删除', danger: true }
  );
  if (!confirmed) return;
  const card = btnEl ? btnEl.closest('.dl-card, .dl-list-row') : null;
  if (card) {
    card.style.opacity = '0.35';
    card.style.pointerEvents = 'none';
  }
  try {
    const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/delete`, { method: 'POST' });
    if (res.ok) {
      selectedHistoryJobIds.delete(jobId);
      showToast('已删除拆解记录');
      await fetchHistoryJobs();
      loadDownloadsBox(true);
      fetchStorageSummary();
    } else {
      showToast('删除失败，请重试');
      if (card) { card.style.opacity = '1'; card.style.pointerEvents = 'auto'; }
    }
  } catch (err) {
    console.error(err);
    showToast('请求异常，请重试');
    if (card) { card.style.opacity = '1'; card.style.pointerEvents = 'auto'; }
  }
}

async function deleteSinglePendingMediaCard(itemId, exKey, filePath, videoId, title, isImages, btnEl) {
  if (exKey && _dlExtractStates.has(exKey)) {
    showToast('正在拆解中，请稍后再删除');
    return;
  }
  const label = isImages ? '图文集' : '待拆解视频';
  const desc = isImages
    ? `确定要删除图文集《${title || '此素材'}》吗？\n（本地下载目录中的图片文件夹将被一并删除）`
    : `确定要删除待拆解视频《${title || '此视频'}》吗？\n（本地对应的待拆解原片文件将被一并删除）`;
  const confirmed = await showAppConfirm(desc, { confirmText: '确定删除', danger: true });
  if (!confirmed) return;

  stopDownloadsHoverVideo(true);
  const card = btnEl ? btnEl.closest('.dl-card, .dl-list-row') : null;
  if (card) {
    card.style.opacity = '0.35';
    card.style.pointerEvents = 'none';
  }
  try {
    if (filePath || videoId) {
      const res = await fetch('/api/downloads/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          file_paths: filePath ? [filePath] : [],
          video_ids: videoId ? [videoId] : [],
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok || (Array.isArray(data.errors) && data.errors.length > 0 && !(data.deleted > 0))) {
        throw new Error((data.errors && data.errors[0]) || data.detail || '删除失败，请重试');
      }
    }

    if (exKey) _stagedUploadCards.delete(exKey);
    for (const [k, stg] of Array.from(_stagedUploadCards.entries())) {
      if ((itemId && stg.id === itemId) || (filePath && stg.file_path === filePath) || (videoId && stg.video_id === videoId)) {
        _stagedUploadCards.delete(k);
      }
    }
    if (itemId) _dlSelectedIds.delete(itemId);
    if (Array.isArray(_dlRawItems)) {
      _dlRawItems = _dlRawItems.filter(it => (itemId ? it.id !== itemId : true) && (filePath ? it.file_path !== filePath : true));
    }
    if (_stagedUploadCards.size === 0 && resetBtn && !state.isProcessing) {
      resetBtn.style.display = 'none';
    }
    renderUnifiedHomeLibrary();
    updateHistoryBatchUI();
    showToast(`已删除${label}`);
    if (typeof loadDownloadsBox === 'function') loadDownloadsBox(true);
    fetchStorageSummary();
  } catch (err) {
    console.error(err);
    showToast(err.message || '删除失败，请重试');
    if (card) { card.style.opacity = '1'; card.style.pointerEvents = 'auto'; }
  }
}

function _renderDownloadMetricSvg(type) {
  if (type === 'likes') return '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>';
  if (type === 'comments') return '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  if (type === 'shares') return '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><polyline points="16 6 12 2 8 6"/><line x1="12" y1="2" x2="12" y2="15"/></svg>';
  return '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';
}

function renderUnifiedHomeLibrary(highlightJobIds = null, scrollToHistory = false) {
  _updateDownloadsBadges();

  const allItems = _getUnifiedVideoLibraryItems();
  const items = _getFilteredUnifiedLibraryItems();
  const grid = document.getElementById('dlCardGrid');
  const listWrap = document.getElementById('dlListWrap');
  const listBody = document.getElementById('dlListBody');
  const emptyEl = document.getElementById('dlEmptyState');
  const emptyTitle = document.getElementById('homeEmptyTitle');
  const emptyDesc = document.getElementById('homeEmptyDesc');

  if (historyCountTag) {
    if ((historySearchQuery || '').trim() || _dlFilter !== 'all') {
      historyCountTag.textContent = `${items.length} / ${allItems.length} 个`;
    } else {
      historyCountTag.textContent = `${allItems.length} 个视频`;
    }
  }

  updateHistoryBatchUI();

  const isScriptExportMode = historyBatchMode && historySelectionPurpose === 'script_export';
  const hlSig = highlightJobIds ? Array.from(highlightJobIds).sort().join(',') : '';
  const itemsSig = items.map(it => {
    const exKey = it._extractKey || it.file_path || '';
    const exFound = exKey ? _findExtractStateEntry(exKey, it.file_path) : null;
    const ex = exFound ? exFound.state : null;
    const sel = (it.status === 'analyzed' && it.job_id) ? selectedHistoryJobIds.has(it.job_id) : _dlSelectedIds.has(it.id);
    const sm = it.social_metrics || {};
    return `${it.id}|${it.status}|${it.job_id || ''}|${it.scene_count || 0}|${it.title || ''}|${it.cover_path || ''}|${it.created_at || ''}|${Math.round((it._sortTs || 0) / 1000)}|${ex ? `${ex.status}:${ex.cancelling ? 1 : 0}` : ''}|${sel ? 1 : 0}|${sm.likes || ''}:${sm.comments || ''}:${sm.collects || ''}`;
  }).join('~');
  _syncDownloadsSortOrderBtn();
  const nextSig = `${_dlViewMode}#${_dlSortOrder}#${_dlFilter}#${(historySearchQuery || '').trim()}#${historyBatchMode ? 1 : 0}#${isScriptExportMode ? 1 : 0}#${hlSig}#${itemsSig}`;
  if (nextSig === _lastHomeGridRenderSig && !scrollToHistory) {
    return;
  }
  _lastHomeGridRenderSig = nextSig;
  stopDownloadsHoverVideo();

  if (!items.length) {
    if (grid) grid.style.display = 'none';
    if (listWrap) listWrap.style.display = 'none';
    if (emptyEl) emptyEl.style.display = 'flex';
    if (emptyTitle && emptyDesc) {
      if ((historySearchQuery || '').trim()) {
        emptyTitle.textContent = '没有找到匹配的视频';
        emptyDesc.textContent = `未找到包含「${historySearchQuery.trim()}」的视频名、博主、台词或标签。`;
      } else if (_dlFilter === 'pending') {
        emptyTitle.textContent = '暂无待拆解原片';
        emptyDesc.textContent = '用浏览器插件点击「仅下载」，下载的视频会先出现在这里，点卡片「开始拆解」即可直接分析。';
      } else if (_dlFilter === 'analyzed') {
        emptyTitle.textContent = '暂无已拆解视频';
        emptyDesc.textContent = '拖入视频、粘贴链接或从待拆解卡片点「立即拆解」，完成后即可直接进入分镜工作台。';
      } else {
        emptyTitle.textContent = '暂无视频素材';
        emptyDesc.textContent = '拖入本地视频、粘贴链接解析，或用浏览器插件一键下载，所有视频都会整齐汇聚在这里。';
      }
    }
    return;
  }
  if (emptyEl) emptyEl.style.display = 'none';

  if (_dlViewMode === 'grid') {
    if (grid) grid.style.display = 'grid';
    if (listWrap) listWrap.style.display = 'none';
    if (!grid) return;

    grid.innerHTML = items.map(item => {
      const exKey = item._extractKey || item.file_path || '';
      const exFound = exKey ? _findExtractStateEntry(exKey, item.file_path) : null;
      const exState = exFound ? exFound.state : null;
      const isExtracting = Boolean(exState && exState.status === 'extracting');
      const isQueued = Boolean(exState && exState.status === 'queued');
      const isBusyExtract = isExtracting || isQueued;
      const isAnalyzed = item.status === 'analyzed' && Boolean(item.job_id);
      const isPendingVideo = item.status === 'pending' && item.kind === 'video';
      const isHighlighted = Boolean(highlightJobIds && item.job_id && highlightJobIds.has(item.job_id));

      const isSelected = isAnalyzed
        ? selectedHistoryJobIds.has(item.job_id)
        : (isPendingVideo && _dlSelectedIds.has(item.id));
      const canSelect = isAnalyzed
        ? true
        : (!isScriptExportMode && isPendingVideo && !isBusyExtract && Boolean(exKey));

      const selKind = isAnalyzed ? 'analyzed' : 'pending';
      const selKey = isAnalyzed ? item.job_id : item.id;
      const sm = item.social_metrics || {};
      const likes = sm.likes || '';
      const comments = sm.comments || '';
      const collects = sm.collects || '';
      const shares = sm.shares || '';
      const durStr = _dlFormatDur(item.duration);
      const sizeStr = _dlFormatSize(item.file_size);
      const bottomChip = [durStr, sizeStr].filter(Boolean).join(' · ');
      const playablePath = item.playable_path || item.file_path || '';
      const safePlayablePath = escapeJsString(playablePath);
      const safeExKey = escapeJsString(exKey);
      const coverUrl = item.cover_path
        ? `/api/media?path=${encodeURIComponent(item.cover_path)}`
        : (playablePath && item.kind === 'video' ? `/api/downloads/thumb?path=${encodeURIComponent(playablePath)}` : '');

      let statusPillHtml = '<span class="dl-status-pill is-pending" data-dl-ex="pill">待拆解</span>';
      if (isExtracting) {
        statusPillHtml = `<span class="dl-status-pill is-extracting" data-dl-ex="pill"><span class="dl-status-dot"></span><span>拆解中 ${exState.progress || 0}%</span></span>`;
      } else if (isQueued) {
        statusPillHtml = `<span class="dl-status-pill is-queued" data-dl-ex="pill">排队拆解中</span>`;
      } else if (item.status === 'downloading') {
        statusPillHtml = `<span class="dl-status-pill is-downloading">下载中 ${item.percent || 15}%</span>`;
      } else if (isAnalyzed) {
        statusPillHtml = `<span class="dl-status-pill is-analyzed">已拆解 · ${item.scene_count || 0}镜</span>`;
      } else if (item.kind === 'images') {
        statusPillHtml = `<span class="dl-status-pill is-images">图文 · ${item.image_count || 1}张</span>`;
      }

      const platformCls = item.platform === 'douyin' ? 'is-douyin' : (item.platform === 'xhs' ? 'is-xhs' : '');
      const platformTxt = _dlPlatformLabel(item.platform);

      const posterHtml = coverUrl
        ? `<img class="dl-card-poster" src="${coverUrl}" alt="${escapeHtml(item.title)}" loading="lazy" decoding="async">`
        : `<div class="dl-card-poster-fallback"><svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="2" y="3" width="20" height="14" rx="2"/><polygon points="10 7 15 10 10 13 10 7"/></svg></div>`;

      const downloadingOverlay = item.status === 'downloading' ? `
        <div class="dl-downloading-overlay">
          <div class="dl-dl-percent">${item.percent || 15}%</div>
          <div class="dl-dl-track"><div class="dl-dl-fill" style="width: ${item.percent || 15}%;"></div></div>
          <div class="dl-dl-note">${escapeHtml(item.status_text || '正在下载...')}</div>
        </div>
      ` : '';

      const extractHudHtml = isBusyExtract ? `
        <div class="dl-extract-hud">
          <div class="dl-extract-hud-row">
            <span class="dl-extract-hud-msg" data-dl-ex="msg">${escapeHtml(exState.message || (isQueued ? '队列等待中...' : '正在拆解...'))}</span>
            <span class="dl-extract-hud-pct" data-dl-ex="pct">${isQueued ? '排队' : `${exState.progress || 0}%`}</span>
          </div>
          <div class="dl-extract-track"><div class="dl-extract-fill" data-dl-ex="fill" style="width: ${isQueued ? 6 : Math.max(4, exState.progress || 0)}%;"></div></div>
        </div>
      ` : '';

      const imgStripHtml = (item.kind === 'images' && Array.isArray(item.image_paths) && item.image_paths.length > 0) ? `
        <div class="dl-img-strip">
          ${item.image_paths.slice(0, 3).map((p, i) => `
            <div class="dl-img-mini-tile">
              <img src="/api/media?path=${encodeURIComponent(p)}" alt="" loading="lazy">
              ${(i === 2 && (item.image_count || 0) > 3) ? `<div class="dl-img-more-mask">+${item.image_count - 3}</div>` : ''}
            </div>
          `).join('')}
        </div>
      ` : '';

      let ctaHtml = '';
      if (isExtracting) {
        if (exState.cancelling) {
          ctaHtml = `<button type="button" class="dl-card-cta is-stop" data-dl-ex="cta" disabled>正在停止...</button>`;
        } else {
          ctaHtml = `<button type="button" class="dl-card-cta is-stop" data-dl-ex="cta" onclick="event.stopPropagation(); stopCardInPlaceExtract('${safeExKey}')" title="点击立即停止当前拆解"><span class="dl-stop-sq"></span><span>停止拆解</span></button>`;
        }
      } else if (isQueued) {
        ctaHtml = `<button type="button" class="dl-card-cta is-cancel-queue" data-dl-ex="cta" onclick="event.stopPropagation(); stopCardInPlaceExtract('${safeExKey}')" title="点击取消该视频的排队拆解">取消排队</button>`;
      } else if (item.status === 'downloading') {
        ctaHtml = `<button type="button" class="dl-card-cta is-muted" disabled>正在下载...</button>`;
      } else if (isAnalyzed) {
        ctaHtml = `<button type="button" class="dl-card-cta is-workbench" onclick="event.stopPropagation(); openWorkbench('${escapeJsString(item.job_id)}')">打开工作台 →</button>`;
      } else if (item.kind === 'images') {
        ctaHtml = `<button type="button" class="dl-card-cta is-workbench" onclick="event.stopPropagation(); handleDownloadImagesPreview('${escapeJsString(item.id)}')">查看图集 (${item.image_count || 1}张)</button>`;
      } else {
        ctaHtml = `<button type="button" class="dl-card-cta is-extract" onclick="event.stopPropagation(); startCardInPlaceExtract('${safeExKey}')">立即拆解</button>`;
      }

      const folderAction = isAnalyzed && item.output_dir
        ? `openPath('${escapeJsString(item.output_dir)}')`
        : 'openDownloadsBoxFolder()';

      const canDeletePending = !isAnalyzed && !isBusyExtract && item.status !== 'downloading' && (isPendingVideo || item.kind === 'images');
      const trashSvg = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>';
      const deleteBtnHtml = isAnalyzed
        ? `<button type="button" class="dl-card-icon-btn is-danger" onclick="event.stopPropagation(); deleteSingleHistoryJobCard('${escapeJsString(item.job_id)}', '${escapeJsString(item.title)}', this)" title="删除拆解记录">${trashSvg}</button>`
        : (canDeletePending
          ? `<button type="button" class="dl-card-icon-btn is-danger" onclick="event.stopPropagation(); deleteSinglePendingMediaCard('${escapeJsString(item.id)}', '${safeExKey}', '${escapeJsString(item.file_path || '')}', '${escapeJsString(item.video_id || '')}', '${escapeJsString(item.title)}', ${item.kind === 'images' ? 'true' : 'false'}, this)" title="${item.kind === 'images' ? '删除图文集' : '删除待拆解视频'}">${trashSvg}</button>`
          : '');

      const hoverHandlers = (item.kind === 'video' && playablePath && item.status !== 'downloading')
        ? `onmouseenter="handleDownloadCardHover(this, '${safePlayablePath}', true)" onmouseleave="handleDownloadCardHover(this, '${safePlayablePath}', false)"`
        : '';

      const mediaClickAction = (historyBatchMode && canSelect)
        ? `toggleUnifiedItemSelect('${selKind}', '${escapeJsString(selKey)}')`
        : (isAnalyzed
          ? `openWorkbench('${escapeJsString(item.job_id)}')`
          : (item.kind === 'images' ? `handleDownloadImagesPreview('${escapeJsString(item.id)}')` : ''));

      return `
        <div class="dl-card ${isSelected ? 'is-selected' : ''} ${isExtracting ? 'is-extracting' : ''} ${isHighlighted ? 'is-just-completed' : ''}" data-dl-id="${escapeHtml(item.id)}" data-job-id="${escapeHtml(item.job_id || '')}" data-dl-path="${escapeHtml(item.file_path || '')}" data-ex-key="${escapeHtml(exKey)}">
          <div class="dl-card-media" ${hoverHandlers} onclick="${mediaClickAction}">
            ${posterHtml}
            ${downloadingOverlay}
            ${imgStripHtml}
            <div class="dl-card-top-bar">
              <div class="dl-card-top-left">
                ${canSelect ? `
                  <button type="button" class="dl-card-chk-wrap ${isSelected ? 'is-checked' : ''}" onclick="event.stopPropagation(); toggleUnifiedItemSelect('${selKind}', '${escapeJsString(selKey)}')" title="${isAnalyzed ? '勾选批量导出或管理' : '勾选批量拆解'}">
                    ${isSelected ? '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>' : ''}
                  </button>
                ` : ''}
                ${item.platform && item.platform !== 'local' ? `<span class="dl-platform-pill ${platformCls}">${escapeHtml(platformTxt)}</span>` : ''}
              </div>
              ${statusPillHtml}
            </div>

            <div class="dl-card-overlay" onclick="event.stopPropagation()">
              ${extractHudHtml}
              <div class="dl-card-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
              <div class="dl-card-meta-line">
                <span class="dl-card-meta-chip">${escapeHtml(bottomChip || (item.kind === 'images' ? '高清图文' : '本地视频'))}</span>
                <span>${escapeHtml(item.created_at || '')}</span>
              </div>
              ${(likes || comments || collects || shares) ? `
              <div class="dl-card-metrics" title="视频互动数据：点赞 / 评论 / 收藏 / 转发">
                ${likes ? `<span class="dl-m-cell">${_renderDownloadMetricSvg('likes')}<span>${escapeHtml(likes)}</span></span>` : ''}
                ${comments ? `<span class="dl-m-cell">${_renderDownloadMetricSvg('comments')}<span>${escapeHtml(comments)}</span></span>` : ''}
                ${collects ? `<span class="dl-m-cell">${_renderDownloadMetricSvg('collects')}<span>${escapeHtml(collects)}</span></span>` : ''}
                ${shares ? `<span class="dl-m-cell">${_renderDownloadMetricSvg('shares')}<span>${escapeHtml(shares)}</span></span>` : ''}
              </div>
              ` : ''}
              <div class="dl-card-footer">
                ${ctaHtml}
                ${(item.output_dir || item.file_path) ? `
                  <button type="button" class="dl-card-icon-btn" onclick="event.stopPropagation(); ${folderAction}" title="在文件夹中查看">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>
                  </button>
                ` : ''}
                ${deleteBtnHtml}
              </div>
            </div>
          </div>
        </div>
      `;
    }).join('');
  } else {
    if (grid) grid.style.display = 'none';
    if (listWrap) listWrap.style.display = 'block';
    if (!listBody) return;

    listBody.innerHTML = items.map(item => {
      const exKey = item._extractKey || item.file_path || '';
      const exFound = exKey ? _findExtractStateEntry(exKey, item.file_path) : null;
      const exState = exFound ? exFound.state : null;
      const isExtracting = Boolean(exState && exState.status === 'extracting');
      const isQueued = Boolean(exState && exState.status === 'queued');
      const isBusyExtract = isExtracting || isQueued;
      const isAnalyzed = item.status === 'analyzed' && Boolean(item.job_id);
      const isPendingVideo = item.status === 'pending' && item.kind === 'video';
      const isSelected = isAnalyzed
        ? selectedHistoryJobIds.has(item.job_id)
        : (isPendingVideo && _dlSelectedIds.has(item.id));
      const canSelect = isAnalyzed
        ? true
        : (!isScriptExportMode && isPendingVideo && !isBusyExtract && Boolean(exKey));
      const selKind = isAnalyzed ? 'analyzed' : 'pending';
      const selKey = isAnalyzed ? item.job_id : item.id;
      const sm = item.social_metrics || {};
      const playablePath = item.playable_path || item.file_path || '';
      const coverUrl = item.cover_path
        ? `/api/media?path=${encodeURIComponent(item.cover_path)}`
        : (playablePath && item.kind === 'video' ? `/api/downloads/thumb?path=${encodeURIComponent(playablePath)}` : '');
      const safeExKey = escapeJsString(exKey);
      const durStr = _dlFormatDur(item.duration);
      const sizeStr = _dlFormatSize(item.file_size);

      const badgeCls = isBusyExtract ? 'is-downloading' : (isAnalyzed ? 'is-analyzed' : (item.status === 'downloading' ? 'is-downloading' : ''));
      const badgeTxt = isExtracting
        ? `拆解中 ${exState.progress || 0}%`
        : (isQueued ? '排队中' : (item.status === 'downloading'
          ? `下载中 ${item.percent || 15}%`
          : (isAnalyzed ? `已拆解 ${item.scene_count || 0}镜` : (item.kind === 'images' ? `图文 ${item.image_count || 1}张` : '待拆解'))));

      let opBtn = '';
      if (isExtracting) {
        opBtn = exState.cancelling
          ? `<button type="button" class="secondary-btn dl-list-stop-btn" data-dl-ex="cta" disabled>正在停止...</button>`
          : `<button type="button" class="secondary-btn dl-list-stop-btn" data-dl-ex="cta" onclick="stopCardInPlaceExtract('${safeExKey}')" title="点击立即停止当前拆解">停止拆解</button>`;
      } else if (isQueued) {
        opBtn = `<button type="button" class="secondary-btn" data-dl-ex="cta" style="height:26px;padding:0 9px;font-size:11px;white-space:nowrap;" onclick="stopCardInPlaceExtract('${safeExKey}')" title="点击取消排队">取消排队</button>`;
      } else if (item.status === 'downloading') {
        opBtn = `<button type="button" class="secondary-btn" disabled style="height:26px;padding:0 9px;font-size:11px;">下载中</button>`;
      } else if (isAnalyzed) {
        opBtn = `
          <button type="button" class="secondary-btn" style="height:26px;padding:0 9px;font-size:11px;" onclick="openWorkbench('${escapeJsString(item.job_id)}')">工作台</button>
          <button type="button" class="secondary-btn" style="height:26px;padding:0 7px;font-size:11px;color:#ef4444;" onclick="deleteSingleHistoryJobCard('${escapeJsString(item.job_id)}', '${escapeJsString(item.title)}', this)" title="删除拆解记录">✕</button>
        `;
      } else if (item.kind === 'images') {
        opBtn = `
          <button type="button" class="secondary-btn" style="height:26px;padding:0 9px;font-size:11px;white-space:nowrap;" onclick="handleDownloadImagesPreview('${escapeJsString(item.id)}')">查看图集</button>
          <button type="button" class="secondary-btn" style="height:26px;padding:0 7px;font-size:11px;color:#ef4444;" onclick="deleteSinglePendingMediaCard('${escapeJsString(item.id)}', '${safeExKey}', '${escapeJsString(item.file_path || '')}', '${escapeJsString(item.video_id || '')}', '${escapeJsString(item.title)}', true, this)" title="删除图文集">✕</button>
        `;
      } else {
        opBtn = `
          <button type="button" class="dl-primary-btn" style="height:26px;padding:0 9px;font-size:11px;white-space:nowrap;" onclick="startCardInPlaceExtract('${safeExKey}')">立即拆解</button>
          <button type="button" class="secondary-btn" style="height:26px;padding:0 7px;font-size:11px;color:#ef4444;" onclick="deleteSinglePendingMediaCard('${escapeJsString(item.id)}', '${safeExKey}', '${escapeJsString(item.file_path || '')}', '${escapeJsString(item.video_id || '')}', '${escapeJsString(item.title)}', false, this)" title="删除待拆解视频">✕</button>
        `;
      }

      const listProgressHtml = isBusyExtract ? `
        <div class="dl-list-extract-bar">
          <div class="dl-list-extract-track"><div class="dl-list-extract-fill" data-dl-ex="fill" style="width:${isQueued ? 6 : Math.max(4, exState.progress || 0)}%;"></div></div>
          <span class="dl-list-extract-msg" data-dl-ex="msg">${escapeHtml(exState.message || '正在拆解...')}</span>
        </div>
      ` : `<div class="dl-list-meta">${escapeHtml([durStr, sizeStr, item.created_at].filter(Boolean).join(' · '))}</div>`;

      return `
        <div class="dl-list-row" data-dl-id="${escapeHtml(item.id)}" data-dl-path="${escapeHtml(item.file_path || '')}" data-ex-key="${escapeHtml(exKey)}" data-job-id="${escapeHtml(item.job_id || '')}">
          <div>
            ${canSelect ? `<input type="checkbox" ${isSelected ? 'checked' : ''} onchange="toggleUnifiedItemSelect('${selKind}', '${escapeJsString(selKey)}')" style="cursor:pointer;">` : ''}
          </div>
          <div class="dl-list-video-cell">
            <div class="dl-list-thumb" onclick="${isAnalyzed ? `openWorkbench('${escapeJsString(item.job_id)}')` : ''}">
              ${coverUrl ? `<img src="${coverUrl}" alt="" loading="lazy">` : ''}
            </div>
            <div class="dl-list-title-wrap">
              <div class="dl-list-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
              ${listProgressHtml}
            </div>
          </div>
          <div class="dl-list-title-wrap">
            <div style="font-size:11.5px;font-weight:600;color:var(--text-main);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(_dlPlatformLabel(item.platform))}</div>
            <div class="dl-list-meta" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(item.author || '本地素材')}</div>
          </div>
          <div class="dl-list-num ${sm.likes ? '' : 'is-empty'}">${escapeHtml(sm.likes || '—')}</div>
          <div class="dl-list-num ${sm.comments ? '' : 'is-empty'}">${escapeHtml(sm.comments || '—')}</div>
          <div class="dl-list-num ${sm.collects ? '' : 'is-empty'}">${escapeHtml(sm.collects || '—')}</div>
          <div class="dl-list-num ${sm.shares ? '' : 'is-empty'}">${escapeHtml(sm.shares || '—')}</div>
          <div><span class="dl-list-badge ${badgeCls}" data-dl-ex="pill">${escapeHtml(badgeTxt)}</span></div>
          <div class="dl-list-ops">
            ${opBtn}
          </div>
        </div>
      `;
    }).join('');
  }

  if (scrollToHistory && viewExtractor && viewExtractor.classList.contains('active')) {
    requestAnimationFrame(() => {
      const firstHl = highlightJobIds && grid ? grid.querySelector('.dl-card.is-just-completed') : null;
      const target = firstHl || historyContainer;
      if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ behavior: 'smooth', block: firstHl ? 'center' : 'start' });
      }
    });
  }
}

function renderDownloadsBox() {
  renderUnifiedHomeLibrary();
}

function setDownloadsViewMode(mode) {
  _dlViewMode = mode === 'list' ? 'list' : 'grid';
  const sw = document.querySelector('.dl-view-switcher');
  if (sw) {
    sw.querySelectorAll('.param-seg-btn').forEach(b => b.classList.toggle('active', b.dataset.value === _dlViewMode));
    if (typeof _positionSegThumb === 'function') _positionSegThumb(sw, '.param-seg-btn.active', false);
  }
  renderUnifiedHomeLibrary();
}

function _syncDownloadsSortOrderBtn() {
  const btn = document.getElementById('dlSortOrderBtn');
  if (!btn) return;
  const isAsc = _dlSortOrder === 'asc';
  const label = btn.querySelector('.dl-sort-label');
  const iconDesc = btn.querySelector('.dl-sort-icon-desc');
  const iconAsc = btn.querySelector('.dl-sort-icon-asc');
  if (label) label.textContent = isAsc ? '正序' : '倒序';
  if (iconDesc) iconDesc.style.display = isAsc ? 'none' : '';
  if (iconAsc) iconAsc.style.display = isAsc ? '' : 'none';
  btn.title = isAsc
    ? '当前按下载时间正序（最早下载在前），点击切换为倒序'
    : '当前按下载时间倒序（最新下载在前），点击切换为正序';
}

function toggleDownloadsSortOrder() {
  _dlSortOrder = _dlSortOrder === 'asc' ? 'desc' : 'asc';
  try {
    localStorage.setItem(DL_SORT_ORDER_KEY, _dlSortOrder);
  } catch (e) {}
  _syncDownloadsSortOrderBtn();
  renderUnifiedHomeLibrary();
}

function toggleDownloadItemSelect(id) {
  toggleUnifiedItemSelect('pending', id);
}

function toggleSelectAllDownloads() {
  const selectable = _getFilteredUnifiedLibraryItems().filter(x => x.status === 'pending' && x.kind === 'video' && x.file_path);
  const allSelected = selectable.length > 0 && selectable.every(x => _dlSelectedIds.has(x.id));
  if (allSelected) {
    selectable.forEach(x => _dlSelectedIds.delete(x.id));
  } else {
    selectable.forEach(x => _dlSelectedIds.add(x.id));
  }
  renderUnifiedHomeLibrary();
  updateHistoryBatchUI();
}

function clearDownloadsSelection() {
  _dlSelectedIds.clear();
  renderUnifiedHomeLibrary();
  updateHistoryBatchUI();
}

function _syncDownloadsBatchBar() {
  updateHistoryBatchUI();
}

function startCardInPlaceExtract(extractKey) {
  if (!extractKey) return;
  const nk = _normPathKey(extractKey);
  const item = _getUnifiedVideoLibraryItems().find(x => {
    const k = x._extractKey || x.file_path || '';
    return k === extractKey || (nk && (_normPathKey(k) === nk || _normPathKey(x.file_path) === nk));
  });
  if (item) {
    _enqueueInPlaceDownloadExtract([{
      extractKey: item._extractKey || item.file_path || extractKey,
      file_path: item.file_path || item.playable_path || '',
      video_id: item.video_id || '',
      filename: item.filename || `${item.title || '视频'}.mp4`,
      title: item.title || item.filename || '视频',
      file_size: item.file_size || 0,
      platform: item.platform || 'local',
      source_url: item.source_url || '',
      social_metrics: item.social_metrics || {},
      mtime: item.mtime || 0,
    }]);
  } else {
    _enqueueInPlaceDownloadExtract([{ extractKey, file_path: extractKey, title: '' }]);
  }
}

function stopCardInPlaceExtract(extractKey) {
  if (!extractKey) return;
  const found = _findExtractStateEntry(extractKey);
  if (!found || !found.state) return;
  const actualKey = found.key;
  const exState = found.state;

  // Case 1: Still queued -> remove immediately without touching active worker
  if (exState.status === 'queued') {
    const qIdx = _dlExtractQueue.indexOf(actualKey);
    if (qIdx >= 0) _dlExtractQueue.splice(qIdx, 1);
    _dlExtractStates.delete(actualKey);
    if (_currentViewName === 'extractor') renderUnifiedHomeLibrary();
    else _updateDownloadsBadges();
    showToast(`⏹ 已取消排队：《${exState.title || '视频'}》`);
    return;
  }

  // Case 2: Actively extracting -> mark cancelled, abort poll loop, cancel backend job
  if (exState.cancelling) return;
  exState.cancelled = true;
  exState.cancelling = true;
  exState.message = '正在停止拆解...';
  _patchDownloadExtractCardDom(actualKey);

  if (exState.jobId) {
    fetch(`/api/jobs/${encodeURIComponent(exState.jobId)}/cancel`, { method: 'POST' }).catch(() => {});
  }
  if (typeof exState._cancelReject === 'function') {
    const rejectFn = exState._cancelReject;
    exState._cancelReject = null;
    rejectFn(new Error('USER_CANCELLED'));
  }
}

async function sendSingleDownloadToQueue(filePath, title) {
  if (!filePath) return;
  startCardInPlaceExtract(filePath);
}

async function sendSelectedDownloadsToQueue() {
  const all = _getUnifiedVideoLibraryItems();
  const entries = all
    .filter(x => x.status === 'pending' && _dlSelectedIds.has(x.id) && (x._extractKey || x.file_path) && !_dlExtractStates.has(x._extractKey || x.file_path))
    .map(x => ({
      extractKey: x._extractKey || x.file_path,
      file_path: x.file_path || x.playable_path || '',
      video_id: x.video_id || '',
      filename: x.filename || `${x.title || '视频'}.mp4`,
      title: x.title || x.filename || '',
      file_size: x.file_size || 0,
      platform: x.platform || 'local',
      source_url: x.source_url || '',
      social_metrics: x.social_metrics || {},
      mtime: x.mtime || (Date.now() / 1000),
    }));
  if (!entries.length) return showToast('请先勾选至少一条待拆解的视频');
  _dlSelectedIds.clear();
  updateHistoryBatchUI();
  _enqueueInPlaceDownloadExtract(entries);
}

function _buildDlExtractProcessPayload(videoItem) {
  const sens = parseFloat(sensitivityPreset ? sensitivityPreset.value : '0.3') || 0.3;
  let threshold = 27;
  let minSceneLen = 0.5;
  if (sens <= 0.1) {
    threshold = 15;
    minSceneLen = 0.2;
  } else if (sens >= 0.5) {
    threshold = 40;
    minSceneLen = 0.8;
  }
  const outRootVal = outputRoot ? outputRoot.value.trim() : '';
  return {
    gif_height: parseInt(maxWidth ? maxWidth.value : '480', 10) || 480,
    gif_fps: parseInt(fps ? fps.value : '10', 10) || 10,
    threshold,
    min_scene_len: minSceneLen,
    enable_asr: Boolean(enableAsr && enableAsr.checked),
    enable_visual_tagging: enableVisualTag ? Boolean(enableVisualTag.checked) : true,
    asr_prompt: '',
    asr_model: asrModelSelect ? asrModelSelect.value : 'qwen3_asr',
    ocr_mode: 'phonetic',
    detector_type: 'ffmpeg',
    output_root: outRootVal === '视频同级目录' ? '' : outRootVal,
    merge_reports: false,
    videos: [{
      video_id: videoItem.video_id,
      video_filename: videoItem.filename,
      original_index: 0,
    }]
  };
}

// Lightweight targeted DOM patch so live progress never re-renders the grid or interrupts hover preview on sibling cards
function _patchDownloadExtractCardDom(extractKey) {
  const found = _findExtractStateEntry(extractKey);
  const exState = found ? found.state : _dlExtractStates.get(extractKey);
  if (!exState || _currentViewName !== 'extractor') return;
  const targetNorm = _normPathKey(found ? found.key : extractKey);
  const targetFpNorm = _normPathKey(exState.file_path);
  const pct = Math.max(0, Math.min(100, Math.round(Number(exState.progress || 0))));
  const msg = exState.message || (exState.status === 'queued' ? '排队等待拆解...' : '正在拆解...');
  const nodes = document.querySelectorAll('#viewExtractor [data-ex-key]');
  nodes.forEach(el => {
    const attrKey = el.getAttribute('data-ex-key') || '';
    const attrNorm = _normPathKey(attrKey);
    if (attrKey !== extractKey && (!targetNorm || attrNorm !== targetNorm) && (!targetFpNorm || attrNorm !== targetFpNorm)) return;
    const pill = el.querySelector('[data-dl-ex="pill"]');
    const msgEl = el.querySelector('[data-dl-ex="msg"]');
    const pctEl = el.querySelector('[data-dl-ex="pct"]');
    const fillEl = el.querySelector('[data-dl-ex="fill"]');
    const ctaEl = el.querySelector('[data-dl-ex="cta"]');
    if (pill) {
      if (pill.classList.contains('dl-status-pill')) {
        pill.innerHTML = exState.status === 'queued'
          ? '排队拆解中'
          : `<span class="dl-status-dot"></span><span>拆解中 ${pct}%</span>`;
      } else {
        pill.textContent = exState.status === 'queued' ? '排队中' : `拆解中 ${pct}%`;
      }
    }
    if (msgEl) msgEl.textContent = msg;
    if (pctEl) pctEl.textContent = exState.status === 'queued' ? '排队' : `${pct}%`;
    if (fillEl) fillEl.style.width = `${exState.status === 'queued' ? 6 : Math.max(4, pct)}%`;
    if (ctaEl && exState.cancelling) {
      ctaEl.disabled = true;
      ctaEl.textContent = '正在停止...';
    }
  });
}

function _enqueueInPlaceDownloadExtract(entries) {
  let added = 0;
  entries.forEach(entry => {
    const exKey = entry.extractKey || entry.file_path || (entry.video_id ? `vid_${entry.video_id}` : '');
    if (!exKey || _findExtractStateEntry(exKey, entry.file_path)) return;
    const rawM = Number(entry.mtime);
    const startTsMs = (Number.isFinite(rawM) && rawM > 0) ? (rawM > 1e12 ? rawM : rawM * 1000) : Date.now();
    _dlExtractStates.set(exKey, {
      status: 'queued',
      jobId: '',
      progress: 0,
      message: '排队等待拆解...',
      title: entry.title || '',
      filename: entry.filename || '',
      file_path: entry.file_path || '',
      video_id: entry.video_id || '',
      file_size: entry.file_size || 0,
      platform: entry.platform || 'local',
      source_url: entry.source_url || '',
      social_metrics: entry.social_metrics || {},
      startedAt: startTsMs,
    });
    _dlExtractQueue.push(exKey);
    added += 1;
  });
  if (!added) return;

  renderUnifiedHomeLibrary();
  showToast(
    added > 1
      ? `已开始拆解 ${added} 条视频`
      : `开始拆解：《${entries[0].title || '视频'}》`
  );
  _pumpDownloadsExtractQueue();
}

async function _pumpDownloadsExtractQueue() {
  if (_dlExtractWorkerBusy) return;
  _dlExtractWorkerBusy = true;

  try {
    while (_dlExtractQueue.length > 0) {
      const extractKey = _dlExtractQueue.shift();
      const exState = _dlExtractStates.get(extractKey);
      if (!exState) continue;

      exState.status = 'extracting';
      exState.progress = 2;
      exState.message = '正在准备视频文件...';
      if (_currentViewName === 'extractor') renderUnifiedHomeLibrary();
      else _updateDownloadsBadges();

      try {
        if (exState.cancelled) throw new Error('USER_CANCELLED');
        let staged = null;
        // Prefer pre-uploaded video_id directly (from drag-drop / URL download / extension push)
        // so job_manager cleans up that exact temp file on completion with zero orphan files in uploads/.
        if (exState.video_id) {
          staged = {
            video_id: exState.video_id,
            filename: exState.filename || `${exState.title || '视频'}.mp4`,
          };
        } else if (exState.file_path) {
          // Disk-only video from Downloads folder: hardlink/copy into temp upload slot so cancelling never deletes source
          const stageResp = await fetch('/api/downloads/send-to-queue', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ file_paths: [exState.file_path] })
          });
          const stageData = await stageResp.json().catch(() => ({}));
          staged = stageData && Array.isArray(stageData.queued) ? stageData.queued[0] : null;
          if (staged && exState.filename) {
            staged.filename = exState.filename;
          }
        }
        if (!staged || !staged.video_id) {
          throw new Error('找不到本地视频文件');
        }
        if (exState.cancelled) throw new Error('USER_CANCELLED');

        // Step 2: Launch real extraction job using current sidebar settings
        const reqPayload = _buildDlExtractProcessPayload(staged);
        let procResp = await fetch('/api/process', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(reqPayload)
        });
        let procData = await procResp.json().catch(() => ({}));
        // Fallback: if pre-uploaded temp file was already consumed/missing, re-stage cleanly from exState.file_path
        if ((!procResp.ok || !procData.job_id) && exState.video_id && exState.file_path) {
          const retryStageResp = await fetch('/api/downloads/send-to-queue', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ file_paths: [exState.file_path] })
          });
          const retryStageData = await retryStageResp.json().catch(() => ({}));
          const retryStaged = retryStageData && Array.isArray(retryStageData.queued) ? retryStageData.queued[0] : null;
          if (retryStaged && retryStaged.video_id) {
            if (exState.filename) retryStaged.filename = exState.filename;
            staged = retryStaged;
            procResp = await fetch('/api/process', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(_buildDlExtractProcessPayload(staged))
            });
            procData = await procResp.json().catch(() => ({}));
          }
        }
        if (!procResp.ok || !procData.job_id) {
          throw new Error(procData.detail || '拆解任务创建失败');
        }
        const jobId = procData.job_id;
        exState.jobId = jobId;
        if (exState.cancelled) {
          fetch(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }).catch(() => {});
          throw new Error('USER_CANCELLED');
        }
        exState.progress = 4;
        exState.message = '已启动分镜提取...';
        _patchDownloadExtractCardDom(extractKey);

        // Step 3: Poll until completion right inside the card (wired to Web Worker heartbeat for Windows minimized WebView2)
        await new Promise((resolve, reject) => {
          let tickBusy = false;
          let settled = false;
          const finish = (fn, arg) => {
            if (settled) return;
            settled = true;
            clearInterval(timer);
            if (state._activePollOnce === pollOnce) state._activePollOnce = null;
            exState._cancelReject = null;
            fn(arg);
          };
          exState._cancelReject = (err) => finish(reject, err);

          const pollOnce = async () => {
            if (settled) return;
            if (exState.cancelled) {
              finish(reject, new Error('USER_CANCELLED'));
              return;
            }
            if (tickBusy) return;
            tickBusy = true;
            try {
              const r = await fetch(`/api/jobs/${jobId}`);
              if (!r.ok) return;
              const j = await r.json();
              if (exState.cancelled) {
                finish(reject, new Error('USER_CANCELLED'));
                return;
              }
              const pct = Math.max(4, Math.min(100, Math.round(Number(j.progress ?? 0))));
              const msg = j.progress_message || j.message || '正在拆解分镜与文案...';
              exState.progress = pct;
              exState.message = msg;
              _patchDownloadExtractCardDom(extractKey);

              if (j.status === 'completed') {
                finish(resolve, j);
              } else if (j.status === 'failed' || j.status === 'cancelled') {
                finish(reject, new Error(exState.cancelled ? 'USER_CANCELLED' : (j.error || j.message || '拆解中断')));
              }
            } catch (err) {
              // Transient network glitch: keep polling
            } finally {
              tickBusy = false;
            }
          };

          state._activePollOnce = pollOnce;
          const timer = setInterval(pollOnce, 700);
        });

        _dlExtractStates.delete(extractKey);
        _stagedUploadCards.delete(extractKey);
        const nkDone = _normPathKey(exState.file_path || extractKey);
        for (const [k, stg] of Array.from(_stagedUploadCards.entries())) {
          if (
            (exState.video_id && stg.video_id === exState.video_id) ||
            (nkDone && (_normPathKey(k) === nkDone || _normPathKey(stg.file_path) === nkDone))
          ) {
            _stagedUploadCards.delete(k);
          }
        }
        await loadDownloadsBox(true);
        if (typeof fetchHistoryJobs === 'function') {
          await fetchHistoryJobs(new Set([jobId]), false);
        }
        fetchStorageSummary();
        showToast(`✅ 《${exState.title || staged.filename}》拆解完成，可直接点「打开工作台」`);
      } catch (err) {
        const wasCancelled = Boolean(exState.cancelled) || (err && err.message === 'USER_CANCELLED');
        if (!wasCancelled) console.error('In-place card extract failed:', err);
        _dlExtractStates.delete(extractKey);
        if (_currentViewName === 'extractor') renderUnifiedHomeLibrary();
        else _updateDownloadsBadges();
        if (wasCancelled) {
          showToast(`⏹ 已停止拆解：《${exState.title || '视频'}》`);
        } else {
          showToast(`⚠️ 《${exState.title || '视频'}》拆解失败：${err.message || '请重试'}`);
        }
      }
    }
  } finally {
    _dlExtractWorkerBusy = false;
    _updateDownloadsBadges();
  }
}

function handleDownloadImagesPreview(itemId) {
  const item = _getEffectiveDownloadItems().find(x => x.id === itemId);
  if (!item) return;
  if (item.file_path) {
    openPath(item.file_path);
  }
}

function toggleDownloadsUrlBar(forceOpen = null) {
  const bar = document.getElementById('dlQuickUrlBar');
  const inp = document.getElementById('dlQuickUrlInput');
  if (!bar) return;
  const open = forceOpen !== null ? Boolean(forceOpen) : (bar.style.display === 'none');
  bar.style.display = open ? 'flex' : 'none';
  if (open && inp) setTimeout(() => inp.focus(), 60);
}

async function submitDownloadsQuickUrl() {
  const inp = document.getElementById('dlQuickUrlInput');
  const btn = document.getElementById('dlQuickUrlSubmitBtn');
  const url = inp ? inp.value.trim() : '';
  if (!url) return showToast('请先粘贴视频链接');
  if (btn) { btn.disabled = true; btn.textContent = '解析中...'; }
  try {
    const resp = await fetch('/api/extension/download-only', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ page_url: url, title: '链接下载视频' })
    });
    const data = await resp.json();
    if (resp.ok && data.ok) {
      if (inp) inp.value = '';
      toggleDownloadsUrlBar(false);
      showToast('已开始后台下载到素材下载箱...');
      loadDownloadsBox(true);
      setTimeout(() => loadDownloadsBox(true), 2500);
    } else {
      showToast(`下载失败：${data.detail || '请检查链接是否有效'}`);
    }
  } catch (e) {
    showToast('请求失败，请重试');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '开始下载'; }
  }
}

async function openDownloadsBoxFolder() {
  try {
    await fetch('/api/extension/open-downloads', { method: 'POST' });
  } catch (e) {
    if (_dlDirPath) openPath(_dlDirPath);
  }
}

async function pickDownloadsBoxFolder() {
  try {
    const resp = await fetch('/api/extension/download-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'pick' })
    });
    const data = await resp.json();
    if (data && data.ok && !data.cancelled) {
      showToast(`下载保存目录已更新：${data.download_dir}`);
      loadDownloadsBox(true);
    }
  } catch (e) {
    showToast('切换目录失败');
  }
}

// Bind unified home status filter pills inside #homeLibFilters
document.querySelectorAll('#homeLibFilters .home-filter-pill').forEach(btn => {
  btn.addEventListener('click', () => {
    setHomeLibraryFilter(btn.dataset.homeFilter || 'all');
  });
});

// Preload downloads + pending count shortly after startup
setTimeout(() => loadDownloadsBox(true), 450);

// =========================================================================
// SceneGIF MCP AI Connector, Multi-Product Library & AI Saved Scripts UI
// =========================================================================
let _mcpStatusCache = null;
let _mcpActiveTab = 'connect';
let _mcpClientPreset = 'doubao';
let _mcpCurrentConfigRaw = '';
let _mcpProductsCache = [];
let _mcpDefaultProduct = '';
let _mcpProductCategoryFilter = '';
let _mcpScriptsCache = [];

const _MCP_TOOL_LABELS = {
  list_videos: '浏览爆款视频库',
  get_video_storyboard: '读取逐镜分镜与文案',
  get_editing_rhythm: '导出纯剪辑节奏蓝图',
  get_scene_frames: '查看指定分镜关键帧',
  search_favorites: '检索灵感收藏库',
  list_product_profiles: '读取多产品档案库',
  save_product_profile: '新建或更新产品档案',
  save_new_script: '保存新脚本与拍摄表',
  list_saved_scripts: '查看已沉淀 AI 脚本',
};

function _highlightMcpJson(raw) {
  return escapeHtml(raw).replace(
    /(&quot;[^&]*?&quot;)(\s*:)|(&quot;[^&]*?&quot;)|([{}[\],:])/g,
    (m, key, colon, str, punct) => {
      if (key) return `<span class="mcp-json-key">${key}</span><span class="mcp-json-punct">${colon}</span>`;
      if (str) return `<span class="mcp-json-str">${str}</span>`;
      return `<span class="mcp-json-punct">${punct}</span>`;
    }
  );
}

function _buildMcpConfigForClient(clientKey, endpointUrl) {
  const url = endpointUrl || 'http://localhost:18765/scenegif-mcp';
  const prod = _mcpDefaultProduct || '我的产品';
  if (clientKey === 'doubao') {
    return {
      title: '豆包工作台 · MCP 连接配置',
      btnText: '一键复制配置',
      isPrompt: false,
      hint: '打开豆包桌面端 / 工作台 → 连接器或 MCP 设置 → 添加 MCP 连接器，协议选 Streamable HTTP，填入本机地址或粘贴下方 JSON。',
      code: JSON.stringify({
        mcpServers: {
          'scenegif-mcp': {
            type: 'streamableHttp',
            url: url
          }
        }
      }, null, 2),
    };
  }
  if (clientKey === 'antigravity') {
    return {
      title: 'Antigravity · mcp_config.json',
      btnText: '一键复制配置',
      isPrompt: false,
      hint: '打开 Antigravity 的 MCP Servers 配置文件，将下方内容粘贴进 mcpServers 中并保存，即可直接读取 SceneGIF 本地爆款库。',
      code: JSON.stringify({
        mcpServers: {
          'scenegif-mcp': {
            serverUrl: url
          }
        }
      }, null, 2),
    };
  }
  if (clientKey === 'cursor') {
    return {
      title: 'Cursor · ~/.cursor/mcp.json',
      btnText: '一键复制配置',
      isPrompt: false,
      hint: '在 Cursor 设置 → MCP → Add new global MCP server（~/.cursor/mcp.json）中粘贴下方配置，保存后自动发现 8 个本地工具。',
      code: JSON.stringify({
        mcpServers: {
          'scenegif-mcp': {
            url: url
          }
        }
      }, null, 2),
    };
  }
  if (clientKey === 'cherry') {
    return {
      title: 'Cherry Studio · Streamable HTTP',
      btnText: '一键复制配置',
      isPrompt: false,
      hint: '在 Cherry Studio → 设置 → MCP 服务器 → 添加服务器，类型选「可流式传输的 HTTP」，填入本机地址或直接导入下方 JSON。',
      code: JSON.stringify({
        mcpServers: {
          'scenegif-mcp': {
            type: 'streamableHttp',
            url: url
          }
        }
      }, null, 2),
    };
  }
  if (clientKey === 'claude') {
    return {
      title: 'Claude · MCP Streamable HTTP',
      btnText: '一键复制配置',
      isPrompt: false,
      hint: '在支持 Streamable HTTP 的 Claude 客户端（或通过 mcp-remote 桥接）中配置如下；保持 SceneGIF 运行即可随时直连。',
      code: JSON.stringify({
        mcpServers: {
          'scenegif-mcp': {
            url: url
          }
        }
      }, null, 2),
    };
  }
  return {
    title: '通用编导提示词 · 同品类纯口播',
    btnText: '一键复制提示词',
    isPrompt: true,
    hint: '粘贴发给任意已连 MCP 的 AI：自动锁定大类与细分赛道（护肤绝不混彩妆），通读原稿复核后写出自然流畅的纯口播并保存回软件。',
    code: `你是资深带货编导，已连接本地 SceneGIF MCP（${url}），为「${prod}」写一篇自然流畅、能直接面对镜头念的完整口播。

【选稿】
先调 list_product_profiles 读取目标产品档案（若需新建或更新产品先调 save_product_profile），锁定大类（护肤/彩妆）及细分剂型或赛道。
调用 list_videos(category="目标细分品类", limit=20) 初筛，再用 get_spoken_scripts(job_ids=[...]) 通读候选原稿；逐条复核主推产品，仅保留大类和细分赛道均一致的参考，跨类、混类或无法判断的一律剔除，宁缺毋滥（无合格参考先询问）。

【写稿与保存】
从合格参考中选 1 条主稿定口吻与节奏，前3秒严格沿用主稿的留人钩子句式（严禁前3秒硬塞品牌参数或自编算术设问），其余合格稿仅借说服角度，严禁分段硬拼；正文严禁混入其他品类的痛点、使用场景、功效及转化话术。
严守产品事实与禁用词，不残留竞品词；只输出自然分段的口播正文（不解释、不标镜头、不制表），复核品类后调用 save_new_script(title="简短归档标签（不照搬首句）", spoken_script, product_name="${prod}", hook_strategy="主稿《原片名》｜沿用前3秒「原句」", primary_job_id=实际主稿ID, source_job_ids=[实际合格ID], export_format="none") 保存纯正文。`,
  };
}

function _renderMcpSidebarAndConnectUI(status) {
  if (!status) return;
  _mcpStatusCache = status;
  const running = Boolean(status.running);
  const url = status.endpoint_url || `http://localhost:${status.port || 18765}/scenegif-mcp`;

  // Sidebar pill
  const pill = document.getElementById('sidebarMcpStatusPill');
  const pillText = document.getElementById('sidebarMcpStatusText');
  if (pill) pill.classList.toggle('is-ready', running);
  if (pillText) pillText.textContent = running ? '已就绪' : '已关闭';

  // Modal header status
  const dot = document.getElementById('mcpModalStatusDot');
  const badge = document.getElementById('mcpModalStatusBadge');
  const badgeLabel = document.getElementById('mcpModalStatusLabel');
  const meta = document.getElementById('mcpModalMetaLine');
  const toggle = document.getElementById('mcpEnabledToggle');
  const urlEl = document.getElementById('mcpEndpointUrlText');
  const chipEl = document.getElementById('mcpCodeEndpointChip');
  const portInput = document.getElementById('mcpPortInput');
  const toolsBox = document.getElementById('mcpToolsChips');

  if (dot) dot.classList.toggle('is-on', running);
  if (badge) badge.classList.toggle('is-on', running);
  if (badgeLabel) badgeLabel.textContent = running ? '运行中' : '已停用';
  if (toggle) toggle.checked = Boolean(status.enabled);
  if (urlEl) urlEl.textContent = url;
  if (chipEl) chipEl.textContent = url.replace(/^https?:\/\//, '');
  if (portInput && document.activeElement !== portInput) {
    portInput.value = String(status.port || status.desired_port || 18765);
  }
  if (meta) {
    if (!running) {
      meta.textContent = status.last_error
        ? `未启动：${status.last_error}`
        : '服务已暂停 · 打开右侧开关即可允许本机外部 AI 客户端连接';
    } else if (status.request_count > 0) {
      const cli = status.last_client_name || '外部 AI';
      const lastTool = status.last_tool_name ? ` · 最近调用 ${status.last_tool_name} (${status.last_call_at})` : '';
      meta.textContent = `已接入 ${cli} · 累计响应 ${status.request_count} 次${lastTool}`;
    } else {
      meta.textContent = `已开放 ${status.tool_count || 8} 个工具 · ${status.prompt_count || 3} 套编导公式 · 仅本机安全访问`;
    }
  }
  if (toolsBox && Array.isArray(status.tools)) {
    toolsBox.innerHTML = status.tools
      .map(t => {
        const cn = _MCP_TOOL_LABELS[t.name] || '';
        return `<div class="mcp-tool-row" title="${escapeHtml(t.description || '')}"><span class="mcp-tool-name">${escapeHtml(t.name)}</span>${cn ? `<span class="mcp-tool-cn">${escapeHtml(cn)}</span>` : ''}</div>`;
      })
      .join('');
  }
  selectMcpClientPreset(_mcpClientPreset);
}

async function refreshMcpStatus() {
  try {
    const resp = await fetch('/api/mcp/status');
    if (!resp.ok) return null;
    const data = await resp.json();
    _renderMcpSidebarAndConnectUI(data);
    return data;
  } catch (e) {
    return null;
  }
}

function selectMcpClientPreset(clientKey) {
  _mcpClientPreset = clientKey || 'doubao';
  document.querySelectorAll('#mcpClientPills .mcp-client-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.client === _mcpClientPreset);
  });
  const url = (_mcpStatusCache && _mcpStatusCache.endpoint_url) || 'http://localhost:18765/scenegif-mcp';
  const cfg = _buildMcpConfigForClient(_mcpClientPreset, url);
  _mcpCurrentConfigRaw = cfg.code || '';
  const hintEl = document.getElementById('mcpClientHint');
  const titleEl = document.getElementById('mcpCodeTitle');
  const codeEl = document.getElementById('mcpConfigCode');
  const copyBtn = document.getElementById('mcpCopyConfigBtn');
  if (hintEl) hintEl.textContent = cfg.hint;
  if (titleEl) titleEl.textContent = cfg.title || 'scenegif-mcp · JSON 配置';
  if (copyBtn) {
    copyBtn.classList.remove('is-copied');
    const sp = copyBtn.querySelector('span');
    if (sp) sp.textContent = cfg.btnText || '一键复制配置';
  }
  if (codeEl) {
    codeEl.classList.toggle('is-prompt', Boolean(cfg.isPrompt));
    if (cfg.isPrompt) {
      codeEl.textContent = cfg.code;
    } else {
      codeEl.innerHTML = _highlightMcpJson(cfg.code);
    }
    codeEl.scrollTop = 0;
  }
}

function toggleMcpAdvancedDrawer(forceState = null) {
  const mainView = document.getElementById('mcpConnectMainView');
  const drawer = document.getElementById('mcpAdvancedDrawer');
  const btn = document.getElementById('mcpAdvToggleBtn');
  const label = document.getElementById('mcpAdvToggleLabel');
  if (!drawer || !mainView) return;
  const open = forceState === null ? (drawer.style.display === 'none') : Boolean(forceState);
  drawer.style.display = open ? 'flex' : 'none';
  mainView.style.display = open ? 'none' : 'flex';
  if (btn) btn.classList.toggle('is-open', open);
  if (label) label.textContent = open ? '返回配置' : '端口与工具';
}

async function copyMcpEndpointUrl() {
  const url = (_mcpStatusCache && _mcpStatusCache.endpoint_url) || 'http://localhost:18765/scenegif-mcp';
  try {
    await navigator.clipboard.writeText(url);
    showToast(`已复制本机地址：${url}`);
  } catch (e) {
    try {
      const ta = document.createElement('textarea');
      ta.value = url;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      showToast(`已复制本机地址：${url}`);
    } catch (e2) {
      showToast('复制失败，请手动复制地址');
    }
  }
}

async function copyMcpConfigJson() {
  const btn = document.getElementById('mcpCopyConfigBtn');
  const text = _mcpCurrentConfigRaw || (document.getElementById('mcpConfigCode') || {}).textContent || '';
  if (!text) return;
  const isPrompt = _mcpClientPreset === 'prompt';
  const defaultLabel = isPrompt ? '一键复制提示词' : '一键复制配置';
  const flashCopied = () => {
    if (!btn) return;
    btn.classList.add('is-copied');
    const sp = btn.querySelector('span');
    if (sp) sp.textContent = '已复制 ✓';
    setTimeout(() => {
      btn.classList.remove('is-copied');
      if (sp) sp.textContent = defaultLabel;
    }, 1600);
  };
  try {
    await navigator.clipboard.writeText(text);
    flashCopied();
    showToast(isPrompt ? '已复制通用编导提示词，直接发给 AI 即可' : '已复制 scenegif-mcp 配置 JSON');
  } catch (e) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      flashCopied();
      showToast(isPrompt ? '已复制通用编导提示词，直接发给 AI 即可' : '已复制 scenegif-mcp 配置 JSON');
    } catch (e2) {
      showToast('请手动框选上方内容并复制');
    }
  }
}

async function copyWorkbenchEditingRhythm(wbData, btnEl = null) {
  const data = wbData || currentWorkbenchData;
  const scenes = data && Array.isArray(data.scenes) ? data.scenes : [];
  if (!data || scenes.length === 0) {
    showToast('当前视频没有可导出的剪辑节奏数据');
    return;
  }

  const videoName = (data.video_filename || '参考视频').replace(/\.[^.]+$/, '');
  const jobId = data.job_id || '';
  const fmtPreciseTime = (sec) => {
    const s = Math.max(0, Number(sec) || 0);
    const mm = Math.floor(s / 60);
    const rem = s - mm * 60;
    return `${String(mm).padStart(2, '0')}:${rem < 10 ? '0' : ''}${rem.toFixed(2)}`;
  };

  const durs = [];
  const cutStarts = [];
  const counts = { fast: 0, brisk: 0, normal: 0, long: 0 };
  const openDurs = [];
  const firstHalfDurs = [];
  const secondHalfDurs = [];
  const totalDur = Math.max(
    Number(scenes[scenes.length - 1].end) || 0,
    scenes.reduce((acc, s) => acc + (Number(s.duration) || 0), 0)
  );
  const halfPoint = totalDur / 2;

  const cutRows = scenes.map((s, idx) => {
    const sIdx = Number(s.index) || (idx + 1);
    const start = Number((Number(s.start) || 0).toFixed(2));
    const end = Number((Number(s.end) || (start + (Number(s.duration) || 0))).toFixed(2));
    const dur = Number((Number(s.duration) || Math.max(0, end - start)).toFixed(2));
    const tier = _getShotSpeedTier(dur);
    const tierName = WB_SHOT_SPEED_META[tier].name;
    counts[tier] += 1;
    durs.push(dur);
    cutStarts.push(start);
    if (start < 3.5) openDurs.push(dur);
    if (start + dur / 2 <= halfPoint) firstHalfDurs.push(dur);
    else secondHalfDurs.push(dur);

    const rawTags = Array.isArray(s.tags)
      ? s.tags
      : String(s.tags || '').split(/[,，、;；|]+/).map(x => x.trim()).filter(Boolean);
    const visualTags = rawTags
      .filter(t => !t.startsWith('文案:') && !t.startsWith('文案：'))
      .map(t => t.replace(/^画面[:：]/, '').trim())
      .filter(Boolean);
    const hasSpeech = Boolean((s.text || '').trim());
    const roleHints = [];
    if (start < 3.5) roleHints.push('前3秒');
    if (idx === scenes.length - 1) roleHints.push('结尾');
    if (dur < 1.5) roleHints.push('快切冲击');
    else if (dur > 5.0) roleHints.push('长镜停留');

    return {
      sIdx, start, end, dur, tierName, visualTags, hasSpeech,
      vfxTag: String(s.vfx_tag || '').trim(),
      roleText: roleHints.length ? roleHints.join('/') : '常规推进',
    };
  });

  const sortedDurs = [...durs].sort((a, b) => a - b);
  const mid = Math.floor(sortedDurs.length / 2);
  const medianDur = sortedDurs.length % 2 === 1
    ? sortedDurs[mid]
    : (sortedDurs[mid - 1] + sortedDurs[mid]) / 2;
  const avgDur = totalDur / scenes.length;
  const cutsPerMin = totalDur > 0.5 ? (scenes.length / (totalDur / 60)) : 0;
  const pct = (n) => `${((n / scenes.length) * 100).toFixed(0)}%`;
  const avgOf = (arr) => arr.length ? (arr.reduce((a, b) => a + b, 0) / arr.length) : 0;

  const arcParts = [];
  if (openDurs.length) {
    const oa = avgOf(openDurs);
    arcParts.push(`前3秒 ${openDurs.length} 镜(${WB_SHOT_SPEED_META[_getShotSpeedTier(oa)].name} ${oa.toFixed(2)}s/镜)`);
  }
  if (firstHalfDurs.length) {
    const fa = avgOf(firstHalfDurs);
    arcParts.push(`前半段 ${WB_SHOT_SPEED_META[_getShotSpeedTier(fa)].name}(${fa.toFixed(2)}s/镜)`);
  }
  if (secondHalfDurs.length) {
    const sa = avgOf(secondHalfDurs);
    arcParts.push(`后半段 ${WB_SHOT_SPEED_META[_getShotSpeedTier(sa)].name}(${sa.toFixed(2)}s/镜)`);
  }

  const shifts = [];
  for (let i = 1; i < cutRows.length; i++) {
    const prev = cutRows[i - 1];
    const cur = cutRows[i];
    if ((prev.dur < 1.5 && cur.dur >= 3.5) || (prev.dur >= 3.5 && cur.dur < 1.5) ||
        (prev.dur > 0 && (cur.dur / prev.dur >= 3 || prev.dur / Math.max(cur.dur, 0.1) >= 3))) {
      shifts.push(`- ${fmtPreciseTime(cur.start)}（#${prev.sIdx}→#${cur.sIdx}）：${prev.tierName}(${prev.dur}s) → ${cur.tierName}(${cur.dur}s)（${cur.dur > prev.dur ? '减速停留' : '骤然加速'}）`);
    }
  }

  const timelineLines = cutRows.map(r => {
    const vPart = r.visualTags.length ? ` | 画面:${r.visualTags.join('、')}` : '';
    const vfxPart = r.vfxTag ? ` | 特效:${r.vfxTag}` : '';
    const spPart = r.hasSpeech ? ' | 有口播' : ' | 无口播';
    return `#${String(r.sIdx).padStart(2, '0')} | ${fmtPreciseTime(r.start)}-${fmtPreciseTime(r.end)} (${r.dur.toFixed(2)}s) | ${r.tierName} | ${r.roleText}${vPart}${vfxPart}${spPart}`;
  });

  const machineJson = JSON.stringify({
    job_id: jobId,
    mcp_tool: 'get_editing_rhythm',
    total_duration_sec: Number(totalDur.toFixed(2)),
    scene_count: scenes.length,
    cut_timestamps_sec: cutStarts,
    cut_durations_sec: durs,
  });

  const output = [
    `【SceneGIF 剪辑节奏参考蓝图｜仅参考下刀节拍与切镜结构，不照搬原片文案】`,
    `参考视频：《${videoName}》（ID: ${jobId}）`,
    ``,
    `一、全片剪辑节奏指标`,
    `- 总时长：${totalDur.toFixed(2)} 秒 · 总切镜：${scenes.length} 刀 · 频率：${cutsPerMin.toFixed(1)} 刀/分钟`,
    `- 镜长统计：平均 ${avgDur.toFixed(2)}s · 中位 ${medianDur.toFixed(2)}s · 最短 ${sortedDurs[0].toFixed(2)}s · 最长 ${sortedDurs[sortedDurs.length - 1].toFixed(2)}s`,
    `- 4 档分布：快切(<1.5s) ${counts.fast}镜(${pct(counts.fast)}) ｜ 偏快(1.5~3s) ${counts.brisk}镜(${pct(counts.brisk)}) ｜ 常规(3~5s) ${counts.normal}镜(${pct(counts.normal)}) ｜ 长镜头(>5s) ${counts.long}镜(${pct(counts.long)})`,
    `- 节奏曲线：${arcParts.join(' → ') || '单镜平推'}`,
    ...(shifts.length ? [``, `二、关键快慢切拐点`, ...shifts.slice(0, 6)] : []),
    ``,
    `${shifts.length ? '三' : '二'}、逐刀切点时间轴`,
    ...timelineLines,
    ``,
    `${shifts.length ? '四' : '三'}、机器可解析切点 JSON（供剪映 / 剪辑 AI 直接按秒卡点）`,
    machineJson,
  ].join('\n');

  const flashBtn = () => {
    if (!btnEl) return;
    btnEl.classList.add('is-copied');
    const sp = btnEl.querySelector('span');
    if (sp) sp.textContent = '已复制 ✓';
    clearTimeout(btnEl._copyTimer);
    btnEl._copyTimer = setTimeout(() => {
      btnEl.classList.remove('is-copied');
      if (sp) sp.textContent = '导出节奏';
    }, 1600);
  };

  try {
    await navigator.clipboard.writeText(output);
    flashBtn();
    showToast('已复制纯剪辑节奏蓝图（含精确切点与 JSON），可直接发给剪辑 AI');
  } catch (e) {
    try {
      const ta = document.createElement('textarea');
      ta.value = output;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      flashBtn();
      showToast('已复制纯剪辑节奏蓝图（含精确切点与 JSON），可直接发给剪辑 AI');
    } catch (e2) {
      showToast('复制失败，请稍后重试');
    }
  }
}

async function copyWorkbenchMcpPrompt(wbData, btnEl = null) {
  const data = wbData || currentWorkbenchData;
  if (!data) {
    showToast('当前没有已加载的分镜视频');
    return;
  }
  if (!_mcpDefaultProduct && _mcpProductsCache.length === 0) {
    try {
      await refreshMcpProducts();
    } catch (e) {}
  }
  const url = (_mcpStatusCache && _mcpStatusCache.endpoint_url) || 'http://localhost:18765/scenegif-mcp';
  const jobId = data.job_id || '';
  const videoName = (data.video_filename || '当前参考视频').replace(/\.[^.]+$/, '');
  const scenes = Array.isArray(data.scenes) ? data.scenes : [];
  const totalDur = scenes.reduce((acc, s) => acc + (Number(s.duration) || 0), 0);
  const spokenChars = scenes
    .map(s => (s.text || s.golden_quote || '').trim())
    .join('')
    .replace(/\s+/g, '').length;
  const hookIndices = scenes
    .filter(s => typeof _isHook3sScene === 'function' && _isHook3sScene(s))
    .map(s => s.index)
    .filter(n => Number.isFinite(n));
  const frameIndices = hookIndices.length > 0 ? hookIndices.slice(0, 4) : [1, 2, 3].slice(0, Math.max(1, scenes.length));
  const prod = typeof _getEffectiveScriptPromptProduct === 'function'
    ? _getEffectiveScriptPromptProduct()
    : (_mcpDefaultProduct || '我的产品');
  const mimicPct = typeof _getScriptsMimicPercent === 'function' ? _getScriptsMimicPercent() : 50;
  const mimicRule = typeof _buildMimicryRuleLine === 'function' ? _buildMimicryRuleLine(mimicPct) : '';
  const promptText = `你是资深带货编导，已连接 SceneGIF MCP（${url}），为「${prod}」写一篇自然流畅、能直接面对镜头念的完整口播。

【选稿】
先调 list_product_profiles 读取目标产品档案，锁定大类（护肤/彩妆）及细分剂型或赛道。
调用 get_spoken_scripts(job_ids=["${jobId}"]) 通读指定主参考《${videoName}》完整原稿；复核其主推产品是否与目标产品同大类且同细分赛道，跨类、混类或无法判断请直接提醒我换稿，不要硬套。

【模仿度 ${mimicPct}%】
${mimicRule}
品类隔离优先于模仿度，正文不得混入其他品类的痛点、使用场景、功效及转化话术。

【成稿】
全文统一口吻与说服逻辑，自然衔接，避免机械短句；严守产品事实与禁用词，不残留竞品信息。
只输出自然分段的口播正文（不解释、不标镜头、不制表），写完复核品类后调用 save_new_script(title="简短归档标签（不照搬首句）", spoken_script, product_name="${prod}", mimic_pct=${mimicPct}, hook_strategy="主稿《${videoName}》｜沿用前3秒「原句」", primary_job_id="${jobId}", source_job_ids=["${jobId}"], export_format="none") 保存纯正文。`;

  const flashBtn = () => {
    if (!btnEl) return;
    btnEl.classList.add('is-copied');
    const sp = btnEl.querySelector('span');
    if (sp) sp.textContent = '已复制 ✓';
    clearTimeout(btnEl._copyTimer);
    btnEl._copyTimer = setTimeout(() => {
      btnEl.classList.remove('is-copied');
      if (sp) sp.textContent = 'AI 仿写提示词';
    }, 1600);
  };

  try {
    await navigator.clipboard.writeText(promptText);
    flashBtn();
    showToast('已复制本片专属 AI 仿写提示词，直接粘贴给豆包 / Claude / Cursor 即可');
  } catch (e) {
    try {
      const ta = document.createElement('textarea');
      ta.value = promptText;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      flashBtn();
      showToast('已复制本片专属 AI 仿写提示词，直接粘贴给豆包 / Claude / Cursor 即可');
    } catch (e2) {
      showToast('复制失败，请稍后重试');
    }
  }
}

async function copyMcpPromptExample() {
  const url = (_mcpStatusCache && _mcpStatusCache.endpoint_url) || 'http://localhost:18765/scenegif-mcp';
  const example = _buildMcpConfigForClient('prompt', url).code;
  try {
    await navigator.clipboard.writeText(example);
    showToast('已复制通用编导提示词（支持指定模仿 & 爆款混搭）');
  } catch (e) {
    showToast('复制失败，请稍后重试');
  }
}

async function testMcpConnectivity() {
  const status = await refreshMcpStatus();
  if (!status || !status.running) {
    showToast('SceneGIF MCP 当前未开启，请先打开右侧开关');
    return;
  }
  try {
    const resp = await fetch(status.endpoint_url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        jsonrpc: '2.0',
        id: 1,
        method: 'initialize',
        params: {
          protocolVersion: '2025-03-26',
          capabilities: {},
          clientInfo: { name: 'SceneGIF 自检', version: '1.0' }
        }
      })
    });
    const d = await resp.json();
    if (d && d.result && d.result.serverInfo) {
      showToast(`连通成功：${d.result.serverInfo.name} (v${d.result.serverInfo.version}) 运行正常`);
      refreshMcpStatus();
    } else {
      showToast('连通异常，请检查本地端口');
    }
  } catch (e) {
    showToast(`连通检测失败：${e.message || '请确认服务已开启'}`);
  }
}

async function handleToggleMcpEnabled(enabled) {
  try {
    const resp = await fetch('/api/mcp/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: Boolean(enabled) })
    });
    const data = await resp.json();
    _renderMcpSidebarAndConnectUI(data);
    showToast(data.running ? '已开启 SceneGIF MCP 本地服务' : '已暂停 SceneGIF MCP 服务');
  } catch (e) {
    showToast('切换 MCP 状态失败');
  }
}

async function handleSaveMcpPort() {
  const inp = document.getElementById('mcpPortInput');
  const port = Number(inp ? inp.value : 18765);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    showToast('端口号需在 1024 ~ 65535 之间');
    return;
  }
  try {
    const resp = await fetch('/api/mcp/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ port })
    });
    const data = await resp.json();
    if (data.ok === false) {
      showToast(data.error || '保存端口失败');
      return;
    }
    _renderMcpSidebarAndConnectUI(data);
    showToast(`端口已更新为 ${data.port}，请重新复制配置`);
  } catch (e) {
    showToast('更新端口失败');
  }
}

function switchMcpModalTab(tab, animate = true) {
  const nextTab = (tab === 'products' || tab === 'scripts') ? tab : 'connect';
  _mcpActiveTab = nextTab;
  const map = {
    connect: { btn: 'mcpTabBtnConnect', panel: 'mcpTabPanelConnect' },
    products: { btn: 'mcpTabBtnProducts', panel: 'mcpTabPanelProducts' },
    scripts: { btn: 'mcpTabBtnScripts', panel: 'mcpTabPanelScripts' },
  };
  Object.keys(map).forEach(k => {
    const active = k === nextTab;
    const b = document.getElementById(map[k].btn);
    const p = document.getElementById(map[k].panel);
    if (b) {
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', active ? 'true' : 'false');
    }
    if (p) p.style.display = active ? 'flex' : 'none';
  });
  const tabGroup = document.getElementById('mcpCenterTabGroup');
  if (tabGroup && typeof _positionSegThumb === 'function') {
    _positionSegThumb(tabGroup, '.param-seg-btn.active', !animate);
  }
  if (nextTab === 'products') refreshMcpProducts();
  if (nextTab === 'scripts') refreshMcpScripts();
}

function openMcpModal(initialTab = 'connect') {
  const overlay = document.getElementById('mcpModalOverlay');
  if (!overlay) return;
  overlay.style.display = 'flex';
  toggleMcpAdvancedDrawer(false);
  switchMcpModalTab(initialTab, false);
  requestAnimationFrame(() => {
    const tabGroup = document.getElementById('mcpCenterTabGroup');
    if (tabGroup && typeof _positionSegThumb === 'function') {
      _positionSegThumb(tabGroup, '.param-seg-btn.active', true);
    }
  });
  refreshMcpStatus();
  refreshMcpProducts();
  refreshMcpScripts();
}

function closeMcpModal() {
  const overlay = document.getElementById('mcpModalOverlay');
  if (overlay) overlay.style.display = 'none';
}

// --- Multi-Product Profiles Tab ---
async function refreshMcpProducts() {
  try {
    const resp = await fetch('/api/mcp/products');
    if (!resp.ok) return;
    const data = await resp.json();
    _mcpProductsCache = Array.isArray(data.products) ? data.products : [];
    _mcpDefaultProduct = data.default_product || '';
    const pill = document.getElementById('mcpProductsCountPill');
    if (pill) pill.textContent = String(_mcpProductsCache.length);
    _renderMcpProductCategories(data.categories || []);
    renderMcpProductsList();
    if (typeof renderScriptsProductSidebar === 'function') renderScriptsProductSidebar();
    if (typeof renderScriptsComposeProductSelect === 'function') renderScriptsComposeProductSelect();
    if (typeof _syncScriptsPromptBarUI === 'function') _syncScriptsPromptBarUI();
    if (_mcpClientPreset === 'prompt') selectMcpClientPreset('prompt');
  } catch (e) {}
}

function _renderMcpProductCategories(categories) {
  const box = document.getElementById('mcpProductCatPills');
  if (!box) return;
  if (!categories || categories.length === 0) {
    box.style.display = 'none';
    _mcpProductCategoryFilter = '';
    return;
  }
  if (_mcpProductCategoryFilter && !categories.includes(_mcpProductCategoryFilter)) {
    _mcpProductCategoryFilter = '';
  }
  box.style.display = 'flex';
  const allCats = [''].concat(categories);
  box.innerHTML = allCats.map(c => {
    const label = c || '全部品类';
    const active = _mcpProductCategoryFilter === c ? ' active' : '';
    return `<button type="button" class="mcp-cat-chip${active}" onclick="setMcpProductCategory('${escapeJsString(c)}')">${escapeHtml(label)}</button>`;
  }).join('');
}

function setMcpProductCategory(cat) {
  _mcpProductCategoryFilter = cat || '';
  const cats = Array.from(new Set(_mcpProductsCache.map(p => p.category).filter(Boolean))).sort();
  _renderMcpProductCategories(cats);
  renderMcpProductsList();
}

function renderMcpProductsList() {
  const listEl = document.getElementById('mcpProductsList');
  if (!listEl) return;
  const q = ((document.getElementById('mcpProductSearchInput') || {}).value || '').trim().toLowerCase();
  const filtered = _mcpProductsCache.filter(p => {
    if (_mcpProductCategoryFilter && (p.category || '') !== _mcpProductCategoryFilter) return false;
    if (!q) return true;
    const hay = `${p.name || ''} ${p.category || ''} ${p.aliases || ''} ${p.points || ''} ${p.audience || ''} ${p.price || ''}`.toLowerCase();
    return hay.includes(q);
  });

  if (filtered.length === 0) {
    listEl.innerHTML = `
      <div class="mcp-empty-state">
        <div class="mcp-empty-icon">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/></svg>
        </div>
        <div class="mcp-empty-title">${_mcpProductsCache.length === 0 ? '还没有保存产品档案' : '没有匹配的产品档案'}</div>
        <div class="mcp-empty-sub">${_mcpProductsCache.length === 0 ? '点右上角「+ 新建产品」录入卖点与禁用词，或直接把产品介绍发给外部 AI 让它自动建档。' : '试试更换搜索关键词或切换到「全部品类」。'}</div>
      </div>`;
    return;
  }

  listEl.innerHTML = filtered.map(p => {
    const isDef = p.name === _mcpDefaultProduct || p.is_default;
    const catPill = p.category ? `<span class="model-card-tag">${escapeHtml(p.category)}</span>` : '';
    const defPill = isDef ? `<span class="model-card-tag is-rec">默认</span>` : '';
    const chips = [];
    if (p.aliases) chips.push(`<span class="mcp-meta-chip"><strong>简称</strong>${escapeHtml(p.aliases)}</span>`);
    if (p.price) chips.push(`<span class="mcp-meta-chip"><strong>机制</strong>${escapeHtml(p.price)}</span>`);
    if (p.audience) chips.push(`<span class="mcp-meta-chip"><strong>人群</strong>${escapeHtml(p.audience)}</span>`);
    if (p.forbidden) chips.push(`<span class="mcp-meta-chip is-warn"><strong>禁用词</strong>${escapeHtml(p.forbidden)}</span>`);
    const safeNameJs = escapeJsString(p.name);
    return `
      <div class="mcp-item-card${isDef ? ' is-default' : ''}">
        <div class="mcp-item-head">
          <div class="mcp-item-title-wrap">
            <span class="mcp-item-title">${escapeHtml(p.name)}</span>
            ${defPill}${catPill}
          </div>
          <div class="mcp-item-actions">
            ${isDef ? '' : `<button type="button" class="model-card-btn" onclick="setMcpDefaultProduct('${safeNameJs}')">设为默认</button>`}
            <button type="button" class="model-card-btn" onclick="editMcpProductByName('${safeNameJs}', false)">编辑</button>
            <button type="button" class="model-card-btn" onclick="editMcpProductByName('${safeNameJs}', true)" title="复制一份快速改款或建大促版">复制</button>
            <button type="button" class="model-card-btn" onclick="deleteMcpProductByName('${safeNameJs}')">删除</button>
          </div>
        </div>
        ${p.points ? `<div class="mcp-item-desc">${escapeHtml(p.points)}</div>` : ''}
        ${chips.length ? `<div class="mcp-meta-chips">${chips.join('')}</div>` : ''}
      </div>
    `;
  }).join('');
}

function openMcpProductEditor(prod = null, asClone = false) {
  const card = document.getElementById('mcpProductEditorCard');
  if (!card) return;
  card.style.display = 'block';
  const titleEl = document.getElementById('mcpProdEditorTitle');
  const origEl = document.getElementById('mcpProdOriginalName');
  const nameEl = document.getElementById('mcpProdName');
  const catEl = document.getElementById('mcpProdCategory');
  const aliasEl = document.getElementById('mcpProdAliases');
  const priceEl = document.getElementById('mcpProdPrice');
  const audEl = document.getElementById('mcpProdAudience');
  const forbEl = document.getElementById('mcpProdForbidden');
  const ptsEl = document.getElementById('mcpProdPoints');
  const defEl = document.getElementById('mcpProdSetDefault');

  if (prod && !asClone) {
    if (titleEl) titleEl.textContent = `编辑产品：${prod.name}`;
    if (origEl) origEl.value = prod.name || '';
    if (nameEl) nameEl.value = prod.name || '';
  } else if (prod && asClone) {
    if (titleEl) titleEl.textContent = `复制新建（基于：${prod.name}）`;
    if (origEl) origEl.value = '';
    if (nameEl) nameEl.value = `${prod.name}-新版`;
  } else {
    if (titleEl) titleEl.textContent = '新建产品档案';
    if (origEl) origEl.value = '';
    if (nameEl) nameEl.value = '';
  }
  if (catEl) catEl.value = prod ? (prod.category || '') : '';
  if (aliasEl) aliasEl.value = prod ? (prod.aliases || '') : '';
  if (priceEl) priceEl.value = prod ? (prod.price || '') : '';
  if (audEl) audEl.value = prod ? (prod.audience || '') : '';
  if (forbEl) forbEl.value = prod ? (prod.forbidden || '') : '';
  if (ptsEl) ptsEl.value = prod ? (prod.points || '') : '';
  if (defEl) defEl.checked = prod ? (!asClone && (prod.name === _mcpDefaultProduct || Boolean(prod.is_default))) : (_mcpProductsCache.length === 0);
  if (nameEl) nameEl.focus();
}

function closeMcpProductEditor() {
  const card = document.getElementById('mcpProductEditorCard');
  if (card) card.style.display = 'none';
}

function editMcpProductByName(name, asClone = false) {
  const found = _mcpProductsCache.find(p => p.name === name);
  if (found) openMcpProductEditor(found, asClone);
}

async function submitMcpProductEditor() {
  const name = ((document.getElementById('mcpProdName') || {}).value || '').trim();
  if (!name) {
    showToast('请填写产品名称');
    return;
  }
  const payload = {
    name,
    original_name: ((document.getElementById('mcpProdOriginalName') || {}).value || '').trim(),
    category: ((document.getElementById('mcpProdCategory') || {}).value || '').trim(),
    aliases: ((document.getElementById('mcpProdAliases') || {}).value || '').trim(),
    price: ((document.getElementById('mcpProdPrice') || {}).value || '').trim(),
    audience: ((document.getElementById('mcpProdAudience') || {}).value || '').trim(),
    forbidden: ((document.getElementById('mcpProdForbidden') || {}).value || '').trim(),
    points: ((document.getElementById('mcpProdPoints') || {}).value || '').trim(),
    set_as_default: Boolean((document.getElementById('mcpProdSetDefault') || {}).checked),
  };
  try {
    const resp = await fetch('/api/mcp/products/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const d = await resp.json();
    if (!d.ok) throw new Error(d.error || '保存失败');
    closeMcpProductEditor();
    showToast(`产品档案「${name}」已保存，外部 AI 实时可读`);
    await refreshMcpProducts();
    if (typeof loadRewriteProducts === 'function') loadRewriteProducts();
  } catch (e) {
    showToast(`保存失败：${e.message}`);
  }
}

async function setMcpDefaultProduct(name) {
  try {
    await fetch('/api/mcp/products/set-default', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    });
    showToast(`已将「${name}」设为默认产品`);
    await refreshMcpProducts();
  } catch (e) {}
}

async function deleteMcpProductByName(name) {
  const ok = await showAppConfirm(
    `确定删除产品档案「${name}」吗？`,
    { confirmText: '删除档案', danger: true }
  );
  if (!ok) return;
  try {
    const resp = await fetch('/api/mcp/products/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    });
    if (!resp.ok) throw new Error('删除请求失败');
    showToast(`已删除产品「${name}」`);
    await refreshMcpProducts();
    if (typeof loadRewriteProducts === 'function') loadRewriteProducts();
  } catch (e) {
    showToast(`删除失败：${e.message || '请稍后重试'}`);
  }
}

// --- AI Saved Scripts Tab + Dedicated Two-Zone Studio (#viewScripts) ---
let _mainScriptsProductFilter = '全部';
let _scriptsComposeProduct = '';
let _scriptsUsePatterns = false;
let _scriptsPromptUserDirty = false;
let _scriptsSelectedRefIds = []; // Ordered list: index 0 is the primary lead video!
const SCRIPT_MIMIC_PCT_KEY = 'scenegif_script_mimic_pct';
let _scriptsMimicPct = (() => {
  try {
    const raw = localStorage.getItem(SCRIPT_MIMIC_PCT_KEY);
    if (raw !== null && raw !== '') {
      const v = Number(raw);
      if (Number.isFinite(v) && v >= 0 && v <= 100) return Math.round(v / 10) * 10;
    }
  } catch (e) {}
  return 50;
})();
const _expandedScriptShotIds = new Set();
const _expandedScriptStrategyIds = new Set();
const _scriptDraftMap = new Map();
let _activeMainScriptId = '';
let _lastKnownNewestScriptId = '';

function _getScriptsMimicPercent() {
  return _scriptsMimicPct;
}

function _getMimicryLabel(pct) {
  if (pct <= 0) return '仅借结构·用我卖点';
  if (pct <= 30) return '借结构与开头·原创为主';
  if (pct <= 60) return '保留节奏·重写卖点';
  if (pct < 100) return '贴近句式·按品替换';
  return '只换产品和USP';
}

function _buildMimicryRuleLine(pct) {
  const p = Math.max(0, Math.min(100, Number(pct) || 0));
  if (p === 0) {
    return '0%（仅借结构）：仅借同品类参考的叙事结构，场景、措辞和购买理由全部围绕目标产品原创；不要自编算术设问或像念商品标题。';
  }
  if (p <= 30) {
    return `${p}%（低模仿）：保留同品类主稿的叙事顺序与前3秒留人钩子套路（如反常识/痛点/价格反差），严禁前3秒硬塞品牌参数或自编脑筋急转弯，其余内容围绕目标产品原创。`;
  }
  if (p <= 60) {
    return `${p}%（融合改写）：前3秒严格沿用主稿的黄金钩子句式与留人逻辑（原片怎么留人就照样留人，严禁前3秒硬抛产品参数或自编算术设问），中后段保留情绪转折与节奏并用目标产品卖点重写；辅稿仅借说服角度，严禁分段硬拼。`;
  }
  if (p < 100) {
    return `${p}%（高度贴近）：前3秒严格沿用主稿黄金钩子句式，保留主稿大部分句式节奏、转折衔接与口吻，按目标产品卖点自然替换内容；严禁自编生硬设问。`;
  }
  return '100%（贴身换品）：仅用同品类主稿，前3秒及全文逐句贴近原稿语序、句式、停顿与口吻；替换产品及关联事实，不适用于目标品类的表达必须重写。';
}

function setScriptsMimicPercent(val) {
  const pct = Math.max(0, Math.min(100, Math.round((Number(val) || 0) / 10) * 10));
  _scriptsMimicPct = pct;
  _scriptsPromptUserDirty = false;
  try {
    localStorage.setItem(SCRIPT_MIMIC_PCT_KEY, String(pct));
  } catch (e) {}
  _syncScriptsPromptBarUI(true);
  renderScriptsRefVideoPicker();
}

function setScriptsComposeProduct(val) {
  _scriptsComposeProduct = String(val || '').trim();
  _scriptsPromptUserDirty = false;
  _syncScriptsPromptBarUI(true);
}

function toggleScriptsUsePatterns(checked) {
  _scriptsUsePatterns = Boolean(checked);
  _scriptsPromptUserDirty = false;
  _syncScriptsPromptBarUI(true);
}

function toggleScriptsRefVideo(jobId) {
  const jid = String(jobId || '').trim();
  if (!jid) return;
  const idx = _scriptsSelectedRefIds.indexOf(jid);
  if (idx >= 0) {
    _scriptsSelectedRefIds.splice(idx, 1);
  } else {
    if (_scriptsSelectedRefIds.length >= 5) {
      showToast('最多选择 5 条参考视频（1 主稿 + 4 辅参考）');
      return;
    }
    _scriptsSelectedRefIds.push(jid);
  }
  _scriptsPromptUserDirty = false;
  renderScriptsRefVideoPicker();
  _syncScriptsPromptBarUI(true);
}

function setScriptsPrimaryRefVideo(jobId, ev) {
  if (ev) ev.stopPropagation();
  const jid = String(jobId || '').trim();
  const idx = _scriptsSelectedRefIds.indexOf(jid);
  if (idx > 0) {
    _scriptsSelectedRefIds.splice(idx, 1);
    _scriptsSelectedRefIds.unshift(jid);
    _scriptsPromptUserDirty = false;
    renderScriptsRefVideoPicker();
    _syncScriptsPromptBarUI(true);
  }
}

function clearScriptsRefSelection() {
  _scriptsSelectedRefIds = [];
  _scriptsPromptUserDirty = false;
  renderScriptsRefVideoPicker();
  _syncScriptsPromptBarUI(true);
}

function _getEffectiveScriptPromptProduct() {
  if (_scriptsComposeProduct) return _scriptsComposeProduct;
  return _mcpDefaultProduct || '我的产品';
}

function renderScriptsComposeProductSelect() {
  const sel = document.getElementById('scriptsComposeProductSelect');
  if (!sel) return;
  const names = [];
  (_mcpProductsCache || []).forEach(p => {
    if (p && p.name && !names.includes(p.name)) names.push(p.name);
  });
  if (!_scriptsComposeProduct && _mcpDefaultProduct) {
    _scriptsComposeProduct = _mcpDefaultProduct;
  }
  if (_scriptsComposeProduct && !names.includes(_scriptsComposeProduct)) {
    names.unshift(_scriptsComposeProduct);
  }
  if (names.length === 0) {
    sel.innerHTML = `<option value="">产品：未建档（点左侧管理产品）</option>`;
  } else {
    sel.innerHTML = names.map(n =>
      `<option value="${escapeHtml(n)}" ${n === _scriptsComposeProduct ? 'selected' : ''}>写稿产品：${escapeHtml(n)}</option>`
    ).join('');
  }
}

function _updateScriptsRefToggleLabel() {
  const wrap = document.getElementById('scriptsRefPickerWrap');
  const btn = document.getElementById('scriptsRefPickerToggleBtn');
  if (!btn) return;
  const isOpen = wrap && wrap.style.display !== 'none';
  const cnt = _scriptsSelectedRefIds.length;
  const arrow = isOpen ? '▴' : '▾';
  btn.textContent = cnt > 0 ? `已指定 ${cnt} 条 ${arrow}` : `指定参考(可选) ${arrow}`;
}

function toggleScriptsRefPicker() {
  const wrap = document.getElementById('scriptsRefPickerWrap');
  if (!wrap) return;
  const nextOpen = wrap.style.display === 'none';
  wrap.style.display = nextOpen ? 'flex' : 'none';
  if (nextOpen) renderScriptsRefVideoPicker();
  _updateScriptsRefToggleLabel();
}

function renderScriptsRefVideoPicker() {
  const listEl = document.getElementById('scriptsRefVideoList');
  const pillEl = document.getElementById('scriptsRefModePill');
  const clearBtn = document.getElementById('scriptsRefClearBtn');
  if (!listEl) return;

  const jobs = Array.isArray(historyJobsCache) ? historyJobsCache : [];
  const validSet = new Set(jobs.map(j => j.job_id));
  _scriptsSelectedRefIds = _scriptsSelectedRefIds.filter(id => validSet.has(id));
  _updateScriptsRefToggleLabel();

  const pct = _getScriptsMimicPercent();
  const selCount = _scriptsSelectedRefIds.length;
  if (clearBtn) clearBtn.style.display = selCount > 0 ? 'inline-block' : 'none';
  if (pillEl) {
    if (selCount === 0) {
      pillEl.textContent = '未指定（AI 按品类卖点自动挑）';
    } else if (selCount === 1 || pct === 100) {
      pillEl.textContent = pct === 100 && selCount > 1
        ? `100% 模仿度 · 仅使用主稿`
        : `单篇仿写 · 已锁定主稿`;
    } else {
      pillEl.textContent = `一主多辅 · 1 主稿 + ${selCount - 1} 辅参考`;
    }
  }

  const q = ((document.getElementById('scriptsRefSearchInput') || {}).value || '').trim().toLowerCase();
  const filtered = jobs.filter(j => {
    if (!q) return true;
    return `${j.video_filename || ''} ${j.search_text || ''}`.toLowerCase().includes(q);
  });

  // Sort selected chips first (lead at index 0), then recent videos
  const selOrder = new Map(_scriptsSelectedRefIds.map((id, i) => [id, i]));
  const ordered = [...filtered].sort((a, b) => {
    const ia = selOrder.has(a.job_id) ? selOrder.get(a.job_id) : 9999;
    const ib = selOrder.has(b.job_id) ? selOrder.get(b.job_id) : 9999;
    return ia - ib;
  }).slice(0, 24);

  if (ordered.length === 0) {
    listEl.innerHTML = `<span style="font-size:11.5px;color:var(--text-tertiary);">暂无已拆解视频，请先到「视频拆解」拆解参考爆款</span>`;
    return;
  }

  listEl.innerHTML = ordered.map(j => {
    const jid = String(j.job_id || '');
    const shortName = (j.video_filename || '视频').replace(/\.(mp4|mov|mkv|webm|m4v|avi)$/i, '').slice(0, 18);
    const selPos = _scriptsSelectedRefIds.indexOf(jid);
    const isSel = selPos >= 0;
    const isLead = selPos === 0;
    const leadBadge = isLead
      ? `<span class="scripts-lead-tag">主稿</span>`
      : (isSel ? `<span class="scripts-set-lead-btn" onclick="setScriptsPrimaryRefVideo('${escapeJsString(jid)}', event)" title="将此视频设为主稿">设主稿</span>` : '');
    return `
      <div class="scripts-ref-chip ${isSel ? 'is-selected' : ''} ${isLead ? 'is-lead' : ''}" onclick="toggleScriptsRefVideo('${escapeJsString(jid)}')" title="${escapeHtml(j.video_filename || '')}">
        ${leadBadge}
        <span class="scripts-ref-chip-name">${escapeHtml(shortName)}</span>
      </div>
    `;
  }).join('');
}

function _buildScriptsStudioPrompt() {
  const url = (_mcpStatusCache && _mcpStatusCache.endpoint_url) || 'http://localhost:18765/scenegif-mcp';
  const prod = _getEffectiveScriptPromptProduct();
  const pct = _getScriptsMimicPercent();
  const ruleLine = _buildMimicryRuleLine(pct);

  const jobsById = new Map((historyJobsCache || []).map(j => [j.job_id, j]));
  const selIds = _scriptsSelectedRefIds.filter(id => jobsById.has(id));
  const leadId = selIds[0] || '';
  const auxIds = pct === 100 ? [] : selIds.slice(1);
  const useIds = pct === 100 ? (leadId ? [leadId] : []) : selIds;

  let refStep = '';
  if (leadId) {
    const leadName = (jobsById.get(leadId).video_filename || '').replace(/\.[^.]+$/, '');
    if (auxIds.length > 0) {
      const auxNames = auxIds.map(id => `《${(jobsById.get(id).video_filename || '').replace(/\.[^.]+$/, '')}》`).join('、');
      refStep = `调用 get_spoken_scripts(job_ids=${JSON.stringify(useIds)}) 通读指定原稿（首条《${leadName}》为主参考，其余 ${auxNames} 为辅参考）。若指定主稿跨类，请先提醒我换稿，不要擅自替换。`;
    } else {
      refStep = `调用 get_spoken_scripts(job_ids=["${leadId}"]) 通读指定主参考《${leadName}》完整原稿；若该主稿跨类，请先提醒我换稿。`;
    }
  } else if (pct === 100) {
    refStep = `调用 list_videos(category="目标细分品类", limit=20) 初筛（也可结合 query），再用 get_spoken_scripts(job_ids=[...]) 通读复核，只选 1 条同大类且同细分赛道最匹配的主参考（不要只看点赞）。`;
  } else {
    refStep = `调用 list_videos(category="目标细分品类", limit=20) 初筛（也可结合 query），再用 get_spoken_scripts(job_ids=[...]) 通读候选原稿，择优保留 1~5 条同大类且同细分赛道的合格参考，一主多辅（不要只看点赞）。`;
  }

  const patternStep = (_scriptsUsePatterns && pct < 100)
    ? '\n仅当复核合格的同品类参考不少于 2 条时，调用 analyze_viral_patterns(job_ids=[实际合格ID]) 提炼共性，否则跳过。'
    : '';

  return `你是资深带货编导，已连接 SceneGIF MCP（${url}），为「${prod}」写一篇自然流畅、能直接面对镜头念的完整口播。

【选稿】
先调 list_product_profiles 读取目标产品档案，锁定大类（护肤/彩妆）及细分剂型或赛道。
${refStep}
通读原稿后逐条复核主推产品，仅保留大类和细分赛道均一致的参考，跨类、混类或无法判断的一律剔除，宁缺毋滥；指定参考同样适用，无合格参考时先询问。${patternStep}

【模仿度 ${pct}%】
${ruleLine}
品类隔离优先于模仿度，正文不得混入其他品类的痛点、使用场景、功效及转化话术。

【成稿】
全文统一口吻与说服逻辑，自然衔接，避免机械短句；严守产品事实与禁用词，不残留竞品信息。
只输出自然分段的口播正文（不解释、不标镜头、不制表），写完复核品类后调用 save_new_script(title="简短归档标签（不照搬首句）", spoken_script, product_name="${prod}", mimic_pct=${pct}, hook_strategy="主稿《原片名》｜沿用前3秒「原句」", primary_job_id=实际主稿ID, source_job_ids=[实际合格ID], export_format="none") 保存纯正文。`;
}

function markScriptsPromptPreviewDirty() {
  _scriptsPromptUserDirty = true;
}

function _syncScriptsPromptBarUI(forceOverwrite = false) {
  renderScriptsComposeProductSelect();
  const pct = _getScriptsMimicPercent();
  const rangeEl = document.getElementById('scriptsMimicRange');
  if (rangeEl) {
    rangeEl.value = String(pct);
    rangeEl.style.setProperty('--mimic-pct', `${pct}%`);
  }
  const badgeEl = document.getElementById('scriptsMimicBadge');
  if (badgeEl) {
    badgeEl.textContent = `${pct}% · ${_getMimicryLabel(pct)}`;
  }
  const patChk = document.getElementById('scriptsUsePatternsChk');
  if (patChk) patChk.checked = _scriptsUsePatterns;
  const ta = document.getElementById('scriptsPromptPreviewText');
  if (ta && (forceOverwrite || !_scriptsPromptUserDirty)) {
    ta.value = _buildScriptsStudioPrompt();
  }
}

function toggleScriptsPromptPreview() {
  const wrap = document.getElementById('scriptsPromptPreviewWrap');
  const btn = document.getElementById('scriptsPromptPreviewToggleBtn');
  if (!wrap) return;
  const nextOpen = wrap.style.display === 'none';
  wrap.style.display = nextOpen ? 'block' : 'none';
  if (btn) btn.textContent = nextOpen ? '收起预览 ▴' : '预览 ▾';
  if (nextOpen) _syncScriptsPromptBarUI(false);
}

async function copyScriptsStudioPrompt(btnEl = null) {
  const wrap = document.getElementById('scriptsPromptPreviewWrap');
  const ta = document.getElementById('scriptsPromptPreviewText');
  const text = (wrap && wrap.style.display !== 'none' && ta && ta.value.trim())
    ? ta.value.trim()
    : _buildScriptsStudioPrompt();
  const selCnt = _scriptsSelectedRefIds.length;
  const refHint = selCnt === 0 ? 'AI按品类卖点挑稿' : (selCnt === 1 || _scriptsMimicPct === 100 ? '单主稿' : `1主${selCnt - 1}辅`);
  const ok = await copyToClipboard(text, `✨ 已复制写稿提示词（模仿度 ${_scriptsMimicPct}% · ${refHint} · 产品：${_getEffectiveScriptPromptProduct()}）`);
  if (ok && btnEl) {
    const sp = btnEl.querySelector('span') || btnEl;
    const orig = sp.textContent;
    sp.textContent = '已复制 ✓';
    clearTimeout(btnEl._cpTimer);
    btnEl._cpTimer = setTimeout(() => { sp.textContent = orig; }, 1500);
  }
}

function setMainScriptsProductFilter(prodName) {
  _mainScriptsProductFilter = prodName || '全部';
  renderScriptsProductSidebar();
  renderMainScriptsView();
}

function toggleScriptShotsTable(scriptId) {
  if (_expandedScriptShotIds.has(scriptId)) _expandedScriptShotIds.delete(scriptId);
  else _expandedScriptShotIds.add(scriptId);
  renderActiveMainScriptDetail();
}

function toggleScriptStrategyNote(scriptId) {
  if (_expandedScriptStrategyIds.has(scriptId)) _expandedScriptStrategyIds.delete(scriptId);
  else _expandedScriptStrategyIds.add(scriptId);
  renderActiveMainScriptDetail();
}

function selectMainScript(scriptId) {
  const sid = String(scriptId || '');
  if (!sid || sid === _activeMainScriptId) return;
  _activeMainScriptId = sid;
  const listEl = document.getElementById('scriptsMainList');
  if (listEl) {
    listEl.querySelectorAll('.script-list-item').forEach(el => {
      el.classList.toggle('is-active', el.dataset.scriptId === sid);
    });
  }
  renderActiveMainScriptDetail();
}

function handleScriptInlineEdit(scriptId) {
  const ta = document.getElementById(`script-editor-${scriptId}`);
  const orig = (_mcpScriptsCache || []).find(s => s.id === scriptId);
  const origText = (orig && orig.spoken_script ? orig.spoken_script : '').trim();
  const curText = ta ? ta.value : '';
  const isDirty = curText.trim() !== origText;
  if (isDirty) _scriptDraftMap.set(scriptId, curText);
  else _scriptDraftMap.delete(scriptId);
  const saveBtn = document.getElementById(`script-save-btn-${scriptId}`);
  const saveAsBtn = document.getElementById(`script-saveas-btn-${scriptId}`);
  if (saveBtn) saveBtn.style.display = isDirty ? 'inline-flex' : 'none';
  if (saveAsBtn) saveAsBtn.style.display = isDirty ? 'inline-flex' : 'none';
  const dot = document.getElementById(`script-draft-dot-${scriptId}`);
  if (dot) dot.style.display = isDirty ? 'inline' : 'none';
}

async function saveEditedMainScript(scriptId, saveAsNew = false) {
  const ta = document.getElementById(`script-editor-${scriptId}`);
  if (!ta) return;
  const newSpoken = ta.value.trim();
  if (!newSpoken) {
    showToast('脚本正文不能为空');
    return;
  }
  const orig = (_mcpScriptsCache || []).find(s => s.id === scriptId);
  const newTitle = saveAsNew && orig ? `${orig.title || '新脚本'}（微调版）` : (orig ? orig.title : undefined);
  try {
    const resp = await fetch('/api/mcp/scripts/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        script_id: scriptId,
        title: newTitle,
        spoken_script: newSpoken,
        save_as_new: Boolean(saveAsNew),
      })
    });
    const d = await resp.json();
    if (!resp.ok || !d.ok) throw new Error(d.error || '保存失败');
    _scriptDraftMap.delete(scriptId);
    showToast(saveAsNew ? '已另存为新微调稿 ✓' : '脚本微调已保存 ✓');
    await refreshMcpScripts();
  } catch (e) {
    showToast(`保存失败：${e.message}`);
  }
}

function renderScriptsProductSidebar() {
  const wrap = document.getElementById('scriptsProductFilters');
  if (!wrap) return;
  const prodSet = new Set();
  (_mcpProductsCache || []).forEach(p => { if (p && p.name) prodSet.add(p.name); });
  (_mcpScriptsCache || []).forEach(s => { if (s && s.product_name) prodSet.add(s.product_name); });
  const prods = Array.from(prodSet);
  if (_mainScriptsProductFilter !== '全部' && !prodSet.has(_mainScriptsProductFilter)) {
    _mainScriptsProductFilter = '全部';
  }
  const totalCnt = (_mcpScriptsCache || []).length;
  const pills = [
    `<button type="button" class="filter-pill ${_mainScriptsProductFilter === '全部' ? 'active' : ''}" data-script-product="全部" onclick="setMainScriptsProductFilter('全部')">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/></svg>
      <span>全部脚本</span>
      <span style="margin-left: auto; font-size: 11px; opacity: 0.7;">${totalCnt}</span>
    </button>`
  ];
  prods.forEach(pName => {
    const cnt = (_mcpScriptsCache || []).filter(s => s.product_name === pName).length;
    const activeCls = _mainScriptsProductFilter === pName ? 'active' : '';
    pills.push(
      `<button type="button" class="filter-pill ${activeCls}" onclick="setMainScriptsProductFilter('${escapeJsString(pName)}')">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/></svg>
        <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(pName)}</span>
        <span style="margin-left: auto; font-size: 11px; opacity: 0.7;">${cnt}</span>
      </button>`
    );
  });
  wrap.innerHTML = pills.join('');
  if (typeof _syncScriptsPromptBarUI === 'function') _syncScriptsPromptBarUI();
}

function _getFilteredMainScripts() {
  const q = ((document.getElementById('scriptsViewSearchInput') || {}).value || '').trim().toLowerCase();
  return (_mcpScriptsCache || []).filter(s => {
    if (_mainScriptsProductFilter !== '全部' && s.product_name !== _mainScriptsProductFilter) return false;
    if (!q) return true;
    const hay = `${s.title || ''} ${s.product_name || ''} ${s.hook_strategy || ''} ${s.spoken_script || ''}`.toLowerCase();
    return hay.includes(q);
  });
}

function renderActiveMainScriptDetail() {
  const detailEl = document.getElementById('scriptsDetailPane');
  if (!detailEl) return;
  const filtered = _getFilteredMainScripts();
  const s = filtered.find(item => String(item.id || '') === _activeMainScriptId) || filtered[0];
  if (!s) {
    detailEl.innerHTML = `<div class="scripts-detail-empty">点击左侧任意脚本即可在此查看和微调正文</div>`;
    return;
  }

  const newestId = (_mcpScriptsCache && _mcpScriptsCache[0]) ? String(_mcpScriptsCache[0].id || '') : '';
  const sid = escapeJsString(s.id || '');
  const rawId = String(s.id || '');
  _activeMainScriptId = rawId;
  const isNewest = Boolean(newestId && rawId === newestId);
  const hits = Array.isArray(s.forbidden_hits) ? s.forbidden_hits : [];
  const compHtml = hits.length > 0
    ? `<span class="mcp-compliance-warn">⚠️ 禁用词：${escapeHtml(hits.join('、'))}</span>`
    : `<span class="mcp-compliance-ok">✓ 合规通过</span>`;
  const newTag = isNewest ? `<span class="script-new-badge">NEW</span>` : '';
  const prodTag = s.product_name ? `<span class="model-card-tag is-rec">${escapeHtml(s.product_name)}</span>` : '';
  const hasMimic = s.mimic_pct !== null && s.mimic_pct !== undefined && s.mimic_pct !== '';
  const mimicTag = hasMimic ? `<span class="model-card-tag">模仿度 ${Number(s.mimic_pct)}%</span>` : '';
  const scenesArr = Array.isArray(s.scenes) ? s.scenes : [];
  const scCount = scenesArr.length || Number(s.scene_count || 0);
  const audit = s.shootability_audit || null;
  let auditBadgeHtml = '';
  if (audit && audit.total_shots > 0) {
    if (audit.over_count > 0) {
      auditBadgeHtml = `<span class="script-audit-pill is-over" title="${escapeHtml((audit.issues || []).join('\n'))}">🔴 ${audit.over_count} 镜超时</span>`;
    } else if (audit.tight_count > 0) {
      auditBadgeHtml = `<span class="script-audit-pill is-tight" title="参考语速 ${audit.target_cps || 4.4} 字/秒">🟡 ${audit.tight_count} 镜偏紧</span>`;
    } else {
      auditBadgeHtml = `<span class="script-audit-pill is-ok" title="参考语速 ${audit.target_cps || 4.4} 字/秒">🟢 时长可拍</span>`;
    }
  }
  const previewText = (s.spoken_script || '').trim();
  const hasDraft = _scriptDraftMap.has(rawId);
  const displayText = hasDraft ? _scriptDraftMap.get(rawId) : previewText;
  const isExpanded = _expandedScriptShotIds.has(rawId);
  const isStrategyOpen = _expandedScriptStrategyIds.has(rawId);

  let shotsHtml = '';
  if (scenesArr.length > 0 && isExpanded) {
    shotsHtml = `
      <div class="script-shots-flow">
        ${scenesArr.map((sc, idx) => {
          const sNo = sc.shot_no || sc.scene_no || (idx + 1);
          const dur = sc.duration_sec !== '' && sc.duration_sec !== undefined && sc.duration_sec !== null
            ? `${Number(sc.duration_sec).toFixed(1)}s` : '';
          const vis = sc.visual_guide || sc.visual_action || sc.visual || '';
          const sp = sc.spoken_text || sc.text || '';
          const ref = sc.ref_scene_index ? `参考镜 #${sc.ref_scene_index}` : '';
          const scA = sc.audit || null;
          const aCls = scA ? (scA.status === 'over' ? 'is-over' : (scA.status === 'tight' ? 'is-tight' : 'is-ok')) : '';
          const aHtml = (scA && scA.status !== 'ok')
            ? `<span class="script-audit-pill ${aCls}">${escapeHtml(scA.tip || '')}</span>`
            : '';
          return `
            <div class="script-shot-line">
              <div class="script-shot-line-head">
                <strong>第 ${sNo} 镜</strong>
                ${dur ? `<span>· ${escapeHtml(dur)}</span>` : ''}
                ${ref ? `<span>· ${escapeHtml(ref)}</span>` : ''}
                ${aHtml}
              </div>
              ${sp ? `<div class="script-shot-line-spoken">🗣️ ${escapeHtml(sp)}</div>` : ''}
              ${vis ? `<div class="script-shot-line-visual">🎬 画面：${escapeHtml(vis)}</div>` : ''}
            </div>
          `;
        }).join('')}
      </div>
    `;
  }

  detailEl.innerHTML = `
    <div class="scripts-detail-head">
      <div class="script-studio-title-block">
        <div class="script-studio-title-row">
          ${newTag}
          <span class="script-studio-title">${escapeHtml(s.title || '未命名脚本')}</span>
          ${prodTag}${mimicTag}${auditBadgeHtml}
        </div>
        <div class="script-studio-meta">
          <span>${s.char_count || 0} 字 · 约 ${s.est_duration_sec || 0}s</span>
          <span>·</span>
          ${compHtml}
          <span>·</span>
          <span>${escapeHtml(s.created_at || '')}</span>
        </div>
      </div>
      <div class="script-studio-actions">
        <button type="button" id="script-save-btn-${escapeHtml(rawId)}" class="secondary-btn" style="display: ${hasDraft ? 'inline-flex' : 'none'}; padding: 5px 10px; font-size: 12px;" onclick="saveEditedMainScript('${sid}', false)">保存修改</button>
        <button type="button" id="script-saveas-btn-${escapeHtml(rawId)}" class="secondary-btn" style="display: ${hasDraft ? 'inline-flex' : 'none'}; padding: 5px 10px; font-size: 12px;" onclick="saveEditedMainScript('${sid}', true)">微调另存</button>
        <button type="button" class="primary-btn" style="padding: 5px 13px; font-size: 12px;" onclick="copyMcpSavedScript('${sid}')">复制正文</button>
      </div>
    </div>
    <div class="scripts-detail-body">
      <textarea id="script-editor-${escapeHtml(rawId)}" class="script-studio-editor is-fill" spellcheck="false" placeholder="可直接在此微调口播正文…" oninput="handleScriptInlineEdit('${sid}')">${escapeHtml(displayText)}</textarea>
      ${(s.hook_strategy && isStrategyOpen) ? `<div class="script-studio-strategy">💡 <strong>创作思路：</strong>${escapeHtml(s.hook_strategy)}</div>` : ''}
      ${shotsHtml}
    </div>
    <div class="scripts-detail-foot">
      <div class="script-card-sub-actions">
        ${s.hook_strategy ? `<button type="button" class="script-shots-toggle" onclick="toggleScriptStrategyNote('${sid}')">${isStrategyOpen ? '▾ 收起思路' : '▸ 思路'}</button>` : ''}
        ${scenesArr.length > 0 ? `<button type="button" class="script-shots-toggle" onclick="toggleScriptShotsTable('${sid}')">${isExpanded ? '▾ 收起逐镜' : `▸ 逐镜（${scCount} 镜）`}</button>` : ''}
      </div>
      <div class="script-card-sub-actions">
        <button type="button" class="secondary-btn" style="padding: 3px 9px; font-size: 11.5px;" onclick="openMcpScriptsExportDir()">导出目录</button>
        <button type="button" class="secondary-btn" style="padding: 3px 9px; font-size: 11.5px;" onclick="exportMcpSavedScript('${sid}', 'txt')">导出 TXT</button>
        <button type="button" class="secondary-btn" style="padding: 3px 9px; font-size: 11.5px;" onclick="deleteMcpSavedScript('${sid}')">删除</button>
      </div>
    </div>
  `;
}

function renderMainScriptsView() {
  const listEl = document.getElementById('scriptsMainList');
  const splitEl = document.getElementById('scriptsWorkspaceSplit');
  const emptyEl = document.getElementById('scriptsEmptyState');
  const countEl = document.getElementById('scriptsHeaderCount');
  if (!listEl) return;

  const q = ((document.getElementById('scriptsViewSearchInput') || {}).value || '').trim().toLowerCase();
  const filtered = _getFilteredMainScripts();

  if (countEl) {
    countEl.textContent = _mainScriptsProductFilter === '全部' && !q
      ? `${_mcpScriptsCache.length} 篇`
      : `${filtered.length}/${_mcpScriptsCache.length} 篇`;
  }

  if ((_mcpScriptsCache || []).length === 0) {
    listEl.innerHTML = '';
    if (splitEl) splitEl.style.display = 'none';
    if (emptyEl) {
      emptyEl.style.display = 'flex';
      const h3 = emptyEl.querySelector('h3');
      const p = emptyEl.querySelector('p');
      if (h3 && p) {
        h3.textContent = '暂无 AI 生成的新脚本';
        p.textContent = '在上方选好产品与模仿度，点「复制写稿提示词」发给已连 MCP 的 AI，AI 写完保存后成稿会自动出现在这里。';
      }
    }
    return;
  }

  if (emptyEl) emptyEl.style.display = 'none';
  if (splitEl) splitEl.style.display = 'grid';

  if (filtered.length === 0) {
    listEl.innerHTML = `<div style="padding: 24px 12px; text-align: center; font-size: 12px; color: var(--text-tertiary);">没有匹配的脚本，试试清空搜索或切换左侧产品</div>`;
    renderActiveMainScriptDetail();
    return;
  }

  const newestId = (_mcpScriptsCache && _mcpScriptsCache[0]) ? String(_mcpScriptsCache[0].id || '') : '';
  if (!_activeMainScriptId || !filtered.some(it => String(it.id || '') === _activeMainScriptId)) {
    _activeMainScriptId = String(filtered[0].id || '');
  }

  listEl.innerHTML = filtered.map(s => {
    const sid = escapeJsString(s.id || '');
    const rawId = String(s.id || '');
    const isActive = rawId === _activeMainScriptId;
    const isNewest = Boolean(newestId && rawId === newestId);
    const hasDraft = _scriptDraftMap.has(rawId);
    const hits = Array.isArray(s.forbidden_hits) ? s.forbidden_hits : [];
    const compDot = hits.length > 0
      ? `<span class="mcp-compliance-warn" title="命中禁用词：${escapeHtml(hits.join('、'))}">⚠️</span>`
      : `<span class="mcp-compliance-ok" title="合规通过">✓</span>`;
    const hasMimic = s.mimic_pct !== null && s.mimic_pct !== undefined && s.mimic_pct !== '';
    const mimicTxt = hasMimic ? `<span>${Number(s.mimic_pct)}%</span>` : '';
    const firstLine = (s.spoken_script || '').replace(/\s+/g, ' ').trim();
    return `
      <div class="script-list-item${isActive ? ' is-active' : ''}" data-script-id="${escapeHtml(rawId)}" onclick="selectMainScript('${sid}')">
        <div class="script-list-item-top">
          ${isNewest ? `<span class="script-new-badge">NEW</span>` : ''}
          <span class="script-list-item-title">${escapeHtml(s.title || '未命名脚本')}</span>
          <span id="script-draft-dot-${escapeHtml(rawId)}" class="script-draft-dot" style="display: ${hasDraft ? 'inline' : 'none'};">●</span>
          <button type="button" class="script-list-quick-copy" onclick="event.stopPropagation(); copyMcpSavedScript('${sid}')" title="直接复制本篇口播正文">复制</button>
        </div>
        <div class="script-list-item-preview">${escapeHtml(firstLine || '（无正文）')}</div>
        <div class="script-list-item-meta">
          ${s.product_name ? `<span class="script-list-item-prod">${escapeHtml(s.product_name)}</span><span>·</span>` : ''}
          ${mimicTxt ? `${mimicTxt}<span>·</span>` : ''}
          <span>${s.char_count || 0}字/${s.est_duration_sec || 0}s</span>
          <span>·</span>
          ${compDot}
        </div>
      </div>
    `;
  }).join('');

  renderActiveMainScriptDetail();
}

document.addEventListener('keydown', (e) => {
  if (_currentViewName !== 'scripts') return;
  if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
  const tag = (document.activeElement && document.activeElement.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
  const filtered = _getFilteredMainScripts();
  if (filtered.length < 2) return;
  const curIdx = filtered.findIndex(it => String(it.id || '') === _activeMainScriptId);
  const nextIdx = e.key === 'ArrowDown'
    ? Math.min(filtered.length - 1, (curIdx < 0 ? 0 : curIdx + 1))
    : Math.max(0, (curIdx < 0 ? 0 : curIdx - 1));
  if (nextIdx !== curIdx) {
    e.preventDefault();
    selectMainScript(String(filtered[nextIdx].id || ''));
    const activeEl = document.querySelector(`.script-list-item[data-script-id="${CSS.escape(String(filtered[nextIdx].id || ''))}"]`);
    if (activeEl) activeEl.scrollIntoView({ block: 'nearest' });
  }
});

let _lastScriptsFocusRefreshAt = 0;
window.addEventListener('focus', () => {
  const mcpModal = document.getElementById('mcpModalOverlay');
  const isMcpOpen = mcpModal && mcpModal.style.display !== 'none';
  if (_currentViewName !== 'scripts' && !isMcpOpen) return;
  const active = document.activeElement;
  const tag = (active && active.tagName || '').toUpperCase();
  if (tag === 'TEXTAREA' || tag === 'INPUT') return;
  const now = Date.now();
  if (now - _lastScriptsFocusRefreshAt < 2000) return;
  _lastScriptsFocusRefreshAt = now;
  refreshMcpProducts();
  refreshMcpScripts();
});

async function refreshMcpScripts() {
  try {
    const resp = await fetch('/api/mcp/scripts');
    if (!resp.ok) return;
    const data = await resp.json();
    _mcpScriptsCache = Array.isArray(data.scripts) ? data.scripts : [];
    const latestId = (_mcpScriptsCache[0] && _mcpScriptsCache[0].id) ? String(_mcpScriptsCache[0].id) : '';
    if (latestId && latestId !== _lastKnownNewestScriptId) {
      if (_lastKnownNewestScriptId) {
        _activeMainScriptId = latestId;
      }
      _lastKnownNewestScriptId = latestId;
    }
    const pill = document.getElementById('mcpScriptsCountPill');
    if (pill) pill.textContent = String(_mcpScriptsCache.length);
    if (scriptsBadge) scriptsBadge.textContent = String(_mcpScriptsCache.length);
    renderMcpScriptsList();
    renderScriptsProductSidebar();
    renderMainScriptsView();
  } catch (e) {}
}

function renderMcpScriptsList() {
  const listEl = document.getElementById('mcpScriptsList');
  if (!listEl) return;
  const q = ((document.getElementById('mcpScriptSearchInput') || {}).value || '').trim().toLowerCase();
  const filtered = _mcpScriptsCache.filter(s => {
    if (!q) return true;
    const hay = `${s.title || ''} ${s.product_name || ''} ${s.hook_strategy || ''} ${s.spoken_script || ''}`.toLowerCase();
    return hay.includes(q);
  });

  if (filtered.length === 0) {
    listEl.innerHTML = `
      <div class="mcp-empty-state">
        <div class="mcp-empty-icon">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
        </div>
        <div class="mcp-empty-title">${_mcpScriptsCache.length === 0 ? '暂无 AI 保存的新脚本' : '没有匹配的脚本记录'}</div>
        <div class="mcp-empty-sub">${_mcpScriptsCache.length === 0 ? '连接豆包、Claude 或 Antigravity 后，发送通用编导提示词，AI 生成的新口播与分镜拍摄表会自动沉淀在这里。' : '试试更换搜索关键词。'}</div>
        ${_mcpScriptsCache.length === 0 ? `<button type="button" class="model-card-btn is-primary" style="margin-top: 4px;" onclick="switchMcpModalTab('connect'); toggleMcpAdvancedDrawer(false); selectMcpClientPreset('prompt');">查看通用提示词</button>` : ''}
      </div>`;
    return;
  }

  listEl.innerHTML = filtered.map(s => {
    const sid = escapeJsString(s.id || '');
    const hits = Array.isArray(s.forbidden_hits) ? s.forbidden_hits : [];
    const compHtml = hits.length > 0
      ? `<span class="mcp-compliance-warn">⚠️ 命中禁用词：${escapeHtml(hits.join('、'))}</span>`
      : `<span class="mcp-compliance-ok">✓ 合规通过</span>`;
    const prodTag = s.product_name ? `<span class="model-card-tag is-rec">${escapeHtml(s.product_name)}</span>` : '';
    const sceneTag = s.scene_count > 0 ? `<span class="model-card-tag">${s.scene_count} 镜分镜</span>` : '';
    const previewText = (s.spoken_script || '').trim();
    return `
      <div class="mcp-item-card">
        <div class="mcp-item-head">
          <div class="mcp-item-title-wrap">
            <span class="mcp-item-title">${escapeHtml(s.title || '未命名脚本')}</span>
            ${prodTag}${sceneTag}
          </div>
          <div class="mcp-item-actions">
            <button type="button" class="model-card-btn" onclick="copyMcpSavedScript('${sid}')">复制口播</button>
            <button type="button" class="model-card-btn is-primary" onclick="exportMcpSavedScript('${sid}', 'excel')">导出 Excel</button>
            <button type="button" class="model-card-btn" onclick="exportMcpSavedScript('${sid}', 'txt')">TXT</button>
            <button type="button" class="model-card-btn" onclick="deleteMcpSavedScript('${sid}')">删除</button>
          </div>
        </div>
        ${s.hook_strategy ? `<div class="mcp-item-desc">思路：${escapeHtml(s.hook_strategy)}</div>` : ''}
        <div class="mcp-item-meta">
          <span>${s.char_count || 0} 字 · 约 ${s.est_duration_sec || 0}s</span>
          <span>·</span>
          ${compHtml}
          <span>·</span>
          <span>${escapeHtml(s.created_at || '')}</span>
        </div>
        ${previewText ? `<div class="mcp-script-preview">${escapeHtml(previewText)}</div>` : ''}
      </div>
    `;
  }).join('');
}

async function copyMcpSavedScript(scriptId) {
  const found = _mcpScriptsCache.find(s => s.id === scriptId);
  const ta = document.getElementById(`script-editor-${scriptId}`);
  const draft = _scriptDraftMap.has(scriptId) ? String(_scriptDraftMap.get(scriptId) || '').trim() : '';
  const liveText = (ta && ta.value.trim()) ? ta.value.trim() : (draft || (found && found.spoken_script ? found.spoken_script : ''));
  if (!liveText) return;
  await copyToClipboard(liveText, `已复制「${(found && found.title) || '新脚本'}」口播正文`);
}

async function exportMcpSavedScript(scriptId, fmt = 'excel') {
  try {
    const resp = await fetch('/api/mcp/scripts/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ script_id: scriptId, format: fmt })
    });
    const d = await resp.json();
    if (!d.ok) throw new Error(d.error || '导出失败');
    showToast(`已导出：${d.filename}`);
  } catch (e) {
    showToast(`导出失败：${e.message}`);
  }
}

async function deleteMcpSavedScript(scriptId) {
  const ok = await showAppConfirm(
    '确定删除这条 AI 脚本记录吗？',
    { confirmText: '删除脚本', danger: true }
  );
  if (!ok) return;
  try {
    const resp = await fetch('/api/mcp/scripts/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ script_id: scriptId })
    });
    if (!resp.ok) throw new Error('删除请求失败');
    _scriptDraftMap.delete(scriptId);
    showToast('已删除该条 AI 脚本');
    await refreshMcpScripts();
  } catch (e) {
    showToast(`删除失败：${e.message || '请稍后重试'}`);
  }
}

async function openMcpScriptsExportDir() {
  try {
    await fetch('/api/mcp/scripts/open-dir', { method: 'POST' });
  } catch (e) {}
}

// --- Multi-Video Viral Patterns Analytics Modal ---
let _lastViralPatternsReport = null;

function closeViralPatternsModal() {
  const modal = document.getElementById('viralPatternsModal');
  if (modal) modal.style.display = 'none';
}

function openVideoFromViralPattern(jobId) {
  if (!jobId) return;
  closeViralPatternsModal();
  if (typeof openHistoryJob === 'function') {
    openHistoryJob(jobId);
  }
}

async function openViralPatternsModal() {
  const ids = Array.from(selectedHistoryJobIds);
  if (!ids.length) {
    showToast('请先勾选至少 1 条已拆解视频（建议 3 条以上同品类视频）');
    return;
  }
  const modal = document.getElementById('viralPatternsModal');
  const bodyEl = document.getElementById('viralPatternsBody');
  const badgeEl = document.getElementById('vpSampleCountBadge');
  if (!modal || !bodyEl) return;

  modal.style.display = 'flex';
  if (badgeEl) badgeEl.textContent = `${ids.length} 条样本`;
  bodyEl.innerHTML = '<div class="mcp-empty-state">正在聚合分析选中视频的爆款规律...</div>';

  try {
    const resp = await fetch('/api/jobs/viral-patterns', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_ids: ids })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.message || '分析失败');
    _lastViralPatternsReport = data;
    if (badgeEl) badgeEl.textContent = `${data.sample_count || 0} 条样本`;
    renderViralPatternsReport(data);
  } catch (e) {
    bodyEl.innerHTML = `<div class="mcp-empty-state">分析失败：${escapeHtml(e.message || '请稍后重试')}</div>`;
  }
}

function renderViralPatternsReport(data) {
  const bodyEl = document.getElementById('viralPatternsBody');
  if (!bodyEl || !data) return;
  if (!data.sample_count) {
    bodyEl.innerHTML = `<div class="mcp-empty-state">${escapeHtml(data.message || '暂无可分析样本')}</div>`;
    return;
  }

  const h3 = data.hook_3s || {};
  const rhy = data.editing_rhythm || {};
  const sp = data.speech_density || {};
  const phase = rhy.phase_median_sec || {};
  const formulas = Array.isArray(data.structure_patterns) ? data.structure_patterns : [];
  const timings = Array.isArray(data.key_timings) ? data.key_timings : [];
  const vfxList = Array.isArray(rhy.vfx_usage) ? rhy.vfx_usage : [];
  const hookSamples = Array.isArray(h3.hook_samples) ? h3.hook_samples : [];
  const openVis = Array.isArray(h3.opening_visual_tags) ? h3.opening_visual_tags : [];
  const openScr = Array.isArray(h3.opening_script_tags) ? h3.opening_script_tags : [];

  const renderExChips = (exs, secMode = false) => {
    if (!Array.isArray(exs) || !exs.length) return '';
    return `<div class="vp-example-chips">${exs.map(e => {
      const jid = escapeJsString(e.job_id || '');
      const lbl = secMode && e.sec !== undefined
        ? `${e.video_name || '视频'} (${e.sec}s)`
        : `${e.video_name || '视频'}${e.likes ? ` · 👍${e.likes}` : ''}`;
      return `<button type="button" class="vp-ex-chip" onclick="openVideoFromViralPattern('${jid}')" title="点击直达工作台查看原片">${escapeHtml(lbl)}</button>`;
    }).join('')}</div>`;
  };

  bodyEl.innerHTML = `
    <div class="vp-kpi-strip">
      <div class="vp-kpi-card">
        <span class="vp-kpi-label">中位视频时长</span>
        <span class="vp-kpi-val">${rhy.median_total_dur_sec || 0}s</span>
        <span class="vp-kpi-sub">中位 ${rhy.median_scene_count || 0} 镜</span>
      </div>
      <div class="vp-kpi-card">
        <span class="vp-kpi-label">中位单镜时长</span>
        <span class="vp-kpi-val">${rhy.median_cut_sec || 0}s</span>
        <span class="vp-kpi-sub">快切(&lt;1.5s) 占 ${rhy.fast_cut_ratio_pct || 0}%</span>
      </div>
      <div class="vp-kpi-card">
        <span class="vp-kpi-label">前 3 秒切镜数</span>
        <span class="vp-kpi-val">${h3.median_cuts_in_3s || 0} 镜</span>
        <span class="vp-kpi-sub">均值 ${h3.avg_cuts_in_3s || 0} 镜</span>
      </div>
      <div class="vp-kpi-card">
        <span class="vp-kpi-label">精准前 3 秒字数</span>
        <span class="vp-kpi-val">${h3.median_chars_in_3s || 0} 字</span>
        <span class="vp-kpi-sub">均值 ${h3.avg_chars_in_3s || 0} 字</span>
      </div>
      <div class="vp-kpi-card">
        <span class="vp-kpi-label">口播语速密度</span>
        <span class="vp-kpi-val">${sp.median_cps || 0} 字/秒</span>
        <span class="vp-kpi-sub">单镜中位 ${sp.median_chars_per_scene || 0} 字</span>
      </div>
    </div>

    <div class="vp-grid-2">
      <div class="vp-section-card">
        <div class="vp-section-title">
          <span>① 关键转化节点时机（中位秒数）</span>
          <span style="font-size: 11px; color: var(--text-tertiary); font-weight: 500;">点击胶囊看原片</span>
        </div>
        ${timings.map(t => `
          <div class="vp-bar-row">
            <div class="vp-bar-top">
              <span><strong>${escapeHtml(t.label)}</strong></span>
              <span>${t.median_sec !== null && t.median_sec !== undefined ? `<strong>第 ${t.median_sec}s</strong>（均值 ${t.avg_sec}s）` : '暂无命中'} · ${t.hit_count}/${t.total_count} 条 (${t.hit_ratio_pct}%)</span>
            </div>
            <div class="vp-bar-track"><div class="vp-bar-fill" style="width: ${Math.min(100, t.hit_ratio_pct || 0)}%;"></div></div>
            ${renderExChips(t.examples, true)}
          </div>
        `).join('')}
      </div>

      <div class="vp-section-card">
        <div class="vp-section-title">
          <span>② 高频爆款脚本结构公式</span>
          <span style="font-size: 11px; color: var(--text-tertiary); font-weight: 500;">按命中占比排序</span>
        </div>
        ${formulas.length ? formulas.map(f => `
          <div class="vp-bar-row">
            <div class="vp-bar-top">
              <span><strong>${escapeHtml(f.formula)}</strong></span>
              <span>${f.count}/${data.sample_count} 条 (${f.ratio_pct}%)</span>
            </div>
            <div class="vp-bar-track"><div class="vp-bar-fill" style="width: ${Math.min(100, f.ratio_pct || 0)}%;"></div></div>
            ${renderExChips(f.examples, false)}
          </div>
        `).join('') : '<div style="font-size:12px;color:var(--text-tertiary);">样本标签较少，建议先对所选视频执行 AI 打标。</div>'}
      </div>
    </div>

    <div class="vp-grid-2">
      <div class="vp-section-card">
        <div class="vp-section-title"><span>③ 前 3 秒开头画面 &amp; 文案打法</span></div>
        <div style="font-size:11.5px;color:var(--text-secondary);font-weight:600;">首镜高频画面：</div>
        ${openVis.length ? openVis.map(v => `
          <div class="vp-bar-row">
            <div class="vp-bar-top"><span>${escapeHtml(v.tag)}</span><span>${v.count}/${data.sample_count} 条 (${v.ratio_pct}%)</span></div>
            <div class="vp-bar-track"><div class="vp-bar-fill" style="width:${Math.min(100, v.ratio_pct || 0)}%;"></div></div>
          </div>
        `).join('') : '<div style="font-size:12px;color:var(--text-tertiary);">暂无数据</div>'}
        <div style="font-size:11.5px;color:var(--text-secondary);font-weight:600;margin-top:4px;">前 3 秒高频文案类型：</div>
        ${openScr.length ? openScr.map(v => `
          <div class="vp-bar-row">
            <div class="vp-bar-top"><span>${escapeHtml(v.tag)}</span><span>${v.count}/${data.sample_count} 条 (${v.ratio_pct}%)</span></div>
            <div class="vp-bar-track"><div class="vp-bar-fill" style="width:${Math.min(100, v.ratio_pct || 0)}%;"></div></div>
          </div>
        `).join('') : '<div style="font-size:12px;color:var(--text-tertiary);">暂无数据</div>'}
      </div>

      <div class="vp-section-card">
        <div class="vp-section-title"><span>④ 三段剪辑节奏 &amp; 高频特效</span></div>
        <div class="vp-bar-row">
          <div class="vp-bar-top"><span>前 3 秒中位镜长</span><strong>${phase.opening_3s || 0}s / 镜</strong></div>
          <div class="vp-bar-top"><span>前半段中位镜长</span><strong>${phase.first_half || 0}s / 镜</strong></div>
          <div class="vp-bar-top"><span>后半段中位镜长</span><strong>${phase.second_half || 0}s / 镜</strong></div>
        </div>
        <div style="font-size:11.5px;color:var(--text-secondary);font-weight:600;margin-top:6px;">镜头内高频后期特效：</div>
        ${vfxList.length ? vfxList.map(v => `
          <div class="vp-bar-row">
            <div class="vp-bar-top"><span>✨ ${escapeHtml(v.vfx)}</span><span>${v.count}/${data.sample_count} 条 (${v.ratio_pct}%)</span></div>
            ${renderExChips(v.examples, true)}
          </div>
        `).join('') : '<div style="font-size:12px;color:var(--text-tertiary);">所选样本暂未检出明显后期特效（新拆解或点击重打标后自动识别）。</div>'}
      </div>
    </div>

    <div class="vp-section-card">
      <div class="vp-section-title">
        <span>⑤ 精准前 3 秒钩子原句精选（0–3.0s · 点击直达原片工作台）</span>
      </div>
      <div class="vp-hook-list">
        ${hookSamples.map(h => `
          <div class="vp-hook-item" onclick="openVideoFromViralPattern('${escapeJsString(h.job_id || '')}')">
            <div class="vp-hook-quote">「${escapeHtml(h.hook_text)}」</div>
            <div class="vp-hook-meta">
              <span>🎬 ${escapeHtml(h.video_name || '')}</span>
              ${h.likes ? `<span>👍 ${escapeHtml(h.likes)}</span>` : ''}
              <span>前3秒 ${h.cuts_in_3s} 镜 · ${h.hook_chars} 字</span>
              ${h.first_visual ? `<span>首镜：${escapeHtml(h.first_visual)}</span>` : ''}
              ${h.first_script ? `<span>类型：${escapeHtml(h.first_script)}</span>` : ''}
            </div>
          </div>
        `).join('')}
      </div>
    </div>
  `;
}

async function copyViralPatternsForAi() {
  const d = _lastViralPatternsReport;
  if (!d || !d.sample_count) return;
  const h3 = d.hook_3s || {};
  const rhy = d.editing_rhythm || {};
  const sp = d.speech_density || {};
  const phase = rhy.phase_median_sec || {};
  const lines = [
    `【SceneGIF 多视频爆款规律分析报告｜样本数：${d.sample_count} 条】`,
    `请基于以下真实爆款样本规律，结合我的默认产品档案（可先调用 list_product_profiles 核对卖点与禁用词），为我输出 3 版不同前3秒钩子的可拍新脚本（严格控制每镜字数在语速容量内，定稿后调用 save_new_script 保存）：`,
    ``,
    `1. 剪辑节奏与口播密度`,
    `- 中位总时长：${rhy.median_total_dur_sec}s · 中位镜数：${rhy.median_scene_count} 镜 · 中位单镜：${rhy.median_cut_sec}s（快切<1.5s 占 ${rhy.fast_cut_ratio_pct}%）`,
    `- 三段镜长：前3秒 ${phase.opening_3s}s/镜 → 前半段 ${phase.first_half}s/镜 → 后半段 ${phase.second_half}s/镜`,
    `- 口播语速：中位 ${sp.median_cps} 字/秒 · 精准前3秒中位 ${h3.median_chars_in_3s} 字（${h3.median_cuts_in_3s} 镜）· 单镜中位 ${sp.median_chars_per_scene} 字`,
    ``,
    `2. 关键转化节点中位时机`,
    ...(d.key_timings || []).filter(t => t.median_sec !== null).map(t => `- ${t.label}：第 ${t.median_sec}s（命中 ${t.hit_count}/${t.total_count} 条，${t.hit_ratio_pct}%）`),
    ``,
    `3. 高频爆款结构公式`,
    ...(d.structure_patterns || []).slice(0, 4).map(f => `- ${f.formula}（${f.count}/${d.sample_count} 条，${f.ratio_pct}%）`),
    ``,
    `4. 精选前 3 秒钩子原句`,
    ...(h3.hook_samples || []).slice(0, 6).map((h, i) => `${i + 1}. 「${h.hook_text}」（${h.video_name}${h.likes ? ` · 👍${h.likes}` : ''}）`),
  ];
  copyToClipboard(lines.join('\n'), '📊 已复制品类爆款规律提示词，可直接发给 AI 写新脚本！');
}

// Warm up SceneGIF MCP status & AI scripts count badge right after startup
setTimeout(() => {
  refreshMcpStatus();
  refreshMcpScripts();
}, 650);
