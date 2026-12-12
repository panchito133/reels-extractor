// Idioma: el diccionario (espanol -> idioma activo) se carga ANTES de pintar nada; en espanol viene vacio.
let I18N = {};
try { I18N = (await (await fetch('/api/i18n')).json()).strings || {}; } catch (e) {}
const LANG = document.documentElement.lang || 'en';
const _ = (s, v) => {
  let t = Object.prototype.hasOwnProperty.call(I18N, s) ? I18N[s] : s;
  return v ? t.replace(/\{(\w+)\}/g, (m, k) => k in v ? v[k] : m) : t;
};
function trStatic() {  // texto estatico del marcado: traduce nodos de texto y atributos cuyo texto (recortado) esta en el diccionario
  const has = k => k && Object.prototype.hasOwnProperty.call(I18N, k);
  const tr = x => { const k = x.trim(); return has(k) ? x.replace(k, () => I18N[k]) : x; };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), nodes = [];
  while (w.nextNode()) if (!/^(SCRIPT|STYLE)$/.test(w.currentNode.parentNode.tagName)) nodes.push(w.currentNode);
  nodes.forEach(n => { n.nodeValue = tr(n.nodeValue); });
  document.querySelectorAll('[placeholder],[title],[aria-label]').forEach(e => ['placeholder', 'title', 'aria-label'].forEach(a => { if (e.hasAttribute(a)) e.setAttribute(a, tr(e.getAttribute(a))); }));
  document.title = tr(document.title);
}
const $ = s => document.querySelector(s);

// ---- preferencias de la interfaz (tema y densidad), solo en este navegador
const PREFS = (() => { try { return JSON.parse(localStorage.getItem('reelsPrefs') || '{}'); } catch (e) { return {}; } })();
const savePrefs = () => { try { localStorage.setItem('reelsPrefs', JSON.stringify(PREFS)); } catch (e) {} };
function applyPrefs() {
  const r = document.documentElement;
  if (PREFS.theme) r.setAttribute('data-theme', PREFS.theme); else r.removeAttribute('data-theme');
  document.body.classList.toggle('dense', PREFS.density === 'compact');
}
applyPrefs();

