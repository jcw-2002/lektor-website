/*
 * 隐私照片解锁：浏览器原生 Web Crypto (PBKDF2 + AES-GCM) 解密。
 * 与 scripts/encrypt_private.py 共用索引哈希应用前缀与二进制格式：
 * [16B salt][12B iv][ciphertext + 16B tag]
 */
(function () {
  'use strict';

  var APP_PREFIX = 'lektor-private-gallery:v1:';
  var ITERATIONS = 100000;
  var SALT_SIZE = 16;
  var IV_SIZE = 12;

  var state = {
    root: null,
    base: '',
    els: null,
    urls: [],
    attempt: 0,
    busy: false,
    supported: true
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

  async function fetchBuffer(url, cacheMode) {
    var res = await fetch(url, cacheMode ? { cache: cacheMode } : undefined);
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
    if (state.busy) {
      state.attempt++;
      state.busy = false;
      revokeUrls();
      state.els.result.textContent = '';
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

  function render(loaded) {
    var lanes = { L: [], S: [], P: [] };
    loaded.forEach(function (entry) {
      var w = Number(entry.item.width);
      var h = Number(entry.item.height);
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
          var title = typeof entry.item.title === 'string' ? entry.item.title : '';
          var link = document.createElement('a');
          link.className = 'tile';
          link.href = entry.url;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          link.setAttribute('data-pjax', 'false');
          if (title) link.title = title;

          var img = document.createElement('img');
          img.src = entry.url;
          img.alt = title || '隐私照片';
          img.loading = 'lazy';
          img.decoding = 'async';
          link.appendChild(img);
          rowEl.appendChild(link);
        });
        wall.appendChild(rowEl);
      });
    }

    var result = state.els.result;
    result.textContent = '';
    result.appendChild(wall);
  }

  async function unlock() {
    if (state.busy || !state.els || !state.supported) return;
    var password = state.els.input.value;
    if (!password) {
      setStatus('请输入密码', 'error');
      return;
    }

    var attempt = ++state.attempt;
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

      var items = manifest.items;
      var loaded = [];
      var failed = 0;
      for (var i = 0; i < items.length; i++) {
        if (attempt !== state.attempt) return;
        var item = items[i] || {};
        var src = typeof item.src === 'string' ? item.src.replace(/^\/+/, '') : '';
        if (!src || src.indexOf('..') !== -1 || /^[a-z]+:/i.test(src)) {
          failed++;
          continue;
        }
        try {
          setStatus('正在解密照片 ' + (i + 1) + ' / ' + items.length + '…', 'info');
          // 图片密文使用随机 UUID 文件名且内容不可变，允许浏览器按 Nginx 缓存头复用
          var photoRes = await fetchBuffer(state.base + src, 'default');
          if (attempt !== state.attempt) return;
          if (photoRes.missing) throw new Error('照片密文不存在');
          var plain = await decryptBuffer(photoRes.buffer, password);
          if (attempt !== state.attempt) return;
          var blob = new Blob([plain], {
            type: typeof item.type === 'string' && item.type ? item.type : 'application/octet-stream'
          });
          var url = URL.createObjectURL(blob);
          state.urls.push(url);
          loaded.push({ item: item, url: url });
        } catch (err) {
          failed++;
          console.warn('[private-gallery] 照片解密失败：', err);
        }
      }

      if (attempt !== state.attempt) return;
      if (!loaded.length) {
        setStatus('照片解密失败，文件可能损坏或密码不匹配', 'error');
        return;
      }
      render(loaded);
      state.els.info.textContent = failed
        ? '已解锁 ' + loaded.length + ' 张，另有 ' + failed + ' 张解密失败'
        : '已解锁 ' + loaded.length + ' 张隐私照片';
      state.els.panel.hidden = false;
      setTriggerUnlocked(true);
      setStatus('', '');
      hideModal();
      state.els.trigger.focus();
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

    // PJAX 切页：旧 DOM 已被替换，先释放旧的 Blob URL 再初始化新页面
    if (state.root !== root) {
      state.attempt++;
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
