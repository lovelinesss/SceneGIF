// SceneGIF Bilingual UI Engine (Simplified Chinese <-> English)
// Zero-reload toggle, lossless Chinese restoration, dynamic DOM observer (never mutates user transcripts/filenames).
(function () {
  const LANG_STORAGE_KEY = 'scenegif_lang';
  let currentLang = 'zh';
  let observer = null;
  let rafPending = false;

  const origTextMap = new WeakMap();
  const origAttrMap = new WeakMap();

  // Exact text translations (Chinese -> English)
  const EXACT_MAP = {
    // Window & Navigation
    'SceneGIF 智能分镜提取': 'SceneGIF Storyboard Studio',
    '视频分镜拆解': 'Storyboard Extractor',
    '爆款灵感库': 'Inspiration Library',
    '参数设置': 'Parameters',
    '动图 GIF 设置': 'GIF Settings',
    '语音识别设置': 'Speech Recognition',
    '导出位置设置': 'Export Settings',
    '最大分辨率': 'Max Resolution',
    '动图帧率': 'Frame Rate',
    '输出目录': 'Output Folder',
    '脚本与分镜导出': 'Script & Storyboard Export',
    '完整脚本导出': 'Full Script Export',
    '分镜脚本导出': 'Storyboard Sheets',
    '总览目录': 'Directory',

    // Parameter labels & segmented pills
    '画质与敏感度': 'Scene Sensitivity',
    '精细': 'Fine',
    '标准': 'Balanced',
    '极简': 'Coarse',
    '捕捉微切镜头': 'Micro cuts',
    '推荐': 'Recommended',
    '仅大转场': 'Major cuts only',

    'GIF 最大分辨率': 'GIF Max Width',
    '极速省流': 'Compact',
    '小尺寸': 'Small',
    '标准画质': 'Standard',
    '高画质': 'High Res',

    'GIF 动图帧率': 'GIF Frame Rate',
    '极限压缩': 'Tiny',
    '均衡': 'Balanced',
    '丝滑': 'Smooth',

    '输出文件夹': 'Output Folder',
    '更改': 'Browse',
    '合并为单个报告': 'Merge Reports',
    '提取口播文案': 'Extract Script',
    'AI协同': 'AI',
    '语音引擎': 'ASR Engine',
    '高精度·推荐': 'High Acc',
    '极速轻量': 'Fast · Light',
    '字幕校对': 'Subtitle Fix',
    '同音纠错': 'Phonetic',
    '字幕优先': 'OCR First',
    '默认稳妥': 'Default',
    '自带字幕推荐': 'With Captions',

    '开始处理': 'Start Processing',
    '清空列表': 'Clear Queue',
    '更新': 'Update',
    '浅色': 'Light',
    '深色': 'Dark',

    // Upload & URL Import
    '将视频文件拖放到这里': 'Drop video files here',
    '或者点击选择文件 (MP4, MOV, MKV)': 'or click to browse (MP4, MOV, MKV)',
    '链接直达解析': 'Import from Video URL',
    '抖音无水印': 'Douyin',
    '小红书': 'RedNote',
    'B站': 'Bilibili',
    'MP4直链': 'Direct MP4',
    '粘贴': 'Paste',
    '解析导入': 'Import',
    '解析中...': 'Importing...',
    '正在解析分享链接...': 'Parsing video link...',

    // Queue & History
    '处理队列': 'Processing Queue',
    '历史已处理视频 (随时打开工作台)': 'Processed History (Open Workbench Anytime)',
    '清理下载缓存': 'Clean Cache',
    '批量管理': 'Batch',
    '退出批量': 'Done',
    '刷新列表': 'Refresh',
    '全选当前': 'Select All',
    '✨ AI 批量重打标': '✨ AI Re-tag',
    '批量删除': 'Delete Selected',
    '分镜工作台': 'Workbench',
    '打开目录': 'Open Folder',
    '暂无已处理的历史视频': 'No processed videos yet',

    // Favorites Sidebar & Gallery
    '预设标签词库': 'Tag Presets',
    '+ 管理词库': '+ Manage',
    '全部灵感': 'All Inspirations',
    '收藏视频分辨率': 'Saved Clip Quality',
    '省空间': 'Compact',
    '高清': 'HD',
    '原画': 'Original',
    '原画质': 'Original',
    'AI 视觉与数据导出': 'AI Tagging & Export',
    'AI 自动打标全库素材': 'AI Auto-Tag All',
    '导出为 Excel 灵感表': 'Export Excel Sheet',
    '导出纯文案集': 'Export Pure Scripts',
    '打开动图素材库': 'Open Clips Folder',

    '爆款灵感素材库': 'Inspiration Library',
    '收集沉淀的高光镜头与神仙文案，随时翻阅参考': 'Save standout shots and viral hooks for quick creative reference',
    '原声': 'Audio',
    '静音': 'Muted',
    'AI 自动打标': 'AI Auto-Tag',
    '导出 Excel': 'Export Excel',
    '全部素材': 'All Items',
    '爆款金句': 'Viral Quotes',
    '视觉画面': 'Visual Clips',
    '综合分镜': 'Clip + Quote',
    '完整文案': 'Full Scripts',
    '暂无收藏的灵感分镜': 'No Saved Inspirations Yet',
    '在视频处理完成后进入「分镜工作台」，点击分镜卡片上的「收藏」，精彩镜头和神仙文案就会永久沉淀在这里！': 'Open any processed video in the Storyboard Workbench and click Save on standout scenes or quotes to build your library.',

    // Workbench
    '返回列表': 'Back',
    '返回下载箱': 'Back to Inbox',
    '返回灵感库': 'Back to Library',
    '素材下载箱': 'Downloads Inbox',
    '视频分镜工作台': 'Storyboard Workbench',
    '正在加载分镜数据...': 'Loading scenes...',
    '收藏画质': 'Clip Quality',
    '360P 省空间': '360P Compact',
    '480P 标准': '480P Standard',
    '720P 高清': '720P HD',
    '标签词库': 'Tag Presets',
    'AI 视觉打标': 'AI Auto-Tag',
    '复制纯文案': 'Copy Text',
    '复制分镜脚本': 'Copy Script',
    '视频完整文案 (全文口播逐字稿)': 'Full Spoken Transcript',
    '复制全文': 'Copy All',
    '单独收藏完整文案': 'Save Full Script',
    '已收藏完整文案': 'Full Script Saved',
    '展开 ▾': 'Expand ▾',
    '收起 ▴': 'Collapse ▴',
    '筛选:': 'Filter:',
    '筛选：': 'Filter:',
    '⚡ 黄金前3秒': '⚡ First 3s Hook',
    '复制前3秒钩子': 'Copy 3s Hook',
    '删除此镜': 'Delete',
    '复制': 'Copy',
    '单独收藏金句': 'Save Quote',
    '已收藏金句': 'Quote Saved',
    '收藏画面': 'Save Clip',
    '已收藏画面': 'Clip Saved',
    '画面+金句整体收藏': 'Save Clip + Quote',
    '已整体收藏': 'Saved Combo',
    'AI 标签:': 'AI Tags:',
    '+ 词库': '+ Tags',
    '拆解心得:': 'Notes:',

    // Preset Tag Modal
    '预设标签词库管理 (AI 视觉 + 文案识别)': 'Manage Tag Presets (AI Vision + Script)',
    '+ 新增自定义预设标签': '+ Add Custom Tag Preset',
    '👁️ 视觉画面标签': '👁️ Visual Tag',
    '📝 文案脚本标签': '📝 Script Tag',
    '添加标签': 'Add Tag',
    '完成': 'Done',

    // Built-in Tag Names (Display only)
    '真人出镜': 'Person on Cam',
    '产品特写': 'Product Close-up',
    '手持展示': 'In-Hand Demo',
    '效果质地': 'Texture & Effect',
    '滴管/质地': 'Texture & Effect',
    '涂抹试用': 'Apply / Try-on',
    '前后对比': 'Before & After',
    '科研/背书': 'Lab / Proof',
    '黄金钩子': 'Opening Hook',
    '痛点共鸣': 'Pain Point',
    '效果展示': 'Result Demo',
    '促单转化': 'CTA / Promo',
    '趣味情节': 'Story / Humor',

    // Dialog & Hot Update Modal
    '取消': 'Cancel',
    '确定': 'OK',
    'SceneGIF 热更新中心': 'SceneGIF Update Center',
    '点击「检查更新」获取最新补丁': 'Click Check Updates to fetch the latest patch',
    'Gitee 国内源': 'Gitee (CN)',
    'GitHub 镜像源': 'GitHub (Global)',
    '测速中...': 'Testing...',
    '不可达': 'Offline',
    '🧩 浏览器插件同步更新': '🧩 Browser Extension Update Guide',
    '📂 定位插件文件夹': '📂 Reveal Extension Folder',
    '📋 复制扩展页地址': '📋 Copy Extensions URL',
    '✨ 1:1 仿写': '✨ Rewrite Script',
    '📊 脚本分析': '📊 Script Analysis',
    '爆款脚本深度拆解': 'Viral Script Breakdown',
    '↻ 重新分析': '↻ Re-analyze',
    '📋 复制拆解报告': '📋 Copy Report',
    '爆款文案仿写': 'Viral Script Rewriter',
    '左原爆款文案 ↔ 右仿写新文案，自动套用产品档案与禁用词红线': 'Original viral copy on left, rewritten copy on right with product profiles & guardrails',
    '📦 产品档案': '📦 Products',
    '+ 新建产品': '+ New',
    '编辑档案': 'Edit',
    '收起档案': 'Collapse',
    '保存产品档案': 'Save Profile',
    '原爆款文案': 'Original Viral Script',
    '仿写新文案': 'Rewritten Script',
    '🎯 轻改（保留原句式）': '🎯 Light Swap',
    '🔥 深度仿写': '🔥 Deep Rewrite',
    '🌍 TikTok 英文': '🌍 TikTok English',
    '✨ 开始仿写': '✨ Rewrite',
    '📋 复制新文案': '📋 Copy New',
    '📊 导出对照 Excel': '📊 Export Excel',
    '仅下载约 300KB 纯代码增量补丁，绝不改动你的模型、历史任务和灵感库，支持异常自动回滚。': 'Downloads a ~300 KB code-only incremental patch with SHA-256 verification & auto-rollback. Your models, history, and library stay untouched.',
    '准备中...': 'Preparing...',
    '导入离线补丁 (.zip)': 'Import Offline (.zip)',
    '重新检查': 'Check Again',
    '一键热更新并重启': 'Update & Restart',
    '正在连接国内更新源检查新版本...': 'Checking update channels...',
    '已是最新版本': 'Up to Date',
    '发现新版本': 'Update Available',
  };

  // Placeholder translations
  const PLACEHOLDER_MAP = {
    '视频同级目录': 'Same as video folder',
    '粘贴抖音 / 小红书分享口令、网页链接或 MP4 直链（支持多行批量粘贴）...': 'Paste Douyin / RedNote / Bilibili links or direct MP4 URLs (multi-line supported)...',
    '搜索视频名/台词/标签...': 'Search videos, scripts, tags...',
    '搜索金句、台词、视频名或笔记...': 'Search quotes, clips, notes...',
    '视频完整口播文案，支持自由编辑与校对...': 'Full spoken transcript (editable)...',
    '记录此镜头的亮点、构图或话术技巧（自动同步至表格备注列）...': 'Add shot notes, framing tips, or hook insights (synced to Excel)...',
    '补充画面与文案配合亮点...': 'Add notes on shot & script synergy...',
    '输入或编辑此分镜口播台词...': 'Edit spoken script for this scene...',
    '画面+台词收藏': 'Save Scene & Script',
    '此分镜台词，修改后实时自动同步到 Excel 表格与报告...': 'Scene speech text — edits auto-sync to Excel & reports...',
    '标签名称，如：🌿 植物原料': 'Tag name, e.g. 🌿 Botanical',
    '(选填) AI 画面特征描述或台词关键词，如：绿色植物鲜花天然成分特写': '(Optional) Visual description or keywords for AI matching',
  };

  // Dynamic regex patterns (Chinese -> English)
  const PATTERN_RULES = [
    [/^(\d+)\s*个视频$/, '$1 Videos'],
    [/^(\d+)\s*条灵感$/, '$1 Items'],
    [/^已选\s*(\d+)\s*个$/, '$1 Selected'],
    [/^共\s*(\d+)\s*字$/, '$1 chars'],
    [/^全部\s*\((\d+)\)$/, 'All ($1)'],
    [/^⚡\s*黄金前3秒\s*\((\d+)\)$/, '⚡ First 3s Hook ($1)'],
    [/^清理缓存\s*\(([^)]+)\)$/, 'Clean Cache ($1)'],
    [/^分镜\s*#(\d+)\s*台词$/, 'Scene #$1 Script'],
    [/^分镜\s*#(\d+)\s*台词\s*\/\s*爆款金句$/, 'Scene #$1 Script'],
    [/^向下合并\s*\(([^)]+)\)$/, 'Merge Next ($1)'],
    [/^⚡\s*以上为黄金前\s*3\s*秒（共\s*(\d+)\s*镜\s*·\s*完播钩子区）$/, '⚡ Golden First 3s Hook Zone ($1 Scenes)'],
    [/^当前版本[：:]\s*(.+)$/, 'Current Version: $1'],
    [/^共\s*(\d+)\s*个镜头分镜\s*·\s*总时长\s*([\d.]+)\s*秒\s*·\s*⚡\s*黄金前3秒\s*(\d+)\s*镜$/, '$1 Scenes · $2s Total · ⚡ First 3s: $3'],
    [/^共\s*(\d+)\s*个镜头分镜\s*·\s*总时长\s*([\d.]+)\s*秒$/, '$1 Scenes · $2s Total'],
    [/^(\d+)\s*个分镜\s*·\s*(\d+)月(\d+)日\s*(.*)$/, '$1 Scenes · $2/$3 $4'],
    [/^(\d+)\s*个分镜\s*·\s*(.+)$/, '$1 Scenes · $2'],
    [/^发现新版本\s*(v[\d.]+)$/, 'Update Available: $1'],
    [/^已是最新版本\s*(v[\d.]+)$/, 'Up to Date ($1)'],
  ];

  // Compound tag filter pills like "✨ 涂抹试用 (8)"
  const BUILTIN_TAG_ENTRIES = [
    ['真人出镜', 'Person on Cam'],
    ['产品特写', 'Product Close-up'],
    ['手持展示', 'In-Hand Demo'],
    ['效果质地', 'Texture & Effect'],
    ['滴管/质地', 'Texture & Effect'],
    ['涂抹试用', 'Apply / Try-on'],
    ['前后对比', 'Before & After'],
    ['科研/背书', 'Lab / Proof'],
    ['黄金钩子', 'Opening Hook'],
    ['痛点共鸣', 'Pain Point'],
    ['效果展示', 'Result Demo'],
    ['促单转化', 'CTA / Promo'],
    ['趣味情节', 'Story / Humor'],
  ];

  function translateText(zhText) {
    if (!zhText || typeof zhText !== 'string') return zhText;
    const trimmed = zhText.trim();
    if (!trimmed) return zhText;

    // 1. Exact lookup
    if (EXACT_MAP[trimmed]) {
      return zhText.replace(trimmed, EXACT_MAP[trimmed]);
    }

    // 2. Dynamic regex patterns
    for (const [re, rep] of PATTERN_RULES) {
      if (re.test(trimmed)) {
        return zhText.replace(trimmed, trimmed.replace(re, rep));
      }
    }

    // 3. Tag pills with emoji + count, e.g. "✨ 涂抹试用 (8)"
    for (const [cn, en] of BUILTIN_TAG_ENTRIES) {
      if (trimmed.includes(cn) && trimmed.length <= cn.length + 12) {
        return zhText.replace(cn, en);
      }
    }

    return zhText;
  }

  function isSkippedTextElement(el) {
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'TEXTAREA' || tag === 'CODE') return true;
    if (el.id === 'langToggleBtn' || el.id === 'langToggleText' || el.id === 'wbVideoName') return true;
    // Never translate user video filenames, spoken scripts, or custom notes
    if (
      el.classList &&
      (el.classList.contains('history-name') ||
        el.classList.contains('file-name') ||
        el.classList.contains('video-name') ||
        el.classList.contains('wb-text-input') ||
        el.classList.contains('fav-quote-text') ||
        el.classList.contains('fav-source-name'))
    ) {
      return true;
    }
    return false;
  }

  function walkAndApply(root, lang) {
    if (!root) return;
    const walker = document.createTreeWalker(
      root,
      NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
      {
        acceptNode(node) {
          if (node.nodeType === 1) {
            const tag = node.tagName;
            if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'CODE') return NodeFilter.FILTER_REJECT;
            // Allow TEXTAREA element itself so its placeholder gets translated, while its text nodes are skipped below
            if (tag === 'TEXTAREA') return NodeFilter.FILTER_ACCEPT;
            return isSkippedTextElement(node) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
          }
          if (node.nodeType === 3) {
            if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_SKIP;
            if (node.parentElement && isSkippedTextElement(node.parentElement)) return NodeFilter.FILTER_SKIP;
            return NodeFilter.FILTER_ACCEPT;
          }
          return NodeFilter.FILTER_SKIP;
        },
      }
    );

    const nodes = [];
    let cur = walker.nextNode();
    while (cur) {
      nodes.push(cur);
      cur = walker.nextNode();
    }

    for (const node of nodes) {
      if (node.nodeType === 3) {
        const val = node.nodeValue;
        const stored = origTextMap.get(node);
        if (lang === 'en') {
          const hasCjk = /[\u4e00-\u9fff]/.test(val);
          const base = (hasCjk || stored === undefined) ? val : stored;
          const translated = translateText(base);
          if (translated !== base) {
            origTextMap.set(node, base);
            if (node.nodeValue !== translated) node.nodeValue = translated;
          }
        } else {
          if (stored !== undefined && node.nodeValue !== stored) {
            node.nodeValue = stored;
          }
        }
      } else if (node.nodeType === 1) {
        if (node.hasAttribute('placeholder')) {
          const ph = node.getAttribute('placeholder') || '';
          let attrStore = origAttrMap.get(node);
          if (lang === 'en') {
            const basePh = (attrStore && attrStore.placeholder !== undefined) ? attrStore.placeholder : ph;
            const enPh = PLACEHOLDER_MAP[basePh];
            if (enPh) {
              if (!attrStore) { attrStore = {}; origAttrMap.set(node, attrStore); }
              if (attrStore.placeholder === undefined) attrStore.placeholder = basePh;
              if (ph !== enPh) node.setAttribute('placeholder', enPh);
            }
          } else if (attrStore && attrStore.placeholder !== undefined) {
            if (ph !== attrStore.placeholder) node.setAttribute('placeholder', attrStore.placeholder);
          }
        }
      }
    }
  }

  function updateLangButtonUI() {
    const btn = document.getElementById('langToggleBtn');
    const txt = document.getElementById('langToggleText');
    if (txt) {
      txt.textContent = currentLang === 'en' ? '中文' : 'EN';
    }
    if (btn) {
      btn.title = currentLang === 'en' ? 'Switch to 简体中文' : 'Switch to English';
      btn.classList.toggle('is-en', currentLang === 'en');
    }
    document.documentElement.lang = currentLang === 'en' ? 'en' : 'zh-CN';
    document.documentElement.setAttribute('data-lang', currentLang);
    document.title = currentLang === 'en' ? 'SceneGIF Storyboard Studio' : 'SceneGIF Lite';
  }

  function applyCurrentLanguage() {
    updateLangButtonUI();
    if (document.body) {
      walkAndApply(document.body, currentLang);
    }
  }

  function scheduleApply() {
    if (currentLang !== 'en') return;
    if (rafPending) return;
    rafPending = true;
    requestAnimationFrame(() => {
      rafPending = false;
      if (currentLang === 'en' && document.body) {
        walkAndApply(document.body, 'en');
      }
    });
  }

  function ensureObserver() {
    if (observer || !document.body) return;
    observer = new MutationObserver(() => {
      if (currentLang === 'en') scheduleApply();
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
    });
  }

  function setLang(lang, persist = true) {
    const next = lang === 'en' ? 'en' : 'zh';
    currentLang = next;
    try {
      localStorage.setItem(LANG_STORAGE_KEY, next);
    } catch (_) {}
    applyCurrentLanguage();
    ensureObserver();
    if (persist && typeof window._persistPreferencesToServer === 'function') {
      window._persistPreferencesToServer({ lang: next });
    }
  }

  function toggleLang() {
    setLang(currentLang === 'en' ? 'zh' : 'en', true);
    if (typeof window.showToast === 'function') {
      window.showToast(currentLang === 'en' ? 'Switched to English' : '已切换为简体中文', 1800);
    }
  }

  function getLang() {
    return currentLang;
  }

  window.SceneI18n = {
    getLang,
    setLang,
    toggleLang,
    applyCurrentLanguage,
    translateText,
  };
  window.toggleAppLanguage = toggleLang;

  // Boot from localStorage immediately on DOM ready
  try {
    const saved = localStorage.getItem(LANG_STORAGE_KEY);
    if (saved === 'en' || saved === 'zh') currentLang = saved;
  } catch (_) {}

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      applyCurrentLanguage();
      ensureObserver();
    });
  } else {
    applyCurrentLanguage();
    ensureObserver();
  }
})();
