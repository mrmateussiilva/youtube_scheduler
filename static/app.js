'use strict';
const $ = s => document.querySelector(s);
const paths = {
  home: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  videos: 'M3 5h18v14H3z M10 9l5 3-5 3z',
  calendar: 'M3 5h18v16H3z M3 10h18 M8 3v5 M16 3v5 M8 14h2 M14 14h2 M8 17h2',
  channels: 'M16 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2 M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M17 4q6 3 0 7 M18 14q4 1 4 6',
  settings: 'M4 6h8 M16 6h4 M4 12h3 M11 12h9 M4 18h10 M18 18h2 M12 4v4h4V4z M7 10v4h4v-4z M14 16v4h4v-4z',
  logs: 'M3 4h18v16H3z M7 9l3 3-3 3 M13 15h4',
  plus: 'M12 4v16M4 12h16',
  menu: 'M3 5h18 M3 12h18 M3 19h18',
  close: 'M5 5l14 14 M19 5L5 19',
  logout: 'M10 4H4v16h6 M9 12h12 M16 7l5 5-5 5',
  queued: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 6v6l4 2',
  uploading: 'M12 16V3 M6 9l6-6 6 6 M3 16v5h18v-5',
  processing: 'M4 10a8 8 0 0 1 14-4l2 3 M20 4v5h-5 M20 14a8 8 0 0 1-14 4l-2-3 M4 20v-5h5',
  published: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M7 12l4 4 6-8',
  failed: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 7v6 M12 17h.01',
  next: 'M9 5l7 7-7 7',
  prev: 'M15 5l-7 7 7 7',
  pulse: 'M2 12h5l3-9 4 18 3-9h5'
};

function icon(name) {
  const ns = 'http://www.w3.org/2000/svg',
    s = document.createElementNS(ns, 'svg'),
    p = document.createElementNS(ns, 'path');
  for (const [k, v] of Object.entries({
      viewBox: '0 0 24 24',
      stroke: 'currentColor',
      'stroke-width': 1.7,
      fill: 'none',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      'aria-hidden': true
    })) s.setAttribute(k, v);
  p.setAttribute('d', paths[name] || paths.pulse);
  s.append(p);
  return s;
}

function el(tag, cls, ...children) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  n.append(...children.flat(Infinity).filter(x => x != null));
  return n;
}
const div = (cls, ...c) => el('div', cls, ...c),
  small = t => el('small', '', t),
  title = t => el('h2', '', t);

function button(text, click, cls = '', symbol) {
  const b = el('button', cls, symbol ? icon(symbol) : null, text);
  b.type = 'button';
  b.onclick = click;
  if (!text) b.setAttribute('aria-label', ({
    close: 'Fechar',
    next: 'Próximo mês',
    prev: 'Mês anterior'
  })[symbol] || symbol);
  return b;
}

function link(text, href) {
  return Object.assign(el('a', 'link', text, icon('next')), {
    href
  })
}

function field(label, input) {
  return el('label', input.type === 'checkbox' ? 'check' : '', label, input)
}

function input(name, type = 'text', value = '', required = false) {
  return Object.assign(el('input'), {
    type,
    name,
    value,
    required
  })
}

function select(name, options, value = '') {
  const s = el('select');
  s.name = name;
  for (const [v, t] of options) s.add(new Option(t, v, false, v === value));
  return s;
}
const hidden = (name, v) => input(name, 'hidden', v);
const bar = (...c) => div('bar', ...c),
  stack = (...c) => div('stack', ...c);
