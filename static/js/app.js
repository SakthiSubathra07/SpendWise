(() => {
const CFG = window.CFG, DATA = window.DATA, page = document.body.dataset.page;
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const R = n => {
  const num = Number(n);
  if (!Number.isFinite(num)) return '₹0';
  const abs = Math.abs(num);
  const formatted = abs.toLocaleString('en-IN', {minimumFractionDigits: abs % 1 ? 2 : 0, maximumFractionDigits: 2});
  return (num < 0 && abs ? '−' : '') + '₹' + formatted;
};
const Rp = paise => R((Number(paise) || 0) / 100);
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const icons = () => window.lucide && lucide.createIcons();
const esc = s => (s == null ? '' : String(s)).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const MN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const dshort = d => {
  if (!d || typeof d !== 'string' || d.length < 10) return '';
  const day = parseInt(d.slice(8, 10), 10);
  const mon = MN[parseInt(d.slice(5, 7), 10) - 1];
  return Number.isFinite(day) && mon ? `${day} ${mon}` : d;
};
const istToday = () => CFG.today || new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});

async function api(url, method = 'GET', body) {
  const headers = {'Content-Type': 'application/json'};
  if (method !== 'GET') {
    const csrf = document.querySelector('meta[name="csrf-token"]');
    if (csrf) headers['X-CSRF-Token'] = csrf.content;
  }
  const r = await fetch(url, {method, headers, body: body ? JSON.stringify(body) : undefined});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const err = new Error(j.error || 'Something went wrong');
    err.data = j;
    err.status = r.status;
    throw err;
  }
  return j;
}

let tt, undoFn;
function toast(m, undoOrErr) {
  const t = $('#toast');
  const isErr = undoOrErr === true;
  const undo = typeof undoOrErr === 'function' ? undoOrErr : null;
  t.classList.toggle('toast-err', isErr);
  t.setAttribute('role', isErr ? 'alert' : 'status');
  t.setAttribute('aria-live', isErr ? 'assertive' : 'polite');
  t.replaceChildren(document.createTextNode(String(m || '')));
  if (undo) {
    const b = document.createElement('button');
    b.className = 'btn ghost';
    b.style.cssText = 'min-height:44px;padding:0 12px';
    b.dataset.act = 'undo';
    b.textContent = 'Undo';
    t.append(' ', b);
  }
  t.style.display = 'flex';
  undoFn = undo;
  clearTimeout(tt);
  tt = setTimeout(() => t.style.display = 'none', 5000);
}
function flash(m) { try { sessionStorage.setItem('flash', m); } catch (e) {} location.reload(); }

// ---- Confirmation dialog ----
let confirmCb = null;
function askConfirm(title, msg, yesLabel, danger, onYes) {
  $('#cf-title').textContent = title;
  $('#cf-msg').textContent = msg;
  const y = $('#cf-yes');
  y.textContent = yesLabel || 'Confirm';
  y.className = danger ? 'btn danger' : 'btn';
  confirmCb = onYes;
  $('#confirm-dlg').showModal();
}

// ---- Charts ----
function chart(id, type, labels, sets, legend, extra) {
  const el = document.getElementById(id); if (!el || !window.Chart) return null;
  const dn = type === 'doughnut';
  return new Chart(el, {type, data: {labels, datasets: sets}, options: Object.assign({
    responsive: true, maintainAspectRatio: false,
    plugins: {legend: {display: !!legend || sets.length > 1, position: 'bottom', labels: {color: css('--mut'), boxWidth: 12}},
      tooltip: {callbacks: {label: x => ' ' + (dn ? x.label + ': ' : sets.length > 1 ? x.dataset.label + ': ' : '') + R(dn ? x.parsed : x.parsed.y)}}},
    scales: dn ? {} : {x: {grid: {display: false}, ticks: {color: css('--mut')}}, y: {beginAtZero: true, grid: {color: css('--line')}, ticks: {color: css('--mut'), callback: v => R(v)}}}
  }, extra || {})});
}
const bars = (label, data, color) => [{label, data, backgroundColor: color || css('--pri'), borderRadius: 6}];
const donut = (id, cats, legend) => cats.length ? chart(id, 'doughnut', cats.map(c => c.name), [{data: cats.map(c => c.value / 100), backgroundColor: cats.map(c => c.color), borderWidth: 0}], legend, {cutout: '62%'}) : null;
function segment(onPick) {
  $$('[data-seg] button').forEach(b => b.onclick = () => {
    $$('[data-seg] button').forEach(x => {
      x.classList.toggle('on', x === b);
      x.setAttribute('aria-pressed', String(x === b));
    });
    onPick(b.dataset.v);
  });
}

// ---- Live over-limit feedback for Add/Edit Transaction modal ----
const budgetCache = {};
if (CFG.budgetStatus && CFG.budgetStatus.month) budgetCache[CFG.budgetStatus.month] = CFG.budgetStatus;

async function getMonthBudgetStatus(month) {
  if (!month || !/^\d{4}-\d{2}$/.test(month)) return null;
  if (!budgetCache[month]) {
    try { budgetCache[month] = await api('/api/budgets/status?month=' + encodeURIComponent(month)); }
    catch (e) { return null; }
  }
  return budgetCache[month];
}

