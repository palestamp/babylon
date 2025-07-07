(function() {
    let values = JSON.parse(document.getElementById('c-library-unread-books-vega-chart').textContent)

    // Handle empty data case
    if (values.length === 0) {
        document.getElementById('chart-library-unread-books').innerHTML = '<p class="text-muted">No data available to display chart.</p>';
    } else {
        // Add fake starting point if we only have one data point
        if (values.length === 1) {
            const firstDate = new Date(values[0].date);
            const fakePreviousDate = new Date(firstDate);
            fakePreviousDate.setDate(firstDate.getDate() - 1);
            values.unshift({ date: fakePreviousDate.toISOString().split('T')[0], unread: 0 });
        }

        var yourVlSpec = {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: 'Unread books in library over time',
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
                type: 'line',
                point: true,
                interpolate: 'step-after',
                tooltip: true
            },
            encoding: {
                x: {
                    field: 'date',
                    type: 'temporal',
                    title: 'Purchase Date'
                },
                y: {
                    field: 'unread',
                    type: 'quantitative',
                    title: 'Unread Books',
                    format: 'd'
                }
            }
        }

        vegaEmbed('#chart-library-unread-books', yourVlSpec, {
            renderer: 'svg',
            actions: false,
            responsive: true
        }).then(result => {
            // Make chart responsive to window resizing
            window.addEventListener('resize', () => {
                result.view.resize();
            });
        });
    }
})();