const box = (heading, ...c) => div('box', heading, ...c);
const empty = (symbol, t, desc) => div('empty', icon(symbol), el('strong', '', t), desc);
const pages = {
  home: 'Visão geral',
  videos: 'Vídeos',
  calendar: 'Calendário',
  channels: 'Canais',
  logs: 'Logs',
  settings: 'Configurações'
};
const labels = {
  queued: 'Pendente',
  downloading: 'Baixando',
  uploading: 'Em upload',
  processing: 'Processando',
  scheduled: 'Agendado',
  published: 'Publicado',
  failed: 'Falha',
  done: 'Processado',
  uncertain: 'Incerto',
  cancelled: 'Cancelado',
  private: 'Privado',
  unlisted: 'Não listado',
  requested: 'Solicitado',
  unavailable: 'Indisponível',
  public: 'Público'
};
const messages = {
  ...labels,
  service_start: 'Serviço iniciado',
  login: 'Acesso administrativo',
  login_failed: 'Acesso recusado',
  settings_saved: 'Preferências atualizadas',
  oauth_ok: 'Conta vinculada',
  oauth_failed: 'Autorização recusada',
  client_saved: 'Cliente OAuth atualizado',
  integration_failed: 'Falha na integração',
  integration_ok: 'Integração verificada',
  token_rotated: 'Token de integração renovado',
  sync_failed: 'Falha na consulta ao YouTube',
  youtube_sync: 'Status sincronizado',
  rescheduled: 'Horário alterado',
  schedule_failed: 'Alteração de horário não confirmada',
  video_unavailable: 'Vídeo indisponível',
  processing_timeout: 'Tempo de processamento esgotado',
  verification: 'Privacidade ou agenda não confirmada',
  channel: 'Falha na autorização do canal',
  download: 'Falha no download do Drive',
  thumbnail: 'Thumbnail não confirmada',
  reconcile_upload: 'Resultado incerto. Confira o Studio antes de qualquer reenvio.',
  upload_rejected: 'Upload rejeitado',
  upload_failed: 'Upload falhou',
  processing_terminated: 'Processamento interrompido',
  processing_failed: 'Processamento falhou',
  upload_deleted: 'Vídeo excluído',
  schedule_expired: 'Horário expirou antes do envio',
  cleanup: 'Falha na limpeza local'
};
const SP = 'America/Sao_Paulo';
let state, page, metricFilter = '',
  filters = {},
  weekDay = '',
  month, detailId, toastId, revision = 0,
  loaded = false;
const modal = $('dialog'),
  content = $('#content');

function fmt(value, options = {
  dateStyle: 'short',
  timeStyle: 'short'
}, zone = state.prefs.timezone) {
  return value ? new Intl.DateTimeFormat('pt-BR', {
    timeZone: zone,
    ...options
  }).format(new Date(value)) : '—';
}
const dayKey = (value, zone = SP) => new Intl.DateTimeFormat('sv-SE', {
  timeZone: zone
}).format(new Date(value));
const hour = (date, zone = SP) => fmt(date, {
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23'
}, zone);
const status = j => j.state !== 'done' ? j.state : j.published ? 'published' : j.confirmed ? 'scheduled' : ['private',
  'unlisted', 'unavailable'
].includes(j.visibility) ? j.visibility : 'done';
const matches = (j, k) => status(j) === k || (k === 'queued' && j.state === 'downloading') || (k === 'failed' && j
  .state === 'uncertain') || (k === 'published' && !!j.published) || (k === 'scheduled' && !!j.confirmed);
const stamp = j => j.published || j.confirmed || (j.state === 'done' ? null : j.data.publish_at);
const kind = j => j.published ? 'published' : j.confirmed ? 'scheduled' : 'requested';
const pill = k => el('span', 'pill ' + k, labels[k] || k);
const channelOptions = () => state.channels.map(c => [c.alias, c.name || c.alias]);

function notice(text) {
  clearTimeout(toastId);
  const target = modal.open ? $('#feedback') : $('#notice');
  target.textContent = text;
  target.hidden = false;
  toastId = setTimeout(() => target.hidden = true, 5000);
}
async function api(path, body) {
  const response = await fetch('/admin/' + path, body ? {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': state.csrf
    },
    body: JSON.stringify(body)
  } : {});
  if (response.status === 401) {
    modal.close();
    $('#shell').hidden = true;
    $('#login').hidden = false;
    state = null;
    throw Error('Sessão encerrada')
  }
  const data = await response.json();
  if (!response.ok) throw Error(data.detail || 'Falha na operação');
  return data;
}
async function perform(path, body, message) {
  try {
    await api(path, body);
    modal.close();
    await refresh(true);
    notice(message)
  } catch (err) {
    notice(err.message)
  }
}

function render() {
  const f = {
    home,
    channels,
    settings,
    calendar,
    videos,
    logs
  } [page];
  content.replaceChildren(f());
}

