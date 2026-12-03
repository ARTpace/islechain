(() => {
    const key = 'islechain-portrait-style';
    const precisionKey = 'islechain-portrait-precision';
    const cacheKey = 'islechain-portrait-cache-v4';
    const paletteKey = 'islechain-portrait-palette';
    const cache = new Map();
    const originals = new Map();
    const sizes = [32, 48, 64, 96, 128, 160];
    const defaultSize = 96;
    const palettes = [0, 16, 32, 64];
    const defaultPalette = 0;
    // 预设：一个下拉替掉「精度 + 调色板」的手动组合
    const presets = {
        crisp: {precision: 96, palette: 0},
        retro: {precision: 64, palette: 32},
        fine: {precision: 128, palette: 64},
    };
    const mounted = new WeakSet();

    function get() {
        try { return localStorage.getItem(key) === 'pixel' ? 'pixel' : 'normal'; }
        catch { return 'normal'; }
    }

    function palette() {
        try {
            const value = Number(localStorage.getItem(paletteKey));
            return palettes.includes(value) ? value : defaultPalette;
        } catch { return defaultPalette; }
    }

    function preset() {
        const current = [precision(), palette()];
        for (const [name, values] of Object.entries(presets)) {
            if (values.precision === current[0] && values.palette === current[1]) return name;
        }
        return 'custom';
    }

    // 缓存键：所有影响像素结果的参数都要进来，否则改一项会读到旧图
    function pixelId() {
        return precision() + 'x' + palette();
    }

    function precision() {
        try {
            const size = Number(localStorage.getItem(precisionKey));
            return sizes.includes(size) ? size : defaultSize;
        } catch { return defaultSize; }
    }

    // Generated portraits have immutable UUID filenames. Other URLs stay page-local.
    function persistent(source) {
        return /\/persona-thumbnails\/[0-9a-f]{32}\.png$/.test(source);
    }

    try {
        const entries = JSON.parse(localStorage.getItem(cacheKey) || '[]');
        if (Array.isArray(entries)) {
            for (const entry of entries.slice(-32)) {
                if (Array.isArray(entry) && typeof entry[0] === 'string'
                    && typeof entry[1] === 'string' && entry[1].startsWith('data:image/png;base64,')) {
                    cache.set(entry[0], entry[1]);
                }
            }
        }
    } catch {}

    function remember(id, data, source) {
        if (cache.size >= 128) cache.delete(cache.keys().next().value);
        cache.set(id, data);
        if (!persistent(source)) return;
        try {
            const entries = [...cache].filter(([name]) => persistent(name.split('|')[0])).slice(-32);
            while (JSON.stringify(entries).length > 1500000) entries.shift();
            localStorage.setItem(cacheKey, JSON.stringify(entries));
        } catch {}
    }

    function show(image) {
        const source = image.dataset.portraitSource;
        const pixel = get() === 'pixel';
        const id = source + '|' + (pixel ? pixelId() : 'normal');
        const result = cache.get(id);
        image.toggleAttribute('data-portrait-pixel', pixel && Boolean(result));
        const next = result || source;
        if (image.getAttribute('src') !== next) image.src = next;
        if (!result && image.complete && image.naturalWidth) prepare(image);
    }

    // 颜色量化用 Oklab（人眼等距），比直接砍 RGB 色阶自然得多。
    function srgbToLinear(v) {
        const n = v / 255;
        return n <= 0.04045 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4);
    }

    function linearToSrgb(v) {
        const s = v <= 0.0031308 ? 12.92 * v : 1.055 * Math.pow(v, 1 / 2.4) - 0.055;
        return Math.max(0, Math.min(255, Math.round(s * 255)));
    }

    function toOklab(r, g, b) {
        const R = srgbToLinear(r), G = srgbToLinear(g), B = srgbToLinear(b);
        const l = Math.cbrt(0.4122214708 * R + 0.5363325363 * G + 0.0514459929 * B);
        const m = Math.cbrt(0.2119034982 * R + 0.6806995451 * G + 0.1073969566 * B);
        const s = Math.cbrt(0.0883024619 * R + 0.2817188376 * G + 0.6299787005 * B);
        return [
            0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s,
        ];
    }

    function fromOklab(L, a, b) {
        const l = Math.pow(L + 0.3963377774 * a + 0.2158037573 * b, 3);
        const m = Math.pow(L - 0.1055613458 * a - 0.0638541728 * b, 3);
        const s = Math.pow(L - 0.0894841775 * a - 1.2914855480 * b, 3);
        return [
            linearToSrgb(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
            linearToSrgb(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
            linearToSrgb(-0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s),
        ];
    }

    // k-means（k-means++ 初始化，固定随机种子保证同一张图每次结果一致）
    function quantize(colors, count) {
        const indexes = [];
        for (let i = 0; i < colors.length; i += 4) if (colors[i + 3]) indexes.push(i);
        if (indexes.length < count) return;
        const points = indexes.map(i => toOklab(colors[i], colors[i + 1], colors[i + 2]));
        let train = points;
        if (points.length > 4096) {
            train = [];
            const step = points.length / 4096;
            for (let i = 0; i < 4096; i++) train.push(points[Math.floor(i * step)]);
        }
        let seed = 20261201;
        const random = () => {
            seed = (seed * 1103515245 + 12345) & 0x7fffffff;
            return seed / 0x7fffffff;
        };
        const centers = [train[0].slice()];
        while (centers.length < count) {
            const distances = train.map(point => {
                let best = Infinity;
                for (const center of centers) {
                    const dl = point[0] - center[0], da = point[1] - center[1], db = point[2] - center[2];
                    const dist = dl * dl + da * da + db * db;
                    if (dist < best) best = dist;
                }
                return best;
            });
            const total = distances.reduce((sum, value) => sum + value, 0);
            if (!total) break;
            let target = random() * total;
            let pick = distances.length - 1;
            for (let i = 0; i < distances.length; i++) {
                target -= distances[i];
                if (target <= 0) { pick = i; break; }
            }
            centers.push(train[pick].slice());
        }
        for (let iteration = 0; iteration < 10; iteration++) {
            const sums = centers.map(() => [0, 0, 0, 0]);
            for (const point of train) {
                let best = 0, bestDist = Infinity;
                for (let c = 0; c < centers.length; c++) {
                    const dl = point[0] - centers[c][0], da = point[1] - centers[c][1], db = point[2] - centers[c][2];
                    const dist = dl * dl + da * da + db * db;
                    if (dist < bestDist) { bestDist = dist; best = c; }
                }
                const sum = sums[best];
                sum[0] += point[0]; sum[1] += point[1]; sum[2] += point[2]; sum[3]++;
            }
            sums.forEach((sum, index) => {
                if (!sum[3]) return;
                centers[index] = [sum[0] / sum[3], sum[1] / sum[3], sum[2] / sum[3]];
            });
        }
        indexes.forEach((index, position) => {
            const point = points[position];
            let best = 0, bestDist = Infinity;
            for (let c = 0; c < centers.length; c++) {
                const dl = point[0] - centers[c][0], da = point[1] - centers[c][1], db = point[2] - centers[c][2];
                const dist = dl * dl + da * da + db * db;
                if (dist < bestDist) { bestDist = dist; best = c; }
            }
            const rgb = fromOklab(centers[best][0], centers[best][1], centers[best][2]);
            colors[index] = rgb[0];
            colors[index + 1] = rgb[1];
            colors[index + 2] = rgb[2];
        });
    }

    // 源图本身是「像素画」时（AI 生成的像素立绘、按格放大过的图），量一下它的格子有多大，
    // 让采样边界踩在整数格上，不要半格跨过去把两种颜色糊在一起。
    function detectGrid(data, width, height) {
        const columns = new Float64Array(width);
        const rows = new Float64Array(height);
        for (let y = 1; y < height; y++) {
            for (let x = 1; x < width; x++) {
                const index = (y * width + x) * 4;
                if (data[index + 3] < 200) continue;
                const left = index - 4;
                const up = index - width * 4;
                const horizontal = Math.abs(data[index] - data[left])
                    + Math.abs(data[index + 1] - data[left + 1])
                    + Math.abs(data[index + 2] - data[left + 2]);
                const vertical = Math.abs(data[index] - data[up])
                    + Math.abs(data[index + 1] - data[up + 1])
                    + Math.abs(data[index + 2] - data[up + 2]);
                columns[x] += horizontal;
                rows[y] += vertical;
            }
        }
        const score = profile => {
            const peaks = [];
            for (let lag = 2; lag <= 16; lag++) {
                let product = 0, base = 0;
                for (let i = 0; i + lag < profile.length; i++) {
                    product += profile[i] * profile[i + lag];
                    base += profile[i] * profile[i];
                }
                peaks.push({lag, value: base ? product / base : 0});
            }
            peaks.sort((a, b) => b.value - a.value);
            const median = peaks[Math.floor(peaks.length / 2)].value;
            const top = peaks[0];
            return top && top.value > 0.35 && top.value > median * 1.4 ? top.lag : 0;
        };
        const horizontal = score(columns);
        const vertical = score(rows);
        if (!horizontal || !vertical) return 0;
        return Math.abs(horizontal - vertical) <= 1 ? Math.max(horizontal, vertical) : 0;
    }

    // 像素化：按块统计再重画，而不是直接 nearest 缩图。
    // 参考 PixelRefiner 的做法：
    //   1) 颜色只用块内「实心像素」的平均值，边缘被底色稀释的过渡像素不参与 → 去 AA、不发白
    //   2) 透明度按块覆盖率取阈值，覆盖率偏低但被实心邻格围住的补回来（保住发丝和描边）
    //   3) 清掉缩放后孤立的单点，避免像素噪点
    function pixelize(sourceCanvas, crop, maxSize) {
        const {left, top, width, height} = crop;
        const context = sourceCanvas.getContext('2d', {willReadFrequently: true});
        const data = context.getImageData(left, top, width, height).data;
        const block = detectGrid(data, width, height);
        const scale = Math.min(1, maxSize / Math.max(width, height));
        let outW = Math.max(1, Math.round(width * scale));
        let outH = Math.max(1, Math.round(height * scale));
        if (block >= 2) {
            // 踩在源图格子上：每格尽量取整数个源像素块
            const cell = Math.max(block, Math.round(width / outW / block) * block);
            outW = Math.max(1, Math.round(width / cell));
            outH = Math.max(1, Math.round(height / cell));
        }
        const cellW = width / outW;
        const cellH = height / outH;
        const colors = new Uint8ClampedArray(outW * outH * 4);
        const coverage = new Float32Array(outW * outH);
        for (let oy = 0; oy < outH; oy++) {
            const y0 = Math.floor(oy * cellH);
            const y1 = Math.min(height, Math.max(y0 + 1, Math.ceil((oy + 1) * cellH)));
            for (let ox = 0; ox < outW; ox++) {
                const x0 = Math.floor(ox * cellW);
                const x1 = Math.min(width, Math.max(x0 + 1, Math.ceil((ox + 1) * cellW)));
                let sum = 0, count = 0, ar = 0, ag = 0, ab = 0;
                let solid = 0, sr = 0, sg = 0, sb = 0;
                for (let y = y0; y < y1; y++) {
                    for (let x = x0; x < x1; x++) {
                        const i = (y * width + x) * 4;
                        const a = data[i + 3];
                        if (!a) continue;
                        const weight = a / 255;
                        sum += weight;
                        count++;
                        ar += data[i] * weight;
                        ag += data[i + 1] * weight;
                        ab += data[i + 2] * weight;
                        if (a >= 208) {
                            solid++;
                            sr += data[i];
                            sg += data[i + 1];
                            sb += data[i + 2];
                        }
                    }
                }
                const index = oy * outW + ox;
                coverage[index] = sum / ((x1 - x0) * (y1 - y0));
                const o = index * 4;
                if (solid) {
                    colors[o] = sr / solid;
                    colors[o + 1] = sg / solid;
                    colors[o + 2] = sb / solid;
                } else if (count) {
                    colors[o] = ar / sum;
                    colors[o + 1] = ag / sum;
                    colors[o + 2] = ab / sum;
                }
            }
        }
        const solidAt = (x, y) => x >= 0 && y >= 0 && x < outW && y < outH && colors[(y * outW + x) * 4 + 3] > 0;
        const neighbours = (x, y) => {
            let n = 0;
            for (let dy = -1; dy <= 1; dy++) {
                for (let dx = -1; dx <= 1; dx++) {
                    if ((dx || dy) && solidAt(x + dx, y + dy)) n++;
                }
            }
            return n;
        };
        for (let y = 0; y < outH; y++) {
            for (let x = 0; x < outW; x++) {
                const index = y * outW + x;
                if (coverage[index] >= 0.5) colors[index * 4 + 3] = 255;
            }
        }
        for (let y = 0; y < outH; y++) {
            for (let x = 0; x < outW; x++) {
                const index = y * outW + x;
                if (colors[index * 4 + 3]) continue;
                if (coverage[index] < 0.3) continue;
                if (neighbours(x, y) >= 4) colors[index * 4 + 3] = 255;
            }
        }
        for (let y = 0; y < outH; y++) {
            for (let x = 0; x < outW; x++) {
                const index = y * outW + x;
                if (colors[index * 4 + 3] && !neighbours(x, y) && coverage[index] < 0.75) {
                    colors[index * 4 + 3] = 0;
                }
            }
        }
        const count = palette();
        if (count) quantize(colors, count);
        const canvas = document.createElement('canvas');
        canvas.width = outW;
        canvas.height = outH;
        canvas.getContext('2d').putImageData(new ImageData(colors, outW, outH), 0, 0);
        return canvas;
    }

    function prepare(image, pixelOverride) {
        const source = image.dataset.portraitSource;
        if (image.currentSrc !== new URL(source, document.baseURI).href) return;
        const pixel = pixelOverride ?? (get() === 'pixel');
        const id = source + '|' + (pixel ? pixelId() : 'normal');
        if (cache.has(id)) { show(image); return; }
        try {
            let original = originals.get(source);
            if (!original) {
                const canvas = document.createElement('canvas');
                const scale = Math.min(1, 512 / Math.max(image.naturalWidth, image.naturalHeight));
                canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
                canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
                const context = canvas.getContext('2d', {willReadFrequently: true});
                context.drawImage(image, 0, 0, canvas.width, canvas.height);
                const pixels = context.getImageData(0, 0, canvas.width, canvas.height);
                let left = canvas.width, top = canvas.height, right = -1, bottom = -1;
                for (let y = 0; y < canvas.height; y++) {
                    for (let x = 0; x < canvas.width; x++) {
                        if (pixels.data[(y * canvas.width + x) * 4 + 3] < 96) continue;
                        left = Math.min(left, x);
                        top = Math.min(top, y);
                        right = Math.max(right, x);
                        bottom = Math.max(bottom, y);
                    }
                }
                if (right < left) return;
                original = {canvas, left, top, width: right - left + 1, height: bottom - top + 1};
                if (originals.size >= 32) originals.delete(originals.keys().next().value);
                originals.set(source, original);
            }
            const {canvas: originalCanvas, left, top, width, height} = original;
            let output;
            if (pixel) {
                output = pixelize(originalCanvas, original, precision());
            } else {
                output = document.createElement('canvas');
                output.width = width;
                output.height = height;
                const context = output.getContext('2d');
                context.drawImage(originalCanvas, left, top, width, height, 0, 0, width, height);
            }
            remember(id, output.toDataURL('image/png'), source);
            show(image);
        } catch {
            // Cross-origin or unreadable images continue displaying the original.
        }
    }

    function refresh() {
        document.querySelectorAll('img[data-portrait-source]').forEach(show);
    }

    window.addEventListener('storage', event => {
        if (event.key === key || event.key === precisionKey || event.key === paletteKey
            || event.key === null) refresh();
    });
    window.PortraitAppearance = {
        get,
        precision,
        palette,
        preset,
        async data(source, style = get()) {
            const image = new Image();
            image.dataset.portraitSource = source;
            image.src = source;
            await image.decode();
            prepare(image, style === 'pixel');
            const id = pixelId();
            return cache.get(source + '|' + (style === 'pixel' ? id : 'normal')) || source;
        },
        set(value) {
            localStorage.setItem(key, value === 'pixel' ? 'pixel' : 'normal');
            refresh();
        },
        setPrecision(value) {
            const size = Number(value);
            localStorage.setItem(precisionKey, String(sizes.includes(size) ? size : defaultSize));
            refresh();
        },
        setPalette(value) {
            const count = Number(value);
            localStorage.setItem(paletteKey, String(palettes.includes(count) ? count : defaultPalette));
            refresh();
        },
        applyPreset(name) {
            const values = presets[name];
            if (!values) return false;
            localStorage.setItem(precisionKey, String(values.precision));
            localStorage.setItem(paletteKey, String(values.palette));
            refresh();
            return true;
        },
        mount(image, source) {
            image.dataset.portraitSource = source;
            if (!mounted.has(image)) {
                mounted.add(image);
                image.addEventListener('load', () => prepare(image));
            }
            show(image);
        },
    };
})();
