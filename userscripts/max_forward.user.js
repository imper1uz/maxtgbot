// ==UserScript==
// @name         MAX web -> Telegram: пересылка видео
// @namespace    max-video-forward
// @version      1.0
// @description  Пока вы листаете чат в web.max.ru, загрузившиеся видео скачиваются и уходят на ваш сервер-приёмник, а он отправляет их в Telegram.
// @match        https://web.max.ru/*
// @run-at       document-idle
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @connect      127.0.0.1
// @connect      localhost
// @connect      okcdn.ru
// ==/UserScript==

(function () {
  'use strict';

  // ---------- Настройки ----------
  const SERVER = 'http://127.0.0.1:8765';  // адрес приёмника (через SSH-туннель)
  const MIN_SECONDS = 0;                   // пропускать ролики короче N секунд (0 - не фильтровать)
  // Фильтр "открыток" (мелкие ролики низкого качества). Если включены ОБА порога - пропускается только то,
  // что И низкого качества, И маленькое (короткие ролики в 720p не теряются). Если включён один - работает он.
  const MIN_MB = 5;                        // файл меньше N МБ - открытка (0 - выключено)
  const MIN_SIDE = 0;                      // меньшая сторона кадра меньше N px - открытка (0 - выключено; 720 = ниже HD)
  const MAX_MB = 50;                       // больше - пропуск (лимит Telegram Bot API)
  const MAX_ATTEMPTS = 3;                  // сколько раз пробовать одно видео при ошибках
  const CHUNK_MB = 4;                      // видео отправляется на сервер частями такого размера

  // ---------- Состояние ----------
  let token = GM_getValue('token', '');
  let enabled = GM_getValue('enabled', false);
  const done = new Set(JSON.parse(GM_getValue('done', '[]')));  // уже отправленные id (между перезагрузками)
  const known = new Set(done);                                   // id в очереди/в работе/отправлены в этой сессии
  const attempts = {};
  const queue = [];
  let busy = false;
  const stat = { sent: 0, skipped: 0, failed: 0 };
  let statusText = '';

  class Skip extends Error {}

  const persistDone = () => GM_setValue('done', JSON.stringify([...done].slice(-3000)));

  // ---------- Сеть (через GM_xmlhttpRequest: без ограничений CORS) ----------
  function gm(opts) {
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        ...opts,
        onload: (r) => (r.status >= 200 && r.status < 300 ? resolve(r) : reject(new Error('HTTP ' + r.status + (r.responseText ? ': ' + String(r.responseText).slice(0, 120) : '')))),
        onerror: () => reject(new Error('нет связи (проверьте SSH-туннель)')),
        ontimeout: () => reject(new Error('таймаут')),
      });
    });
  }

  function download(url, maxBytes, minBytes) {
    return new Promise((resolve, reject) => {
      const req = GM_xmlhttpRequest({
        method: 'GET', url, responseType: 'blob', timeout: 900000,
        headers: { Referer: 'https://web.max.ru/' },
        onprogress: (e) => {
          if (e.total && e.total > maxBytes) { req.abort(); reject(new Skip('больше ' + MAX_MB + ' МБ')); return; }
          if (e.total && minBytes && e.total < minBytes) {
            req.abort(); reject(new Skip(`открытка: ${(e.total / 1048576).toFixed(1)} МБ`)); return;
          }
          if (e.total) status(`Скачиваю из MAX: ${Math.round((e.loaded / e.total) * 100)}% (${(e.total / 1048576).toFixed(1)} МБ)`);
        },
        onload: (r) => (r.status >= 200 && r.status < 300 ? resolve(r.response) : reject(new Error('скачивание: HTTP ' + r.status))),
        onerror: () => reject(new Error('скачивание: сетевая ошибка')),
        ontimeout: () => reject(new Error('скачивание: таймаут')),
      });
    });
  }

  // Отправка частями: большой Blob через расширение передаётся ненадёжно, маленькие части - надёжно
  async function uploadChunked(blob, q, headers, mb) {
    const size = CHUNK_MB * 1024 * 1024;
    const n = Math.max(1, Math.ceil(blob.size / size));
    for (let i = 0; i < n; i++) {
      const part = blob.slice(i * size, Math.min(blob.size, (i + 1) * size));
      const last = i === n - 1;
      for (let attempt = 1; ; attempt++) {
        status(last
          ? `Файл на сервере, он отправляет в Telegram (${mb} МБ)...`
          : `Отправляю на сервер: ${Math.round((i / n) * 100)}% (${mb} МБ)`);
        try {
          await gm({
            method: 'POST', url: `${SERVER}/upload_chunk?id=${q}&i=${i}&n=${n}`, data: part,
            timeout: last ? 3600000 : 60000,  // у последней части ждём ещё и отправку в Telegram
            headers: { ...headers, 'Content-Type': 'application/octet-stream' },
          });
          break;
        } catch (e) {
          const fatal = /HTTP (401|409|413|422|500)/.test(e.message);
          if (last || fatal || attempt >= 3) throw e;  // последнюю часть повторно не шлём, чтобы не обработать видео дважды
          status(`Часть ${i + 1}/${n}: ${e.message}, повтор ${attempt}/3`);
        }
      }
    }
  }

  async function handle(job) {
    const q = encodeURIComponent(job.id);
    const headers = { 'X-Token': token };
    status('Проверяю ' + job.id);
    const seen = JSON.parse((await gm({ method: 'GET', url: `${SERVER}/seen?id=${q}`, headers })).responseText);
    if (seen.sent) { done.add(job.id); persistDone(); stat.skipped++; return; }

    status('Скачиваю ' + job.id);
    const blob = await download(job.src, MAX_MB * 1024 * 1024, job.minBytes || 0);
    if (blob.size > MAX_MB * 1024 * 1024) throw new Skip('больше ' + MAX_MB + ' МБ');

    const mb = (blob.size / 1048576).toFixed(1);
    await uploadChunked(blob, q, headers, mb);
    done.add(job.id); persistDone(); stat.sent++;
    showError('');
    status(`Готово: ${job.w}×${job.h}, ${mb} МБ`);
  }

  async function pump() {
    if (busy) return;
    busy = true;
    while (queue.length && enabled) {
      const job = queue.shift();
      try {
        await handle(job);
      } catch (e) {
        if (e instanceof Skip) {
          stat.skipped++; done.add(job.id); persistDone(); status('Пропуск: ' + e.message);
        } else {
          stat.failed++;
          attempts[job.id] = (attempts[job.id] || 0) + 1;
          if (attempts[job.id] < MAX_ATTEMPTS) known.delete(job.id);  // при перерисовке чата попробуем снова
          status('Ошибка: ' + e.message);
          showError(e.message + (/401/.test(e.message) ? ` (в скрипте токен: ${token.length} симв., «${token.slice(0, 3)}…${token.slice(-3)}»)` : ''));
          console.warn('[max-forward]', job.id, e);
        }
      }
      render();
    }
    busy = false;
    render();
  }

  // ---------- Поиск видео на странице ----------
  const idOf = (url) => { try { return new URL(url).searchParams.get('id'); } catch (e) { return null; } };

  function consider(v) {
    if (!enabled) return;
    const src = v.currentSrc || v.src;
    if (!src || !/okcdn\.ru/.test(src)) return;
    if (MIN_SECONDS && v.duration < MIN_SECONDS) return;
    const id = idOf(src);
    if (!id || known.has(id)) return;
    known.add(id);
    const w = v.videoWidth, h = v.videoHeight;
    const lowRes = !!(MIN_SIDE && w && h && Math.min(w, h) < MIN_SIDE);
    if (lowRes && !MIN_MB) {  // задано только разрешение - решаем сразу, не скачивая
      stat.skipped++; status(`Пропуск (открытка): ${w}×${h}`); render();
      return;
    }
    // размер проверяем, если задан только он, или если заданы оба порога и разрешение низкое
    const minBytes = MIN_MB && (!MIN_SIDE || lowRes) ? MIN_MB * 1048576 : 0;
    queue.push({ id, src, w, h, minBytes });
    render();
    pump();
  }

  const hooked = new WeakSet();
  function attach(v) {
    if (hooked.has(v)) return;
    hooked.add(v);
    v.addEventListener('loadedmetadata', () => consider(v));
    if (v.readyState >= 1) consider(v);
  }

  let timer = null;
  const scan = () => {
    clearTimeout(timer);
    timer = setTimeout(() => document.querySelectorAll('video').forEach(attach), 300);
  };
  new MutationObserver(scan).observe(document.documentElement, { childList: true, subtree: true });

  // ---------- Интерфейс ----------
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;left:12px;bottom:12px;z-index:2147483647;background:rgba(30,30,30,.92);color:#fff;' +
    'font:12px/1.45 system-ui,sans-serif;padding:8px 10px;border-radius:8px;max-width:300px;box-shadow:0 2px 8px rgba(0,0,0,.4)';
  const btn = document.createElement('button');
  btn.style.cssText = 'display:block;width:100%;margin-bottom:6px;padding:5px 8px;border:0;border-radius:6px;cursor:pointer;font:inherit;font-weight:600';
  const info = document.createElement('div');
  const last = document.createElement('div');
  last.style.cssText = 'opacity:.7;margin-top:2px;word-break:break-word';
  const errLine = document.createElement('div');
  errLine.style.cssText = 'color:#ff8a80;margin-top:4px;word-break:break-word';
  box.append(btn, info, last, errLine);

  function status(t) { statusText = t; last.textContent = t; }
  function showError(t) { errLine.textContent = t ? 'Последняя ошибка: ' + t : ''; }
  function render() {
    btn.textContent = enabled ? '⏸ Остановить пересылку' : '▶ Включить пересылку';
    btn.style.background = enabled ? '#e5a100' : '#2e9b4f';
    btn.style.color = '#fff';
    info.textContent = `В очереди: ${queue.length} · отправлено: ${stat.sent} · пропущено: ${stat.skipped} · ошибок: ${stat.failed}`;
  }

  function askToken() {
    const t = window.prompt('Токен приёмника (RECEIVER_TOKEN из .env на сервере):', token || '');
    if (t !== null) { token = t.trim(); GM_setValue('token', token); status('Токен сохранён'); }
  }
  GM_registerMenuCommand('Задать токен приёмника', askToken);
  GM_registerMenuCommand('Проверить связь с приёмником', async () => {
    if (!token) { askToken(); if (!token) return; }
    try {
      await gm({ method: 'GET', url: `${SERVER}/ping`, headers: { 'X-Token': token }, timeout: 8000 });
      showError(''); status('Связь с приёмником есть, токен верный');
    } catch (e) {
      showError('приёмник: ' + e.message + (/401/.test(e.message) ? ` (неверный токен; в скрипте сохранён: ${token.length} симв., «${token.slice(0, 3)}…${token.slice(-3)}»)` : ''));
    }
  });
  GM_registerMenuCommand('Забыть список отправленных (локально)', () => { done.clear(); known.clear(); persistDone(); status('Локальный список очищен'); });

  btn.addEventListener('click', () => {
    if (!enabled && !token) askToken();
    if (!enabled && !token) return;
    enabled = !enabled;
    GM_setValue('enabled', enabled);
    if (enabled) {
      queue.length = 0;
      known.clear(); done.forEach((d) => known.add(d));
      document.querySelectorAll('video').forEach((v) => { attach(v); if (v.readyState >= 1) consider(v); });
      status('Включено');
    } else {
      status('Остановлено');
    }
    render();
    pump();
  });

  document.body.appendChild(box);
  render();
  scan();
  if (enabled && !token) { enabled = false; GM_setValue('enabled', false); render(); }
  status(token ? 'Готов' : 'Задайте токен (кнопка или меню Tampermonkey)');
})();
