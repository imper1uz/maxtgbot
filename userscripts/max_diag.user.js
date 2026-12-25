// ==UserScript==
// @name         MAX web: диагностика видео
// @namespace    max-video-diag
// @version      1.0
// @description  Только наблюдает и пишет в консоль, как web.max.ru получает видео. Ничего никуда не отправляет.
// @match        https://web.max.ru/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

(function () {
  'use strict';
  const P = '[max-diag]';
  const LINES = [];
  const log = (...a) => { const line = a.join(' '); LINES.push(line); console.log(P, line); };
  // copy(__maxDiag.dump()) в консоли - скопировать весь журнал
  window.__maxDiag = { lines: LINES, dump: () => LINES.join('\n') };

  // Ссылки маскируются: остаются хост, путь и ИМЕНА параметров, значения (подписи, токены) скрыты
  const mask = (u) => {
    try {
      u = String(u);
      if (u.startsWith('blob:')) return 'blob:<...>';
      const x = new URL(u, location.href);
      const keys = [...x.searchParams.keys()].join(',');
      return x.origin + x.pathname + (keys ? '?[' + keys + ']' : '');
    } catch (e) { return String(u).slice(0, 60); }
  };

  // 1. WebSocket: через него веб-клиент MAX, скорее всего, получает сообщения и ссылки на видео
  let binSeen = 0;
  function inspect(dir, data) {
    if (typeof data !== 'string') {
      if (++binSeen === 1) log('WS: есть бинарные кадры (не JSON) - формат придётся разбирать отдельно');
      return;
    }
    if (!/mp4|m3u8|video/i.test(data)) return;
    let obj;
    try { obj = JSON.parse(data); } catch (e) { log(dir, 'не-JSON кадр со словом video, длина', data.length); return; }
    const found = [];
    (function walk(o, path) {
      for (const [k, v] of Object.entries(o || {})) {
        const p = path + '.' + k;
        if (typeof v === 'string' && /^https?:/i.test(v) && /mp4|m3u8|video|external|url/i.test(k + v)) found.push(p + ' = ' + mask(v));
        else if (v && typeof v === 'object') walk(v, p);
        else if (/video|token|duration|width|height/i.test(k)) found.push(p + ' : ' + typeof v);
      }
    })(obj, '');
    log(dir, 'opcode=' + (obj.opcode ?? '?'), 'cmd=' + (obj.cmd ?? '?'), '\n   ' + found.slice(0, 40).join('\n   '));
  }
  const NativeWS = window.WebSocket;
  window.WebSocket = new Proxy(NativeWS, {
    construct(target, args) {
      const ws = new target(...args);
      log('WebSocket открыт:', mask(args[0]));
      ws.addEventListener('message', (ev) => inspect('WS<-', ev.data));
      const send = ws.send;
      ws.send = function (d) { inspect('WS->', d); return send.apply(this, arguments); };
      return ws;
    },
  });

  // 2. fetch / XHR: прямые запросы видеофайлов или плейлистов
  const nativeFetch = window.fetch;
  window.fetch = function (...a) {
    const u = typeof a[0] === 'string' ? a[0] : (a[0] && a[0].url) || '';
    return nativeFetch.apply(this, a).then((r) => {
      const ct = r.headers.get('content-type') || '';
      if (/video|mpegurl/i.test(ct) || /mp4|m3u8/i.test(u)) {
        log('fetch', r.status, ct, mask(u), 'длина=' + r.headers.get('content-length'));
      }
      return r;
    });
  };
  const xhrOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (m, u) {
    if (/mp4|m3u8|video/i.test(String(u))) log('xhr', m, mask(u));
    return xhrOpen.apply(this, arguments);
  };

  // 3. blob / MediaSource: если видео играет через них, прямой ссылки на файл нет
  const createURL = URL.createObjectURL;
  URL.createObjectURL = function (o) {
    const r = createURL.apply(this, arguments);
    const name = (o && o.constructor && o.constructor.name) || '?';
    if (/MediaSource|Blob|File/.test(name)) log('createObjectURL:', name, o && o.size ? 'размер=' + o.size : '');
    return r;
  };

  // 4. элементы <video> на странице
  const seen = new WeakSet();
  function scan(v) {
    if (seen.has(v)) return;
    seen.add(v);
    const report = (why) => log('<video>', why, 'src=' + mask(v.currentSrc || v.src || '(пусто)'),
      'poster=' + (v.poster ? 'да' : 'нет'),
      'source=[' + [...v.querySelectorAll('source')].map((s) => mask(s.src)).join(' | ') + ']',
      'длительность=' + v.duration);
    report('появился');
    v.addEventListener('loadedmetadata', () => report('метаданные'));
    v.addEventListener('play', () => report('play'));
  }
  const start = () => {
    document.querySelectorAll('video').forEach(scan);
    new MutationObserver(() => document.querySelectorAll('video').forEach(scan))
      .observe(document.documentElement, { childList: true, subtree: true });
  };
  if (document.documentElement) start();
  else document.addEventListener('DOMContentLoaded', start);

  log('запущен. Откройте чат с видео, прокрутите к нему и нажмите play. Журнал: copy(__maxDiag.dump())');
})();
