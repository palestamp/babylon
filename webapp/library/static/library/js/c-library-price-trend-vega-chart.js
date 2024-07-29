let values = JSON.parse(document.getElementById('price-chart-data').textContent)

if (values.length < 2) {
    const fake = [{ date: '2022-01-01', price: 0 }]
    values = fake.concat(values)
}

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

    encoding: {
        x: { field: 'date', type: 'temporal' },
        y: {
            field: 'price',
            type: 'quantitative'
        }
    }
}
vegaEmbed('#chart-price-updates', yourVlSpec, { renderer: 'svg', actions: false })