const S = {group:'', collapsed:new Set(), layout:'cards', checked:new Set(), lastChk:-1, q:'', cat:'', project:'', origin:'', sort:'value', tag:'', action:'', toolstatus:'', quality:'', view:'todo', skstat:'none', page:0, items:[], total:0, sel:-1, meta:null};
const SIZE = 40;
const SRC = {guardados:_('guardados'), chat:_('chat'), lista:_('lista')};  // origen guardado en la base (en espanol), etiqueta traducida
const FKEYS = ['cat', 'origin', 'sort', 'project', 'tag', 'action', 'toolstatus', 'quality'];
const FDEF = {sort:'value'};
const DEFVIEW = 'todo';
const HKEYS = ['view', 'q', 'group', ...FKEYS];
function hashOf() { const p = new URLSearchParams(); HKEYS.forEach(k => { if (S[k] && S[k] !== FDEF[k] && !(k === 'view' && S[k] === DEFVIEW)) p.set(k, S[k]); }); return p.toString(); }
function saveState(push) {
  const o = {view:S.view, q:S.q, layout:S.layout, group:S.group, skstat:S.skstat}; FKEYS.forEach(k => o[k] = S[k]);
  try { localStorage.setItem('reelsUI', JSON.stringify(o)); } catch (e) {}
  const h = hashOf();
  if (h !== location.hash.replace(/^#/, '')) { try { history[push ? 'pushState' : 'replaceState'](null, '', h ? '#' + h : location.pathname); } catch (e) {} }
}
function restoreState() {
  let first = true;
  try { const o = JSON.parse(localStorage.getItem('reelsUI') || 'null'); if (o) { first = false; Object.assign(S, o); } } catch (e) {}
  if (first) S.layout = window.innerWidth >= 1200 ? 'list' : 'cards';  // pantalla ancha: lista con detalle
  if (S.view === 'skills' && !S.lastView) S.lastView = DEFVIEW;
  fromHash();
  $('#q').value = S.q || '';
}
function fromHash() {
  const h = location.hash.replace(/^#/, '');
  if (!h) return;
  const p = new URLSearchParams(h);
  HKEYS.forEach(k => { S[k] = p.get(k) || (k === 'view' ? DEFVIEW : FDEF[k] || ''); });
}
window.addEventListener('popstate', () => { fromHash(); $('#q').value = S.q || ''; S.page = 0; refreshNoPush(); });
function syncFilterUI() {
  FKEYS.forEach(k => { const e = $('#' + k); if (e && k !== 'sort') e.classList.toggle('on', !!S[k]); });
}
let timer = null, reqId = 0;

const api = async (url, body) => {
  const r = await fetch(url, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
};
const el = (tag, props = {}, ...kids) => {
  const {attrs, ...rest} = props;
  const e = Object.assign(document.createElement(tag), rest);
  if (attrs) for (const k in attrs) e.setAttribute(k, attrs[k]);
  kids.flat().forEach(k => e.append(k));
  return e;
};
const ACT = {probar:_('Probar'), leer:_('Leer'), inspiracion:_('Inspiracion'), referencia:_('Guardar de referencia'), nada:_('Sin valor')};  // clave interna en espanol, etiqueta traducida
const ACT_SEL = {probar:_('Probar'), leer:_('Leer'), inspiracion:_('Inspiracion'), referencia:_('Referencia'), nada:_('Sin valor')};
const words = () => (S.q.match(/[\p{L}\p{N}]+/gu) || []).filter(w => w.length > 1);
function hl(text) {  // texto -> nodos con <mark>, sin innerHTML (el texto viene de Instagram)
  const w = words();
  if (!w.length) return [document.createTextNode(text)];
  const rx = new RegExp('(' + w.map(x => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')', 'gi');
  return text.split(rx).map((p, i) => i % 2 ? el('mark', {textContent:p}) : document.createTextNode(p));
}

// ---- avisos, menu contextual y ayuda
let toastT = null;
function hideToast() { $('#toast').classList.remove('on'); }
function toast(msg, undo) {
  const t = $('#toast');
  t.replaceChildren(el('span', {textContent:msg}), ...(undo ? [el('button', {textContent:_('Deshacer'), onclick:() => { hideToast(); undo(); }})] : []));
  t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(hideToast, undo ? 7000 : 3500);
}
let POP = null;
function closePop() { if (POP) { POP.remove(); POP = null; } }
function popover(anchor, nodes) {
  const same = POP && POP._anchor === anchor;
  closePop();
  if (same) return;
  const p = el('div', {className:'pop', attrs:{role:'menu'}}, ...nodes);
  p._anchor = anchor;
  document.body.append(p);
  const r = anchor.getBoundingClientRect(), w = p.offsetWidth, h = p.offsetHeight;
  p.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.right + window.scrollX - w)) + 'px';
  p.style.top = (r.bottom + h + 8 < window.innerHeight ? r.bottom + window.scrollY + 4 : Math.max(8, r.top + window.scrollY - h - 4)) + 'px';
  POP = p;
}
document.addEventListener('mousedown', e => { if (POP && !POP.contains(e.target) && !e.target.closest('[aria-haspopup]')) closePop(); });
window.addEventListener('scroll', () => closePop(), {passive:true});
const popItem = (txt, fn) => el('button', {textContent:txt, attrs:{role:'menuitem'}, onclick:() => { closePop(); fn(); }});
const popLbl = txt => el('div', {className:'lbl', textContent:txt});
const moreBtn = build => el('button', {className:'iconbtn', textContent:'⋯', title:_('mas acciones'), attrs:{'aria-haspopup':'menu', 'aria-label':_('mas acciones')},
  onclick:e => { e.stopPropagation(); popover(e.currentTarget, build()); }});

const KEYS = () => [
  [_('Moverse'), [['j / k', _('siguiente / anterior')], ['/', _('buscar')], ['t', _('abrir el triaje (revisar uno a uno)')], ['?', _('esta ayuda')]]],
  [_('Sobre el reel seleccionado'), [['espacio', _('ver mas / menos')], ['d  /  h', _('hecho')], ['x', _('descartar')], ['f', _('favorito')], ['c', _('confirmar categoria')], ['v', _('visto / no visto')], ['o', _('abrir en Instagram')]]],
  [_('Dentro del triaje'), [['d  /  h', _('hecho')], ['x', _('descartar')], ['f', _('favorito')], ['j  /  →', _('saltar al siguiente')], ['k  /  ←', _('volver al anterior')], ['z', _('deshacer')], ['e', _('ver mas / menos')], ['o', _('abrir en Instagram')], ['Esc', _('salir')]]],
];
function toggleHelp(force) {
  const h = $('#help'), on = force === undefined ? !h.classList.contains('on') : force;
  if (on) $('#helpbox').replaceChildren(el('h2', {textContent:_('Atajos de teclado')}),
    el('dl', {}, ...KEYS().flatMap(([t, rows]) => [el('h3', {textContent:t}), ...rows.flatMap(([k, d]) => [el('dt', {textContent:k}), el('dd', {textContent:d})])])));
  h.classList.toggle('on', on);
}
$('#help').onclick = e => { if (e.target.id === 'help') toggleHelp(false); };

function openSettings(anchor) {
  const sel = (opts, cur, fn) => { const s = el('select', {}, ...opts.map(([v, t]) => el('option', {value:v, textContent:t}))); s.value = cur; s.onchange = () => fn(s); return s; };
  const lang = sel([['es', 'Espanol'], ['en', 'English']], LANG, async s => {
    if (!confirm(_('Cambiar el idioma no renombra las categorias que ya tienes guardadas. Continuar?'))) { s.value = LANG; return; }
    try { await api('/api/lang', {code:s.value}); location.reload(); } catch (e) { toast(_('No se pudo cambiar el idioma: {e}', {e:e.message})); s.value = LANG; }
  });
  const theme = sel([['', _('Automatico')], ['light', _('Claro')], ['dark', _('Oscuro')]], PREFS.theme || '', s => { PREFS.theme = s.value; savePrefs(); applyPrefs(); });
  const dens = sel([['', _('Comoda')], ['compact', _('Compacta')]], PREFS.density || '', s => { PREFS.density = s.value; savePrefs(); applyPrefs(); fixHead(); });
  popover(anchor, [popLbl(_('Idioma')), lang, popLbl(_('Tema')), theme, popLbl(_('Densidad')), dens, el('div', {className:'hr'}),
    popItem(_('Atajos de teclado (?)'), () => toggleHelp(true)), el('div', {className:'hr'}), el('div', {className:'note', textContent:statText()})]);
}
function statText() {
  const m = S.meta; if (!m) return '';
  return _('{n} corregidos a mano', {n:m.manual}) + ' · ' + (m.nb_ready ? _('el clasificador aprende de ellos') : _('faltan {n} para que aprenda', {n:Math.max(0, m.nb_min - m.manual)}));
}
$('#menubtn').onclick = e => { e.stopPropagation(); openSettings(e.currentTarget); };

// ---- cabecera: pestanas y vistas
async function loadMeta() {
  const m = S.meta = await api('/api/meta');
  const fill = (sel, first, opts, cur) => {
    sel.replaceChildren(el('option', {value:'', textContent:first}), ...opts.map(([v, t]) => el('option', {value:v, textContent:t})));
    sel.value = cur;
  };
  fill($('#cat'), _('Todas las categorias'), m.category_counts.map(c => [c.name, `${c.name} (${c.count})`]), S.cat);
  fill($('#origin'), _('Todo el origen'), [
    ...m.sources.map(s => ['src:' + s.name, `${SRC[s.name] || s.name} (${s.count})`]),
    ...m.collections.map(c => ['col:' + c.name, _('Coleccion: {n} ({c})', {n:c.name, c:c.count})]),
    ...m.chats.map(c => ['chat:' + c.name, _('Chat: {n} ({c})', {n:c.name, c:c.count})])], S.origin);
  fill($('#action'), _('Cualquier accion'), m.actions.map(a => [a.name, `${ACT[a.name] || a.name} (${a.count})`]), S.action);
  fill($('#project'), _('Todos los proyectos'), m.project_list.map(n => [n, n + ' (' + ((m.projects.find(x => x.name === n) || {}).count || 0) + ')']), S.project);
  fill($('#tag'), _('Todas las etiquetas'), m.tags.map(t => [t.name, `${t.name} (${t.count})`]), S.tag);
  renderTabs(); renderViews(); renderSide(); renderActive();
}
function renderTabs() {
  const sk = S.view === 'skills';
  document.querySelectorAll('#tabs [data-tab]').forEach(b => { const on = (b.dataset.tab === 'skills') === sk; b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); });
  $('#nsk').textContent = S.nskills ? S.nskills : '';
}
$('#tabs').onclick = e => {
  const b = e.target.closest('[data-tab]'); if (!b) return;
  if (b.dataset.tab === 'skills') { if (S.view === 'skills') return; S.lastView = S.view; S.view = 'skills'; }
  else { if (S.view !== 'skills') return; S.view = S.lastView && S.lastView !== 'skills' ? S.lastView : DEFVIEW; }
  S.page = 0; refresh();
};
function renderViews() {
  const m = S.meta, box = $('#views'), chip = (label, n, on, fn, cls = '') => {
    const b = el('button', {className:'chip' + (on ? ' on' : '') + cls, attrs:{'aria-pressed':String(on)}}, label, n === null ? '' : el('span', {className:'count', textContent:n}));
    b.onclick = fn; return b;
  };
  if (S.view === 'skills') {
    const sk = S.skills || [], n = st => st === '' ? sk.length : st === 'none' ? sk.filter(t => !t.status).length : sk.filter(t => t.status === st).length;
    box.replaceChildren(...[['none', _('Sin decidir')], ['', _('Todas')], ['sirve', _('Me sirve')], ['instalado', _('Las instale')], ['no_sirve', _('No me sirve')]].map(([v, l]) =>
      chip(l, S.skills ? n(v) : null, S.skstat === v, () => { S.skstat = v; saveState(); renderViews(); renderSkills(); })));
    return;
  }
  // [vista, etiqueta, cuantos, cuando se muestra: 1 siempre, 0 si hay alguno, 2 solo si esta activa]
  const views = [['todo', _('Para hacer'), m.todo, 1], ['useful', _('Lo util'), m.useful, 1], ['all', _('Todos'), m.total, 1],
    ['fav', _('Favoritos'), m.favorites, 0], ['mine', _('Para mi proyecto'), m.mine, 0], ['review', _('Por revisar'), m.review, 0], ['unseen', _('Sin ver'), m.unseen, 2]];
  const nodes = views.filter(([v, , n, when]) => when === 1 || (when === 0 && n > 0) || S.view === v).map(([v, l, n]) =>
    chip(l, n, S.view === v, () => { S.view = v; S.page = 0; refresh(); }));
  nodes.push(el('span', {className:'sep'}), chip(_('▶ Triaje'), null, false, openTriage, ' pri'));
  nodes[nodes.length - 1].title = _('Revisar uno a uno con el teclado (t)');
  box.replaceChildren(...nodes);
}

function renderSide() {
  const m = S.meta, sk = S.view === 'skills' && S.skills;
  const cnt = (arr, key) => { const o = {}; arr.forEach(t => { const k = t[key]; if (k) o[k] = (o[k] || 0) + 1; }); return o; };
  const catN = sk ? cnt(S.skills, 'category') : Object.fromEntries(m.category_counts.map(c => [c.name, c.count]));
  const projN = sk ? cnt(S.skills, 'project') : Object.fromEntries(m.projects.map(c => [c.name, c.count]));
  const cats = Object.keys(catN).sort((a, b) => catN[b] - catN[a]);
  const item = (label, n, on, fn) => { const b = el('button', {className:on ? 'on' : ''}, el('span', {textContent:label}), el('span', {className:'n', textContent:n === null ? '' : n})); b.onclick = fn; return b; };
  const go = (k, v) => { S[k] = S[k] === v ? '' : v; S.page = 0; refresh(); };
  const total = sk ? S.skills.length : m.total;
  $('#side').replaceChildren(
    el('h3', {textContent:_('Categorias')}),
    item(_('Todas'), total, !S.cat, () => go('cat', S.cat)),
    ...cats.map(c => item(c, catN[c], S.cat === c, () => go('cat', c))),
    el('h3', {textContent:_('Proyectos')}),
    item(_('Todos'), null, !S.project, () => go('project', S.project)),
    ...m.project_list.map(p => item(p, projN[p] || 0, S.project === p, () => go('project', p))),
    el('p', {className:'sidenote', textContent:statText()}));
}
const LBL = {cat:_('Categoria'), project:_('Proyecto'), tag:_('Etiqueta'), action:_('Accion'), toolstatus:_('Herramientas'), quality:_('Calidad')};
function clearAll() { FKEYS.forEach(k => { if (k !== 'sort') S[k] = ''; }); S.q = ''; $('#q').value = ''; S.page = 0; refresh(); }
function renderActive() {
  const out = [];
  const chip = (txt, fn) => out.push(el('span', {className:'fchip'}, txt, el('button', {title:_('quitar este filtro'), textContent:'×', attrs:{'aria-label':_('quitar este filtro')}, onclick:fn})));
  if (S.q) chip(_('Busqueda: {q}', {q:S.q}), () => { S.q = ''; $('#q').value = ''; S.page = 0; refresh(); });
  for (const k of ['cat', 'project', 'tag', 'action', 'toolstatus', 'quality', 'origin']) if (S[k] && !(S.view === 'skills' && k === 'toolstatus')) {
    let v = S[k]; if (k === 'action') v = ACT[v] || v; if (k === 'origin') v = v.replace(/^(src|col|chat):/, '').replace(/^(guardados|chat|lista)$/, x => SRC[x]);
    chip((LBL[k] || _('Origen')) + ': ' + v, () => { S[k] = ''; S.page = 0; refresh(); });
  }
  if (out.length) out.push(el('button', {id:'clear', textContent:_('✕ Limpiar filtros'), title:_('Quitar todos los filtros'), onclick:clearAll}));
  $('#active').replaceChildren(...out);
}
function renderBanner() {
  const m = S.meta, b = $('#banner');
  if (S.view === 'useful' && m && m.total > m.useful) {
    b.replaceChildren(el('div', {className:'banner'},
      el('span', {textContent:_('"Lo util" oculta {n} reels (valor 0, "sin valor" o sin ficha).', {n:m.total - m.useful})}),
      el('button', {textContent:_('Ver todos'), onclick:() => { S.view = 'all'; S.page = 0; refresh(); }})));
  } else b.replaceChildren();
}
const params = extra => new URLSearchParams({q:S.q, cat:S.cat, origin:S.origin, sort:S.sort, tag:S.tag, project:S.project, action:S.action, toolstatus:S.toolstatus, view:S.view, ...extra});
async function load(append) {
  document.body.classList.toggle('skillsview', S.view === 'skills');
  if (S.view === 'skills') return loadSkills();
  const id = ++reqId;
  const r = await api('/api/reels?' + params({page:S.page, size:SIZE, group:S.group}));
  if (id !== reqId) return;  // llego tarde: otra busqueda mas nueva ya esta en marcha
  S.total = r.total; S.groups = r.groups || {};
  S.items = append ? S.items.concat(r.items) : r.items;
  render();
}
const SORT_REELS = [['value', _('Mas valiosos primero')], ['saved', _('Mas recientes')], ['conf', _('Menos seguros primero')], ['uploader', _('Por cuenta')]];
const SORT_SKILLS = [['mentions', _('Mas mencionados (hype)')], ['stars', _('Mas estrellas (valor)')], ['pushed', _('Ultimo commit mas reciente')], ['name', _('Por nombre')]];
function setSortOptions() {
  const skills = S.view === 'skills'; $('#quality').style.display = skills ? '' : 'none';
  const want = skills ? SORT_SKILLS : SORT_REELS;
  if (S.sortFor !== skills) {
    const first = S.sortFor === undefined && want.some(w => w[0] === S.sort);
    S.sortFor = skills; if (!first) S.sort = want[0][0];
    $('#sort').replaceChildren(...want.map(([v, t]) => el('option', {value:v, textContent:t})));
  }
  $('#sort').value = S.sort;
}
const refresh = async () => { closePop(); setSortOptions(); S.sel = -1; saveState(true); $('#group').value = S.group; await loadMeta(); syncFilterUI(); await load(false); };
const refreshNoPush = async () => { closePop(); setSortOptions(); S.sel = -1; $('#group').value = S.group; await loadMeta(); syncFilterUI(); await load(false); };

// ---- Skills
async function loadSkills() {
  const id = ++reqId;
  const r = await api('/api/skills');
  if (id !== reqId) return;
  S.skills = r.tools;
  if (S.nskills !== r.tools.length) S.nskills = r.tools.length;
  renderTabs(); renderViews();
  renderSkills();
}
const parseD = d => new Date(String(d).replace(' ', 'T'));
const daysSince = d => d ? Math.floor((Date.now() - parseD(d).getTime()) / 864e5) : null;
const ago = d => { const n = daysSince(d); if (n === null || isNaN(n)) return ''; if (n < 1) return _('hoy'); if (n < 31) return _('hace {n} d', {n});
  if (n < 365) { const mo = Math.round(n / 30); return mo <= 1 ? _('hace 1 mes') : _('hace {n} meses', {n:mo}); }
  const y = (n / 365).toFixed(1).replace('.0', ''); return y === '1' ? _('hace 1 ano') : _('hace {n} anos', {n:y}); };
const kfmt = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + 'k' : String(n);
function lifeInfo(t) {  // hype (cuanto suena en tus reels) vs valor (cuanta vida y gente tiene el repo)
  if (t.stars < 0 && !t.pushed_at) return null;
  const quiet = daysSince(t.pushed_at), solid = t.stars >= 1000 && quiet !== null && quiet <= 90 && t.repo_state !== 'archivado';
  const hype = t.count >= 2 && (t.stars < 500 || (quiet !== null && quiet > 180) || t.repo_state === 'archivado');
  return {solid, hype};
}
const TS = {sirve:[_('me sirve'), '✅'], instalado:[_('lo instale'), '🛠'], no_sirve:[_('no me sirve'), '🚫']};
function skillCard(t) {
  const set = async st => { await api('/api/tool/' + t.key, {status:t.status === st ? '' : st, name:t.name}); loadSkills(); };
  const li = lifeInfo(t);
  const rl = el('ul', {className:'rl'}, ...t.reels.map(r => el('li', {},
    el('a', {href:r.url, target:'_blank', rel:'noopener', textContent:'@' + (r.uploader || _('desconocido'))}),
    el('span', {className:'w', textContent:' — ' + r.what + (r.category !== t.category ? '  [' + r.category + ']' : '')}))));
  const info = el('div', {className:'sinfo' + (t.info ? '' : ' noinfo'), textContent:t.info || _('Sin mas info todavia.')});
  if (t.info) info.onclick = () => info.classList.toggle('open');
  const seg = el('div', {className:'seg', attrs:{role:'group', 'aria-label':_('Herramientas')}}, ...Object.entries(TS).map(([st, [lbl, ic]]) =>
    el('button', {className:'tsb' + (t.status === st ? ' on ts-' + st : ''), textContent:ic + ' ' + lbl, attrs:{'aria-pressed':String(t.status === st)}, onclick:() => set(st)})));
  const menu = moreBtn(() => {
    const cs = el('select', {}, ...S.meta.categories.map(n => el('option', {value:n, textContent:n}))); cs.value = t.category;
    cs.onchange = async () => { closePop(); await api('/api/tool/' + t.key, {category:cs.value, name:t.name}); loadSkills(); };
    return [popLbl(_('Categoria')), cs, popLbl(_('Proyecto')), projSelect(t.project, async v => { closePop(); await api('/api/tool/' + t.key, {project:v, name:t.name}); loadSkills(); }),
      el('div', {className:'hr'}), popItem(_('⌕ ver reels con esta herramienta'), () => { S.q = t.name; $('#q').value = t.name; S.view = 'all'; S.lastView = 'all'; S.page = 0; window.scrollTo({top:0}); refresh(); })];
  });
  return el('div', {className:'skill'},
    el('div', {className:'sk-top'},
      el('span', {className:'sn2', textContent:(t.status ? TS[t.status][1] + ' ' : '') + t.name}),
      ...(li && li.solid ? [el('span', {className:'badge good big', title:_('mas de 1.000 estrellas y movimiento en los ultimos 90 dias'), textContent:_('💎 solido')})] : []),
      ...(li && li.hype ? [el('span', {className:'badge warn big', title:_('suena en 2+ reels pero tiene pocas estrellas o lleva meses sin cambios'), textContent:_('⚠ posible hype')})] : []),
      ...(t.repo_state === 'archivado' ? [el('span', {className:'badge warn', textContent:_('archivado')})] : []),
      ...(t.repo_state === 'no_existe' ? [el('span', {className:'badge warn', textContent:_('repo no existe')})] : []),
      el('span', {className:'badge', textContent:t.count === 1 ? _('{n} reel', {n:t.count}) : _('{n} reels', {n:t.count})}),
      ...(t.url ? [el('a', {href:t.url, target:'_blank', rel:'noopener', textContent:'↗ ' + t.url.replace('https://', '')})] : []),
      el('span', {className:'grow'}), seg, menu),
    ...(li ? [el('div', {className:'life'},
      el('span', {textContent:'★ ' + (t.stars >= 0 ? kfmt(t.stars) : '?')}),
      el('span', {textContent:_('ultimo commit {when}', {when:ago(t.pushed_at)})}),
      el('span', {textContent:_('creado {when}', {when:ago(t.created_at)})}),
      el('span', {textContent:t.count === 1 ? _('{n} mencion en tus reels', {n:t.count}) : _('{n} menciones en tus reels', {n:t.count})}))] : []),
    info,
    el('details', {}, el('summary', {textContent:_('Salio de estos reels ({n})', {n:t.count})}), rl));
}
function qualityOk(t) {
  if (!S.quality) return true;
  const li = lifeInfo(t);
  return S.quality === 'nodata' ? !li : !!(li && li[S.quality]);
}
function renderSkills() {
  const w = words();
  let ts = (S.skills || []).filter(t => (!S.skstat || (S.skstat === 'none' ? !t.status : t.status === S.skstat)) && qualityOk(t) && (!S.cat || t.category === S.cat) && (!S.project || t.project === S.project) &&
    w.every(x => (t.name + ' ' + t.info).toLowerCase().includes(x.toLowerCase())));
  const byName = (a, b) => a.name.localeCompare(b.name);
  const cmp = {name: byName,
    stars: (a, b) => b.stars - a.stars || byName(a, b),
    pushed: (a, b) => (b.pushed_at || '').localeCompare(a.pushed_at || '') || byName(a, b),
    mentions: (a, b) => b.count - a.count || byName(a, b)}[S.sort] || byName;
  ts.sort(cmp);
  const by = {};
  ts.forEach(t => (by[t.project || 'Sin proyecto'] = by[t.project || 'Sin proyecto'] || []).push(t));
  const order = [...S.meta.project_list, 'Sin proyecto'];
  const cats = Object.keys(by).sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const out = [];
  for (const c of cats) {
    const main = by[c].filter(t => !t.base && (t.info || t.url)), base = by[c].filter(t => t.base), none = by[c].filter(t => !t.base && !t.info && !t.url);
    out.push(el('h2', {className:'sec'}, c === 'Sin proyecto' ? _('Sin proyecto') : c, el('span', {className:'count', textContent:by[c].length})));
    out.push(...main.map(skillCard));
    if (base.length) out.push(el('details', {className:'fold'}, el('summary', {textContent:_('Plataformas base ({n})', {n:base.length})}), ...base.map(skillCard)));
    if (none.length) out.push(el('details', {className:'fold'}, el('summary', {textContent:_('Sin info todavia ({n})', {n:none.length})}), ...none.map(skillCard)));
  }
  const nsolid = ts.filter(t => (lifeInfo(t) || {}).solid).length, nhype = ts.filter(t => (lifeInfo(t) || {}).hype).length, nnone = ts.filter(t => !lifeInfo(t)).length;
  out.unshift(el('div', {className:'sumline'}, el('span', {textContent:_('💎 {a} solidas · ⚠ {b} posible hype · {c} sin datos de repo', {a:nsolid, b:nhype, c:nnone})}),
    el('a', {href:'/api/skills.md', download:'skills.md', textContent:_('⬇ Exportar Markdown')})));
  $('#list').replaceChildren(...(ts.length ? out : [el('div', {className:'empty-all', textContent:S.skstat === 'none' ? _('No quedan herramientas por decidir. 🎉') : _('No hay skills con estos filtros.')})]));
  $('#more').replaceChildren(document.createTextNode(_('{n} herramientas, cada una una sola vez', {n:ts.length})));
  renderSide(); renderActive();
}

// ---- lista de reels (tarjetas / lista / galeria)
const isList = () => S.layout === 'list' && window.innerWidth >= 1000;
const isGrid = () => S.layout === 'grid';
const PFX = () => isList() ? 'r-' : isGrid() ? 't-' : 'c-';
const mk = (it, i) => isList() ? row(it, i) : isGrid() ? tile(it, i) : card(it, i);
function tile(it, idx) {
  const f = it.ficha, fin = it.todo;
  const im = el('div', {className:'im'}, it.thumb ? el('img', {src:'/thumbs/' + it.code + '.jpg', loading:'lazy', alt:''}) : el('div', {className:'ph', textContent:titleOf(it)}));
  const t = el('div', {className:'tile' + (fin ? ' fin' : ''), id:'t-' + it.code, title:titleOf(it)}, im,
    el('div', {className:'ov'}, ...(f ? [el('span', {className:'st', textContent:'★'.repeat(f.value) + '☆'.repeat(3 - f.value)}),
      el('span', {className:'act a-' + f.action, textContent:(ACT_SEL[f.action] || f.action)})] : [])),
    el('input', {type:'checkbox', className:'chk', checked:S.checked.has(it.code), title:_('seleccionar (con Mayus eliges un rango)'),
      onclick:e => { e.stopPropagation(); toggleCheck(idx, e); }}),
    el('div', {className:'tt', textContent:(it.favorite ? '⭐ ' : '') + (fin === 'hecho' ? '✓ ' : fin === 'descartado' ? '✕ ' : '') + titleOf(it)}));
  t.dataset.code = it.code;
  t.onclick = () => { select(idx, false); openModal(idx); };
  return t;
}
function openModal(i) {
  const it = S.items[i]; if (!it) return;
  S.modal = i;
  $('#mbox').replaceChildren(
    el('div', {className:'mnav'}, el('button', {textContent:_('← anterior (k)'), onclick:() => stepModal(-1)}), el('span', {textContent:_('{i} / {n}  ·  Esc cierra', {i:i + 1, n:S.items.length})}),
      el('button', {textContent:_('siguiente (j) →'), onclick:() => stepModal(1)})),
    card(it, i, {open:true}));
  $('#modal').classList.add('on');
}
function closeModal() { S.modal = -1; $('#modal').classList.remove('on'); $('#mbox').replaceChildren(); }
function stepModal(d) { const j = nextVisible(S.sel, d); if (j !== S.sel) { select(j, true); openModal(j); } }
const grpOf = it => it.group === undefined ? '' : it.group;
function nextVisible(from, d) {
  let j = from + d;
  while (j >= 0 && j < S.items.length) { if (!S.group || !S.collapsed.has(grpOf(S.items[j]))) return j; j += d; }
  return from;
}
const GNAME = it => ({cat:g => g || _('Sin categoria'), project:g => g || _('Sin proyecto'), action:g => ACT[g] || g || _('Sin ficha')}[S.group]);
function titleOf(it) {
  const t = it.ficha ? it.ficha.what : (it.caption || it.note || _('(sin descripcion)'));
  const first = t.split(/\n| — |\. (?=[A-Z0-9])/)[0].replace(/\s+/g, ' ').trim();
  return first.length > 140 ? first.slice(0, 137) + '…' : first;
}
function row(it, idx) {
  const f = it.ficha, fin = it.todo;
  const r = el('div', {className:'rowi' + (fin ? ' fin' : ''), id:'r-' + it.code, title:titleOf(it)},
    el('input', {type:'checkbox', className:'chk', checked:S.checked.has(it.code), title:_('seleccionar (con Mayus eliges un rango)'),
      onclick:e => { e.stopPropagation(); toggleCheck(idx, e); }}),
    el('span', {className:'st', textContent:f ? '★'.repeat(f.value) + '☆'.repeat(3 - f.value) : '·'}),
    ...(f ? [el('span', {className:'act a-' + f.action, textContent:(ACT_SEL[f.action] || f.action)})] : []),
    el('span', {className:'ti', textContent:(it.favorite ? '⭐ ' : '') + (fin === 'hecho' ? '✓ ' : fin === 'descartado' ? '✕ ' : '') + titleOf(it)}),
    el('span', {className:'rc', textContent:it.category}));
  r.dataset.code = it.code;
  r.onclick = () => select(idx, false);
  return r;
}
function render() {
  document.body.classList.toggle('lay-list', isList());
  document.body.classList.toggle('lay-grid', isGrid());
  setLayoutBtn();
  const list = $('#list');
  renderBanner();
  if (!S.items.length) {
    const nFichas = S.meta ? S.meta.actions.reduce((a, x) => a + x.count, 0) : 1;
    list.replaceChildren(el('div', {className:'empty-all', textContent:S.view === 'todo' ? (nFichas ? _('No queda nada por hacer. 🎉') : _('Todavia no hay fichas. Usa "Anadir > Preparar fichas" y escribe /fichas en Claude Code; mientras, mira "Todos".')) : _('No hay reels con estos filtros.')}));
    $('#detail').replaceChildren();
    $('#more').replaceChildren(); renderBulk();
    return;
  }
  if (S.group) {
    const out = []; let cur = null, body = null;
    const gname = GNAME();
    S.items.forEach((it, i) => {
      const g = grpOf(it);
      if (g !== cur || !body) {
        cur = g; const hid = S.collapsed.has(g);
        const n = (S.groups || {})[g];
        out.push(el('div', {className:'gh', onclick:() => { S.collapsed.has(g) ? S.collapsed.delete(g) : S.collapsed.add(g); render(); }},
          el('span', {className:'ar', textContent:hid ? '▸' : '▾'}), el('span', {textContent:gname(g)}), el('span', {className:'n', textContent:n === undefined ? '' : _('{n} reels', {n})})));
        body = el('div', {className:'gbody' + (hid ? ' hid' : '')}); out.push(body);
      }
      body.append(mk(it, i));
    });
    list.replaceChildren(...out);
  } else list.replaceChildren(el('div', {className:'gbody'}, ...S.items.map(mk)));
  const rest = S.total - S.items.length;
  const more = $('#more');
  more.replaceChildren(...(rest > 0 ? [el('button', {textContent:_('Cargar {n} mas (quedan {rest})', {n:Math.min(rest, SIZE), rest}), onclick:() => { S.page++; load(true); }})]
                                    : [document.createTextNode(_('{n} reels', {n:S.total}))]));
  if (isList() && (S.sel < 0 || S.sel >= S.items.length)) S.sel = 0;
  if (S.modal >= 0 && S.modal < S.items.length) openModal(S.modal); else closeModal();
  select(S.sel, false);
  renderBulk();
}
let wasList = null;
window.addEventListener('resize', () => { const n = isList(); if (wasList !== null && n !== wasList && S.items.length) render(); wasList = n; });
wasList = isList();

// ---- seleccion multiple + acciones en bloque
function toggleCheck(idx, e) {
  const code = S.items[idx].code, on = !S.checked.has(code);
  if (e && e.shiftKey && S.lastChk >= 0) {
    const [a, b] = [Math.min(S.lastChk, idx), Math.max(S.lastChk, idx)];
    for (let k = a; k <= b; k++) S.checked[on ? 'add' : 'delete'](S.items[k].code);
  } else S.checked[on ? 'add' : 'delete'](code);
  S.lastChk = idx; syncChecks(); renderBulk();
}
function syncChecks() { document.querySelectorAll('input.chk').forEach(c => { const code = (c.closest('[data-code]') || {dataset:{}}).dataset.code; if (code) c.checked = S.checked.has(code); }); }
async function bulk(change) {
  const codes = [...S.checked];
  if (!codes.length) return;
  try { await api('/api/bulk', {codes, change}); } catch (e) { toast(_('No se pudo aplicar: {e}', {e:e.message})); return; }
  S.checked.clear(); S.lastChk = -1; await refresh();
}
function renderBulk() {
  const b = $('#bulk'), n = S.checked.size;
  b.classList.toggle('on', n > 0);
  if (!n) { b.replaceChildren(); return; }
  const catSel = el('select', {title:_('cambiar categoria de los seleccionados')}, el('option', {value:'', textContent:_('Categoria…')}), ...S.meta.categories.map(c => el('option', {value:c, textContent:c})));
  catSel.onchange = () => catSel.value && bulk({category:catSel.value});
  const prSel = el('select', {title:_('cambiar proyecto')}, el('option', {value:'-', textContent:_('Proyecto…')}), el('option', {value:'', textContent:_('(sin proyecto)')}), ...S.meta.project_list.map(c => el('option', {value:c, textContent:c})));
  prSel.onchange = () => prSel.value !== '-' && bulk({project:prSel.value});
  b.replaceChildren(el('span', {className:'bn', textContent:n === 1 ? _('{n} seleccionado', {n}) : _('{n} seleccionados', {n})}), catSel, prSel,
    el('button', {textContent:_('+ etiqueta'), onclick:() => { const t = prompt(_('Etiqueta para los {n} reels seleccionados:', {n})); if (t && t.trim()) bulk({add_tag:t.trim()}); }}),
    el('button', {className:'tdn', textContent:_('✓ hecho'), onclick:() => bulk({todo:'hecho'})}),
    el('button', {className:'tds', textContent:_('✕ descartar'), onclick:() => bulk({todo:'descartado'})}),
    el('button', {textContent:_('visto'), onclick:() => bulk({seen:true})}),
    el('button', {textContent:_('todos los visibles'), onclick:() => { S.items.forEach(i => S.checked.add(i.code)); syncChecks(); renderBulk(); }}),
    el('button', {textContent:_('limpiar'), onclick:() => { S.checked.clear(); syncChecks(); renderBulk(); }}));
}

// ---- tarjeta
function toolChip(t, it, tp) {
  const b = el('button', {className:'badge toolchip' + (t.status ? ' ts-' + t.status : ''),
    textContent:(t.status ? TS[t.status][1] + ' ' : '') + t.name, title:_('ver info y marcar si te sirve')});
  b.onclick = e => { e.stopPropagation(); const pn = document.getElementById(tp);
    pn.dataset.open === t.key ? (pn.replaceChildren(), delete pn.dataset.open) : showTool(pn, t, it); };
  return b;
}
function showTool(pn, t, it) {
  pn.dataset.open = t.key;
  const set = async st => {
    const v = t.status === st ? '' : st;  // clic otra vez = quitar
    await api('/api/tool/' + t.key, {status:v, name:t.name});
    await refresh();
  };
  pn.replaceChildren(
    el('div', {className:'tname', textContent:t.name}),
    el('div', {className:'tinfo', textContent:t.info || _('Sin mas info todavia. Pidemela y la busco.')}),
    ...(t.url ? [el('a', {href:t.url, target:'_blank', rel:'noopener', textContent:'↗ ' + t.url.replace('https://', '')})] : []),
    el('div', {className:'bar', style:'margin-top:.4rem'}, ...Object.entries(TS).map(([st, [lbl, ic]]) =>
      el('button', {className:'tsb' + (t.status === st ? ' on ts-' + st : ''), textContent:ic + ' ' + lbl, onclick:() => set(st)})),
      el('button', {className:'mini', textContent:_('⌕ ver reels con esta herramienta'), onclick:() => { T.active && closeTriage(true); S.q = t.name; $('#q').value = t.name; S.page = 0; window.scrollTo({top:0}); refresh(); }})));
}
function projSelect(cur, onchange) {
  const sel = el('select', {className:'projsel' + (cur ? ' on' : ''), title:_('proyecto al que pertenece')},
    el('option', {value:'', textContent:_('Sin proyecto')}), ...S.meta.project_list.map(n => el('option', {value:n, textContent:_('Proyecto: {n}', {n})})));
  sel.value = cur || '';
  sel.onchange = () => onchange(sel.value);
  return sel;
}
function markSeen(it) {  // lo abriste: queda visto sin que tengas que marcarlo
  if (it.seen) return;
  it.seen = true;
  api('/api/reel/' + it.code, {seen:true}).catch(() => { it.seen = false; });
}
function cardMenu(it, c) {
  const cs = el('select', {}, ...S.meta.categories.map(n => el('option', {value:n, textContent:n}))); cs.value = it.category;
  cs.onchange = () => { closePop(); save(it, {category:cs.value}); };
  return [popLbl(_('Categoria')), cs,
    it.manual ? popItem(_('quitar correccion'), () => save(it, {category:''})) : popItem(_('✓ confirmar categoria (c)'), () => save(it, {category:it.category})),
    popItem(_('ver solo "{c}"', {c:it.category}), () => { T.active && closeTriage(true); S.cat = it.category; S.page = 0; window.scrollTo({top:0}); refresh(); }),
    el('div', {className:'hr'}),
    popItem(it.seen ? _('marcar como no visto (v)') : _('marcar como visto (v)'), () => save(it, {seen:!it.seen})),
    popItem(_('nota'), () => toggleNote(c, it)),
    popItem(_('+ etiqueta'), () => addTag(it)),
    popItem(_('abrir en Instagram (o)'), () => window.open(it.url, '_blank', 'noopener'))];
}
function card(it, idx, opts = {}) {
  const tri = !!opts.triage;
  const tp = (tri ? 'tq-' : 'tp-') + it.code;
  const c = el('div', {className:'card' + (it.todo ? ' fin' : ''), id:(tri ? 'x-' : 'c-') + it.code});
  if (!tri) c.onclick = () => select(idx, false);
  c.dataset.code = it.code;
  const thumbImg = it.thumb ? el('img', {className:'cthumb', src:'/thumbs/' + it.code + '.jpg', loading:'lazy', alt:''}) : null;
  const head = el('div', {className:'head'},
    ...(tri ? [] : [el('input', {type:'checkbox', className:'chk', checked:S.checked.has(it.code), title:_('seleccionar (con Mayus eliges un rango)'),
      onclick:e => { e.stopPropagation(); toggleCheck(idx, e); }})]),
    el('span', {className:'who'}, el('a', {href:it.url, target:'_blank', rel:'noopener', textContent:'@' + (it.uploader || _('desconocido'))})),
    ...(it.kind !== 'reel' ? [el('span', {className:'badge', textContent:_('publicacion (no video)')})] : []),
    el('a', {href:it.url, target:'_blank', rel:'noopener', className:'badge', title:_('abrir este reel en Instagram'), textContent:_('↗ Instagram')}),
    el('span', {className:'date', title:it.saved_at, textContent:ago(it.saved_at) || it.saved_at}));
  const f = it.ficha;
  const fich = !f ? null : el('div', {className:'ficha' + (f.action === 'nada' ? ' nada' : '')},
    el('div', {className:'bar'},
      actSelect(it),
      starsEl(it),
      projSelect(f.project, v => save(it, {project:v})),
      ...f.tools.map(t => toolChip(t, it, tp))),
    el('div', {className:'toolpanel', id:tp}),
    el('div', {className:'what'}, ...hl(f.what)),
    ...(f.use ? [el('div', {className:'use', textContent:'→ ' + f.use})] : []));
  let moreB = null, extra = null;
  const hasTx = !!(it.transcript && it.transcript.trim()), hasFr = (it.frames || []).length > 0;
  const orig = [it.caption, it.note].filter(Boolean).join('\n\n');
  const longWhat = f && f.what.length > 230;
  const hasTools = !!(f && f.tools && f.tools.length);
  if (f && (longWhat || hasTx || hasFr || hasTools || orig)) {
    extra = el('div', {className:'extra'});
    let filled = false;
    const fill = () => { if (filled) return; filled = true;
      if (orig) extra.append(el('h4', {textContent:_('Descripcion original')}), el('div', {className:'tx'}, ...hl(orig)));
      if (hasTx) extra.append(el('h4', {textContent:_('Transcripcion del audio')}), el('div', {className:'tx'}, ...hl(it.transcript)));
      if (hasTools) { const box = el('div', {className:'rel'}); extra.append(el('h4', {textContent:_('Reels parecidos (comparten herramientas)')}), box);
        api('/api/related/' + it.code).then(r => {
          if (!r.items.length) { box.append(el('div', {className:'mini', textContent:_('Ninguno por ahora.')})); return; }
          box.replaceChildren(...r.items.map(x => el('div', {className:'ri'},
            el('span', {className:'st', style:'color:var(--star)', textContent:'★'.repeat(x.value) + '☆'.repeat(3 - x.value)}),
            el('span', {className:'t', title:x.what, textContent:x.what}),
            el('span', {className:'mini', textContent:x.category + ' · ' + _('{n} en comun', {n:x.shared})}),
            el('button', {className:'mini', textContent:_('ver aqui'), onclick:e => { e.stopPropagation(); T.active && closeTriage(true); closeModal(); S.q = x.code; $('#q').value = x.code; S.view = 'all'; S.page = 0; window.scrollTo({top:0}); refresh(); }}),
            el('a', {href:x.url, target:'_blank', rel:'noopener', textContent:'↗'}))));
        }).catch(() => {}); }
      if (hasFr) extra.append(el('h4', {textContent:_('Fotogramas (texto en pantalla)')}), ...it.frames.map(n => el('img', {loading:'lazy', src:'/frames/' + it.code + '/' + n, alt:_('fotogramas de {code}', {code:it.code})})));
    };
    const tog = () => { const open = c.classList.toggle('open'); if (open) { fill(); markSeen(it); } moreB.textContent = open ? _('ver menos ▴') : _('ver mas ▾'); };
    moreB = el('button', {className:'morebtn', textContent:_('ver mas ▾'), onclick:e => { e.stopPropagation(); tog(); }});
    c.toggleMore = tog;
    const w = fich && fich.querySelector('.what'); if (w) w.onclick = e => { e.stopPropagation(); tog(); };
  }
  let snip = null;
  const qw = words();
  if (qw.length && hasTx) {
    const low = it.transcript.toLowerCase(), hit = qw.map(x => low.indexOf(x.toLowerCase())).filter(i => i >= 0).sort((a, b) => a - b)[0];
    const inMain = qw.some(x => ((it.ficha ? it.ficha.what + ' ' + it.ficha.use : '') + ' ' + it.caption + ' ' + it.note).toLowerCase().includes(x.toLowerCase()));
    if (hit !== undefined && !inMain) snip = el('div', {className:'snip'}, el('b', {textContent:_('en la transcripcion: ')}), ...hl('…' + it.transcript.slice(Math.max(0, hit - 60), hit + 140).replace(/\s+/g, ' ') + '…'));
  }
  let text = null;
  if (!f) {  // sin ficha no hay resumen: se muestra la descripcion original
    const body = it.caption || it.note;
    text = el('div', {className:'text' + (body ? '' : ' empty')}, ...(body ? hl(body) : [document.createTextNode(_('(sin descripcion en el export)'))]));
    if (body) text.onclick = () => text.classList.toggle('open');
  }
  // pie: categoria a la izquierda; hecho / descartar / favorito / mas a la derecha
  const catB = el('button', {className:'catpill' + (it.manual ? ' manual' : '') + (!it.manual && it.confidence < 0.5 ? ' low' : ''), textContent:it.category,
    title:(it.manual ? _('Corregido por ti') : _('Automatico, confianza {n}%', {n:Math.round(it.confidence * 100)})) + ' · ' + _('clic: ver solo esta categoria'),
    onclick:e => { e.stopPropagation(); T.active && closeTriage(true); S.cat = it.category; S.page = 0; window.scrollTo({top:0}); refresh(); }});
  const fr = el('div', {className:'fr'});
  if (!tri) {
    if (it.ficha) {
      if (it.todo) fr.append(el('span', {className:'fin-tag', textContent:it.todo === 'hecho' ? _('✓ hecho') : _('✕ descartado')}),
        el('button', {className:'mini', textContent:_('reabrir'), onclick:e => { e.stopPropagation(); save(it, {todo:''}); }}));
      else fr.append(el('button', {className:'btn-done', textContent:_('✓ hecho'), title:_('ya lo probe/lei (d)'), onclick:e => { e.stopPropagation(); save(it, {todo:'hecho'}); }}),
        el('button', {className:'btn-skip', textContent:_('✕ descartar'), title:_('no me interesa (x)'), onclick:e => { e.stopPropagation(); save(it, {todo:'descartado'}); }}));
    }
    fr.append(el('button', {className:'iconbtn fav' + (it.favorite ? ' on' : ''), textContent:it.favorite ? '★' : '☆', title:_('favorito (f)'), attrs:{'aria-label':_('favorito (f)'), 'aria-pressed':String(!!it.favorite)},
      onclick:e => { e.stopPropagation(); save(it, {favorite:!it.favorite}); }}));
  }
  fr.append(moreBtn(() => cardMenu(it, c)));
  const foot = el('div', {className:'foot'}, el('div', {className:'fl'}, catB,
    ...it.tags.map(t => el('button', {className:'tag', textContent:'#' + t, title:_('clic: filtrar · doble clic: quitar'),
      onclick:() => { T.active && closeTriage(true); S.tag = t; S.page = 0; refresh(); }, ondblclick:() => save(it, {tags:it.tags.filter(x => x !== t)})}))), fr);
  const ap = el('div', {className:'ap'}, ...it.apariciones.map(a =>
    el('span', {textContent:({coleccion:'📁 ', chat:'💬 ', guardados:'🔖 '}[a.kind] || '') + a.label})));
  if (thumbImg) c.append(thumbImg);
  c.append(head);
  if (fich) c.append(fich);
  if (snip) c.append(snip);
  if (moreB) c.append(moreB, extra);
  if (text) c.append(text);
  c.append(foot);
  if (it.apariciones.length) c.append(ap);
  if (it.user_note) c.append(el('div', {className:'mini', style:'margin-top:.4rem', textContent:'📝 ' + it.user_note}));
  if (opts.open && c.toggleMore) c.toggleMore();
  if (tri) T.card = c;
  return c;
}
function starsEl(it) {
  const f = it.ficha;
  return el('span', {title:_('valor 0-3: clic para cambiarlo')}, ...[1, 2, 3].map(n =>
    el('button', {className:'starbtn' + (n <= f.value ? '' : ' off'), textContent:n <= f.value ? '★' : '☆',
      onclick:e => { e.stopPropagation(); save(it, {value:f.value === n ? n - 1 : n}); }})));
}
function actSelect(it) {
  const f = it.ficha;
  const sel = el('select', {className:'actsel act a-' + f.action, title:_('que hacer con esto')},
    ...Object.entries(ACT_SEL).map(([k, v]) => el('option', {value:k, textContent:v, selected:k === f.action})));
  sel.onclick = e => e.stopPropagation();
  sel.onchange = e => { e.stopPropagation(); save(it, {action:sel.value}); };
  return sel;
}
function toggleNote(c, it) {
  const old = c.querySelector('textarea');
  if (old) return old.remove();
  const ta = el('textarea', {rows:3, value:it.user_note, placeholder:_('Tu nota (se guarda al salir del cuadro)')});
  ta.onblur = () => { if (ta.value !== it.user_note) save(it, {user_note:ta.value}); else ta.remove(); };
  c.append(ta); ta.focus();
}
function addTag(it) {
  const t = prompt(_('Etiqueta nueva para este reel (ej: probar, regalo, receta cena):'));
  if (t && t.trim()) save(it, {tags:[...it.tags, t.trim()]});
}
async function undoTodo(code) {
  try { await api('/api/reel/' + code, {todo:''}); await refresh(); } catch (e) { toast(_('No se pudo guardar: {e}', {e:e.message})); }
}
async function save(it, change) {
  closePop();
  try {
    const upd = await api('/api/reel/' + it.code, change);
    if (T.active) {  // dentro del triaje solo se actualiza la tarjeta que se ve; la lista se recarga al salir
      const k = T.items.findIndex(x => x.code === it.code);
      if (k >= 0) { T.items[k] = upd; if (k === T.i) renderTriage(); }
      loadMeta(); return;
    }
    if (change.todo && !it.todo) toast(change.todo === 'hecho' ? _('Marcado como hecho') : _('Descartado'), () => undoTodo(it.code));
    const i = S.items.findIndex(x => x.code === it.code);
    if (i >= 0 && S.view === 'todo' && upd.todo) {  // ya hecho/descartado: sale de "Para hacer"
      S.items.splice(i, 1); S.total--; S.checked.delete(it.code);
      S.sel = Math.min(i, S.items.length - 1); render(); loadMeta(); return;
    }
    if (i >= 0) {
      S.items[i] = upd;
      const old = $('#' + PFX() + it.code); if (old) old.replaceWith(mk(upd, i));
    }
    if (i === S.sel) select(i, false);
    if (S.modal === i) openModal(i);
    loadMeta();
  } catch (e) { toast(_('No se pudo guardar: {e}', {e:e.message})); }
}
function select(i, scroll = true) {
  document.querySelectorAll('.card.sel,.rowi.sel,.tile.sel').forEach(c => c.classList.remove('sel'));
  if (i < 0 || i >= S.items.length) { S.sel = -1; if (isList()) $('#detail').replaceChildren(); return; }
  S.sel = i;
  const it = S.items[i];
  if (isList()) {
    const r = $('#r-' + it.code);
    if (r) { r.classList.add('sel'); if (scroll) r.scrollIntoView({block:'nearest', behavior:'smooth'}); }
    const d = $('#detail');
    d.replaceChildren(card(it, i, {open:true}));
  } else {
    const c = $('#' + PFX() + it.code);
    if (c) { c.classList.add('sel'); if (scroll) c.scrollIntoView({block:isGrid() ? 'nearest' : 'center', behavior:'smooth'}); }
  }
}

// ---- triaje: una tarjeta a la vez, con el teclado
const T = {active:false, items:[], i:0, undo:[], n:{hecho:0, descartado:0, saltado:0}, busy:false, card:null};
async function openTriage() {
  if (S.view === 'skills' || T.active) return;
  toast(_('Preparando el triaje…'));
  let items = [], page = 0, total = Infinity;
  try {
    while (items.length < total && items.length < 600) {  // se baja todo de golpe: si se paginara, lo que se va marcando movería las paginas
      const r = await api('/api/reels?' + params({page, size:100, group:''}));
      total = r.total; if (!r.items.length) break;
      items = items.concat(r.items); page++;
    }
  } catch (e) { toast(_('No se pudo preparar el triaje: {e}', {e:e.message})); return; }
  items = items.filter(x => !x.todo);
  hideToast();
  if (!items.length) { toast(_('No hay nada que triar con estos filtros.')); return; }
  Object.assign(T, {active:true, items, i:0, undo:[], n:{hecho:0, descartado:0, saltado:0}, busy:false});
  closeModal(); closePop();
  document.body.style.overflow = 'hidden';
  $('#triage').classList.add('on');
  renderTriage();
}
function closeTriage(silent) {
  if (!T.active) return;
  T.active = false; T.card = null;
  $('#triage').classList.remove('on'); document.body.style.overflow = '';
  if (!silent) refresh();
}
function renderTriage() {
  closePop();
  const n = T.items.length, fin = T.i >= n, box = $('#tmain');
  $('#tcount').textContent = fin ? _('{n} / {n}', {n}) : _('{i} / {n}', {i:T.i + 1, n});
  $('#tprog').style.width = (Math.min(T.i, n) / n * 100) + '%';
  const btn = (label, key, cls, fn, dis) => el('button', {className:'big ' + cls, disabled:!!dis, onclick:fn}, label, el('kbd', {textContent:key}));
  if (fin) {
    box.replaceChildren(el('div', {className:'tdone'}, el('h2', {textContent:_('Triaje terminado 🎉')}),
      el('p', {textContent:_('{a} hechos · {b} descartados · {c} saltados', {a:T.n.hecho, b:T.n.descartado, c:T.n.saltado})}),
      el('p', {className:'mini', textContent:T.n.saltado ? _('Los saltados siguen en tu lista.') : ''})));
    $('#tbtns').replaceChildren(btn(_('← Anterior'), 'k', '', () => tAct('prev')), btn(_('Salir'), 'Esc', 'btn-done', () => closeTriage()));
    return;
  }
  const it = T.items[T.i];
  markSeen(it);
  box.replaceChildren(el('div', {className:'tcard'}, card(it, -1, {triage:true})));
  box.scrollTop = 0;
  $('#tbtns').replaceChildren(
    btn(_('← Anterior'), 'k', '', () => tAct('prev'), T.i === 0),
    btn(_('✕ Descartar'), 'x', 'btn-skip', () => tAct('discard'), !it.ficha),
    btn(it.favorite ? _('★ Favorito') : _('☆ Favorito'), 'f', 'fav' + (it.favorite ? ' on' : ''), () => tAct('fav')),
    btn(_('Saltar →'), 'j', '', () => tAct('skip')),
    btn(_('✓ Hecho'), 'd', 'btn-done', () => tAct('done'), !it.ficha));
}
async function tAct(kind) {
  if (T.busy) return;
  const it = T.items[T.i];
  if (kind === 'prev') { if (T.i > 0) { T.i--; renderTriage(); } return; }
  if (!it) return;
  if (kind === 'skip') { T.n.saltado++; T.undo.push({i:T.i, skip:true}); T.i++; renderTriage(); return; }
  T.busy = true;
  try {
    if (kind === 'fav') {
      const prev = !!it.favorite;
      T.items[T.i] = await api('/api/reel/' + it.code, {favorite:!prev});
      T.undo.push({i:T.i, change:{favorite:prev}}); renderTriage();
    } else {
      if (!it.ficha) { toast(_('Este reel aun no tiene ficha: no se puede marcar.')); return; }
      const todo = kind === 'done' ? 'hecho' : 'descartado';
      T.items[T.i] = await api('/api/reel/' + it.code, {todo});
      T.undo.push({i:T.i, change:{todo:''}}); T.n[todo]++; T.i++; renderTriage();
    }
  } catch (e) { toast(_('No se pudo guardar: {e}', {e:e.message})); }
  finally { T.busy = false; }
}
async function tUndo() {
  if (T.busy) return;
  const u = T.undo.pop();
  if (!u) { toast(_('Nada que deshacer.')); return; }
  if (u.skip) { T.n.saltado--; T.i = u.i; renderTriage(); return; }
  T.busy = true;
  try {
    const it = T.items[u.i], was = it.todo;
    T.items[u.i] = await api('/api/reel/' + it.code, u.change);
    if (u.change.todo === '' && was) T.n[was]--;
    T.i = u.i; renderTriage();
  } catch (e) { T.undo.push(u); toast(_('No se pudo guardar: {e}', {e:e.message})); }
  finally { T.busy = false; }
}
function triageKey(e) {
  const k = e.key;
  if (k === 'd' || k === 'h') tAct('done');
  else if (k === 'x') tAct('discard');
  else if (k === 'f') tAct('fav');
  else if (k === 'j' || k === 'ArrowRight') tAct('skip');
  else if (k === 'k' || k === 'ArrowLeft') tAct('prev');
  else if (k === 'z') tUndo();
  else if (k === 'e' || (k === 'Enter' && document.activeElement === document.body)) { if (T.card && T.card.toggleMore) { e.preventDefault(); T.card.toggleMore(); } }
  else if (k === 'o') { const it = T.items[T.i]; if (it) window.open(it.url, '_blank', 'noopener'); }
}
$('#texit').onclick = () => closeTriage();
$('#tundo').onclick = tUndo;

// ---- teclado y controles de la cabecera
document.addEventListener('keydown', e => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
  if (e.key === 'Escape') {
    if ($('#help').classList.contains('on')) { toggleHelp(false); return; }
    if (POP) { closePop(); return; }
    document.activeElement.blur();
    if (T.active) { closeTriage(); return; }
    if (S.modal >= 0) closeModal();
    return;
  }
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === '?') { e.preventDefault(); toggleHelp(); return; }
  if ($('#help').classList.contains('on')) return;
  if (T.active) { triageKey(e); return; }
  const it = S.items[S.sel];
  if (e.key === '/') { e.preventDefault(); $('#q').focus(); }
  else if (e.key === 't') openTriage();
  else if (e.key === 'j') { const j = nextVisible(S.sel, 1); select(j); if (S.modal >= 0) openModal(j); }
  else if (e.key === 'k') { const j = nextVisible(S.sel, -1); select(j); if (S.modal >= 0) openModal(j); }
  else if (e.key === 'Enter' && it && isGrid()) openModal(S.sel);
  else if (e.key === 'f' && it) save(it, {favorite:!it.favorite});
  else if (e.key === 'v' && it) save(it, {seen:!it.seen});
  else if ((e.key === 'd' || e.key === 'h') && it && it.ficha) save(it, {todo:it.todo === 'hecho' ? '' : 'hecho'});
  else if (e.key === 'x' && it && it.ficha) save(it, {todo:it.todo === 'descartado' ? '' : 'descartado'});
  else if (e.key === 'c' && it && !it.manual) { const i = S.sel; save(it, {category:it.category}).then(() => select(Math.min(i + 1, S.items.length - 1))); }
  else if (e.key === 'o' && it) window.open(it.url, '_blank', 'noopener');
  else if (e.key === ' ' && it && !isList()) { const c = $('#' + PFX() + it.code); if (c && c.toggleMore) { e.preventDefault(); c.toggleMore(); } }
});

