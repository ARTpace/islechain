/* Reusable image card. Original URLs and natural dimensions remain authoritative. */
(() => {
    'use strict';
    function createImage({src, ratio, previewSrc = value => value, bindZoom, onView}) {
        const card = document.createElement('div');
        card.className = 'chat-image-card chat-gen-media';
        card.style.aspectRatio = ratio || '1 / 1';
        const img = document.createElement('img');
        img.alt = '生成图';
        img.loading = 'lazy';
        img.decoding = 'async';
        img.className = 'chat-image-content';
        // 请求比例只用于加载前占位，返回图片的实际尺寸才决定边框比例。
        img.addEventListener('load', function () {
            if (img.naturalWidth && img.naturalHeight) card.style.aspectRatio = img.naturalWidth + ' / ' + img.naturalHeight;
        }, { once: true });
        img.setAttribute('data-original-src', src);
        img.src = previewSrc(src);
        if (bindZoom) bindZoom(img);
        else if (onView) {
            img.style.cursor = 'zoom-in';
            img.title = '查看大图';
            img.addEventListener('click', () => onView(img.getAttribute('data-original-src') || img.getAttribute('src') || img.src));
        }
        card.appendChild(img);
        return {card, img};
    }
    function mountImage(parent, options) {
        const {progress, onReady = () => {}} = options;
        const {card, img} = createImage(options);
        const slot = parent.querySelector(':scope > .chat-imgs [data-pending]:not([data-image-loading])');
        let ready;
        if (slot && progress) {
            slot.dataset.imageLoading = '1';
            ready = Promise.resolve().then(() => progress.imageReady(img, slot)).then(() => {
                if (!slot.isConnected) return;
                slot.replaceWith(card);
                onReady(slot);
            }).catch(error => {
                if (!slot.isConnected) return;
                progress.update(slot, {status:'failed'});
                const label = slot.querySelector('.card-progress-label');
                if (label) label.textContent = error.message + '，可从历史记录查看原图';
            });
        } else {
            let row = parent.querySelector(':scope > .chat-imgs');
            if (!row) {
                row = document.createElement('div');
                row.className = 'chat-imgs';
                parent.appendChild(row);
            }
            row.appendChild(card);
            ready = Promise.resolve();
        }
        return {card, img, ready};
    }
    window.ChatMedia = {createImage, mountImage};
})();
