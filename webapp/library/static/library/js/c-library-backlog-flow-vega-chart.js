(function () {
    function render(elId, dataId, spec) {
        let values = JSON.parse(document.getElementById(dataId).textContent);
        let el = document.getElementById(elId);

        if (values.length === 0) {
            el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
            return;
        }

        spec = Object.assign({
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            width: 'container',
            height: 400,
            autosize: { type: 'fit', contains: 'padding' },
            data: { values: values }
        }, spec);

        vegaEmbed('#' + elId, spec, {
            renderer: 'svg',
            actions: false,
            responsive: true
        }).then(result => {
            window.addEventListener('resize', () => {
                result.view.resize();
            });
        });
    }

    render('chart-backlog-flow', 'c-library-backlog-flow-vega-chart', {
        description: 'Monthly change of the unread backlog',
        mark: { type: 'bar', tooltip: true },
        encoding: {
            x: { field: 'month', type: 'temporal', timeUnit: 'yearmonth', title: 'Month' },
            y: { field: 'net', type: 'quantitative', title: 'Bought - read (backlog change)' },
            color: {
                condition: { test: 'datum.net > 0', value: '#d62728' },
                value: '#2ca02c'
            },
            tooltip: [
                { field: 'month', type: 'temporal', timeUnit: 'yearmonth', title: 'Month' },
                { field: 'bought', type: 'quantitative', title: 'Bought' },
                { field: 'read', type: 'quantitative', title: 'First read' },
                { field: 'net', type: 'quantitative', title: 'Net' }
            ]
        }
    });
})();
