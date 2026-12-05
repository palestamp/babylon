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
        let cell = Math.max(4, Math.min(22, Math.floor((plotWidth - 40) / Math.max(weeks, 1))));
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
                        labelPadding: 6,
                        domain: false,
                        ticks: false,
                        // One label per month: the first week that starts one.
                        labelExpr: "date(datum.value) <= 7 ? timeFormat(datum.value, '%b') : ''"
                    }
                },
                y: {
                    field: 'weekday',
                    type: 'ordinal',
                    title: null,
                    scale: bands,
                    axis: { labelExpr: dayLabel, grid: false, ticks: false, domain: false }
                },
                tooltip: [
                    { field: 'date', type: 'temporal', title: 'Day', format: '%a %-d %B %Y' },
                    { field: 'pages', type: 'quantitative', title: 'Pages', format: ',d' },
                    { field: 'details', type: 'nominal', title: 'Reading' }
                ]
            },
            layer: [
                {
                    mark: { type: 'rect', cornerRadius: 2, tooltip: true },
                    encoding: {
                        color: {
                            condition: { test: 'datum.pages === 0', value: '#e9e8e1' },
                            field: 'pages',
                            type: 'quantitative',
                            scale: { range: ['#cddcf0', c.blue], interpolate: 'lab' },
                            legend: {
                                title: null,
                                orient: 'top',
                                direction: 'horizontal',
                                gradientLength: 160,
                                gradientThickness: 10,
                                format: ',d',
                                tickCount: 3
                            }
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