function route() {
  if (!state) return;
  page = Object.hasOwn(pages, location.hash.slice(1)) ? location.hash.slice(1) : 'home';
  filters = page === 'videos' && metricFilter ? {
    status: metricFilter
  } : {};
  metricFilter = '';
  weekDay = '';
  modal.close();
  $('aside').classList.remove('open');
  $('header h1').textContent = pages[page];
  document.title = pages[page] + ' · YouTube Scheduler';
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('active', a.hash === '#' + page));
  render();
  window.scrollTo(0, 0);
}
async function refresh(force = false) {
  const tick = ++revision;
  try {
    const fresh = await api('state');
    if (tick !== revision) return;
    state = fresh;
    $('#login').hidden = true;
    $('#shell').hidden = false;
    $('#warning').hidden = state.worker;
    $('#warning').textContent = 'O worker está parado. A fila não avançará até a recuperação do serviço.';
    $('#sync').textContent = 'Atualizado às ' + fmt(Date.now(), {
      timeStyle: 'medium'
    });
    $('#worker').replaceChildren(div('good dot', 'API online'), div(state.worker ? 'good dot' : 'error dot', state
      .worker ? 'Worker ativo' : 'Worker parado'), small(location.host+' · v2.0.0'));
    if (!loaded) {
      route();
      loaded = true;
      const params = new URLSearchParams(location.search);
      if (params.has('oauth') || params.has('client')) notice(params.get('oauth') === 'ok' || params.get('client') ===
        'ok' ? 'Configuração concluída' : 'Confira o cliente OAuth, a conta e o ID do canal.');
      history.replaceState(null, '', location.pathname + location.hash);
      for (const c of state.channels)
        if (!c.time || Date.now()/1000-c.time>900) checkIntegration(c.alias);
      if (state.drive.registered && (!state.drive.time || Date.now()/1000-state.drive.time>900)) checkIntegration(null);
    } else if (!force && page === 'settings') {
      const free = $('#free');
      if (free) free.textContent = (state.limits.free / 1073741824).toFixed(1) + ' GiB';
    } else {
      if (!force && ['videos', 'logs'].includes(page)) renderList();
      else if (force || document.activeElement?.tagName !== 'SELECT') render();
    }
    if (detailId && modal.open && state.jobs.some(j => j.id === detailId)) await details(detailId, true);
  } catch (e) {
    if (!state) {
      $('#login').hidden = false;
      return
    }
    $('#worker').replaceChildren(div('error dot', 'Sem conexão'));
    $('#warning').hidden = false;
    $('#warning').textContent = 'Dados desatualizados. Tentando reconectar…';
  }
}

function videoRow(j) {
  const image = div('thumb', icon('videos'));
  if (/^https:\/\/i9?\.ytimg\.com\//.test(j.thumbnail || '')) image.replaceChildren(Object.assign(el('img'), {
    src: j.thumbnail,
    alt: '',
    loading: 'lazy',
    referrerPolicy: 'no-referrer'
  }));
  const name = div('grow', el('strong', '', j.data.title), small(j.data.channel + ' · Criado em ' + fmt(j.created_at)));
  if (j.error) name.append(el('small', 'error', messages[j.error] || j.error));
  if (j.progress != null) name.append(Object.assign(el('progress'), {
    max: 100,
    value: j.progress
  }), small(j.progress + '%'));

  const b = button('', () => details(j.id), 'row');
  b.removeAttribute('aria-label');
  b.append(image, name, div('date', small(stamp(j) ? labels[kind(j)] : 'Publicação'), stamp(j) ? fmt(stamp(j)) : '—'),
    pill(status(j)), icon('next'));
  return b;
}

function eventRow(e) {
  const j = state.jobs.find(x => x.id === e.job);
  const row = div('activity', el('span', e.level, icon(e.level === 'error' ? 'failed' : e.job ? 'videos' : 'pulse')),
    div('grow', messages[e.message] || e.message, small(j ? j.data.title : 'Sistema')), el('time', '', fmt(e.at)));
  if (j) {
    row.tabIndex = 0;
    row.onclick = () => details(j.id);
    row.onkeydown = ev => {
      if (ev.key === 'Enter') details(j.id)
    }
  }
  return row;
}

