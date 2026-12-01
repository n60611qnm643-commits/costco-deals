// 用 Chromium 開啟今購文章，輸出正文節點（圖片＋圖說）JSON，並另存整篇 PDF。
// 用法：node tools/daybuy_render.js <文章網址> <輸出.json> [輸出.pdf]
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const [url, out, pdf] = process.argv.slice(2);
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1280, height: 1600 },
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36' });
  await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
  await p.waitForTimeout(6000);
  const info = await p.evaluate(() => {
    const cands = [...document.querySelectorAll('div,article,section,main')]
      .filter(e => e.innerText && /優惠目擊情報-|原價[:：]/.test(e.innerText));
    cands.sort((a, b) => a.innerText.length - b.innerText.length);
    const c = cands.find(e => /原價[:：]/.test(e.innerText)) || cands[0] || document.body;
    const nodes = [];
    const w = document.createTreeWalker(c, NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = w.nextNode())) {
      if (n.tagName === 'IMG') {
        if ((n.className || '').includes('emoji')) continue;
        nodes.push({ img: n.getAttribute('data-src') || n.getAttribute('src'), w: +n.getAttribute('width') || null, h: +n.getAttribute('height') || null });
      } else if (/^(P|H[1-6]|FIGCAPTION|LI)$/.test(n.tagName)) {
        const t = n.innerText.trim();
        if (t) nodes.push({ text: t });
      }
    }
    return { url: location.href, title: document.title, nodes };
  });
  fs.writeFileSync(out, JSON.stringify(info, null, 1));
  if (pdf) {
    // 讓所有延遲載入圖片先載完再列印
    await p.evaluate(async () => {
      for (const img of document.images) { img.loading = 'eager'; }
      for (let y = 0; y < document.body.scrollHeight; y += 1500) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); }
    }).catch(() => {});
    await p.waitForTimeout(3000);
    await p.pdf({ path: pdf, printBackground: true, format: 'A4' }).catch(e => console.error('pdf failed:', e.message));
  }
  await b.close();
})();
