let values = JSON.parse(document.getElementById('c-library-cost-trend-vega-chart').textContent)

var yourVlSpec = {
    $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
    description: '',
    width: 'container',
    height: 200,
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
        x: { field: 'date', type: 'temporal' },
        y: { field: 'rolling cost', type: 'quantitative' }
    }
}
vegaEmbed('#chart-library-cost', yourVlSpec, { renderer: 'svg', actions: false })