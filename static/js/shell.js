/*
  shell.js — menú lateral colapsable/overlay, paleta de búsqueda (Ctrl+K) y utilidades del
  encabezado de módulo. JavaScript nativo, sin frameworks. No reemplaza ni llama directamente
  nada de la lógica de cada módulo: para "abrir" un módulo, simplemente dispara un click()
  sobre el mismo botón .nav-item que ya existe (con su mismo onclick="switchModule(...)" o,
  en el caso del Asistente IA, onclick="toggleChatWidget()") — así nunca hay dos caminos
  distintos para la misma acción.

  Declarado sin IIFE (igual que el resto del script de index.html): las funciones quedan
  globales para que los atributos onclick= del HTML puedan llamarlas.
*/

const SHELL_SIDEBAR_STORAGE_KEY = 'mic-sidebar-expanded';

/* Grupo del menú al que pertenece cada módulo — usado solo para el breadcrumb del encabezado.
   Es informativo (texto), no cambia a qué apunta cada botón ni cómo navega switchModule. */
const SHELL_MODULE_GROUPS = {
  'module-inicio': 'Inicio',
  'module-distribucion': 'Distribución',
  'module-traslados': 'Distribución',
  'module-referencias-matriculadas': 'Distribución',
  'module-solicitud-unidades': 'Distribución',
  'module-sabana': 'Sábanas',
  'module-validacion-sabana-mto': 'Sábanas',
  'module-outlet': 'Sábanas',
  'module-devolucion': 'Operación',
  'module-planner-registro': 'Operación',
  'module-planner-gestion': 'Operación',
  'module-planner-graficos': 'Operación',
  'module-generador-solicitud': 'Operación',
  'module-agotados': 'Análisis',
  'module-agotados-compare': 'Análisis',
  'module-sales-analytics': 'Análisis',
  'module-solicitud-summary': 'Análisis',
  'module-validacion-pedidos': 'Análisis',
  'module-validacion-compromisos': 'Análisis',
  'module-clasificacion': 'Análisis',
  'module-consulta-curvas': 'Análisis',
  'module-almacenes': 'Análisis',
  'module-inv-tiendas': 'Análisis',
  'module-auditoria-minmax': 'Análisis',
  'module-tallaje-matriculado': 'Análisis',
  'module-trivia': 'Análisis',
  'module-ajustes': 'Configuración',
};

/* Llamada desde switchModule() (ver index.html) cada vez que cambia de módulo: actualiza el
   breadcrumb y muestra/oculta los botones "Lógica"/"Descargar plantilla" del encabezado, que
   solo tienen sentido en Distribución de Inventario. No decide la navegación en sí. */
function shellUpdateModuleHeader(moduleId, moduleTitle) {
  const groupEl = document.getElementById('breadcrumb-group');
  const moduleEl = document.getElementById('breadcrumb-module');
  const defaultChip = document.getElementById('breadcrumb-default-chip');
  const actions = document.getElementById('header-actions-distribucion');
  // Dos cosas distintas que antes coincidían por casualidad (Distribución de Inventario era el
  // módulo por defecto): el chip "Módulo por defecto" depende de cuál es hoy
  // SHELL_DEFAULT_MODULE_ID (Inicio); los botones "Lógica"/"Descargar plantilla" son propios de
  // Distribución de Inventario sin importar si es o no el default.
  const esElDefault = moduleId === SHELL_DEFAULT_MODULE_ID;
  const esDistribucion = moduleId === 'module-distribucion';

  if (groupEl) groupEl.textContent = SHELL_MODULE_GROUPS[moduleId] || 'Módulos';
  if (moduleEl) moduleEl.textContent = moduleTitle || '';
  if (defaultChip) defaultChip.style.display = esElDefault ? 'inline-flex' : 'none';
  if (actions) actions.style.display = esDistribucion ? 'flex' : 'none';
}

/* ── Módulo activo reflejado en la URL (#slug) ──
   El slug sale directo del data-target de cada botón (quitando el prefijo "module-"): no hay
   una segunda lista de slugs que mantener sincronizada con el menú/buscador. */

const SHELL_DEFAULT_MODULE_ID = 'module-inicio';
const SHELL_LAST_MODULE_STORAGE_KEY = 'ultimoModulo';

