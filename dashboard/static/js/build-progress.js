/* The progress bar in the status bar. Its pace is an estimate from past builds. */
(function () {
    'use strict';

    const buildProgress = (() => {
        const SAMPLE_KEY = '4dpapers_build_samples';
        let _raf = null;
        let _start = null;
        let _estimate = null;

        function readSamples() {
            try {
                const samples = JSON.parse(localStorage.getItem(SAMPLE_KEY) || '[]');
                return Array.isArray(samples) ? samples.filter(Number.isFinite) : [];
            } catch (error) {
                return [];
            }
        }

        function getEstimate() {
            const samples = readSamples();
            if (samples.length === 0) return 20000; // default 20s
            return samples.reduce((a, b) => a + b, 0) / samples.length;
        }

        function recordDuration(ms) {
            const samples = readSamples();
            samples.push(ms);
            if (samples.length > 5) samples.shift(); // keep last 5
            localStorage.setItem(SAMPLE_KEY, JSON.stringify(samples));
        }

        function easeProgress(elapsed, estimate) {
            // Fast start, asymptotically approaches 95%
            const t = Math.min(elapsed / estimate, 1);
            return 95 * (1 - Math.exp(-3 * t));
        }

        function tick() {
            const elapsed = Date.now() - _start;
            const pct = easeProgress(elapsed, _estimate);
            _setPct(pct);
            _raf = requestAnimationFrame(tick);
        }

        function _setPct(pct) {
            const bar = document.getElementById('build-progress-bar');
            const label = document.getElementById('build-progress-pct');
            if (bar) bar.style.width = pct.toFixed(1) + '%';
            if (label) label.textContent = Math.floor(pct) + '%';
        }

        return {
            start() {
                _estimate = getEstimate();
                _start = Date.now();
                document.getElementById('build-progress-area').style.display = 'flex';
                document.getElementById('build-progress-label').textContent = 'Building';
                _setPct(0);
                if (_raf) cancelAnimationFrame(_raf);
                _raf = requestAnimationFrame(tick);
            },
            finish(success) {
                if (_raf) cancelAnimationFrame(_raf);
                recordDuration(Date.now() - _start);
                _setPct(100);
                const label = document.getElementById('build-progress-label');
                if (label) label.textContent = success ? 'Done' : 'Failed';
                const bar = document.getElementById('build-progress-bar');
                if (bar) bar.style.background = success ? '#22c55e' : '#ef4444';
                setTimeout(() => {
                    const area = document.getElementById('build-progress-area');
                    if (area) area.style.display = 'none';
                    if (bar) bar.style.background = '#3B82F6';
                    _setPct(0);
                }, 2000);
            },
            setLabel(text) {
                const label = document.getElementById('build-progress-label');
                if (label && text) label.textContent = text;
            }
        };
    })();

    window.FOURD.buildProgress = buildProgress;
})();
