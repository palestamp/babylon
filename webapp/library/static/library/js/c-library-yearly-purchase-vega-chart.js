(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-purchase-vega-chart').textContent);
    let c = libraryChart.colors;

    // Two bars per year: books bought and books sold, each linking to its books.
    const BOUGHT = 'Bought', SOLD = 'Sold';
    let bars = [];
    values.forEach(function (row) {
        bars.push({ year: row.year, series: BOUGHT, books: row.books, url: libraryChart.booksUrl(row.book_ids) });
        bars.push({ year: row.year, series: SOLD, books: row.sold, url: libraryChart.booksUrl(row.sold_book_ids) });
    });

    libraryChart.embed('#chart-books-bought-per-year', {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Books bought and sold per year',
        width: 'container',
        height: 310,
        autosize: { type: 'fit', contains: 'padding' },
        data: { values: bars },
        encoding: {
            x: { field: 'year', type: 'ordinal', title: null, scale: { paddingInner: 0.3 }, axis: { labelAngle: 0 } },
            xOffset: { field: 'series', type: 'nominal', scale: { domain: [BOUGHT, SOLD], paddingInner: 0.1 } },
            y: { field: 'books', type: 'quantitative', title: null, axis: { format: ',d' } }
        },
        layer: [
            {
                mark: { type: 'bar', tooltip: true },
                encoding: {
                    color: { field: 'series', type: 'nominal', scale: { domain: [BOUGHT, SOLD], range: [c.blue, c.orange] } },
                    tooltip: [
                        { field: 'year', type: 'ordinal', title: 'Year' },
                        { field: 'series', type: 'nominal', title: 'Books' },
                        { field: 'books', type: 'quantitative', title: 'Count' }
                    ],
                    href: { field: 'url', type: 'nominal' }
                }
            },
            {
                mark: { type: 'text', dy: -7, color: c.ink, fontSize: 11 },
                encoding: { text: { field: 'books', type: 'quantitative', format: ',d' } }
            }
        ]
    }, values.length === 0);
})();
