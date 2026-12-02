const API = 'http://localhost:8000';
const CATEGORIES = {
  fake_urgency: 'Fake urgency',
  scarcity: 'Scarcity',
  confirmshaming: 'Confirmshaming',
  hidden_costs: 'Hidden costs',
  forced_action: 'Forced action',
};

const $ = (id) => document.getElementById(id);
const state = { tab: null, clientId: null, result: null, sent: {} };

class ServerError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;

const showMessage = (title, body, isError = false) => {
  const box = $('message');
  box.hidden = false;
  box.classList.toggle('error', isError);
  const heading = document.createElement('strong');
  heading.textContent = title;
  box.replaceChildren(heading, body);
};

const clearMessage = () => {
  $('message').hidden = true;
};

const setBusy = (label) => {
  $('scan').disabled = Boolean(label);
  $('scan').classList.toggle('busy', Boolean(label));
  $('scan-label').textContent = label || (state.result ? 'Scan again' : 'Scan this page');
};

const api = async (path, options = {}) => {
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers ?? {}) },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : `The server answered ${response.status}`;
    throw new ServerError(detail, response.status);
  }
  return body;
};

const unreachable = (error) => error instanceof TypeError;

const targetTab = async () => {
  const fromQuery = Number(new URLSearchParams(location.search).get('tab'));
  if (fromQuery) return chrome.tabs.get(fromQuery);
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
};

const clientId = async () => {
  const { dpdClientId } = await chrome.storage.local.get('dpdClientId');
  if (dpdClientId) return dpdClientId;
  const id = crypto.randomUUID();
  await chrome.storage.local.set({ dpdClientId: id });
  return id;
};

const injectContentScript = async () => {
  await chrome.scripting.insertCSS({ target: { tabId: state.tab.id }, files: ['content.css'] });
  await chrome.scripting.executeScript({ target: { tabId: state.tab.id }, files: ['content.js'] });
};

const sendToPage = (message) => chrome.tabs.sendMessage(state.tab.id, message);

const sessionKey = () => `dpdScan:${state.tab.id}`;

const saveSession = () =>
  chrome.storage.session.set({ [sessionKey()]: { url: state.tab.url, result: state.result, sent: state.sent } });

const hostOf = (url) => {
  try {
    return new URL(url).hostname;
  } catch {
    return '';
  }
};

const riskFor = (detections) => {
  const strong = detections.filter((item) => item.confidence >= 0.7).length;
  if (strong >= 3 || detections.length >= 5) return ['high', 'High risk'];
  if (detections.length >= 1) return ['medium', 'Some risk'];
  return ['low', 'Looks clean'];
};

const renderSummary = (result, history) => {
  const { detections, summary } = result;
  $('summary').hidden = false;
  $('total').textContent = `${detections.length} found on this page`;
  const [level, label] = riskFor(detections);
  $('risk').className = `risk ${level}`;
  $('risk').textContent = label;
  $('counts').replaceChildren(
    ...Object.entries(CATEGORIES).map(([key, name]) => {
      const count = summary[key] ?? 0;
      const li = document.createElement('li');
      li.dataset.category = key;
      li.className = count ? '' : 'zero';
      const dot = document.createElement('span');
      dot.className = 'dot';
      const nameEl = document.createElement('span');
      nameEl.textContent = name;
      const countEl = document.createElement('strong');
      countEl.textContent = String(count);
      li.append(dot, nameEl, countEl);
      return li;
    }),
  );
  $('history').hidden = !history;
  if (history) {
    $('history').textContent = `${plural(history.scans, 'scan')} of ${history.host} so far, ${plural(
      history.feedback_count,
      'report',
    )} sent`;
  }
};

const categoryOptions = (select, exclude) => {
  select.replaceChildren(
    ...Object.entries(CATEGORIES)
      .filter(([key]) => key !== exclude)
      .map(([key, name]) => new Option(name, key)),
  );
};

const showSent = (item, kind, text, isError = false) => {
  for (const button of item.querySelectorAll('.feedback button')) {
    button.disabled = !isError;
    button.setAttribute('aria-pressed', String(!isError && button.dataset.kind === kind));
  }
  item.querySelector('.recategorise').hidden = true;
  const sent = item.querySelector('.sent');
  sent.hidden = false;
  sent.textContent = text;
  sent.classList.toggle('error', isError);
};

const sendFeedback = async (item, detection, kind, suggested) => {
  for (const button of item.querySelectorAll('.feedback button, .send-category')) button.disabled = true;
  try {
    await api('/api/feedback', {
      method: 'POST',
      body: JSON.stringify({
        kind,
        client_id: state.clientId,
        url: state.tab.url,
        text: detection.text.slice(0, 300),
        detection_id: detection.id,
        scan_id: state.result.scan_id,
        suggested_category: suggested ?? null,
      }),
    });
    state.sent[detection.id] = kind;
    await saveSession();
    showSent(item, kind, 'Sent for review');
  } catch (error) {
    if (error instanceof ServerError && error.status === 409) {
      state.sent[detection.id] = kind;
      await saveSession();
      showSent(item, kind, 'Already sent from this browser');
      return;
    }
    item.querySelector('.send-category').disabled = false;
    showSent(
      item,
      kind,
      unreachable(error) ? 'Not sent: the server is not answering. Try again.' : `Not sent: ${error.message}`,
      true,
    );
  }
};

