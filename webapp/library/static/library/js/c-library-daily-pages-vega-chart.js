(function () {
    let values = JSON.parse(document.getElementById('c-library-daily-pages-vega-chart').textContent);
    let c = libraryChart.colors;
    let MAX_LISTED = 6;
    values.forEach(function (row) {
        let lines = row.items.slice(0, MAX_LISTED).map(function (item) {
            return item.title + ' – ' + item.pages + ' p';
        });
        if (row.items.length > MAX_LISTED) {
            lines.push('+' + (row.items.length - MAX_LISTED) + ' more');
        }
        row.details = lines.length ? lines.join('\n') : 'Nothing read';
        row.url = libraryChart.booksUrl(row.items.map(function (item) { return item.id; }));
    });
    let weeks = new Set(values.map(function (row) { return row.week; })).size;

    let dayLabel = "['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][datum.value]";
    let bands = { paddingInner: 0.12, paddingOuter: 0 };

    // Weeks run left to right, weekdays top to bottom, like a contribution graph.
    libraryChart.embed('#chart-daily-pages', function (plotWidth) {
        let cell = Math.max(4, Math.min(22, Math.floor(plotWidth / Math.max(weeks, 1))));
        return {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: 'Pages read per day',
            width: cell * weeks,
            height: cell * 7,
            data: { values: values },
            encoding: {
                x: {
                    field: 'week',
                    type: 'ordinal',
                    title: null,
                    scale: bands,
                    axis: {
                        orient: 'top',
                        labelAngle: 0,
                        labelOverlap: false,
                        labelPadding: 6,
                        domain: false,
                        ticks: false,
                        // One label per month: the first week that starts one.
                        labelExpr: "utcdate(toDate(datum.value)) <= 7 ? slice(utcFormat(toDate(datum.value), '%b'), 0, " + (cell < 8 ? 1 : 3) + ") : ''"
                    }
                },
                y: {
                    field: 'weekday',
                    type: 'ordinal',
                    title: null,
                    scale: bands,
                    axis: { labelExpr: cell < 11 ? "datum.value % 6 ? '' : " + dayLabel : dayLabel, labelOverlap: false, grid: false, ticks: false, domain: false }
                },
                tooltip: [
                    { field: 'date', type: 'temporal', title: 'Day', format: '%a %-d %B %Y' },
                    { field: 'pages', type: 'quantitative', title: 'Pages', format: ',d' },
                    { field: 'details', type: 'nominal', title: 'Reading' }
                ]
            },
            layer: [
                {
                    mark: { type: 'rect', tooltip: true },
                    encoding: {
                        color: {
                            condition: { test: 'datum.pages === 0', value: '#f3f2ec' },
                            field: 'pages',
                            type: 'quantitative',
                            scale: { domainMin: 0, range: [c.hair, c.ink], interpolate: 'lab' },
                            legend: null
                        }
                    }
                },
                {
                    transform: [{ filter: 'datum.pages > 0' }],
                    mark: { type: 'rect', opacity: 0, tooltip: true },
                    encoding: { href: { field: 'url', type: 'nominal' } }
                }
            ]
        };
    }, values.length === 0);
})();
