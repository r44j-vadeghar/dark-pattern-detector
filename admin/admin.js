const LABELS = {
  fake_urgency: 'Fake urgency',
  scarcity: 'Scarcity',
  confirmshaming: 'Confirmshaming',
  hidden_costs: 'Hidden costs',
  forced_action: 'Forced action',
  none: 'Not a dark pattern',
};
const KINDS = {
  correct: 'Correct',
  incorrect: 'Incorrect',
  wrong_category: 'Wrong category',
  missed: 'Missed',
};

const $ = (id) => document.getElementById(id);
const tokenKey = 'dpdAdminToken';

const el = (tag, props = {}, ...children) => {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
};

const notice = (text, isError = false) => {
  const box = $('notice');
  box.hidden = !text;
  box.textContent = text ?? '';
  box.classList.toggle('error', isError);
};

const api = async (path, options = {}) => {
  let response;
  try {
    response = await requestJson(path, options);
  } catch {
    throw new Error('Can’t reach the server. Start the backend again, then reload this page. Nothing was changed.');
  }
  const body = await response.json().catch(() => ({}));
  if (response.status === 401) {
    throw new Error(
      'Admin token not accepted. Enter the token the server was started with (dev-admin-token unless ADMIN_TOKEN is set).',
    );
  }
  if (!response.ok) {
    throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed with ${response.status}`);
  }
  return body;
};

const requestJson = (path, options) =>
  fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      'X-Admin-Token': sessionStorage.getItem(tokenKey) ?? '',
      ...(options.headers ?? {}),
    },
  });

const when = (iso) =>
  new Date(iso).toLocaleString('en-IN', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
const pct = (value) => `${Math.round(value * 1000) / 10}%`;

const emptyRow = (columns, text) => el('tr', { className: 'empty' }, el('td', { colSpan: columns, textContent: text }));

const labelSelect = (selected) => {
  const select = el('select', { ariaLabel: 'Label to learn' });
  for (const [value, name] of Object.entries(LABELS)) select.append(new Option(name, value, false, value === selected));
  return select;
};

const checksFor = (row) => {
  const items = [];
  const agree = row.agreeing_clients;
  items.push(
    el('li', {
      textContent:
        agree === 0
          ? 'No other reports yet'
          : `${agree} other ${agree === 1 ? 'person' : 'people'} sent the same report`,
    }),
  );
  if (row.conflicting_reports > 0) {
    items.push(
      el('li', {
        className: 'warn',
        textContent: `${row.conflicting_reports} ${row.conflicting_reports === 1 ? 'report disagrees' : 'reports disagree'}`,
      }),
    );
  }
  if (row.in_test_set) {
    items.push(el('li', { className: 'warn', textContent: 'In the test set, so never trained on' }));
  }
  if (row.detected_category) {
    items.push(el('li', { textContent: `Flagged as ${LABELS[row.detected_category]} by v${row.model_version}` }));
  }
  return el('ul', { className: 'checks' }, ...items);
};

const review = async (id, decision, label, note, row) => {
  for (const button of row?.querySelectorAll('button') ?? []) button.disabled = true;
  try {
    const result = await api(`/api/feedback/${id}/review`, {
      method: 'POST',
      body: JSON.stringify({ decision, label, note: note || null }),
    });
    if (decision === 'reject') notice('Rejected. Not added to training.');
    else if (result.added_to_dataset)
      notice(`Approved as ${LABELS[result.label]} and added to training. Rebuild in Model versions to use it.`);
    else
      notice(
        `Approved. Not added to training: ${result.reason ? 'the same text is in the test set' : 'the same example is already there'}.`,
      );
    await loadFeedback();
  } catch (error) {
    for (const button of row?.querySelectorAll('button') ?? []) button.disabled = false;
    notice(error.message, true);
  }
};

const loadFeedback = async () => {
  const status = $('feedback-status').value;
  const rows = await api(`/api/feedback?status=${encodeURIComponent(status)}`);
  $('feedback-rows').replaceChildren(
    ...(rows.length
      ? rows.map((row) => {
          const select = labelSelect(row.final_label ?? row.proposed_label);
          const note = el('input', { placeholder: 'Note (optional)', value: row.reviewer_note ?? '' });
          const decision =
            row.status === 'pending'
              ? el(
                  'td',
                  { className: 'decision' },
                  note,
                  el(
                    'div',
                    {},
                    el('button', {
                      className: 'approve',
                      textContent: 'Approve',
                      onclick: (event) =>
                        review(row.id, 'approve', select.value, note.value, event.target.closest('tr')),
                    }),
                    el('button', {
                      className: 'reject',
                      textContent: 'Reject',
                      onclick: (event) => review(row.id, 'reject', null, note.value, event.target.closest('tr')),
                    }),
                  ),
                )
              : el('td', { textContent: `${row.status} ${row.reviewed_at ? when(row.reviewed_at) : ''}` });
          if (row.status !== 'pending') select.disabled = true;
          const suggestion = row.suggested_category ? ` → ${LABELS[row.suggested_category]}` : '';
          return el(
            'tr',
            {},
            el(
              'td',
              {},
              el('span', { className: 'kind', textContent: KINDS[row.kind] + suggestion }),
              el('div', { className: 'muted small', textContent: row.host }),
              el('div', { className: 'muted small', textContent: when(row.created_at) }),
            ),
            el('td', { className: 'quote', textContent: `“${row.text}”` }),
            el('td', {}, checksFor(row)),
            el('td', {}, select),
            decision,
          );
        })
      : [
          emptyRow(
            5,
            $('feedback-status').value === 'pending'
              ? 'Nothing waiting. Reports sent from the extension appear here.'
              : 'No feedback with this status.',
          ),
        ]),
  );
};

const delta = (now, before) => {
  if (before === undefined) return null;
  const change = Math.round((now - before) * 1000) / 10;
  if (change === 0) return null;
  return el('span', { className: change > 0 ? 'up' : 'down', textContent: ` ${change > 0 ? '+' : ''}${change}` });
};

const loadModels = async () => {
  const versions = await api('/api/models');
  $('model-rows').replaceChildren(
    ...versions.map((version, index) => {
      const previous = versions[index + 1]?.metrics;
      const metric = (key) =>
        el('td', { className: 'num' }, pct(version.metrics[key]), delta(version.metrics[key], previous?.[key]));
      return el(
        'tr',
        {},
        el(
          'td',
          {},
          `v${version.version}`,
          version.is_active ? el('div', { className: 'active', textContent: 'Active' }) : null,
        ),
        el('td', { textContent: when(version.created_at) }),
        el('td', { className: 'num', textContent: String(version.train_size) }),
        metric('precision'),
        metric('recall'),
        metric('f1'),
        metric('accuracy'),
        el('td', { className: 'small', textContent: version.notes ?? '' }),
        el(
          'td',
          {},
          version.is_active
            ? null
            : el('button', {
                textContent: 'Make active',
                onclick: async () => {
                  try {
                    await api(`/api/models/${version.version}/activate`, { method: 'POST' });
                    notice(`v${version.version} is now active. New scans use it.`);
                    await loadModels();
                  } catch (error) {
                    notice(error.message, true);
                  }
                },
              }),
        ),
      );
    }),
  );
};

const loadDataset = async () => {
  const rows = await api(`/api/dataset?split=${$('dataset-split').value}`);
  $('dataset-rows').replaceChildren(
    ...(rows.length
      ? rows.map((row) =>
          el(
            'tr',
            {},
            el('td', { className: 'num', textContent: String(row.id) }),
            el('td', { className: 'quote', textContent: `“${row.text}”` }),
            el('td', { textContent: LABELS[row.label] }),
            el('td', { textContent: row.source === 'seed' ? 'Hand-labelled' : `Feedback #${row.feedback_id}` }),
            el('td', { textContent: when(row.created_at) }),
          ),
        )
      : [emptyRow(5, 'No training examples yet. Approved feedback appears here.')]),
  );
};