async function updateTxWarning() {
  const box = $('#tx-warn');
  if (!box) return;
  box.style.display = 'none';
  box.className = 'alert';
  if (kind !== 'expense' || !cat) return;
  const rawAmt = Number($('#fa').value);
  if (!Number.isFinite(rawAmt) || rawAmt <= 0) return;
  const amtPaise = Math.round(rawAmt * 100);
  const dVal = $('#fd').value || istToday();
  const month = dVal.slice(0, 7);
  const st = await getMonthBudgetStatus(month);
  if (!st || !st.categories || !st.categories[cat]) return;

  const info = st.categories[cat];
  const sameEditCat = editing && editing.type === 'expense' && editing.category === cat && editing.date.slice(0, 7) === month;
  const sameEditMonth = editing && editing.type === 'expense' && editing.date.slice(0, 7) === month;
  const baseCatSpent = Math.max(0, info.spent_paise - (sameEditCat ? editing.amount_paise : 0));
  const newCatSpent = baseCatSpent + amtPaise;

  const msgs = [];
  let isOver = false;
  if (info.limit_paise > 0) {
    const pct = Math.round((newCatSpent / info.limit_paise) * 100);
    if (newCatSpent > info.limit_paise) {
      isOver = true;
      msgs.push(`This will exceed your ${cat} limit by ${Rp(newCatSpent - info.limit_paise)} (${pct}%).`);
    } else if (pct >= 80) {
      msgs.push(`This will use ${pct}% of your ${cat} limit (${Rp(info.limit_paise - newCatSpent)} left).`);
    }
  }
  if (st.total_paise > 0) {
    const baseTotalSpent = Math.max(0, st.month_spent_paise - (sameEditMonth ? editing.amount_paise : 0));
    const newTotalSpent = baseTotalSpent + amtPaise;
    const totPct = Math.round((newTotalSpent / st.total_paise) * 100);
    if (newTotalSpent > st.total_paise) {
      isOver = true;
      msgs.push(`Monthly total budget will be exceeded by ${Rp(newTotalSpent - st.total_paise)}.`);
    } else if (totPct >= 80 && !msgs.length) {
      msgs.push(`This will bring your monthly budget to ${totPct}%.`);
    }
  }
  if (msgs.length) {
    box.className = 'alert ' + (isOver ? 'alert-bad' : 'alert-warn');
    box.textContent = msgs.join(' ');
    box.style.display = 'flex';
  }
}

// ---- Add / Edit transaction modal ----
let editing = null, kind = 'expense', cat = '', after = () => location.reload();
const meta = (t, c) => (CFG.categories[t] || {})[c] || {icon: 'circle', color: '#7A7087'};
function pickCat(c) {
  cat = c;
  $$('.chip').forEach(x => {
    x.classList.toggle('on', x.dataset.cat === c);
    x.setAttribute('aria-checked', String(x.dataset.cat === c));
  });
  updateTxWarning();
}
function setType(t, keep) {
  kind = t;
  $$('.tog button[data-type]').forEach(b => {
    b.classList.toggle('on', b.dataset.type === t);
    b.setAttribute('aria-pressed', String(b.dataset.type === t));
  });
  $('#sp-sec').style.display = t === 'expense' ? 'block' : 'none';
  if (t !== 'expense') $('#sp-on').checked = false;
  const entries = Object.entries(CFG.categories[t] || {});
  $('#chips').innerHTML = entries.map(([n, m]) =>
    `<button type="button" class="chip" role="radio" aria-checked="false" data-cat="${esc(n)}"><span class="ico" style="--c:${esc(m.color)}"><i data-lucide="${esc(m.icon)}"></i></span><span>${esc(n)}</span></button>`).join('');
  pickCat(keep && CFG.categories[t][keep] ? keep : (entries[0] ? entries[0][0] : ''));
  icons();
}
function splitShares() {
  if (kind !== 'expense' || !$('#sp-on').checked) return [];
  const friends = [...new Set($('#sp-friends').value.split(',').map(n => n.trim()).filter(Boolean))];
  const totalPaise = Math.round((Number($('#fa').value) || 0) * 100);
  const participants = friends.length + ($('#sp-me').checked ? 1 : 0);
  if (!friends.length || totalPaise <= 0 || !participants) return [];
  const share = Math.floor(totalPaise / participants);
  return friends.map(friend_name => {
    const old = (editing && editing.splits || []).find(s =>
      s.friend_name === friend_name && s.direction === $('#sp-dir').value
    );
    return {friend_name, direction: $('#sp-dir').value, share_paise: share, settled: !!(old && old.settled)};
  });
}
function updateSplitPreview() {
  if (!$('#sp-on')) return;
  $('#sp-box').style.display = $('#sp-on').checked && kind === 'expense' ? 'block' : 'none';
  const splits = splitShares();
  const label = $('#sp-dir').value === 'owed_to_me' ? 'each friend owes you' : 'you owe each friend';
  $('#sp-preview').textContent = splits.length
    ? `${label} ${Rp(splits[0].share_paise)} (${splits.length} friend${splits.length === 1 ? '' : 's'}).`
    : 'Enter one or more friend names and a transaction amount to preview the split.';
}
function openTx(tx) {
  editing = tx || null;
  $('#dt').textContent = tx ? 'Edit transaction' : 'Add transaction';
  $('#tx-err').style.display = 'none';
  setType(tx ? tx.type : 'expense', tx && tx.category);
  $('#fa').value = tx ? tx.amount : '';
  $('#fd').value = tx ? tx.date : istToday();
  $('#fn').value = tx ? tx.note : '';
  const txSplits = tx && tx.splits || [];
  $('#sp-on').checked = txSplits.length > 0;
  $('#sp-friends').value = txSplits.map(s => s.friend_name).join(', ');
  $('#sp-dir').value = txSplits.length ? txSplits[0].direction : 'owed_to_me';
  $('#sp-me').checked = !txSplits.length || txSplits.reduce((sum, s) => sum + Number(s.share_paise), 0) < Number(tx.amount_paise);
  updateSplitPreview();
  $('#dlg').showModal();
  updateTxWarning();
}
$('#fa').addEventListener('input', updateTxWarning);
$('#fd').addEventListener('change', updateTxWarning);