function shellSlugForModuleId(moduleId) {
  return (moduleId || '').replace(/^module-/, '');
}

function shellModuleIdForSlug(slug) {
  if (!slug) return null;
  const moduleId = 'module-' + slug;
  // Debe existir de verdad como panel navegable (descarta "reportes"/"planner", que solo
  // abren un acordeón y no tienen .module-panel propio).
  const panel = document.getElementById(moduleId);
  return (panel && panel.classList.contains('module-panel')) ? moduleId : null;
}

function shellSyncHashForModule(moduleId) {
  const slug = shellSlugForModuleId(moduleId);
  if (!slug) return;
  shellSafeSet(SHELL_LAST_MODULE_STORAGE_KEY, slug);
  // Idempotente: si la URL ya trae este mismo slug (p.ej. venimos de un hashchange por
  // atrás/adelante), no reescribe nada — evita una entrada de historial duplicada.
  const newHash = '#' + slug;
  if (location.hash !== newHash) location.hash = newHash;
}

// Encuentra el botón .nav-item real de ese módulo (el que llama switchModule) y lo "clickea" —
// mismo camino que un clic humano o que un resultado de la paleta de búsqueda. Si vive dentro
// de un acordeón cerrado (Reportes/Planner), lo abre primero para que quede visible en el menú.
function shellActivateModuleId(moduleId) {
  const btn = document.querySelector('.nav-item[data-target="' + moduleId + '"]');
  if (!btn) return false;
  if (btn.classList.contains('active')) return true; // ya está abierto, no reinicializar de más

  const submenu = btn.closest('.submenu');
  if (submenu && submenu.style.display === 'none' && typeof toggleSubmenu === 'function') {
    toggleSubmenu(submenu.id);
  }

  btn.click();
  return true;
}

function shellOpenModuleFromLocation() {
  const slugFromHash = location.hash ? location.hash.slice(1) : '';
  let moduleId = shellModuleIdForSlug(slugFromHash);

  if (!moduleId) {
    // Sin módulo válido en la URL: localStorage como respaldo (solo en ese caso, punto 3).
    const lastSlug = shellSafeGet(SHELL_LAST_MODULE_STORAGE_KEY);
    moduleId = shellModuleIdForSlug(lastSlug);
  }

  if (!moduleId) moduleId = SHELL_DEFAULT_MODULE_ID;

  const activated = shellActivateModuleId(moduleId);
  // Si el módulo resuelto YA estaba activo, shellActivateModuleId no hace click (no reinicializa
  // el módulo de más) y por lo tanto switchModule no corre — así que la URL nunca se corregiría
  // sola. Lo sincronizamos igual aquí, sea cual sea el motivo por el que llegamos a este moduleId.
  if (activated) shellSyncHashForModule(moduleId);
}

function shellInitHashRouting() {
  shellOpenModuleFromLocation();

  // Botones atrás/adelante del navegador: cambian location.hash solos, shellActivateModuleId
  // ya no hace nada si ese módulo ya está activo, así que no hay riesgo de bucle.
  window.addEventListener('hashchange', shellOpenModuleFromLocation);
}

function shellSafeGet(key) {
  try { return localStorage.getItem(key); } catch (e) { return null; }
}

function shellSafeSet(key, value) {
  try { localStorage.setItem(key, value); } catch (e) { /* almacenamiento no disponible: no pasa nada */ }
}

function shellNormalize(str) {
  return (str || '')
    .toString()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}

/* ── Menú lateral: colapsar / expandir ── */

function shellSetSidebarExpanded(expanded) {
  const sidebar = document.getElementById('app-sidebar');
  const btn = document.getElementById('btn-toggle-sidebar');
  if (!sidebar) return;
  sidebar.classList.toggle('expanded', expanded);
  if (btn) btn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
  shellSafeSet(SHELL_SIDEBAR_STORAGE_KEY, expanded ? '1' : '0');
}

function shellToggleSidebar() {
  const sidebar = document.getElementById('app-sidebar');
  if (!sidebar) return;
  shellSetSidebarExpanded(!sidebar.classList.contains('expanded'));
}