const loadScans = async () => {
  const rows = await api('/api/scans');
  $('scan-rows').replaceChildren(
    ...(rows.length
      ? rows.map((row) =>
          el(
            'tr',
            {},
            el('td', { textContent: when(row.created_at) }),
            el('td', { textContent: row.host }),
            el('td', { className: 'quote', textContent: row.title || row.url }),
            el('td', { textContent: `v${row.model_version}` }),
            el('td', { className: 'num', textContent: String(row.detection_count) }),
          ),
        )
      : [emptyRow(5, 'No scans yet. Each scan from the extension is listed here.')]),
  );
};

const loaders = { feedback: loadFeedback, models: loadModels, dataset: loadDataset, scans: loadScans };
let activeTab = 'feedback';

const show = async (tab) => {
  activeTab = tab;
  for (const button of document.querySelectorAll('[role="tab"]')) {
    button.setAttribute('aria-selected', String(button.dataset.tab === tab));
  }
  for (const name of Object.keys(loaders)) $(`tab-${name}`).hidden = name !== tab;
  if (tab !== 'models' && !sessionStorage.getItem(tokenKey)) {
    notice('Enter the admin token above to see this tab.', true);
    return;
  }
  try {
    await loaders[tab]();
  } catch (error) {
    notice(error.message, true);
  }
};

for (const button of document.querySelectorAll('[role="tab"]')) {
  button.addEventListener('click', () => {
    notice('');
    show(button.dataset.tab);
  });
}

$('feedback-status').addEventListener('change', () => show('feedback'));
$('dataset-split').addEventListener('change', () => show('dataset'));

$('rebuild').addEventListener('click', async () => {
  $('rebuild').disabled = true;
  $('rebuild').textContent = 'Rebuilding…';
  try {
    const version = await api('/api/models/rebuild', { method: 'POST', body: JSON.stringify({}) });
    notice(
      `v${version.version} is active, built from ${version.train_size} training ${version.train_size === 1 ? 'example' : 'examples'}.`,
    );
    await loadModels();
    $('model-rows').firstElementChild?.classList.add('fresh');
  } catch (error) {
    notice(error.message, true);
  } finally {
    $('rebuild').disabled = false;
    $('rebuild').textContent = 'Rebuild from the dataset';
  }
});

$('token').value = sessionStorage.getItem(tokenKey) ?? '';
$('token-form').addEventListener('submit', (event) => {
  event.preventDefault();
  sessionStorage.setItem(tokenKey, $('token').value);
  const button = event.submitter ?? $('token-form').querySelector('button');
  button.textContent = 'Saved ✓';
  setTimeout(() => (button.textContent = 'Save'), 1500);
  notice('');
  show(activeTab);
});

show('feedback');
