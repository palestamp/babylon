(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-purchase-vega-chart').textContent);
    let el = document.getElementById('chart-books-bought-per-year');

    if (values.length === 0) {
        el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
        return;
    }

    var yourVlSpec = {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Books bought per year',
        width: 'container',
        height: 400,
        autosize: {
            type: 'fit',
            contains: 'padding'
        },
        data: {
            values: values
        },
        mark: {
            type: 'bar',
            tooltip: true,
            color: '#9467bd'
        },
        encoding: {
            x: {
                field: 'year',
                type: 'ordinal',
                title: 'Year'
            },
            y: {
                field: 'books',
                type: 'quantitative',
                title: 'Books Bought',
                format: 'd'
            }
        }
    };

    vegaEmbed('#chart-books-bought-per-year', yourVlSpec, {
        renderer: 'svg',
        actions: false,
        responsive: true
    }).then(result => {
        window.addEventListener('resize', () => {
            result.view.resize();
        });
    });
})();
