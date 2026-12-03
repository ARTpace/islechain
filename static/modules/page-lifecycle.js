/* Same-origin cached-frame lifecycle. No messages or authentication data cross origins. */
(function (root) {
    'use strict';
    if (root.PageLifecycle) return;
    const hooks = new Set();
    let active = true, disposed = false;
    function frameIsVisible(frame, owner) {
        return !frame.hidden && (!frame.id?.startsWith('frame-') || frame.classList.contains('active')
            || (frame.classList.contains('settings-embedded') && owner._settingsUI?.panelVisible === true));
    }
    try {
        const frame = root.frameElement;
        if (frame) active = frameIsVisible(frame, root.parent) && (root.parent.PageLifecycle?.active ?? true);
    } catch (_) {}
    function setFrameActive(frame, value) {
        try { frame.contentWindow?.PageLifecycle?.setActive(value); } catch (_) {}
    }
    function setActive(value) {
        if (disposed) return;
        value = !!value;
        if (active === value) return;
        active = value;
        for (const hook of hooks) hook[active ? 'activate' : 'deactivate']?.();
        root.document.querySelectorAll('iframe').forEach(frame => {
            setFrameActive(frame, active && frameIsVisible(frame, root));
        });
    }
    function register(hook) {
        if (disposed) return () => {};
        hooks.add(hook);
        hook[active ? 'activate' : 'deactivate']?.();
        return () => hooks.delete(hook);
    }
    // Presentation polling only: running generation, recording and saves stay page-owned.
    function poll(callback, delay, {onError = error => root.console?.error(error)} = {}) {
        let timer = null, running = false, stopped = false;
        function pause() {
            if (timer !== null) root.clearTimeout(timer);
            timer = null;
        }
        function schedule() {
            if (stopped || !active || root.document.hidden || running || timer !== null) return;
            timer = root.setTimeout(tick, delay);
        }
        async function tick() {
            timer = null;
            if (stopped || !active) return;
            if (root.document.hidden) return;
            running = true;
            try { await callback(); }
            catch (error) { onError(error); }
            finally { running = false; schedule(); }
        }
        const unregister = register({activate: schedule, deactivate: pause, dispose: stop,
            visibilityChange: () => root.document.hidden ? pause() : schedule()});
        function stop() {
            if (stopped) return;
            stopped = true;
            pause();
            unregister();
        }
        return stop;
    }
    // Uninstrumented pages cannot prove they have no pending saves or tasks.
    function canDispose() {
        return hooks.size > 0 && [...hooks].every(hook => typeof hook.canDispose === 'function' && hook.canDispose());
    }
    function canReleaseFrame(frame) {
        try { return frame.contentWindow?.PageLifecycle?.canDispose() === true; }
        catch (_) { return false; }
    }
    function onLoad(event) {
        const frame = event.target;
        if (frame.tagName !== 'IFRAME') return;
        setFrameActive(frame, active && frameIsVisible(frame, root));
    }
    function onPageHide(event) {
        if (event.persisted || disposed) return;
        disposed = true;
        for (const hook of hooks) hook.dispose?.();
        hooks.clear();
        root.document.removeEventListener('load', onLoad, true);
        root.document.removeEventListener('visibilitychange', onVisibilityChange);
        root.removeEventListener('pagehide', onPageHide);
    }
    function onVisibilityChange() {
        for (const hook of hooks) hook.visibilityChange?.();
    }
    root.document.addEventListener('load', onLoad, true);
    root.document.addEventListener('visibilitychange', onVisibilityChange);
    root.addEventListener('pagehide', onPageHide);
    root.PageLifecycle = {register, poll, setActive, setFrameActive, canDispose, canReleaseFrame, get active() {return active;}};
})(window);
