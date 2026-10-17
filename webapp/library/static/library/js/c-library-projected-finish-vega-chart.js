(function () {
    let data = JSON.parse(document.getElementById('c-library-projected-finish-vega-chart').textContent);
    let el = document.getElementById('chart-projected-finish');

    if (data.length === 0) {
        el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
        return;
    }

    let last = data[data.length - 1];
    let labels = [
        { date: last.date, value: last.slow, text: 'at 10 books/year' },
        { date: last.date, value: last.fast, text: 'at 50 books/year' }
    ];
    let rateLabels = data
        .filter(function (point, i) { return i % 5 === 4 && point.projected !== null && point.rate !== null; })
        .map(function (point) {
            return { date: point.date, value: point.projected, text: point.rate + '/yr' };
        });
    let edgeLayer = function (field) {
        return {
            mark: { type: 'line', interpolate: 'monotone', strokeDash: [4, 4], strokeWidth: 1, color: '#2ca02c', tooltip: true },
            encoding: { y: { field: field, type: 'temporal' } }
        };
    };

    var yourVlSpec = {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Projected library finish date over time',
        width: 'container',
        height: 400,
        autosize: {
            type: 'fit',
            contains: 'padding'
        },
        data: { values: data },
        encoding: {
            x: { field: 'date', type: 'temporal', title: 'As of' }
        },
        layer: [
            {
                mark: { type: 'area', opacity: 0.2, color: '#2ca02c', interpolate: 'monotone' },
                encoding: {
                    y: { field: 'fast', type: 'temporal', title: 'Projected finish date', scale: { padding: 16 } },
                    y2: { field: 'slow' }
                }
            },
            edgeLayer('slow'),
            edgeLayer('fast'),
            {
                data: { values: labels },
                mark: { type: 'text', align: 'right', dy: 12, fontSize: 11, color: '#2ca02c' },
                encoding: {
                    y: { field: 'value', type: 'temporal' },
                    text: { field: 'text', type: 'nominal' }
                }
            },
            {
                data: { values: rateLabels },
                mark: { type: 'text', align: 'center', dy: -9, fontSize: 10, color: '#555' },
                encoding: {
                    y: { field: 'value', type: 'temporal' },
                    text: { field: 'text', type: 'nominal' }
                }
            },
            {
                mark: {
                    type: 'line',
                    point: true,
                    interpolate: 'monotone',
                    tooltip: true,
                    color: '#2ca02c'
                },
                encoding: {
                    y: { field: 'projected', type: 'temporal', title: 'Projected finish date' }
                }
            }
        ]
    };

    vegaEmbed('#chart-projected-finish', yourVlSpec, {
        renderer: 'svg',
        actions: false,
        responsive: true
    }).then(result => {
        window.addEventListener('resize', () => {
            result.view.resize();
        });
    });
})();