$('#f').onsubmit = async e => {
  e.preventDefault();
  const btn = $('#tx-save'), errBox = $('#tx-err');
  errBox.style.display = 'none';
  const body = {type: kind, amount: $('#fa').value, category: cat, date: $('#fd').value, note: $('#fn').value, splits: splitShares()};
  const msg = editing ? 'Transaction updated' : 'Transaction saved';
  btn.disabled = true;
  try {
    await api(editing ? '/api/transactions/' + editing.id : '/api/transactions', editing ? 'PUT' : 'POST', body);
    delete budgetCache[($('#fd').value || istToday()).slice(0, 7)];
    $('#dlg').close();
    await after(msg);
  } catch (err) {
    errBox.textContent = err.message;
    errBox.style.display = 'block';
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
};

// ---- Transactions page (search, filters, sorting, pagination) ----
let items = [], txOffset = 0, txHasMore = false;
const TX_LIMIT = 25;
const rowHtml = t => `<div class="row"><div class="ico" style="--c:${esc(meta(t.type, t.category).color)}"><i data-lucide="${esc(meta(t.type, t.category).icon)}"></i></div>
<div class="grow"><div class="t">${esc(t.note || t.category)}${t.splits && t.splits.length ? '<span class="split-badge">Split</span>' : ''}</div><div class="m">${esc(t.category)} · ${esc(dshort(t.date))}</div></div>
<div class="${t.type === 'income' ? 'inc' : 'exp'}">${t.type === 'income' ? '+' : '−'}${Rp(t.amount_paise)}</div>
<button class="ib" data-act="edit" data-id="${t.id}" aria-label="Edit"><i data-lucide="pencil"></i></button>
<button class="ib" data-act="del" data-id="${t.id}" aria-label="Delete"><i data-lucide="trash-2"></i></button></div>`;

function hasActiveFilters() {
  return ['q','c','ty','fr','to','mo'].some(id => $('#' + id) && $('#' + id).value);
}

function transactionFilterParams() {
  const p = new URLSearchParams();
  [['q','q'],['category','c'],['type','ty'],['from','fr'],['to','to'],['month','mo'],['sort','so']].forEach(([key, id]) => {
    const el = $('#' + id);
    if (el && el.value) p.set(key, el.value);
  });
  return p;
}

async function loadList(append = false) {
  if (!append) {
    txOffset = 0;
    items = [];
    $('#lst').innerHTML = '<p class="m">Loading transactions…</p>';
    $('#more-wrap').style.display = 'none';
  }
  const p = transactionFilterParams();
  p.set('limit', String(TX_LIMIT));
  p.set('offset', String(txOffset));
  if ($('#export-csv')) $('#export-csv').href = '/api/export.csv' + (transactionFilterParams().toString() ? '?' + transactionFilterParams() : '');
  if ($('#clr-f')) $('#clr-f').style.display = hasActiveFilters() ? 'inline-flex' : 'none';

  try {
    const res = await api('/api/transactions?' + p);
    const batch = res.items || [];
    items = append ? items.concat(batch) : batch;
    txOffset = items.length;
    txHasMore = !!res.has_more;
    const total = Number(res.total) || items.length;
    $('#cnt').textContent = total + ' transaction' + (total === 1 ? '' : 's') + (items.length < total ? ` (showing ${items.length})` : '');
    if (items.length) {
      $('#lst').innerHTML = items.map(rowHtml).join('');
    } else {
      $('#lst').innerHTML = hasActiveFilters()
        ? '<p class="m">No transactions match your filters.</p>'
        : '<p class="m">No transactions yet. Tap “Add Transaction” to log your first one.</p>';
    }
    $('#more-wrap').style.display = txHasMore ? 'block' : 'none';
    icons();
  } catch (err) {
    $('#cnt').textContent = 'Could not load transactions';
    $('#lst').innerHTML = `<div class="err">${esc(err.message)} <button type="button" class="btn ghost" style="padding:0 12px;margin-left:8px" data-act="retry-tx">Retry</button></div>`;
    toast(err.message, true);
  }
}

// ---- Budgets live unallocated warning ----
function updateBudgetAlloc() {
  if (page !== 'budgets' || !$('#bt')) return;
  const total = Number($('#bt').value) || 0;
  const sum = $$('[data-lim]').reduce((acc, el) => acc + Math.max(0, Number(el.value) || 0), 0);
  const diff = total - sum;
  const msgEl = $('#alloc-msg'), warnBox = $('#alloc-warn'), warnTxt = $('#alloc-warn-txt');
  if (msgEl) {
    msgEl.innerHTML = `Allocated across categories: ${esc(R(sum))} · ` +
      (diff >= 0 ? `Remaining unallocated: ${esc(R(diff))}` : `<span class="exp">Over-allocated by ${esc(R(-diff))}</span>`);
  }
  if (warnBox && warnTxt) {
    if (diff < 0) {
      warnBox.className = 'alert alert-bad';
      warnBox.style.display = 'flex';
      warnTxt.innerHTML = `<b>Category limits exceed budget:</b> limits total ${esc(R(sum))}, which is ${esc(R(-diff))} more than your ${esc(R(total))} monthly budget.`;
    } else {
      warnBox.style.display = 'none';
    }
  }
}

// ---- Custom Categories UI (Settings) ----
const CAT_SWATCHES = ['#D9822B','#8A6D3B','#3A86C8','#6A5ACD','#B5476B','#0E9FB0','#A855C7','#E0527A','#D64545','#3F9B6A','#75568F','#7A7087'];
const CAT_ICONS = ['utensils','coffee','home','bus','car','book-open','graduation-cap','smartphone','shopping-bag','film','gamepad-2','heart-pulse','wallet','award','briefcase','laptop','music','gift','tag','more-horizontal'];
let catEditingId = null, catType = 'expense', catIcon = 'tag', catDelId = null;

function renderCatPickers() {
  if (!$('#cat-swatches')) return;
  const curColor = $('#cat-color').value;
  $('#cat-swatches').innerHTML = CAT_SWATCHES.map(c =>
    `<button type="button" class="swatch ${c.toLowerCase() === curColor.toLowerCase() ? 'on' : ''}" style="background:${c}" data-swatch="${c}" aria-label="Colour ${c}"></button>`).join('');
  $('#cat-icons').innerHTML = CAT_ICONS.map(ic =>
    `<button type="button" class="icon-opt ${ic === catIcon ? 'on' : ''}" data-cicon="${ic}" aria-label="Icon ${ic}"><i data-lucide="${ic}"></i></button>`).join('');
  icons();
}

function openCatModal(btn) {
  catEditingId = btn ? Number(btn.dataset.id) : null;
  catType = btn ? btn.dataset.type : 'expense';
  catIcon = btn ? btn.dataset.icon : 'tag';
  $('#cat-dlg-title').textContent = catEditingId ? 'Edit category' : 'Add category';
  $('#cat-name').value = btn ? btn.dataset.name : '';
  $('#cat-color').value = btn ? btn.dataset.color : '#75568F';
  $('#cat-err').style.display = 'none';
  $$('#cat-type-tog button').forEach(b => {
    b.classList.toggle('on', b.dataset.ctype === catType);
    b.disabled = !!catEditingId;
  });
  renderCatPickers();
  $('#cat-dlg').showModal();
}

function openCatDelete(btn) {
  catDelId = Number(btn.dataset.id);
  const name = btn.dataset.name, type = btn.dataset.type, count = Number(btn.dataset.count) || 0;
  $('#cat-del-err').style.display = 'none';
  const wrap = $('#cat-reassign-wrap'), sel = $('#cat-reassign');
  if (count > 0) {
    const candidates = $$('#cat-list [data-act="cat-del"]')
      .map(b => ({id: Number(b.dataset.id), name: b.dataset.name, type: b.dataset.type}))
      .filter(c => c.type === type && c.id !== catDelId);
    if (!candidates.length) {
      return toast(`You must keep at least one ${type} category.`, true);
    }
    const def = candidates.find(c => c.name === (type === 'expense' ? 'Other' : 'Other income')) || candidates[0];
    sel.innerHTML = candidates.map(c => `<option value="${c.id}" ${c.id === def.id ? 'selected' : ''}>${esc(c.name)}</option>`).join('');
    wrap.style.display = 'block';
    $('#cat-del-msg').textContent = `“${name}” has ${count} transaction${count === 1 ? '' : 's'}. Choose where to move them before deleting.`;
  } else {
    wrap.style.display = 'none';
    $('#cat-del-msg').textContent = `Delete the “${name}” category? This cannot be undone.`;
  }
  $('#cat-del-dlg').showModal();
}

// ---- Student feature panels ----
let goalContribId = null, presetEditingId = null;
const fillCategorySelect = (select, type, selected) => {
  const entries = Object.entries(CFG.categories[type] || {});
  select.innerHTML = entries.map(([name]) =>
    `<option value="${esc(name)}" ${name === selected ? 'selected' : ''}>${esc(name)}</option>`).join('');
};

async function loadRecurring() {
  if (!$('#rec-list')) return;
  try {
    const res = await api('/api/recurring');
    $('#rec-list').innerHTML = res.items.length ? res.items.map(r =>
      `<div class="row"><div class="ico"><i data-lucide="repeat"></i></div><div class="grow">
      <div class="t">${esc(r.note || r.category)}</div><div class="m">${esc(r.category)} · ${Rp(r.amount_paise)} · day ${r.day_of_month}${r.active ? '' : ' · Paused'}</div></div>
      <button class="btn ghost" data-act="rec-toggle" data-id="${r.id}" data-active="${r.active}" aria-label="${r.active ? 'Pause' : 'Resume'} ${esc(r.note || r.category)}">${r.active ? 'Pause' : 'Resume'}</button>
      <button class="ib" data-act="rec-delete" data-id="${r.id}" aria-label="Delete recurring rule"><i data-lucide="trash-2"></i></button></div>`
    ).join('') : '<p class="m">No recurring rules yet. Add pocket money, subscriptions or fees.</p>';
    icons();
  } catch (err) {
    $('#rec-list').innerHTML = `<p class="err">${esc(err.message)}</p>`;
  }
}

async function loadSplits() {
  if (!$('#sp-list')) return;
  try {
    const res = await api('/api/splits');
    const summary = res.summary.map(x => {
      const signed = Number(x.net_paise);
      return `<span class="${signed > 0 ? 'inc' : 'exp'}">${signed > 0 ? `${esc(x.friend_name)} owes you` : `You owe ${esc(x.friend_name)}`} ${Rp(Math.abs(signed))}</span>`;
    });
    $('#sp-summary').innerHTML = summary.length ? `<div class="quick-bar">${summary.join(' · ')}</div>` : '<p class="m">No unsettled balances.</p>';
    const showSettled = $('#sp-show-settled').checked;
    const list = res.items.filter(x => showSettled || !x.settled);
    $('#sp-list').innerHTML = list.length ? list.map(s =>
      `<div class="row"><div class="ico"><i data-lucide="${s.settled ? 'check' : 'users'}"></i></div><div class="grow">
      <div class="t">${esc(s.friend_name)} ${s.direction === 'owed_to_me' ? 'owes you' : 'you owe'}</div>
      <div class="m">${Rp(s.share_paise)} · ${esc(s.category)} · ${esc(dshort(s.date))}${s.settled ? ' · Settled' : ''}</div></div>
      ${s.settled ? '' : `<button class="btn ghost" data-act="split-settle" data-id="${s.id}">Settle</button>`}
      <button class="ib" data-act="split-delete" data-id="${s.id}" aria-label="Delete split with ${esc(s.friend_name)}"><i data-lucide="trash-2"></i></button></div>`
    ).join('') : '<p class="m">No unsettled splits. Mark a transaction as split to track balances.</p>';
    icons();
  } catch (err) {
    $('#sp-list').innerHTML = `<p class="err">${esc(err.message)}</p>`;
  }
}

async function loadPresets() {
  if (!$('#preset-list')) return;
  try {
    const res = await api('/api/presets');
    $('#preset-list').innerHTML = res.items.length ? res.items.map(p =>
      `<div class="row"><div class="grow"><div class="t">${esc(p.label)}</div><div class="m">${esc(p.category)} · ${Rp(p.amount_paise)}</div></div>
      <button class="ib" data-act="preset-edit" data-id="${p.id}" data-label="${esc(p.label)}" data-amount="${esc(p.amount)}" data-category="${esc(p.category)}" aria-label="Edit ${esc(p.label)}"><i data-lucide="pencil"></i></button>
      <button class="ib" data-act="preset-delete" data-id="${p.id}" aria-label="Delete ${esc(p.label)}"><i data-lucide="trash-2"></i></button></div>`
    ).join('') : '<p class="m">No presets yet.</p>';
    icons();
  } catch (err) {
    $('#preset-list').innerHTML = `<p class="err">${esc(err.message)}</p>`;
  }
}

function openPresetEditor(button) {
  presetEditingId = button ? Number(button.dataset.id) : null;
  $('#pr-lbl').value = button ? button.dataset.label : '';
  $('#pr-amt').value = button ? button.dataset.amount : '';
  fillCategorySelect($('#pr-cat'), 'expense', button ? button.dataset.category : Object.keys(CFG.categories.expense)[0]);
  $('#preset-form h2').textContent = presetEditingId ? 'Edit preset' : 'Add preset';
  $('#preset-form button[type="submit"]').textContent = presetEditingId ? 'Save preset' : 'Add preset';
  $('#pr-err').style.display = 'none';
}

function openRecurringDialog() {
  $('#rec-form').reset();
  fillCategorySelect($('#rec-cat'), $('#rec-type').value, Object.keys(CFG.categories[$('#rec-type').value])[0]);
  $('#rec-err').style.display = 'none';
  $('#rec-dlg').showModal();
}

if ($('#goal-form')) {
  $('#goal-form').onsubmit = async e => {
    e.preventDefault();
    const errBox = $('#goal-err');
    errBox.style.display = 'none';
    try {
      await api('/api/goals', 'POST', {name: $('#gn').value, target: $('#gt').value, deadline: $('#gd').value});
      $('#goal-dlg').close();
      flash('Savings goal created');
    } catch (err) { errBox.textContent = err.message; errBox.style.display = 'block'; }
  };
}
if ($('#goal-contrib-form')) {
  $('#goal-contrib-form').onsubmit = async e => {
    e.preventDefault();
    const errBox = $('#gc-err');
    errBox.style.display = 'none';
    try {
      await api(`/api/goals/${goalContribId}/contribute`, 'POST', {amount: $('#gc-amt').value});
      $('#goal-contrib-dlg').close();
      flash('Goal contribution saved');
    } catch (err) { errBox.textContent = err.message; errBox.style.display = 'block'; }
  };
}
if ($('#rec-form')) {
  $('#rec-type').addEventListener('change', () => fillCategorySelect($('#rec-cat'), $('#rec-type').value));
  $('#rec-form').onsubmit = async e => {
    e.preventDefault();
    const errBox = $('#rec-err');
    errBox.style.display = 'none';
    try {
      await api('/api/recurring', 'POST', {
        type: $('#rec-type').value, category: $('#rec-cat').value, amount: $('#rec-amt').value,
        day_of_month: $('#rec-dom').value, note: $('#rec-note').value
      });
      $('#rec-dlg').close();
      await loadRecurring();
      if (page === 'transactions') await loadList(false);
      toast('Recurring rule saved');
    } catch (err) { errBox.textContent = err.message; errBox.style.display = 'block'; }
  };
}
if ($('#preset-form')) {
  $('#preset-form').onsubmit = async e => {
    e.preventDefault();
    const errBox = $('#pr-err');
    errBox.style.display = 'none';
    try {
      const body = {label: $('#pr-lbl').value, amount: $('#pr-amt').value, category: $('#pr-cat').value};
      await api(presetEditingId ? `/api/presets/${presetEditingId}` : '/api/presets', presetEditingId ? 'PUT' : 'POST', body);
      presetEditingId = null;
      openPresetEditor(null);
      await loadPresets();
      if ($('#quick-bar')) location.reload();
    } catch (err) { errBox.textContent = err.message; errBox.style.display = 'block'; }
  };
}

// ---- Global click / change / submit listeners ----
document.addEventListener('click', async e => {
  const pwBtn = e.target.closest('[data-pw-toggle]');
  if (pwBtn) {
    const inp = pwBtn.parentElement.querySelector('input');
    if (inp) {
      const show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      pwBtn.setAttribute('aria-pressed', String(show));
      pwBtn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      pwBtn.innerHTML = `<i data-lucide="${show ? 'eye-off' : 'eye'}"></i>`;
      icons();
    }
    return;
  }

  const sw = e.target.closest('[data-swatch]');
  if (sw) { $('#cat-color').value = sw.dataset.swatch; renderCatPickers(); return; }
  const ic = e.target.closest('[data-cicon]');
  if (ic) { catIcon = ic.dataset.cicon; renderCatPickers(); return; }
  const ct = e.target.closest('#cat-type-tog button');
  if (ct && !ct.disabled) {
    catType = ct.dataset.ctype;
    $$('#cat-type-tog button').forEach(b => b.classList.toggle('on', b === ct));
    return;
  }

  const b = e.target.closest('[data-act],.tog button[data-type],.chip'); if (!b) return;
  if (b.closest('.tog') && b.dataset.type) return setType(b.dataset.type);
  if (b.classList.contains('chip')) return pickCat(b.dataset.cat);
  const a = b.dataset.act, id = b.dataset.id;
  try {
    if (a === 'add') openTx();
    else if (a === 'quick-add') {
      openTx();
      setType('expense', b.dataset.cat);
      $('#fa').value = (Number(b.dataset.amt) / 100).toFixed(2);
      $('#fn').value = b.dataset.label || '';
      updateSplitPreview();
    }
    else if (a === 'edit') openTx(items.find(t => t.id == id));
    else if (a === 'close') $('#dlg').close();
    else if (a === 'del') {
      const t = await api('/api/transactions/' + id, 'DELETE');
      delete budgetCache[t.date.slice(0, 7)];
      await after('Transaction deleted', async () => { await api('/api/transactions', 'POST', t); await after('Transaction restored'); });
    }
    else if (a === 'undo') { $('#toast').style.display = 'none'; undoFn && undoFn(); }
    else if (a === 'load-more') await loadList(true);
    else if (a === 'retry-tx') await loadList(false);
    else if (a === 'clr-filters') {
      ['q','c','ty','fr','to','mo'].forEach(fid => { if ($('#' + fid)) $('#' + fid).value = ''; });
      if ($('#so')) $('#so').value = 'date_desc';
      await loadList(false);
    }
    else if (a === 'profile') {
      b.disabled = true;
      try {
        await api('/api/profile', 'PUT', {name: $('#pn').value, college: $('#pc').value, course: $('#pco').value, year: $('#py').value, living: $('#pl').value, allowance: $('#pa').value, allowance_day: $('#pad').value});
        flash('Profile saved');
      } finally { b.disabled = false; }
    }
    else if (a === 'password') {
      b.disabled = true;
      try {
        await api('/api/password', 'POST', {current: $('#cp').value, new: $('#np').value});
        $('#cp').value = $('#np').value = ''; toast('Password updated');
      } finally { b.disabled = false; }
    }
    else if (a === 'total') {
      b.disabled = true;
      try {
        await api('/api/budgets', 'PUT', {month: $('#bm') ? $('#bm').value : undefined, total: $('#bt').value});
        flash('Budget updated');
      } finally { b.disabled = false; }
    }
    else if (a === 'demo') {
      askConfirm('Load demo data?', 'This will add 5 months of sample student transactions to your empty account.', 'Load demo data', false, async () => {
        await api('/api/demo', 'POST');
        flash('Demo data loaded');
      });
    }
    else if (a === 'clear') {
      askConfirm('Clear all transactions?', 'This permanently deletes every transaction in your account. Categories and budgets will stay.', 'Clear all', true, async () => {
        await api('/api/clear', 'POST');
        flash('All transactions cleared');
      });
    }
    else if (a === 'cf-no') $('#confirm-dlg').close();
    else if (a === 'cf-yes') {
      const btn = $('#cf-yes'); btn.disabled = true;
      try {
        $('#confirm-dlg').close();
        if (confirmCb) await confirmCb();
      } catch (err) { toast(err.message, true); }
      finally { btn.disabled = false; }
    }
    else if (a === 'open-import') $('#imp-dlg').showModal();
    else if (a === 'close-import') $('#imp-dlg').close();
    else if (a === 'open-del-acc') { $('#del-pw').value = ''; $('#del-acc-dlg').showModal(); }
    else if (a === 'close-del-acc') $('#del-acc-dlg').close();
    else if (a === 'cat-add') openCatModal(null);
    else if (a === 'cat-edit') openCatModal(b);
    else if (a === 'cat-close') $('#cat-dlg').close();
    else if (a === 'cat-del') openCatDelete(b);
    else if (a === 'cat-del-close') $('#cat-del-dlg').close();
    else if (a === 'goal-add') { $('#goal-form').reset(); $('#goal-err').style.display = 'none'; $('#goal-dlg').showModal(); }
    else if (a === 'goal-close') $('#goal-dlg').close();
    else if (a === 'goal-contrib') {
      goalContribId = Number(id);
      $('#gc-title').textContent = `Add to ${b.dataset.name}`;
      $('#gc-amt').value = '';
      $('#gc-err').style.display = 'none';
      $('#goal-contrib-dlg').showModal();
    }
    else if (a === 'gc-close') $('#goal-contrib-dlg').close();
    else if (a === 'goal-del') {
      askConfirm('Delete savings goal?', `Delete “${b.dataset.name}” and its saved progress?`, 'Delete goal', true, async () => {
        await api('/api/goals/' + id, 'DELETE');
        flash('Savings goal deleted');
      });
    }
    else if (a === 'rec-add') openRecurringDialog();
    else if (a === 'rec-close') $('#rec-dlg').close();
    else if (a === 'rec-toggle') {
      await api('/api/recurring/' + id, 'PUT', {active: b.dataset.active !== 'true'});
      await loadRecurring();
      if (page === 'transactions') await loadList(false);
    }
    else if (a === 'rec-delete') {
      askConfirm('Delete recurring rule?', 'Previously generated transactions will remain in your history.', 'Delete rule', true, async () => {
        await api('/api/recurring/' + id, 'DELETE');
        await loadRecurring();
      });
    }
    else if (a === 'split-settle') {
      await api('/api/splits/' + id + '/settle', 'POST', {settled: true});
      await loadSplits();
    }
    else if (a === 'split-delete') {
      askConfirm('Delete split?', 'This removes the tracked balance but leaves the transaction unchanged.', 'Delete split', true, async () => {
        await api('/api/splits/' + id, 'DELETE');
        await loadSplits();
      });
    }
    else if (a === 'open-presets') { presetEditingId = null; openPresetEditor(null); await loadPresets(); $('#preset-dlg').showModal(); }
    else if (a === 'preset-close') $('#preset-dlg').close();
    else if (a === 'preset-edit') openPresetEditor(b);
    else if (a === 'preset-delete') {
      askConfirm('Delete quick-add preset?', 'This only removes the preset; existing transactions remain.', 'Delete preset', true, async () => {
        await api('/api/presets/' + id, 'DELETE');
        await loadPresets();
        if ($('#quick-bar')) location.reload();
      });
    }
    else if (a === 'scan-ls') {
      const found = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (!k || k === 'sw_theme') continue;
        try {
          const parsed = JSON.parse(localStorage.getItem(k));
          if (Array.isArray(parsed)) found.push(...parsed);
          else if (parsed && Array.isArray(parsed.transactions)) found.push(...parsed.transactions);
        } catch (err) {}
      }
      if (!found.length) toast('No old SpendWise data found in this browser.');
      else { $('#imp-json').value = JSON.stringify(found, null, 2); toast(`Found ${found.length} item(s). Review and click Import.`); }
    }
    else if (a === 'do-import') {
      let data;
      try { data = JSON.parse($('#imp-json').value); } catch (err) { return toast('Invalid JSON. Please check your input.', true); }
      b.disabled = true;
      try {
        const res = await api('/api/import', 'POST', data);
        $('#imp-dlg').close();
        flash(res.message || 'Data imported');
      } finally { b.disabled = false; }
    }
  } catch (err) { toast(err.message, true); }
});

