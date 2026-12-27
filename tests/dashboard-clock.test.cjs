const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../public/dashboard.js"), "utf8");

function mockClock(overrides) {
    let elapsed = 0;
    let timer;
    let reloads = 0;
    const attributes = {
        "data-clock-samples": "23:59|Saturday|AEDT (UTC+11);00:00|Sunday|AEDT (UTC+11);00:01|Sunday|AEDT (UTC+11)",
        "data-clock-elapsed-ms": "50000",
        "data-clock-interval-ms": "60000",
        "data-reload-ms": "900000",
        ...overrides
    };
    const elements = {
        "time-panel": { getAttribute: (name) => attributes[name] },
        "clock": { firstChild: { nodeValue: "23:59" } },
        "local-date": { firstChild: { nodeValue: "Saturday" } },
        "clock-zone": { firstChild: { nodeValue: "AEDT (UTC+11)" } }
    };
    vm.runInNewContext(script, {
        Date: class {
            getTime() { return elapsed; }
        },
        document: { getElementById: (id) => elements[id] },
        window: {
            setTimeout(fn, delay) { timer = { fn, delay }; },
            location: { reload() { reloads += 1; } }
        }
    });
    return {
        get nextDelay() { return timer.delay; },
        get time() { return elements.clock.firstChild.nodeValue; },
        get date() { return elements["local-date"].firstChild.nodeValue; },
        get zone() { return elements["clock-zone"].firstChild.nodeValue; },
        get reloads() { return reloads; },
        advance(ms) {
            elapsed += ms;
            timer.fn();
        }
    };
}

test("clock and date change on a minute boundary without a reload", () => {
    const browser = mockClock();
    assert.equal(browser.nextDelay, 10000);
    browser.advance(10000);
    assert.equal(browser.time, "00:00");
    assert.equal(browser.date, "Sunday");
    assert.equal(browser.nextDelay, 60000);
    assert.equal(browser.reloads, 0);
});

test("a delayed timer catches up and the page reloads at 15 minutes", () => {
    const browser = mockClock();
    browser.advance(73000);
    assert.equal(browser.time, "00:01");
    assert.equal(browser.date, "Sunday");
    browser.advance(826999);
    assert.equal(browser.reloads, 0);
    assert.equal(browser.nextDelay, 1);
    browser.advance(1);
    assert.equal(browser.reloads, 1);
});

test("configured clock and reload intervals are applied independently", () => {
    const browser = mockClock({
        "data-clock-samples": "23:58|Saturday|AEDT (UTC+11);00:00|Sunday|AEDT (UTC+11);00:02|Sunday|AEDT (UTC+11)",
        "data-clock-elapsed-ms": "110000",
        "data-clock-interval-ms": "120000",
        "data-reload-ms": "190000"
    });
    assert.equal(browser.nextDelay, 10000);
    browser.advance(10000);
    assert.equal(browser.time, "00:00");
    assert.equal(browser.nextDelay, 120000);
    browser.advance(120000);
    assert.equal(browser.time, "00:02");
    assert.equal(browser.nextDelay, 60000);
    browser.advance(60000);
    assert.equal(browser.reloads, 1);
});

test("a daylight-saving transition updates the clock and timezone together", () => {
    const browser = mockClock({
        "data-clock-samples": "02:59|Sunday|AEDT (UTC+11);02:00|Sunday|AEST (UTC+10)"
    });
    browser.advance(10000);
    assert.equal(browser.time, "02:00");
    assert.equal(browser.zone, "AEST (UTC+10)");
    assert.equal(browser.reloads, 0);
});
