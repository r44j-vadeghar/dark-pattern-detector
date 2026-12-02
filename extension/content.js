(() => {
  if (globalThis.__darkPatternDetector) return;

  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG', 'TEMPLATE', 'IFRAME', 'HEAD']);
  const TIMER = /\b(\d{1,2})\s*:\s*(\d{2})(?:\s*:\s*(\d{2}))?\b/;
  const DECLINE = /^\s*(no\b|not now|maybe later|skip|decline|i don't|i do not|i'd rather|i prefer)/i;
  const CHECKOUT = /\b(checkout|order summary|place order|proceed to pay(ment)?|your cart|shopping cart|basket)\b/i;
  const GUEST = /\b(guest|continue without (an )?account|skip sign ?up)\b/i;
  const landmarkText = () =>
    [...document.querySelectorAll('h1, h2, h3, button, [role="button"], input[type="submit"]')]
      .map((el) => el.innerText || el.value || '')
      .join(' ')
      .slice(0, 5000);
  const MIN_TEXT = 3;
  const MAX_TEXT = 200;
  const MAX_CANDIDATES = 1500;
  const CATEGORY_NAMES = {
    fake_urgency: 'Fake urgency',
    scarcity: 'Scarcity',
    confirmshaming: 'Confirmshaming',
    hidden_costs: 'Hidden costs',
    forced_action: 'Forced action',
  };

  let nextRef = 0;
  let overlay = null;
  let current = [];

  const isVisible = (el) => {
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  const ownText = (el) => (el.innerText || el.value || '').replace(/\s+/g, ' ').trim();

  const refFor = (el) => {
    if (!el.dataset.dpdRef) el.dataset.dpdRef = `dp-${nextRef++}`;
    return el.dataset.dpdRef;
  };

  const cssPath = (el) => {
    const parts = [];
    for (let node = el; node && node.nodeType === 1 && node !== document.body; node = node.parentElement) {
      const siblings = node.parentElement ? [...node.parentElement.children] : [];
      parts.unshift(`${node.tagName.toLowerCase()}:nth-child(${siblings.indexOf(node) + 1})`);
    }
    return parts.join('>');
  };

  const secondsLeft = (text) => {
    const match = TIMER.exec(text);
    if (!match) return null;
    const [, a, b, c] = match;
    return c === undefined ? Number(a) * 60 + Number(b) : Number(a) * 3600 + Number(b) * 60 + Number(c);
  };

  const collectElements = () => {
    const found = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT, {
      acceptNode: (node) => (SKIP_TAGS.has(node.tagName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    for (let node = walker.currentNode; node && found.length < MAX_CANDIDATES; node = walker.nextNode()) {
      if (!(node instanceof HTMLElement) || node.closest('#dpd-overlay-host')) continue;
      const text = ownText(node);
      if (text.length < MIN_TEXT || text.length > MAX_TEXT) continue;
      const childHoldsText = [...node.children].some((child) => ownText(child) === text);
      if (childHoldsText || !isVisible(node)) continue;
      found.push({ el: node, text });
    }
    return found;
  };

  const checkTimers = async (items) => {
    const timers = items.filter((item) => TIMER.test(item.text));
    if (timers.length === 0) return new Map();
    await new Promise((resolve) => setTimeout(resolve, 1200));
    const key = `${location.origin}${location.pathname}`;
    const stored = (await chrome.storage.local.get('dpdTimers')).dpdTimers ?? {};
    const page = stored[key] ?? {};
    const now = Date.now();
    const result = new Map();
    for (const item of timers) {
      const later = ownText(item.el);
      const ticking = later !== item.text;
      const left = secondsLeft(later);
      const path = cssPath(item.el);
      let resetsOnReload = false;
      if (ticking && left !== null) {
        const deadline = now + left * 1000;
        const firstDeadline = page[path];
        if (firstDeadline !== undefined && deadline - firstDeadline > 3000) resetsOnReload = true;
        if (firstDeadline === undefined) page[path] = deadline;
      }
      result.set(item.el, { ticking, resets_on_reload: resetsOnReload, text: later });
    }
    stored[key] = page;
    await chrome.storage.local.set({ dpdTimers: stored });
    return result;
  };

  const collect = async () => {
    clearHighlights();
    const items = collectElements();
    const timers = await checkTimers(items);
    const bodyText = document.body.innerText;
    const page = {
      is_checkout: CHECKOUT.test(`${document.title} ${location.pathname} ${landmarkText()}`),
      has_password_field: Boolean(document.querySelector('input[type="password"]')),
      has_guest_option: GUEST.test(bodyText),
    };
    const candidateEls = new Set(items.map((item) => item.el));
    const parentRef = (el) => {
      for (let node = el.parentElement; node && node !== document.documentElement; node = node.parentElement) {
        if (candidateEls.has(node)) return refFor(node);
      }
      return null;
    };
    const candidates = items.map(({ el, text }) => {
      const timer = timers.get(el);
      const clickable = el.matches('a, button, [role="button"], input[type="button"], input[type="submit"]');
      return {
        ref: refFor(el),
        parent: parentRef(el),
        text: timer?.text ?? text,
        tag: el.tagName.toLowerCase(),
        features: {
          ticking: timer?.ticking ?? false,
          resets_on_reload: timer?.resets_on_reload ?? false,
          is_decline: clickable && DECLINE.test(text),
        },
      };
    });
    return { url: location.href, title: document.title, page, candidates };
  };

  const ensureOverlay = () => {
    if (overlay) return overlay;
    const host = document.createElement('div');
    host.id = 'dpd-overlay-host';
    host.style.cssText = 'position:absolute;top:0;left:0;width:0;height:0;z-index:2147483646;';
    document.documentElement.appendChild(host);
    const root = host.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>
      .badge{position:absolute;font:600 11px/1 system-ui,-apple-system,sans-serif;color:#fff;background:var(--c,#cf222e);
        border:0;border-radius:6px;padding:4px 7px;cursor:pointer;white-space:nowrap;
        box-shadow:0 0 0 1px rgba(255,255,255,.9),0 1px 2px rgba(0,0,0,.12)}
      .badge:focus-visible{outline:2px solid #0969da;outline-offset:2px}
      .badge[data-category="fake_urgency"]{--c:#cf222e}
      .badge[data-category="scarcity"]{--c:#bc4c00}
      .badge[data-category="confirmshaming"]{--c:#8250df}
      .badge[data-category="hidden_costs"]{--c:#0969da}
      .badge[data-category="forced_action"]{--c:#1a7f37}
      .tip{position:absolute;width:280px;background:#1f2328;color:#f6f8fa;border-radius:8px;padding:10px 12px;
        font:13px/1.45 system-ui,-apple-system,sans-serif;
        box-shadow:0 0 0 1px rgba(0,0,0,.08),0 8px 24px rgba(0,0,0,.18);animation:in 180ms cubic-bezier(.22,1,.36,1)}
      .tip header{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px}
      .tip header b{font-weight:600}
      .tip header span{font:500 12px/1 ui-monospace,'SF Mono',Menlo,monospace;color:#b7bdc8}
      .tip ul{margin:4px 0 8px;padding-left:16px}
      .tip small{color:#b7bdc8}
      @keyframes in{from{opacity:0;transform:translateY(-2px)}}
      @media (prefers-reduced-motion:reduce){.tip{animation:none}}
    </style><div class="layer"></div>`;
    overlay = { host, layer: root.querySelector('.layer'), tip: null };
    return overlay;
  };

  const closeTip = () => {
    overlay?.tip?.remove();
    if (overlay) overlay.tip = null;
  };

  const openTip = (detection, badge) => {
    closeTip();
    const tip = document.createElement('div');
    tip.className = 'tip';
    const title = document.createElement('header');
    const name = document.createElement('b');
    name.textContent = CATEGORY_NAMES[detection.category];
    const confidence = document.createElement('span');
    confidence.textContent = `${Math.round(detection.confidence * 100)}% sure`;
    title.append(name, confidence);
    const list = document.createElement('ul');
    for (const reason of detection.reasons) {
      const li = document.createElement('li');
      li.textContent = reason;
      list.appendChild(li);
    }
    const hint = document.createElement('small');
    hint.textContent = 'Right or wrong? Say so in the extension.';
    tip.append(title, list, hint);
    const fixed = badge.style.position === 'fixed';
    const maxLeft = document.documentElement.clientWidth - 316 + (fixed ? 0 : scrollX);
    tip.style.position = fixed ? 'fixed' : 'absolute';
    tip.style.top = `${parseFloat(badge.style.top) + badge.offsetHeight + 6}px`;
    tip.style.left = `${Math.max(Math.min(parseFloat(badge.style.left), maxLeft), 4)}px`;
    overlay.layer.appendChild(tip);
    overlay.tip = tip;
  };

  const isFixed = (el) => {
    for (let node = el; node && node !== document.documentElement; node = node.parentElement) {
      if (getComputedStyle(node).position === 'fixed') return true;
    }
    return false;
  };

  const placeBadges = () => {
    if (!overlay) return;
    const pageWidth = document.documentElement.clientWidth;
    for (const badge of overlay.layer.querySelectorAll('.badge')) {
      const el = document.querySelector(`[data-dpd-ref="${badge.dataset.ref}"]`);
      if (!el) continue;
      const rect = el.getBoundingClientRect();
      const fixed = isFixed(el);
      const offsetX = fixed ? 0 : scrollX;
      const offsetY = fixed ? 0 : scrollY;
      const width = badge.offsetWidth;
      const height = badge.offsetHeight;
      const inline = getComputedStyle(el).display.startsWith('inline');
      const fitsRight = inline && rect.right + 8 + width <= pageWidth - 4;
      badge.style.position = fixed ? 'fixed' : 'absolute';
      if (fitsRight) {
        badge.style.left = `${rect.right + 8 + offsetX}px`;
        badge.style.top = `${rect.top + (rect.height - height) / 2 + offsetY}px`;
      } else {
        badge.style.left = `${Math.max(rect.right - width - 4, 4) + offsetX}px`;
        badge.style.top = `${rect.top - height + 2 + offsetY}px`;
      }
    }
  };

  const highlight = (detections) => {
    clearHighlights();
    current = detections;
    const { layer } = ensureOverlay();
    for (const detection of detections) {
      const el = document.querySelector(`[data-dpd-ref="${detection.ref}"]`);
      if (!el) continue;
      el.classList.add('dpd-flagged');
      el.dataset.dpdCategory = detection.category;
      const badge = document.createElement('button');
      badge.className = 'badge';
      badge.dataset.ref = detection.ref;
      badge.dataset.category = detection.category;
      badge.textContent = CATEGORY_NAMES[detection.category];
      badge.title = 'Why was this flagged?';
      badge.addEventListener('click', (event) => {
        event.stopPropagation();
        openTip(detection, badge);
      });
      layer.appendChild(badge);
    }
    placeBadges();
  };

  function clearHighlights() {
    for (const el of document.querySelectorAll('.dpd-flagged')) {
      el.classList.remove('dpd-flagged', 'dpd-focus');
      delete el.dataset.dpdCategory;
    }
    if (overlay) overlay.layer.replaceChildren();
    if (overlay) overlay.tip = null;
    current = [];
  }

  const focus = (ref) => {
    const el = document.querySelector(`[data-dpd-ref="${ref}"]`);
    if (!el) return false;
    for (const other of document.querySelectorAll('.dpd-focus')) other.classList.remove('dpd-focus');
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    el.classList.add('dpd-focus');
    const detection = current.find((item) => item.ref === ref);
    const badge = overlay?.layer.querySelector(`.badge[data-ref="${ref}"]`);
    if (detection && badge) setTimeout(() => openTip(detection, badge), 400);
    return true;
  };

  const selection = () => (getSelection()?.toString() ?? '').replace(/\s+/g, ' ').trim().slice(0, 300);

  addEventListener('resize', placeBadges);
  document.addEventListener('click', closeTip);

  chrome.runtime.onMessage.addListener((message, _sender, reply) => {
    if (message.type === 'dpd:collect') {
      collect().then(reply);
      return true;
    }
    if (message.type === 'dpd:highlight') reply(highlight(message.detections));
    if (message.type === 'dpd:focus') reply(focus(message.ref));
    if (message.type === 'dpd:clear') reply(clearHighlights());
    if (message.type === 'dpd:selection') reply(selection());
    return false;
  });

  globalThis.__darkPatternDetector = true;
})();
