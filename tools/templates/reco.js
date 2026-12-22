// 為你推薦：依你的操作推算喜好。一般網頁只存在瀏覽器（localStorage），不會上傳；
// 在 Claude 預覽頁（artifact）裡另外存一份到你的 Claude 帳號（只有你讀得到），換裝置也接得上。
// 訊號：♡ 收藏 +5、✕ 沒興趣 −6、點官網／原文 +2、放大看圖 +1、搜尋關鍵字 +1.5、點分類 +0.7；30 天半衰期。
(() => {
  // 好市多（本週優惠、新品、黑五）與 UNIQLO 的喜好分開存，互不影響推薦
  const UQ = /uniqlo\.html$/.test(location.pathname) || !!document.querySelector('main .card.uq');
  const BASE_KEY = 'dealsnote.prefs.v1', KEY = UQ ? 'dealsnote.prefs.uniqlo.v1' : BASE_KEY;
  const CLOUD_DOC = UQ ? 'prefs-uniqlo' : 'prefs';
  const HALF_LIFE_DAYS = 30, MAX_EVENTS = 400;
  const W = { like: 5, dislike: -6, click: 2, zoom: 1, search: 1.5, chip: 0.7 };
  const STOP = new Set(['公克', '公斤', '毫升', '公升', '入組', '件組', '組合', '包裝', '規格', '長袖', '短袖', 'the', 'and', 'with', 'pack']);
  const cards = [...document.querySelectorAll('main .card')];
  if (!cards.length) return;

  let store = { events: [], liked: {}, disliked: {} };
  try { store = Object.assign(store, JSON.parse(localStorage.getItem(KEY) || '{}')); } catch (e) { /* 無痕模式等：當成沒有紀錄 */ }
  // 以前兩邊共用一份：第一次開 UNIQLO 頁時，把屬於這頁商品的紀錄搬過來，並從好市多那份移除
  function splitFrom(shared, ids) {
    const mine = { events: [], liked: {}, disliked: {} };
    if (!shared) return [mine, null];
    const rest = Object.assign({}, shared, { events: [], liked: Object.assign({}, shared.liked), disliked: Object.assign({}, shared.disliked) });
    for (const ev of shared.events || []) (ev.id && ids.has(ev.id) ? mine.events : rest.events).push(ev);
    for (const m of ['liked', 'disliked']) for (const id of Object.keys(shared[m] || {})) if (ids.has(id)) { mine[m][id] = shared[m][id]; delete rest[m][id]; }
    return [mine, rest];
  }
  let cloudPush = null, cloudOn = false;
  const saveLocal = () => { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) { /* 存不了就只在這次瀏覽有效 */ } };
  const save = () => { store.savedAt = Date.now(); saveLocal(); if (cloudPush) cloudPush(); };

  function tokens(text) {
    const out = new Set();
    const t = (text || '').toLowerCase().replace(/\d+(\.\d+)?/g, ' ');
    (t.match(/[a-z][a-z'’&-]{1,}/g) || []).forEach(w => { if (!STOP.has(w)) out.add(w); });
    (t.match(/[一-鿿]+/g) || []).forEach(run => {
      if (run.length === 1) return;
      for (let i = 0; i < run.length - 1; i++) { const b = run.slice(i, i + 2); if (!STOP.has(b)) out.add(b); }
    });
    return [...out];
  }
  function info(card) {
    const sec = card.closest('section.cat');
    const h2 = sec && sec.querySelector('h2');
    const cat = h2 ? h2.firstChild.textContent.trim() : '';
    const name = (card.querySelector('.name') || {}).textContent || '';
    const priceEl = card.querySelector('.tag .now, .summary-line .from');
    const price = priceEl ? parseInt(priceEl.textContent.replace(/[^\d]/g, ''), 10) || null : null;
    const z = card.querySelector('.zhe b');
    let zhe = z ? parseInt(z.textContent, 10) : null;
    if (zhe && zhe < 10) zhe *= 10;
    const img = card.querySelector('.pic img');
    if (!card.id) card.id = 'q-' + (card.dataset.q || name).slice(0, 60).replace(/\s+/g, '-');
    const id = card.dataset.key || (card.dataset.key = card.id + ':' + (card.dataset.ch || ''));  // 同貨號可能同時有線上與賣場卡片
    return { id, anchor: card.id, cat, name, price, zhe, img: img ? img.getAttribute('src') : '', page: location.pathname.split('/').pop() || 'index.html' };
  }
  cards.forEach(info);
  const pageIds = new Set(cards.map(c => c.dataset.key));
  if (UQ) try {
    if (!localStorage.getItem(KEY) && localStorage.getItem(BASE_KEY)) {
      const [mine, rest] = splitFrom(JSON.parse(localStorage.getItem(BASE_KEY)), pageIds);
      if (mine.events.length || Object.keys(mine.liked).length || Object.keys(mine.disliked).length) {
        store = mine; store.savedAt = Date.now();
        localStorage.setItem(KEY, JSON.stringify(store));
        rest.savedAt = Date.now(); localStorage.setItem(BASE_KEY, JSON.stringify(rest));
      }
    }
  } catch (e) { /* 搬不了就從空白開始 */ }

  function record(k, card, extra) {
    const ev = Object.assign({ k, t: Date.now() }, extra || {});
    if (card) { const i = info(card); Object.assign(ev, { id: i.id, cat: i.cat, name: i.name, price: i.price }); }
    store.events.push(ev);
    if (store.events.length > MAX_EVENTS) store.events = store.events.slice(-MAX_EVENTS);
    save();
  }

  function profile() {
    const cat = {}, tok = {}, prices = [];
    let n = 0;
    const now = Date.now();
    for (const ev of store.events) {
      const decay = Math.pow(0.5, (now - ev.t) / 864e5 / HALF_LIFE_DAYS);
      const w = (W[ev.k] || 0) * decay;
      if (w > 0) n++;
      if (ev.cat) cat[ev.cat] = (cat[ev.cat] || 0) + (ev.k === 'search' ? 0 : w);
      const src = ev.k === 'search' ? ev.q : ev.name;
      if (ev.k !== 'chip') tokens(src).forEach(t => { tok[t] = (tok[t] || 0) + w; });
      if (w > 0 && ev.price) prices.push(ev.price);
    }
    prices.sort((a, b) => a - b);
    return { cat, tok, n, price: prices.length ? prices[prices.length >> 1] : null };
  }

  function score(i, p) {
    const maxCat = Math.max(1, ...Object.values(p.cat));
    const maxTok = Math.max(1, ...Object.values(p.tok));
    const c = (p.cat[i.cat] || 0) / maxCat * 3;
    let best = null, tsum = 0;
    for (const t of tokens(i.name)) {
      const w = p.tok[t] || 0;
      tsum += w;
      if (w > 0 && (!best || w > best[1])) best = [t, w];
    }
    const t = Math.max(-2, Math.min(1, tsum / (maxTok * 2))) * 4;
    const deal = i.zhe ? (100 - i.zhe) / 100 : 0;
    const pr = p.price && i.price ? (i.price >= p.price / 2.5 && i.price <= p.price * 2.5 ? 0.4 : -0.2) : 0;
    const why = best && best[1] * 4 / (maxTok * 2) > c / 2 ? `你常看「${best[0]}」` : (c > 0 ? `你常看${i.cat}` : '');
    return { s: c + t + deal + pr, rel: c + t, why };
  }

  // ---- 介面 ----
  const strip = document.createElement('section');
  strip.className = 'reco wrap';
  strip.setAttribute('aria-label', '為你推薦');
  const toolbar = document.querySelector('.toolbar');
  toolbar.parentNode.insertBefore(strip, toolbar);

  const row = toolbar.querySelector('.row');
  const likedBox = document.createElement('label');
  likedBox.className = 'check';
  likedBox.innerHTML = '<input id="likedonly" type="checkbox">只看收藏 <b class="liked-n"></b>';
  row.insertBefore(likedBox, row.querySelector('#result'));
  likedBox.querySelector('input').addEventListener('change', () => window.dealsApply && window.dealsApply());

  cards.forEach(card => {
    const pic = card.querySelector('.pic');
    if (!pic) return;
    const box = document.createElement('div');
    box.className = 'fav';
    box.innerHTML = '<button type="button" class="like" aria-pressed="false" aria-label="收藏，之後推薦類似商品" title="收藏">♡</button>'
      + '<button type="button" class="nope" aria-pressed="false" aria-label="沒興趣，少推薦這類" title="沒興趣">✕</button>';
    pic.appendChild(box);
  });

  function paintCard(card) {
    const id = card.dataset.key, like = !!store.liked[id], nope = !!store.disliked[id];
    card.dataset.liked = like ? '1' : '0';
    card.classList.toggle('noped', nope);
    const b = card.querySelector('.fav .like'), x = card.querySelector('.fav .nope');
    if (b) { b.textContent = like ? '♥' : '♡'; b.setAttribute('aria-pressed', String(like)); }
    if (x) x.setAttribute('aria-pressed', String(nope));
  }

  function esc(s) { return String(s).replace(/[&<>"]/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch])); }

  function render() {
    cards.forEach(paintCard);
    const nLiked = cards.filter(c => store.liked[c.dataset.key]).length;
    likedBox.querySelector('.liked-n').textContent = nLiked ? `(${nLiked})` : '';
    const p = profile();
    if (p.n < 1) {
      strip.innerHTML = '<div class="reco-head"><h2 class="strip-title">為你推薦</h2></div>'
        + '<p class="reco-hint">在喜歡的商品按 <b>♡</b>、不喜歡的按 <b>✕</b>，或直接點進官網、放大看圖、搜尋，'
        + '這裡就會依你的習慣推算你可能有興趣的商品（' + (UQ ? 'UNIQLO 與好市多的喜好分開計算' : '好市多與 UNIQLO 的喜好分開計算') + '）。'
        + (cloudOn ? '喜好會存在你的 Claude 帳號，只有你看得到，換裝置也接得上。</p>' : '喜好只存在這台裝置的瀏覽器，不會上傳。</p>');
      return;
    }
    const scored = cards.filter(c => !store.liked[c.dataset.key] && !store.disliked[c.dataset.key] && !c.classList.contains('out'))
      .map(c => { const i = info(c); return Object.assign(i, score(i, p)); })
      .filter(x => x.rel > 0.8 && x.s > 1).sort((a, b) => b.s - a.s);
    const seen = new Set(), top = [];
    for (const x of scored) {
      const key = x.name.replace(/\s*\d.*$/, '').slice(0, 10);
      if (seen.has(key)) continue;
      seen.add(key); top.push(x);
      if (top.length === 12) break;
    }
    const cats = Object.entries(p.cat).filter(([, w]) => w > 0).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([c]) => c);
    const head = '<div class="reco-head"><h2 class="strip-title">為你推薦</h2>'
      + (cats.length ? `<p class="reco-why">依你的喜好：${cats.map(esc).join('、')}</p>` : '')
      + '<button type="button" class="reco-reset">清除喜好紀錄</button></div>';
    strip.innerHTML = head + (top.length
      ? '<div class="hots reco-list" tabindex="0">' + top.map(x =>
        `<a class="hot" href="#${esc(x.anchor)}"><img src="${esc(x.img)}" alt="" loading="lazy">`
        + (x.zhe ? `<span class="hot-zhe num">${x.zhe}<small>折</small></span>` : '')
        + `<span class="hot-name">${esc(x.name)}</span>`
        + `<span class="hot-price num">${x.price ? 'NT$' + x.price.toLocaleString() : ''}</span>`
        + (x.why ? `<span class="hot-why">${esc(x.why)}</span>` : '') + '</a>').join('') + '</div>'
      : '<p class="reco-hint">這一頁目前沒有跟你喜好相近的商品，換到其他分頁看看。</p>');
  }

  // ---- 收集訊號 ----
  document.addEventListener('click', ev => {
    const t = ev.target instanceof Element ? ev.target : null;
    if (!t) return;
    if (t.closest('.reco-reset')) {
      if (confirm((cloudOn ? '清除你在' : '清除這台裝置上') + (UQ ? ' UNIQLO ' : '好市多') + '的收藏與喜好紀錄？' + (cloudOn ? '（所有裝置都會一起清除）' : ''))) { store = { events: [], liked: {}, disliked: {} }; save(); render(); window.dealsApply && window.dealsApply(); }
      return;
    }
    const card = t.closest('main .card');
    if (!card) return;
    const btn = t.closest('.fav button');
    if (btn) {
      ev.preventDefault(); ev.stopPropagation();
      const id = card.dataset.key, isLike = btn.classList.contains('like');
      const map = isLike ? store.liked : store.disliked, other = isLike ? store.disliked : store.liked;
      if (map[id]) { delete map[id]; store.events = store.events.filter(e => !(e.id === id && e.k === (isLike ? 'like' : 'dislike'))); }
      else { map[id] = Date.now(); delete other[id]; record(isLike ? 'like' : 'dislike', card); }
      save(); render();
      return;
    }
    if (t.closest('img[data-full]')) record('zoom', card);
    else if (t.closest('a[target="_blank"]')) record('click', card);
  }, true);
  document.addEventListener('click', ev => {
    const a = ev.target instanceof Element ? ev.target.closest('.chips a') : null;
    if (!a) return;
    const sec = document.querySelector(a.getAttribute('href'));
    const h2 = sec && sec.querySelector('h2');
    if (h2) { record('chip', null, { cat: h2.firstChild.textContent.trim() }); render(); }
  });
  const q = document.querySelector('#q');
  if (q) q.addEventListener('change', () => {
    const v = q.value.trim();
    if (v.length >= 2 && !/^#?\d+$/.test(v)) { record('search', null, { q: v }); render(); }
  });

  render();

  // ---- Claude 預覽頁：喜好同步到你的帳號（data/users/<你的 id>/prefs，只有你讀寫得到） ----
  if (window.claude && typeof window.claude.use === 'function') (async () => {
    try {
      const [db, user] = await Promise.all([window.claude.use('db'), window.claude.use('user')]);
      if (!db || !user) return;
      const uid = await user.id();
      if (!uid) return;
      const ref = db.doc('data/users/' + uid + '/' + CLOUD_DOC);
      let busy = false, again = false, timer = null;
      const push = async () => {
        if (busy) { again = true; return; }
        busy = true;
        try { await ref.set({ json: JSON.stringify(store), savedAt: store.savedAt || Date.now() }); } catch (e) { /* 下次存檔再試 */ }
        busy = false;
        if (again) { again = false; push(); }
      };
      const snap = await ref.get();
      if (snap.metadata && snap.metadata.fromCache) return;  // 讀不到最新的雲端資料就先不動，避免蓋掉
      let remote = snap.exists ? JSON.parse(snap.data().json || '{}') : null;
      if (UQ && !remote) {  // 雲端也一樣：第一次把共用那份裡屬於 UNIQLO 的紀錄搬過來
        const baseRef = db.doc('data/users/' + uid + '/prefs');
        const bs = await baseRef.get();
        if (bs.exists && !(bs.metadata && bs.metadata.fromCache)) {
          const [mine, rest] = splitFrom(JSON.parse(bs.data().json || '{}'), pageIds);
          if (mine.events.length || Object.keys(mine.liked).length || Object.keys(mine.disliked).length) {
            mine.savedAt = Date.now(); remote = mine;
            await ref.set({ json: JSON.stringify(mine), savedAt: mine.savedAt });
            rest.savedAt = Date.now();
            await baseRef.set({ json: JSON.stringify(rest), savedAt: rest.savedAt });
          }
        }
      }
      cloudOn = true;
      cloudPush = () => { clearTimeout(timer); timer = setTimeout(push, 1500); };
      if (remote && (remote.savedAt || 0) > (store.savedAt || 0)) {
        store = Object.assign({ events: [], liked: {}, disliked: {} }, remote);
        saveLocal();
        window.dealsApply && window.dealsApply();
      } else if (remote ? (store.savedAt || 0) > (remote.savedAt || 0) : (store.events.length || Object.keys(store.liked).length || Object.keys(store.disliked).length)) {
        push();
      }
      render();
    } catch (e) { /* 雲端不可用時只用這台裝置的紀錄 */ }
  })();
})();
