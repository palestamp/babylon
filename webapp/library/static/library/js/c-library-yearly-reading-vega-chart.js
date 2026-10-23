(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-reading-vega-chart').textContent);
    let c = libraryChart.colors;

    // The books bars link to the books read that year (pages can't: they include works).
    values.forEach(function (row) { row.url = libraryChart.booksUrl(row.book_ids); });

    // One panel per measure, each on its own axis: books and pages are on very
    // different scales, so they are stacked instead of sharing a dual axis.
    let panel = function (width, field, label, color, showYears, linked) {
        return {
            width: width,
            height: 130,
            data: { values: values },
            encoding: {
                x: {
                    field: 'year',
                    type: 'ordinal',
                    title: null,
                    axis: showYears ? { labelAngle: 0 } : { labels: false, domain: false }
                },
                y: {
                    field: field,
                    type: 'quantitative',
                    title: label,
                    axis: { labelExpr: field === 'pages' ? libraryChart.compactLabel : 'datum.value', tickCount: 3 }
                }
            },
            layer: [
                {
                    mark: { type: 'bar', size: 24, color: color, tooltip: true },
                    encoding: linked ? { href: { field: 'url', type: 'nominal' } } : {}
                },
                {
                    mark: { type: 'text', dy: -7, color: c.ink, fontSize: 11 },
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
            panel(width, 'pages', 'Pages', c.orange, true)
        ],
        spacing: 16
    }; }, values.length === 0);
})();
