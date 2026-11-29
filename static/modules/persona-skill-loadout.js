// 角色技能装备面板的纯渲染：输入角色 + 技能目录，输出图形化卡片 HTML。
// 不含 DOM / 请求，便于离线测试。不写死样式，配色一律走 --ui-* 变量。
(function () {
  'use strict';

  var MODES = {
    pin: {label: '指定', badge: '★', title: '角色优先使用这个技能'},
    keyword: {label: '触发', badge: '✦', title: '对话提到关键词时自动启用'},
    auto: {label: '常驻', badge: '●', title: '每轮对话都带在身上'}
  };
  var MAX_EQUIP_SLOTS = 4;

  // 图标走内联 SVG：不依赖字体图标，也不引入新资源。
  var ICONS = {
    spark: '<path d="M12 2l1.9 6.1L20 10l-6.1 1.9L12 18l-1.9-6.1L4 10l6.1-1.9z"/>',
    hammer: '<path d="M4 20l8-8"/><path d="M13 3l8 8-3 3-8-8z"/><path d="M9 7l-5 5 3 3 5-5"/>',
    shield: '<path d="M12 2l8 4v6c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6z"/>',
    brush: '<path d="M4 20c4-1 6-4 7-8l6-6 3 3-6 6c-4 1-7 3-10 5z"/><path d="M15 5l3-3 4 4-3 3"/>',
    book: '<path d="M4 5a2 2 0 0 1 2-2h12v18H6a2 2 0 0 1-2-2z"/><path d="M8 7h6M8 11h6"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/>',
    flag: '<path d="M5 21V3M5 4h13l-3 4 3 4H5"/>',
    bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    cube: '<path d="M12 2l9 5-9 5-9-5z"/><path d="M3 7v10l9 5 9-5V7"/><path d="M12 12v10"/>'
  };

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function icon(name) {
    var body = ICONS[String(name || '')] || ICONS.spark;
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
      + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  }

  function modeName(mode) {
    var value = String(mode || '');
    return MODES[value] ? value : 'auto';
  }

  function modeOf(rule) {
    return modeName(rule && rule.mode);
  }

  function byId(skills) {
    var out = {};
    (skills || []).forEach(function (item) {
      if (item && item.name) out[item.name] = item;
    });
    return out;
  }

  /** 已装进角色身上的技能，按模式分组。关掉的（enabled:false）不显示。 */
  function equipped(persona, skills) {
    var catalog = byId(skills);
    var rules = (persona && persona.skill_bindings) || [];
    var groups = {pin: [], keyword: [], auto: []};
    rules.forEach(function (rule) {
      var item = catalog[rule.skill];
      if (!item || rule.enabled === false || item.slot === 'prompt') return;
      groups[modeOf(rule)].push({skill: item.name, name: item.displayName || item.name,
        desc: item.description || '', icon: item.icon, affinity: item.affinity || '',
        keywords: (rule.keywords || []).slice()});
    });
    return groups;
  }

  function cardHtml(entry, mode, selected) {
    var current = modeName(mode);
    var action = current === 'pin' ? '指定' : (current === 'keyword' ? '触发' : '常驻');
    return '<div class="psl-card' + (selected ? ' is-selected' : '') + ' psl-' + esc(current)
      + '" data-skill-card="' + esc(entry.skill) + '" data-card-mode="' + esc(current)
      + '" role="button" tabindex="0" title="' + esc(entry.desc || entry.name) + '">'
      + '<span class="psl-card-icon">' + icon(entry.icon) + '</span>'
      + '<span class="psl-card-main"><b>' + esc(entry.name) + '</b>'
      + '<small>' + esc(entry.desc || entry.affinity || '角色技能') + '</small></span>'
      + '<button type="button" class="psl-card-badge" data-skill-cue="' + esc(entry.skill)
      + '" title="改为按对话触发">' + action + '</button>'
      + '</div>';
  }

  function slotHtml(entry, index) {
    if (!entry) return '<div class="psl-slot psl-slot-empty"><span>+</span><small>空槽位</small></div>';
    return '<div class="psl-slot psl-slot-filled" title="' + esc(entry.desc || entry.name) + '">'
      + '<span class="psl-slot-no">' + (index + 1) + '</span>'
      + '<span class="psl-slot-icon">' + icon(entry.icon) + '</span>'
      + '<b>' + esc(entry.name) + '</b>'
      + '<button type="button" class="psl-slot-off" data-skill-remove="' + esc(entry.skill) + '" title="卸下" aria-label="卸下 ' + esc(entry.name) + '">×</button>'
      + '</div>';
  }

  /**
   * @param persona 角色详情（含 skill_bindings）
   * @param skills  技能目录（/api/packs/skills 的 items）
   * @param state   {category:string, query:string}
   */
  function render(persona, skills, state) {
    var opts = state || {};
    var groups = equipped(persona, skills);
    var catalog = byId(skills);
    var bound = {};
    Object.keys(groups).forEach(function (mode) {
      groups[mode].forEach(function (entry) { bound[entry.skill] = mode; });
    });
    var html = '<div class="psl-panel">';

    // 装备槽：pin 技能常驻在最显眼的位置，突出「指定优先」
    html += '<div class="psl-section-head"><span class="psl-title">装备槽</span>'
      + '<span class="psl-sub">角色优先使用这里的技能</span></div>';
    html += '<div class="psl-slots">';
    for (var i = 0; i < MAX_EQUIP_SLOTS; i++) html += slotHtml(groups.pin[i], i);
    html += '</div>';

    // 已装配的其它能力：按对话触发 / 常驻
    var others = groups.keyword.concat(groups.auto);
    if (others.length) {
      html += '<div class="psl-section-head"><span class="psl-title">已有能力</span>'
        + '<span class="psl-sub">✦ 按对话触发 · ● 每轮常驻</span></div>';
      html += '<div class="psl-cards">';
      others.forEach(function (entry) { html += cardHtml(entry, bound[entry.skill], false); });
      html += '</div>';
    }

    // 技能库：分类 chip + 搜索；历史 prompt 槽位技能不混进来
    var categories = {};
    var candidates = (skills || []).filter(function (item) {
      return item && item.name && item.slot !== 'prompt';
    });
    candidates.forEach(function (item) {
      var cat = item.affinity || '通用';
      categories[cat] = (categories[cat] || 0) + 1;
    });
    html += '<div class="psl-section-head"><span class="psl-title">技能库</span>'
      + '<span class="psl-sub">点卡片指定 · 点 ✦ 设为对话触发</span></div>';
    html += '<div class="psl-chips"><button type="button" class="psl-chip' + (opts.category ? '' : ' is-on')
      + '" data-skill-category="">全部 <span>' + candidates.length + '</span></button>';
    Object.keys(categories).sort().forEach(function (cat) {
      html += '<button type="button" class="psl-chip' + (opts.category === cat ? ' is-on' : '')
        + '" data-skill-category="' + esc(cat) + '">' + esc(cat) + ' <span>' + categories[cat] + '</span></button>';
    });
    html += '</div>';
    var query = String(opts.query || '').trim().toLowerCase();
    var shown = candidates.filter(function (item) {
      if (opts.category && (item.affinity || '通用') !== opts.category) return false;
      if (!query) return true;
      return [item.displayName, item.name, item.description].join(' ').toLowerCase().indexOf(query) >= 0;
    }).slice(0, 12);
    html += '<div class="psl-cards psl-cards-lib">';
    if (!shown.length) html += '<div class="psl-empty">这个分类没有可装配的技能</div>';
    shown.forEach(function (item) {
      var entry = {skill: item.name, name: item.displayName || item.name,
        desc: item.description || '', icon: item.icon, affinity: item.affinity || ''};
      html += cardHtml(entry, bound[item.name] || 'auto', !!bound[item.name]);
    });
    html += '</div>';

    html += '</div>';
    return html;
  }

  // 关键词：中文展示名按二字词拆开（「收尾验收」→ 收尾 / 验收），
  // 再加技能 id 的英文词根。整词命中率太低，对话里很少原样出现完整技能名。
  function keywordsFor(skill) {
    var out = [];
    var name = String((skill && skill.displayName) || '').trim();
    if (name) {
      out.push(name);
      if (/[\u4e00-\u9fff]/.test(name) && name.length >= 4) {
        for (var i = 0; i + 2 <= name.length && out.length < 5; i += 2) {
          var piece = name.substr(i, 2);
          if (out.indexOf(piece) < 0) out.push(piece);
        }
      }
    }
    var id = String((skill && skill.name) || '').split('-').filter(Boolean);
    id.slice(0, 3).forEach(function (part) {
      if (part.length > 1 && out.indexOf(part) < 0) out.push(part);
    });
    return out.slice(0, 6);
  }

  /** 把一次卡片操作变成完整的 bindings（其它技能原样保留）。 */
  function toggleBinding(persona, skill, mode, catalog) {
    var rules = ((persona && persona.skill_bindings) || []).map(function (rule) {
      return JSON.parse(JSON.stringify(rule));
    });
    var index = -1;
    for (var i = 0; i < rules.length; i++) {
      if (rules[i].skill === skill) { index = i; break; }
    }
    var existing = index >= 0 ? rules[index] : null;
    if (existing && modeOf(existing) === mode) {
      rules.splice(index, 1);   // 再点一次 = 卸下
    } else if (existing) {
      existing.mode = mode;
      existing.enabled = true;
      if (mode !== 'keyword') existing.keywords = [];
      else if (!existing.keywords || !existing.keywords.length) {
        existing.keywords = keywordsFor((catalog || []).filter(function (s) { return s.name === skill; })[0]);
      }
    } else {
      var rule = {skill: skill, mode: mode, enabled: true, reference: '', keywords: []};
      if (mode === 'keyword') {
        rule.keywords = keywordsFor((catalog || []).filter(function (s) { return s.name === skill; })[0]);
      }
      rules.push(rule);
    }
    return rules;
  }

  window.PersonaSkillLoadout = {
    render: render, equipped: equipped, toggleBinding: toggleBinding,
    keywordsFor: keywordsFor, MODES: MODES, MAX_EQUIP_SLOTS: MAX_EQUIP_SLOTS
  };
})();