const renderDetections = (detections) => {
  $('findings').hidden = detections.length === 0;
  const template = $('detection-template');
  $('results').replaceChildren(
    ...detections.map((detection) => {
      const item = template.content.firstElementChild.cloneNode(true);
      item.dataset.category = detection.category;
      item.querySelector('.cat-name').textContent = CATEGORIES[detection.category];
      item.querySelector('.conf').textContent = `${Math.round(detection.confidence * 100)}%`;
      item.querySelector('.text').textContent = `“${detection.text}”`;
      item.querySelector('.reasons').replaceChildren(
        ...detection.reasons.map((reason) => {
          const li = document.createElement('li');
          li.textContent = reason;
          return li;
        }),
      );
      item
        .querySelector('.jump')
        .addEventListener('click', () => sendToPage({ type: 'dpd:focus', ref: detection.ref }).catch(() => {}));
      const select = item.querySelector('.recategorise select');
      categoryOptions(select, detection.category);
      for (const button of item.querySelectorAll('.feedback button')) {
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => {
          if (button.dataset.kind === 'wrong_category') {
            item.querySelector('.recategorise').hidden = false;
            select.focus();
            return;
          }
          sendFeedback(item, detection, button.dataset.kind);
        });
      }
      item
        .querySelector('.send-category')
        .addEventListener('click', () => sendFeedback(item, detection, 'wrong_category', select.value));
      if (state.sent[detection.id]) showSent(item, state.sent[detection.id], 'Sent for review');
      return item;
    }),
  );
};

const siteHistory = async (host) => {
  try {
    return await api(`/api/sites/${encodeURIComponent(host)}/summary`);
  } catch {
    return null;
  }
};

const render = async () => {
  if (!state.result) return;
  renderSummary(state.result, await siteHistory(state.result.host));
  renderDetections(state.result.detections);
  $('model').hidden = false;
  $('model').textContent = `Model v${state.result.model_version}`;
  if (state.result.detections.length === 0) {
    showMessage('Nothing suspicious found', document.createTextNode('Spot one it missed? Report it below.'));
  }
};

const scan = async () => {
  clearMessage();
  setBusy('Reading page');
  try {
    await injectContentScript();
  } catch {
    setBusy('');
    showMessage(
      'Chrome doesn’t let extensions read this page',
      document.createTextNode(
        'This includes chrome:// pages and the Chrome Web Store. Open a normal website and scan again.',
      ),
      true,
    );
    return;
  }
  try {
    const page = await sendToPage({ type: 'dpd:collect' });
    setBusy(`Checking ${plural(page.candidates.length, 'text')}`);
    state.result = await api('/api/scans', {
      method: 'POST',
      body: JSON.stringify({ ...page, client_id: state.clientId }),
    });
    state.sent = {};
    await sendToPage({ type: 'dpd:highlight', detections: state.result.detections });
    await saveSession();
    setBusy('');
    await render();
  } catch (error) {
    setBusy('');
    if (unreachable(error)) {
      showMessage(
        'Can’t reach the detector server',
        document.createTextNode(
          `Nothing was sent. Start the backend (README, step 1) so it answers at ${API}, then scan again.`,
        ),
        true,
      );
      return;
    }
    showMessage(
      'The scan didn’t go through',
      document.createTextNode(`${error.message}. Nothing was saved. Scan again.`),
      true,
    );
  }
};

const setMissedStatus = (text, isError = false) => {
  $('missed-status').textContent = text;
  $('missed-status').classList.toggle('error', isError);
};

const useSelection = async () => {
  try {
    await injectContentScript();
    const text = await sendToPage({ type: 'dpd:selection' });
    $('missed-text').value = text;
    setMissedStatus(text ? '' : 'Nothing is selected on the page.', !text);
  } catch {
    setMissedStatus('Chrome doesn’t let extensions read this page. Type the text instead.', true);
  }
};

const sendMissed = async () => {
  const text = $('missed-text').value.trim();
  if (text.length < 3) {
    setMissedStatus('Add the text first.', true);
    return;
  }
  $('send-missed').disabled = true;
  try {
    await api('/api/feedback', {
      method: 'POST',
      body: JSON.stringify({
        kind: 'missed',
        client_id: state.clientId,
        url: state.tab.url,
        text,
        scan_id: state.result?.scan_id ?? null,
        suggested_category: $('missed-category').value,
      }),
    });
    setMissedStatus('✓ Sent for review');
    $('missed-text').value = '';
  } catch (error) {
    if (error instanceof ServerError && error.status === 409) {
      setMissedStatus('Already sent from this browser.');
    } else {
      setMissedStatus(
        unreachable(error) ? 'Not sent: the server is not answering. Your text is kept; try again.' : error.message,
        true,
      );
    }
  } finally {
    $('send-missed').disabled = false;
  }
};

const start = async () => {
  try {
    state.tab = await targetTab();
    state.clientId = await clientId();
  } catch {
    showMessage('Can’t find the current tab', document.createTextNode('Close this popup and open it again.'), true);
    return;
  }
  $('host').textContent = hostOf(state.tab.url) || 'This page';
  categoryOptions($('missed-category'));
  $('scan').addEventListener('click', scan);
  $('use-selection').addEventListener('click', useSelection);
  $('send-missed').addEventListener('click', sendMissed);

  const saved = (await chrome.storage.session.get(sessionKey()))[sessionKey()];
  if (saved && saved.url === state.tab.url) {
    state.result = saved.result;
    state.sent = saved.sent ?? {};
    setBusy('');
    await render();
  }
};

start();
