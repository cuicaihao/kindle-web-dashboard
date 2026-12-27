(function () {
    "use strict";

    var panel = document.getElementById("time-panel");
    var clock = document.getElementById("clock").firstChild;
    var date = document.getElementById("local-date").firstChild;
    var zone = document.getElementById("clock-zone").firstChild;
    var samples = panel.getAttribute("data-clock-samples").split(";");
    var clockElapsed = Number(panel.getAttribute("data-clock-elapsed-ms"));
    var clockInterval = Number(panel.getAttribute("data-clock-interval-ms"));
    var reloadAfter = Number(panel.getAttribute("data-reload-ms"));
    var started = new Date().getTime();
    var lastSample = 0;

    function update() {
        var elapsed = Math.max(0, new Date().getTime() - started);
        if (elapsed >= reloadAfter) {
            window.location.reload();
            return;
        }

        var clockTime = clockElapsed + elapsed;
        var sampleIndex = Math.floor(clockTime / clockInterval);
        if (sampleIndex > lastSample && sampleIndex < samples.length) {
            var sample = samples[sampleIndex].split("|");
            clock.nodeValue = sample[0];
            if (date.nodeValue !== sample[1]) {
                date.nodeValue = sample[1];
            }
            if (zone.nodeValue !== sample[2]) {
                zone.nodeValue = sample[2];
            }
            lastSample = sampleIndex;
        }
        window.setTimeout(update, Math.min(clockInterval - clockTime % clockInterval, reloadAfter - elapsed));
    }

    update();
}());
