// SceneGIF MAIN-world Auto Waterfall Card Push Button Overlay (v1.0.8)
(function () {
  if (window.__SCENEGIF_OVERLAY_SCRIPT_LOADED__) return;
  window.__SCENEGIF_OVERLAY_SCRIPT_LOADED__ = true;

  const STYLE_ID = '__scenegif_card_btn_style__';
  const HIDE_CLS = 'scenegif-hide-overlay';

  function isElementActuallyVisible(el, minW = 200, minH = 200) {
    if (!el || !el.isConnected) return false;
    try {
      const cs = window.getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) <= 0.05) {
        return false;
      }
      const r = el.getBoundingClientRect();
      return r.width >= minW && r.height >= minH && r.bottom > 0 && r.right > 0;
    } catch (_) {
      return false;
    }
  }

  function hasVisibleSelector(selector, minW = 240, minH = 240) {
    const els = document.querySelectorAll(selector);
    for (const el of els) {
      if (isElementActuallyVisible(el, minW, minH)) return true;
    }
    return false;
  }

  function isDetailOrModalView() {
    const host = (window.location.hostname || '').toLowerCase();
    const path = window.location.pathname || '';
    const search = window.location.search || '';
    const href = window.location.href || '';

    // Never show card buttons on dedicated live-stream subdomains (live.douyin.com / live.bilibili.com)
    if (host.startsWith('live.')) return true;

    // 1. URL-based detail page / modal detection across supported platforms
    if (host.includes('douyin.com')) {
      if (/\/(?:video|note)\/\d+/i.test(path)) return true;
      if (/[?&]modal_id=\d+/i.test(search)) return true;
    }
    if (host.includes('tiktok.com')) {
      if (/\/(?:video|photo)\/\d+/i.test(path)) return true;
      if (/\/live(?:\/|\?|$)/i.test(path)) return true;
      if (hasVisibleSelector('[data-e2e="browse-video"], [class*="DivBrowserModeContainer"]', 300, 300)) return true;
      // Hide floating card buttons on fullscreen single-video swipe feeds (For You / Following / Friends)
      if (/^\/(?:following|friends)?\/?$/i.test(path)) {
        const visibleFullVids = Array.from(document.querySelectorAll('video')).filter(v => {
          if (!isElementActuallyVisible(v, 240, window.innerHeight * 0.58)) return false;
          const r = v.getBoundingClientRect();
          return r.top >= -40 && r.top <= 200;
        });
        if (visibleFullVids.length > 0 && document.querySelectorAll('[data-e2e="explore-item"], [data-e2e="user-post-item"]').length < 3) {
          return true;
        }
      }
    }
    if (host.includes('xiaohongshu.com')) {
      if (/\/explore\/[0-9a-f]{16,}/i.test(path)) return true;
      if (/\/discovery\/item\/[0-9a-f]{16,}/i.test(path)) return true;
      if (/\/user\/profile\/[^/]+\/[0-9a-f]{16,}/i.test(path)) return true;
      if (/\/search_result\/[0-9a-f]{16,}/i.test(path)) return true;
      // Only treat XHS detail modal as open when actually visible in viewport
      if (hasVisibleSelector('#noteContainer, .note-detail-mask, .note-detail-dialog', 260, 260)) return true;
    }
    if (host.includes('bilibili.com')) {
      if (/\/video\/(?:BV|av)/i.test(path)) return true;
    }
    if (/\/(?:detail|material\/detail|aweme\/detail)(?:\/|\?|$)/i.test(href)) {
      return true;
    }

    // 2. DOM-based Douyin detail modal overlay detection (when modal opens over feed/profile)
    if (host.includes('douyin.com')) {
      if (hasVisibleSelector(
        '#modal-player-container, [data-e2e="modal-player"], .modal-video-container, [class*="modalVideo"], [class*="detailModal"]',
        300,
        300
      )) {
        return true;
      }
      // Only hide on Douyin "/" fullscreen single-video swipe feed (never when waterfall cards exist)
      if (path === '/') {
        const visibleFullVids = Array.from(document.querySelectorAll('video')).filter(v => {
          if (!isElementActuallyVisible(v, 260, window.innerHeight * 0.68)) return false;
          const r = v.getBoundingClientRect();
          return r.top >= -40 && r.top <= 160;
        });
        if (visibleFullVids.length > 0) {
          const waterfallCardImgs = Array.from(document.querySelectorAll('img')).filter(img => {
            const r = img.getBoundingClientRect();
            return r.width >= 120 && r.height >= 120 && r.width <= window.innerWidth * 0.45 && r.top < window.innerHeight && r.bottom > 0;
          });
          if (waterfallCardImgs.length < 4) return true;
        }
      }
    }

    return false;
  }

  function clearOverlayButtons() {
    document.querySelectorAll('.__scenegif_card_bar__, .__scenegif_card_push_btn__').forEach(b => b.remove());
    document.querySelectorAll('[data-scenegif-bound]').forEach(el => el.removeAttribute('data-scenegif-bound'));
  }

  function syncOverlayVisibility() {
    if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return false;
    if (isDetailOrModalView()) {
      document.documentElement.classList.add(HIDE_CLS);
      clearOverlayButtons();
      return false;
    }
    document.documentElement.classList.remove(HIDE_CLS);
    return true;
  }

  const normUrl = (u) => {
    if (typeof u !== 'string') return '';
    const s = u.trim();
    if (s.startsWith('//')) return 'https:' + s;
    return /^https?:\/\//i.test(s) ? s : '';
  };

  function cleanMetricVal(v) {
    if (v === null || v === undefined || typeof v === 'boolean') return '';
    if (typeof v === 'number') {
      if (!Number.isFinite(v) || v <= 0) return '';
      if (v >= 10000) return `${(v / 10000).toFixed(v >= 1000000 ? 0 : 1).replace(/\.0$/, '')}万`;
      return String(Math.round(v));
    }
    const s = String(v).replace(/\s+/g, '').trim();
    if (!s || /^(赞|点赞|喜欢|评论|抢首评|收藏|转发|分享|like|comment|share|save|—|-|--)$/i.test(s)) return '';
    return /\d/.test(s) ? s.slice(0, 24) : '';
  }

  function mergeMetrics(a, b) {
    const out = { ...(a || {}) };
    if (b && typeof b === 'object') {
      for (const k of ['likes', 'comments', 'collects', 'shares', 'author', 'platform', 'source_url']) {
        if (!out[k] && b[k]) out[k] = b[k];
      }
    }
    return out;
  }

  function detectPlatformFromHost(host) {
    const h = String(host || window.location.hostname || '').toLowerCase();
    if (h.includes('douyin.com')) return 'douyin';
    if (h.includes('xiaohongshu.com')) return 'xhs';
    if (h.includes('tiktok.com')) return 'tiktok';
    if (h.includes('bilibili.com')) return 'bilibili';
    if (h.includes('oceanengine.com')) return 'oceanengine';
    if (h.includes('chanmama.com')) return 'chanmama';
    if (h.includes('kaogujia.com')) return 'kaogujia';
    return 'web';
  }

  function extractMetricsFromObj(o) {
    if (!o || typeof o !== 'object') return null;
    const out = {};
    const stats = o.stats || o.statistics || o.statsV2 || o.interactInfo || o.interact_info || o.stat
      || (o.noteCard && (o.noteCard.interactInfo || o.noteCard.interact_info))
      || (o.awemeInfo && (o.awemeInfo.stats || o.awemeInfo.statistics))
      || null;
    if (stats && typeof stats === 'object') {
      const likes = cleanMetricVal(stats.diggCount ?? stats.digg_count ?? stats.likedCount ?? stats.liked_count ?? stats.like ?? stats.likeCount ?? stats.like_cnt);
      const comments = cleanMetricVal(stats.commentCount ?? stats.comment_count ?? stats.reply ?? stats.comment_cnt);
      const collects = cleanMetricVal(stats.collectCount ?? stats.collect_count ?? stats.collectedCount ?? stats.collected_count ?? stats.favorite ?? stats.collect_cnt);
      const shares = cleanMetricVal(stats.shareCount ?? stats.share_count ?? stats.share ?? stats.share_cnt ?? stats.forwardCount);
      if (likes) out.likes = likes;
      if (comments) out.comments = comments;
      if (collects) out.collects = collects;
      if (shares) out.shares = shares;
    }
    if (!out.likes) {
      const l = cleanMetricVal(o.diggCount ?? o.digg_count ?? o.likedCount ?? o.likeCount ?? o.like_cnt);
      if (l) out.likes = l;
    }
    if (!out.comments) {
      const c = cleanMetricVal(o.commentCount ?? o.comment_count ?? o.comment_cnt);
      if (c) out.comments = c;
    }
    if (!out.collects) {
      const col = cleanMetricVal(o.collectCount ?? o.collect_count ?? o.collectedCount ?? o.collect_cnt);
      if (col) out.collects = col;
    }
    if (!out.shares) {
      const sh = cleanMetricVal(o.shareCount ?? o.share_count ?? o.share_cnt);
      if (sh) out.shares = sh;
    }
    const authorObj = o.authorInfo || o.author || o.user || o.owner || (o.noteCard && o.noteCard.user) || null;
    if (authorObj && typeof authorObj === 'object') {
      const nick = String(authorObj.nickname || authorObj.nickName || authorObj.name || authorObj.uniqueId || '').replace(/\s+/g, ' ').trim().slice(0, 48);
      if (nick) out.author = nick;
    } else if (typeof o.authorName === 'string' && o.authorName.trim()) {
      out.author = o.authorName.trim().slice(0, 48);
    }
    return Object.keys(out).length ? out : null;
  }

  function extractMetricsFromCardDom(cardHost, host) {
    if (!cardHost || typeof cardHost.querySelector !== 'function') return {};
    const out = {};
    const pickTxt = (sels) => {
      for (const s of sels) {
        const el = cardHost.querySelector(s);
        if (el && el.innerText) {
          const v = cleanMetricVal(el.innerText);
          if (v) return v;
        }
      }
      return '';
    };
    if (host.includes('douyin.com')) {
      out.likes = pickTxt(['[data-e2e="video-player-digg"]', '[class*="digg" i]', '[class*="likeCount" i]', '[class*="like-count" i]']);
      out.comments = pickTxt(['[data-e2e="video-player-comment"]', '[class*="commentCount" i]']);
      out.collects = pickTxt(['[data-e2e="video-player-collect"]', '[class*="collectCount" i]']);
      out.shares = pickTxt(['[data-e2e="video-player-share"]', '[class*="shareCount" i]']);
      const aEl = cardHost.querySelector('[data-e2e="feed-video-nickname"], [class*="author-name" i], [class*="authorName" i], [class*="nickname" i]');
      if (aEl && aEl.innerText) out.author = aEl.innerText.replace(/^@+/, '').trim().slice(0, 48);
    } else if (host.includes('xiaohongshu.com')) {
      out.likes = pickTxt(['.like-wrapper .count', '.count', '[class*="like" i] span']);
      const aEl = cardHost.querySelector('.author .name, .name, [class*="author" i]');
      if (aEl && aEl.innerText) out.author = aEl.innerText.trim().slice(0, 48);
    } else if (host.includes('tiktok.com')) {
      out.likes = pickTxt(['[data-e2e="like-count"]', 'strong[data-e2e="video-views"]']);
      out.comments = pickTxt(['[data-e2e="comment-count"]']);
      out.collects = pickTxt(['[data-e2e="undefined-count"]']);
      out.shares = pickTxt(['[data-e2e="share-count"]']);
      const aEl = cardHost.querySelector('[data-e2e="search-card-user-unique-id"], [data-e2e="explore-card-user-unique-id"]');
      if (aEl && aEl.innerText) out.author = aEl.innerText.trim().slice(0, 48);
    }
    const clean = {};
    for (const k of Object.keys(out)) {
      if (out[k]) clean[k] = out[k];
    }
    return clean;
  }

  function normalizeXhsNoteHref(rawHref) {
    if (!rawHref || typeof rawHref !== 'string') return '';
    let abs = '';
    try {
      abs = new URL(rawHref, window.location.origin).href;
    } catch (_) {
      return '';
    }
    try {
      const u = new URL(abs);
      if (!u.hostname.toLowerCase().includes('xiaohongshu.com')) return abs;
      const p = u.pathname || '';
      const m =
        p.match(/\/explore\/([0-9a-f]{16,})/i) ||
        p.match(/\/discovery\/item\/([0-9a-f]{16,})/i) ||
        p.match(/\/user\/profile\/[^/]+\/([0-9a-f]{16,})/i) ||
        p.match(/\/search_result\/([0-9a-f]{16,})/i);
      if (!m) return '';
      const noteId = m[1];
      return `https://www.xiaohongshu.com/explore/${noteId}${u.search || ''}`;
    } catch (_) {
      return '';
    }
  }

  function parseCardAnchorHref(rawHref) {
    if (!rawHref || typeof rawHref !== 'string') return null;
    let abs = '';
    try {
      abs = new URL(rawHref, window.location.origin).href;
    } catch (_) {
      return null;
    }
    // Douyin & TikTok (/@user/video/<id>, /@user/photo/<id>, /video/<id>, /note/<id>, ?modal_id=<id>)
    const dm = abs.match(/\/(?:video|note|photo)\/(\d{15,22})/) || abs.match(/[?&]modal_id=(\d{15,22})/);
    if (dm) {
      return { awemeId: dm[1], anchorHref: abs };
    }
    // Xiaohongshu (explore / discovery / user profile / search_result)
    const xhsHref = normalizeXhsNoteHref(abs);
    if (xhsHref) {
      return { awemeId: '', anchorHref: xhsHref };
    }
    // Bilibili
    if (/bilibili\.com\/video\/(?:BV[\w]+|av\d+)/i.test(abs)) {
      return { awemeId: '', anchorHref: abs };
    }
    return null;
  }

  const isLikelyVideoUrl = (u) => {
    const s = normUrl(u);
    if (!s || s.startsWith('blob:')) return false;
    if (/\.(png|jpe?g|webp|gif|svg|css|js|ico|woff2?|json|flv|m3u8)(\?|$)/i.test(s)) return false;
    if (/pull-flv|pull-hls|pull-cmaf|\/webcast\/|live\.douyin\.com|live\.bilibili\.com|tiktok\.com\/@[^/]+\/live|tiktok\.com\/live/i.test(s)) return false;
    return /\.(mp4|mov|m4v|webm)(\?|$)/i.test(s) || /douyinvod\.com|douyinstatic\.com|bytevcloud|snssdk\.com|xhscdn\.com|tiktokcdn\.com|tiktokv\.com|tos-cn-ve|mime_type=video/i.test(s);
  };
  const cleanText = (s, maxLen = 52) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, maxLen);

  function isCircularElement(node) {
    if (!node || node.nodeType !== 1) return false;
    try {
      const r = node.getBoundingClientRect();
      if (r.width < 24 || r.height < 24) return false;
      const ratio = r.width / r.height;
      if (ratio < 0.78 || ratio > 1.28) return false;
      const br = (window.getComputedStyle(node).borderRadius || '').trim();
      if (!br || br === '0px') return false;
      const firstToken = br.split(/[\s/]+/)[0];
      if (firstToken.endsWith('%')) {
        return parseFloat(firstToken) >= 40;
      }
      if (firstToken.endsWith('px')) {
        return parseFloat(firstToken) >= Math.min(r.width, r.height) * 0.42;
      }
    } catch (_) {}
    return false;
  }

  function isAvatarElement(el, cardHost) {
    if (!el || el.nodeType !== 1) return false;
    const isImg = el.tagName === 'IMG';
    if (isImg) {
      const src = el.currentSrc || el.src || '';
      if (/aweme-avatar|tos-cn-avt|tos-[a-z0-9]+-avt|sns-avatar|\/avatar\/|avatar_thumb|avatar_larger|avatar_medium|user-avatar|headimg|hdslb\.com\/bfs\/face\//i.test(src)) {
        return true;
      }
      if (/头像/.test(el.alt || '')) return true;
      if (isCircularElement(el) || isCircularElement(el.parentElement)) return true;
    }
    if (cardHost && isCircularElement(cardHost)) return true;

    const avatarSel = '[class*="avatar" i], [data-e2e*="avatar" i], [data-e2e="user-info"], [data-e2e="user-detail"], [class*="user-info" i], [class*="userInfo" i], [class*="profile-header" i], [class*="user-head" i], [class*="author-info" i]';
    let cur = el;
    for (let i = 0; cur && i < 5; i++, cur = cur.parentElement) {
      if (cur.matches && cur.matches(avatarSel)) return true;
    }
    if (cardHost && cardHost.matches && cardHost.matches(avatarSel)) return true;
    return false;
  }

  function isLiveCard(el, cardHost, info) {
    if (info && info.isLive) return true;
    const liveUrlRe = /\.flv(\?|$)|\.m3u8(\?|$)|pull-flv|pull-hls|pull-cmaf|live\.douyin\.com|live\.bilibili\.com|\/webcast\/|webcast_room|room_id=|xiaohongshu\.com\/live|tiktok\.com\/@[^/]+\/live|tiktok\.com\/live/i;
    if (info && (liveUrlRe.test(info.mediaUrl || '') || liveUrlRe.test(info.anchorHref || ''))) return true;
    if (el && el.tagName === 'VIDEO' && liveUrlRe.test(el.currentSrc || el.src || '')) return true;

    if (cardHost && typeof cardHost.querySelectorAll === 'function') {
      const anchors = cardHost.querySelectorAll('a[href]');
      for (const a of anchors) {
        if (liveUrlRe.test(a.getAttribute('href') || a.href || '')) return true;
      }
      if (cardHost.querySelector(
        '[class*="live-tag" i], [class*="liveTag" i], [class*="live-badge" i], [class*="liveBadge" i], [class*="live-status" i], [class*="liveStatus" i], [class*="living-tag" i], [class*="webcast" i], [data-e2e*="live" i]'
      )) {
        return true;
      }
      // Inspect short leaf badge labels only (avoids false positives on video titles mentioning "直播")
      const badgeRe = /^(?:直播中|正在直播|直播|LIVE|开播中|连麦中|语音直播|电台直播|看直播|进入直播间)$/i;
      const viewersRe = /^\d+(?:\.\d+)?[万w]?人在看$/i;
      const nodes = cardHost.querySelectorAll('span, div, p, i, em, b, a');
      for (const n of nodes) {
        if (n.children && n.children.length > 1) continue;
        const txt = (n.textContent || '').replace(/\s+/g, '').trim();
        if (!txt || txt.length > 12) continue;
        if (badgeRe.test(txt) || viewersRe.test(txt)) return true;
      }
    }
    return false;
  }

  function pickMedia(obj) {
    if (!obj || typeof obj !== 'object') return '';
    const vObj = obj.video || obj;
    // Priority for Xiaohongshu: watermark-free originVideoKey (before watermarked masterUrl)
    const originKey =
      (vObj.consumer && vObj.consumer.originVideoKey) ||
      (obj.consumer && obj.consumer.originVideoKey) ||
      vObj.originVideoKey ||
      obj.originVideoKey;
    if (typeof originKey === 'string' && originKey.trim() && !originKey.includes(' ')) {
      const ck = originKey.trim().replace(/^\/+/, '');
      return ck.startsWith('http') ? ck : `https://sns-video-bd.xhscdn.com/${ck}`;
    }
    for (const pa of [vObj.playAddr, vObj.play_addr, obj.playAddr, obj.play_addr]) {
      if (!pa) continue;
      if (Array.isArray(pa) && pa[0]) {
        const u = typeof pa[0] === 'string' ? pa[0] : (pa[0].src || pa[0].url);
        if (normUrl(u)) return normUrl(u);
      }
      if (typeof pa === 'object') {
        const list = pa.urlList || pa.url_list;
        if (Array.isArray(list) && list.length > 0) {
          const valid = list.map(normUrl).filter(Boolean);
          const preferred = valid.find(u => /douyinvod\.com/i.test(u) && !/-ov\./i.test(u))
            || valid.find(u => !/-ov\.zjcdn\.com/i.test(u))
            || valid[0];
          if (preferred) return preferred;
        }
      }
    }
    for (const k of ['masterUrl', 'videoUrl', 'video_url', 'playUrl', 'play_url', 'materialUrl', 'src']) {
      if (typeof obj[k] === 'string' && isLikelyVideoUrl(obj[k])) return normUrl(obj[k]);
    }
    return '';
  }

  function deepFind(rootObj, maxDepth = 4) {
    if (!rootObj || typeof rootObj !== 'object') return null;
    const seen = new Set();
    let best = null;
    const isXhsHost = (window.location.hostname || '').toLowerCase().includes('xiaohongshu.com');

    function walk(o, d) {
      if (!o || typeof o !== 'object' || d > maxDepth || seen.has(o) || o instanceof Node || o === window) return;
      seen.add(o);
      // Detect live-stream card payloads (Douyin awemeType=101 / cellRoom / roomId / liveRoom / isLive)
      if (
        o.awemeType === 101 ||
        o.aweme_type === 101 ||
        o.isLive === true ||
        o.is_live === true ||
        o.type === 'live' ||
        o.noteType === 'live' ||
        (o.cellRoom && typeof o.cellRoom === 'object') ||
        (o.cell_room && typeof o.cell_room === 'object') ||
        (o.liveRoom && typeof o.liveRoom === 'object') ||
        (o.roomId && /^\d{10,}$/.test(String(o.roomId))) ||
        (o.room_id && /^\d{10,}$/.test(String(o.room_id)))
      ) {
        best = { isLive: true, awemeId: '', mediaUrl: '', anchorHref: '', desc: '', sc: 9999 };
        return;
      }
      const id = String(o.awemeId || o.aweme_id || o.itemId || '');
      const validId = /^\d{15,22}$/.test(id) ? id : '';
      const mediaUrl = pickMedia(o);
      const desc = cleanText(o.desc || o.title || o.displayTitle || o.itemTitle || o.materialTitle || '');
      const metrics = extractMetricsFromObj(o);

      let xhsHref = '';
      if (isXhsHost) {
        const rawNoteId = String(o.noteId || o.note_id || (o.noteCard && o.id) || (o.xsecToken && o.id) || '');
        if (/^[0-9a-f]{24}$/i.test(rawNoteId)) {
          const tk = String(o.xsecToken || o.xsec_token || '').trim();
          xhsHref = tk
            ? `https://www.xiaohongshu.com/explore/${rawNoteId}?xsec_token=${encodeURIComponent(tk)}&xsec_source=pc_feed`
            : `https://www.xiaohongshu.com/explore/${rawNoteId}`;
        }
      }

      if (validId || mediaUrl || xhsHref) {
        const hasMet = Boolean(metrics && (metrics.likes || metrics.comments || metrics.collects || metrics.shares));
        const sc = (mediaUrl ? 300 : 0) + (validId ? 150 : 0) + (xhsHref ? 140 : 0) + (desc ? 40 : 0) + (hasMet ? 25 : 0);
        if (!best || sc > best.sc) {
          best = {
            awemeId: validId || (best && best.awemeId) || '',
            mediaUrl: mediaUrl || (best && best.mediaUrl) || '',
            anchorHref: xhsHref || (best && best.anchorHref) || '',
            desc: desc || (best && best.desc) || '',
            socialMetrics: mergeMetrics(best && best.socialMetrics, metrics),
            sc,
          };
        } else if (hasMet || (metrics && metrics.author)) {
          best.socialMetrics = mergeMetrics(best.socialMetrics, metrics);
        }
        if (validId && mediaUrl && desc && hasMet) return;
      }
      const keys = Array.isArray(o) ? [0, 1, 2, 3].filter(i => i < o.length) : Object.keys(o).slice(0, 80);
      for (const k of keys) {
        if (typeof k === 'string' && (k.startsWith('_') || k === 'children' || k === 'return' || k === 'stateNode')) continue;
        try { walk(o[k], d + 1); } catch (_) {}
      }
    }
    walk(rootObj, 0);
    return best;
  }

  function findAnchorInContainer(container) {
    if (!container || typeof container.querySelectorAll !== 'function') return null;
    const anchors = container.querySelectorAll('a[href]');
    let fallback = null;
    for (const a of anchors) {
      const parsed = parseCardAnchorHref(a.getAttribute('href') || a.href);
      if (!parsed) continue;
      // Prefer links carrying xsec_token (critical for Xiaohongshu SSR download)
      if (parsed.anchorHref && parsed.anchorHref.includes('xsec_token=')) return parsed;
      if (!fallback) fallback = parsed;
    }
    return fallback;
  }

  function findPayloadUp(el, cardHost) {
    let best = null;
    let cur = el;
    for (let up = 0; cur && up < 10; up++, cur = cur.parentElement) {
      if (cur.id) {
        const m = cur.id.match(/(\d{15,22})/);
        if (m) best = best || { awemeId: m[1], mediaUrl: '', desc: '', sc: 120 };
      }
      if (cur.tagName === 'A' && (cur.getAttribute('href') || cur.href)) {
        const parsed = parseCardAnchorHref(cur.getAttribute('href') || cur.href);
        if (parsed) {
          best = best || { awemeId: '', mediaUrl: '', desc: '', sc: 130 };
          if (parsed.awemeId && !best.awemeId) best.awemeId = parsed.awemeId;
          if (parsed.anchorHref && (!best.anchorHref || parsed.anchorHref.includes('xsec_token='))) {
            best.anchorHref = parsed.anchorHref;
          }
        }
      }
      try {
        const fk = Object.keys(cur).find(k => k.startsWith('__reactFiber$') || k.startsWith('__reactProps$'));
        if (fk && cur[fk]) {
          let f = cur[fk];
          if (fk.startsWith('__reactProps$')) {
            const r = deepFind(f, 4);
            if (r && (!best || r.sc > best.sc)) best = { ...(best || {}), ...r };
          } else {
            for (let fu = 0; f && fu < 26; fu++, f = f.return) {
              for (const bag of [f.memoizedProps, f.memoizedState]) {
                const r = deepFind(bag, 4);
                if (r && (!best || r.sc > best.sc)) {
                  best = { ...(best || {}), ...r, socialMetrics: mergeMetrics(best && best.socialMetrics, r.socialMetrics) };
                  if (best.awemeId && best.mediaUrl && best.desc && best.socialMetrics && best.socialMetrics.likes) return best;
                } else if (r && r.socialMetrics && best) {
                  best.socialMetrics = mergeMetrics(best.socialMetrics, r.socialMetrics);
                }
              }
            }
          }
        }
      } catch (_) {}
      try {
        const vue = cur.__vueParentComponent || cur.__vue__;
        if (vue) {
          for (const bag of [vue.props, vue.setupState, vue.data, vue.$props, vue.$data]) {
            const r = deepFind(bag, 4);
            if (r && (!best || r.sc > best.sc)) {
              best = { ...(best || {}), ...r };
              if (best.mediaUrl) return best;
            }
          }
        }
      } catch (_) {}
    }

    // Also inspect sibling/child <a href> inside cardHost (Xiaohongshu places hidden/title <a> as sibling of <img>!)
    if (cardHost && (!best || !best.anchorHref || !best.anchorHref.includes('xsec_token='))) {
      const inner = findAnchorInContainer(cardHost);
      if (inner) {
        best = best || { awemeId: '', mediaUrl: '', desc: '', sc: 135 };
        if (inner.awemeId && !best.awemeId) best.awemeId = inner.awemeId;
        if (inner.anchorHref && (!best.anchorHref || inner.anchorHref.includes('xsec_token='))) {
          best.anchorHref = inner.anchorHref;
        }
      }
    }
    return best;
  }

  function pickCardHost(mediaEl) {
    if (mediaEl.tagName === 'SECTION' && mediaEl.classList.contains('note-item')) {
      return mediaEl;
    }
    const tkCardSel = '[data-e2e="explore-item"], [data-e2e="user-post-item"], [data-e2e="search_video-item"], [data-e2e="search_top-item"], [data-e2e="challenge-item"], [data-e2e="music-item"]';
    if (mediaEl.matches && mediaEl.matches(tkCardSel)) {
      return mediaEl;
    }
    const tkCard = mediaEl.closest && mediaEl.closest(tkCardSel);
    if (tkCard) {
      const tr = tkCard.getBoundingClientRect();
      if (tr.width >= 100 && tr.height >= 100 && tr.width <= window.innerWidth * 0.72) {
        return tkCard;
      }
    }
    const xhsCard = mediaEl.closest && mediaEl.closest('section.note-item');
    if (xhsCard) {
      const xr = xhsCard.getBoundingClientRect();
      if (xr.width >= 100 && xr.height >= 100 && xr.width <= window.innerWidth * 0.72) {
        return xhsCard;
      }
    }
    let hostEl = mediaEl.parentElement;
    let cur = hostEl;
    for (let i = 0; cur && i < 6; i++, cur = cur.parentElement) {
      const r = cur.getBoundingClientRect();
      if (r.width >= 100 && r.height >= 100 && r.width <= window.innerWidth * 0.72) {
        hostEl = cur;
        if (cur.tagName === 'LI' || cur.tagName === 'SECTION' || cur.tagName === 'ARTICLE' || (cur.id && cur.id.startsWith('waterfall'))) {
          break;
        }
      } else {
        break;
      }
    }
    return hostEl;
  }

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = `
      html.${HIDE_CLS} .__scenegif_card_bar__,
      html.${HIDE_CLS} .__scenegif_card_push_btn__ {
        display: none !important;
      }
      .__scenegif_card_bar__ {
        position: absolute !important;
        top: 8px !important;
        right: 8px !important;
        z-index: 12 !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 4px !important;
      }
      .__scenegif_card_push_btn__,
      .__scenegif_card_dl_btn__ {
        position: relative !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 3px !important;
        padding: 4px 9px !important;
        border-radius: 999px !important;
        border: 1px solid rgba(255,255,255,0.34) !important;
        background: rgba(15, 23, 42, 0.82) !important;
        color: #ffffff !important;
        font-size: 12px !important;
        font-weight: 600 !important;
        line-height: 1.3 !important;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif !important;
        backdrop-filter: blur(8px) !important;
        -webkit-backdrop-filter: blur(8px) !important;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.32) !important;
        cursor: pointer !important;
        transition: transform 0.14s ease, background 0.14s ease !important;
      }
      .__scenegif_card_dl_btn__ {
        padding: 4px 8px !important;
      }
      .__scenegif_card_push_btn__:hover {
        background: rgba(37, 99, 235, 0.96) !important;
        transform: scale(1.05) !important;
      }
      .__scenegif_card_dl_btn__:hover {
        background: rgba(13, 148, 136, 0.96) !important;
        transform: scale(1.05) !important;
      }
      .__scenegif_card_push_btn__.is-sent,
      .__scenegif_card_dl_btn__.is-sent {
        background: rgba(22, 163, 74, 0.94) !important;
      }
      .__scenegif_card_push_btn__.is-err,
      .__scenegif_card_dl_btn__.is-err {
        background: rgba(220, 38, 38, 0.94) !important;
      }
    `;
    (document.head || document.documentElement).appendChild(st);
  }

  async function fetchXhsNoteInTab(noteUrl) {
    if (!noteUrl || !/xiaohongshu\.com/i.test(noteUrl)) return null;
    try {
      const resp = await fetch(noteUrl, {
        credentials: 'include',
        headers: { 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8' },
      });
      if (!resp.ok) return null;
      const htmlText = await resp.text();
      if (!htmlText) return null;
      const idx = htmlText.indexOf('window.__INITIAL_STATE__');
      if (idx < 0) return null;
      const eqIdx = htmlText.indexOf('=', idx);
      const braceIdx = htmlText.indexOf('{', eqIdx);
      if (braceIdx < 0) return null;
      const endIdx = htmlText.indexOf('</script>', braceIdx);
      let raw = (endIdx > braceIdx ? htmlText.slice(braceIdx, endIdx) : htmlText.slice(braceIdx)).trim();
      raw = raw.replace(/;+\s*$/, '');
      const sanitized = raw.replace(/(?<=[:\[,])\s*undefined\b/g, ' null');
      const state = JSON.parse(sanitized);
      const noteMap = state && state.note && state.note.noteDetailMap;
      const idM = noteUrl.match(/\/(?:explore|item)\/([0-9a-f]{16,})/i);
      const targetId = idM ? idM[1] : '';
      let noteObj = null;
      if (noteMap && typeof noteMap === 'object') {
        const keys = targetId && noteMap[targetId] ? [targetId] : Object.keys(noteMap);
        for (const k of keys) {
          if (noteMap[k] && noteMap[k].note && (noteMap[k].note.imageList || noteMap[k].note.video || noteMap[k].note.type)) {
            noteObj = noteMap[k].note;
            break;
          }
        }
      }
      if (!noteObj && state && state.noteData && state.noteData.data && state.noteData.data.noteData) {
        noteObj = state.noteData.data.noteData;
      }
      if (!noteObj) return null;

      const noteType = String(noteObj.type || '').toLowerCase();
      const title = cleanText(noteObj.title || noteObj.desc || '', 52);
      const xhsMetrics = mergeMetrics(extractMetricsFromObj(noteObj), { platform: 'xhs', source_url: noteUrl });

      // Video note -> extract watermark-free originVideoKey (NEVER fall through to imageList cover photo!)
      if (noteType === 'video') {
        if (noteObj.video && typeof noteObj.video === 'object') {
          const ok = (noteObj.video.consumer && noteObj.video.consumer.originVideoKey) || noteObj.video.originVideoKey || '';
          if (typeof ok === 'string' && ok.trim()) {
            return {
              mediaUrl: `https://sns-video-bd.xhscdn.com/${ok.trim().replace(/^\/+/, '')}`,
              imageUrls: [],
              title,
              socialMetrics: xhsMetrics,
            };
          }
          const stream = noteObj.video.media && noteObj.video.media.stream;
          const h264 = stream && Array.isArray(stream.h264) && stream.h264[0] && stream.h264[0].masterUrl;
          if (typeof h264 === 'string' && h264.startsWith('http')) {
            return { mediaUrl: h264, imageUrls: [], title, socialMetrics: xhsMetrics };
          }
        }
        return null;
      }

      // Photo / Live-Photo note -> extract full HD imageList (prefer WB_DFT / urlDefault)
      const imgUrls = [];
      const seen = new Set();
      if (Array.isArray(noteObj.imageList)) {
        for (const item of noteObj.imageList) {
          if (!item || typeof item !== 'object') continue;
          let picked = '';
          if (Array.isArray(item.infoList)) {
            const dft = item.infoList.find(x => x && x.imageScene === 'WB_DFT' && x.url);
            picked = (dft && dft.url) || (item.infoList.find(x => x && x.url) || {}).url || '';
          }
          if (!picked) picked = item.urlDefault || item.urlPre || item.url || '';
          const u = normUrl(picked).replace(/^http:\/\//i, 'https://');
          if (!u || /avatar|sns-avatar|picasso-static|fe-platform|\/comment\//i.test(u)) continue;
          const k = u.split('!')[0].split('?')[0].split('/').slice(-2).join('/').toLowerCase();
          if (k && !seen.has(k)) {
            seen.add(k);
            imgUrls.push(u);
          }
        }
      }
      if (imgUrls.length > 0) {
        return { mediaUrl: '', imageUrls: imgUrls, title, socialMetrics: xhsMetrics };
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  function attachButtons() {
    if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return 0;
    ensureStyle();
    if (!syncOverlayVisibility()) return 0;
    const host = (window.location.hostname || '').toLowerCase();
    const vh = window.innerHeight || 900;
    const maxCardW = window.innerWidth * 0.68;
    const maxCardH = vh * 0.85;
    // Only scan cards near the active viewport so infinite-scroll feeds never hit a top-90 cap
    const nearViewport = (r) => r.bottom >= -450 && r.top <= vh + 900;

    const xhsSections = host.includes('xiaohongshu.com')
      ? Array.from(document.querySelectorAll('section.note-item')).filter(sec => {
          const r = sec.getBoundingClientRect();
          return nearViewport(r) && r.width >= 100 && r.height >= 100 && r.width <= maxCardW;
        })
      : [];

    const tkCards = host.includes('tiktok.com')
      ? Array.from(document.querySelectorAll('[data-e2e="explore-item"], [data-e2e="user-post-item"], [data-e2e="search_video-item"], [data-e2e="search_top-item"], [data-e2e="challenge-item"], [data-e2e="music-item"]')).filter(card => {
          const r = card.getBoundingClientRect();
          return nearViewport(r) && r.width >= 100 && r.height >= 100 && r.width <= maxCardW;
        })
      : [];

    const allVideos = Array.from(document.querySelectorAll('video')).filter(v => {
      const r = v.getBoundingClientRect();
      return nearViewport(r) && r.width >= 90 && r.height >= 90 && r.width <= maxCardW && r.height <= maxCardH;
    });
    const largeImgs = Array.from(document.querySelectorAll('img')).filter(img => {
      const r = img.getBoundingClientRect();
      return nearViewport(r) && r.width >= 100 && r.height >= 100 && r.width <= maxCardW && r.height <= maxCardH;
    });

    let count = 0;
    const boundKeys = new Set();

    for (const el of [...tkCards, ...xhsSections, ...allVideos, ...largeImgs]) {
      if (isAvatarElement(el, null)) continue;
      const cardHost = pickCardHost(el);
      if (!cardHost) continue;
      if (isAvatarElement(el, cardHost)) continue;
      const existingBar = cardHost.querySelector('.__scenegif_card_bar__, .__scenegif_card_push_btn__');
      if (existingBar) {
        count++;
        continue;
      }
      // Clear stale attribute if framework re-render removed our injected bar
      if (cardHost.getAttribute('data-scenegif-bound') === '1') {
        cardHost.removeAttribute('data-scenegif-bound');
      }
      if (isLiveCard(el, cardHost, null)) continue;
      const isVid = el.tagName === 'VIDEO';
      const directSrc = isVid ? (normUrl(el.currentSrc) || normUrl(el.src)) : '';
      const info = findPayloadUp(el, cardHost) || {};
      if (isLiveCard(el, cardHost, info)) continue;
      const finalId = info.awemeId || '';
      const preferInfoOrigin = info.mediaUrl && host.includes('xiaohongshu.com') && !/xhscdn\.com\/stream\//i.test(info.mediaUrl);
      const finalMedia = (preferInfoOrigin ? info.mediaUrl : '') || directSrc || info.mediaUrl || '';
      const anchorHref = info.anchorHref || '';
      if (!finalId && !finalMedia && !anchorHref) continue;

      const key = finalId || finalMedia || anchorHref;
      if (boundKeys.has(key)) continue;
      boundKeys.add(key);

      const pageUrl = (host.includes('douyin.com') && finalId)
        ? `https://www.douyin.com/video/${finalId}`
        : (anchorHref || (host.includes('tiktok.com') && finalId ? `https://www.tiktok.com/@_/video/${finalId}` : window.location.href));
      const titleEl = cardHost.querySelector('.title, a.title, [class*="title"], [data-e2e="explore-card-desc"], [data-e2e="search-card-desc"]');
      const rawImgAlt = (() => {
        const imgNode = (!isVid && el.tagName === 'IMG') ? el : cardHost.querySelector('img[alt]');
        const altStr = (imgNode && imgNode.alt) ? imgNode.alt.trim() : '';
        if (!altStr) return '';
        if (host.includes('tiktok.com')) {
          const mCn = altStr.match(/创作的\s*(.+)$/);
          if (mCn && mCn[1].trim()) return mCn[1].trim();
          const mEn = altStr.match(/created by .+? with .+?\s+(.+)$/i);
          if (mEn && mEn[1].trim()) return mEn[1].trim();
        }
        return altStr;
      })();
      const fallbackLabel = finalId
        ? (host.includes('tiktok.com') ? `TikTok_${finalId.slice(-6)}` : `抖音视频_${finalId.slice(-6)}`)
        : '网页视频';
      const title = cleanText(
        info.desc ||
        (titleEl && titleEl.innerText) ||
        rawImgAlt ||
        cardHost.innerText ||
        fallbackLabel
      );
      const buildFreshSocialMetrics = () => {
        const snifferMet = (typeof window.__SCENEGIF_LOOKUP_METRICS__ === 'function')
          ? (window.__SCENEGIF_LOOKUP_METRICS__(finalId) || window.__SCENEGIF_LOOKUP_METRICS__(pageUrl) || null)
          : null;
        const freshInfo = findPayloadUp(el, cardHost) || {};
        const freshDom = extractMetricsFromCardDom(cardHost, host);
        return mergeMetrics(
          mergeMetrics(snifferMet, mergeMetrics(freshInfo.socialMetrics || info.socialMetrics, freshDom)),
          { platform: detectPlatformFromHost(host), source_url: pageUrl }
        );
      };
      const payload = { awemeId: finalId, mediaUrl: finalMedia, pageUrl, title, socialMetrics: buildFreshSocialMetrics() };

      const cs = window.getComputedStyle(cardHost);
      if (cs.position === 'static') cardHost.style.position = 'relative';
      cardHost.setAttribute('data-scenegif-bound', '1');

      const bar = document.createElement('div');
      bar.className = '__scenegif_card_bar__';
      bar.addEventListener('mousedown', (ev) => ev.stopPropagation(), true);
      bar.addEventListener('pointerdown', (ev) => ev.stopPropagation(), true);

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = '__scenegif_card_push_btn__';
      btn.textContent = '⚡ 推送';
      btn.title = `一键推送到 SceneGIF 拆解：${title}`;
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        if (btn.disabled) return;
        btn.disabled = true;
        btn.textContent = '⏳ 推送中...';
        const reqId = 'sg_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6);
        const onReply = (msgEv) => {
          if (msgEv.source !== window || !msgEv.data || msgEv.data.type !== 'SCENEGIF_CARD_PUSH_RES' || msgEv.data.reqId !== reqId) return;
          window.removeEventListener('message', onReply);
          const res = msgEv.data.result;
          if (res && res.ok) {
            btn.textContent = '✓ 已推送';
            btn.classList.add('is-sent');
          } else {
            btn.textContent = '× 失败';
            btn.classList.add('is-err');
            btn.disabled = false;
            setTimeout(() => {
              btn.textContent = '⚡ 推送';
              btn.classList.remove('is-err');
            }, 2200);
          }
        };
        const sendPayload = { ...payload, socialMetrics: buildFreshSocialMetrics() };
        window.addEventListener('message', onReply);
        window.postMessage({ type: 'SCENEGIF_CARD_PUSH_REQ', reqId, payload: sendPayload }, '*');
      }, true);

      const dlBtn = document.createElement('button');
      dlBtn.type = 'button';
      dlBtn.className = '__scenegif_card_dl_btn__';
      dlBtn.textContent = '⬇';
      dlBtn.title = `仅下载无水印原片/原图到本地：${title}`;
      dlBtn.addEventListener('click', async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        if (dlBtn.disabled) return;
        dlBtn.disabled = true;
        dlBtn.textContent = '⏳';

        const sendPayload = { ...payload, socialMetrics: buildFreshSocialMetrics() };
        if (host.includes('xiaohongshu.com') && sendPayload.pageUrl) {
          const resolved = await fetchXhsNoteInTab(sendPayload.pageUrl);
          if (resolved) {
            if (resolved.imageUrls && resolved.imageUrls.length > 0) {
              sendPayload.imageUrls = resolved.imageUrls;
              sendPayload.mediaUrl = '';
            } else if (resolved.mediaUrl) {
              sendPayload.mediaUrl = resolved.mediaUrl;
            }
            if (resolved.title) sendPayload.title = resolved.title;
            if (resolved.socialMetrics) {
              sendPayload.socialMetrics = mergeMetrics(resolved.socialMetrics, sendPayload.socialMetrics);
            }
          }
        }

        const reqId = 'sgdl_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6);
        const onReply = (msgEv) => {
          if (msgEv.source !== window || !msgEv.data || msgEv.data.type !== 'SCENEGIF_CARD_DOWNLOAD_RES' || msgEv.data.reqId !== reqId) return;
          window.removeEventListener('message', onReply);
          const res = msgEv.data.result;
          if (res && res.ok) {
            dlBtn.textContent = '✓';
            dlBtn.classList.add('is-sent');
          } else {
            dlBtn.textContent = '×';
            dlBtn.classList.add('is-err');
            dlBtn.disabled = false;
            setTimeout(() => {
              dlBtn.textContent = '⬇';
              dlBtn.classList.remove('is-err');
            }, 2200);
          }
        };
        window.addEventListener('message', onReply);
        window.postMessage({ type: 'SCENEGIF_CARD_DOWNLOAD_REQ', reqId, payload: sendPayload }, '*');
      }, true);

      bar.appendChild(btn);
      bar.appendChild(dlBtn);
      cardHost.appendChild(bar);
      count++;
    }
    return count;
  }

  function installRouteWatchers() {
    if (window.__SCENEGIF_ROUTE_WATCHED__) return;
    window.__SCENEGIF_ROUTE_WATCHED__ = true;
    let lastHref = window.location.href;
    let scrollTimer = null;
    const onRouteChange = () => {
      if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return;
      if (isDetailOrModalView()) {
        document.documentElement.classList.add(HIDE_CLS);
        clearOverlayButtons();
      } else {
        document.documentElement.classList.remove(HIDE_CLS);
        setTimeout(attachButtons, 320);
        setTimeout(attachButtons, 1100);
      }
    };
    const origPush = history.pushState;
    const origReplace = history.replaceState;
    if (typeof origPush === 'function') {
      history.pushState = function (...args) {
        const ret = origPush.apply(this, args);
        onRouteChange();
        return ret;
      };
    }
    if (typeof origReplace === 'function') {
      history.replaceState = function (...args) {
        const ret = origReplace.apply(this, args);
        onRouteChange();
        return ret;
      };
    }
    window.addEventListener('popstate', onRouteChange);
    window.addEventListener('hashchange', onRouteChange);
    // Capture-phase scroll listener catches inner overflow-y scroll containers (Douyin/XHS/TikTok feeds)
    const onAnyScroll = () => {
      if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return;
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(attachButtons, 180);
    };
    window.addEventListener('scroll', onAnyScroll, { passive: true });
    document.addEventListener('scroll', onAnyScroll, { passive: true, capture: true });

    let tickCount = 0;
    setInterval(() => {
      if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return;
      tickCount++;
      if (window.location.href !== lastHref) {
        lastHref = window.location.href;
        onRouteChange();
      } else if (isDetailOrModalView()) {
        if (document.querySelector('.__scenegif_card_push_btn__') || !document.documentElement.classList.contains(HIDE_CLS)) {
          document.documentElement.classList.add(HIDE_CLS);
          clearOverlayButtons();
        }
      } else if (document.documentElement.classList.contains(HIDE_CLS)) {
        document.documentElement.classList.remove(HIDE_CLS);
        attachButtons();
      } else if (tickCount % 3 === 0) {
        // Periodic ~1.35s viewport sweep guarantees buttons attach after lazy image load / virtual scroll
        attachButtons();
      }
    }, 450);
  }

  function setOverlayEnabled(enable) {
    if (!enable) {
      window.__SCENEGIF_OVERLAY_ACTIVE__ = false;
      document.documentElement.classList.remove(HIDE_CLS);
      if (window.__SCENEGIF_CARD_OBSERVER__) {
        try { window.__SCENEGIF_CARD_OBSERVER__.disconnect(); } catch (_) {}
        window.__SCENEGIF_CARD_OBSERVER__ = null;
      }
      clearOverlayButtons();
      return 0;
    }

    window.__SCENEGIF_OVERLAY_ACTIVE__ = true;
    installRouteWatchers();
    const count = attachButtons();
    setTimeout(attachButtons, 750);
    setTimeout(attachButtons, 1800);
    if (!window.__SCENEGIF_CARD_OBSERVER__ && document.body) {
      let debounce = null;
      const obs = new MutationObserver(() => {
        if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return;
        if (isDetailOrModalView()) {
          document.documentElement.classList.add(HIDE_CLS);
          if (document.querySelector('.__scenegif_card_push_btn__')) clearOverlayButtons();
          return;
        }
        clearTimeout(debounce);
        debounce = setTimeout(attachButtons, 420);
      });
      obs.observe(document.body, { childList: true, subtree: true });
      window.__SCENEGIF_CARD_OBSERVER__ = obs;
    }
    return count;
  }

  window.__SCENEGIF_SET_OVERLAY_FN__ = setOverlayEnabled;

  window.addEventListener('message', (event) => {
    if (event.source !== window || !event.data || event.data.type !== 'SCENEGIF_SET_OVERLAY') return;
    setOverlayEnabled(Boolean(event.data.enable));
  });

  // Notify isolated bridge immediately so no startup race can miss initial enable state
  window.postMessage({ type: 'SCENEGIF_OVERLAY_READY' }, '*');
})();
