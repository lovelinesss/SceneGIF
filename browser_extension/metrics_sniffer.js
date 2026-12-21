// SceneGIF MAIN-world Passive API & SSR Engagement Metrics Sniffer (v1.0.19)
// Runs at document_start: passively observes JSON responses from the page's own
// fetch/XHR calls and initial SSR blobs to cache exact likes/comments/collects/shares/author
// keyed by video/note ID in window.__SCENEGIF_METRICS_BY_ID__. Never alters responses or sends extra requests.
(function () {
  if (window.__SCENEGIF_METRICS_SNIFFER_LOADED__) return;
  window.__SCENEGIF_METRICS_SNIFFER_LOADED__ = true;

  const STORE = (window.__SCENEGIF_METRICS_BY_ID__ = window.__SCENEGIF_METRICS_BY_ID__ || Object.create(null));
  const MAX_ENTRIES = 1200;
  const host = (window.location.hostname || '').toLowerCase();

  function detectPlatform() {
    if (host.includes('douyin.com')) return 'douyin';
    if (host.includes('xiaohongshu.com')) return 'xhs';
    if (host.includes('tiktok.com')) return 'tiktok';
    if (host.includes('bilibili.com')) return 'bilibili';
    if (host.includes('oceanengine.com')) return 'oceanengine';
    if (host.includes('chanmama.com')) return 'chanmama';
    if (host.includes('kaogujia.com')) return 'kaogujia';
    return 'web';
  }

  const PLATFORM = detectPlatform();

  function cleanVal(v) {
    if (v === null || v === undefined || typeof v === 'boolean') return '';
    if (typeof v === 'number') {
      if (!Number.isFinite(v) || v <= 0) return '';
      if (v >= 100000000) return `${(v / 100000000).toFixed(1).replace(/\.0$/, '')}亿`;
      if (v >= 10000) return `${(v / 10000).toFixed(v >= 1000000 ? 0 : 1).replace(/\.0$/, '')}万`;
      return String(Math.round(v));
    }
    const s = String(v).replace(/\s+/g, '').trim();
    if (!s || /^(赞|点赞|喜欢|评论|抢首评|收藏|转发|分享|like|comment|share|save|—|-|--|0)$/i.test(s)) return '';
    if (/^\d+$/.test(s)) return cleanVal(Number(s));
    return /\d/.test(s) ? s.slice(0, 24) : '';
  }

  function putMetrics(id, incoming) {
    if (!id || !incoming || typeof incoming !== 'object') return;
    const key = String(id).trim();
    if (!key) return;
    const hasAny = incoming.likes || incoming.comments || incoming.collects || incoming.shares || incoming.author;
    if (!hasAny) return;
    const prev = STORE[key] || {};
    STORE[key] = {
      likes: incoming.likes || prev.likes || '',
      comments: incoming.comments || prev.comments || '',
      collects: incoming.collects || prev.collects || '',
      shares: incoming.shares || prev.shares || '',
      author: incoming.author || prev.author || '',
      platform: incoming.platform || prev.platform || PLATFORM,
      source_url: incoming.source_url || prev.source_url || '',
    };
    const keys = Object.keys(STORE);
    if (keys.length > MAX_ENTRIES) {
      for (let i = 0; i < 200; i++) delete STORE[keys[i]];
    }
  }

  function extractFromNode(o) {
    if (!o || typeof o !== 'object' || Array.isArray(o)) return;

    // 1. Identify canonical video/note ID
    let id = '';
    const rawAweme = o.aweme_id || o.awemeId || o.item_id || o.itemId || '';
    if (/^\d{15,22}$/.test(String(rawAweme))) {
      id = String(rawAweme);
    } else if (o.bvid && /^BV[0-9A-Za-z]{8,14}$/.test(String(o.bvid))) {
      id = String(o.bvid);
    } else {
      const rawNote = o.note_id || o.noteId || ((o.interact_info || o.interactInfo || o.note_card || o.noteCard) ? o.id : '');
      if (/^[0-9a-f]{24}$/i.test(String(rawNote || ''))) {
        id = String(rawNote);
      }
    }

    // 2. Pull engagement stats from this node (or immediate sub-bags like note_card / aweme_info / awemeInfo)
    const target = (o.aweme_info && typeof o.aweme_info === 'object')
      ? o.aweme_info
      : ((o.awemeInfo && typeof o.awemeInfo === 'object')
          ? o.awemeInfo
          : ((o.note_card && typeof o.note_card === 'object')
              ? o.note_card
              : ((o.noteCard && typeof o.noteCard === 'object') ? o.noteCard : o)));

    if (!id) {
      const tid = target.aweme_id || target.awemeId || target.note_id || target.noteId || target.bvid || '';
      if (/^\d{15,22}$/.test(String(tid)) || /^[0-9a-f]{24}$/i.test(String(tid)) || /^BV[0-9A-Za-z]{8,14}$/.test(String(tid))) {
        id = String(tid);
      }
    }

    const stats = target.statistics || target.stats || target.statsV2 || target.interact_info || target.interactInfo || target.stat || null;
    if (id && stats && typeof stats === 'object') {
      const likes = cleanVal(
        stats.digg_count ?? stats.diggCount ??
        stats.liked_count ?? stats.likedCount ??
        stats.like ?? stats.like_count ?? stats.likeCount ?? stats.like_cnt
      );
      const comments = cleanVal(
        stats.comment_count ?? stats.commentCount ??
        stats.reply ?? stats.comment_cnt
      );
      const collects = cleanVal(
        stats.collect_count ?? stats.collectCount ??
        stats.collected_count ?? stats.collectedCount ??
        stats.favorite ?? stats.collect_cnt
      );
      const shares = cleanVal(
        stats.share_count ?? stats.shareCount ??
        stats.share ?? stats.share_cnt ?? stats.forward_count ?? stats.forwardCount
      );
      const au = target.author || target.authorInfo || target.author_info || target.user || target.owner || o.author || o.user || null;
      const author = (au && typeof au === 'object')
        ? String(au.nickname || au.nickName || au.nick_name || au.name || au.uniqueId || au.unique_id || '').replace(/\s+/g, ' ').trim().slice(0, 48)
        : '';

      if (likes || comments || collects || shares || author) {
        putMetrics(id, { likes, comments, collects, shares, author, platform: PLATFORM });
      }
    }
  }

  function harvestJson(root, maxDepth = 10) {
    if (!root || typeof root !== 'object') return;
    const seen = new Set();
    let visited = 0;
    const MAX_NODES = 6000;

    function walk(node, depth) {
      if (!node || typeof node !== 'object' || depth > maxDepth || visited > MAX_NODES || seen.has(node)) return;
      seen.add(node);
      visited++;
      if (Array.isArray(node)) {
        const len = Math.min(node.length, 80);
        for (let i = 0; i < len; i++) walk(node[i], depth + 1);
        return;
      }
      extractFromNode(node);
      const keys = Object.keys(node);
      const len = Math.min(keys.length, 80);
      for (let i = 0; i < len; i++) {
        const k = keys[i];
        if (k === 'video' || k === 'music' || k === 'text_extra' || k === 'image_list' || k === 'imageList' || k === 'comment_list') continue;
        const v = node[k];
        if (v && typeof v === 'object') walk(v, depth + 1);
      }
    }
    walk(root, 0);
  }

  function looksLikeApiUrl(url) {
    const u = String(url || '').toLowerCase();
    if (!u) return false;
    return (
      u.includes('/aweme/') ||
      u.includes('/search/') ||
      u.includes('/feed') ||
      u.includes('/web/') ||
      u.includes('/sns/web/') ||
      u.includes('/api/item') ||
      u.includes('/api/post') ||
      u.includes('/api/recommend') ||
      u.includes('/x/web-interface/') ||
      u.includes('material') ||
      u.includes('detail')
    );
  }

  function regexSweepMetrics(text) {
    // Fallback for chunked/streamed/escaped payloads (e.g. Douyin general/search/stream or __pace_f)
    try {
      const normalized = text.includes('\\"') ? text.replace(/\\"/g, '"') : text;
      const reId = /"(?:aweme_id|awemeId)"\s*:\s*"?(\d{15,22})"?/g;
      let m;
      let hits = 0;
      while ((m = reId.exec(normalized)) !== null && hits < 120) {
        const id = m[1];
        const winStart = Math.max(0, m.index - 200);
        const winEnd = Math.min(normalized.length, m.index + 6500);
        const seg = normalized.slice(winStart, winEnd);
        const digg = seg.match(/"(?:digg_count|diggCount)"\s*:\s*"?(\d+(?:\.\d+)?[万亿wkm]?)"?/i);
        const comm = seg.match(/"(?:comment_count|commentCount)"\s*:\s*"?(\d+(?:\.\d+)?[万亿wkm]?)"?/i);
        const coll = seg.match(/"(?:collect_count|collectCount)"\s*:\s*"?(\d+(?:\.\d+)?[万亿wkm]?)"?/i);
        const shar = seg.match(/"(?:share_count|shareCount)"\s*:\s*"?(\d+(?:\.\d+)?[万亿wkm]?)"?/i);
        if (digg || comm || coll || shar) {
          const nick = seg.match(/"nickname"\s*:\s*"([^"\\]{1,48})"/);
          putMetrics(id, {
            likes: digg ? cleanVal(digg[1]) : '',
            comments: comm ? cleanVal(comm[1]) : '',
            collects: coll ? cleanVal(coll[1]) : '',
            shares: shar ? cleanVal(shar[1]) : '',
            author: nick ? nick[1].trim() : '',
            platform: PLATFORM,
          });
          hits++;
        }
      }
    } catch (_) {}
  }

  function tryParseText(text) {
    if (!text || typeof text !== 'string' || text.length < 20 || text.length > 8_000_000) return;
    // Fast pre-check before JSON.parse so irrelevant API payloads cost ~0.01ms
    if (
      !text.includes('digg_count') &&
      !text.includes('diggCount') &&
      !text.includes('liked_count') &&
      !text.includes('likedCount') &&
      !text.includes('collect_count') &&
      !text.includes('collectCount') &&
      !text.includes('share_count') &&
      !text.includes('shareCount') &&
      !text.includes('"stat"')
    ) {
      return;
    }
    try {
      const obj = JSON.parse(text);
      harvestJson(obj, 10);
      return;
    } catch (_) {}

    // Fallback 1: NDJSON / chunked search stream (Douyin /aweme/v1/web/general/search/stream/)
    let parsedAnyLine = false;
    try {
      const lines = text.split(/\r?\n/);
      for (let i = 0; i < lines.length && i < 400; i++) {
        let ln = lines[i].trim();
        if (!ln) continue;
        if (ln.startsWith('data:')) ln = ln.slice(5).trim();
        if (ln.length < 20 || ln[0] !== '{') continue;
        if (
          !ln.includes('digg_count') && !ln.includes('diggCount') &&
          !ln.includes('liked_count') && !ln.includes('likedCount') &&
          !ln.includes('collect_count') && !ln.includes('share_count')
        ) continue;
        try {
          const obj = JSON.parse(ln);
          harvestJson(obj, 10);
          parsedAnyLine = true;
        } catch (_) {}
      }
    } catch (_) {}

    // Fallback 2: Regex sweep for escaped/mixed flight chunks
    if (!parsedAnyLine) {
      regexSweepMetrics(text);
    }
  }

  // 1. Passive window.fetch hook (non-blocking clone)
  if (typeof window.fetch === 'function') {
    const origFetch = window.fetch;
    window.fetch = function (...args) {
      const req0 = args[0];
      const reqUrl = typeof req0 === 'string'
        ? req0
        : (req0 && (req0.url || req0.href)) || (req0 ? String(req0) : '');
      const p = origFetch.apply(this, args);
      if (looksLikeApiUrl(reqUrl)) {
        p.then((resp) => {
          try {
            if (!resp || resp.ok === false) return;
            const ct = (resp.headers && resp.headers.get && resp.headers.get('content-type')) || '';
            if (ct && !ct.includes('json') && !ct.includes('text') && !ct.includes('octet-stream') && !ct.includes('event-stream')) return;
            resp.clone().text().then(tryParseText).catch(() => {});
          } catch (_) {}
        }).catch(() => {});
      }
      return p;
    };
  }

  // 2. Passive XMLHttpRequest hook
  if (typeof XMLHttpRequest !== 'undefined' && XMLHttpRequest.prototype) {
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
      this.__sg_url__ = typeof url === 'string' ? url : (url ? String(url) : '');
      return origOpen.call(this, method, url, ...rest);
    };
    XMLHttpRequest.prototype.send = function (...args) {
      if (looksLikeApiUrl(this.__sg_url__)) {
        this.addEventListener('load', () => {
          try {
            if (this.responseType === '' || this.responseType === 'text') {
              tryParseText(this.responseText);
            } else if (this.responseType === 'json' && this.response && typeof this.response === 'object') {
              harvestJson(this.response, 10);
            }
          } catch (_) {}
        });
      }
      return origSend.apply(this, args);
    };
  }

  // 3. Initial SSR state scan (for direct /video/<id> or /explore/<id> landings with zero XHR)
  function scanSsrBlobs() {
    try {
      if (window._ROUTER_DATA && typeof window._ROUTER_DATA === 'object') harvestJson(window._ROUTER_DATA, 10);
    } catch (_) {}
    try {
      if (window.__INITIAL_STATE__ && typeof window.__INITIAL_STATE__ === 'object') harvestJson(window.__INITIAL_STATE__, 10);
    } catch (_) {}
    try {
      const rd = document.getElementById('RENDER_DATA');
      if (rd && rd.textContent && rd.textContent.length > 30) {
        const dec = decodeURIComponent(rd.textContent.trim());
        tryParseText(dec);
      }
    } catch (_) {}
    try {
      const ud = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
      if (ud && ud.textContent && ud.textContent.length > 30) {
        tryParseText(ud.textContent.trim());
      }
    } catch (_) {}
    try {
      const scripts = document.querySelectorAll ? document.querySelectorAll('script:not([src])') : [];
      for (let i = 0; i < scripts.length && i < 60; i++) {
        const txt = scripts[i].textContent || '';
        if (txt.length >= 60 && txt.length <= 2_500_000 && (
          txt.includes('digg_count') || txt.includes('diggCount') ||
          txt.includes('liked_count') || txt.includes('likedCount')
        )) {
          regexSweepMetrics(txt);
        }
      }
    } catch (_) {}
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      scanSsrBlobs();
      setTimeout(scanSsrBlobs, 1200);
    });
  } else {
    scanSsrBlobs();
    setTimeout(scanSsrBlobs, 1200);
  }

  // Public helper for content_overlay.js & background.js
  window.__SCENEGIF_LOOKUP_METRICS__ = function (idOrUrl) {
    if (!idOrUrl) return null;
    const s = String(idOrUrl);
    if (STORE[s]) return { ...STORE[s] };
    const mNum = s.match(/(?:video|note|photo|modal_id)[/=](\d{15,22})/i) || s.match(/\b(\d{15,22})\b/);
    if (mNum && STORE[mNum[1]]) return { ...STORE[mNum[1]] };
    const mXhs = s.match(/\/(?:explore|item)\/([0-9a-f]{24})/i) || s.match(/\b([0-9a-f]{24})\b/i);
    if (mXhs && STORE[mXhs[1]]) return { ...STORE[mXhs[1]] };
    const mBv = s.match(/\b(BV[0-9A-Za-z]{8,14})\b/);
    if (mBv && STORE[mBv[1]]) return { ...STORE[mBv[1]] };
    return null;
  };
})();
