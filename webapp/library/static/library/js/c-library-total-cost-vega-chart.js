(function () {
    let values = JSON.parse(document.getElementById('c-library-total-books-vega-chart').textContent);
    let spend = JSON.parse(document.getElementById('c-library-monthly-spend-vega-chart').textContent);
    let c = libraryChart.colors;

    // A single purchase gives no line to draw; anchor it at zero.
    if (values.length === 1) {
        const previous = new Date(values[0].date);
        previous.setDate(previous.getDate() - 1);
        values.unshift({ date: previous.toISOString().split('T')[0], total_cost: 0 });
    }

    let tooltip = [
        { field: 'date', type: 'temporal', title: 'Date', format: '%d %b %Y' },
        { field: 'total_cost', type: 'quantitative', title: 'Total cost (€)', format: ',.2f' }
    ];
    let costY = { field: 'total_cost', type: 'quantitative', title: null, axis: { format: ',.0f' } };

    libraryChart.embed('#chart-library-total-cost', function (width) { return {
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
                    {
                        mark: { type: 'area', color: c.blue },
                        // Several purchases can share a date; don't stack them.
                        encoding: { y: Object.assign({ stack: null }, costY) }
                    },
                    { mark: { type: 'line', color: c.blue }, encoding: { y: costY } },
                    {
                        mark: Object.assign({ type: 'point', color: c.blue }, libraryChart.hoverPoints),
                        encoding: { y: costY, tooltip: tooltip }
                    },
                    {
                        data: { values: values.slice(-1) },
                        mark: { type: 'point', color: c.blue },
                        encoding: { y: costY, tooltip: tooltip }
                    }
                ]
            },
            {
                width: width,
                height: 90,
                data: { values: spend },
                encoding: {
                    x: { field: 'month', type: 'temporal', title: null, axis: { format: '%b %Y', tickCount: 6 } },
                    y: { field: 'spend', type: 'quantitative', title: '€ / month', axis: { format: ',.0f', tickCount: 3 } }
                },
                layer: [{
                    mark: { type: 'bar', color: c.orange, size: 10 },
                    encoding: {
                        tooltip: [
                            { field: 'month', type: 'temporal', title: 'Month', format: '%b %Y' },
                            { field: 'spend', type: 'quantitative', title: 'Spent (€)', format: ',.2f' }
                        ]
                    }
                }]
            }
        ],
        spacing: 12
    }; }, values.length === 0);
})();
