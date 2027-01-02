// Shared look for every chart on the graphs page. Loaded after vega-embed and
// before the individual chart scripts, which call libraryChart.embed().
(function () {
    // The graphic code every app's graphs share ("Graphs" in the root CLAUDE.md): ink for the thing counted, the accent
    // for the part that asks for attention, grey for what they are compared with. The key is in the note under a chart.
    const INK = '#1a1a18';
    const ACCENT = '#a6381f';
    const FAINT = '#8a8a82';
    const MUTED = '#565650';
    const RULE = '#6f6f68';
    const HAIR = '#dedcd2';
    const PAPER = '#fdfdfb';

    const config = {
        background: null,
        font: '"Babylon UI", Inter, system-ui, sans-serif',
        view: { stroke: null },
        axis: {
            domain: false,
            ticks: false,
            grid: true,
            gridColor: HAIR,
            gridWidth: 1,
            tickCount: 3,
            labelColor: MUTED,
            labelFontSize: 11,
            labelPadding: 6,
            titleColor: MUTED,
            titleFontSize: 11,
            titleFontWeight: 'normal'
        },
        axisX: {
            grid: false,
            domain: true,
            domainColor: RULE
        },
        // a month at the very end of the axis would stick out by half its name: what is this close to the end ends there
        axisXTemporal: { labelFlush: 30 },
        title: { anchor: 'start', color: MUTED, fontSize: 11, fontWeight: 'normal', offset: 14 },
        line: { strokeWidth: 1.5, color: INK },
        point: { filled: true, size: 40, color: INK },
        bar: { color: INK },
        text: { color: INK, fontSize: 11 }
    };

    window.libraryChart = {
        colors: { ink: INK, accent: ACCENT, faint: FAINT, muted: MUTED, rule: RULE, hair: HAIR, paper: PAPER },

        // Renders `spec` into `selector`; shows a message when `empty` is true.
        // `spec` may be a function of the plot width in px, for concatenated
        // charts (which can't use width: 'container'); it is re-rendered on resize.
        embed: function (selector, spec, empty) {
            let el = document.querySelector(selector);
            if (empty) {
                el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
                return;
            }
            let render = function () {
                let resolved = typeof spec === 'function'
                    ? spec(Math.max(220, el.clientWidth - 50))
                    : spec;
                return vegaEmbed(selector, resolved, {
                    renderer: 'svg',
                    actions: false,
                    responsive: true,
                    config: config
                }).then(result => {
                    // a layer with nothing to draw is still announced as an image, one without a name
                    el.querySelectorAll('g.role-mark:empty').forEach(layer => {
                        layer.removeAttribute('role');
                        layer.removeAttribute('aria-roledescription');
                    });
                    return result;
                });
            };
            // the labels are measured as they are drawn, so in the page's font
            document.fonts.load('11px "Babylon UI"').catch(() => {}).then(render).then(result => {
                if (typeof spec === 'function') {
                    let timer = null;
                    window.addEventListener('resize', () => {
                        clearTimeout(timer);
                        timer = setTimeout(render, 150);
                    });
                } else {
                    window.addEventListener('resize', () => {
                        result.view.resize();
                    });
                }
            });
        },

        // Library page listing these books; charts link their marks there (href encoding).
        booksUrl: function (ids) {
            let base = JSON.parse(document.getElementById('c-library-books-url').textContent);
            return base + '?search=' + encodeURIComponent('#id:' + ids.join(',') + ' #by:title');
        },

        // The width of one month's bar on a time axis from `first` to `last` (dates), so that bars never touch.
        monthBar: function (width, first, last) {
            let months = Math.max(1, (new Date(last) - new Date(first)) / (30.44 * 24 * 3600 * 1000));
            return Math.max(1.5, Math.min(24, 0.7 * width / months));
        },

        // The names of the lines, instead of a legend: text right of where each one ends, kept apart where they end
        // close together. `lines`: { value, text, color }; `height` of the plot and the `top` value of its scale.
        END_LABELS: 66, // the room they need, to take off the plot's width
        endLabels: function (date, height, top, lines) {
            let floor = -Infinity;
            return lines.slice().sort(function (a, b) { return b.value - a.value; }).map(function (line) {
                let at = height * (1 - line.value / (top || 1));
                let shown = Math.max(at, floor + 13);
                floor = shown;
                return {
                    data: { values: [{ date: date, value: line.value, text: line.text }] },
                    mark: { type: 'text', align: 'left', baseline: 'middle', dx: 6, dy: shown - at },
                    encoding: {
                        x: { field: 'date', type: 'temporal' },
                        y: { field: 'value', type: 'quantitative' },
                        text: { field: 'text', type: 'nominal' },
                        color: { value: line.color }
                    }
                };
            });
        },

        // Axis label expressions.
        signedLabel: "datum.value > 0 ? '+' + datum.value : datum.value",

        // Invisible points keep tooltips easy to hit on a dense line.
        hoverPoints: { filled: true, size: 120, opacity: 0, stroke: null }
    };
})();
