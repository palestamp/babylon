// Shared look for every chart on the graphs page. Loaded after vega-embed and
// before the individual chart scripts, which call libraryChart.embed().
(function () {
    const INK = '#0b0b0b';
    const SECONDARY = '#52514e';
    const MUTED = '#898781';
    const GRID = '#e1e0d9';
    const AXIS = '#c3c2b7';
    const SURFACE = '#ffffff';

    // Categorical slots in fixed order (validated for adjacent-pair CVD safety).
    const BLUE = '#1c5cab';
    const ORANGE = '#eb6834';
    const AQUA = '#1baf7a';

    const config = {
        background: null,
        font: 'system-ui, -apple-system, "Segoe UI", sans-serif',
        view: { stroke: null },
        axis: {
            domain: false,
            ticks: false,
            grid: true,
            gridColor: GRID,
            gridWidth: 1,
            labelColor: MUTED,
            labelFontSize: 11,
            labelPadding: 6,
            titleColor: SECONDARY,
            titleFontSize: 11,
            titleFontWeight: 'normal'
        },
        axisX: {
            grid: false,
            domain: true,
            domainColor: AXIS,
            labelFlush: true
        },
        legend: {
            orient: 'top',
            direction: 'horizontal',
            title: null,
            labelColor: SECONDARY,
            labelFontSize: 12,
            symbolType: 'circle',
            symbolSize: 90,
            padding: 4
        },
        line: { strokeWidth: 2, strokeJoin: 'round', strokeCap: 'round' },
        point: { filled: true, size: 64, stroke: SURFACE, strokeWidth: 2 },
        area: { opacity: 0.1 },
        bar: { cornerRadiusTopLeft: 4, cornerRadiusTopRight: 4 },
        text: { color: SECONDARY, fontSize: 11 },
        range: { category: [BLUE, ORANGE, AQUA] }
    };

    window.libraryChart = {
        colors: { blue: BLUE, orange: ORANGE, aqua: AQUA, ink: INK, secondary: SECONDARY, muted: MUTED, surface: SURFACE },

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
                    ? spec(Math.max(240, el.clientWidth - 64))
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
            render().then(result => {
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

        // Axis label expressions.
        signedLabel: "datum.value > 0 ? '+' + datum.value : datum.value",
        compactLabel: "datum.value >= 1000 ? (datum.value / 1000) + 'k' : datum.value",

        // Invisible points keep tooltips easy to hit on a dense line.
        hoverPoints: { filled: true, size: 120, opacity: 0, stroke: null }
    };
})();
