(function () {
    let values = JSON.parse(document.getElementById('c-library-yearly-reading-vega-chart').textContent);

    function renderBarChart(elementId, field, title, color) {
        let el = document.getElementById(elementId);

        if (values.length === 0) {
            el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
            return;
        }

        var yourVlSpec = {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: title,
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
                color: color
            },
            encoding: {
                x: {
                    field: 'year',
                    type: 'ordinal',
                    title: 'Year'
                },
                y: {
                    field: field,
                    type: 'quantitative',
                    title: title,
                    format: 'd'
                }
            }
        };

        vegaEmbed('#' + elementId, yourVlSpec, {
            renderer: 'svg',
            actions: false,
            responsive: true
        }).then(result => {
            window.addEventListener('resize', () => {
                result.view.resize();
            });
        });
    }

    renderBarChart('chart-books-per-year', 'books', 'Books Read', '#1f77b4');
    renderBarChart('chart-pages-per-year', 'pages', 'Pages Read', '#ff7f0e');
})();
