(function () {
    let values = JSON.parse(document.getElementById('c-library-backlog-flow-vega-chart').textContent);
    let c = libraryChart.colors;

    let data = values.map(function (row) {
        return Object.assign({
            direction: row.net > 0 ? 'Backlog grew' : 'Backlog shrank',
            url: libraryChart.booksUrl(row.book_ids)
        }, row);
    });

    let tooltip = [
        { field: 'month', type: 'temporal', timeUnit: 'yearmonth', title: 'Month' },
        { field: 'bought', type: 'quantitative', title: 'Bought' },
        { field: 'read', type: 'quantitative', title: 'First read' },
        { field: 'net', type: 'quantitative', title: 'Net', format: '+d' }
    ];

    libraryChart.embed('#chart-backlog-flow', function (width) { return {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Monthly change of the unread backlog',
        width: width,
        height: 260,
        data: { values: data },
        encoding: {
            x: {
                field: 'month',
                type: 'temporal',
                timeUnit: 'yearmonth',
                title: null,
                axis: { format: '%b %Y', tickCount: 8, domain: false }
            },
            y: { field: 'net', type: 'quantitative', title: null, axis: {
                labelExpr: libraryChart.signedLabel,
                gridColor: { condition: { test: 'datum.value === 0', value: c.rule }, value: c.hair } // the bars stand on 0
            } }
        },
        layer: [
            {
                transform: [{ filter: 'datum.net !== 0' }],
                mark: { type: 'bar', size: libraryChart.monthBar(width, values[0].month, values[values.length - 1].month), tooltip: true },
                encoding: {
                    color: {
                        field: 'direction',
                        type: 'nominal',
                        scale: { domain: ['Backlog grew', 'Backlog shrank'], range: [c.accent, c.ink] },
                        legend: null
                    },
                    tooltip: tooltip,
                    href: { field: 'url', type: 'nominal' }
                }
            }
        ]
    }; }, values.length === 0);
})();