function shellInitSidebar() {
  const sidebar = document.getElementById('app-sidebar');
  if (!sidebar) return;

  if (shellSafeGet(SHELL_SIDEBAR_STORAGE_KEY) === '1') {
    shellSetSidebarExpanded(true);
  }

  // Cerrar al hacer clic fuera (en el scrim) o con Esc.
  const scrim = document.getElementById('sidebar-scrim');
  if (scrim) scrim.addEventListener('click', () => shellSetSidebarExpanded(false));

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && sidebar.classList.contains('expanded')) {
      shellSetSidebarExpanded(false);
    }
  });

  // Cerrar el menú al elegir un módulo (no interferimos con el onclick original: solo
  // agregamos un listener adicional sobre los mismos botones .nav-item).
  sidebar.querySelectorAll('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => shellSetSidebarExpanded(false));
  });
}

/* ── Registro de módulos: una sola fuente de datos, leída directo del DOM del menú
     (así el menú y el buscador nunca pueden desincronizarse). ── */

function shellBuildModuleRegistry() {
  const sidebar = document.getElementById('app-sidebar');
  if (!sidebar) return [];

  const items = [];
  let currentGroup = '';

  sidebar.querySelectorAll('.nav-group-title, .nav-item').forEach((el) => {
    if (el.classList.contains('nav-group-title')) {
      currentGroup = el.textContent.trim();
      return;
    }

    const onclickAttr = el.getAttribute('onclick') || '';
    // Los botones que solo abren/cierran un acordeón (Reportes y Análisis, Planner) no son
    // un destino navegable en sí mismos — no tiene sentido ofrecerlos como resultado de búsqueda.
    if (onclickAttr.includes('toggleSubmenu(')) return;

    const label = el.textContent.trim();
    if (!label) return;

    const iconEl = el.querySelector('[data-lucide]');
    const icon = iconEl ? iconEl.getAttribute('data-lucide') : 'circle';

    // Accesibilidad para el modo colapsado (solo iconos): si el botón no trae su propio
    // title/aria-label, se lo damos a partir del texto visible que ya tiene.
    if (!el.hasAttribute('title')) el.setAttribute('title', label);
    if (!el.hasAttribute('aria-label')) el.setAttribute('aria-label', label);

    items.push({
      label,
      group: currentGroup,
      icon: icon || 'circle',
      slug: shellSlugForModuleId(el.getAttribute('data-target')),
      normalizedLabel: shellNormalize(label),
      normalizedGroup: shellNormalize(currentGroup),
      el,
    });
  });

  return items;
}

/* ── Paleta de búsqueda (Ctrl+K) ── */

let shellModuleRegistryCache = null;
let shellSearchSelectedIndex = -1;
let shellSearchCurrentResults = [];

function shellGetModuleRegistry() {
  if (!shellModuleRegistryCache) shellModuleRegistryCache = shellBuildModuleRegistry();
  return shellModuleRegistryCache;
}

function shellOpenSearchPalette() {
  const overlay = document.getElementById('search-palette-overlay');
  const input = document.getElementById('search-palette-input');
  if (!overlay || !input) return;
  overlay.classList.add('open');
  input.value = '';
  shellRenderSearchResults('');
  // Esperar al siguiente frame evita que el mismo Ctrl+K que abrió el modal dispare un
  // "click fuera" inmediato en algunos navegadores.
  requestAnimationFrame(() => input.focus());
}

function shellCloseSearchPalette() {
  const overlay = document.getElementById('search-palette-overlay');
  if (overlay) overlay.classList.remove('open');
}

function shellToggleSearchPalette() {
  const overlay = document.getElementById('search-palette-overlay');
  if (!overlay) return;
  if (overlay.classList.contains('open')) shellCloseSearchPalette();
  else shellOpenSearchPalette();
}

function shellRenderSearchResults(query) {
  const resultsEl = document.getElementById('search-palette-results');
  if (!resultsEl) return;

  const q = shellNormalize(query);
  const registry = shellGetModuleRegistry();
  const matches = q
    ? registry.filter((item) => item.normalizedLabel.includes(q) || item.normalizedGroup.includes(q))
    : registry;

  shellSearchCurrentResults = matches;
  shellSearchSelectedIndex = matches.length ? 0 : -1;

  if (!matches.length) {
    resultsEl.innerHTML = `<div class="search-palette-empty">Ningún módulo coincide con «${shellEscapeHtml(query)}»</div>`;
    return;
  }

  resultsEl.innerHTML = matches
    .map((item, idx) => `
      <div class="search-palette-item${idx === 0 ? ' selected' : ''}" data-index="${idx}">
        <i data-lucide="${shellEscapeHtml(item.icon)}" style="width:17px; height:17px;"></i>
        <div class="meta">
          <div class="name">${shellEscapeHtml(item.label)}</div>
          <div class="group">${shellEscapeHtml(item.group)}</div>
        </div>
      </div>
    `)
    .join('');

  resultsEl.querySelectorAll('.search-palette-item').forEach((row) => {
    row.addEventListener('click', () => {
      const idx = parseInt(row.getAttribute('data-index'), 10);
      shellActivateSearchResult(idx);
    });
  });

  if (window.lucide) lucide.createIcons();
}

