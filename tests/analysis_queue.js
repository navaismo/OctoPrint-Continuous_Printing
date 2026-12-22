/* Exercise the view-model queue without a browser or an OctoPrint server. */
const fs = require('fs'), vm = require('vm'), assert = require('assert');
function observable(initial) {
    let value = initial, callbacks = [];
    function result(next) { if (arguments.length) { value = next; callbacks.forEach(f => f(value)); } return value; }
    result.subscribe = f => callbacks.push(f);
    return result;
}
function observableArray(initial) {
    const result = observable(initial);
    result.push = value => result(result().concat([value]));
    result.remove = value => result(result().filter(item => item !== value));
    return result;
}
const requests = [];
function request(payload) {
    const handlers = {};
    const task = {payload, done(f) { handlers.done = f; return this; }, fail(f) { handlers.fail = f; return this; },
                  always(f) { handlers.always = f; return this; },
                  resolve(value) { handlers.done(value); handlers.always(); },
                  reject() { handlers.fail({responseJSON: {error:'bad source'}}); handlers.always(); }};
    requests.push(task); return task;
}
const context = {ko: {observable, observableArray, pureComputed: f => f},
    OCTOPRINT_VIEWMODELS: [], OctoPrint: {postJson: (url, payload) => request(payload)},
    $: f => f(), document: {getElementById: () => null}, window: {},
    setTimeout, clearTimeout, console, Promise, Number, Math, JSON};
vm.runInNewContext(fs.readFileSync('octoprint_continuous_printing/static/js/continuous_printing.js', 'utf8'), context);
const Model = context.OCTOPRINT_VIEWMODELS[0].construct;
const model = new Model([{}]);
model.add({path:'one.gcode'}); model.add({path:'two.gcode'}); model.add({path:'three.gcode'});
assert.strictEqual(requests.length, 1);
assert.deepStrictEqual(Array.from(requests[0].payload.sources), ['one.gcode']);
model.move(0, 2);
assert.strictEqual(requests.length, 1, 'reordering must not start another analysis');
requests[0].resolve({sources:[{analysis_status:'ready', layers:1}]});
assert.strictEqual(requests.length, 2);
requests[1].reject();
assert.strictEqual(requests.length, 3);
requests[2].resolve({sources:[{analysis_status:'ready', layers:1}]});
assert.strictEqual(model.sources().filter(x => x.state() === 'ready').length, 2);
const failed = model.sources().find(x => x.state() === 'failed');
model.retry(failed);
assert.strictEqual(requests.length, 4);
assert.strictEqual(requests[3].payload.sources[0], failed.path);
requests[3].resolve({sources:[{analysis_status:'ready', layers:1}]});
assert(model.sources().every(x => x.state() === 'ready'));
console.log('Per-file analysis queue, reordering and retry: PASS');
