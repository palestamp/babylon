(function () {
    let data = JSON.parse(document.getElementById('c-library-projected-finish-vega-chart').textContent);
    let c = libraryChart.colors;

    let last = data.length ? data[data.length - 1] : null;
    let labels = last ? [
        { date: last.date, value: last.slow, text: 'at 10 books/year' },
        { date: last.date, value: last.fast, text: 'at 50 books/year' }
    ] : [];
    let rateLabels = data
        .filter(function (point, i) { return i % 5 === 4 && point.projected !== null && point.rate !== null; })
        .map(function (point) {
            return { date: point.date, value: point.projected, text: point.rate + '/yr' };
        });
    let lastProjected = data.filter(function (point) { return point.projected !== null; }).slice(-1);

    let edge = function (field) {
        return {
            mark: { type: 'line', strokeWidth: 1, color: c.blue, opacity: 0.55 },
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

    libraryChart.embed('#chart-projected-finish', {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Projected library finish date over time',
        width: 'container',
        height: 380,
        autosize: { type: 'fit', contains: 'padding' },
        data: { values: data },
        encoding: {
            x: { field: 'date', type: 'temporal', title: null, axis: { format: '%b %Y', tickCount: 8 } }
        },
        layer: [
            {
                mark: { type: 'area', color: c.blue, interpolate: 'monotone' },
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
            {
                data: { values: labels },
                mark: { type: 'text', align: 'right', dy: 12, fontSize: 11, color: c.secondary },
                encoding: {
                    y: { field: 'value', type: 'temporal' },
                    text: { field: 'text', type: 'nominal' }
                }
            },
            {
                mark: { type: 'line', color: c.blue },
                encoding: { y: { field: 'projected', type: 'temporal' } }
            },
            {
                mark: Object.assign({ type: 'point', color: c.blue }, libraryChart.hoverPoints),
                encoding: { y: { field: 'projected', type: 'temporal' }, tooltip: tooltip }
            },
            {
                data: { values: lastProjected },
                mark: { type: 'point', color: c.blue },
                encoding: { y: { field: 'projected', type: 'temporal' }, tooltip: tooltip }
            },
            {
                data: { values: rateLabels },
                mark: { type: 'text', align: 'center', dy: -10, fontSize: 10, color: c.muted },
                encoding: {
                    y: { field: 'value', type: 'temporal' },
                    text: { field: 'text', type: 'nominal' }
                }
            }
        ]
    }, data.length === 0);
})();
