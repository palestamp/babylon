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

    // Bars round at their data end (top for growth, bottom for shrinkage), so
    // each sign gets its own layer with its own corner radii.
    let barLayer = function (test, radii) {
        return {
            transform: [{ filter: test }],
            mark: Object.assign({ type: 'bar', size: 10, tooltip: true }, radii),
            encoding: {
                color: {
                    field: 'direction',
                    type: 'nominal',
                    scale: { domain: ['Backlog grew', 'Backlog shrank'], range: [c.orange, c.blue] }
                },
                tooltip: tooltip,
                href: { field: 'url', type: 'nominal' }
            }
        };
    };

    libraryChart.embed('#chart-backlog-flow', {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Monthly change of the unread backlog',
        width: 'container',
        height: 300,
        autosize: { type: 'fit', contains: 'padding' },
        data: { values: data },
        encoding: {
            x: {
                field: 'month',
                type: 'temporal',
                timeUnit: 'yearmonth',
                title: null,
                axis: { format: '%b %Y', tickCount: 8 }
            },
            y: { field: 'net', type: 'quantitative', title: null, axis: { labelExpr: libraryChart.signedLabel } }
        },
        layer: [
            barLayer('datum.net > 0', { cornerRadiusTopLeft: 4, cornerRadiusTopRight: 4, cornerRadiusBottomLeft: 0, cornerRadiusBottomRight: 0 }),
            barLayer('datum.net < 0', { cornerRadiusTopLeft: 0, cornerRadiusTopRight: 0, cornerRadiusBottomLeft: 4, cornerRadiusBottomRight: 4 }),
            {
                mark: { type: 'rule', color: c.secondary, strokeWidth: 1 },
                encoding: { y: { datum: 0 } }
            }
        ]
    }, values.length === 0);
})();
