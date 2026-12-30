(function () {
    let data = JSON.parse(document.getElementById('c-library-projected-finish-vega-chart').textContent);
    let c = libraryChart.colors;

    let last = data.length ? data[data.length - 1] : null;
    // the band's edges say their pace, outside it
    let edgeLabel = function (value, text, dy) {
        return {
            data: { values: [{ date: last && last.date, value: value, text: text }] },
            mark: { type: 'text', align: 'right', dy: dy, color: c.muted },
            encoding: { y: { field: 'value', type: 'temporal' }, text: { field: 'text', type: 'nominal' } }
        };
    };
    // the pace, at as many points as there is room to write it
    let rateLabels = function (width) {
        let every = Math.max(5, Math.ceil(data.length * 55 / width));
        return data
            .filter(function (point, i) { return i % every === every - 1 && point.projected !== null && point.rate !== null; })
            .map(function (point) {
                return { date: point.date, value: point.projected, text: point.rate + '/yr' };
            });
    };
    let lastProjected = data.filter(function (point) { return point.projected !== null; }).slice(-1);

    let edge = function (field) {
        return {
            mark: { type: 'line', strokeWidth: 1, color: c.faint },
            encoding: { y: { field: field, type: 'temporal' } }
        };
    };
    let tooltip = [
        { field: 'date', type: 'temporal', title: 'As of', format: '%b %Y' },
        { field: 'projected', type: 'temporal', title: 'Projected finish', format: '%b %Y' },
        { field: 'rate', type: 'quantitative', title: 'Books/year (last 12 months)' },
        { field: 'slow', type: 'temporal', title: 'Finish at 10 books/year', format: '%b %Y' },
        { field: 'fast', type: 'temporal', title: 'Finish at 50 books/year', format: '%b %Y' }
    ];

    libraryChart.embed('#chart-projected-finish', function (width) { return {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Projected library finish date over time',
        width: width,
        height: 340,
        data: { values: data },
        encoding: {
            x: { field: 'date', type: 'temporal', title: null, axis: { format: '%b %Y', tickCount: 8 } }
        },
        layer: [
            {
                mark: { type: 'area', color: c.hair, opacity: 0.5 },
                encoding: {
                    y: {
                        field: 'fast',
                        type: 'temporal',
                        title: null,
                        axis: { format: '%Y' },
                        scale: { padding: 16 }
                    },
                    y2: { field: 'slow' }
                }
            },
            edge('slow'),
            edge('fast'),
            edgeLabel(last && last.slow, 'at 10 books/year', -8),
            edgeLabel(last && last.fast, 'at 50 books/year', 12),
            {
                mark: { type: 'line', color: c.ink },
                encoding: { y: { field: 'projected', type: 'temporal' } }
            },
            {
                mark: Object.assign({ type: 'point', color: c.ink }, libraryChart.hoverPoints),
                encoding: { y: { field: 'projected', type: 'temporal' }, tooltip: tooltip }
            },
            {
                data: { values: lastProjected },
                mark: { type: 'point', color: c.ink },
                encoding: { y: { field: 'projected', type: 'temporal' }, tooltip: tooltip }
            },
            {
                data: { values: rateLabels(width) },
                mark: { type: 'text', align: 'center', dy: -10, fontSize: 10, color: c.muted },
                encoding: {
                    y: { field: 'value', type: 'temporal' },
                    text: { field: 'text', type: 'nominal' }
                }
            }
        ]
    }; }, data.length === 0);
})();