function home() {
  const counts = {
    queued: 'Pendentes',
    uploading: 'Em upload',
    processing: 'Processando',
    scheduled: 'Agendados',
    published: 'Publicados',
    failed: 'Com falha'
  };
  const metrics = div('metrics');
  for (const [k, label] of Object.entries(counts)) {
    const total = state.jobs.filter(j => matches(j, k)).length;
    metrics.append(button(div('', el('span', '', el('i', k, icon(k === 'scheduled' ? 'calendar' : k)), label), el('b',
      '', total)), () => {
      metricFilter = k;
      location.hash = 'videos'
    }, 'metric'));
  }
  const today = dayKey(Date.now()),
    week = div('week');
  const upcoming = state.jobs.filter(j => stamp(j) && !j.published && !['failed', 'cancelled', 'uncertain'].includes(j
    .state) && new Date(stamp(j)) > new Date()).sort((a, b) => new Date(stamp(a)) - new Date(stamp(b)));
  for (let n = 0; n < 7; n++) {
    const dt = new Date(today + 'T12:00Z');
    dt.setUTCDate(dt.getUTCDate() + n);
    const k = dayKey(dt);
    const b = button('', () => {
      weekDay = weekDay === k ? '' : k;
      render()
    }, (weekDay || today) === k ? 'selected' : '');
    b.removeAttribute('aria-label');
    b.append(n ? fmt(dt, {
      weekday: 'short'
    }, SP).replace('.', '') : 'Hoje', el('b', '', k.slice(-2)), el('i', upcoming.some(j => dayKey(stamp(j)) === k) ?
      'busy' : ''));
    week.append(b);
  }
  const list = upcoming.filter(j => !weekDay || dayKey(stamp(j)) === weekDay);
  return div('', bar(div('muted', 'Última operação · ' + fmt(state.events[0]?.at)), small(state.prefs.timezone)),
    metrics,
    div('split', box(bar(title('Próximas publicações'), link('Calendário', '#calendar')), week, list.length ? list
        .slice(0, 5).map(videoRow) : empty('calendar', 'Nenhuma publicação ' + (weekDay ? 'neste dia' : 'prevista'),
          'Os próximos horários aparecerão aqui.')),
      box(bar(title('Atividade recente'), link('Ver logs', '#logs')), state.events.length ? state.events.slice(0, 7)
        .map(eventRow) : empty('pulse', 'Sem eventos'))));
}

function filter(key, node) {
  node.value = filters[key] || '';
  node.oninput = () => {
    filters[key] = node.value;
    page === 'calendar' ? render() : renderList()
  };
  return node;
}

function channelFilter() {
  return filter('channel', select('channel', [
    ['', 'Todos os canais'], ...channelOptions()
  ]))
}

function period() {
  const type = page === 'logs' ? 'datetime-local' : 'date';
  return [field('De', filter('from', input('from', type))), field('Até', filter('to', input('to', type)))]
}

function inRange(t) {
  const d = page === "logs" ? localStamp(t, state.prefs.timezone) : dayKey(t, state.prefs.timezone);
  return (!filters.from || d >= filters.from) && (!filters.to || d <= filters.to)
}

function search(placeholder) {
  const i = input('q', 'search');
  i.placeholder = placeholder;
  return filter('q', i)
}

function listPage(nodes) {
  const list = div('box');
  list.id = 'results';
  list.replaceChildren(...results());
  return div('', div('filters', nodes, button('Limpar', () => {
    filters = {};
    render()
  })), list);
}

function videos() {
  return listPage([search('Buscar por título'), channelFilter(), filter('status', select('status', [
    ['', 'Todos os estados'], ...Object.entries(labels).filter(([k]) => !['requested', 'public'].includes(k))
  ])), ...period()])
}

function logs() {
  return stack(small('Até 500 eventos recentes · ' + state.prefs.timezone), listPage([search('ID do job'), filter(
    'level', select('level', [
      ['', 'Todos os níveis'],
      ['info', 'Informação'],
      ['warning', 'Aviso'],
      ['error', 'Erro']
    ])), ...period()]))
}

function results() {
  const q = (filters.q || '').toLowerCase();
  const rows = page === 'videos' ? state.jobs.filter(j => j.data.title.toLowerCase().includes(q) && (!filters.channel ||
      j.data.channel === filters.channel) && (!filters.status || matches(j, filters.status)) && inRange(j.created_at))
    .map(videoRow) :
    state.events.filter(e => (e.job || '').includes(q) && (!filters.level || e.level === filters.level) && inRange(e
      .at)).map(e => div('log', el('time', '', fmt(e.at, {
      dateStyle: 'short',
      timeStyle: 'medium'
    })), el('span', 'pill ' + e.level, e.level), div('grow', messages[e.message] || e.message), el('code', '', e
      .job || 'Sistema')));
  return rows.length ? rows : [empty(page, 'Nenhum resultado', 'Ajuste os filtros ou aguarde novas operações.')];
}

