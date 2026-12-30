(function () {
    // one row per day the shelf changed: what was owned at its end, read and unread adding up to it
    let rows = JSON.parse(document.getElementById('c-library-shelf-vega-chart').textContent);
    let c = libraryChart.colors;
    // for someone without reads of their own there is nothing to split the shelf by
    let ownedOnly = document.getElementById('chart-library-total-books').hasAttribute('data-owned-only');

    let series = [];
    for (let row of rows) {
        series.push({ date: row.date, value: row.owned, series: 'Owned' });
        if (ownedOnly) continue;
        series.push({ date: row.date, value: row.unread, series: 'Unread' });
        series.push({ date: row.date, value: row.read, series: 'Read' });
    }
    let percentValues = rows
        .filter(function (row) { return row.percent_read !== null && !ownedOnly; })
        .map(function (row) { return { date: row.date, value: row.percent_read }; });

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
                    x: { field: 'date', type: 'temporal', title: null, axis: ownedOnly ? xAxis : { labels: false, domain: false } },
                    y: { field: 'value', type: 'quantitative', title: null, axis: { format: ',d' } },
                    color: {
                        field: 'series',
                        type: 'nominal',
                        scale: ownedOnly ? { domain: ['Owned'], range: [c.blue] } : { domain: ['Owned', 'Unread', 'Read'], range: [c.blue, c.orange, c.aqua] }
                    }
                },
                layer: [
                    { mark: { type: 'line', interpolate: 'step-after' } },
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
                        scale: { domain: [0, 100] }
                    }
                },
                layer: [
                    { mark: { type: 'line', color: c.secondary, interpolate: 'step-after' } },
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
        ].slice(0, ownedOnly ? 1 : 2),
        spacing: 12,
        resolve: { scale: { x: 'shared' } } // the dates under the lower chart are the upper one's too
    }; }, rows.length === 0);
})();
