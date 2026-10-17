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

    render('chart-rating-distribution', 'c-library-rating-distribution-vega-chart', {
        description: 'Rating distribution',
        mark: { type: 'bar', tooltip: true, color: '#ff7f0e' },
        encoding: {
            x: { field: 'rating', type: 'ordinal', title: 'Rating' },
            y: { field: 'count', type: 'quantitative', title: 'Reviews', format: 'd' }
        }
    });

    render('chart-average-rating', 'c-library-average-rating-vega-chart', {
        description: 'Average rating per year',
        mark: { type: 'line', point: true, tooltip: true, color: '#ff7f0e' },
        encoding: {
            x: { field: 'year', type: 'ordinal', title: 'Year read' },
            y: {
                field: 'average',
                type: 'quantitative',
                title: 'Average rating',
                scale: { domain: [1, 5] }
            },
            tooltip: [
                { field: 'year', type: 'ordinal', title: 'Year' },
                { field: 'average', type: 'quantitative', title: 'Average' },
                { field: 'reviews', type: 'quantitative', title: 'Reviews' }
            ]
        }
    });
})();