function renderList() {
  $('#results').replaceChildren(...results())
}

function calendar() {
  const today = dayKey(Date.now());
  month ??= today.slice(0, 7);
  const start = new Date(month + '-01T12:00Z'),
    days = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)).getUTCDate();
  const grid = div('calendar', ...'Dom Seg Ter Qua Qui Sex Sáb'.split(' ').map(small));
  const shift = n => {
    start.setUTCMonth(start.getUTCMonth() + n);
    month = dayKey(start).slice(0, 7);
    render()
  };
  const entries = state.jobs.filter(j => stamp(j) && j.state !== 'cancelled' && (!filters.channel || filters.channel ===
    j.data.channel)).sort((a, b) => new Date(stamp(a)) - new Date(stamp(b)));
  for (let i = 1 - start.getUTCDay(); i <= days || (i + start.getUTCDay() - 1) % 7; i++) {
    const k = month + '-' + String(i).padStart(2, '0');
    const d = div('day' + (k === today ? ' today' : ''));
    if (i < 1 || i > days) d.classList.add('off');
    else {
      d.append(el('b', '', i));
      for (const j of entries.filter(x => dayKey(stamp(x)) === k)) {
        const b = button(hour(stamp(j)) + ' ' + j.data.title, () => details(j.id), kind(j));
        b.title = labels[kind(j)] + ' · ' + b.textContent;
        d.append(b);
      }
    }
    grid.append(d);
  }
  return stack(bar(div('', button('', () => shift(-1), '', 'prev'), title(fmt(start, {
    month: 'long',
    year: 'numeric'
  }, SP)), button('', () => shift(1), '', 'next'), button('Hoje', () => {
    month = today.slice(0, 7);
    render()
  })), channelFilter()), bar(div('', ...['requested', 'scheduled', 'published'].map(pill)), small(SP)), box(grid));
}

function sheet(heading, body) {
  const feedback = el('p', 'danger');
  feedback.id = 'feedback';
  feedback.hidden = true;
  $('#sheet').replaceChildren(bar(title(heading), button('', () => modal.close(), 'plain', 'close')), feedback, body);
  if (!modal.open) modal.showModal();
}

function list(items) {
  return el('dl', '', Object.entries(items).map(([label, value]) => [el('dt', '', label), el('dd', '', value || '—')]));
}

function localStamp(value, zone) {
  if (!value) return '';
  return dayKey(value, zone) + 'T' + hour(value, zone);
}