function shellEscapeHtml(value) {
  const div = document.createElement('div');
  div.textContent = value == null ? '' : value;
  return div.innerHTML;
}

function shellActivateSearchResult(index) {
  const item = shellSearchCurrentResults[index];
  if (!item) return;
  shellCloseSearchPalette();
  // Mismo camino que un clic humano: dispara el onclick que el botón ya tenía.
  item.el.click();
}

function shellMoveSearchSelection(delta) {
  if (!shellSearchCurrentResults.length) return;
  const resultsEl = document.getElementById('search-palette-results');
  const rows = resultsEl ? resultsEl.querySelectorAll('.search-palette-item') : [];
  if (!rows.length) return;

  shellSearchSelectedIndex = (shellSearchSelectedIndex + delta + rows.length) % rows.length;
  rows.forEach((row, idx) => row.classList.toggle('selected', idx === shellSearchSelectedIndex));
  rows[shellSearchSelectedIndex].scrollIntoView({ block: 'nearest' });
}

function shellInitSearchPalette() {
  const overlay = document.getElementById('search-palette-overlay');
  const input = document.getElementById('search-palette-input');
  if (!overlay || !input) return;

  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) shellCloseSearchPalette();
  });

  input.addEventListener('input', () => shellRenderSearchResults(input.value));

  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); shellMoveSearchSelection(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); shellMoveSearchSelection(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); shellActivateSearchResult(shellSearchSelectedIndex); }
    else if (e.key === 'Escape') { e.preventDefault(); shellCloseSearchPalette(); }
  });

  document.addEventListener('keydown', (e) => {
    const isCmdK = (e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K');
    if (isCmdK) {
      e.preventDefault();
      shellToggleSearchPalette();
    }
  });
}

/* ── Panel lateral "Lógica" ── */

function shellOpenLogicPanel() {
  const panel = document.getElementById('logic-panel');
  const backdrop = document.getElementById('logic-panel-backdrop');
  if (panel) panel.classList.add('open');
  if (backdrop) backdrop.classList.add('open');
  // El contenido se encoge (margin-right) para dejarle espacio al panel en vez de quedar tapado.
  document.body.classList.add('logic-panel-open');
}

function shellCloseLogicPanel() {
  const panel = document.getElementById('logic-panel');
  const backdrop = document.getElementById('logic-panel-backdrop');
  if (panel) panel.classList.remove('open');
  if (backdrop) backdrop.classList.remove('open');
  document.body.classList.remove('logic-panel-open');
}

/* ── Init ── */

function shellInit() {
  shellInitSidebar();
  shellInitSearchPalette();
  shellInitHashRouting();

  // shellInitHashRouting ya activó (con un click real) el módulo que tocaba según la URL o
  // localStorage. La única vez que switchModule NO corre es cuando ese módulo resulta ser el
  // mismo que ya viene activo por defecto en el HTML estático — ahí sincronizamos a mano una
  // sola vez (encabezado + hash + localStorage), igual que lo habría hecho switchModule.
  const defaultBtn = document.querySelector('.nav-item[data-target="' + SHELL_DEFAULT_MODULE_ID + '"]');
  if (defaultBtn && defaultBtn.classList.contains('active')) {
    const titleEl = document.getElementById('page-title');
    shellUpdateModuleHeader(SHELL_DEFAULT_MODULE_ID, titleEl ? titleEl.textContent : '');
    shellSyncHashForModule(SHELL_DEFAULT_MODULE_ID);
  }

  if (window.lucide) lucide.createIcons();
}

if (document.readyState !== 'loading') shellInit();
else document.addEventListener('DOMContentLoaded', shellInit);
