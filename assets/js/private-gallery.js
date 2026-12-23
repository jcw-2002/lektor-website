/*
 * 隐私照片解锁：浏览器原生 Web Crypto (PBKDF2 + AES-GCM) 解密。
 * 与 scripts/encrypt_private.py 共用索引哈希应用前缀与二进制格式：
 * [16B salt][12B iv][ciphertext + 16B tag]
 *
 * 解密策略：清单解密后先按宽高生成占位网格；照片进入视口附近才按队列并发解密，
 * 每解密完成一张立即显示，未进入视口的图片不提前消耗网络与 CPU。
 */
(function () {
  'use strict';

  var APP_PREFIX = 'lektor-private-gallery:v1:';
  var ITERATIONS = 100000;
  var SALT_SIZE = 16;
  var IV_SIZE = 12;
  var MAX_CONCURRENCY = 4;
  var LAZY_MARGIN = '400px 0px';

  var state = {
    root: null,
    base: '',
    els: null,
    urls: [],
    attempt: 0,
    busy: false,
    supported: true,
    job: null
  };

  function enc(text) {
    return new TextEncoder().encode(text);
  }

  function toHex(buffer) {
    var bytes = new Uint8Array(buffer);
    var out = '';
    for (var i = 0; i < bytes.length; i++) {
      out += bytes[i].toString(16).padStart(2, '0');
    }
    return out;
  }

  async function sha256Hex(text) {
    return toHex(await crypto.subtle.digest('SHA-256', enc(text)));
  }

  async function deriveKey(password, salt) {
    var material = await crypto.subtle.importKey('raw', enc(password), 'PBKDF2', false, ['deriveKey']);
    return crypto.subtle.deriveKey(
      { name: 'PBKDF2', salt: salt, iterations: ITERATIONS, hash: 'SHA-256' },
      material,
      { name: 'AES-GCM', length: 256 },
      false,
      ['decrypt']
    );
  }

  async function decryptBuffer(buffer, password) {
    var bytes = new Uint8Array(buffer);
    if (bytes.length < SALT_SIZE + IV_SIZE + 16) throw new Error('密文长度无效');
    var salt = bytes.slice(0, SALT_SIZE);
    var iv = bytes.slice(SALT_SIZE, SALT_SIZE + IV_SIZE);
    var data = bytes.slice(SALT_SIZE + IV_SIZE);
    var key = await deriveKey(password, salt);
    return crypto.subtle.decrypt({ name: 'AES-GCM', iv: iv }, key, data);
  }

  async function fetchBuffer(url, cacheMode, signal) {
    var init = {};
    if (cacheMode) init.cache = cacheMode;
    if (signal) init.signal = signal;
    var hasInit = Object.keys(init).length > 0;
    var res = await fetch(url, hasInit ? init : undefined);
    if (res.status === 404) return { missing: true };
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return { buffer: await res.arrayBuffer() };
  }

  function setStatus(message, kind) {
    if (!state.els) return;
    state.els.status.textContent = message || '';
    state.els.status.className = 'private-gallery-status' + (kind ? ' status-' + kind : '');
  }

  function setBusy(busy) {
    state.busy = busy;
    if (!state.els) return;
    state.els.input.disabled = busy || !state.supported;
    state.els.unlockBtn.disabled = busy || !state.supported;
  }

  function revokeUrls() {
    for (var i = 0; i < state.urls.length; i++) {
      try {
        URL.revokeObjectURL(state.urls[i]);
      } catch (err) {
        /* 忽略已失效的 Blob URL */
      }
    }
    state.urls = [];
  }

  function stopDecryption() {
    var job = state.job;
    state.job = null;
    if (!job) return;
    job.stopped = true;
    job.password = '';
    job.queue = [];
    if (job.observer) {
      try {
        job.observer.disconnect();
      } catch (err) {
        /* 忽略已断开的观察器 */
      }
      job.observer = null;
    }
    for (var i = 0; i < job.controllers.length; i++) {
      try {
        job.controllers[i].abort();
      } catch (err) {
        /* 忽略已结束的请求 */
      }
    }
    job.controllers = [];
  }

  function setTriggerUnlocked(unlocked) {
    if (!state.els) return;
    state.els.trigger.classList.toggle('is-unlocked', !!unlocked);
    if (state.els.triggerIcon) {
      state.els.triggerIcon.className = 'fa ' + (unlocked ? 'fa-unlock-alt' : 'fa-lock');
    }
  }

  function openModal() {
    if (!state.els) return;
    state.els.input.value = '';
    setStatus('', '');
    state.els.modal.hidden = false;
    if (!state.supported) {
      setStatus('当前页面不是 HTTPS（或 localhost），浏览器无法使用 Web Crypto 解密隐私照片。', 'error');
      return;
    }
    state.els.input.focus();
  }

  function hideModal() {
    if (!state.els) return;
    state.els.modal.hidden = true;
    state.els.input.value = '';
  }

  function cancelModal() {
    if (!state.els) return;
    // 仅在弹窗内验证密码/解密清单期间取消；后台逐张解密时关闭弹窗不影响已加载内容
    if (state.busy) {
      state.attempt++;
      state.busy = false;
      stopDecryption();
      revokeUrls();
      state.els.result.textContent = '';
      state.els.info.textContent = '';
      state.els.panel.hidden = true;
      setBusy(false);
      setTriggerUnlocked(false);
    }
    setStatus('', '');
    hideModal();
    state.els.trigger.focus();
  }

  function lock() {
    if (!state.els) return;
    state.attempt++;
    state.busy = false;
    stopDecryption();
    revokeUrls();
    state.els.result.textContent = '';
    state.els.info.textContent = '';
    state.els.panel.hidden = true;
    setBusy(false);
    setTriggerUnlocked(false);
    setStatus('', '');
    hideModal();
    state.els.trigger.focus();
  }

  function entryTitle(entry) {
    return entry.item && typeof entry.item.title === 'string' ? entry.item.title : '';
  }

  function showEntryImage(job, entry, url) {
    if (job !== state.job || job.stopped) return;
    var title = entryTitle(entry);
    var img = document.createElement('img');
    img.src = url;
    img.alt = title || '隐私照片';
    img.loading = 'lazy';
    img.decoding = 'async';

    var tile = entry.el;
    tile.className = 'tile is-loaded';
    tile.href = url;
    tile.target = '_blank';
    tile.rel = 'noopener noreferrer';
    tile.setAttribute('data-pjax', 'false');
    if (title) tile.title = title;
    tile.removeAttribute('aria-busy');
    tile.textContent = '';
    tile.appendChild(img);
    entry.loaded = true;
  }

  function markEntryFailed(job, entry) {
    if (job !== state.job || job.stopped) return;
    var tile = entry.el;
    tile.className = 'tile is-error';
    tile.removeAttribute('aria-busy');
    tile.removeAttribute('href');
    tile.textContent = '';
    var note = document.createElement('span');
    note.className = 'tile-error';
    note.textContent = '解密失败';
    tile.appendChild(note);
    entry.failed = true;
  }

  function enqueueDecrypt(job, entry) {
    if (job !== state.job || job.stopped || job.finished) return;
    job.queue.push(entry);
    pumpDecrypt(job);
  }

  function pumpDecrypt(job) {
    if (job !== state.job || job.stopped || job.finished) return;
    while (job.active < MAX_CONCURRENCY && job.queue.length) {
      var entry = job.queue.shift();
      job.active++;
      decryptEntry(job, entry).then(
        function () {
          settleDecrypt(job);
        },
        function () {
          settleDecrypt(job);
        }
      );
    }
    updateJobProgress(job);
  }

  function settleDecrypt(job) {
    job.active--;
    if (job !== state.job || job.stopped || job.finished) return;
    pumpDecrypt(job);
  }

  async function decryptEntry(job, entry) {
    if (job !== state.job || job.stopped) return;
    var item = entry.item || {};
    var src = typeof item.src === 'string' ? item.src.replace(/^\/+/, '') : '';
    if (!src || src.indexOf('..') !== -1 || /^[a-z]+:/i.test(src)) {
      job.failed++;
      markEntryFailed(job, entry);
      return;
    }

    var controller = null;
    try {
      if (typeof AbortController !== 'undefined') {
        controller = new AbortController();
        job.controllers.push(controller);
      }
    } catch (err) {
      controller = null;
    }

    try {
      // 图片密文使用随机 UUID 文件名且内容不可变，允许浏览器按 Nginx 缓存头复用
      var photoRes = await fetchBuffer(state.base + src, 'default', controller ? controller.signal : undefined);
      if (job !== state.job || job.stopped) return;
      if (photoRes.missing) throw new Error('照片密文不存在');
      var plain = await decryptBuffer(photoRes.buffer, job.password);
      if (job !== state.job || job.stopped) return;
      var blob = new Blob([plain], {
        type: typeof item.type === 'string' && item.type ? item.type : 'application/octet-stream'
      });
      var url = URL.createObjectURL(blob);
      state.urls.push(url);
      showEntryImage(job, entry, url);
      job.done++;
    } catch (err) {
      if (job !== state.job || job.stopped) return;
      if (err && err.name === 'AbortError') return;
      job.failed++;
      markEntryFailed(job, entry);
      console.warn('[private-gallery] 照片解密失败：', err);
    } finally {
      if (controller) {
        var idx = job.controllers.indexOf(controller);
        if (idx !== -1) job.controllers.splice(idx, 1);
      }
    }
  }

  function updateJobProgress(job) {
    if (job !== state.job || job.stopped || job.finished || !state.els) return;
    var finished = job.done + job.failed;
    if (finished >= job.total && job.active === 0 && job.queue.length === 0) {
      finishJob(job);
      return;
    }
    if (job.active === 0 && job.queue.length === 0) {
      state.els.info.textContent = '已加载 ' + job.done + ' / ' + job.total + ' 张，继续向下滚动加载更多…';
    } else {
      state.els.info.textContent = '正在解密 ' + job.done + ' / ' + job.total + ' 张…';
    }
  }

  function finishJob(job) {
    if (job.finished) return;
    job.finished = true;
    job.password = '';
    job.queue = [];
    if (job.observer) {
      try {
        job.observer.disconnect();
      } catch (err) {
        /* 忽略已断开的观察器 */
      }
      job.observer = null;
    }
    if (job !== state.job) return;
    state.job = null;
    if (!state.els) return;
    if (job.failed) {
      state.els.info.textContent = '已解锁 ' + job.done + ' 张，另有 ' + job.failed + ' 张解密失败';
    } else {
      state.els.info.textContent = '已解锁 ' + job.done + ' 张隐私照片';
    }
  }

  function buildGallery(job) {
    var entries = job.items.map(function (item, index) {
      return { item: item, index: index, el: null, scheduled: false, loaded: false, failed: false };
    });
    job.entries = entries;

    var lanes = { L: [], S: [], P: [] };
    entries.forEach(function (entry) {
      var item = entry.item || {};
      var w = Number(item.width);
      var h = Number(item.height);
      var ratio = w > 0 && h > 0 ? w / h : 1;
      var key = ratio >= 1.167 ? 'L' : ratio <= 0.875 ? 'P' : 'S';
      lanes[key].push(entry);
    });

    var groups = [
      { cls: 'row-landscape', list: lanes.L, per: 3 },
      { cls: 'row-square', list: lanes.S, per: 4 },
      { cls: 'row-portrait', list: lanes.P, per: 4 }
    ];
    var maxRows = 0;
    groups.forEach(function (g) {
      maxRows = Math.max(maxRows, Math.ceil(g.list.length / g.per));
    });

    var wall = document.createElement('div');
    wall.className = 'img-wall private-img-wall';
    for (var i = 0; i < maxRows; i++) {
      groups.forEach(function (g) {
        var row = g.list.slice(i * g.per, (i + 1) * g.per);
        if (!row.length) return;
        var rowEl = document.createElement('div');
        rowEl.className = 'tile-row ' + g.cls;
        row.forEach(function (entry) {
          var tile = document.createElement('a');
          tile.className = 'tile is-pending';
          tile.setAttribute('data-index', String(entry.index));
          tile.setAttribute('data-pjax', 'false');
          tile.setAttribute('aria-busy', 'true');
          var title = entryTitle(entry);
          if (title) tile.title = title;
          entry.el = tile;
          rowEl.appendChild(tile);
        });
        wall.appendChild(rowEl);
      });
    }

    var result = state.els.result;
    result.textContent = '';
    result.appendChild(wall);

    if (!('IntersectionObserver' in window)) {
      entries.forEach(function (entry) {
        entry.scheduled = true;
        enqueueDecrypt(job, entry);
      });
      return;
    }

    job.observer = new IntersectionObserver(
      function (records) {
        if (job !== state.job || job.stopped || job.finished) return;
        for (var j = 0; j < records.length; j++) {
          var record = records[j];
          if (!record.isIntersecting) continue;
          var index = Number(record.target.getAttribute('data-index'));
          var entry = entries[index];
          if (!entry || entry.scheduled) continue;
          entry.scheduled = true;
          if (job.observer) job.observer.unobserve(record.target);
          enqueueDecrypt(job, entry);
        }
      },
      { rootMargin: LAZY_MARGIN, threshold: 0 }
    );
    entries.forEach(function (entry) {
      job.observer.observe(entry.el);
    });
  }

  async function unlock() {
    if (state.busy || !state.els || !state.supported) return;
    var password = state.els.input.value;
    if (!password) {
      setStatus('请输入密码', 'error');
      return;
    }

    var attempt = ++state.attempt;
    stopDecryption();
    revokeUrls();
    state.els.result.textContent = '';
    state.els.panel.hidden = true;
    state.els.info.textContent = '';
    setTriggerUnlocked(false);
    setBusy(true);
    setStatus('正在验证密码…', 'info');

    try {
      var hash = (await sha256Hex(APP_PREFIX + password)).slice(0, 32);
      // 清单可能随照片更新而变化，必须每次取最新
      var manifestRes = await fetchBuffer(state.base + 'manifests/' + hash + '.json.enc', 'no-store');
      if (attempt !== state.attempt) return;
      if (manifestRes.missing) {
        setStatus('密码错误或没有对应的隐私照片', 'error');
        return;
      }

      var manifestBuffer = await decryptBuffer(manifestRes.buffer, password);
      if (attempt !== state.attempt) return;
      var manifest = JSON.parse(new TextDecoder().decode(manifestBuffer));
      if (!manifest || !Array.isArray(manifest.items)) throw new Error('清单格式无效');
      if (!manifest.items.length) {
        setStatus('该组暂无隐私照片', 'info');
        return;
      }

      // 清单验证通过后即可关闭弹窗：占位网格立即出现，照片在后台/滚动时逐张解密显示
      var job = {
        attempt: attempt,
        password: password,
        items: manifest.items,
        total: manifest.items.length,
        done: 0,
        failed: 0,
        queue: [],
        active: 0,
        controllers: [],
        observer: null,
        entries: [],
        stopped: false,
        finished: false
      };
      state.job = job;
      buildGallery(job);
      state.els.panel.hidden = false;
      setTriggerUnlocked(true);
      setStatus('', '');
      hideModal();
      state.els.trigger.focus();
      updateJobProgress(job);
    } catch (err) {
      if (attempt !== state.attempt) return;
      console.warn('[private-gallery] 解锁失败：', err);
      setStatus('解锁失败：密码不匹配或密文文件损坏', 'error');
    } finally {
      password = '';
      if (attempt === state.attempt && state.els) {
        setBusy(false);
        state.els.input.value = '';
        if (!state.els.modal.hidden && state.supported) state.els.input.focus();
      }
    }
  }

  function init() {
    var root = document.getElementById('private-gallery');

    // PJAX 切页：旧 DOM 已被替换，先停止解密并释放旧的 Blob URL 再初始化新页面
    if (state.root !== root) {
      state.attempt++;
      stopDecryption();
      revokeUrls();
      state.root = root;
      state.els = null;
      state.busy = false;
    }
    if (!root) return;
    if (state.els && state.els.root === root) return;

    var trigger = root.querySelector('[data-action="open"]');
    var modal = root.querySelector('.private-gallery-modal');
    var form = root.querySelector('.private-gallery-dialog');
    var input = root.querySelector('input[type="password"]');
    var unlockBtn = root.querySelector('[data-action="unlock"]');
    var lockBtn = root.querySelector('[data-action="lock"]');
    var closeBtns = root.querySelectorAll('[data-action="close"]');
    var status = root.querySelector('.private-gallery-status');
    var panel = root.querySelector('.private-gallery-panel');
    var info = root.querySelector('.private-gallery-info');
    var result = root.querySelector('.private-gallery-result');
    var triggerIcon = trigger ? trigger.querySelector('i') : null;
    if (!trigger || !modal || !form || !input || !unlockBtn || !lockBtn || !status || !panel || !info || !result) {
      return;
    }

    state.base = root.getAttribute('data-base') || '/private/';
    if (state.base.charAt(state.base.length - 1) !== '/') state.base += '/';
    state.supported = !!(window.isSecureContext && window.crypto && window.crypto.subtle);
    state.els = {
      root: root,
      trigger: trigger,
      triggerIcon: triggerIcon,
      modal: modal,
      form: form,
      input: input,
      unlockBtn: unlockBtn,
      lockBtn: lockBtn,
      status: status,
      panel: panel,
      info: info,
      result: result
    };

    trigger.addEventListener('click', openModal);
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      unlock();
    });
    lockBtn.addEventListener('click', lock);
    for (var i = 0; i < closeBtns.length; i++) {
      closeBtns[i].addEventListener('click', cancelModal);
    }
    setBusy(false);
  }

  document.addEventListener('keydown', function (event) {
    if ((event.key === 'Escape' || event.key === 'Esc') && state.els && !state.els.modal.hidden) {
      cancelModal();
    }
  });
  document.addEventListener('pjax:complete', init);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