function utc(value, zone) {
  let t = Date.parse(value + 'Z');
  for (let i = 0; i < 3; i++) t += Date.parse(value + 'Z') - Date.parse(localStamp(t, zone) + 'Z');
  if (localStamp(t, zone) !== value) throw Error('Horário inválido neste fuso.');
  return new Date(t).toISOString().replace('.000Z', 'Z');
}
async function details(id, update = false) {
  const j = state.jobs.find(x => x.id === id);
  if (!j) return;
  detailId = id;
  const d = j.data,
    actions = div('actions');
  if (j.video_id) {
    const studio = link('YouTube Studio', 'https://studio.youtube.com/video/' + encodeURIComponent(j.video_id) +
      '/edit');
    studio.target = '_blank';
    studio.rel = 'noopener noreferrer';
    actions.append(studio);
  }
  if (['queued', 'downloading'].includes(j.state) && !j.video_id) actions.append(button('Cancelar envio', () =>
    confirm('Cancelar o envio deste vídeo?') && perform('jobs/' + id + '/cancel', {
      confirm: true
    }, 'Envio cancelado'), 'danger'));
  if (j.state === 'failed' && (j.video_id ? ['thumbnail', 'verification', 'channel', 'cleanup',
      'processing_timeout'] : ['download', 'channel']).includes(j.error)) {
    actions.append(button('Tentar novamente', () => confirm(j.video_id ?
      'Verificar o mesmo vídeo e concluir as etapas pendentes?' :
      'Repetir o envio com os metadados originais? ' + (d.publish_at || d.privacy === 'public' ?
        'Este vídeo será publicado.' : '')) && perform('jobs/' + id + '/retry', {
      confirm: true
    }, 'Job retomado')));
  }
  if (j.state === 'done' && j.confirmed && new Date(j.confirmed) > Date.now()) actions.append(button(
    'Alterar horário', () => reschedule(j)));
  const line = div('box');
  line.id = 'timeline';
  const body = stack(bar(div('', pill(status(j)), small(j.id)), small(d.channel)), j.error ? el('p', 'error',
      messages[j.error] || j.error) : null,
    j.progress != null ? div('', Object.assign(el('progress'), {
      max: 100,
      value: j.progress
    }), small(j.progress + '%')) : null,
    list({
      'Criado em': fmt(j.created_at),
      'Solicitado': fmt(d.publish_at),
      'Confirmado': fmt(j.confirmed),
      'Publicado': fmt(j.published),
      'Fuso': state.prefs.timezone,
      'Privacidade': labels[j.visibility || d.privacy],
      'Descrição': d.description,
      'Tags': d.tags.join(', '),
      'Categoria': d.category_id,
      'Infantil': d.made_for_kids ? 'Sim' : 'Não',
      'Mídia sintética': d.contains_synthetic_media ? 'Sim' : 'Não',
      'Drive': d.drive_file_id,
      'Thumbnail': d.thumbnail_file_id,
      'ID do canal': j.channel_id,
      'ID do vídeo': j.video_id,
      'Idempotência': d.idempotency_key
    }), actions, title('Linha do tempo'), line);
  if (update && (!modal.open || detailId !== id)) return;
  const scroll = modal.scrollTop;
  sheet(d.title, body);
  modal.scrollTop = update ? scroll : 0;
  try {
    const events = await api('jobs/' + id + '/events');
    line.replaceChildren(...events.map(e => div('activity', el('time', '', fmt(e.at, {
      dateStyle: 'short',
      timeStyle: 'medium'
    })), el('span', e.level, messages[e.message] || e.message))))
  } catch (e) {
    line.textContent = e.message
  }
}

function reschedule(j) {
  detailId = null;
  const date = input('date', 'datetime-local', localStamp(j.confirmed, SP), true);
  sheet('Alterar publicação', stack(field('Horário em São Paulo', date), small(
    'O canal precisa da permissão de edição.'), button('Confirmar alteração', () => {
    try {
      const value = utc(date.value, SP);
      if (new Date(value) <= Date.now()) throw Error('Escolha um horário futuro.');
      if (confirm('Alterar o horário no YouTube para ' + fmt(value, undefined, SP) + ' em São Paulo?')) perform(
        'jobs/' + j.id + '/schedule', {
          confirm: true,
          publish_at: value
        }, 'Horário confirmado pelo YouTube');
    } catch (e) {
      notice(e.message)
    }
  }, 'primary')));
}

function submit(text) {
  const b = el('button', 'primary', text);
  b.type = 'submit';
  return b
}

function form(path, ...nodes) {
  const f = el('form', 'stack', hidden('csrf', state.csrf), nodes);
  f.method = 'post';
  f.action = '/admin/' + path;
  return f;
}