$('#q').oninput = e => { clearTimeout(timer); timer = setTimeout(() => { S.q = e.target.value; saveState(); syncFilterUI(); renderActive(); S.page = 0; S.sel = -1; S.view === 'skills' ? renderSkills() : load(false); }, 150); };
for (const k of FKEYS) $('#' + k).onchange = e => { S[k] = e.target.value; S.page = 0; refresh(); };
$('#group').onchange = e => { S.group = e.target.value; S.collapsed.clear(); S.page = 0; refresh(); };
window.addEventListener('scroll', () => { $('#totop').style.display = window.scrollY > 600 ? '' : 'none'; });
$('#totop').onclick = () => window.scrollTo({top:0, behavior:'smooth'});
function setLayoutBtn() { document.querySelectorAll('#laygroup button').forEach(b => b.classList.toggle('on', b.dataset.lay === S.layout)); }
document.querySelectorAll('#laygroup button').forEach(b => b.onclick = () => { S.layout = b.dataset.lay; S.modal = -1; setLayoutBtn(); saveState(); S.sel = -1; render(); });
$('#modal').onclick = e => { if (e.target.id === 'modal') closeModal(); };
$('#filtbtn').onclick = () => { const o = $('#morefilters').classList.toggle('open'); $('#filtbtn').classList.toggle('on', o); S.filtOpen = o; fixHead(); };
$('#addbtn2').onclick = () => { const d = $('#addwrap'); d.open = !d.open; $('#addbtn2').classList.toggle('on', d.open); fixHead(); };
function fixHead() { document.documentElement.style.setProperty('--hh', $('header').offsetHeight + 'px'); }
new ResizeObserver(fixHead).observe($('header'));
let loadingMore = false;
new IntersectionObserver(es => { if (es[0].isIntersecting && S.view !== 'skills' && S.items.length && S.items.length < S.total && !loadingMore) {
  loadingMore = true; S.page++; load(true).finally(() => { loadingMore = false; }); } }, {rootMargin:'600px'}).observe($('#more'));

