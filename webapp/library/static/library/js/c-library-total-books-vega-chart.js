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
    // each line says its name and its last value
    let last = rows[rows.length - 1];
    let ends = !last ? [] : [{ value: last.owned, text: 'Owned ' + last.owned, color: c.ink }].concat(ownedOnly ? [] : [
        { value: last.unread, text: 'Unread ' + last.unread, color: c.accent },
        { value: last.read, text: 'Read ' + last.read, color: c.muted }
    ]);
    let top = Math.max(...rows.map(function (row) { return row.owned; }));
    let xAxis = { format: '%b %Y', tickCount: 6 };

    libraryChart.embed('#chart-library-total-books', function (space) { let width = space - libraryChart.END_LABELS; return {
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
                        scale: ownedOnly ? { domain: ['Owned'], range: [c.ink] } : { domain: ['Owned', 'Unread', 'Read'], range: [c.ink, c.accent, c.faint] },
                        legend: null
                    }
                },
                layer: [
                    { mark: { type: 'line', interpolate: 'step-after' } },
                    {
                        mark: Object.assign({ type: 'point' }, libraryChart.hoverPoints),
                        encoding: { tooltip: tooltip }
                    }
                ].concat(libraryChart.endLabels(last.date, 230, top, ends))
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
                        title: null,
                        axis: { labelExpr: "datum.value + '%'", values: [0, 50, 100] },
                        scale: { domain: [0, 100] }
                    }
                },
                layer: [
                    { mark: { type: 'line', color: c.ink, interpolate: 'step-after' } },
                    {
                        mark: Object.assign({ type: 'point', color: c.ink }, libraryChart.hoverPoints),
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