function newJob() {
  detailId = null;
  if (!state.channels.length || !state.drive.registered) {
    sheet('Conecte as contas', stack(el('p', '', 'Autorize o Drive e pelo menos um canal para criar um vídeo.'), button(
      'Abrir configurações', () => {
        modal.close();
        location.hash = 'settings'
      }), button('Gerenciar canais', () => {
      modal.close();
      location.hash = 'channels'
    })));
    return;
  }
  const prefs = state.prefs;
  const f = el('form', 'stack',
    field('Título', Object.assign(input('title', 'text', '', true), {
      maxLength: 100
    })),
    div('pair', field('Canal', select('channel', channelOptions(), prefs.channel)), field('Categoria (ID)', input(
      'category_id', 'text', prefs.category_id, true))),
    field('ID do vídeo no Drive', input('drive_file_id', 'text', '', true)), field(
      'ID da thumbnail no Drive (opcional)', input('thumbnail_file_id')),
    field('Descrição', Object.assign(el('textarea'), {
      name: 'description',
      rows: 3
    })), field('Tags separadas por vírgulas', input('tags')),
    div('pair', field('Privacidade', select('privacy', [
      ['private', 'Privado'],
      ['unlisted', 'Não listado'],
      ['public', 'Público']
    ], prefs.privacy)), field('Publicar em · ' + prefs.timezone, input('publish_at', 'datetime-local'))),
    small('Agendar exige privacidade inicial privada. Sem data, o envio será imediato.'),
    field('Conteúdo infantil', input('made_for_kids', 'checkbox', 'yes')), field('Contém mídia sintética', input(
      'contains_synthetic_media', 'checkbox', 'yes')),
    field('Chave de idempotência', input('idempotency_key', 'text', crypto.randomUUID(), true)), submit(
      'Adicionar à fila'));
  f.onsubmit = async e => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    d.tags = d.tags.split(',').map(t => t.trim()).filter(Boolean);
    d.made_for_kids = !!d.made_for_kids;
    d.contains_synthetic_media = !!d.contains_synthetic_media;
    d.thumbnail_file_id = d.thumbnail_file_id || null;
    try {
      d.publish_at = d.publish_at ? utc(d.publish_at, prefs.timezone) : null
    } catch (err) {
      notice(err.message);
      return
    }
    if (d.publish_at && d.privacy !== 'private') {
      notice('Use privado ao agendar.');
      return
    }
    if (d.privacy === 'public' || d.publish_at) {
      d.confirm = confirm('Publicar publicamente “' + d.title + '” ' + (d.publish_at ? 'em ' + fmt(d.publish_at) :
        'agora') + '?');
      if (!d.confirm) return;
    }
    await perform('jobs', d, 'Vídeo adicionado à fila');
  };
  sheet('Novo vídeo', f);
}

function authForm(channel, existing) {
  const f = form('oauth');
  if (channel) {
    const alias = input('alias', 'text', existing?.alias || '', true),
      id = input('channel_id', 'text', existing?.id || '', true);
    alias.readOnly = id.readOnly = !!existing;
    f.append(field('Alias do canal', alias), field('ID do canal (UC…)', id), field(
      'Permitir editar agendamentos no YouTube', input('edit', 'checkbox', 'yes')));
  }
  if (existing) f.append(hidden('confirm', 'yes'));
  f.append(submit(existing ? 'Reautorizar' : 'Autorizar no Google'));
  f.onsubmit = e => {
    if (existing && !confirm('Substituir a autorização atual após a validação da conta?')) e.preventDefault()
  };
  return f;
}
async function checkIntegration(alias) {
  try {
    const r = await api('integration', {
      alias
    });
    const item = alias ? state.channels.find(c => c.alias === alias) : state.drive;
    if (item) Object.assign(item, r);
    if (page === 'channels' || page === 'settings') {
      const label = document.getElementById('auth-' + (alias === null ? '' : alias));
      if (label) label.replaceWith(authLabel(item, alias));
      if (page === 'channels') render();
    }
  } catch (err) {
    notice(err.message)
  }
}

function authLabel(item, alias) {
  const node = el('span', 'pill ' + (item.ok === undefined ? 'queued' : item.ok ? 'good' : 'error'), item.ok ===
    undefined ? 'Não verificado' : item.ok ? 'Autorizado' : 'Falha na verificação');
  node.id = 'auth-' + (alias || '');
  return node;
}

function channels() {
  const items = state.channels.map(c => {
    const name = title(c.name || c.alias);
    name.id = 'name-' + c.alias;
    return div('box pad stack', bar(name, authLabel(c, c.alias)), el('code', '', c.alias + ' · ' + c.id), c.ok ?
      small(c.edit ? 'Edição de agenda habilitada' : 'Edição de agenda requer nova autorização') : null, div(
        'actions', button('Verificar', () => checkIntegration(c.alias)), button('Reautorizar', () => sheet(
          'Reautorizar canal', authForm(true, c)))));
  });
  return stack(bar(el('p', '', items.length + ' canal(is) cadastrado(s)'), button('Adicionar canal', () => sheet(
    'Cadastrar canal', authForm(true)), '', 'plus')), items.length ? div('pair', items) : box(empty('channels',
    'Nenhum canal conectado', 'Cadastre o primeiro canal com o ID do YouTube.')));
}

