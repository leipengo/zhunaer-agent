'use strict';

const $ = id => document.getElementById(id);
const input = $('request');
const submit = $('go');
const examples = {
  rent: '想在深圳南山租房，每月预算 7000 元以内，两房，希望有阳台。',
  buy: '中山三乡买别墅，总价不超过260万，需要独立车库和内门入户。'
};
let historyText = '';
let loading = false;
let current = [];
let query = {};

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, className, handler) {
  const node = el('button', label, className);
  node.type = 'button';
  node.addEventListener('click', handler);
  return node;
}

function checkedURL(value) {
  return typeof value === 'string' && /^https:\/\/m\.fang\.com\/(esf|zf)\/[a-z]+\/[0-9]+_[0-9]+\.html$/.test(value) ? value : '';
}

function hasPhoto(value) {
  return typeof value === 'string' && /^data:image\/(jpeg|png|webp);base64,[a-zA-Z0-9+/]+=*$/.test(value);
}

function setStatus(text = '', failed = false) {
  $('status').textContent = text;
  $('status').className = failed ? 'error' : '';
}

function updateCount() {
  $('count').textContent = input.value.length + ' / ' + input.maxLength;
}

function reset() {
  historyText = '';
  current = [];
  query = {};
  for (const id of ['summary', 'results']) {
    $(id).replaceChildren();
    $(id).hidden = true;
  }
  $('intro').hidden = false;
  $('examples').hidden = false;
  $('restart').hidden = true;
  submit.firstElementChild.textContent = '查找房源';
  input.maxLength = 600;
  input.value = '';
  input.placeholder = examples.rent;
  setStatus();
  updateCount();
  input.focus();
}

function setBusy(busy) {
  loading = busy;
  $('composer').setAttribute('aria-busy', String(busy));
  input.readOnly = busy;
  for (const btn of document.querySelectorAll('main button, #restart')) btn.disabled = busy;
}

let csrf = '';
let sessionRequest;

async function openSession() {
  const res = await fetch('api/session', {
    credentials:'same-origin', cache:'no-store', redirect:'error'
  });
  const data = await res.json().catch(() => null);
  if (!res.ok || typeof data?.csrf !== 'string' || !data.csrf) {
    throw new Error(data?.error || '无法开启匿名会话，请刷新页面。');
  }
  csrf = data.csrf;
  $('edition').textContent = data.platform ? 'OpenAgent' : '本地版';
  $('edition').hidden = false;
}

function ensureSession() {
  if (csrf) return Promise.resolve();
  if (!sessionRequest) {
    sessionRequest = openSession().finally(() => { sessionRequest = null; });
  }
  return sessionRequest;
}

function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
}

async function post(endpoint, body) {
  await ensureSession();
  const deadline = Date.now() + 240000;
  while (true) {
    const res = await fetch('api/' + endpoint, {
      method: 'POST', cache:'no-store', redirect:'error',
      headers: {'Content-Type':'application/json', 'X-CSRF-Token':csrf, 'X-Request-ID':requestId()},
      body: JSON.stringify(body),
      credentials: 'same-origin'
    });
    const data = await res.json().catch(() => null);
    if (res.status === 401 || res.status === 403) csrf = '';
    if (!data || !res.ok || data.error) {
      throw new Error(data?.error || '找房服务暂时不可用，请稍后再试。');
    }
    if (res.status === 202 && /^[0-9a-f]{32}$/.test(data.job)) {
      if (Date.now() >= deadline) throw new Error('本次查询耗时较长，请稍后再查看。');
      endpoint = 'result';
      body = {job:data.job};
      await new Promise(resolve => setTimeout(resolve, 1500));
      continue;
    }
    if (!Array.isArray(data.items)) throw new Error('未收到完整房源数据，请稍后再试。');
    return data;
  }
}