document.addEventListener('change', async e => {
  const t = e.target;
  try {
    if (t.dataset.lim) {
      await api('/api/budgets', 'PUT', {month: $('#bm') ? $('#bm').value : undefined, limits: {[t.dataset.lim]: t.value}});
      flash('Limit updated');
    } else if (t.dataset.mpick && t.value) {
      location.href = t.dataset.mpick + '?month=' + encodeURIComponent(t.value);
    } else if (t.id === 'cat-color') {
      renderCatPickers();
    } else if (t.id === 'ptheme') {
      const previous = CFG.theme || 'system';
      try {
        await api('/api/theme', 'PUT', {theme: t.value});
        CFG.theme = t.value;
        if (t.value === 'system') delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = t.value;
        toast('Theme preference saved');
      } catch (err) {
        t.value = previous;
        if (previous === 'system') delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = previous;
        throw err;
      }
    } else if (t.id === 'imp-file' && t.files && t.files[0]) {
      $('#imp-json').value = await t.files[0].text();
    }
  } catch (err) { toast(err.message, true); }
});

['sp-on','sp-me','sp-dir'].forEach(id => $('#' + id).addEventListener('change', updateSplitPreview));
['sp-friends','fa'].forEach(id => $('#' + id).addEventListener('input', updateSplitPreview));
if ($('#sp-show-settled')) $('#sp-show-settled').addEventListener('change', loadSplits);

