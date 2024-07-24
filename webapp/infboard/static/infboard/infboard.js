
let values = JSON.parse(document.getElementById('price-chart-data').textContent);



let tickingCoordinates = false;
window.addEventListener('wheel', function (e) {

    if (!tickingCoordinates) {
        window.requestAnimationFrame(() => {
            console.log(window.visualViewport.scale);
            // doSomething(latestX, latestY);
            tickingCoordinates = false;
        });

        tickingCoordinates = true;
    }

}, { passive: false })


function createHistoryEvent(hEvent) {
    const el = document.createElement("dev");
    el.style.position = "absolute";


    el.style.left = `${hEvent.order * 10}px`;
    el.style.top = `${hEvent.order * 10}px`
    el.innerText = hEvent.label;
    return el;
}

function attachToChart(el) {
    const parent = document.getElementById("app");
    parent.appendChild(el);
}


for (let index = 0; index < values.length; index++) {
    console.log(values[index]);
    const el = createHistoryEvent(values[index]);
    attachToChart(el);
}