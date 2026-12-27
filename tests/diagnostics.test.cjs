const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function readPublic(name) {
    return fs.readFileSync(path.join(__dirname, "../public", name), "utf8");
}

const html = readPublic("diagnostics.html");
const script = readPublic("diagnostics.js");

function runDiagnostics({ status = 200, response = readPublic("xhr-check.txt"), hang = false } = {}) {
    const rows = new Map(
        Array.from(html.matchAll(/id="([^"]+-status)">([^<]+)/g), ([, id, label]) => [
            id, { firstChild: { nodeValue: label } }
        ])
    );
    const scheduled = new Map();
    let intervalCallback;
    let intervalCleared = false;
    let aborted = false;

    class XMLHttpRequest {
        open(method, url, asynchronous) {
            assert.equal(method, "GET");
            assert.match(url, /^xhr-check\.txt\?\d+$/);
            assert.equal(asynchronous, true);
        }

        send() {
            if (hang) return;
            this.readyState = 4;
            this.status = status;
            this.responseText = response;
            this.onreadystatechange();
        }

        abort() {
            aborted = true;
            this.readyState = 4;
            this.status = 0;
            this.onreadystatechange();
        }
    }

    vm.runInNewContext(script, {
        document: { getElementById: (id) => rows.get(id) },
        window: {
            XMLHttpRequest,
            setTimeout: (callback, delay) => scheduled.set(delay, callback),
            setInterval(callback, delay) {
                assert.equal(delay, 1000);
                intervalCallback = callback;
                return 1;
            },
            clearInterval(id) {
                assert.equal(id, 1);
                intervalCleared = true;
            }
        }
    });

    return {
        read: (id) => rows.get(id + "-status").firstChild.nodeValue,
        fireTimeout: (delay) => scheduled.get(delay)(),
        tick: () => intervalCallback(),
        get intervalCleared() { return intervalCleared; },
        get aborted() { return aborted; }
    };
}

test("the standalone page exposes the checks and the refresh test links back", () => {
    assert.match(html, /<script src="diagnostics\.js"><\/script>/);
    assert.match(html, /href="refresh-test\.html"/);
    assert.match(readPublic("refresh-test.html"), /http-equiv="refresh" content="5; url=diagnostics\.html"/);
});

test("the diagnostics report Date, finite timers and a valid response", () => {
    const page = runDiagnostics();
    assert.match(page.read("script"), /^Pass:/);
    assert.match(page.read("date"), /^Pass:/);
    assert.equal(page.read("timeout"), "Waiting for one callback");
    page.fireTimeout(1000);
    assert.equal(page.read("timeout"), "Pass: one callback");
    page.tick();
    assert.equal(page.read("interval"), "Observed 1 of 3 callbacks");
    page.tick();
    page.tick();
    assert.equal(page.read("interval"), "Pass: three callbacks");
    assert.equal(page.intervalCleared, true);
    assert.equal(page.read("xhr"), "Pass: HTTP 200 with expected response");
});

test("XHR distinguishes an HTTP error, an unexpected body and a timeout", () => {
    assert.equal(runDiagnostics({ status: 404 }).read("xhr"), "Fail: HTTP status 404");
    assert.equal(runDiagnostics({ response: "unexpected" }).read("xhr"), "Fail: unexpected response");
    const page = runDiagnostics({ hang: true });
    page.fireTimeout(8000);
    assert.equal(page.aborted, true);
    assert.equal(page.read("xhr"), "Fail: no response within 8 seconds");
});