function showPhoto(src, caption) {
  if (!hasPhoto(src)) return;
  $('full').src = src;
  $('caption').textContent = caption;
  $('save').href = src;
  $('save').download = '住哪儿-房源图片.' + (src.startsWith('data:image/png') ? 'png' :
    src.startsWith('data:image/webp') ? 'webp' : 'jpg');
  $('lightbox').showModal();
}

function photoNode(photo, name) {
  const caption = photo.caption || name || '房源预览';
  const notes = (photo.annotations || []).map(a => [a.label, a.source].filter(Boolean).join(' · '));
  const node = button('', 'photo', () => showPhoto(photo.preview, [caption, ...notes].join(' · ')));
  const img = el('img');
  img.alt = caption;
  img.loading = 'lazy';
  img.src = photo.preview;
  node.append(img, el('span', notes.length ? '查看标注 ↗' : '放大查看 ↗'));
  return node;
}

function budget(value, mode) {
  return !value ? '价格待确认' : value + (mode === 'rent' ? ' 元/月' : ' 万元');
}

function rangeLabel(minimum, maximum, suffix) {
  if (minimum != null && maximum != null) return minimum + '–' + maximum + suffix;
  if (minimum != null) return minimum + suffix + '起';
  if (maximum != null) return maximum + suffix + '以内';
  return '';
}

function labelRow(label, entries, className) {
  const line = el('div', undefined, 'fact ' + className);
  line.append(el('b', label), el('span', entries.join('、')));
  return line;
}

function listing(item, index, checked = false) {
  const card = el('article');
  const name = item.community || item.title || '房源 ' + (index + 1);
  const photos = (item.gallery || []).filter(p => hasPhoto(p.preview));
  if (hasPhoto(item.preview) && !photos.some(p => p.preview === item.preview)) {
    photos.unshift({preview:item.preview, caption:name, annotations:item.annotations});
  }
  const top = el('div', undefined, 'top');
  if (photos.length) top.append(photoNode(photos[0], name));
  const details = el('div', undefined, 'details');
  details.append(el('p', [item.city, item.district].filter(Boolean).join(' · '), 'place'));
  details.append(el('h3', name), el('p', budget(item.price, item.mode || query.mode), 'price'));
  const area = item.area && (String(item.area).match(/平|㎡|m²/i) ? item.area : item.area + ' ㎡');
  const rooms = typeof item.rooms === 'number' && item.rooms > 0 ? item.rooms + ' 室' : item.rooms;
  details.append(el('p', [rooms, area, item.published && item.published + (item.mode === 'rent' ? ' 更新' : ' 发布')].filter(Boolean).join(' · '), 'spec'));
  top.append(details);
  card.append(top);
  if (item.title && item.title !== name) card.append(el('p', item.title, 'title'));
  if (item.matched?.length) card.append(labelRow('文字提及', item.matched, 'match'));
  if (item.pending?.length) card.append(labelRow('仍需确认', item.pending, 'pending'));
  if (item.description) {
    const more = el('details');
    more.append(el('summary', '查看房源描述'), el('p', item.description));
    card.append(more);
  }
  const evidence = Array.from(new Set(photos.flatMap(p => (p.annotations || [])
    .map(a => [a.label, a.source].filter(Boolean).join(' · ')).filter(Boolean))));
  if (evidence.length) card.append(labelRow('图片标注', evidence, 'labels'));
  if (photos.length > 1) {
    const gallery = el('div', undefined, 'gallery');
    photos.slice(1).forEach(p => gallery.append(photoNode(p, name)));
    card.append(gallery);
  }
  if (photos.length) card.append(el('p', '点击图片可放大或下载。标注仅供核对，不能证明产权、尺寸或通行条件。', 'hint'));
  else if (checked) card.append(el('p', '暂无可用图片，请查看原房源或索取实拍。', 'hint'));
  const url = checkedURL(item.url);
  if (url) {
    const tools = el('div', undefined, 'tools');
    const link = el('a', '原房源 ↗');
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    const notice = el('p', '', 'notice');
    notice.setAttribute('role', 'status');
    const inspect = button(checked ? '重新核查图片' : '核查详情和图片', 'secondary', async () => {
      if (loading) return;
      setBusy(true);
      notice.textContent = '正在读取详情和房源图片…';
      try {
        const data = await post('inspect', {url:item.url, text:historyText});
        if (!data.items.length) throw new Error(data.warnings?.join(' ') || '暂时无法读取图片。');
        const updated = {...item, ...data.items[0]};
        current[index] = updated;
        const next = listing(updated, index, true);
        next.querySelector('.notice').textContent = data.warnings?.join(' ') || '已读取房源详情。';
        card.replaceWith(next);
        next.scrollIntoView({block:'nearest'});
      } catch (err) {
        notice.textContent = err.message;
      } finally {
        setBusy(false);
      }
    });
    tools.append(inspect, link);
    card.append(tools, notice);
  }
  return card;
}

