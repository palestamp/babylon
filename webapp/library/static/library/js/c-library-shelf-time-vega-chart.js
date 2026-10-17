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

    render('chart-shelf-time', 'c-library-shelf-time-vega-chart', {
        description: 'Median days on shelf before first read',
        mark: { type: 'bar', tooltip: true, color: '#17becf' },
        encoding: {
            x: { field: 'year', type: 'ordinal', title: 'Year first read' },
            y: { field: 'median_days', type: 'quantitative', title: 'Median days on shelf' },
            tooltip: [
                { field: 'year', type: 'ordinal', title: 'Year' },
                { field: 'median_days', type: 'quantitative', title: 'Median days' },
                { field: 'books', type: 'quantitative', title: 'Books' }
            ]
        }
    });
})();
