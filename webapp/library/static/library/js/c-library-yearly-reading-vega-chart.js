(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-reading-vega-chart').textContent);
    let c = libraryChart.colors;

    // Two bars per year: what was read from the library, and everything read
    // (including books that were never bought).
    const LIBRARY = 'From the library', ALL = 'All books';
    let bars = [];
    values.forEach(function (row) {
        bars.push({ year: row.year, series: LIBRARY, books: row.books, pages: row.pages, url: libraryChart.booksUrl(row.book_ids) });
        bars.push({ year: row.year, series: ALL, books: row.all_books, pages: row.all_pages, url: libraryChart.booksUrl(row.all_book_ids) });
    });

    // One panel per measure, each on its own axis: books and pages are on very
    // different scales, so they are stacked instead of sharing a dual axis.
    // The books bars link to the books read that year (pages can't: they include works).
    let panel = function (width, field, label, color, showYears, linked) {
        return {
            width: width,
            height: 130,
            data: { values: bars },
            encoding: {
                x: {
                    field: 'year',
                    type: 'ordinal',
                    title: null,
                    scale: { paddingInner: 0.3 },
                    axis: showYears ? { labelAngle: 0 } : { labels: false, domain: false }
                },
                xOffset: { field: 'series', type: 'nominal', scale: { domain: [LIBRARY, ALL], paddingInner: 0.1 } },
                y: {
                    field: field,
                    type: 'quantitative',
                    title: label,
                    axis: { labelExpr: field === 'pages' ? libraryChart.compactLabel : 'datum.value', tickCount: 3 }
                }
            },
            layer: [
                {
                    mark: { type: 'bar', color: color, tooltip: true },
                    encoding: Object.assign({
                        opacity: {
                            field: 'series',
                            type: 'nominal',
                            scale: { domain: [LIBRARY, ALL], range: [1, 0.4] },
                            legend: showYears ? null : { symbolFillColor: c.secondary }
                        },
                        tooltip: [
                            { field: 'year', type: 'ordinal', title: 'Year' },
                            { field: 'series', type: 'nominal', title: 'Counted' },
                            { field: field, type: 'quantitative', title: label, format: ',d' }
                        ]
                    }, linked ? { href: { field: 'url', type: 'nominal' } } : {})
                },
                {
                    mark: { type: 'text', dy: -7, color: c.ink, fontSize: 10 },
                    encoding: { text: { field: field, type: 'quantitative', format: ',d' } }
                }
            ]
        };
    };

    libraryChart.embed('#chart-reading-per-year', function (width) { return {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Books and pages read per year',
        vconcat: [
            panel(width, 'books', 'Books', c.blue, false, true),
            panel(width, 'pages', 'Pages', c.orange, true, false)
        ],
        spacing: 16
    }; }, values.length === 0);
})();
