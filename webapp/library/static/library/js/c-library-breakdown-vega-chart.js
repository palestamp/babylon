(function () {
    function render(elId, dataId, spec) {
        let values = JSON.parse(document.getElementById(dataId).textContent);
        let el = document.getElementById(elId);

        if (values.length === 0) {
            el.innerHTML = '<p class="text-muted">No data available to display chart.</p>';
            return;
        }

        spec = Object.assign({
            $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
            width: 'container',
            height: 400,
            autosize: { type: 'fit', contains: 'padding' },
            data: { values: values }
        }, spec);

        vegaEmbed('#' + elId, spec, {
            renderer: 'svg',
            actions: false,
            responsive: true
        }).then(result => {
            window.addEventListener('resize', () => {
                result.view.resize();
            });
        });
    }

    function stacked(title, labelTitle) {
        return {
            description: title,
            mark: { type: 'bar', tooltip: true },
            encoding: {
                y: { field: 'label', type: 'nominal', sort: null, title: labelTitle },
                x: { field: 'count', type: 'quantitative', title: 'Owned books', format: 'd' },
                color: {
                    field: 'status',
                    type: 'nominal',
                    title: '',
                    scale: { domain: ['Read', 'Unread'], range: ['#2ca02c', '#c7c7c7'] }
                }
            }
        };
    }

    render('chart-language-breakdown', 'c-library-language-vega-chart', stacked('Owned books by language', 'Language'));
    render('chart-top-authors', 'c-library-authors-vega-chart', stacked('Top authors', 'Author'));
})();
