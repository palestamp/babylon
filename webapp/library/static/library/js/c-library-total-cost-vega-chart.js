(function () {
    let purchaseValues = JSON.parse(document.getElementById('c-library-total-books-vega-chart').textContent)
    let marketValues = JSON.parse(document.getElementById('c-library-market-value-vega-chart').textContent)
    
    console.log('Purchase values:', purchaseValues);
    console.log('Market values:', marketValues);
    
    // Handle empty data case
    if (purchaseValues.length === 0) {
        document.getElementById('chart-library-total-cost').innerHTML = '<p class="text-muted">No purchase data available to display chart.</p>';
    } else {
        // Add fake starting point if we only have one data point for purchase data
        if (purchaseValues.length === 1) {
            const firstDate = new Date(purchaseValues[0].date);
            const fakePreviousDate = new Date(firstDate);
            fakePreviousDate.setDate(firstDate.getDate() - 1);
            purchaseValues.unshift({ date: fakePreviousDate.toISOString().split('T')[0], total_cost: 0 });
        }

        // Add fake starting point for market value data if needed
        if (marketValues.length === 1) {
            const firstDate = new Date(marketValues[0].date);
            const fakePreviousDate = new Date(firstDate);
            fakePreviousDate.setDate(firstDate.getDate() - 1);
            marketValues.unshift({ date: fakePreviousDate.toISOString().split('T')[0], market_value: 0 });
        }

        // Prepare data for dual series chart
        const purchaseData = purchaseValues.map(d => ({
            date: d.date,
            value: d.total_cost,
            series: 'Purchase Cost'
        }));

        const marketData = marketValues.map(d => ({
            date: d.date,
            value: d.market_value,
            series: 'Market Value'
        }));

        const combinedData = [...purchaseData, ...marketData];

        var yourVlSpec = {
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            description: 'Library cost and market value over time',
            width: 'container',
            height: 400,
            autosize: {
                type: 'fit',
                contains: 'padding'
            },
            data: {
                values: combinedData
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
                    title: 'Amount (€)',
                    format: '.2f'
                },
                color: {
                    field: 'series',
                    type: 'nominal',
                    title: 'Series',
                    scale: {
                        domain: ['Purchase Cost', 'Market Value'],
                        range: ['#1f77b4', '#ff7f0e']
                    }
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