/*!
 * AutoScan - 定时扫描 /api/gallery/scan-new 自动导入新图片
 * 依赖: GalleryDisplay.Base
 * 用法: AutoScan.init({ historyType, initialDelay, intervalMs, getToken })
 */
(function (global) {
    'use strict';
    const NS = global.GalleryDisplay = global.GalleryDisplay || {};
    const Base = NS.Base;
    if (!Base) { console.error('[AutoScan] 缺少 GalleryDisplay.Base'); return; }

    const AutoScan = {
        _config: null,
        _initialized: false,
        _initialTimer: null,
        _intervalTimer: null,
        _stopPolling: null,
        _scanning: false,
        _epoch: 0,

        init(config = {}) {
            if (this._initialized) return;
            this._config = Object.assign({
                historyType: '',
                initialDelay: 3000,    // 页面加载后多久首次扫描
                intervalMs: 60000,     // 之后每多少 ms 扫一次
                getToken: () => (Base.storage.get('xy_auth_token') || ''),
            }, config);

            this._scheduleInitial();
            this._scheduleInterval();
            this._initialized = true;

            if (!this._config.skipSelfTest) this._runSelfTests();
        },

        destroy() {
            this._epoch++;
            if (this._initialTimer) { clearTimeout(this._initialTimer); this._initialTimer = null; }
            if (this._intervalTimer) { clearInterval(this._intervalTimer); this._intervalTimer = null; }
            if (this._stopPolling) { this._stopPolling(); this._stopPolling = null; }
            this._initialized = false;
        },

        _scheduleInitial() {
            this._initialTimer = setTimeout(() => {
                this._initialTimer = null;
                return this._scanIfVisible();
            }, this._config.initialDelay);
        },

        _scheduleInterval() {
            if (global.PageLifecycle?.poll) {
                this._stopPolling = global.PageLifecycle.poll(() => this._scanIfVisible(), this._config.intervalMs);
            } else {
                // Compatibility for standalone legacy consumers without PageLifecycle.
                this._intervalTimer = setInterval(() => this._scanIfVisible(), this._config.intervalMs);
            }
        },

        _scanIfVisible() {
            if (document.hidden || global.PageLifecycle?.active === false) return;
            return this.scanNewImages();
        },

        /**
         * 主动触发一次扫描（对外 API；也用于定时回调）
         * 防重入：扫描中再次调用直接忽略
         */
        async scanNewImages() {
            if (this._scanning) return null;
            this._scanning = true;
            const epoch = this._epoch;
            const config = this._config;
            try {
                const token = config.getToken();
                const url = '/api/gallery/scan-new?type=' + encodeURIComponent(config.historyType || '') + '&token=' + encodeURIComponent(token);
                const res = await fetch(url);
                if (!res.ok) return null;
                const data = await res.json();
                if (epoch !== this._epoch) return null;
                if (data.imported > 0) {
                    console.log('[AutoScan] 自动导入 ' + data.imported + ' 张新图片');
                    if (window.GalleryList) GalleryList.load(0);
                    Base.bus.emit('gallery:auto-imported', { count: data.imported });
                }
                return data;
            } catch (_) {
                return null;
            } finally {
                this._scanning = false;
            }
        },

        isScanning() { return this._scanning; },

        _runSelfTests() {
            // Startup diagnostics are read-only; behavioral tests run in isolated tests.
            Base.Test.suite('AutoScan', [
                ['模块已挂载到 GalleryDisplay', () => NS.AutoScan === this],
                ['_initialized=true', () => this._initialized === true],
                ['初始定时器已设置', () => !!this._initialTimer],
                ['周期调度已设置', () => !!this._stopPolling || !!this._intervalTimer],
                ['getToken 为读取回调', () => typeof this._config.getToken === 'function'],
                ['主动扫描 API 存在', () => typeof this.scanNewImages === 'function'],
                ['销毁 API 存在', () => typeof this.destroy === 'function'],
            ]);
        }
    };

    NS.AutoScan = AutoScan;
})(window);
