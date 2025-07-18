(function () {
    let booksValues = JSON.parse(document.getElementById('c-library-total-books-vega-chart').textContent);
    let unreadValues = JSON.parse(document.getElementById('c-library-unread-books-vega-chart').textContent);
    let readValues = JSON.parse(document.getElementById('c-library-read-books-vega-chart').textContent);
    // Handle empty data case
    if (booksValues.length === 0 && unreadValues.length === 0) {
        document.getElementById('chart-library-total-books').innerHTML = '<p class="text-muted">No data available to display chart.</p>';
    } else {
        // Combine data for dual-line chart
        let combinedValues = [];

        // Add cumulative books data
        for (let book of booksValues) {
            combinedValues.push({
                date: book.date,
                value: book.count || 0,
                series: 'Total Books'
            });
        }

        // Add unread books data
        for (let unread of unreadValues) {
            combinedValues.push({
                date: unread.date,
                value: unread.count || 0,
                series: 'Unread Books'
            });
        }

        // Add unread books data
        for (let read of readValues) {
            combinedValues.push({
                date: read.date,
                value: read.count || 0,
                series: 'Read Books'
            });
        }


        // Handle case where we have no valid data points
        if (combinedValues.length === 0) {
            document.getElementById('chart-library-total-books').innerHTML = '<p class="text-muted">No data available to display chart.</p>';
            return;
        }

        var yourVlSpec = {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: 'Books over time',
            width: 'container',
            height: 400,
            autosize: {
                type: 'fit',
                contains: 'padding'
            },
            data: {
                values: combinedValues
            },
            mark: {
                type: 'line',
                point: true,
                interpolate: 'monotone',
                tooltip: true
            },
            encoding: {
                x: {
                    field: 'date',
                    type: 'temporal',
                    title: 'Date'
                },
                y: {
                    field: 'value',
                    type: 'quantitative',
                    title: 'Number of Books',
                    format: 'd'
                },
                color: {
                    field: 'series',
                    type: 'nominal',
                    title: 'Series',
                    scale: {
                        range: ['#1f77b4', '#ff7f0e', '#ff3f1b']
                    }
                }
            }
        }

        vegaEmbed('#chart-library-total-books', yourVlSpec, {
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