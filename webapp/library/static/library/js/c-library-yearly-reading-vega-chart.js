(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-reading-vega-chart').textContent);
    let el = document.getElementById('chart-reading-per-year');

    if (values.length === 0) {
        el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
        return;
    }

    var yourVlSpec = {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Books and pages read per year',
        width: 'container',
        height: 400,
        autosize: {
            type: 'fit',
            contains: 'padding'
        },
        data: {
            values: values
        },
        encoding: {
            x: {
                field: 'year',
                type: 'ordinal',
                title: 'Year'
            }
        },
        layer: [
            {
                mark: {
                    type: 'bar',
                    tooltip: true,
                    color: '#1f77b4'
                },
                encoding: {
                    xOffset: { datum: 'Books' },
                    y: {
                        field: 'books',
                        type: 'quantitative',
                        title: 'Books Read',
                        format: 'd',
                        axis: { titleColor: '#1f77b4' }
                    }
                }
            },
            {
                mark: {
                    type: 'bar',
                    tooltip: true,
                    color: '#ff7f0e'
                },
                encoding: {
                    xOffset: { datum: 'Pages' },
                    y: {
                        field: 'pages',
                        type: 'quantitative',
                        title: 'Pages Read',
                        format: 'd',
                        axis: { titleColor: '#ff7f0e' }
                    }
                }
            }
        ],
        resolve: {
            scale: { y: 'independent' }
        }
    };

    vegaEmbed('#chart-reading-per-year', yourVlSpec, {
        renderer: 'svg',
        actions: false,
        responsive: true
    }).then(result => {
        window.addEventListener('resize', () => {
            result.view.resize();
        });
    });
})();
