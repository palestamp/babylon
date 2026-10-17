(function () {
    let booksValues = JSON.parse(document.getElementById('c-library-total-books-vega-chart').textContent);
    let unreadValues = JSON.parse(document.getElementById('c-library-unread-books-vega-chart').textContent);
    let readValues = JSON.parse(document.getElementById('c-library-read-books-vega-chart').textContent);
    let c = libraryChart.colors;

    let series = [];
    let add = function (rows, name) {
        for (let row of rows) {
            series.push({ date: row.date, value: row.count || 0, series: name });
        }
    };
    add(booksValues, 'Total');
    add(unreadValues, 'Unread');
    add(readValues, 'Read');
    series.sort((a, b) => new Date(a.date) - new Date(b.date));

    // Share of the library read as of each event.
    let percentValues = [];
    let total = 0;
    let read = 0;
    for (let row of series) {
        if (row.series === 'Total') {
            total = row.value;
        } else if (row.series === 'Read') {
            read = row.value;
        } else {
            continue;
        }
        if (total > 0 && read > 0) {
            percentValues.push({ date: row.date, value: (read / total) * 100 });
        }
    }

    let tooltip = [
        { field: 'date', type: 'temporal', title: 'Date', format: '%d %b %Y' },
        { field: 'series', type: 'nominal', title: 'Series' },
        { field: 'value', type: 'quantitative', title: 'Books', format: ',d' }
    ];
    let xAxis = { format: '%b %Y', tickCount: 6 };

    libraryChart.embed('#chart-library-total-books', function (width) { return {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Books over time and share read',
        vconcat: [
            {
                width: width,
                height: 230,
                data: { values: series },
                encoding: {
                    x: { field: 'date', type: 'temporal', title: null, axis: { labels: false, domain: false } },
                    y: { field: 'value', type: 'quantitative', title: null, axis: { format: ',d' } },
                    color: {
                        field: 'series',
                        type: 'nominal',
                        scale: { domain: ['Total', 'Unread', 'Read'], range: [c.blue, c.orange, c.aqua] }
                    }
                },
                layer: [
                    { mark: { type: 'line' } },
                    {
                        mark: Object.assign({ type: 'point' }, libraryChart.hoverPoints),
                        encoding: { tooltip: tooltip }
                    }
                ]
            },
            {
                width: width,
                height: 70,
                data: { values: percentValues },
                encoding: {
                    x: { field: 'date', type: 'temporal', title: null, axis: xAxis },
                    y: {
                        field: 'value',
                        type: 'quantitative',
                        title: '% read',
                        axis: { format: '.0f', tickCount: 3 },
                        scale: { domainMin: 0 }
                    }
                },
                layer: [
                    { mark: { type: 'line', color: c.secondary } },
                    {
                        mark: Object.assign({ type: 'point', color: c.secondary }, libraryChart.hoverPoints),
                        encoding: {
                            tooltip: [
                                { field: 'date', type: 'temporal', title: 'Date', format: '%d %b %Y' },
                                { field: 'value', type: 'quantitative', title: '% read', format: '.1f' }
                            ]
                        }
                    }
                ]
            }
        ],
        spacing: 12
    }; }, booksValues.length === 0 && unreadValues.length === 0);
})();