document.addEventListener('input', e => {
  if (page === 'budgets' && (e.target.id === 'bt' || e.target.dataset.lim)) updateBudgetAlloc();
});

// ---- Settings modals ----
if ($('#del-acc-form')) {
  $('#del-acc-form').onsubmit = async e => {
    e.preventDefault();
    try {
      const res = await api('/api/account/delete', 'POST', {password: $('#del-pw').value});
      location.href = res.redirect || '/login';
    } catch (err) { toast(err.message, true); }
  };
}
if ($('#cat-form')) {
  $('#cat-form').onsubmit = async e => {
    e.preventDefault();
    $('#cat-err').style.display = 'none';
    const body = {name: $('#cat-name').value, type: catType, color: $('#cat-color').value, icon: catIcon};
    try {
      await api(catEditingId ? '/api/categories/' + catEditingId : '/api/categories', catEditingId ? 'PUT' : 'POST', body);
      $('#cat-dlg').close();
      flash(catEditingId ? 'Category updated' : 'Category created');
    } catch (err) {
      $('#cat-err').textContent = err.message;
      $('#cat-err').style.display = 'block';
    }
  };
}
if ($('#cat-del-form')) {
  $('#cat-del-form').onsubmit = async e => {
    e.preventDefault();
    $('#cat-del-err').style.display = 'none';
    const body = $('#cat-reassign-wrap').style.display !== 'none' ? {reassign_to: $('#cat-reassign').value} : undefined;
    try {
      await api('/api/categories/' + catDelId, 'DELETE', body);
      $('#cat-del-dlg').close();
      flash('Category deleted');
    } catch (err) {
      $('#cat-del-err').textContent = err.message;
      $('#cat-del-err').style.display = 'block';
    }
  };
}