// ---- Anadir por enlace + cola
async function loadQueue() {
  let q;
  try { q = await api('/api/queue'); } catch (e) { return; }
  const box = $('#qpanel'); box.replaceChildren();
  const active = q.items.filter(i => !['listo', 'no disponible', 'sin contenido extraible', 'fallo repetido'].includes(i.state_key || i.state));
  const recent = q.items.slice(0, 6);
  if (!q.items.length) { S.qpoll = false; return; }
  const w = q.worker;
  let head = w.blocked_wait_s ? _('Instagram limito las descargas: la cola reintenta sola mas tarde.') : (w.running && w.current ? _('Procesando {c}...', {c:w.current}) : w.message);
  box.append(el('div', {textContent:_('Cola: {h}', {h:head})}));
  recent.forEach(i => box.append(el('div', {className:'qi'},
    el('a', {href:i.url, target:'_blank', rel:'noopener', textContent:i.code}),
    el('span', {textContent:'[' + i.category + '] ' + i.state + (i.uploader ? ' - @' + i.uploader : '')}))));
  S.qpoll = active.length > 0;
}
async function addLinks() {
  const t = $('#addtxt').value.trim();
  if (!t) return;
  try {
    const r = await api('/api/add', {text: t});
    $('#addtxt').value = '';
    const n = r.added.filter(a => a.new).length;
    alert(_('{t} enlaces: {a} nuevos, {b} ya estaban. Se procesan en segundo plano.', {t:r.added.length, a:n, b:r.added.length - n}));
    S.qpoll = true; loadQueue(); refresh();
  } catch (e) { alert(_('No se pudo anadir: {e}', {e:e.message})); }
}
$('#addbtn').addEventListener('click', addLinks);
$('#lotebtn').addEventListener('click', async () => {
  try {
    const r = await api('/api/lote', {limit: 15});
    alert(r.batch ? _('Lote listo: {batch} reels ({ready} en total esperan ficha{extra}).\n\nAbre Claude Code en la carpeta del proyecto y escribe:  /fichas\n\nCuando termine, pulsa recargar aqui.', {batch:r.batch, ready:r.ready, extra:r.waiting ? _(', {n} aun sin audio', {n:r.waiting}) : ''})
                       : _('No hay reels listos para ficha{extra}.', {extra:r.waiting ? _(' ({n} esperan que se baje su audio)', {n:r.waiting}) : ''}));
  } catch (e) { alert(_('No se pudo preparar: {e}', {e:e.message})); }
});
setInterval(() => { if (S.qpoll) loadQueue(); }, 8000);
trStatic();
$('#list').setAttribute('tabindex', '-1');
restoreState();
setLayoutBtn();
try {  // sin ninguna ficha todavia, "Para hacer" estaria vacio: se arranca en "Todos"
  const m0 = await api('/api/meta');
  if (S.view === 'todo' && m0.total > 0 && m0.actions.reduce((a, x) => a + x.count, 0) === 0) S.view = 'all';
} catch (e) {}
refresh();
loadQueue();
api('/api/skills').then(r => { S.nskills = r.tools.length; renderTabs(); }).catch(() => {});
