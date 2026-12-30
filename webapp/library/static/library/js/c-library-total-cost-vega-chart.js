(function () {
    let values = JSON.parse(document.getElementById('c-library-shelf-vega-chart').textContent);
    let spend = JSON.parse(document.getElementById('c-library-monthly-spend-vega-chart').textContent);
    let c = libraryChart.colors;

    let tooltip = [
        { field: 'date', type: 'temporal', title: 'Date', format: '%d %b %Y' },
        { field: 'cost', type: 'quantitative', title: 'Total cost (€)', format: ',.2f' }
    ];
    let costY = { field: 'cost', type: 'quantitative', title: null, axis: { format: ',.0f' } };

    let last = values[values.length - 1];

    libraryChart.embed('#chart-library-total-cost', function (space) { let width = space - libraryChart.END_LABELS; return {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Total library cost over time, monthly spend',
        vconcat: [
            {
                width: width,
                height: 230,
                data: { values: values },
                encoding: {
                    x: { field: 'date', type: 'temporal', title: null, axis: { labels: false, domain: false } }
                },
                layer: [
                    { mark: { type: 'line', color: c.ink, interpolate: 'step-after' }, encoding: { y: costY } },
                    {
                        mark: Object.assign({ type: 'point', color: c.ink }, libraryChart.hoverPoints),
                        encoding: { y: costY, tooltip: tooltip }
                    },
                    ...libraryChart.endLabels(last.date, 230, 1, [
                        { value: last.cost, text: '€' + Math.round(last.cost).toLocaleString('en'), color: c.ink }
                    ])
                ]
            },
            {
                width: width,
                height: 90,
                data: { values: spend },
                encoding: {
                    x: { field: 'month', type: 'temporal', title: null, axis: { format: '%b %Y', tickCount: 6 } },
                    y: { field: 'spend', type: 'quantitative', title: null, axis: { format: ',.0f', tickCount: 3 } }
                },
                layer: [{
                    mark: { type: 'bar', color: c.ink, size: libraryChart.monthBar(width, values[0].date, last.date) },
                    encoding: {
                        tooltip: [
                            { field: 'month', type: 'temporal', title: 'Month', format: '%b %Y' },
                            { field: 'spend', type: 'quantitative', title: 'Spent (€)', format: ',.2f' }
                        ]
                    }
                }]
            }
        ],
        spacing: 12,
        resolve: { scale: { x: 'shared' } } // the dates under the lower chart are the upper one's too
    }; }, values.length === 0);
})();
