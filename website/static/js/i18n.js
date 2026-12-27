/* QuizForge UI localisation engine.
 * Translations live in i18n-data.js (window.QF_I18N = {keys:[...], data:{...}}).
 * The engine translates every visible UI text node and common attributes in
 * all views, modals, toasts, custom dropdown menus and the document title.
 */
(function(){
  const LANGS = [{"code": "en", "native": "English", "english": "English", "rtl": false}, {"code": "es", "native": "Español", "english": "Spanish", "rtl": false}, {"code": "fr", "native": "Français", "english": "French", "rtl": false}, {"code": "it", "native": "Italiano", "english": "Italian", "rtl": false}, {"code": "de", "native": "Deutsch", "english": "German", "rtl": false}, {"code": "ga", "native": "Gaeilge", "english": "Irish", "rtl": false}, {"code": "pt", "native": "Português", "english": "Portuguese", "rtl": false}, {"code": "nl", "native": "Nederlands", "english": "Dutch", "rtl": false}, {"code": "pl", "native": "Polski", "english": "Polish", "rtl": false}, {"code": "ru", "native": "Русский", "english": "Russian", "rtl": false}, {"code": "uk", "native": "Українська", "english": "Ukrainian", "rtl": false}, {"code": "ar", "native": "العربية", "english": "Arabic", "rtl": true}, {"code": "ur", "native": "اردو", "english": "Urdu", "rtl": true}, {"code": "ps", "native": "پښتو", "english": "Pashto", "rtl": true}, {"code": "fa", "native": "فارسی", "english": "Persian", "rtl": true}, {"code": "hi", "native": "हिन्दी", "english": "Hindi", "rtl": false}, {"code": "bn", "native": "বাংলা", "english": "Bengali", "rtl": false}, {"code": "zh", "native": "中文", "english": "Chinese", "rtl": false}, {"code": "ja", "native": "日本語", "english": "Japanese", "rtl": false}, {"code": "ko", "native": "한국어", "english": "Korean", "rtl": false}, {"code": "id", "native": "Bahasa Indonesia", "english": "Indonesian", "rtl": false}, {"code": "ms", "native": "Bahasa Melayu", "english": "Malay", "rtl": false}, {"code": "tr", "native": "Türkçe", "english": "Turkish", "rtl": false}, {"code": "vi", "native": "Tiếng Việt", "english": "Vietnamese", "rtl": false}];
  const SOURCE = (window.QF_I18N && typeof window.QF_I18N === 'object') ? window.QF_I18N : {keys: [], data: {}};
  const KEYS = Array.isArray(SOURCE.keys) ? SOURCE.keys : [];
  const DATA = (SOURCE.data && typeof SOURCE.data === 'object') ? SOURCE.data : {};
  const STORE_KEY = 'qf3_lang';
  const ROOTS = [
    'nav', '.lp-footer', '.modal-ov', '#toasts', '.qf-dd-menu', '.view',
    '.view-hd', '.lp-hero', '.lp-core', '.lp-how', '.lp-exams', '.lp-final',
    '.lp-section-head', '.lp-split-head', '.lp-demo-head'
  ];
  const SKIP_TAGS = new Set(['SCRIPT','STYLE','TEXTAREA','CODE','PRE','NOSCRIPT']);
  const ATTRS = ['placeholder','title','aria-label','alt'];

  function norm(text){
    return String(text || '').replace(/\s+/g, ' ').trim();
  }

  const maps = { en: {} };
  KEYS.forEach(k => { maps.en[norm(k)] = norm(k); });
  Object.keys(DATA).forEach(code => {
    const map = {};
    KEYS.forEach((key, i) => {
      const k = norm(key);
      const val = DATA[code] && DATA[code][i];
      map[k] = (typeof val === 'string' && val.trim()) ? val.trim() : k;
    });
    maps[code] = map;
  });

  let current = 'en';
  let map = maps.en;

  function normalise(code){
    const value = String(code || '').toLowerCase().split('-')[0];
    return maps[value] ? value : 'en';
  }

  function inRoot(el){
    if(!el || !el.closest) return false;
    return el.closest(ROOTS.join(','));
  }

  function skipped(el){
    if(!el || !el.closest) return true;
    if(el.closest('[data-no-i18n]')) return true;
    return SKIP_TAGS.has(el.tagName);
  }

  function translateText(node){
    const el = node.parentElement;
    if(!el || skipped(el) || !inRoot(el)) return;
    const raw = node.nodeValue || '';
    const trimmed = raw.trim();
    if(!trimmed) return;
    const keyNow = norm(trimmed);
    const known = Object.prototype.hasOwnProperty.call(maps.en, keyNow);
    if(node.__qfKey === undefined){
      if(!known) return;
      node.__qfKey = keyNow;
      node.__qfSrc = raw;
    } else {
      const outNow = norm(node.__qfOut || '');
      if(keyNow === outNow){
        // Our previous translation is still on the node (e.g. language switch).
      } else if(known && keyNow !== node.__qfKey){
        // App code replaced the text with a new English UI string.
        node.__qfKey = keyNow;
        node.__qfSrc = raw;
      } else if(keyNow !== outNow){
        // App code replaced it with dynamic/user text; stop translating this node.
        delete node.__qfKey;
        node.__qfOut = trimmed;
        return;
      }
    }
    const key = node.__qfKey;
    if(!key) return;
    const source = node.__qfSrc !== undefined ? node.__qfSrc : raw;
    const lead = (source.match(/^\s*/) || [''])[0];
    const trail = (source.match(/\s*$/) || [''])[0];
    const out = map[key] || maps.en[key] || key;
    const next = lead + out + trail;
    node.__qfOut = out;
    if(node.nodeValue !== next) node.nodeValue = next;
  }

  function translateAttr(el, attr){
    const value = el.getAttribute(attr);
    if(value === null) return;
    const trimmed = value.trim();
    if(!trimmed) return;
    const keyNow = norm(trimmed);
    const known = Object.prototype.hasOwnProperty.call(maps.en, keyNow);
    if(!el.__qfAttrs) el.__qfAttrs = {};
    if(el.__qfAttrs[attr] === undefined){
      if(!known) return;
      el.__qfAttrs[attr] = { key: keyNow, src: value, out: trimmed };
    } else {
      const rec = el.__qfAttrs[attr];
      if(keyNow === norm(rec.out)) {
        // Still our previous translation.
      } else if(known && keyNow !== rec.key){
        rec.key = keyNow; rec.src = value;
      } else if(keyNow !== norm(rec.out)){
        delete el.__qfAttrs[attr];
        return;
      }
    }
    const rec = el.__qfAttrs[attr];
    if(!rec) return;
    const out = map[rec.key] || maps.en[rec.key] || rec.key;
    rec.out = out;
    if(value !== out) el.setAttribute(attr, out);
  }

  function translateAttrs(el){
    if(!el || !el.getAttribute || skipped(el) || !inRoot(el)) return;
    ATTRS.forEach(attr => translateAttr(el, attr));
    if(el.tagName === 'INPUT'){
      const type = (el.getAttribute('type') || '').toLowerCase();
      if(type === 'button' || type === 'submit' || type === 'reset') translateAttr(el, 'value');
    }
  }

  function walk(root){
    if(!root) return;
    if(root.nodeType === 3){ translateText(root); return; }
    if(root.nodeType !== 1 && root.nodeType !== 9) return;
    if(root.nodeType === 1){
      if(skipped(root) && !(root.matches && root.matches(ROOTS.join(',')))) return;
      translateAttrs(root);
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode(node){
        if(node.nodeType === 1 && node.matches && node.matches('[data-no-i18n]')) return NodeFilter.FILTER_REJECT;
        if(node.nodeType === 1 && SKIP_TAGS.has(node.tagName)) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    let node = walker.nextNode();
    while(node){
      if(node.nodeType === 3) translateText(node);
      else translateAttrs(node);
      node = walker.nextNode();
    }
  }

  let originalTitle = document.title || '';
  let originalMeta = '';
  function translateDocumentMeta(){
    if(originalTitle){
      const key = norm(originalTitle);
      if(Object.prototype.hasOwnProperty.call(maps.en, key)) document.title = map[key] || originalTitle;
    }
    const meta = document.querySelector('meta[name="description"]');
    if(meta){
      if(!originalMeta) originalMeta = meta.getAttribute('content') || '';
      const key = norm(originalMeta);
      if(Object.prototype.hasOwnProperty.call(maps.en, key)) meta.setAttribute('content', map[key] || originalMeta);
    }
  }

  function translateAll(){
    document.querySelectorAll(ROOTS.join(',')).forEach(root => walk(root));
    translateDocumentMeta();
  }

  function fillLanguageSelects(){
    document.querySelectorAll('select.qf-lang-select').forEach(sel => {
      const currentVal = sel.value || current;
      sel.innerHTML = LANGS.map(l =>
        '<option value="' + l.code + '"' + (l.code === currentVal ? ' selected' : '') + '>' +
        l.native + ' — ' + l.english + '</option>'
      ).join('');
      sel.value = currentVal;
      sel.setAttribute('data-no-i18n','');
      try { sel.dispatchEvent(new Event('qf-options')); } catch {}
    });
  }

  function apply(code, persist){
    current = normalise(code);
    map = maps[current];
    const meta = LANGS.find(l => l.code === current) || LANGS[0];
    document.documentElement.lang = current;
    document.documentElement.dir = meta.rtl ? 'rtl' : 'ltr';
    document.documentElement.setAttribute('data-lang', current);
    if(persist){ try { localStorage.setItem(STORE_KEY, current); } catch {} }
    fillLanguageSelects();
    translateAll();
    document.querySelectorAll('select').forEach(sel => { try { sel.dispatchEvent(new Event('qf-options')); } catch {} });
    document.querySelectorAll('select.qf-lang-select').forEach(sel => { if(sel.value !== current) sel.value = current; });
    try { window.dispatchEvent(new CustomEvent('qf-language-change', { detail: { language: current } })); } catch {}
  }

  window.qfLanguages = LANGS;
  window.qfCurrentLanguage = () => current;
  window.qfSetLanguage = (code) => apply(code, true);
  window.qfTranslateNow = () => translateAll();
  window.qfT = (text) => (map && map[norm(text)]) || text;

  let saved = 'en';
  try { saved = localStorage.getItem(STORE_KEY) || (navigator.language || 'en'); } catch { saved = 'en'; }
  const start = () => {
    originalTitle = document.title || '';
    current = normalise(saved);
    fillLanguageSelects();
    apply(current, false);
    const observer = new MutationObserver(muts => {
      for(const m of muts){
        if(m.type === 'childList'){
          m.addedNodes.forEach(node => {
            if(node.nodeType === 3) translateText(node);
            else if(node.nodeType === 1 && inRoot(node)) walk(node);
          });
        } else if(m.type === 'characterData'){
          const el = m.target.parentElement;
          if(el && inRoot(el) && !skipped(el)) translateText(m.target);
        } else if(m.type === 'attributes'){
          const el = m.target;
          if(el && inRoot(el) && !skipped(el)) translateAttrs(el);
        }
      }
    });
    if(document.body) observer.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  };
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
