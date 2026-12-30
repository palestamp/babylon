(function () {
    let values = JSON.parse(document.getElementById('c-library-monthly-pages-vega-chart').textContent);
    let c = libraryChart.colors;
    let MAX_LISTED = 6;
    // What the month is made of, one book per line (a plain string: the tooltip
    // shows it with line breaks, see #vg-tooltip-element in site.css).
    values.forEach(function (row) {
        let lines = row.items.slice(0, MAX_LISTED).map(function (item) {
            return item.title + ' \u2013 ' + item.pages + ' p';
        });
        if (row.items.length > MAX_LISTED) {
            lines.push('+' + (row.items.length - MAX_LISTED) + ' more');
        }
        // finished, but with no page count to add
        row.unmeasured.slice(0, MAX_LISTED).forEach(function (book) {
            lines.push(book.title + ' \u2013 length unknown');
        });
        if (row.unmeasured.length > MAX_LISTED) {
            lines.push('+' + (row.unmeasured.length - MAX_LISTED) + ' more of unknown length');
        }
        row.state = row.pages > 0 ? 'pages' : row.unmeasured.length ? 'unmeasured' : 'empty';
        row.details = lines.length ? lines.join('\n') : 'Nothing read';
    });
    // A month links to the library page filtered to the books behind it.
    values.forEach(function (row) {
        let ids = row.items.concat(row.unmeasured).map(function (item) { return item.id; });
        row.url = libraryChart.booksUrl(Array.from(new Set(ids)));
    });
    let most = Math.max(...values.map(function (row) { return row.pages; }));
    let years = new Set(values.map(function (row) { return row.year; })).size;

    let monthLabel = "['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][datum.value - 1]";
    let bands = { paddingInner: 0.12, paddingOuter: 0 };

    // Months run top to bottom, years left to right, like a contribution graph.
    // Squares stay square: the cell size follows the available width (capped),
    // so the spec is a function of the plot width.
    libraryChart.embed('#chart-monthly-pages', function (plotWidth) {
        let cell = Math.max(18, Math.min(44, Math.floor(plotWidth / Math.max(years, 1))));
        return {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: 'Pages read per month',
            width: cell * years,
            height: cell * 12,
            data: { values: values },
            encoding: {
                x: {
                    field: 'year',
                    type: 'ordinal',
                    title: null,
                    scale: bands,
                    axis: { orient: 'top', labelAngle: 0, labelPadding: 6, domain: false }
                },
                y: {
                    field: 'month_num',
                    type: 'ordinal',
                    title: null,
                    scale: bands,
                    axis: { labelExpr: monthLabel, grid: false }
                },
                tooltip: [
                    { field: 'month', type: 'temporal', timeUnit: 'yearmonth', title: 'Month', format: '%B %Y' },
                    { field: 'pages', type: 'quantitative', title: 'Pages', format: ',d' },
                    { field: 'books', type: 'quantitative', title: 'Books finished' },
                    { field: 'details', type: 'nominal', title: 'Reading' }
                ]
            },
            layer: [
                {
                    mark: { type: 'rect', tooltip: true },
                    encoding: {
                        color: {
                            // Empty months stay a quiet neutral, like the empty squares of a contribution graph;
                            // a month with only books of unknown length is not one of them.
                            condition: [
                                { test: "datum.state === 'empty'", value: '#f3f2ec' },
                                { test: "datum.state === 'unmeasured'", value: c.accent }
                            ],
                            field: 'pages',
                            type: 'quantitative',
                            scale: { domainMin: 0, range: [c.hair, c.ink], interpolate: 'lab' },
                            legend: null
                        }
                    }
                },
                {
                    // the number of pages, where a square has room for it
                    transform: [{ filter: cell >= 34 ? 'datum.pages > 0' : 'false' }],
                    mark: { type: 'text', fontSize: 10, tooltip: true },
                    encoding: {
                        text: { field: 'pages', type: 'quantitative', format: ',d' },
                        color: { condition: { test: 'datum.pages > ' + most * 0.45, value: c.paper }, value: c.ink }
                    }
                },
                {
                    // Invisible links over the months that have books.
                    transform: [{ filter: "datum.state !== 'empty'" }],
                    mark: { type: 'rect', opacity: 0, tooltip: true },
                    encoding: { href: { field: 'url', type: 'nominal' } }
                }
            ]
        };
    }, values.length === 0);
})();
