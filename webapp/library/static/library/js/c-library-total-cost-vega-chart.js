(function () {
    let values = JSON.parse(document.getElementById('c-library-total-cost-vega-chart').textContent)
    console.log(values);
    // Handle empty data case
    if (values.length === 0) {
        document.getElementById('chart-library-total-cost').innerHTML = '<p class="text-muted">No purchase data available to display chart.</p>';
    } else {
        // Add fake starting point if we only have one data point
        if (values.length === 1) {
            const firstDate = new Date(values[0].date);
            const fakePreviousDate = new Date(firstDate);
            fakePreviousDate.setDate(firstDate.getDate() - 1);
            values.unshift({ date: fakePreviousDate.toISOString().split('T')[0], cost: 0 });
        }

        var yourVlSpec = {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: 'Total library cost over time',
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
                interpolate: 'monotone',
                tooltip: true
            },
            transform: [
                {
                    sort: [{ field: 'date' }],
                    window: [{ op: 'sum', field: 'cost', as: 'rolling cost' }],
                    frame: [null, 0]
                }
            ],
            encoding: {
                x: {
                    field: 'date',
                    type: 'temporal',
                    title: 'Purchase Date'
                },
                y: {
                    field: 'rolling cost',
                    type: 'quantitative',
                    title: 'Total Cost (€)',
                    format: '.2f'
                }
            }
        }

        vegaEmbed('#chart-library-total-cost', yourVlSpec, {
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