/* 对话页的角色选择器：只负责「有哪些角色 / 选了谁」。
   会话绑定、形象注入、换角色开新对话这些决定留在页面里，模块不猜。 */
(function (root) {
    'use strict';
    var NOBODY = '';

    function normalize(list) {
        var rows = Array.isArray(list) ? list : [];
        return rows
            .filter(function (item) { return item && (item.id || item.name); })
            .map(function (item) {
                var id = String(item.id || item.name);
                return {
                    id: id,
                    name: String(item.name || id),
                    thumbnail: String(item.thumbnail || ''),
                    head: String(item.head || ''),
                    look: item.look && typeof item.look === 'object' ? item.look : null,
                    avatarStyle: item.avatar_style === 'portrait' ? 'portrait' : 'pixel',
                    visualReady: !!item.visual_ready,
                };
            })
            .sort(function (a, b) { return a.name.localeCompare(b.name, 'zh-Hans-CN'); });
    }

    function labelOf(personas, id) {
        var found = (personas || []).filter(function (item) { return item.id === id; })[0];
        return found ? found.name : '不用角色';
    }

    /* 首句发出前角色只存在于「预选」里，发出后以会话记录为准。
       两者都为空才是真的无角色，不要用 conversation 覆盖预选。 */
    function personaForRequest(pending, conversation) {
        return pending || conversation || NOBODY;
    }

    function chevron(document) {
        var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('width', '12');
        svg.setAttribute('height', '12');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2');
        svg.setAttribute('aria-hidden', 'true');
        var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        path.setAttribute('d', 'm6 9 6 6 6-6');
        svg.appendChild(path);
        return svg;
    }

    function create(options) {
        var document = options.document || root.document;
        var container = options.container;
        var fetchImpl = options.fetch || root.fetch.bind(root);
        var getHeaders = options.getHeaders || function () { return {}; };
        var onSelect = options.onSelect || function () {};
        var personas = [];
        var current = NOBODY;
        var loaded = false;
        var loading = null;

        var button = document.createElement('button');
        button.type = 'button';
        button.id = 'chatPersonaPick';
        button.className = 'chat-model-pick chat-persona-pick';
        button.setAttribute('aria-haspopup', 'listbox');
        button.setAttribute('aria-expanded', 'false');
        var caption = document.createElement('span');
        caption.textContent = '不用角色';
        button.append(caption, chevron(document));

        var menu = document.createElement('div');
        menu.id = 'chatPersonaMenu';
        menu.className = 'chat-model-menu chat-persona-menu';
        menu.setAttribute('role', 'listbox');
        menu.setAttribute('aria-label', '对话角色');
        menu.hidden = true;

        if (container) container.replaceChildren(button, menu);

        function paintButton() {
            caption.textContent = labelOf(personas, current);
            button.title = current ? '当前角色：' + labelOf(personas, current) : '选一个角色来对话';
            button.setAttribute('aria-pressed', String(!!current));
        }

        function personaItem(persona) {
            var item = document.createElement('button');
            item.type = 'button';
            item.className = 'anima-ctrl-menu-item chat-persona-item';
            item.dataset.persona = persona ? persona.id : NOBODY;
            item.setAttribute('role', 'option');
            // 头像优先级：配了贴纸立绘（avatar_style='portrait'）就用生成图，
            // 否则退回代码画的像素小人
            var hasThumb = !!(persona && persona.thumbnail);
            var portrait = !!(persona && persona.avatarStyle === 'portrait' && persona.head);
            var avatar = document.createElement(portrait ? 'img' : 'span');
            avatar.className = 'chat-persona-avatar';
            if (portrait) {
                avatar.src = persona.head;
                avatar.alt = '';
                avatar.loading = 'lazy';
            } else if (persona && persona.look && root.PersonaLook) {
                avatar.innerHTML = root.PersonaLook.avatar(persona.look);
            } else if (hasThumb) {
                avatar = document.createElement('img');
                avatar.className = 'chat-persona-avatar';
                avatar.src = persona.thumbnail;
                avatar.alt = '';
                avatar.loading = 'lazy';
            }
            var name = document.createElement('span');
            name.className = 'chat-persona-name';
            name.textContent = persona ? persona.name : '不用角色';
            var chk = document.createElement('span');
            chk.className = 'chk';
            chk.textContent = '✓';
            item.append(avatar, name);
            if (persona && persona.visualReady) {
                var badge = document.createElement('span');
                badge.className = 'chat-persona-badge';
                badge.textContent = '形象';
                badge.title = '这个角色配了形象锚定，出图会按它对齐';
                item.appendChild(badge);
            }
            item.appendChild(chk);
            item.onclick = function () {
                close();
                onSelect(persona ? persona.id : NOBODY);
            };
            return item;
        }

        function paintMenu() {
            menu.replaceChildren(personaItem(null), ...personas.map(personaItem));
            menu.querySelectorAll('.chat-persona-item').forEach(function (item) {
                var active = item.dataset.persona === current;
                item.classList.toggle('active', active);
                item.setAttribute('aria-selected', String(active));
                var chk = item.querySelector('.chk');
                if (chk) chk.style.opacity = active ? '1' : '0';
            });
        }

        function open() {
            if (!loaded) load();
            paintMenu();
            menu.hidden = false;
            button.setAttribute('aria-expanded', 'true');
        }

        function close() {
            menu.hidden = true;
            button.setAttribute('aria-expanded', 'false');
        }

        function load(force) {
            if (loading) return loading;
            if (loaded && !force) return Promise.resolve(personas);
            loading = fetchPersonas().finally(() => { loading = null; });
            return loading;
        }

        async function fetchPersonas() {
            try {
                var res = await fetchImpl('/api/packs/personas', { headers: getHeaders() });
                if (!res.ok) throw new Error('角色列表读取失败');
                var data = await res.json();
                personas = normalize(data.personas || data.items || []);
                loaded = true;
            } catch (error) {
                personas = personas || [];
                caption.textContent = '角色列表不可用';
                button.title = String((error && error.message) || '角色列表读取失败');
                return personas;
            }
            paintButton();
            if (!menu.hidden) paintMenu();
            return personas;
        }

        function setValue(id) {
            current = String(id || '');
            paintButton();
            // 会话带着角色进来时先补一次列表，否则按钮上会先显示「不用角色」
            if (!loaded && !loading && personas.length === 0) load();
            if (!menu.hidden) paintMenu();
        }

        button.onclick = function () {
            if (menu.hidden) open(); else close();
        };
        document.addEventListener('click', function (event) {
            if (!container || menu.hidden) return;
            if (!container.contains(event.target)) close();
        });
        menu.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') { close(); button.focus(); return; }
            if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
            event.preventDefault();
            var items = [].slice.call(menu.querySelectorAll('button'));
            var index = items.indexOf(document.activeElement);
            var step = event.key === 'ArrowDown' ? 1 : -1;
            var next = items[(index + step + items.length) % items.length];
            if (next) next.focus();
        });

        return {
            load: load,
            setValue: setValue,
            getValue: function () { return current; },
            getPersonas: function () { return personas.slice(); },
            open: open,
            close: close,
            button: button,
            menu: menu,
        };
    }

    root.ChatPersonaPicker = {
        normalize: normalize,
        labelOf: labelOf,
        personaForRequest: personaForRequest,
        create: create,
    };
})(window);