// ---- Page setup ----
if (page === 'settings' && $('#ptheme')) $('#ptheme').value = CFG.theme || 'system';
if (page === 'transactions') {
  after = async (msg, undo) => { await loadList(false); toast(msg, undo); };
  let dt;
  $$('.filters input, .filters select').forEach(el => {
    el.addEventListener('input', () => { clearTimeout(dt); dt = setTimeout(() => loadList(false), 200); });
  });
  loadList(false);
  loadRecurring();
  loadSplits();
} else {
  after = (msg, undo) => { if (undo) { toast(msg); } else flash(msg); };
}
if (page === 'dashboard') {
  const dVals = DATA.daily.values.map(p => p / 100);
  const mVals = DATA.monthly.expense.map(p => p / 100);
  const toggleC1Empty = vals => { if ($('#c1-empty')) $('#c1-empty').style.display = vals.some(v => v > 0) ? 'none' : 'grid'; };
  toggleC1Empty(dVals);
  const c1 = chart('c1', 'bar', DATA.daily.labels, bars('Spent', dVals));
  segment(v => {
    const o = v === 'd' ? [DATA.daily.labels, dVals] : [DATA.monthly.labels, mVals];
    c1.data.labels = o[0]; c1.data.datasets[0].data = o[1]; c1.update();
    toggleC1Empty(o[1]);
  });
  donut('c2', DATA.cats, true);
}
if (page === 'analytics') {
  const wVals = DATA.weekly.values.map(p => p / 100);
  const mExp = DATA.monthly.expense.map(p => p / 100);
  const mInc = DATA.monthly.income.map(p => p / 100);
  const toggleA1Empty = vals => { if ($('#a1-empty')) $('#a1-empty').style.display = vals.some(v => v > 0) ? 'none' : 'grid'; };
  toggleA1Empty(wVals);
  const a1 = chart('a1', 'bar', DATA.weekly.labels, bars('Spent', wVals));
  segment(v => {
    const o = v === 'w' ? [DATA.weekly.labels, wVals] : [DATA.monthly.labels, mExp];
    a1.data.labels = o[0]; a1.data.datasets[0].data = o[1]; a1.update();
    toggleA1Empty(o[1]);
  });
  if (!mInc.some(v => v > 0) && !mExp.some(v => v > 0) && $('#a2-empty')) $('#a2-empty').style.display = 'grid';
  chart('a2', 'bar', DATA.monthly.labels, [...bars('Income', mInc, css('--acc')), ...bars('Expenses', mExp)]);
  donut('a3', DATA.cats, false);
  if (!wVals.some(v => v > 0) && $('#a4-empty')) $('#a4-empty').style.display = 'grid';
  chart('a4', 'line', DATA.weekly.labels, [{label: 'Weekly spending', data: wVals, borderColor: css('--pri'), backgroundColor: css('--soft'), fill: true, tension: .35, pointBackgroundColor: css('--pri')}]);
}
try { const m = sessionStorage.getItem('flash'); if (m) { sessionStorage.removeItem('flash'); toast(m); } } catch (e) {}
icons();
})();
