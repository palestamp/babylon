(function () {
    let values = JSON.parse(document.getElementById('c-library-total-books-vega-chart').textContent);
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

    libraryChart.embed('#chart-library-total-cost', {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Total library cost over time',
        width: 'container',
        height: 340,
        autosize: { type: 'fit', contains: 'padding' },
        data: { values: values },
        encoding: {
            x: { field: 'date', type: 'temporal', title: null, axis: { format: '%b %Y', tickCount: 6 } },
            y: { field: 'total_cost', type: 'quantitative', title: null, axis: { format: ',.0f' } }
        },
        layer: [
            {
                mark: { type: 'area', color: c.blue },
                // Several purchases can share a date; don't stack them.
                encoding: { y: { field: 'total_cost', type: 'quantitative', stack: null } }
            },
            { mark: { type: 'line', color: c.blue } },
            {
                mark: Object.assign({ type: 'point', color: c.blue }, libraryChart.hoverPoints),
                encoding: { tooltip: tooltip }
            },
            {
                data: { values: values.slice(-1) },
                mark: { type: 'point', color: c.blue },
                encoding: { tooltip: tooltip }
            }
        ]
    }, values.length === 0);
})();