function settings() {
  const prefs = state.prefs;
  const pref = el('form', 'stack', title('Padrões de publicação'), field('Fuso do painel e dos novos vídeos', select(
      'timezone', Intl.supportedValuesOf('timeZone').concat('UTC').map(t => [t, t]), prefs.timezone)), small(
      'O calendário usa sempre o fuso de São Paulo.'),
    field('Canal padrão', select('channel', [
      ['', 'Selecionar ao criar'], ...channelOptions()
    ], prefs.channel)),
    div('pair', field('Categoria (ID)', input('category_id', 'text', prefs.category_id, true)), field('Privacidade',
      select('privacy', [
        ['private', 'Privado'],
        ['unlisted', 'Não listado']
      ], prefs.privacy))), submit('Salvar preferências'));
  pref.onsubmit = e => {
    e.preventDefault();
    perform('settings', Object.fromEntries(new FormData(pref)), 'Preferências salvas')
  };
  const client = form('client', title('Cliente OAuth do Google'), small('Cliente ativo · ' + ({
      installed: 'Desktop',
      web: 'Web'
    } [state.client] || 'não configurado')), small('Para cliente Web, cadastre o retorno ' + location.origin + '/'),
    field('JSON do cliente OAuth', Object.assign(el('textarea'), {
      name: 'config',
      autocomplete: 'off',
      required: true,
      rows: 3,
      spellcheck: false
    })), hidden('confirm', 'yes'), submit('Salvar cliente'));
  client.onsubmit = e => {
    if (!confirm('Usar este cliente em novas autorizações?')) e.preventDefault()
  };
  const l = state.limits,
    gb = n => (n / 1073741824).toFixed(1) + ' GiB';
  return div('pair', stack(div('box pad', pref),
      div('box pad stack', bar(title('Google Drive'), state.drive.registered ? authLabel(state.drive, null) : small(
          'Não conectado')), small('Acesso somente para leitura. Use uma conta com acesso à pasta de vídeos.'), state
        .drive.registered ? button('Verificar Drive', () => checkIntegration(null)) : null, authForm(false, state
          .drive.registered)),
      div('box pad', client)),
    stack(div('box pad stack', title('OpenBot e n8n'), el('code', '', location.origin), small(
          'Use HTTP Request com autenticação Bearer. Token inicial em .env.v2. Após rotação, consulte data/v2/api-token.env.'),
        el('pre', '',
          'GET /health\nGET /channels\nGET /jobs/{id}\nPOST /upload\nAuthorization: Bearer <API_TOKEN>\nContent-Type: application/json\n\n' +
          JSON.stringify({
            channel: prefs.channel || 'ALIAS',
            drive_file_id: 'ID_DRIVE',
            title: 'TÍTULO',
            description: '',
            tags: [],
            category_id: prefs.category_id,
            made_for_kids: false,
            contains_synthetic_media: false,
            privacy: 'private',
            idempotency_key: 'CHAVE_UNICA'
          }, null, 2)),
        button('Rotacionar token', () => confirm(
            'Invalidar o Bearer atual imediatamente? Depois atualize OpenBot e n8n com o valor salvo em data/v2/api-token.env.') &&
          perform('rotate', {
            confirm: true
          }, 'Token renovado em data/v2/api-token.env'), 'danger')),
      div('box pad stack', title('Serviço'), list({
        'Bind interno': '0.0.0.0:8082',
        'Fila': 'SQLite · sequencial',
        'Processamento': l.timeout + ' s',
        'Vídeo máximo': gb(l.video),
        'Reserva': gb(l.reserve),
        'Espaço livre': Object.assign(el('span', '', gb(l.free)), {
          id: 'free'
        })
      }))));
}
for (const [key, name] of Object.entries(pages)) $('nav').append(Object.assign(el('a', '', icon(key), name), {
  href: '#' + key
}));
$('#logout').prepend(icon('logout'));
$('#logout').onclick = async () => {
  await api('logout', {});
  location.replace('/')
};
$('#new').prepend(icon('plus'));
$('#new').onclick = newJob;
$('#menu').append(icon('menu'));
$('#menu').onclick = () => $('aside').classList.toggle('open');
$('main').addEventListener('click', e => {
  if (!e.target.closest('#menu')) $('aside').classList.remove('open')
});
modal.onclose = () => {
  detailId = null
};
window.onhashchange = route;
const why = new URLSearchParams(location.search).get('login');
if (why) $('#reason').textContent = why === 'limit' ? 'Aguarde um minuto e tente novamente.' : 'Chave inválida.';
refresh();
setInterval(() => {
  if (state) refresh()
}, 5000);
