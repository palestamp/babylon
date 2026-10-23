(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-purchase-vega-chart').textContent);
    let c = libraryChart.colors;

    values.forEach(function (row) { row.url = libraryChart.booksUrl(row.book_ids); });

    libraryChart.embed('#chart-books-bought-per-year', {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Books bought per year',
        width: 'container',
        height: 310,
        autosize: { type: 'fit', contains: 'padding' },
        data: { values: values },
        encoding: {
            x: { field: 'year', type: 'ordinal', title: null, axis: { labelAngle: 0 } },
            y: { field: 'books', type: 'quantitative', title: null, axis: { format: ',d' } }
        },
        layer: [
            {
                mark: { type: 'bar', size: 24, color: c.blue, tooltip: true },
                encoding: { href: { field: 'url', type: 'nominal' } }
            },
            {
                mark: { type: 'text', dy: -7, color: c.ink, fontSize: 11 },
                encoding: { text: { field: 'books', type: 'quantitative', format: ',d' } }
            }
        ]
    }, values.length === 0);
})();
