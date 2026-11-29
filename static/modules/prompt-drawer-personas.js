/* 提示词抽屉里的「角色条」与说明文案。
   纯字符串拼装，不碰 DOM：抽屉那边只负责给数据和点击行为，渲染结果可测。
   角色名来自用户数据，必须转义后再拼进 innerHTML。 */
(function (root) {
    'use strict';

    var MAX_CARDS = 24;

    function esc(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function faceHtml(persona, renderFace) {
        if (persona && persona.avatar_style === 'portrait' && persona.thumbnail) {
            return '<img src="' + esc(persona.thumbnail) + '" alt="" loading="lazy">';
        }
        return typeof renderFace === 'function' ? String(renderFace(persona) || '') : '';
    }

    function cardHtml(persona, activeId, renderFace) {
        var id = String((persona && persona.id) || '');
        var name = String((persona && (persona.name || persona.id)) || '');
        var on = !!id && id === String(activeId || '');
        return '<button type="button" class="sp-ai-persona' + (on ? ' is-on' : '') + '"'
            + ' data-ai-persona="' + esc(id) + '" title="' + esc(name) + '">'
            + '<span class="sp-ai-persona-face">' + faceHtml(persona, renderFace) + '</span>'
            + '<b>' + esc(name) + '</b>'
            + '</button>';
    }

    /* 当前角色永远排第一：名册 60+ 人，只显示前 24 张时最该看到的那张不能被截掉。 */
    function ordered(rows, activeId) {
        var active = null;
        var rest = [];
        rows.forEach(function (item) {
            if (!active && item.id === activeId) active = item;
            else rest.push(item);
        });
        return active ? [active].concat(rest) : rest;
    }

    function stripHtml(personas, activeId, renderFace) {
        var rows = (personas || []).filter(function (item) { return item && item.id; });
        if (!rows.length) return '';
        return '<div class="sp-ai-personas">'
            + ordered(rows, String(activeId || '')).slice(0, MAX_CARDS)
                .map(function (item) { return cardHtml(item, activeId, renderFace); }).join('')
            + '</div>';
    }

    root.PromptDrawerPersonas = {
        MAX_CARDS: MAX_CARDS,
        esc: esc,
        faceHtml: faceHtml,
        cardHtml: cardHtml,
        stripHtml: stripHtml,
    };
})(window);
