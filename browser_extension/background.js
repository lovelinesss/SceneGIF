// SceneGIF Browser Extension Service Worker v1.0.4 (Chrome & Edge Manifest V3)

const CANDIDATE_PORTS = [8000, 8001, 8002, 8003, 8004, 8005, 8006, 8007, 8008, 8009, 8010];
let cachedBaseUrl = null;

async function fetchWithTimeout(url, options = {}, timeoutMs = 900) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function _probeSceneGifPort(base, timeoutMs = 550) {
  try {
    const r = await fetchWithTimeout(`${base}/api/extension/ping`, {}, timeoutMs);
    if (!r.ok) return null;
    const d = await r.json();
    if (!d || !d.ok) return null;
    return {
      base,
      uiActive: Boolean(d.ui_active),
      heartbeatTs: Number(d.ui_heartbeat_ts || 0),
      startedAt: Number(d.started_at || 0),
    };
  } catch (_) {
    return null;
  }
}

async function findSceneGifBaseUrl() {
  // Fast path: reuse cached instance only if its visible UI is still actively heartbeating
  if (cachedBaseUrl) {
    const cached = await _probeSceneGifPort(cachedBaseUrl, 600);
    if (cached && cached.uiActive) {
      return cached.base;
    }
    cachedBaseUrl = null;
  }

  // Probe all candidate ports in parallel and prefer the live visible SceneGIF window
  // (avoids routing pushes to a stale/headless zombie process left on port 8000 on Windows)
  const results = await Promise.all(
    CANDIDATE_PORTS.map(port => _probeSceneGifPort(`http://127.0.0.1:${port}`, 600))
  );
  const alive = results.filter(Boolean);
  if (alive.length === 0) return null;

  alive.sort((a, b) => {
    if (a.uiActive !== b.uiActive) return a.uiActive ? -1 : 1;
    if (b.heartbeatTs !== a.heartbeatTs) return b.heartbeatTs - a.heartbeatTs;
    return b.startedAt - a.startedAt;
  });
  cachedBaseUrl = alive[0].base;
  return cachedBaseUrl;
}

async function getAutoProcessSetting() {
  try {
    const data = await chrome.storage.local.get({ autoProcess: true });
    return Boolean(data.autoProcess);
  } catch (_) {
    return true;
  }
}

