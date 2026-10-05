(function () {
    let history = JSON.parse(document.getElementById('c-library-completion-history-vega-chart').textContent);
    let projection = JSON.parse(document.getElementById('c-library-completion-projection-vega-chart').textContent);
    let el = document.getElementById('chart-completion-projection');

    if (history.length === 0) {
        el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
        return;
    }

    let historyValues = history.map(function (point) {
        return { date: point.date, value: point.count, series: 'Books Read' };
    });

    let layers = [
        {
            data: { values: historyValues },
            mark: {
                type: 'line',
                point: true,
                interpolate: 'monotone',
                tooltip: true
            },
            encoding: {
                x: { field: 'date', type: 'temporal', title: 'Date' },
                y: { field: 'value', type: 'quantitative', title: 'Books Read', format: 'd' },
                color: {
                    field: 'series',
                    type: 'nominal',
                    title: '',
                    scale: { range: ['#1f77b4'] }
                }
            }
        }
    ];

    if (projection.length > 0) {
        let projectionValues = projection.map(function (point) {
            return { date: point.date, value: point.count, series: 'Projected (at current pace)' };
        });

        layers.push({
            data: { values: projectionValues },
            mark: {
                type: 'line',
                point: false,
                interpolate: 'monotone',
                tooltip: true,
                strokeDash: [5, 5]
            },
            encoding: {
                x: { field: 'date', type: 'temporal' },
                y: { field: 'value', type: 'quantitative', format: 'd' },
                color: {
                    field: 'series',
                    type: 'nominal',
                    title: '',
                    scale: { range: ['#2ca02c'] }
                }
            }
        });
    } else {
        el.insertAdjacentHTML(
            'beforeend',
            '<p class="text-muted small">Reading pace is flat or declining - no projection available.</p>'
        );
    }

    var yourVlSpec = {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Library completion projection',
        width: 'container',
        height: 400,
        autosize: {
            type: 'fit',
            contains: 'padding'
        },
        resolve: {
            scale: {
                color: 'independent'
            }
        },
        layer: layers
    };

    vegaEmbed('#chart-completion-projection', yourVlSpec, {
        renderer: 'svg',
        actions: false,
        responsive: true
    }).then(result => {
        window.addEventListener('resize', () => {
            result.view.resize();
        });
    });
})();
