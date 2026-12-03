// 角色小人形象：像素小人（1px 网格 + 自动描边），名册、详情、对话选择器共用这一份。
// 契约见 core/persona_look.py —— 颜色与部件清单由后端给（/api/packs/persona-look/palette）。
// 画法：在 48×56 字符网格上画像素，自动描 1px 深色边，最后把同色横向像素合并成 <rect>。

(function (root) {
  'use strict';

  var COLOR_FIELDS = ['hair', 'skin', 'shirt', 'pants', 'accent', 'eye'];
  var HATS = ['none', 'beret', 'goggles', 'cap', 'bun'];
  var PROPS = ['none', 'wrench', 'brush', 'tablet', 'cube', 'camera', 'leaf'];
  var ISLANDS = ['grass', 'sand', 'blossom'];
  var SPECIES = ['human', 'cat', 'fox', 'rabbit', 'panda', 'bear'];
  var FALLBACK = {
    hair: '#8a623c', skin: '#f3d1b0', shirt: '#5b7c65',
    pants: '#3b4252', accent: '#e09f5a', eye: '#221f24',
    hat: 'none', prop: 'none', island: 'grass', species: 'human',
  };
  var COLOR_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;

  function color(value, fallback) {
    var text = String(value == null ? '' : value).trim();
    return COLOR_RE.test(text) ? text : fallback;
  }
  function choice(value, options, fallback) {
    var text = String(value == null ? '' : value).trim().toLowerCase();
    return options.indexOf(text) >= 0 ? text : fallback;
  }
  function normalize(raw, base) {
    var source = raw && typeof raw === 'object' ? raw : {};
    var under = base && typeof base === 'object' ? base : FALLBACK;
    var look = {};
    COLOR_FIELDS.forEach(function (key) {
      look[key] = color(source[key], color(under[key], FALLBACK[key]));
    });
    look.hat = choice(source.hat, HATS, choice(under.hat, HATS, 'none'));
    look.prop = choice(source.prop, PROPS, choice(under.prop, PROPS, 'none'));
    look.island = choice(source.island, ISLANDS, choice(under.island, ISLANDS, 'grass'));
    look.species = choice(source.species, SPECIES, choice(under.species, SPECIES, 'human'));
    return look;
  }
  function diff(look, base) {
    var keys = Object.keys(look);
    var same = base && keys.every(function (key) { return look[key] === base[key]; });
    if (same) return {};
    var out = {};
    keys.forEach(function (key) { out[key] = look[key]; });
    return out;
  }

  function rgb(hex) {
    var text = String(hex).replace('#', '');
    if (text.length === 3) text = text[0] + text[0] + text[1] + text[1] + text[2] + text[2];
    if (text.length === 8) text = text.slice(0, 6);
    if (!/^[0-9a-f]{6}$/i.test(text)) return [128, 128, 128];
    return [parseInt(text.slice(0, 2), 16), parseInt(text.slice(2, 4), 16), parseInt(text.slice(4, 6), 16)];
  }
  function shade(hex, amt) {
    var target = amt > 0 ? 255 : 0;
    var k = Math.min(1, Math.abs(amt));
    return '#' + rgb(hex).map(function (v) {
      var out = Math.round(v + (target - v) * k);
      return ('0' + out.toString(16)).slice(-2);
    }).join('');
  }

  var GW = 48;
  var GH = 56;

  function buf() {
    var grid = [];
    for (var y = 0; y < GH; y++) grid.push(new Array(GW).fill('.'));
    return grid;
  }
  function put(g, x, y, c) {
    x = Math.round(x); y = Math.round(y);
    if (x < 0 || y < 0 || x >= GW || y >= GH) return;
    g[y][x] = c;
  }
  function box(g, x, y, w, h, c) {
    for (var j = 0; j < h; j++) for (var i = 0; i < w; i++) put(g, x + i, y + j, c);
  }
  function row(g, x, y, w, c) { box(g, x, y, w, 1, c); }
  function ell(g, cx, cy, rx, ry, c) {
    for (var y = Math.floor(cy - ry) - 1; y <= Math.ceil(cy + ry); y++) {
      for (var x = Math.floor(cx - rx) - 1; x <= Math.ceil(cx + rx); x++) {
        var dx = (x + 0.5 - cx) / rx;
        var dy = (y + 0.5 - cy) / ry;
        if (dx * dx + dy * dy <= 1) put(g, x, y, c);
      }
    }
  }
  function rrf(g, x, y, w, h, r, c) {
    for (var j = 0; j < h; j++) {
      for (var i = 0; i < w; i++) {
        var px = i + 0.5;
        var py = j + 0.5;
        var dx = Math.max(r - px, 0, px - (w - r));
        var dy = Math.max(r - py, 0, py - (h - r));
        if (dx * dx + dy * dy <= r * r) put(g, x + i, y + j, c);
      }
    }
  }
  /* 只描「外轮廓」：已有深色缝的地方不会被覆盖 */
  function outline(g) {
    var edge = [];
    for (var y = 0; y < GH; y++) {
      for (var x = 0; x < GW; x++) {
        if (g[y][x] !== '.') continue;
        var hit = (y > 0 && g[y - 1][x] !== '.' && g[y - 1][x] !== 'o')
          || (y < GH - 1 && g[y + 1][x] !== '.' && g[y + 1][x] !== 'o')
          || (x > 0 && g[y][x - 1] !== '.' && g[y][x - 1] !== 'o')
          || (x < GW - 1 && g[y][x + 1] !== '.' && g[y][x + 1] !== 'o');
        if (hit) edge.push([x, y]);
      }
    }
    edge.forEach(function (p) { g[p[1]][p[0]] = 'o'; });
  }
  function toSvg(g, pal) {
    var out = [];
    for (var y = 0; y < GH; y++) {
      var x = 0;
      while (x < GW) {
        var c = g[y][x];
        if (c === '.') { x++; continue; }
        var len = 1;
        while (x + len < GW && g[y][x + len] === c) len++;
        out.push('<rect x="' + x + '" y="' + y + '" width="' + len + '" height="1" fill="'
          + (pal[c] || '#ff00ff') + '"/>');
        x += len;
      }
    }
    return out.join('');
  }

  var VIEW = {island: '0 0 48 56', head: '10 0 28 27'};

  function furOf(look) {
    return look.species === 'panda' ? '#2f3038' : look.hair;
  }

  function palette(look) {
    var island = look.island;
    var grass = island === 'sand' ? '#dcc79a' : island === 'blossom' ? '#8ec78c' : '#7dbd70';
    var dirt = island === 'sand' ? '#aa8d5f' : '#7d5d44';
    var hair = look.species === 'panda' ? '#eef1f6' : look.hair;
    var fur = furOf(look);
    return {
      o: '#241d29',
      H: hair, h: shade(hair, -0.28), '^': shade(hair, 0.38),
      S: look.skin, s: shade(look.skin, -0.14), k: shade(look.skin, -0.32),
      E: '#20202a', W: '#ffffff', M: '#b4565a', R: '#eda3a3',
      C: look.shirt, c: shade(look.shirt, -0.22), '+': shade(look.shirt, 0.32),
      P: look.pants, p: shade(look.pants, -0.2),
      A: look.accent, a: shade(look.accent, -0.22),
      B: '#4a4351', b: '#2a2530', x: '#655d74',
      F: fur, f: shade(fur, -0.28), t: shade(fur, 0.42),
      G: grass, g: shade(grass, -0.26), X: shade(grass, 0.26),
      D: dirt, d: shade(dirt, -0.26),
      q: '#c9d0da', Q: '#8b95a3', z: '#eef2f7', w: '#8a6240',
      j: '#2b3138', l: '#6cc3d8', m: '#cdf3fb', T: '#3d4650', v: '#525863',
      U: '#333a46', u: '#8fd7ae', V: '#cdf2de', i: '#5da882',
      N: '#5eb878', n: '#84d99b', e: '#3f7f52', L: '#8be0ff', K: '#2b3440',
    };
  }

  function draw(look) {
    var g = buf();
    var sp = look.species;

    /* —— 岛 —— */
    ell(g, 24, 46.4, 15, 3.6, 'G');
    ell(g, 24, 45, 12, 1.6, 'X');
    ell(g, 24, 49.6, 12.6, 3.2, 'D');
    ell(g, 24, 51.6, 9.6, 1.4, 'd');
    put(g, 12, 44, 'g'); put(g, 36, 45, 'g');
    row(g, 14, 43, 2, 'A'); row(g, 33, 44, 2, 'R');

    /* —— 尾巴 —— */
    if (sp === 'cat') {
      box(g, 8, 32, 3, 7, 'F'); box(g, 7, 30, 3, 3, 'F'); put(g, 8, 29, 't');
    } else if (sp === 'fox') {
      box(g, 7, 32, 3, 8, 'F'); box(g, 6, 29, 4, 4, 'F'); box(g, 6, 28, 4, 2, 't');
    } else if (sp === 'rabbit') {
      ell(g, 10, 36, 2.2, 2.2, 'W'); put(g, 10, 35, 'E');
    } else if (sp === 'bear') {
      ell(g, 10, 36, 2, 2, 'f');
    }

    /* —— 腿、鞋 —— */
    box(g, 17, 36, 5, 6, 'P');
    box(g, 24, 36, 5, 6, 'p');
    box(g, 15, 40, 8, 5, 'B');
    box(g, 25, 40, 8, 5, 'B');
    row(g, 15, 40, 8, 'x'); row(g, 25, 40, 8, 'x');
    row(g, 15, 44, 8, 'b'); row(g, 25, 44, 8, 'b');

    /* —— 身体：夹克 —— */
    rrf(g, 15, 23, 18, 13, 4, 'C');
    box(g, 30, 25, 2, 9, 'c');
    row(g, 17, 34, 14, 'c');
    // 肩线高光
    row(g, 17, 23, 9, '+');
    // 衣领 V
    put(g, 21, 23, 'k'); put(g, 22, 24, 's'); put(g, 25, 24, 's'); put(g, 26, 23, 'k');
    put(g, 23, 25, 'k'); put(g, 24, 25, 'k');
    // 门襟
    row(g, 23, 26, 2, '+'); row(g, 23, 27, 2, 'c'); row(g, 23, 28, 2, '+');
    row(g, 23, 29, 2, 'c'); row(g, 23, 30, 2, '+');
    // 口袋 + 徽章
    box(g, 27, 28, 4, 4, 'c'); row(g, 27, 28, 4, 'a');
    box(g, 18, 26, 3, 3, 'A'); row(g, 18, 26, 3, 'a');

    /* —— 手臂：从肩线长下来，袖子有袖口 —— */
    box(g, 11, 24, 4, 10, 'C');
    box(g, 33, 24, 4, 10, 'c');
    row(g, 11, 24, 4, '+');
    row(g, 11, 32, 4, 'a'); row(g, 33, 32, 4, 'a');
    box(g, 11, 33, 4, 4, 'S');
    box(g, 33, 33, 4, 4, 's');

    /* —— 脖子与头 —— */
    box(g, 21, 21, 6, 3, 's');
    rrf(g, 13, 5, 22, 17, 6, 'S');
    box(g, 32, 9, 2, 10, 's');
    row(g, 17, 20, 14, 's');
    box(g, 12, 13, 1, 4, 's');
    box(g, 34, 13, 1, 4, 's');

    /* —— 头发：圆盖 + 侧发 + 分缝刘海 —— */
    rrf(g, 12, 2, 24, 12, 6, 'H');
    box(g, 11, 9, 2, 9, 'H');
    box(g, 35, 9, 2, 9, 'h');
    row(g, 17, 4, 7, '^'); row(g, 16, 5, 4, '^');
    // 刘海：从左上扫到右下
    row(g, 13, 12, 8, 'H'); row(g, 28, 12, 7, 'H');
    row(g, 13, 13, 4, 'H'); row(g, 30, 13, 5, 'h');
    put(g, 16, 13, 'h'); put(g, 17, 13, 'H');

    /* —— 种族 —— */
    if (sp === 'cat') {
      row(g, 17, 0, 4, 'F'); row(g, 16, 1, 6, 'F'); row(g, 16, 2, 6, 'F'); row(g, 17, 3, 4, 'F');
      row(g, 28, 0, 4, 'F'); row(g, 27, 1, 6, 'F'); row(g, 27, 2, 6, 'F'); row(g, 28, 3, 4, 'F');
      put(g, 18, 2, 'R'); put(g, 29, 2, 'R');
      put(g, 10, 17, 'W'); put(g, 10, 18, 'W');
      put(g, 36, 17, 'W'); put(g, 36, 18, 'W');
    } else if (sp === 'fox') {
      row(g, 18, 0, 2, 'F'); row(g, 17, 1, 4, 'F'); row(g, 17, 2, 4, 'F');
      row(g, 16, 3, 6, 'F'); row(g, 16, 4, 6, 'F');
      row(g, 29, 0, 2, 'F'); row(g, 28, 1, 4, 'F'); row(g, 28, 2, 4, 'F');
      row(g, 27, 3, 6, 'F'); row(g, 27, 4, 6, 'F');
      put(g, 18, 3, 't'); put(g, 29, 3, 't');
      row(g, 19, 19, 10, 't'); row(g, 20, 20, 8, 't');
    } else if (sp === 'rabbit') {
      box(g, 18, 0, 3, 8, 'F'); box(g, 27, 0, 3, 8, 'F');
      box(g, 19, 1, 1, 6, 'R'); box(g, 28, 1, 1, 6, 'R');
      row(g, 23, 19, 2, 'R');
    } else if (sp === 'panda') {
      ell(g, 17, 4, 4.2, 3.8, 'F');
      ell(g, 31, 4, 4.2, 3.8, 'F');
      ell(g, 19, 15.4, 2.7, 3.3, 'F');
      ell(g, 29, 15.4, 2.7, 3.3, 'F');
      ell(g, 24, 19.4, 3, 1.7, 'W');
      row(g, 23, 19, 2, 'E');
    } else if (sp === 'bear') {
      ell(g, 17, 4, 4.4, 4, 'F');
      ell(g, 31, 4, 4.4, 4, 'F');
      ell(g, 17, 4, 2, 1.6, 'f');
      ell(g, 31, 4, 2, 1.6, 'f');
      ell(g, 24, 19.5, 4.2, 2.4, 't');
      row(g, 23, 18, 2, 'f');
    }

    /* —— 五官 —— */
    box(g, 18, 14, 3, 4, 'W');
    box(g, 27, 14, 3, 4, 'W');
    box(g, 19, 15, 2, 3, 'E');
    box(g, 28, 15, 2, 3, 'E');
    put(g, 19, 15, 'W'); put(g, 28, 15, 'W');
    put(g, 24, 17, 'k');
    put(g, 22, 19, 'M'); put(g, 23, 20, 'M'); put(g, 24, 20, 'M'); put(g, 25, 19, 'M');
    row(g, 15, 17, 2, 'R'); row(g, 31, 17, 2, 'R');

    /* —— 帽子 —— */
    if (look.hat === 'beret') {
      ell(g, 24, 5, 12, 3, 'A');
      ell(g, 24, 4, 10, 1.8, 'a');
      box(g, 23, 1, 2, 3, 'A');
    } else if (look.hat === 'goggles') {
      row(g, 13, 12, 22, 'j');
      box(g, 16, 10, 6, 4, 'l'); box(g, 26, 10, 6, 4, 'l');
      row(g, 17, 10, 3, 'm'); row(g, 27, 10, 3, 'm');
      row(g, 22, 11, 2, 'T');
    } else if (look.hat === 'cap') {
      rrf(g, 13, 2, 22, 5, 2, 'A');
      row(g, 14, 2, 20, 'a');
      box(g, 24, 7, 11, 2, 'a');
      box(g, 23, 0, 2, 2, 'a');
    } else if (look.hat === 'bun') {
      ell(g, 24, 2, 4, 3, 'H');
      row(g, 21, 5, 7, 'A');
      put(g, 22, 1, '^'); put(g, 23, 1, '^');
    }

    /* —— 手持道具 —— */
    if (look.prop === 'wrench') {
      box(g, 39, 28, 2, 12, 'q');
      box(g, 37, 25, 6, 3, 'q');
      row(g, 39, 25, 2, 'Q');
      put(g, 39, 29, 'z'); put(g, 40, 29, 'z');
    } else if (look.prop === 'brush') {
      box(g, 39, 30, 2, 9, 'w');
      box(g, 37, 28, 6, 2, 'A');
      put(g, 38, 27, 'a'); put(g, 39, 27, 'a');
    } else if (look.prop === 'tablet') {
      box(g, 36, 30, 7, 9, 'U');
      box(g, 37, 31, 5, 7, 'u');
      row(g, 37, 31, 5, 'V');
      row(g, 38, 33, 3, 'i'); row(g, 38, 35, 3, 'i');
    } else if (look.prop === 'cube') {
      box(g, 36, 31, 7, 7, 'A');
      row(g, 36, 31, 7, '+');
      box(g, 37, 32, 3, 2, 'a');
    } else if (look.prop === 'camera') {
      box(g, 32, 32, 10, 6, 'T');
      box(g, 34, 31, 4, 1, 'v');
      ell(g, 37, 35, 2.4, 2.4, 'L');
      ell(g, 37, 35, 1.2, 1.2, 'K');
      put(g, 36, 34, 'W');
    } else if (look.prop === 'leaf') {
      box(g, 37, 28, 4, 3, 'N');
      row(g, 37, 28, 4, 'n');
      box(g, 38, 31, 1, 4, 'e');
    }

    outline(g);
    return g;
  }

  function svg(input, variant) {
    var look = normalize(input);
    var view = VIEW[variant] || VIEW.island;
    return '<svg class="island-svg" viewBox="' + view + '" xmlns="http://www.w3.org/2000/svg"'
      + ' shape-rendering="crispEdges" aria-hidden="true">'
      + toSvg(draw(look), palette(look)) + '</svg>';
  }

  function avatar(input) {
    return svg(input, 'head');
  }

  root.PersonaLook = {
    COLOR_FIELDS: COLOR_FIELDS,
    HATS: HATS,
    PROPS: PROPS,
    ISLANDS: ISLANDS,
    SPECIES: SPECIES,
    normalize: normalize,
    diff: diff,
    svg: svg,
    avatar: avatar,
  };
})(window);
