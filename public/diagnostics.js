(function () {
    "use strict";

    function report(id, message) {
        document.getElementById(id + "-status").firstChild.nodeValue = message;
    }

    var hasTimeout = typeof window.setTimeout === "function";
    var loadTime = new Date();
    var hasArrayCheck = typeof Array.isArray === "function" && Array.isArray([]);

    report("script", hasArrayCheck ? "Pass: script ran and Array.isArray works" :
        "Partial: script ran, but the Array.isArray check failed");
    report("date", isNaN(loadTime.getTime()) ? "Fail: invalid time" :
        "Pass: " + loadTime.toString());

    if (hasTimeout) {
        report("timeout", "Waiting for one callback");
        window.setTimeout(function () {
            report("timeout", "Pass: one callback");
        }, 1000);
    } else {
        report("timeout", "Unavailable");
    }

    if (typeof window.setInterval === "function" && typeof window.clearInterval === "function") {
        var ticks = 0;
        report("interval", "Waiting for three callbacks");
        var intervalId = window.setInterval(function () {
            ticks += 1;
            if (ticks === 3) {
                window.clearInterval(intervalId);
                report("interval", "Pass: three callbacks");
            } else {
                report("interval", "Observed " + ticks + " of 3 callbacks");
            }
        }, 1000);
    } else {
        report("interval", "Unavailable");
    }

    if (typeof window.XMLHttpRequest === "undefined") {
        report("xhr", "Unavailable");
        return;
    }

    var request;
    var completed = false;

    try {
        request = new window.XMLHttpRequest();
        request.onreadystatechange = function () {
            if (completed || request.readyState !== 4) {
                return;
            }
            completed = true;
            if (request.status !== 200) {
                report("xhr", "Fail: HTTP status " + request.status);
            } else if (request.responseText.replace(/\s+$/, "") !== "kindle-diagnostics-ok") {
                report("xhr", "Fail: unexpected response");
            } else {
                report("xhr", "Pass: HTTP 200 with expected response");
            }
        };
        report("xhr", "Waiting for same-origin response");
        request.open("GET", "xhr-check.txt?" + loadTime.getTime(), true);
        request.send(null);

        if (hasTimeout) {
            window.setTimeout(function () {
                if (!completed) {
                    completed = true;
                    report("xhr", "Fail: no response within 8 seconds");
                    request.abort();
                }
            }, 8000);
        }
    } catch (error) {
        report("xhr", "Fail: could not make the request");
    }
}());
