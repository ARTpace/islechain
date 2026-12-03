// 小人形象编辑器：技能库「形象」区里给角色挑像素小人的样子。
// 渲染与清洗全走 persona-look.js，这里只摆控件；配色目录由宿主从后端取来传进来。

(function (root) {
  'use strict';

  var LOOK = root.PersonaLook;
  var COLORS = [
    ['hair', '头发'], ['skin', '肤色'], ['shirt', '上衣'],
    ['pants', '裤子'], ['accent', '点缀'], ['eye', '眼睛'],
  ];
  var HAT_NAMES = {none: '不戴', beret: '贝雷帽', goggles: '护目镜', cap: '棒球帽', bun: '发髻'};
  var PROP_NAMES = {none: '空手', wrench: '扳手', brush: '画笔', tablet: '数位板', cube: '方块', camera: '相机', leaf: '树叶'};
  var ISLAND_NAMES = {grass: '草地岛', sand: '沙丘岛', blossom: '花岛'};
  var SPECIES_NAMES = {human: '人类', cat: '猫', fox: '狐狸', rabbit: '兔子', panda: '熊猫', bear: '熊'};
  var AVATARS = [['pixel', '像素小人', '和角色库统一'], ['portrait', '立绘', '用生成的写实头像']];

  function labelled(text, control, className) {
    var row = document.createElement('label');
    row.className = className || 'look-row';
    var span = document.createElement('span');
    span.textContent = text;
    row.append(span, control);
    return row;
  }

  function select(options, value, names) {
    var box = document.createElement('select');
    options.forEach(function (id) {
      var item = document.createElement('option');
      item.value = id;
      item.textContent = names[id] || id;
      box.append(item);
    });
    box.value = value;
    return box;
  }

  /**
   * persona: {id, look, avatar_style, thumbnail}
   * options: {onChange, palette}
   *   onChange(look, avatarStyle) 由宿主决定怎么存；look 只含用户改过的字段
   */
  function mount(container, persona, options) {
    options = options || {};
    var notify = options.notify || function () {};
    var base = LOOK.normalize(persona.look);
    var look = LOOK.normalize(persona.look, base);
    var style = persona.avatar_style === 'portrait' ? 'portrait' : 'pixel';

    var body = document.createElement('div');
    body.className = 'look-editor';

    var preview = document.createElement('div');
    preview.className = 'look-preview';
    var previewHint = document.createElement('small');
    previewHint.textContent = '名册与对话里显示的样子';
    preview.append(previewHint);

    function paint() {
      preview.innerHTML = '';
      preview.append(previewHint, Object.assign(document.createElement('div'), {
        className: 'look-preview-stage', innerHTML: LOOK.svg(look),
      }));
      previewHint.textContent = style === 'portrait'
        ? (persona.thumbnail ? '当前头像：立绘缩略图（切换成像素小人见左侧）' : '没有立绘，暂时仍显示像素小人')
        : '名册与对话里显示的样子';
    }

    function commit() {
      paint();
      options.onChange ? options.onChange(LOOK.diff(look, base), style) : null;
    }

    var colorGrid = document.createElement('div');
    colorGrid.className = 'look-colors';
    COLORS.forEach(function (pair) {
      var key = pair[0];
      var input = document.createElement('input');
      input.type = 'color';
      input.value = look[key];
      input.setAttribute('aria-label', pair[1]);
      input.oninput = function () { look[key] = LOOK.normalize({[key]: input.value}, look)[key]; paint(); };
      input.onchange = commit;
      colorGrid.append(labelled(pair[1], input));
    });

    var parts = document.createElement('div');
    parts.className = 'look-parts';
    var species = select(LOOK.SPECIES || ['human'], look.species || 'human', SPECIES_NAMES);
    var hat = select(LOOK.HATS, look.hat, HAT_NAMES);
    var prop = select(LOOK.PROPS, look.prop, PROP_NAMES);
    var island = select(LOOK.ISLANDS, look.island, ISLAND_NAMES);
    species.onchange = function () { look.species = species.value; commit(); };
    hat.onchange = function () { look.hat = hat.value; commit(); };
    prop.onchange = function () { look.prop = prop.value; commit(); };
    island.onchange = function () { look.island = island.value; commit(); };
    parts.append(
      labelled('人种', species, 'look-row'),
      labelled('帽子', hat, 'look-row'),
      labelled('道具', prop, 'look-row'),
      labelled('底座', island, 'look-row')
    );

    var styleRow = document.createElement('div');
    styleRow.className = 'yuan-row';
    styleRow.setAttribute('role', 'group');
    styleRow.setAttribute('aria-label', '头像来源');
    AVATARS.forEach(function (item) {
      var chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'yuan-chip';
      chip.innerHTML = '<b></b><small></small>';
      chip.querySelector('b').textContent = item[1];
      chip.querySelector('small').textContent = item[2];
      chip.setAttribute('aria-pressed', String(style === item[0]));
      chip.onclick = function () {
        if (item[0] === 'portrait' && !persona.thumbnail) {
          notify('这个角色还没有立绘：先在「形象」里生成或上传一张，再切成立绘头像');
          return;
        }
        style = item[0];
        styleRow.querySelectorAll('.yuan-chip').forEach(function (node) {
          node.setAttribute('aria-pressed', String(node === chip));
        });
        commit();
      };
      styleRow.append(chip);
    });

    var tools = document.createElement('div');
    tools.className = 'look-tools';
    var swatches = document.createElement('div');
    swatches.className = 'look-swatches';
    (options.palette || []).forEach(function (item) {
      var swatch = document.createElement('button');
      swatch.type = 'button';
      swatch.className = 'look-swatch';
      swatch.title = '套用这套配色';
      swatch.setAttribute('aria-label', '套用配色');
      swatch.innerHTML = LOOK.svg(item);
      swatch.onclick = function () {
        look = LOOK.normalize(item, base);
        syncControls();
        commit();
      };
      swatches.append(swatch);
    });
    var reset = document.createElement('button');
    reset.type = 'button';
    reset.className = 'btn btn-soft btn-sm';
    reset.textContent = '还原';
    reset.title = '回到打开这个角色时的样子（不改其它字段）';
    reset.onclick = function () {
      look = LOOK.normalize(base, base);
      syncControls();
      commit();
    };
    tools.append(swatches, reset);

    function syncControls() {
      colorGrid.querySelectorAll('input[type=color]').forEach(function (input, index) {
        input.value = look[COLORS[index][0]];
      });
      hat.value = look.hat;
      prop.value = look.prop;
      island.value = look.island;
    }

    var previewCol = document.createElement('div');
    previewCol.className = 'look-preview-col';
    previewCol.append(preview, styleRow);
    var controls = document.createElement('div');
    controls.className = 'look-controls';
    controls.append(colorGrid, parts, tools);
    body.append(previewCol, controls);

    paint();
    syncControls();
    container.replaceChildren(body);
    return {look: look, avatarStyle: style};
  }

  root.PersonaLookEditor = {mount: mount};
})(window);