function render(data) {
  query = data.query || {};
  current = data.items;
  const summary = $('summary');
  summary.hidden = false;
  const filters = el('div', undefined, 'tags');
  const mode = {buy:'买房', rent:'租房'}[query.mode];
  const tags = [mode, ...(query.cities || []), query.district,
    mode && rangeLabel(query.minimum, query.maximum, query.mode === 'rent' ? ' 元/月' : ' 万元'),
    query.villa && '别墅', rangeLabel(query.min_rooms, null, ' 室'),
    rangeLabel(query.min_area, query.max_area, ' ㎡'), ...(query.features || [])];
  for (const tag of tags.filter(Boolean)) filters.append(el('span', tag));
  summary.replaceChildren(el('h2', '当前需求'), filters, el('p', historyText, 'history'));
  if (query.questions?.length) {
    const follow = el('div', undefined, 'follow');
    follow.append(el('b', '还想了解'), ...query.questions.map(q => el('p', q)));
    summary.append(follow);
  }
  for (const msg of data.warnings || []) summary.append(el('p', msg, 'warning'));
  const results = $('results');
  results.hidden = false;
  results.replaceChildren();
  if (current.length) {
    results.append(el('h2', '候选房源 · ' + current.length),
      el('p', '文字提及来自挂牌信息。请对照原图核实你关心的条件。', 'hint'),
      ...current.map((item, index) => listing(item, index)));
  } else if (!query.questions?.length && !data.warnings?.length) {
    results.append(el('p', '暂时没有找到匹配房源，可以调整地区或预算再试。', 'follow'));
  }
  $('intro').hidden = true;
  $('examples').hidden = true;
  $('restart').hidden = false;
  submit.firstElementChild.textContent = '补充需求';
  input.value = '';
  input.maxLength = Math.max(0, 599 - historyText.length);
  input.placeholder = input.maxLength ? '继续补充条件，例如更偏好的片区、户型或预算。' : '已达到字数上限，请重新找房。';
  updateCount();
}

$('composer').addEventListener('submit', async event => {
  event.preventDefault();
  if (loading) return;
  const text = [historyText, input.value.trim()].filter(Boolean).join('\n');
  if (!input.value.trim() || text.length > 600) {
    setStatus('请在字数限制内填写找房需求。', true);
    return;
  }
  setBusy(true);
  setStatus('正在整理需求，检索公开房源…');
  try {
    const data = await post('search', {text});
    historyText = text;
    render(data);
    setStatus();
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    setBusy(false);
  }
});

for (const option of document.querySelectorAll('[data-example]')) {
  option.addEventListener('click', () => {
    input.value = examples[option.dataset.example];
    updateCount();
    input.focus();
  });
}
input.addEventListener('input', updateCount);
$('restart').addEventListener('click', reset);
$('close').addEventListener('click', () => $('lightbox').close());
$('lightbox').addEventListener('click', event => {
  if (event.target === $('lightbox')) $('lightbox').close();
});

ensureSession().catch(() => setStatus('匿名会话暂未就绪，提交时将重新连接。', true));
