(function () {
    let data = JSON.parse(document.getElementById('c-library-facet-map-vega-chart').textContent);
    let c = libraryChart.colors;

    // Two directions of greatest spread, so the axes carry no meaning of their own: only distances do.
    let axis = { labels: false, grid: false, domain: false, ticks: false };
    let scale = { domain: [-1.08, 1.08], nice: false };

    libraryChart.embed('#chart-facet-map', {
        $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
        description: 'Map of the library: books as dots, grouped into numbered facets',
        width: 'container',
        height: 380,
        autosize: { type: 'fit', contains: 'padding' },
        layer: [
            {
                // Dots stay one neutral colour: ten categorical hues cannot be told apart, the numbers carry identity.
                data: { values: data.points },
                mark: { type: 'circle', size: 36, color: c.muted, opacity: 0.5, stroke: null },
                encoding: {
                    x: { field: 'x', type: 'quantitative', title: null, axis: axis, scale: scale },
                    y: { field: 'y', type: 'quantitative', title: null, axis: axis, scale: scale },
                    tooltip: [
                        { field: 'title', type: 'nominal', title: 'Book' },
                        { field: 'facet_name', type: 'nominal', title: 'Facet' }
                    ],
                    href: { field: 'url', type: 'nominal' }
                }
            },
            {
                data: { values: data.centres },
                mark: { type: 'circle', size: 420, color: c.blue, stroke: c.surface, strokeWidth: 2 },
                encoding: {
                    x: { field: 'x', type: 'quantitative' },
                    y: { field: 'y', type: 'quantitative' },
                    tooltip: [{ field: 'name', type: 'nominal', title: 'Facet' }],
                    href: { field: 'url', type: 'nominal' }
                }
            },
            {
                data: { values: data.centres },
                mark: { type: 'text', color: '#ffffff', fontSize: 12, fontWeight: 'bold' },
                encoding: {
                    x: { field: 'x', type: 'quantitative' },
                    y: { field: 'y', type: 'quantitative' },
                    text: { field: 'facet', type: 'quantitative' }
                }
            }
        ]
    }, data.points.length === 0);
})();