// =====================================================================
// 1. MAIN-world Bottom-Up Scanner (Starts from every visible <img> / <video>,
//    walks UP React fiber.return / Vue / <a> — immune to obfuscated classes & huge DOMs!)
// =====================================================================
function _domScanPageInMainWorld() {
  const isHttpUrl = (u) => typeof u === 'string' && /^https?:\/\//i.test(u.trim());
  const normUrl = (u) => {
    if (typeof u !== 'string') return '';
    const s = u.trim();
    if (s.startsWith('//')) return 'https:' + s;
    return /^https?:\/\//i.test(s) ? s : '';
  };
  const isLikelyVideoUrl = (u) => {
    const s = normUrl(u);
    if (!s || s.startsWith('blob:')) return false;
    if (/\.(png|jpe?g|webp|gif|svg|css|js|ico|woff2?|json|flv|m3u8)(\?|$)/i.test(s)) return false;
    if (/pull-flv|pull-hls|pull-cmaf|\/webcast\/|live\.douyin\.com|live\.bilibili\.com|tiktok\.com\/@[^/]+\/live|tiktok\.com\/live/i.test(s)) return false;
    return (
      /\.(mp4|mov|m4v|webm)(\?|$)/i.test(s) ||
      /douyinvod\.com|douyinstatic\.com|bytevcloud|snssdk\.com|xhscdn\.com|tiktokcdn\.com|tiktokv\.com|bilivideo|akamaized|tos-cn-ve|video_id=|mime_type=video/i.test(s)
    );
  };
  const cleanText = (s, maxLen = 54) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, maxLen);

  function isCircularNode(node) {
    if (!node || node.nodeType !== 1) return false;
    try {
      const r = node.getBoundingClientRect();
      if (r.width < 24 || r.height < 24) return false;
      const ratio = r.width / r.height;
      if (ratio < 0.78 || ratio > 1.28) return false;
      const br = (window.getComputedStyle(node).borderRadius || '').trim();
      if (!br || br === '0px') return false;
      const t = br.split(/[\s/]+/)[0];
      if (t.endsWith('%')) return parseFloat(t) >= 40;
      if (t.endsWith('px')) return parseFloat(t) >= Math.min(r.width, r.height) * 0.42;
    } catch (_) {}
    return false;
  }

  function isAvatarNode(el, cardBox) {
    if (!el || el.nodeType !== 1) return false;
    if (el.tagName === 'IMG') {
      const src = el.currentSrc || el.src || '';
      if (/aweme-avatar|tos-cn-avt|tos-[a-z0-9]+-avt|sns-avatar|\/avatar\/|avatar_thumb|avatar_larger|avatar_medium|user-avatar|headimg|hdslb\.com\/bfs\/face\//i.test(src)) return true;
      if (/头像/.test(el.alt || '')) return true;
      if (isCircularNode(el) || isCircularNode(el.parentElement)) return true;
    }
    if (cardBox && isCircularNode(cardBox)) return true;
    const avatarSel = '[class*="avatar" i], [data-e2e*="avatar" i], [data-e2e="user-info"], [data-e2e="user-detail"], [class*="user-info" i], [class*="userInfo" i], [class*="profile-header" i], [class*="user-head" i], [class*="author-info" i]';
    let cur = el;
    for (let i = 0; cur && i < 5; i++, cur = cur.parentElement) {
      if (cur.matches && cur.matches(avatarSel)) return true;
    }
    if (cardBox && cardBox.matches && cardBox.matches(avatarSel)) return true;
    return false;
  }

  function isLiveCardNode(el, cardBox, info) {
    if (info && info.isLive) return true;
    const liveRe = /\.flv(\?|$)|\.m3u8(\?|$)|pull-flv|pull-hls|pull-cmaf|live\.douyin\.com|live\.bilibili\.com|\/webcast\/|webcast_room|room_id=|xiaohongshu\.com\/live|tiktok\.com\/@[^/]+\/live|tiktok\.com\/live/i;
    if (info && (liveRe.test(info.mediaUrl || '') || liveRe.test(info.anchorHref || ''))) return true;
    if (el && el.tagName === 'VIDEO' && liveRe.test(el.currentSrc || el.src || '')) return true;
    if (cardBox && typeof cardBox.querySelectorAll === 'function') {
      for (const a of cardBox.querySelectorAll('a[href]')) {
        if (liveRe.test(a.getAttribute('href') || a.href || '')) return true;
      }
      if (cardBox.querySelector('[class*="live-tag" i], [class*="liveTag" i], [class*="live-badge" i], [class*="liveBadge" i], [class*="live-status" i], [class*="liveStatus" i], [class*="living-tag" i], [class*="webcast" i], [data-e2e*="live" i]')) {
        return true;
      }
      const badgeRe = /^(?:直播中|正在直播|直播|LIVE|开播中|连麦中|语音直播|电台直播|看直播|进入直播间)$/i;
      const viewersRe = /^\d+(?:\.\d+)?[万w]?人在看$/i;
      for (const n of cardBox.querySelectorAll('span, div, p, i, em, b, a')) {
        if (n.children && n.children.length > 1) continue;
        const txt = (n.textContent || '').replace(/\s+/g, '').trim();
        if (txt && txt.length <= 12 && (badgeRe.test(txt) || viewersRe.test(txt))) return true;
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
    const playCands = [
      vObj.playAddr,
      vObj.play_addr,
      vObj.bitRateList && vObj.bitRateList[0] && (vObj.bitRateList[0].playAddr || vObj.bitRateList[0].play_addr),
      vObj.bit_rate && vObj.bit_rate[0] && (vObj.bit_rate[0].play_addr || vObj.bit_rate[0].playAddr),
      obj.playAddr,
      obj.play_addr,
    ];
    for (const pa of playCands) {
      if (!pa) continue;
      if (typeof pa === 'string' && normUrl(pa)) return normUrl(pa);
      if (Array.isArray(pa)) {
        for (const item of pa) {
          const u = typeof item === 'string' ? item : (item && (item.src || item.url));
          if (normUrl(u)) return normUrl(u);
        }
      } else if (typeof pa === 'object') {
        const list = pa.urlList || pa.url_list;
        if (Array.isArray(list) && list.length > 0) {
          const valid = list.map(normUrl).filter(Boolean);
          const preferred = valid.find(u => /douyinvod\.com/i.test(u) && !/-ov\./i.test(u))
            || valid.find(u => !/-ov\.zjcdn\.com/i.test(u))
            || valid[0];
          if (preferred) return preferred;
        }
        if (pa.src && normUrl(pa.src)) return normUrl(pa.src);
      }
    }
    for (const k of ['masterUrl', 'videoUrl', 'video_url', 'playUrl', 'play_url', 'materialUrl', 'material_url', 'src']) {
      if (typeof obj[k] === 'string' && isLikelyVideoUrl(obj[k])) return normUrl(obj[k]);
    }
    return '';
  }

  function pickCover(obj) {
    if (!obj || typeof obj !== 'object') return '';
    const vObj = obj.video || obj;
    for (const c of [vObj.cover, vObj.originCover, vObj.origin_cover, obj.cover, obj.poster]) {
      if (!c) continue;
      if (typeof c === 'string' && normUrl(c)) return normUrl(c);
      if (Array.isArray(c) && c[0]) {
        const u = typeof c[0] === 'string' ? c[0] : (c[0].src || c[0].url);
        if (normUrl(u)) return normUrl(u);
      }
      if (typeof c === 'object') {
        const list = c.urlList || c.url_list;
        if (Array.isArray(list) && list[0] && normUrl(list[0])) return normUrl(list[0]);
      }
    }
    return '';
  }

  function deepFindVideoData(rootObj, maxDepth = 4) {
    if (!rootObj || typeof rootObj !== 'object') return null;
    const seen = new Set();
    let best = null;

    function _cleanBgMetricVal(v) {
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
    function _mergeBgMetrics(a, b) {
      const out = { ...(a || {}) };
      if (b && typeof b === 'object') {
        for (const k of ['likes', 'comments', 'collects', 'shares', 'author', 'platform', 'source_url']) {
          if (!out[k] && b[k]) out[k] = b[k];
        }
      }
      return out;
    }
    function _extractBgMetricsFromObj(o) {
      if (!o || typeof o !== 'object') return null;
      const out = {};
      const st = o.stats || o.statistics || o.statsV2 || o.interactInfo || o.interact_info || o.stat
        || (o.noteCard && (o.noteCard.interactInfo || o.noteCard.interact_info))
        || (o.awemeInfo && (o.awemeInfo.stats || o.awemeInfo.statistics))
        || null;
      if (st && typeof st === 'object') {
        const l = _cleanBgMetricVal(st.diggCount ?? st.digg_count ?? st.likedCount ?? st.liked_count ?? st.like ?? st.likeCount ?? st.like_cnt);
        const c = _cleanBgMetricVal(st.commentCount ?? st.comment_count ?? st.reply ?? st.comment_cnt);
        const col = _cleanBgMetricVal(st.collectCount ?? st.collect_count ?? st.collectedCount ?? st.collected_count ?? st.favorite ?? st.collect_cnt);
        const sh = _cleanBgMetricVal(st.shareCount ?? st.share_count ?? st.share ?? st.share_cnt ?? st.forwardCount);
        if (l) out.likes = l;
        if (c) out.comments = c;
        if (col) out.collects = col;
        if (sh) out.shares = sh;
      }
      if (!out.likes) { const l = _cleanBgMetricVal(o.diggCount ?? o.digg_count ?? o.likedCount ?? o.likeCount ?? o.like_cnt); if (l) out.likes = l; }
      if (!out.comments) { const c = _cleanBgMetricVal(o.commentCount ?? o.comment_count ?? o.comment_cnt); if (c) out.comments = c; }
      if (!out.collects) { const col = _cleanBgMetricVal(o.collectCount ?? o.collect_count ?? o.collectedCount ?? o.collect_cnt); if (col) out.collects = col; }
      if (!out.shares) { const sh = _cleanBgMetricVal(o.shareCount ?? o.share_count ?? o.share_cnt); if (sh) out.shares = sh; }
      const au = o.authorInfo || o.author || o.user || o.owner || (o.noteCard && o.noteCard.user) || null;
      if (au && typeof au === 'object') {
        const nick = String(au.nickname || au.nickName || au.name || au.uniqueId || '').replace(/\s+/g, ' ').trim().slice(0, 48);
        if (nick) out.author = nick;
      }
      return Object.keys(out).length ? out : null;
    }

    function walk(obj, depth) {
      if (!obj || typeof obj !== 'object' || depth > maxDepth || seen.has(obj)) return;
      if (obj instanceof Node || obj === window || obj === document) return;
      seen.add(obj);

      if (
        obj.awemeType === 101 ||
        obj.aweme_type === 101 ||
        obj.isLive === true ||
        obj.is_live === true ||
        obj.type === 'live' ||
        obj.noteType === 'live' ||
        (obj.cellRoom && typeof obj.cellRoom === 'object') ||
        (obj.cell_room && typeof obj.cell_room === 'object') ||
        (obj.liveRoom && typeof obj.liveRoom === 'object') ||
        (obj.roomId && /^\d{10,}$/.test(String(obj.roomId))) ||
        (obj.room_id && /^\d{10,}$/.test(String(obj.room_id)))
      ) {
        best = { isLive: true, awemeId: '', mediaUrl: '', coverUrl: '', desc: '', score: 9999 };
        return;
      }

      const idRaw = String(obj.awemeId || obj.aweme_id || obj.itemId || obj.item_id || '');
      const validId = /^\d{15,22}$/.test(idRaw) ? idRaw : '';
      const mediaUrl = pickMedia(obj);
      const desc = cleanText(
        (typeof obj.desc === 'string' && obj.desc) ||
        (typeof obj.title === 'string' && obj.title) ||
        (typeof obj.itemTitle === 'string' && obj.itemTitle) ||
        (typeof obj.materialTitle === 'string' && obj.materialTitle) ||
        (typeof obj.displayTitle === 'string' && obj.displayTitle) ||
        ''
      );
      const objMet = _extractBgMetricsFromObj(obj);

      if (validId || mediaUrl) {
        const hasM = Boolean(objMet && (objMet.likes || objMet.comments || objMet.collects || objMet.shares));
        const score = (mediaUrl ? 300 : 0) + (validId ? 150 : 0) + (desc ? 40 : 0) + (hasM ? 25 : 0);
        if (!best || score > best.score) {
          best = {
            awemeId: validId || (best && best.awemeId) || '',
            mediaUrl: mediaUrl || (best && best.mediaUrl) || '',
            coverUrl: pickCover(obj) || (best && best.coverUrl) || '',
            desc: desc || (best && best.desc) || '',
            socialMetrics: _mergeBgMetrics(best && best.socialMetrics, objMet),
            score,
          };
          if (validId && mediaUrl && desc && hasM) return;
        } else if (hasM || (objMet && objMet.author)) {
          best.socialMetrics = _mergeBgMetrics(best.socialMetrics, objMet);
        }
      }

      if (Array.isArray(obj)) {
        const lim = Math.min(obj.length, 6);
        for (let i = 0; i < lim; i++) walk(obj[i], depth + 1);
        return;
      }

      const keys = Object.keys(obj);
      const lim = Math.min(keys.length, 80);
      for (let i = 0; i < lim; i++) {
        const k = keys[i];
        if (k.startsWith('_') || k === 'children' || k === 'return' || k === 'stateNode' || k === 'ownerDocument' || k === 'style') continue;
        try {
          walk(obj[k], depth + 1);
          if (best && best.awemeId && best.mediaUrl && best.desc && best.socialMetrics && best.socialMetrics.likes) return;
        } catch (_) {}
      }
    }

    walk(rootObj, 0);
    return best;
  }

  function normalizeXhsHref(rawHref) {
    if (!rawHref || typeof rawHref !== 'string') return '';
    try {
      const u = new URL(rawHref, window.location.origin);
      if (!u.hostname.toLowerCase().includes('xiaohongshu.com')) return '';
      const p = u.pathname || '';
      const m =
        p.match(/\/explore\/([0-9a-f]{16,})/i) ||
        p.match(/\/discovery\/item\/([0-9a-f]{16,})/i) ||
        p.match(/\/user\/profile\/[^/]+\/([0-9a-f]{16,})/i) ||
        p.match(/\/search_result\/([0-9a-f]{16,})/i);
      if (!m) return '';
      return `https://www.xiaohongshu.com/explore/${m[1]}${u.search || ''}`;
    } catch (_) {
      return '';
    }
  }

  function extractInfoUpFromElement(el) {
    let best = null;
    let cur = el;
    for (let up = 0; cur && up < 10; up++, cur = cur.parentElement) {
      // Check DOM id / data attributes (e.g. waterfall_item_7650811530209231059)
      if (cur.id) {
        const idM = cur.id.match(/(\d{15,22})/);
        if (idM && (!best || !best.awemeId)) {
          best = best || { awemeId: idM[1], mediaUrl: '', coverUrl: '', desc: '', score: 120 };
          best.awemeId = idM[1];
        }
      }
      // Check anchor href
      if (cur.tagName === 'A' && (cur.getAttribute('href') || cur.href)) {
        const rawHref = cur.getAttribute('href') || cur.href;
        const absHref = cur.href || rawHref;
        const m = absHref.match(/\/(?:video|note|photo)\/(\d{15,22})/) || absHref.match(/modal_id=(\d{15,22})/);
        const xhsNorm = normalizeXhsHref(rawHref);
        if (m) {
          best = best || { awemeId: m[1], mediaUrl: '', coverUrl: '', desc: '', score: 130 };
          if (!best.awemeId) best.awemeId = m[1];
          best.anchorHref = absHref;
        } else if (xhsNorm) {
          best = best || { awemeId: '', mediaUrl: '', coverUrl: '', desc: '', score: 130 };
          if (!best.anchorHref || xhsNorm.includes('xsec_token=')) best.anchorHref = xhsNorm;
        } else if (/bilibili\.com\/video\/(?:BV[\w]+|av\d+)/i.test(absHref)) {
          best = best || { awemeId: '', mediaUrl: '', coverUrl: '', desc: '', score: 130 };
          best.anchorHref = absHref;
        }
      }
      // React Fiber walk UP from this exact DOM element
      try {
        const fk = Object.keys(cur).find(k => k.startsWith('__reactFiber$') || k.startsWith('__reactProps$') || k.startsWith('__reactInternalInstance$'));
        if (fk && cur[fk]) {
          let fiber = cur[fk];
          // If it's __reactProps$, inspect directly first
          if (fk.startsWith('__reactProps$')) {
            const found = deepFindVideoData(fiber, 4);
            if (found && (!best || found.score > best.score)) {
              best = { ...(best || {}), ...found, socialMetrics: _mergeBgMetrics(best && best.socialMetrics, found.socialMetrics) };
            } else if (found && found.socialMetrics && best) {
              best.socialMetrics = _mergeBgMetrics(best.socialMetrics, found.socialMetrics);
            }
          } else {
            for (let fUp = 0; fiber && fUp < 28; fUp++, fiber = fiber.return) {
              for (const bag of [fiber.memoizedProps, fiber.memoizedState]) {
                const found = deepFindVideoData(bag, 4);
                if (found && (!best || found.score > best.score)) {
                  best = { ...(best || {}), ...found, socialMetrics: _mergeBgMetrics(best && best.socialMetrics, found.socialMetrics) };
                  if (best.awemeId && best.mediaUrl && best.desc && best.socialMetrics && best.socialMetrics.likes) return best;
                } else if (found && found.socialMetrics && best) {
                  best.socialMetrics = _mergeBgMetrics(best.socialMetrics, found.socialMetrics);
                }
              }
            }
          }
        }
      } catch (_) {}

      // Vue 2 / Vue 3 walk UP
      try {
        const vue = cur.__vueParentComponent || cur.__vue__;
        if (vue) {
          for (const bag of [vue.props, vue.setupState, vue.data, vue.$props, vue.$data]) {
            const found = deepFindVideoData(bag, 4);
            if (found && (!best || found.score > best.score)) {
              best = { ...(best || {}), ...found, socialMetrics: _mergeBgMetrics(best && best.socialMetrics, found.socialMetrics) };
              if (best.mediaUrl && best.socialMetrics && best.socialMetrics.likes) return best;
            } else if (found && found.socialMetrics && best) {
              best.socialMetrics = _mergeBgMetrics(best.socialMetrics, found.socialMetrics);
            }
          }
        }
      } catch (_) {}
    }
    return best;
  }

  const locHref = window.location.href || '';
  const host = (window.location.hostname || '').toLowerCase();
  const urlObj = (() => { try { return new URL(locHref); } catch (_) { return null; } })();
  const modalId = urlObj ? (urlObj.searchParams.get('modal_id') || '') : '';
  const pathVideoMatch = locHref.match(/\/(?:video|note|photo)\/(\d{15,22})/);
  const urlAwemeId = (/^\d{15,22}$/.test(modalId) ? modalId : '') || (pathVideoMatch ? pathVideoMatch[1] : '');

  const waterfallItems = [];
  const seenKeys = new Set();

  function addWaterfallItem(item) {
    const key = item.awemeId || item.mediaUrl || item.pageUrl;
    if (!key || seenKeys.has(key)) return;
    seenKeys.add(key);
    waterfallItems.push(item);
  }

  // Bottom-up scan: every visible <video> and large card <img>
  const allVideos = Array.from(document.querySelectorAll('video'));
  const largeImgs = Array.from(document.querySelectorAll('img')).filter(img => {
    const r = img.getBoundingClientRect();
    return r.width >= 100 && r.height >= 100 && r.width <= window.innerWidth * 0.85;
  });

  const scanTargets = [...allVideos, ...largeImgs.slice(0, 80)];
  for (const el of scanTargets) {
    if (waterfallItems.length >= 40) break;
    const cardBox = el.closest('[data-e2e="explore-item"], [data-e2e="user-post-item"], [data-e2e="search_video-item"], [data-e2e="search_top-item"], section.note-item, li, section, article, [id^="waterfall"]') || el.parentElement;
    if (isAvatarNode(el, cardBox) || isLiveCardNode(el, cardBox, null)) continue;
    const isVid = el.tagName === 'VIDEO';
    let directSrc = '';
    if (isVid) {
      if (isHttpUrl(el.currentSrc)) directSrc = el.currentSrc.trim();
      else if (isHttpUrl(el.src)) directSrc = el.src.trim();
      else {
        const s = Array.from(el.querySelectorAll('source')).find(x => isHttpUrl(x.src));
        if (s) directSrc = s.src.trim();
      }
    }

    const info = extractInfoUpFromElement(el) || {};
    if (isLiveCardNode(el, cardBox, info)) continue;
    let anchorHref = info.anchorHref || '';
    if ((!anchorHref || !anchorHref.includes('xsec_token=')) && cardBox) {
      for (const a of cardBox.querySelectorAll('a[href]')) {
        const rawH = a.getAttribute('href') || a.href;
        const absH = a.href || rawH;
        const xh = normalizeXhsHref(rawH);
        if (xh) {
          anchorHref = xh;
          if (xh.includes('xsec_token=')) break;
        } else if (!anchorHref && /tiktok\.com\/@[^/]+\/(?:video|photo)\/\d{15,22}/i.test(absH)) {
          anchorHref = absH;
        }
      }
    }
    const tkAnchorMatch = anchorHref.match(/\/(?:video|photo)\/(\d{15,22})/);
    const finalId = info.awemeId || (tkAnchorMatch ? tkAnchorMatch[1] : '');
    const finalMedia = directSrc || info.mediaUrl || '';

    if (!finalId && !finalMedia && !anchorHref) continue;

    let pageUrl = locHref;
    if (host.includes('douyin.com') && finalId) {
      pageUrl = `https://www.douyin.com/video/${finalId}`;
    } else if (anchorHref) {
      pageUrl = anchorHref;
    } else if (host.includes('tiktok.com') && finalId) {
      pageUrl = `https://www.tiktok.com/@_/video/${finalId}`;
    }

    const cover = info.coverUrl || (isVid ? normUrl(el.poster) : normUrl(el.currentSrc || el.src)) || '';
    const cleanedAlt = (!isVid && el.alt && el.alt.trim())
      ? (host.includes('tiktok.com') ? (el.alt.trim().match(/创作的\s*(.+)$/)?.[1] || el.alt.trim()) : el.alt.trim())
      : '';
    const fallbackName = finalId ? (host.includes('tiktok.com') ? `TikTok_${finalId.slice(-6)}` : `抖音视频_${finalId.slice(-6)}`) : '网页视频';
    const rawTitle = info.desc || cleanedAlt || (cardBox && cleanText(cardBox.innerText, 48)) || fallbackName;

    const sniffWf = (typeof window.__SCENEGIF_LOOKUP_METRICS__ === 'function')
      ? (window.__SCENEGIF_LOOKUP_METRICS__(finalId) || window.__SCENEGIF_LOOKUP_METRICS__(pageUrl) || null)
      : null;
    const wfMetrics = {
      ...(info.socialMetrics || {}),
      ...(sniffWf || {}),
      source_url: pageUrl,
    };

    addWaterfallItem({
      id: finalId || finalMedia || pageUrl,
      awemeId: finalId,
      pageUrl,
      mediaUrl: finalMedia,
      cover,
      title: cleanText(rawTitle, 48),
      socialMetrics: wfMetrics,
      sourceTag: finalMedia ? '直连流' : (host.includes('tiktok.com') ? 'TikTok' : (finalId ? '抖音视频' : (host.includes('xiaohongshu') ? '小红书' : '视频'))),
    });
  }

  // Active single video detection (detail / modal / Alt+S)
  let bestVideoEl = null;
  let bestVideoScore = -1;
  let bestDirectSrc = '';
  for (const v of allVideos) {
    const rect = v.getBoundingClientRect();
    const area = Math.max(0, rect.width) * Math.max(0, rect.height);
    const inViewport = rect.width > 60 && rect.height > 60 && rect.bottom > 0 && rect.top < window.innerHeight;
    let src = '';
    if (isHttpUrl(v.currentSrc)) src = v.currentSrc.trim();
    else if (isHttpUrl(v.src)) src = v.src.trim();
    else {
      const s = Array.from(v.querySelectorAll('source')).find(x => isHttpUrl(x.src));
      if (s) src = s.src.trim();
    }
    const score =
      ((!v.paused && !v.ended && v.readyState >= 2) ? 2000000 : 0) +
      (inViewport ? 400000 : 0) +
      (src ? 200000 : 0) +
      Math.min(area, 150000);
    if (score > bestVideoScore) {
      bestVideoScore = score;
      bestVideoEl = v;
      bestDirectSrc = src;
    }
  }

  const activeInfo = bestVideoEl ? (extractInfoUpFromElement(bestVideoEl) || {}) : {};
  const modalMatch = urlAwemeId ? waterfallItems.find(it => it.awemeId === urlAwemeId) : null;

  // On Xiaohongshu detail pages AND SPA modals, extract active note via:
  // 1) Live Vue 3 component/Pinia store on #noteContainer (works inside SPA modals!)
  // 2) window.__INITIAL_STATE__.note.noteDetailMap[targetNoteId] (direct SSR loads)
  // 3) Full DOM carousel inside #noteContainer (including off-screen swiper slides & background-image)
  // Strictly checks note.type === 'normal' so 1-second Live Photo <video> tags NEVER hijack photo posts!
  let xhsOriginUrl = '';
  let xhsNoteType = '';
  const xhsImageUrls = [];
  const xhsSeenImgKeys = new Set();
  const pushXhsImg = (rawU) => {
    const u = normUrl(rawU);
    if (!u || /avatar|sns-avatar|picasso-static|fe-platform|fe-video-qc|\/comment\//i.test(u)) return;
    const httpsU = u.replace(/^http:\/\//i, 'https://').replace(/!nd_prv_/g, '!nd_dft_');
    const pathNoStyle = httpsU.split('!')[0].split('?')[0];
    const segs = pathNoStyle.split('/').filter(Boolean);
    const key = (segs.length >= 3 && /^\d{10,14}$/.test(segs[0]) && /^[0-9a-f]{24,40}$/i.test(segs[1]))
      ? segs.slice(2).join('/').toLowerCase()
      : (segs[segs.length - 1] || '').toLowerCase();
    if (!key || xhsSeenImgKeys.has(key)) return;
    xhsSeenImgKeys.add(key);
    xhsImageUrls.push(httpsU);
  };

  const absorbXhsNoteObj = (noteObj) => {
    if (!noteObj || typeof noteObj !== 'object') return false;
    const nType = String(noteObj.type || '').toLowerCase();
    if (nType && !xhsNoteType) xhsNoteType = nType;
    let foundAny = false;
    if (nType !== 'normal' && noteObj.video && typeof noteObj.video === 'object') {
      const ok = (noteObj.video.consumer && noteObj.video.consumer.originVideoKey) || noteObj.video.originVideoKey;
      if (typeof ok === 'string' && ok.trim() && !xhsOriginUrl) {
        xhsOriginUrl = `https://sns-video-bd.xhscdn.com/${ok.trim().replace(/^\/+/, '')}`;
        foundAny = true;
      }
    }
    if (Array.isArray(noteObj.imageList) && noteObj.imageList.length > 0 && xhsImageUrls.length === 0) {
      for (const item of noteObj.imageList) {
        if (!item || typeof item !== 'object') continue;
        let picked = '';
        if (Array.isArray(item.infoList)) {
          const dft = item.infoList.find(x => x && x.imageScene === 'WB_DFT' && x.url);
          picked = (dft && dft.url) || (item.infoList.find(x => x && x.url) || {}).url || '';
        }
        if (!picked) picked = item.urlDefault || item.urlPre || item.url || '';
        if (picked) {
          pushXhsImg(picked);
          foundAny = true;
        }
      }
    }
    return foundAny;
  };

  if (host.includes('xiaohongshu.com')) {
    try {
      const pathMatch =
        (window.location.pathname || '').match(/\/(?:explore|item)\/([0-9a-f]{16,})/i) ||
        (window.location.pathname || '').match(/\/user\/profile\/[^/]+\/([0-9a-f]{16,})/i) ||
        (window.location.pathname || '').match(/\/search_result\/([0-9a-f]{16,})/i);
      const targetNoteId = pathMatch ? pathMatch[1] : '';

      // Source 1: Live Pinia 'note' store on #app (always up-to-date in SPA modals!)
      if (targetNoteId) {
        try {
          const appEl = document.querySelector('#app');
          const provides = appEl && appEl.__vue_app__ && appEl.__vue_app__._context && appEl.__vue_app__._context.provides;
          if (provides) {
            for (const sym of Object.getOwnPropertySymbols(provides)) {
              const p = provides[sym];
              if (p && p._s && typeof p._s.get === 'function') {
                const noteStore = p._s.get('note');
                const entry = noteStore && noteStore.noteDetailMap && noteStore.noteDetailMap[targetNoteId];
                if (entry && entry.note && absorbXhsNoteObj(entry.note)) break;
              }
            }
          }
        } catch (_) {}
      }

      // Source 2: Live Vue 3 component tree on #noteContainer
      const nc = document.querySelector('#noteContainer, .note-detail-dialog');
      if (!xhsOriginUrl && xhsImageUrls.length === 0 && nc) {
        let vc = nc.__vueParentComponent;
        const visited = new Set();
        const inspectVueObj = (obj, depth) => {
          if (!obj || typeof obj !== 'object' || depth > 3 || visited.has(obj) || obj instanceof Node) return false;
          visited.add(obj);
          if (Array.isArray(obj.imageList) && obj.imageList.length > 0 && (obj.noteId === targetNoteId || obj.id === targetNoteId || !targetNoteId)) {
            return absorbXhsNoteObj(obj);
          }
          if (obj.note && typeof obj.note === 'object' && Array.isArray(obj.note.imageList)) {
            if (!targetNoteId || obj.note.noteId === targetNoteId || obj.note.id === targetNoteId) {
              return absorbXhsNoteObj(obj.note);
            }
          }
          if (obj.noteDetailMap && typeof obj.noteDetailMap === 'object' && targetNoteId && obj.noteDetailMap[targetNoteId]) {
            const entry = obj.noteDetailMap[targetNoteId];
            if (entry && entry.note && absorbXhsNoteObj(entry.note)) return true;
          }
          const keys = Object.keys(obj).slice(0, 24);
          for (const k of keys) {
            if (k.startsWith('_') || k === 'parent' || k === 'vnode' || k === 'subTree' || k === 'appContext') continue;
            try {
              if (inspectVueObj(obj[k], depth + 1)) return true;
            } catch (_) {}
          }
          return false;
        };
        for (let step = 0; vc && step < 10; step++, vc = vc.parent) {
          if (inspectVueObj(vc.props, 0) || inspectVueObj(vc.setupState, 0) || inspectVueObj(vc.data, 0)) break;
        }
      }

      // Source 2: window.__INITIAL_STATE__.note.noteDetailMap (exact targetNoteId match only!)
      if (!xhsOriginUrl && xhsImageUrls.length === 0) {
        const noteMap = window.__INITIAL_STATE__ && window.__INITIAL_STATE__.note && window.__INITIAL_STATE__.note.noteDetailMap;
        if (noteMap && typeof noteMap === 'object') {
          if (targetNoteId && noteMap[targetNoteId] && noteMap[targetNoteId].note) {
            absorbXhsNoteObj(noteMap[targetNoteId].note);
          } else if (!targetNoteId && nc) {
            for (const k of Object.keys(noteMap)) {
              if (noteMap[k] && noteMap[k].note && absorbXhsNoteObj(noteMap[k].note)) break;
            }
          }
        }
      }

      // Source 3: DOM carousel inside open Xiaohongshu detail modal/page (including off-screen swiper slides!)
      if (xhsImageUrls.length === 0 && !xhsOriginUrl && nc) {
        const sliderImgs = nc.querySelectorAll('.swiper-slide:not(.swiper-slide-duplicate) img, .note-slider img, .media-container img, .img-container img');
        sliderImgs.forEach(img => {
          pushXhsImg(img.getAttribute('data-src') || img.currentSrc || img.src || '');
        });
        nc.querySelectorAll('.swiper-slide:not(.swiper-slide-duplicate) [style*="background-image"], .note-slider [style*="background-image"]').forEach(el => {
          const bg = el.style && el.style.backgroundImage;
          const m = bg && bg.match(/url\(["']?(https?:[^"')]+)["']?\)/i);
          if (m && m[1]) pushXhsImg(m[1]);
        });
      }
    } catch (_) {}
  }

  // Douyin photo carousel detection (/note/<id> or active fiber images array)
  const douyinImageUrls = [];
  if (host.includes('douyin.com') && /\/note\/\d+/i.test(window.location.pathname || '')) {
    try {
      const seenDy = new Set();
      document.querySelectorAll('.swiper-slide:not(.swiper-slide-duplicate) img, [class*="noteSlider"] img, [class*="focusPanel"] img').forEach(img => {
        const u = normUrl(img.currentSrc || img.src || '');
        const r = img.getBoundingClientRect();
        if (u && (r.width >= 150 || img.naturalWidth >= 300) && !/avatar/i.test(u) && !seenDy.has(u)) {
          seenDy.add(u);
          douyinImageUrls.push(u);
        }
      });
    } catch (_) {}
  }

  const allCapturedImages = xhsImageUrls.length > 0 ? xhsImageUrls : douyinImageUrls;
  const isXhsDetail = host.includes('xiaohongshu.com') && (
    /\/(?:explore|discovery\/item|search_result)\/[0-9a-f]{16,}|\/user\/profile\/[^/]+\/[0-9a-f]{16,}/i.test(window.location.pathname || '') ||
    Boolean(document.querySelector('#noteContainer'))
  );
  // If XHS explicitly marked note as 'normal' (photo / live-photo) OR we have images without a real video originVideoKey,
  // treat strictly as an image note so a 1-second live-photo <video> never hijacks the carousel!
  const isXhsPhotoNote = host.includes('xiaohongshu.com') && (xhsNoteType === 'normal' || (xhsImageUrls.length > 0 && !xhsOriginUrl));
  const finalAwemeId = urlAwemeId || activeInfo.awemeId || '';
  const finalMediaUrl = isXhsPhotoNote
    ? ''
    : (xhsOriginUrl || (activeInfo.mediaUrl && !/xhscdn\.com\/stream\//i.test(activeInfo.mediaUrl) && host.includes('xiaohongshu.com') ? activeInfo.mediaUrl : '') || bestDirectSrc || (modalMatch && modalMatch.mediaUrl) || activeInfo.mediaUrl || '');
  const canonicalPageUrl = (host.includes('douyin.com') && finalAwemeId)
    ? `https://www.douyin.com/video/${finalAwemeId}`
    : (host.includes('xiaohongshu.com') ? (normalizeXhsHref(locHref) || locHref) : locHref);

  const isImageNote = isXhsPhotoNote || (allCapturedImages.length > 0 && !finalMediaUrl);
  const isDouyinListPath = host.includes('douyin.com') && /\/(search|discover|channel|follow|friend|hot|user)/i.test(urlObj ? urlObj.pathname : '');
  const isTikTokListPath = host.includes('tiktok.com') && (/^\/(?:explore|search|following|friends|live|tag|music)(?:\/|$)/i.test(urlObj ? urlObj.pathname : '') || /^\/@[^/]+\/?$/i.test(urlObj ? urlObj.pathname : ''));
  const isWaterfallPage = waterfallItems.length >= 2 && !urlAwemeId && !isXhsDetail && !isImageNote;
  const isNonVideoPage = (isDouyinListPath || isTikTokListPath) && !finalMediaUrl && !finalAwemeId && !isImageNote;

  const genericTitles = new Set(['发现更多精彩视频 - 抖音搜索', '抖音-记录美好生活', '抖音', '小红书 - 你的生活指南']);
  let cleanTitle = (modalMatch && modalMatch.title) || activeInfo.desc || '';
  if (!cleanTitle && host.includes('xiaohongshu.com')) {
    const tEl = document.querySelector('#detail-title, .note-content .title');
    if (tEl && tEl.innerText) cleanTitle = tEl.innerText.trim();
  }
  if (!cleanTitle) {
    const docT = (document.title || '').trim();
    cleanTitle = genericTitles.has(docT) ? '' : docT;
  }

  const _scanPageDomMetrics = () => {
    const out = {};
    const _cleanV = (raw) => {
      const s = String(raw || '').replace(/\s+/g, '').trim();
      if (!s || /^(赞|点赞|喜欢|评论|抢首评|收藏|转发|分享|like|comment|share|save|—|-|--)$/i.test(s)) return '';
      const m = s.match(/(\d+(?:\.\d+)?(?:万|亿|w|k|m)?)/i);
      return m ? m[1] : '';
    };
    const pickVisible = (sels) => {
      for (const s of sels) {
        const els = document.querySelectorAll(s);
        for (const el of els) {
          try {
            const r = el.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) continue;
            const v = _cleanV(el.innerText || el.textContent);
            if (v) return v;
          } catch (_) {}
        }
      }
      return '';
    };
    const pickAuthor = (sels) => {
      for (const s of sels) {
        const el = document.querySelector(s);
        if (el && el.innerText && el.innerText.trim()) {
          return el.innerText.replace(/^@+/, '').replace(/\s+/g, ' ').trim().slice(0, 48);
        }
      }
      return '';
    };
    if (host.includes('douyin.com')) {
      out.platform = 'douyin';
      out.likes = pickVisible(['[data-e2e="video-player-digg"]', '[data-e2e="detail-video-digg"]']);
      out.comments = pickVisible(['[data-e2e="video-player-comment"]', '[data-e2e="detail-video-comment"]']);
      out.collects = pickVisible(['[data-e2e="video-player-collect"]', '[data-e2e="detail-video-collect"]']);
      out.shares = pickVisible(['[data-e2e="video-player-share"]', '[data-e2e="detail-video-share"]']);
      out.author = pickAuthor(['[data-e2e="feed-video-nickname"]', '[data-e2e="video-player-author"]', '.account-name']);
    } else if (host.includes('xiaohongshu.com')) {
      out.platform = 'xhs';
      out.likes = pickVisible(['.interact-container .like-wrapper .count', '#noteContainer .like-wrapper .count', '.like-wrapper .count']);
      out.collects = pickVisible(['.interact-container .collect-wrapper .count', '#noteContainer .collect-wrapper .count', '.collect-wrapper .count']);
      out.comments = pickVisible(['.interact-container .chat-wrapper .count', '#noteContainer .chat-wrapper .count', '.chat-wrapper .count']);
      out.author = pickAuthor(['#noteContainer .username', '.author-wrapper .username', '.author .name']);
    } else if (host.includes('tiktok.com')) {
      out.platform = 'tiktok';
      out.likes = pickVisible(['[data-e2e="like-count"]', '[data-e2e="browse-like-count"]']);
      out.comments = pickVisible(['[data-e2e="comment-count"]', '[data-e2e="browse-comment-count"]']);
      out.collects = pickVisible(['[data-e2e="undefined-count"]']);
      out.shares = pickVisible(['[data-e2e="share-count"]']);
      out.author = pickAuthor(['[data-e2e="browse-username"]', '[data-e2e="video-author-uniqueid"]']);
    } else if (host.includes('bilibili.com')) {
      out.platform = 'bilibili';
      out.likes = pickVisible(['.video-like-info', '.like .info-text']);
      out.collects = pickVisible(['.video-fav-info', '.collect .info-text']);
      out.shares = pickVisible(['.video-share-info', '.share .info-text']);
      out.comments = pickVisible(['.total-reply', '.reply-navigation .total-reply']);
      out.author = pickAuthor(['.up-name', '.username']);
    }
    const clean = {};
    for (const k of Object.keys(out)) {
      if (out[k]) clean[k] = out[k];
    }
    clean.source_url = canonicalPageUrl;
    return clean;
  };
  const sniffedPageMetrics = (typeof window.__SCENEGIF_LOOKUP_METRICS__ === 'function')
    ? (window.__SCENEGIF_LOOKUP_METRICS__(finalAwemeId) || window.__SCENEGIF_LOOKUP_METRICS__(canonicalPageUrl) || window.__SCENEGIF_LOOKUP_METRICS__(locHref) || null)
    : null;
  const mergedPageMetrics = {
    ..._scanPageDomMetrics(),
    ...((modalMatch && modalMatch.socialMetrics) ? modalMatch.socialMetrics : {}),
    ...((activeInfo && activeInfo.socialMetrics) ? activeInfo.socialMetrics : {}),
    ...(sniffedPageMetrics || {}),
  };
  if (!mergedPageMetrics.source_url) mergedPageMetrics.source_url = canonicalPageUrl;

  return {
    pageUrl: canonicalPageUrl,
    rawPageUrl: locHref,
    mediaUrl: finalMediaUrl,
    imageUrls: allCapturedImages,
    isImageNote,
    awemeId: finalAwemeId,
    hasVideoElement: Boolean(bestVideoEl) && !isXhsPhotoNote,
    isPlaying: Boolean(bestVideoEl && !bestVideoEl.paused && !bestVideoEl.ended) && !isXhsPhotoNote,
    isNonVideoPage,
    isWaterfallPage,
    waterfallItems,
    socialMetrics: mergedPageMetrics,
    debugSummary: `${host} · 扫到 ${waterfallItems.length} 张卡片 (图:${largeImgs.length} 视频:${allVideos.length})`,
    overlayActive: Boolean(window.__SCENEGIF_OVERLAY_ACTIVE__),
    score: (finalMediaUrl ? 3000000 : 0) + (isImageNote ? 2500000 : 0) + (finalAwemeId ? 1000000 : 0) + (waterfallItems.length * 20000) + Math.max(0, bestVideoScore),
    title: cleanText(cleanTitle) || (finalAwemeId ? `抖音视频_${finalAwemeId.slice(-6)}` : (isImageNote ? '小红书图文' : '网页视频')),
  };
}

// =====================================================================
// 2. On-Page Floating Card Push Buttons (Bottom-Up from every large <img> / <video>)
// =====================================================================
function _isolatedBridgeInstall() {
  if (window.__SCENEGIF_ISOLATED_BRIDGE__) return;
  window.__SCENEGIF_ISOLATED_BRIDGE__ = true;
  window.addEventListener('message', (event) => {
    if (event.source !== window || !event.data) return;
    if (event.data.type === 'SCENEGIF_CARD_PUSH_REQ') {
      const reqId = event.data.reqId;
      const payload = event.data.payload || {};
      chrome.runtime.sendMessage({ action: 'pushCustomItem', item: payload }, (res) => {
        window.postMessage({ type: 'SCENEGIF_CARD_PUSH_RES', reqId, result: res || { ok: false, error: '推送失败' } }, '*');
      });
    } else if (event.data.type === 'SCENEGIF_CARD_DOWNLOAD_REQ') {
      const reqId = event.data.reqId;
      const payload = event.data.payload || {};
      chrome.runtime.sendMessage({ action: 'downloadCustomItem', item: payload }, (res) => {
        window.postMessage({ type: 'SCENEGIF_CARD_DOWNLOAD_RES', reqId, result: res || { ok: false, error: '下载失败' } }, '*');
      });
    }
  });
}

function _mainWorldToggleCardButtons(enable) {
  if (typeof window.__SCENEGIF_SET_OVERLAY_FN__ === 'function') {
    const count = window.__SCENEGIF_SET_OVERLAY_FN__(Boolean(enable));
    return { active: Boolean(enable), count: count || 0 };
  }
  const STYLE_ID = '__scenegif_card_btn_style__';
  if (!enable) {
    window.__SCENEGIF_OVERLAY_ACTIVE__ = false;
    if (window.__SCENEGIF_CARD_OBSERVER__) {
      try { window.__SCENEGIF_CARD_OBSERVER__.disconnect(); } catch (_) {}
      window.__SCENEGIF_CARD_OBSERVER__ = null;
    }
    document.querySelectorAll('.__scenegif_card_push_btn__').forEach(b => b.remove());
    document.querySelectorAll('[data-scenegif-bound]').forEach(el => el.removeAttribute('data-scenegif-bound'));
    return { active: false, count: 0 };
  }

  window.__SCENEGIF_OVERLAY_ACTIVE__ = true;

  if (!document.getElementById(STYLE_ID)) {
    const st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = `
      .__scenegif_card_push_btn__ {
        position: absolute !important;
        top: 8px !important;
        right: 8px !important;
        z-index: 99999 !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 4px !important;
        padding: 4px 10px !important;
        border-radius: 999px !important;
        border: 1px solid rgba(255,255,255,0.35) !important;
        background: rgba(15, 23, 42, 0.85) !important;
        color: #ffffff !important;
        font-size: 12px !important;
        font-weight: 600 !important;
        line-height: 1.3 !important;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif !important;
        backdrop-filter: blur(8px) !important;
        -webkit-backdrop-filter: blur(8px) !important;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.34) !important;
        cursor: pointer !important;
        transition: transform 0.14s ease, background 0.14s ease !important;
      }
      .__scenegif_card_push_btn__:hover {
        background: rgba(37, 99, 235, 0.96) !important;
        transform: scale(1.05) !important;
      }
      .__scenegif_card_push_btn__.is-sent {
        background: rgba(22, 163, 74, 0.94) !important;
      }
      .__scenegif_card_push_btn__.is-err {
        background: rgba(220, 38, 38, 0.94) !important;
      }
    `;
    document.head.appendChild(st);
  }

  const normUrl = (u) => {
    if (typeof u !== 'string') return '';
    const s = u.trim();
    if (s.startsWith('//')) return 'https:' + s;
    return /^https?:\/\//i.test(s) ? s : '';
  };
  const isLikelyVideoUrl = (u) => {
    const s = normUrl(u);
    if (!s || s.startsWith('blob:')) return false;
    if (/\.(png|jpe?g|webp|gif|svg|css|js|ico|woff2?|json)(\?|$)/i.test(s)) return false;
    return /\.(mp4|mov|m4v|webm)(\?|$)/i.test(s) || /douyinvod\.com|douyinstatic\.com|bytevcloud|snssdk\.com|xhscdn\.com|tos-cn-ve|mime_type=video/i.test(s);
  };
  const cleanText = (s, maxLen = 52) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, maxLen);
  const host = (window.location.hostname || '').toLowerCase();

  function pickMedia(obj) {
    if (!obj || typeof obj !== 'object') return '';
    const vObj = obj.video || obj;
    for (const pa of [vObj.playAddr, vObj.play_addr, obj.playAddr, obj.play_addr]) {
      if (!pa) continue;
      if (Array.isArray(pa) && pa[0]) {
        const u = typeof pa[0] === 'string' ? pa[0] : (pa[0].src || pa[0].url);
        if (normUrl(u)) return normUrl(u);
      }
      if (typeof pa === 'object') {
        const list = pa.urlList || pa.url_list;
        if (Array.isArray(list) && list[0] && normUrl(list[0])) return normUrl(list[0]);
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
    function walk(o, d) {
      if (!o || typeof o !== 'object' || d > maxDepth || seen.has(o) || o instanceof Node || o === window) return;
      seen.add(o);
      const id = String(o.awemeId || o.aweme_id || o.itemId || '');
      const validId = /^\d{15,22}$/.test(id) ? id : '';
      const mediaUrl = pickMedia(o);
      const desc = cleanText(o.desc || o.title || o.itemTitle || o.materialTitle || '');
      if (validId || mediaUrl) {
        const sc = (mediaUrl ? 300 : 0) + (validId ? 150 : 0) + (desc ? 40 : 0);
        if (!best || sc > best.sc) best = { awemeId: validId, mediaUrl, desc, sc };
        if (validId && mediaUrl && desc) return;
      }
      const keys = Array.isArray(o) ? [0, 1, 2, 3].filter(i => i < o.length) : Object.keys(o).slice(0, 24);
      for (const k of keys) {
        if (typeof k === 'string' && (k.startsWith('_') || k === 'children' || k === 'return' || k === 'stateNode')) continue;
        try { walk(o[k], d + 1); } catch (_) {}
      }
    }
    walk(rootObj, 0);
    return best;
  }

  function findPayloadUp(el) {
    let best = null;
    let cur = el;
    for (let up = 0; cur && up < 10; up++, cur = cur.parentElement) {
      if (cur.id) {
        const m = cur.id.match(/(\d{15,22})/);
        if (m) best = best || { awemeId: m[1], mediaUrl: '', desc: '', sc: 120 };
      }
      if (cur.tagName === 'A' && cur.href) {
        const m = cur.href.match(/\/(?:video|note|photo)\/(\d{15,22})/) || cur.href.match(/modal_id=(\d{15,22})/);
        if (m) {
          best = best || { awemeId: m[1], mediaUrl: '', desc: '', sc: 130 };
          best.anchorHref = cur.href;
        } else if (/\/explore\/|bilibili\.com\/video\/BV/i.test(cur.href)) {
          best = best || { awemeId: '', mediaUrl: '', desc: '', sc: 130 };
          best.anchorHref = cur.href;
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
                  best = { ...(best || {}), ...r };
                  if (best.awemeId && best.mediaUrl && best.desc) return best;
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
    return best;
  }

  function pickCardHost(mediaEl) {
    // Walk up slightly to find the media wrapper / card container so position:relative doesn't clip
    let hostEl = mediaEl.parentElement;
    let cur = hostEl;
    for (let i = 0; cur && i < 5; i++, cur = cur.parentElement) {
      const r = cur.getBoundingClientRect();
      if (r.width >= 100 && r.height >= 100 && r.width <= window.innerWidth * 0.75) {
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

  function attachButtons() {
    let count = 0;
    const allVideos = Array.from(document.querySelectorAll('video')).filter(v => {
      const r = v.getBoundingClientRect();
      return r.width >= 80 && r.height >= 80;
    });
    const largeImgs = Array.from(document.querySelectorAll('img')).filter(img => {
      const r = img.getBoundingClientRect();
      return r.width >= 100 && r.height >= 100 && r.width <= window.innerWidth * 0.75;
    });

    const boundKeys = new Set();
    for (const el of [...allVideos, ...largeImgs.slice(0, 80)]) {
      const cardHost = pickCardHost(el);
      if (!cardHost) continue;
      if (cardHost.getAttribute('data-scenegif-bound') === '1' || cardHost.querySelector('.__scenegif_card_push_btn__')) {
        count++;
        continue;
      }
      const isVid = el.tagName === 'VIDEO';
      const directSrc = isVid ? (normUrl(el.currentSrc) || normUrl(el.src)) : '';
      const info = findPayloadUp(el) || {};
      const finalId = info.awemeId || '';
      const finalMedia = directSrc || info.mediaUrl || '';
      const anchorHref = info.anchorHref || '';
      if (!finalId && !finalMedia && !anchorHref) continue;

      const key = finalId || finalMedia || anchorHref;
      if (boundKeys.has(key)) continue;
      boundKeys.add(key);

      const pageUrl = (host.includes('douyin.com') && finalId)
        ? `https://www.douyin.com/video/${finalId}`
        : (anchorHref || window.location.href);
      const title = cleanText(info.desc || (!isVid && el.alt) || cardHost.innerText || (finalId ? `抖音视频_${finalId.slice(-6)}` : '网页视频'));
      const payload = { awemeId: finalId, mediaUrl: finalMedia, pageUrl, title };

      const cs = window.getComputedStyle(cardHost);
      if (cs.position === 'static') cardHost.style.position = 'relative';
      cardHost.setAttribute('data-scenegif-bound', '1');

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = '__scenegif_card_push_btn__';
      btn.textContent = '⚡ 推送';
      btn.title = `一键推送到 SceneGIF：${title}`;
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
        window.addEventListener('message', onReply);
        window.postMessage({ type: 'SCENEGIF_CARD_PUSH_REQ', reqId, payload }, '*');
      }, true);

      cardHost.appendChild(btn);
      count++;
    }
    return count;
  }

  const count = attachButtons();
  if (!window.__SCENEGIF_CARD_OBSERVER__) {
    let debounce = null;
    const obs = new MutationObserver(() => {
      if (!window.__SCENEGIF_OVERLAY_ACTIVE__) return;
      clearTimeout(debounce);
      debounce = setTimeout(attachButtons, 600);
    });
    obs.observe(document.body, { childList: true, subtree: true });
    window.__SCENEGIF_CARD_OBSERVER__ = obs;
  }
  return { active: true, count };
}

function _domUpdateProgressCard(pushId, title, percent, statusText, phase) {
  let host = document.getElementById('__scenegif_ext_progress_stack__');
  if (!host) {
    host = document.createElement('div');
    host.id = '__scenegif_ext_progress_stack__';
    Object.assign(host.style, {
      position: 'fixed',
      top: '18px',
      right: '18px',
      zIndex: '2147483647',
      display: 'flex',
      flexDirection: 'column',
      gap: '8px',
      width: '300px',
      maxWidth: 'calc(100vw - 32px)',
      pointerEvents: 'none',
      fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif',
    });
    document.documentElement.appendChild(host);
  }

  const cardId = `__sg_prog_${String(pushId || 'default').replace(/[^a-zA-Z0-9_-]/g, '')}`;
  let card = document.getElementById(cardId);
  if (!card) {
    card = document.createElement('div');
    card.id = cardId;
    Object.assign(card.style, {
      padding: '10px 13px',
      borderRadius: '11px',
      color: '#ffffff',
      background: 'rgba(15, 23, 42, 0.92)',
      backdropFilter: 'blur(12px)',
      WebkitBackdropFilter: 'blur(12px)',
      boxShadow: '0 8px 28px rgba(0, 0, 0, 0.30)',
      border: '1px solid rgba(255, 255, 255, 0.16)',
      opacity: '0',
      transform: 'translateY(-6px)',
      transition: 'opacity 0.2s ease, transform 0.2s ease',
    });
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;font-size:12.5px;font-weight:600;">
        <span class="__sg_p_title" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></span>
        <span class="__sg_p_pct" style="font-variant-numeric:tabular-nums;flex-shrink:0;color:#93c5fd;"></span>
      </div>
      <div style="width:100%;height:5px;border-radius:99px;background:rgba(255,255,255,0.16);overflow:hidden;margin-bottom:5px;">
        <div class="__sg_p_bar" style="height:100%;width:10%;border-radius:99px;background:#3b82f6;transition:width 0.25s ease,background 0.2s ease;"></div>
      </div>
      <div class="__sg_p_status" style="font-size:11px;color:rgba(226,232,240,0.88);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></div>
    `;
    host.appendChild(card);
    requestAnimationFrame(() => {
      card.style.opacity = '1';
      card.style.transform = 'translateY(0)';
    });
  }

  const pct = Math.max(0, Math.min(100, Number(percent || 0)));
  const titleEl = card.querySelector('.__sg_p_title');
  const pctEl = card.querySelector('.__sg_p_pct');
  const barEl = card.querySelector('.__sg_p_bar');
  const statusEl = card.querySelector('.__sg_p_status');
  if (titleEl) titleEl.textContent = title || 'SceneGIF 推送';
  if (pctEl) pctEl.textContent = phase === 'failed' ? '失败' : `${pct}%`;
  if (barEl) {
    barEl.style.width = `${phase === 'ready' ? 100 : (phase === 'failed' ? 100 : Math.max(6, pct))}%`;
    barEl.style.background = phase === 'ready' ? '#22c55e' : (phase === 'failed' ? '#ef4444' : '#3b82f6');
  }
  if (pctEl) {
    pctEl.style.color = phase === 'ready' ? '#4ade80' : (phase === 'failed' ? '#f87171' : '#93c5fd');
  }
  if (statusEl) statusEl.textContent = statusText || '';

  if (phase === 'ready' || phase === 'failed') {
    setTimeout(() => {
      card.style.opacity = '0';
      card.style.transform = 'translateY(-6px)';
      setTimeout(() => {
        card.remove();
        if (host && host.children.length === 0) host.remove();
      }, 240);
    }, phase === 'failed' ? 3800 : 2600);
  }
}

async function updatePageProgressCard(tabId, pushId, title, percent, statusText, phase) {
  if (!tabId) return;
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      func: _domUpdateProgressCard,
      args: [pushId, title, percent, statusText, phase],
    });
  } catch (_) {}
}

function trackPushProgressOnTab(tabId, baseUrl, pushId, title, isDownloadOnly = false) {
  if (!tabId || !baseUrl || !pushId) return;
  const shortTitle = `${isDownloadOnly ? '⬇' : '⚡'} ${String(title || '视频').slice(0, 16)}`;
  updatePageProgressCard(tabId, pushId, shortTitle, 10, '正在解析无水印视频源...', 'downloading');
  (async () => {
    const deadline = Date.now() + 90000;
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 420));
      try {
        const r = await fetchWithTimeout(`${baseUrl}/api/extension/status`, {}, 2000);
        if (!r.ok) continue;
        const d = await r.json();
        const item = Array.isArray(d.items) ? d.items.find(x => x.push_id === pushId) : null;
        if (!item) break;
        if (item.status === 'downloading') {
          await updatePageProgressCard(
            tabId,
            pushId,
            shortTitle,
            item.percent || 20,
            item.status_text || '正在高速下载视频...',
            'downloading'
          );
        } else if (item.status === 'ready') {
          const sm = (item.social_metrics && typeof item.social_metrics === 'object') ? item.social_metrics : {};
          const mp = [];
          if (sm.likes) mp.push(`赞${sm.likes}`);
          if (sm.comments) mp.push(`评${sm.comments}`);
          if (sm.collects) mp.push(`藏${sm.collects}`);
          if (sm.shares) mp.push(`转${sm.shares}`);
          const metSuffix = mp.length ? ` · 已内置(${mp.join(' ')})` : '';
          const doneMsg = isDownloadOnly
            ? (item.media_kind === 'images'
                ? `✅ 已保存 ${item.item_count || 1} 张无水印原图${metSuffix}`
                : `✅ 无水印视频已保存至下载目录${metSuffix}`)
            : `✅ 已下载完成并进入 SceneGIF 拆解队列！${metSuffix}`;
          await updatePageProgressCard(tabId, pushId, shortTitle, 100, doneMsg, 'ready');
          return;
        } else if (item.status === 'failed') {
          await updatePageProgressCard(tabId, pushId, shortTitle, 100, `❌ ${item.error || '下载失败'}`, 'failed');
          return;
        }
      } catch (_) {}
    }
  })();
}

function _domShowToast(message, isError) {
  const existing = document.getElementById('__scenegif_ext_toast__');
  if (existing) existing.remove();

  const el = document.createElement('div');
  el.id = '__scenegif_ext_toast__';
  el.textContent = message;
  Object.assign(el.style, {
    position: 'fixed',
    top: '20px',
    right: '20px',
    zIndex: '2147483647',
    padding: '10px 16px',
    borderRadius: '10px',
    fontSize: '13px',
    fontWeight: '600',
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif',
    color: '#ffffff',
    background: isError ? 'rgba(220, 38, 38, 0.92)' : 'rgba(17, 24, 39, 0.90)',
    backdropFilter: 'blur(12px)',
    WebkitBackdropFilter: 'blur(12px)',
    boxShadow: '0 8px 28px rgba(0, 0, 0, 0.28)',
    border: '1px solid rgba(255, 255, 255, 0.16)',
    pointerEvents: 'none',
    opacity: '0',
    transform: 'translateY(-8px)',
    transition: 'opacity 0.18s ease, transform 0.18s ease',
  });
  document.documentElement.appendChild(el);
  requestAnimationFrame(() => {
    el.style.opacity = '1';
    el.style.transform = 'translateY(0)';
  });
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(-6px)';
    setTimeout(() => el.remove(), 220);
  }, 3400);
}

async function showPageToast(tabId, message, isError = false) {
  if (!tabId) return;
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      func: _domShowToast,
      args: [message, isError],
    });
  } catch (_) {}
}

async function scanTab(tab) {
  let detected = {
    pageUrl: (tab && tab.url) || '',
    mediaUrl: '',
    awemeId: '',
    hasVideoElement: false,
    isNonVideoPage: false,
    isWaterfallPage: false,
    waterfallItems: [],
    debugSummary: '',
    overlayActive: false,
    title: (tab && tab.title) || '',
  };

  if (tab && tab.id && /^https?:\/\//i.test(tab.url || '')) {
    try {
      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id, allFrames: true },
        world: 'MAIN',
        func: _domScanPageInMainWorld,
      });
      if (Array.isArray(results) && results.length > 0) {
        let bestFrame = null;
        const mergedWaterfall = [];
        const seenWf = new Set();
        let anyOverlay = false;

        for (const r of results) {
          const val = r && r.result;
          if (!val) continue;
          if (val.overlayActive) anyOverlay = true;
          if (Array.isArray(val.waterfallItems)) {
            for (const it of val.waterfallItems) {
              const k = it.awemeId || it.mediaUrl || it.pageUrl;
              if (k && !seenWf.has(k)) {
                seenWf.add(k);
                mergedWaterfall.push(it);
              }
            }
          }
          if (!bestFrame || (val.score || 0) > (bestFrame.score || 0)) {
            bestFrame = val;
          }
        }
        if (bestFrame) {
          detected = {
            ...bestFrame,
            waterfallItems: mergedWaterfall,
            isWaterfallPage: mergedWaterfall.length >= 2 && !bestFrame.awemeId && !bestFrame.isImageNote && bestFrame.isWaterfallPage,
            overlayActive: anyOverlay,
          };
        }
      }
    } catch (_) {}
  }
  return detected;
}

async function sendItemToBackend(baseUrl, { pageUrl, mediaUrl, title, referer, autoProcess, socialMetrics }) {
  const resp = await fetchWithTimeout(
    `${baseUrl}/api/extension/push`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        page_url: pageUrl || '',
        media_url: mediaUrl || '',
        title: title || '网页视频',
        referer: referer || pageUrl || '',
        auto_process: Boolean(autoProcess),
        social_metrics: (socialMetrics && typeof socialMetrics === 'object') ? socialMetrics : {},
      }),
    },
    5000
  );
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || !data.ok) {
    throw new Error(data.detail || '推送失败');
  }
  return data;
}

async function pushVideoToSceneGif({ tab, overrideUrl = '', overrideMediaUrl = '', autoProcess = null, notifyPage = true }) {
  const baseUrl = await findSceneGifBaseUrl();
  if (!baseUrl) {
    if (notifyPage && tab && tab.id) {
      await showPageToast(tab.id, '未连接到本地 SceneGIF，请先打开桌面端软件', true);
    }
    return { ok: false, error: '未连接到本地 SceneGIF，请先启动 SceneGIF 桌面端。' };
  }

  const detected = await scanTab(tab);
  const mediaUrl = overrideMediaUrl || detected.mediaUrl || '';
  const pageUrl = overrideUrl || detected.pageUrl || (tab && tab.url) || '';
  const title = detected.title || (tab && tab.title) || '网页视频';
  const useAutoProcess = autoProcess !== null ? Boolean(autoProcess) : await getAutoProcessSetting();

  if (!overrideUrl && !mediaUrl && detected.isNonVideoPage) {
    const msg = '当前是瀑布流/搜索页：点插件图标可勾选多条推送，或开启「悬浮推送按钮」！';
    if (notifyPage && tab && tab.id) {
      await showPageToast(tab.id, msg, true);
    }
    return { ok: false, error: msg };
  }

  if (!pageUrl && !mediaUrl) {
    if (notifyPage && tab && tab.id) {
      await showPageToast(tab.id, '当前页面未检测到可推送的视频链接', true);
    }
    return { ok: false, error: '当前页面未检测到视频链接。' };
  }

  try {
    const data = await sendItemToBackend(baseUrl, {
      pageUrl,
      mediaUrl,
      title,
      referer: (tab && tab.url) || pageUrl,
      autoProcess: useAutoProcess,
      socialMetrics: detected.socialMetrics || {},
    });
    if (notifyPage && tab && tab.id) {
      if (data.push_id) {
        trackPushProgressOnTab(tab.id, baseUrl, data.push_id, title, false);
      } else {
        const hint = mediaUrl
          ? `⚡ 已捕获视频流并推送：《${title.slice(0, 18)}》`
          : `⚡ 已推送视频链接：《${title.slice(0, 18)}》`;
        await showPageToast(tab.id, hint, false);
      }
    }
    return { ok: true, push_id: data.push_id, usedDirectStream: Boolean(mediaUrl), title, pageUrl };
  } catch (err) {
    if (notifyPage && tab && tab.id) {
      await showPageToast(tab.id, `推送失败：${err.message}`, true);
    }
    return { ok: false, error: err.message || '推送失败' };
  }
}

async function sendDownloadOnlyToBackend(baseUrl, { pageUrl, mediaUrl, imageUrls, title, referer, socialMetrics }) {
  const resp = await fetchWithTimeout(
    `${baseUrl}/api/extension/download-only`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        page_url: pageUrl || '',
        media_url: mediaUrl || '',
        image_urls: Array.isArray(imageUrls) ? imageUrls : [],
        title: title || '下载素材',
        referer: referer || pageUrl || '',
        social_metrics: (socialMetrics && typeof socialMetrics === 'object') ? socialMetrics : {},
      }),
    },
    5000
  );
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || !data.ok) {
    throw new Error(data.detail || '仅下载失败');
  }
  return data;
}

function sanitizeDownloadName(name, fallback = 'SceneGIF素材') {
  const clean = String(name || '')
    .replace(/[\\/:*?"<>|\r\n]+/g, '_')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 42);
  return clean || fallback;
}

function _fetchXhsNoteInPageContext(noteUrl) {
  return (async () => {
    try {
      if (!noteUrl || !/xiaohongshu\.com/i.test(noteUrl)) return null;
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
      const title = String(noteObj.title || noteObj.desc || '').replace(/\s+/g, ' ').trim().slice(0, 52);
      const ii = noteObj.interactInfo || noteObj.interact_info || {};
      const xhsMetrics = {
        likes: String(ii.likedCount ?? ii.liked_count ?? '').trim(),
        comments: String(ii.commentCount ?? ii.comment_count ?? '').trim(),
        collects: String(ii.collectedCount ?? ii.collected_count ?? '').trim(),
        shares: String(ii.shareCount ?? ii.share_count ?? '').trim(),
        author: String((noteObj.user && (noteObj.user.nickname || noteObj.user.nickName)) || '').trim().slice(0, 48),
        platform: 'xhs',
        source_url: noteUrl,
      };

      if (noteType === 'video') {
        if (noteObj.video && typeof noteObj.video === 'object') {
          const ok = (noteObj.video.consumer && noteObj.video.consumer.originVideoKey) || noteObj.video.originVideoKey || '';
          if (typeof ok === 'string' && ok.trim()) {
            return { mediaUrl: `https://sns-video-bd.xhscdn.com/${ok.trim().replace(/^\/+/, '')}`, imageUrls: [], title, socialMetrics: xhsMetrics };
          }
          const stream = noteObj.video.media && noteObj.video.media.stream;
          const h264 = stream && Array.isArray(stream.h264) && stream.h264[0] && stream.h264[0].masterUrl;
          if (typeof h264 === 'string' && h264.startsWith('http')) {
            return { mediaUrl: h264, imageUrls: [], title, socialMetrics: xhsMetrics };
          }
        }
        return null;
      }

      const imageUrls = [];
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
          const u = String(picked || '').trim().replace(/^\/\//, 'https://').replace(/^http:\/\//i, 'https://');
          if (!u.startsWith('https://') || /avatar|sns-avatar|picasso-static|fe-platform|\/comment\//i.test(u)) continue;
          const k = u.split('!')[0].split('?')[0].split('/').slice(-2).join('/').toLowerCase();
          if (k && !seen.has(k)) {
            seen.add(k);
            imageUrls.push(u);
          }
        }
      }
      if (imageUrls.length > 0) return { mediaUrl: '', imageUrls, title, socialMetrics: xhsMetrics };
      return null;
    } catch (_) {
      return null;
    }
  })();
}

async function resolveXhsNoteInTab(tab, noteUrl) {
  if (!tab || !tab.id || !noteUrl || !/xiaohongshu\.com/i.test(noteUrl) || !/xiaohongshu\.com/i.test(tab.url || '')) {
    return null;
  }
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      world: 'MAIN',
      func: _fetchXhsNoteInPageContext,
      args: [noteUrl],
    });
    return (res && res[0] && res[0].result) || null;
  } catch (_) {
    return null;
  }
}

async function waitForBackendDownloadResult(baseUrl, pushId, maxWaitMs = 35000) {
  const deadline = Date.now() + maxWaitMs;
  while (Date.now() < deadline) {
    await new Promise(r => setTimeout(r, 550));
    try {
      const r = await fetchWithTimeout(`${baseUrl}/api/extension/status`, {}, 2000);
      if (!r.ok) continue;
      const d = await r.json();
      const item = Array.isArray(d.items) ? d.items.find(x => x.push_id === pushId) : null;
      if (!item) return null;
      if (item.status === 'ready') return { ok: true, item };
      if (item.status === 'failed') return { ok: false, error: item.error || '下载失败', item };
    } catch (_) {}
  }
  return { ok: true, timedOut: true };
}

function buildXhsWatermarkFreeJpgUrl(rawUrl) {
  const u = String(rawUrl || '').trim().replace(/^\/\//, 'https://').replace(/^http:\/\//i, 'https://');
  if (/xhscdn\.com|xiaohongshu\.com/i.test(u)) {
    try {
      const pathNoStyle = new URL(u).pathname.split('!')[0].replace(/^\/+/, '');
      const segs = pathNoStyle.split('/').filter(Boolean);
      const tok = (segs.length >= 3 && /^\d{10,14}$/.test(segs[0]) && /^[0-9a-f]{24,40}$/i.test(segs[1]))
        ? segs.slice(2).join('/')
        : (segs[segs.length - 1] || '');
      if (tok && tok.length >= 12) {
        return `https://ci.xiaohongshu.com/${tok}?imageView2/format/jpeg`;
      }
    } catch (_) {}
  }
  return u.replace(/!nd_prv_/g, '!nd_dft_').replace(/_(?:webp|avif)_(\d+)$/i, '_jpg_$1');
}

async function downloadViaChromeFallback({ mediaUrl, imageUrls, title }) {
  if (!chrome.downloads || typeof chrome.downloads.download !== 'function') {
    throw new Error('请先打开本地 SceneGIF 软件以启用高速无水印下载');
  }
  const safeTitle = sanitizeDownloadName(title, 'SceneGIF素材');
  const imgs = Array.isArray(imageUrls) ? imageUrls.filter(u => /^https?:\/\//i.test(u)) : [];
  if (imgs.length > 0 && !mediaUrl) {
    let ok = 0;
    for (let i = 0; i < imgs.length; i++) {
      const upgraded = buildXhsWatermarkFreeJpgUrl(imgs[i]);
      const idxStr = String(i + 1).padStart(2, '0');
      const filename = imgs.length > 1
        ? `SceneGIF下载/${safeTitle}_${imgs.length}图/${idxStr}.jpg`
        : `SceneGIF下载/${safeTitle}.jpg`;
      await new Promise((resolve) => {
        chrome.downloads.download({ url: upgraded, filename, conflictAction: 'uniquify', saveAs: false }, (dlId) => {
          if (dlId) ok++;
          resolve();
        });
      });
    }
    if (ok === 0) throw new Error('浏览器直下图片失败，请打开 SceneGIF 桌面端重试');
    return { ok: true, usedChromeFallback: true, count: ok, mediaKind: 'images' };
  }
  if (mediaUrl && /^https?:\/\//i.test(mediaUrl) && !mediaUrl.startsWith('blob:')) {
    const filename = `SceneGIF下载/${safeTitle}.mp4`;
    const dlId = await new Promise((resolve) => {
      chrome.downloads.download({ url: mediaUrl, filename, conflictAction: 'uniquify', saveAs: false }, resolve);
    });
    if (!dlId) throw new Error('浏览器直下视频失败，请打开 SceneGIF 桌面端重试');
    return { ok: true, usedChromeFallback: true, count: 1, mediaKind: 'video' };
  }
  throw new Error('未检测到直连地址，请先打开本地 SceneGIF 桌面端进行解析下载');
}

async function downloadOnlyToLocal({ tab, overrideUrl = '', overrideMediaUrl = '', overrideImageUrls = null, overrideTitle = '', overrideSocialMetrics = null, notifyPage = true, waitResult = true }) {
  const baseUrl = await findSceneGifBaseUrl();
  const detected = (!overrideUrl && !overrideMediaUrl && (!overrideImageUrls || overrideImageUrls.length === 0))
    ? await scanTab(tab)
    : {};
  let mediaUrl = overrideMediaUrl || detected.mediaUrl || '';
  let imageUrls = Array.isArray(overrideImageUrls) ? overrideImageUrls : (Array.isArray(detected.imageUrls) ? detected.imageUrls : []);
  const pageUrl = overrideUrl || detected.pageUrl || (tab && tab.url) || '';
  let title = overrideTitle || detected.title || (tab && tab.title) || '下载素材';
  let socialMetrics = { ...(detected.socialMetrics || {}), ...(overrideSocialMetrics || {}) };

  // For Xiaohongshu notes, resolve inside the user's logged-in tab first so full imageList / originVideoKey
  // is obtained with real session cookies (immune to login wall / SPA modal stale state!).
  if (/xiaohongshu\.com/i.test(pageUrl) && imageUrls.length === 0 && !mediaUrl) {
    const resolved = await resolveXhsNoteInTab(tab, pageUrl);
    if (resolved) {
      if (resolved.imageUrls && resolved.imageUrls.length > 0) {
        imageUrls = resolved.imageUrls;
        mediaUrl = '';
      } else if (resolved.mediaUrl) {
        mediaUrl = resolved.mediaUrl;
      }
      if (resolved.title && (!overrideTitle || overrideTitle === '下载素材' || overrideTitle === '小红书图文')) {
        title = resolved.title;
      }
      if (resolved.socialMetrics) {
        const merged = { ...socialMetrics };
        for (const [k, v] of Object.entries(resolved.socialMetrics)) {
          if (v && !merged[k]) merged[k] = v;
        }
        socialMetrics = merged;
      }
    }
  }

  if (!baseUrl) {
    try {
      const fb = await downloadViaChromeFallback({ mediaUrl, imageUrls, title });
      if (notifyPage && tab && tab.id) {
        const hint = fb.mediaKind === 'images'
          ? `⬇ 已开始浏览器下载 ${fb.count} 张无水印原图（保存至下载/SceneGIF下载）`
          : `⬇ 已开始浏览器下载：《${title.slice(0, 18)}》`;
        await showPageToast(tab.id, hint, false);
      }
      return fb;
    } catch (err) {
      if (notifyPage && tab && tab.id) {
        await showPageToast(tab.id, err.message || '请先打开 SceneGIF 桌面端软件', true);
      }
      return { ok: false, error: err.message || '未连接到本地 SceneGIF' };
    }
  }

  if (!pageUrl && !mediaUrl && imageUrls.length === 0) {
    if (notifyPage && tab && tab.id) {
      await showPageToast(tab.id, '当前页面未检测到可下载的视频或图片', true);
    }
    return { ok: false, error: '当前页面未检测到可下载的视频或图片。' };
  }

  try {
    const data = await sendDownloadOnlyToBackend(baseUrl, {
      pageUrl,
      mediaUrl,
      imageUrls,
      title,
      referer: (tab && tab.url) || pageUrl,
      socialMetrics,
    });
    if (notifyPage && tab && tab.id && data.push_id) {
      trackPushProgressOnTab(tab.id, baseUrl, data.push_id, title, true);
    } else if (notifyPage && tab && tab.id) {
      const hint = imageUrls.length > 0 && !mediaUrl
        ? `⬇ 正在下载 ${imageUrls.length} 张无水印原图：《${title.slice(0, 16)}》`
        : `⬇ 正在下载无水印原片/原图：《${title.slice(0, 16)}》`;
      await showPageToast(tab.id, hint, false);
    }
    if (waitResult && data.push_id) {
      const done = await waitForBackendDownloadResult(baseUrl, data.push_id);
      if (done && !done.ok) {
        if (notifyPage && tab && tab.id) {
          await showPageToast(tab.id, `❌ 下载失败：${done.error}`, true);
        }
        return { ok: false, error: done.error };
      }
      if (done && done.item && notifyPage && tab && tab.id) {
        const it = done.item;
        const sm = (it.social_metrics && typeof it.social_metrics === 'object') ? it.social_metrics : (socialMetrics || {});
        const metParts = [];
        if (sm.likes) metParts.push(`赞${sm.likes}`);
        if (sm.comments) metParts.push(`评${sm.comments}`);
        if (sm.collects) metParts.push(`藏${sm.collects}`);
        if (sm.shares) metParts.push(`转${sm.shares}`);
        const metSuffix = metParts.length ? ` · 已内置(${metParts.join(' ')})` : '';
        const doneMsg = it.media_kind === 'images'
          ? `✅ 已保存 ${it.item_count || 1} 张无水印原图${metSuffix}`
          : `✅ 已保存无水印视频：《${String(it.filename || title).slice(0, 16)}》${metSuffix}`;
        await showPageToast(tab.id, doneMsg, false);
      }
      return {
        ok: true,
        push_id: data.push_id,
        downloads_dir: data.downloads_dir,
        filename: (done && done.item && done.item.filename) || title,
        mediaKind: (done && done.item && done.item.media_kind) || (imageUrls.length > 0 ? 'images' : 'video'),
        count: (done && done.item && done.item.item_count) || (imageUrls.length || 1),
        title,
        pageUrl,
      };
    }
    return { ok: true, push_id: data.push_id, downloads_dir: data.downloads_dir, title, pageUrl };
  } catch (err) {
    if (notifyPage && tab && tab.id) {
      await showPageToast(tab.id, `下载失败：${err.message}`, true);
    }
    return { ok: false, error: err.message || '下载失败' };
  }
}

function setupContextMenu() {
  try {
    chrome.contextMenus.removeAll(() => {
      chrome.contextMenus.create({
        id: 'scenegif-push-video',
        title: '⚡ 推送到 SceneGIF 拆解分镜',
        contexts: ['page', 'video', 'link'],
      });
      chrome.contextMenus.create({
        id: 'scenegif-download-only',
        title: '⬇ 仅下载无水印原片/原图到本地',
        contexts: ['page', 'video', 'image', 'link'],
      });
    });
  } catch (_) {}
}

chrome.runtime.onInstalled.addListener(setupContextMenu);
chrome.runtime.onStartup.addListener(setupContextMenu);

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === 'scenegif-push-video') {
    const overrideMediaUrl = (info.mediaType === 'video' && info.srcUrl && /^https?:\/\//i.test(info.srcUrl)) ? info.srcUrl : '';
    const overrideUrl = info.linkUrl || '';
    await pushVideoToSceneGif({ tab, overrideUrl, overrideMediaUrl, notifyPage: true });
    return;
  }
  if (info.menuItemId === 'scenegif-download-only') {
    const overrideMediaUrl = (info.mediaType === 'video' && info.srcUrl && /^https?:\/\//i.test(info.srcUrl)) ? info.srcUrl : '';
    const overrideImageUrls = (info.mediaType === 'image' && info.srcUrl && /^https?:\/\//i.test(info.srcUrl) && !info.linkUrl) ? [info.srcUrl] : null;
    const overrideUrl = info.linkUrl || '';
    await downloadOnlyToLocal({ tab, overrideUrl, overrideMediaUrl, overrideImageUrls, notifyPage: true });
  }
});

chrome.commands.onCommand.addListener(async (command) => {
  if (command !== 'push-current-video') return;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab) {
    await pushVideoToSceneGif({ tab, notifyPage: true });
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    if (!msg || !msg.action) {
      sendResponse({ ok: false });
      return;
    }

    if (msg.action === 'ping') {
      const baseUrl = await findSceneGifBaseUrl();
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const detected = tab ? await scanTab(tab) : null;
      sendResponse({ ok: Boolean(baseUrl), baseUrl, detected });
      return;
    }

    if (msg.action === 'pushActiveTab') {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const res = await pushVideoToSceneGif({
        tab,
        autoProcess: typeof msg.autoProcess === 'boolean' ? msg.autoProcess : null,
        notifyPage: true,
      });
      sendResponse(res);
      return;
    }

    if (msg.action === 'pushBatchItems') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, error: '未连接到本地 SceneGIF，请先启动桌面端。' });
        return;
      }
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const items = Array.isArray(msg.items) ? msg.items : [];
      const useAuto = typeof msg.autoProcess === 'boolean' ? msg.autoProcess : await getAutoProcessSetting();
      let okCount = 0;
      for (const it of items) {
        try {
          await sendItemToBackend(baseUrl, {
            pageUrl: it.pageUrl || '',
            mediaUrl: it.mediaUrl || '',
            title: it.title || '网页视频',
            referer: (tab && tab.url) || it.pageUrl || '',
            autoProcess: useAuto,
            socialMetrics: it.socialMetrics || {},
          });
          okCount++;
        } catch (_) {}
      }
      if (tab && tab.id && okCount > 0) {
        await showPageToast(tab.id, `⚡ 已批量推送 ${okCount} 条视频到 SceneGIF！`, false);
      }
      sendResponse({ ok: okCount > 0, count: okCount });
      return;
    }

    if (msg.action === 'pushCustomItem') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, error: '未连接到本地 SceneGIF' });
        return;
      }
      const it = msg.item || {};
      const useAuto = await getAutoProcessSetting();
      const tab = sender && sender.tab;
      try {
        const data = await sendItemToBackend(baseUrl, {
          pageUrl: it.pageUrl || '',
          mediaUrl: it.mediaUrl || '',
          title: it.title || '网页视频',
          referer: (tab && tab.url) || it.pageUrl || '',
          autoProcess: useAuto,
          socialMetrics: it.socialMetrics || {},
        });
        if (tab && tab.id) {
          trackPushProgressOnTab(tab.id, baseUrl, data.push_id, it.title || '网页视频', false);
        }
        sendResponse({ ok: true, push_id: data.push_id });
      } catch (e) {
        sendResponse({ ok: false, error: e.message || '推送失败' });
      }
      return;
    }

    if (msg.action === 'downloadActiveTab') {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const res = await downloadOnlyToLocal({ tab, notifyPage: true });
      sendResponse(res);
      return;
    }

    if (msg.action === 'downloadBatchItems') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, error: '请先打开本地 SceneGIF 桌面端进行批量下载。' });
        return;
      }
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const items = Array.isArray(msg.items) ? msg.items : [];
      let okCount = 0;
      for (const it of items) {
        try {
          let mUrl = it.mediaUrl || '';
          let iUrls = Array.isArray(it.imageUrls) ? it.imageUrls : [];
          let tName = it.title || '下载素材';
          let bMetrics = { ...(it.socialMetrics || {}) };
          if (/xiaohongshu\.com/i.test(it.pageUrl || '') && iUrls.length === 0 && !mUrl) {
            const resolved = await resolveXhsNoteInTab(tab, it.pageUrl);
            if (resolved) {
              if (resolved.imageUrls && resolved.imageUrls.length > 0) {
                iUrls = resolved.imageUrls;
                mUrl = '';
              } else if (resolved.mediaUrl) {
                mUrl = resolved.mediaUrl;
              }
              if (resolved.title) tName = resolved.title;
              if (resolved.socialMetrics) {
                for (const [k, v] of Object.entries(resolved.socialMetrics)) {
                  if (v && !bMetrics[k]) bMetrics[k] = v;
                }
              }
            }
          }
          await sendDownloadOnlyToBackend(baseUrl, {
            pageUrl: it.pageUrl || '',
            mediaUrl: mUrl,
            imageUrls: iUrls,
            title: tName,
            referer: (tab && tab.url) || it.pageUrl || '',
            socialMetrics: bMetrics,
          });
          okCount++;
        } catch (_) {}
      }
      if (tab && tab.id && okCount > 0) {
        await showPageToast(tab.id, `⬇ 已开始批量下载 ${okCount} 条无水印素材到「下载/SceneGIF下载」`, false);
      }
      sendResponse({ ok: okCount > 0, count: okCount });
      return;
    }

    if (msg.action === 'downloadCustomItem') {
      const it = msg.item || {};
      const tab = sender && sender.tab;
      const res = await downloadOnlyToLocal({
        tab,
        overrideUrl: it.pageUrl || '',
        overrideMediaUrl: it.mediaUrl || '',
        overrideImageUrls: it.imageUrls || null,
        overrideTitle: it.title || '下载素材',
        overrideSocialMetrics: it.socialMetrics || null,
        notifyPage: true,
      });
      sendResponse(res);
      return;
    }

    if (msg.action === 'openDownloadsFolder') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, error: '未连接到本地 SceneGIF，请先打开软件' });
        return;
      }
      try {
        const r = await fetchWithTimeout(`${baseUrl}/api/extension/open-downloads`, { method: 'POST' }, 3000);
        const d = await r.json().catch(() => ({}));
        sendResponse({
          ok: Boolean(r.ok && d.ok),
          downloads_dir: d.downloads_dir || '',
          error: (r.ok && d.ok) ? '' : (d.detail || d.error || `打开目录失败 (HTTP ${r.status})`),
        });
      } catch (e) {
        sendResponse({ ok: false, error: e.message || '打开失败' });
      }
      return;
    }

    if (msg.action === 'getDownloadDirSetting') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, error: '未连接到本地 SceneGIF' });
        return;
      }
      try {
        const r = await fetchWithTimeout(`${baseUrl}/api/extension/settings`, {}, 2000);
        const d = await r.json().catch(() => ({}));
        sendResponse({
          ok: Boolean(r.ok && d.ok),
          download_dir: d.download_dir || '',
          custom_download_dir: d.custom_download_dir || '',
        });
      } catch (e) {
        sendResponse({ ok: false, error: e.message || '读取失败' });
      }
      return;
    }

    if (msg.action === 'setDownloadDirSetting') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, error: '未连接到本地 SceneGIF，请先打开软件' });
        return;
      }
      const timeoutMs = msg.subAction === 'pick' ? 120000 : 3000;
      try {
        const r = await fetchWithTimeout(
          `${baseUrl}/api/extension/download-dir`,
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              action: msg.subAction || '',
              download_dir: msg.download_dir || '',
            }),
          },
          timeoutMs
        );
        const d = await r.json().catch(() => ({}));
        sendResponse({
          ok: Boolean(r.ok && d.ok),
          cancelled: Boolean(d.cancelled),
          download_dir: d.download_dir || '',
          custom_download_dir: d.custom_download_dir || '',
          error: (r.ok && d.ok) ? '' : (d.detail || d.error || '设置下载目录失败'),
        });
      } catch (e) {
        sendResponse({ ok: false, error: e.message || '设置失败' });
      }
      return;
    }

    if (msg.action === 'toggleCardOverlay') {
      const enable = Boolean(msg.enable);
      try {
        await chrome.storage.local.set({ autoShowCardButtons: enable });
      } catch (_) {}
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!tab || !tab.id || !/^https?:\/\//i.test(tab.url || '')) {
        sendResponse({ ok: true, active: enable, count: 0 });
        return;
      }
      try {
        await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: _isolatedBridgeInstall,
        });
        const res = await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          world: 'MAIN',
          func: _mainWorldToggleCardButtons,
          args: [enable],
        });
        const out = (res && res[0] && res[0].result) || { active: enable, count: 0 };
        sendResponse({ ok: true, ...out });
      } catch (e) {
        sendResponse({ ok: false, active: enable, error: e.message });
      }
      return;
    }

    if (msg.action === 'clearHistory') {
      const baseUrl = await findSceneGifBaseUrl();
      if (baseUrl) {
        try {
          await fetchWithTimeout(`${baseUrl}/api/extension/clear-history`, { method: 'POST' }, 1500);
        } catch (_) {}
      }
      sendResponse({ ok: true });
      return;
    }

    if (msg.action === 'getStatus') {
      const baseUrl = await findSceneGifBaseUrl();
      if (!baseUrl) {
        sendResponse({ ok: false, items: [] });
        return;
      }
      try {
        const r = await fetchWithTimeout(`${baseUrl}/api/extension/status`, {}, 1500);
        const d = await r.json();
        sendResponse({ ok: true, items: d.items || [] });
      } catch (_) {
        sendResponse({ ok: false, items: [] });
      }
      return;
    }

    sendResponse({ ok: false });
  })();
  return true;
});
