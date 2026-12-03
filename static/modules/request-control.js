/* Share in-flight reads/actions by semantic key. No caching, retries or credential storage. */
(function () {
    'use strict';
    function gate() {
        const pending=new Map();
        return function run(key, work) {
            if(pending.has(key))return pending.get(key);
            const task=Promise.resolve().then(work).finally(()=>pending.delete(key));
            pending.set(key,task);
            return task;
        };
    }
    window.RequestControl={gate};
})();
