// 角色小人形象：像素小人的渲染与清洗。名册、详情、对话选择器共用这一份。
// 契约见 core/persona_look.py —— 颜色与部件清单由后端给（/api/packs/persona-look/palette），
// 这里只做「把 look 画成 SVG」和「把用户改的值收敛成合法值」，不复制调色板。

(function (root) {
  'use strict';

  var COLOR_FIELDS = ['hair', 'skin', 'shirt', 'pants', 'accent', 'eye'];
  var HATS = ['none', 'beret', 'goggles', 'cap', 'bun'];
  var PROPS = ['none', 'wrench', 'brush', 'tablet', 'cube', 'camera', 'leaf'];
  var ISLANDS = ['grass', 'sand', 'blossom'];
  // 只在后端漏字段时兜底：后端正常都会补齐，这里不承担配色职责
  var FALLBACK = {
    hair: '#8a623c', skin: '#f3d1b0', shirt: '#5b7c65',
    pants: '#3b4252', accent: '#e09f5a', eye: '#221f24',
    hat: 'none', prop: 'none', island: 'grass',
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

  /* base 传后端给的那份（已补齐），这样编辑时只改一项也不会丢掉其它颜色 */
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
    return look;
  }

  /* 与 base（打开时后端给的那份）一致就返回空对象：没改过的东西不该写进角色记录。
     一旦用户动过任一部件，就整份存下来——「配过」和「走系统默认」是两种状态，别混。
     存整份也意味着以后调色板改了，自定义过的角色不会被悄悄换脸。 */
  function diff(look, base) {
    var keys = Object.keys(look);
    var same = base && keys.every(function (key) { return look[key] === base[key]; });
    if (same) return {};
    var out = {};
    keys.forEach(function (key) { out[key] = look[key]; });
    return out;
  }

  function rect(x, y, w, h, fill) {
    return '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" fill="' + fill + '"/>';
  }

  var VIEW = {island: '0 0 40 38', head: '12 3 16 14'};

  function svg(input, variant) {
    var look = normalize(input);
    var island = look.island;
    var grassTop = island === 'sand' ? '#d8c28c' : island === 'blossom' ? '#8cc48a' : '#7eb96f';
    var grassHi = island === 'sand' ? '#e8d6a8' : '#9ad187';
    var dirt = island === 'sand' ? '#a48758' : '#7b5b43';
    var dirtDark = island === 'sand' ? '#816840' : '#5e4330';
    var flower = island === 'blossom' ? '#f3a6b8' : '#f4d36c';

    var pixels = [
      rect(11, 34, 18, 2, 'rgba(0,0,0,0.12)'),
      rect(8, 26, 24, 3, grassTop), rect(10, 25, 20, 2, grassHi), rect(7, 27, 26, 2, grassTop),
      rect(9, 29, 22, 3, dirt), rect(11, 32, 18, 2, dirtDark), rect(14, 34, 12, 1, dirtDark),
      rect(10, 26, 1, 1, flower), rect(11, 26, 1, 1, '#fff6d6'),
      rect(28, 26, 1, 1, '#f3a6b8'), rect(29, 27, 1, 1, '#fff'),
      rect(16, 24, 3, 2, '#3a3538'), rect(21, 24, 3, 2, '#3a3538'),
      rect(17, 22, 2, 2, look.pants), rect(21, 22, 2, 2, look.pants),
      rect(15, 16, 10, 6, look.shirt), rect(16, 21, 8, 1, look.accent),
      rect(13, 17, 2, 4, look.shirt), rect(25, 17, 2, 4, look.shirt),
      rect(13, 21, 2, 1, look.skin), rect(25, 21, 2, 1, look.skin),
      rect(15, 7, 10, 9, look.skin), rect(14, 9, 1, 5, look.skin), rect(25, 9, 1, 5, look.skin),
      rect(14, 6, 12, 3, look.hair), rect(13, 7, 2, 5, look.hair), rect(25, 7, 2, 5, look.hair),
      rect(16, 5, 8, 2, look.hair),
      rect(17, 11, 1, 2, look.eye), rect(22, 11, 1, 2, look.eye),
      rect(17, 11, 1, 1, '#ffffffaa'), rect(22, 11, 1, 1, '#ffffffaa'),
      rect(15, 13, 2, 1, '#f0a6a6'), rect(23, 13, 2, 1, '#f0a6a6'),
    ];
    if (look.hat === 'beret') pixels.push(rect(14, 4, 11, 2, look.accent), rect(18, 3, 3, 1, look.accent));
    else if (look.hat === 'goggles') pixels.push(rect(15, 6, 4, 2, '#62b6cb'), rect(21, 6, 4, 2, '#62b6cb'), rect(19, 6, 2, 1, '#444'));
    else if (look.hat === 'cap') pixels.push(rect(14, 5, 12, 2, look.accent), rect(22, 6, 5, 1, look.accent));
    else if (look.hat === 'bun') pixels.push(rect(18, 3, 4, 3, look.hair), rect(19, 4, 2, 1, look.accent));

    if (look.prop === 'wrench') pixels.push(rect(26, 15, 2, 6, '#b8c0cc'), rect(25, 14, 4, 2, '#b8c0cc'));
    else if (look.prop === 'brush') pixels.push(rect(26, 15, 1, 7, '#8a6240'), rect(26, 13, 2, 2, look.accent));
    else if (look.prop === 'tablet') pixels.push(rect(25, 16, 4, 5, '#3b4252'), rect(26, 17, 2, 3, '#88d4ab'));
    else if (look.prop === 'cube') pixels.push(rect(26, 16, 4, 4, look.accent), rect(26, 16, 2, 2, '#ffffff55'));
    else if (look.prop === 'camera') pixels.push(rect(17, 18, 6, 3, '#3c404a'), rect(19, 19, 2, 1, '#8be0ff'));
    else if (look.prop === 'leaf') pixels.push(rect(26, 15, 3, 3, '#5eb878'), rect(27, 14, 2, 1, '#84d99b'));

    var view = VIEW[variant] || VIEW.island;
    return '<svg class="island-svg" viewBox="' + view + '" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
      + pixels.join('') + '</svg>';
  }

  /* 22px 的头像圆里塞整座岛会糊成一团，只取头部那一块 */
  function avatar(input) {
    return svg(input, 'head');
  }

  root.PersonaLook = {
    COLOR_FIELDS: COLOR_FIELDS,
    HATS: HATS,
    PROPS: PROPS,
    ISLANDS: ISLANDS,
    normalize: normalize,
    diff: diff,
    svg: svg,
    avatar: avatar,
  };
})(window);
