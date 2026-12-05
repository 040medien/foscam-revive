// Tests the shipped page code with controlled network responses and timers.
// All credentials and CGI responses here are synthetic. No network is allowed.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const {test} = require('node:test');
const version = fs.readFileSync(__dirname + '/BUILD_VERSION', 'utf8').trim();
const html = fs.readFileSync(__dirname + '/build_modern/index.htm', 'utf8').replace('__BUILD_VERSION__', version);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const definitions = script.split('document.getElementById("refresh").onclick')[0];

class Clock {
  now = 0;
  serial = 0;
  tasks = new Map();
  set = (fn, delay) => {
    const id = ++this.serial;
    this.tasks.set(id, {fn, at: this.now + delay});
    return id;
  };
  clear = id => this.tasks.delete(id);
  advance(ms) {
    const end = this.now + ms;
    for (let i = 0; i < 1000; i++) {
      const next = [...this.tasks].sort((a, b) => a[1].at - b[1].at)[0];
      if (!next || next[1].at > end) { this.now = end; return; }
      this.now = next[1].at;
      this.tasks.delete(next[0]);
      next[1].fn();
    }
    throw Error('timer loop');
  }
}

function fixture() {
  const clock = new Clock();
  const nodes = [];
  const descendants = node => (node.children || []).flatMap(child => [child, ...descendants(child)]);
  const matches = (node, selector) => selector.startsWith('.')
    ? (node.className || '').split(' ').includes(selector.slice(1)) : node.tag === selector;
  function element(tag) {
    const listeners = new Map();
    const node = {
      nodeType: 1, tag, children: [], parentNode: null, dataset: {}, style: {},
      attrs: {}, textContent: '', className: '', assignments: [],
      classList: {toggle() {}},
      focus() { this.focused = true; },
      appendChild(child) { this.children.push(child); child.parentNode = this; return child; },
      setAttribute(key, value) {
        this.attrs[key] = value;
        if (key === 'id') this.id = value;
      },
      removeAttribute(key) { delete this.attrs[key]; },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, new Set());
        listeners.get(type).add(fn);
      },
      removeEventListener(type, fn) { listeners.get(type)?.delete(fn); },
      emit(type, event = {preventDefault() {}}) {
        let result;
        for (const fn of [...(listeners.get(type) || [])]) result = fn(event);
        if (typeof this['on' + type] === 'function') result = this['on' + type](event);
        return result;
      },
      listenerCount(type) { return listeners.get(type)?.size || 0; },
      querySelector(selector) { return descendants(this).find(n => matches(n, selector)) || null; },
      closest(selector) {
        for (let n = this; n; n = n.parentNode) if (matches(n, selector)) return n;
        return null;
      },
      remove() {
        if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(n => n !== this);
        this.parentNode = null;
      },
    };
    Object.defineProperty(node, 'src', {
      get() { return this.attrs.src; },
      set(value) { this.attrs.src = value; this.assignments.push(value); },
    });
    Object.defineProperty(node, 'innerHTML', {
      set() { for (const c of this.children) c.parentNode = null; this.children = []; },
    });
    if (tag === 'select') {
      Object.defineProperty(node, 'value', {
        get() { return this._value ?? this.children.find(n => n.selected)?.attrs.value ?? this.children[0]?.attrs.value ?? ''; },
        set(value) { this._value = value; },
      });
    }
    nodes.push(node);
    return node;
  }
  const body = element('body');
  const header = element('header'), app = element('div');
  app.className = 'app';
  body.appendChild(header);
  body.appendChild(app);
  const fixed = {};
  for (const id of ['main', 'nav', 'aliasPill', 'statText', 'ledAlarm', 'toast']) {
    const node = element('div');
    node.id = id;
    fixed[id] = node;
    (['main', 'nav'].includes(id) ? app : header).appendChild(node);
  }
  const documentEvents = element('document');
  const windowEvents = element('window');
  const replacements = [];
  const reloads = [];
  class TestDate extends Date { static now() { return clock.now; } }
  class TestFormData {
    entries = [];
    append(name, file, filename) { this.entries.push({name, file, filename}); }
  }
  const ctx = vm.createContext({
    AbortController, DOMException, console, Date: TestDate, FormData: TestFormData, confirm: () => true,
    setTimeout: clock.set, clearTimeout: clock.clear,
    localStorage: {removeItem() {}},
    location: {search: '', pathname: '/', hash: '', replace: url => replacements.push(url), reload: () => reloads.push(true)},
    history: {replaceState() {}},
    window: {
      addEventListener: (...args) => windowEvents.addEventListener(...args),
      removeEventListener: (...args) => windowEvents.removeEventListener(...args),
    },
    document: {
      body, createElement: element, createTextNode: text => ({nodeType: 3, textContent: text}),
      getElementById: id => descendants(body).find(n => n.id === id) || null,
      querySelector: selector => body.querySelector(selector),
      querySelectorAll: selector => descendants(body).filter(n => matches(n, selector.split(' ').at(-1))),
      addEventListener: (...args) => documentEvents.addEventListener(...args),
      removeEventListener: (...args) => documentEvents.removeEventListener(...args),
    },
    fetch: async url => {
      if (url.startsWith('get_misc.cgi')) return {ok:true, status:200, text:async () => 'var ptz_disable_preset=0;'};
      throw Error('unexpected network request');
    },
  });
  vm.runInContext(definitions, ctx);
  return {ctx, clock, nodes, fixed, element, header, app, replacements, reloads, documentEvents, windowEvents, run: code => vm.runInContext(code, ctx)};
}

function pendingFetch(requests) {
  return (url, options) => new Promise((resolve, reject) => {
    requests.push({url, options, resolve});
    options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), {once: true});
  });
}
const tick = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
const reply = text => ({ok: true, status: 200, text: async () => text});

test('CGI strings, numbers, multiple assignments and literal backslashes', () => {
  const f = fixture();
  const data = f.run(`parseVars(${JSON.stringify(String.raw`var alias='O\'Brien'; var path='C:\\cam\\new';
var log_text='first\nsecond\r\nthird; literal \\n';
var quotes="a\"b"; var unicode='caf\xE9 \u20ac \uD83D\uDE00';
var tab='a\tb'; var timezone=-3600; var value=1.25e2;
var empty=''; var last=0`)} )`);
  assert.equal(data.alias, "O'Brien");
  assert.equal(data.path, 'C:\\cam\\new');
  assert.equal(data.log_text, 'first\nsecond\r\nthird; literal \\n');
  assert.equal(data.quotes, 'a"b');
  assert.equal(data.unicode, 'café € 😀');
  assert.equal(data.tab, 'a\tb');
  assert.equal(data.timezone, -3600);
  assert.equal(data.value, 125);
  assert.equal(data.empty, '');
  assert.equal(data.last, 0);
});

test('malformed input and executable expressions fail without executing or exposing values', () => {
  const f = fixture();
  for (const text of [
    '', '<html>unauthorized</html>', "var pwd='sensitive", String.raw`var pwd='sensitive\xGG';`,
    String.raw`var pwd='sensitive\q';`, "var pwd='sensitive\n';", "var a=1; globalThis.executed=true;",
    "var a=(globalThis.executed=true);", "var a='x'+alert('sensitive');", "var n=1.2.3;",
  ]) {
    assert.throws(() => f.run(`parseVars(${JSON.stringify(text)})`), error => {
      assert.equal(error.message, 'Invalid camera response format');
      assert.ok(!error.message.includes('sensitive'));
      return true;
    });
  }
  assert.equal(f.ctx.executed, undefined);
  const values = f.run(`parseVars("var __proto__='safe'; var constructor='also safe';")`);
  assert.equal(Object.getPrototypeOf(values), null);
  assert.equal(values.__proto__, 'safe');
});

test('Wi-Fi scan arrays share the safe string decoder and enforce bounded indices', () => {
  const f = fixture();
  const text = String.raw`var ap_number=1;
var ap_ssid=new Array(); var ap_bssid=[]; var ap_security=new Array(1);
ap_ssid[0]='O\'Brien\\WiFi'; ap_bssid[0]='001122334455'; ap_security[0]=4;`;
  const scan = f.run(`parseScanResult(${JSON.stringify(text)})`);
  assert.equal(scan.count, 1);
  assert.equal(scan.ssid[0], "O'Brien\\WiFi");
  assert.equal(scan.security[0], 4);
  assert.equal(f.run('parseScanResult("").count'), 0);
  assert.throws(() => f.run('parseScanResult("var ap_ssid=new Array();ap_ssid[999999]=1;")'));
});

test('scope disposal cancels timers and waits', async () => {
  const f = fixture();
  f.ctx.events = [];
  f.run('globalThis.scope=new ResourceScope(); scope.timeout(()=>events.push("late"), 1000)');
  const waiting = f.run('scope.wait(700)');
  const rejected = assert.rejects(waiting, {name: 'AbortError'});
  f.run('scope.dispose()');
  await rejected;
  f.clock.advance(2000);
  assert.equal(f.ctx.events.length, 0);
  assert.equal(f.clock.tasks.size, 0);
  assert.equal(f.run('scope.cleanups.size'), 0);
});

test('navigation aborts old reads but lets an already sent command finish without retry', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = pendingFetch(requests);
  f.run('navigateTo("alias")');
  assert.equal(requests.length, 1);
  const read = requests[0];
  const command = f.run('fireGet("decoder_control.cgi", "command=0&onestep=1")');
  f.run('navigateTo("system")');
  assert.equal(read.options.signal.aborted, true);
  assert.equal(requests[1].options.signal.aborted, false);
  requests[1].resolve(reply('ok.'));
  assert.equal(await command, 'ok.');
  await tick();
  f.clock.advance(60000);
  assert.equal(requests.length, 2, 'commands must never be retried');
  assert.equal(f.clock.tasks.size, 0);
});

test('late reads cannot overwrite another view even if transport ignores abort', async () => {
  const f = fixture();
  let respond;
  f.ctx.fetch = () => new Promise(resolve => { respond = resolve; });
  f.run('navigateTo("alias")');
  f.run('navigateTo("system")');
  const nodeCount = f.nodes.length;
  respond(reply("var alias='late';"));
  await tick();
  assert.equal(f.nodes.length, nodeCount, 'stale view must not render fields');
});

test('timeouts cover pending fetch and response bodies, with no automatic command retry', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = pendingFetch(requests);
  const read = f.run('getVars("get_status.cgi")');
  const expired = assert.rejects(read, /Camera response timed out/);
  f.clock.advance(10000);
  await expired;
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(f.clock.tasks.size, 0);
  // Receiving headers does not end the deadline: stalled bodies must abort too.
  f.ctx.fetch = async (url, {signal}) => ({ok: true, text: () => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), {once: true});
  })});
  const body = f.run('getVars("get_status.cgi")');
  const bodyExpired = assert.rejects(body, /Camera response timed out/);
  await tick();
  f.clock.advance(10000);
  await bodyExpired;
  assert.equal(f.clock.tasks.size, 0);
  requests.length = 0;
  f.ctx.fetch = pendingFetch(requests);
  const command = f.run('fireGet("reboot.cgi")');
  const commandExpired = assert.rejects(command, /Check camera status before repeating/);
  f.clock.advance(30000);
  await commandExpired;
  f.clock.advance(60000);
  assert.equal(requests.length, 1);
  assert.equal(f.run('appScope.cleanups.size'), 0);
});

test('live stream has one retry timer, bounded retries, manual reconnect and navigation cleanup', async () => {
  const f = fixture();
  f.run('navigateTo("live")');
  await tick();
  const img = f.nodes.find(n => n.tag === 'img');
  const led = f.ctx.document.getElementById('ledStream');
  const reconnect = f.ctx.document.getElementById('reconnectStream');
  assert.equal(reconnect.hidden, true, 'no reconnect button on the normal initial connection');
  assert.equal(led.className, 'led warn');
  img.emit('error');
  assert.equal(reconnect.hidden, false);
  img.emit('error');
  assert.equal(f.clock.tasks.size, 2, 'one retry plus the resume watchdog; errors must not stack timers');
  assert.equal(img.attrs.src, undefined, 'src must be removed rather than set to an empty URL');
  for (const delay of [1500, 3000, 6000, 12000, 15000]) {
    f.clock.advance(delay);
    img.emit('error');
  }
  assert.equal(img.assignments.length, 6, 'initial connection plus five retries');
  assert.equal(f.clock.tasks.size, 1, 'only the resume watchdog remains');
  assert.equal(led.className, 'led err');
  reconnect.emit('click');
  assert.equal(img.assignments.length, 7);
  img.emit('error');
  f.run('navigateTo("system")');
  assert.equal(img.attrs.src, undefined);
  assert.equal(img.listenerCount('error'), 0);
  assert.equal(img.listenerCount('load'), 0);
  f.clock.advance(60000);
  assert.equal(img.assignments.length, 7, 'detached stream must never reconnect');
  assert.equal(f.clock.tasks.size, 0);
});

test('successful image load cancels an already scheduled retry', async () => {
  const f = fixture();
  f.run('navigateTo("live")');
  await tick();
  const img = f.nodes.find(n => n.tag === 'img');
  const led = f.ctx.document.getElementById('ledStream');
  const reconnect = f.ctx.document.getElementById('reconnectStream');
  img.emit('error');
  assert.equal(f.clock.tasks.size, 2);
  img.emit('load');
  assert.equal(led.className, 'led ok');
  assert.equal(led.title, 'Live video');
  assert.equal(led.attrs['aria-label'], 'Live video');
  assert.equal(reconnect.hidden, true);
  assert.equal(img.parentNode.children.some(n => n.tag === 'p' && n.attrs.role === 'status'), false, 'no visible live-status paragraph');
  assert.equal(f.clock.tasks.size, 1, 'successful load cancels the retry, keeping the resume watchdog');
  f.clock.advance(60000);
  assert.equal(img.assignments.length, 1);
});

test('hidden live video stops retrying and resumes with a visible reconnect button until loaded', async () => {
  const f = fixture();
  f.run('navigateTo("live")');
  await tick();
  const img = f.ctx.document.getElementById('stream');
  const led = f.ctx.document.getElementById('ledStream');
  const reconnect = f.ctx.document.getElementById('reconnectStream');
  img.emit('load');
  assert.equal(led.className, 'led ok');
  f.ctx.document.hidden = true;
  f.documentEvents.emit('visibilitychange');
  assert.equal(led.className, 'led warn');
  assert.equal(reconnect.hidden, false);
  assert.equal(img.attrs.src, undefined);
  img.emit('load');
  img.emit('error');
  f.clock.advance(60000);
  assert.equal(img.assignments.length, 1, 'hidden pages must not reconnect');
  assert.equal(led.className, 'led warn', 'late image events must not claim a paused stream is live');
  f.ctx.document.hidden = false;
  f.documentEvents.emit('visibilitychange');
  assert.equal(img.assignments.length, 2);
  assert.equal(led.className, 'led warn');
  assert.equal(reconnect.hidden, false);
  f.documentEvents.emit('visibilitychange');
  assert.equal(img.assignments.length, 2, 'duplicate visible events do not reconnect');
  img.emit('load');
  assert.equal(led.className, 'led ok');
  assert.equal(reconnect.hidden, true);
  f.run('navigateTo("system")');
  assert.equal(f.documentEvents.listenerCount('visibilitychange'), 0);
  assert.equal(f.documentEvents.listenerCount('resume'), 0);
  assert.equal(f.clock.tasks.size, 0);
});

test('sleep without image errors or visibility changes replaces the stream after a timer gap', async () => {
  const f = fixture();
  f.run('navigateTo("live")');
  await tick();
  const img = f.ctx.document.getElementById('stream');
  const led = f.ctx.document.getElementById('ledStream');
  const reconnect = f.ctx.document.getElementById('reconnectStream');
  img.emit('load');
  // Run a due browser callback after a wall-clock jump, as when a machine wakes.
  const [id, task] = [...f.clock.tasks][0];
  f.clock.tasks.delete(id);
  f.clock.now = 120000;
  task.fn();
  assert.equal(img.assignments.length, 2);
  assert.notEqual(img.assignments[0], img.assignments[1]);
  assert.equal(led.className, 'led warn');
  assert.equal(reconnect.hidden, false, 'manual recovery remains available even without a new load/error');
  f.clock.advance(10000);
  assert.equal(img.assignments.length, 2, 'regular watchdog ticks must not restart healthy or pending streams');
  reconnect.emit('click');
  assert.equal(img.assignments.length, 3);
  img.emit('load');
  assert.equal(led.className, 'led ok');
  f.run('stopResources()');
  f.documentEvents.emit('resume');
  f.documentEvents.emit('visibilitychange');
  f.clock.advance(60000);
  assert.equal(img.assignments.length, 3);
  assert.equal(f.clock.tasks.size, 0);
});

test('browser lifecycle resume refreshes the Image preview and cancels an old stream retry', async () => {
  const f = fixture();
  f.ctx.fetch = async () => reply('var brightness=128;var contrast=3;var resolution=32;var mode=0;var flip=0;');
  f.run('navigateTo("image")');
  await tick();
  const img = f.ctx.document.getElementById('stream');
  img.emit('error');
  f.documentEvents.emit('resume');
  assert.equal(img.assignments.length, 2);
  f.clock.advance(1500);
  assert.equal(img.assignments.length, 2, 'pre-sleep retry must be cancelled');
  assert.equal(f.ctx.document.getElementById('reconnectStream').hidden, false);
  f.run('stopResources()');
  assert.equal(f.clock.tasks.size, 0);
});

test('leaving Live during the diagonal delay prevents the second PTZ step', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = async (url, options) => {
    if (url.startsWith('get_misc.cgi')) return reply('var ptz_disable_preset=0;');
    requests.push({url, options});
    return reply('ok.');
  };
  f.run('navigateTo("live")');
  const diagonal = f.nodes.find(n => n.tag === 'button' && n.children.some(c => c.textContent === '↗'));
  const movement = diagonal.emit('click');
  await tick();
  assert.equal(requests.length, 1);
  f.run('navigateTo("system")');
  await movement;
  f.clock.advance(5000);
  assert.equal(requests.length, 1);
});

async function ptzEditor() {
  const f = fixture(), commands = [];
  f.ctx.fetch = async url => {
    if (url.startsWith('get_misc.cgi')) return reply('var ptz_disable_preset=0;');
    assert.ok(url.startsWith('decoder_control.cgi'));
    commands.push(new URLSearchParams(url.split('?')[1]));
    return reply('ok.');
  };
  f.run('navigateTo("live")');
  await tick(); await tick();
  const button = label => f.nodes.find(n => n.tag === 'button' && n.children.some(c => c.textContent === label));
  return {f, commands, button};
}
const pointer = (pointerId = 1, extra = {}) => ({pointerId, button:0, isPrimary:true, preventDefault() {}, ...extra});

test('holding a PTZ arrow repeats bounded steps and release adds no click or queued movement', async () => {
  const {f, commands, button} = await ptzEditor();
  const up = button('↑');
  const holding = up.emit('pointerdown', pointer());
  await tick(); await tick();
  assert.equal(commands.length, 1);
  assert.equal(up.attrs['aria-pressed'], 'true');
  for (let i = 0; i < 2; i++) { f.clock.advance(700); await tick(); await tick(); }
  assert.equal(commands.length, 3);
  assert.ok(commands.every(q => q.get('command') === '0' && q.get('onestep') === '1'));
  up.emit('pointerup', pointer());
  await holding;
  up.emit('click', {detail:1});
  assert.equal(up.attrs['aria-pressed'], 'false');
  f.clock.advance(3000);
  await tick(); await tick();
  assert.equal(commands.length, 3);
  f.run('stopResources()');
  assert.equal(f.clock.tasks.size, 0);
});

test('a short touch sends one step and keyboard activation and center still work', async () => {
  const {f, commands, button} = await ptzEditor();
  const right = button('→');
  const holding = right.emit('pointerdown', pointer());
  right.emit('pointerup', pointer());
  await holding;
  right.emit('click', {detail:1});
  assert.equal(commands.length, 1);
  await right.emit('click', {detail:0});
  await button('⊙').emit('click', {detail:1});
  assert.deepEqual(commands.map(q => q.get('command')), ['4','4','25']);
  assert.equal(commands[2].has('onestep'), false);
  f.run('stopResources()');
});

test('interrupted touch, lost capture, blur, hidden page, freeze and navigation cancel held PTZ', async () => {
  for (const reason of ['pointercancel','lostpointercapture','blur','hidden','freeze','navigation']) {
    const {f, commands, button} = await ptzEditor();
    const up = button('↑');
    const holding = up.emit('pointerdown', pointer());
    await tick(); await tick();
    if (reason === 'blur') f.windowEvents.emit('blur');
    else if (reason === 'hidden') {
      f.ctx.document.hidden = true;
      f.documentEvents.emit('visibilitychange');
    } else if (reason === 'freeze') f.documentEvents.emit('freeze');
    else if (reason === 'navigation') f.run('navigateTo("system")');
    else up.emit(reason, pointer());
    await holding;
    f.clock.advance(3000);
    await tick(); await tick();
    assert.equal(commands.length, 1, reason);
    assert.equal(up.attrs['aria-pressed'], 'false', reason);
    f.run('stopResources()');
    assert.equal(f.clock.tasks.size, 0, reason);
    for (const event of ['pointerup','pointercancel','visibilitychange','freeze'])
      assert.equal(f.documentEvents.listenerCount(event), 0, event);
    assert.equal(f.windowEvents.listenerCount('blur'), 0);
  }
});

test('PTZ ignores other pointers and non-primary buttons while a gesture is held', async () => {
  const {f, commands, button} = await ptzEditor();
  await button('↓').emit('pointerdown', pointer(2, {button:2}));
  await button('↓').emit('pointerdown', pointer(2, {isPrimary:false}));
  assert.equal(commands.length, 0);
  const holding = button('↑').emit('pointerdown', pointer());
  await tick(); await tick();
  await button('↓').emit('pointerdown', pointer(2));
  f.documentEvents.emit('pointerup', pointer(2));
  f.clock.advance(700);
  await tick(); await tick();
  assert.equal(commands.length, 2);
  assert.ok(commands.every(q => q.get('command') === '0'));
  f.documentEvents.emit('pointerup', pointer());
  await holding;
  f.run('stopResources()');
});

test('diagonal hold serializes axes and release cancels the unsent axis', async () => {
  const {f, commands, button} = await ptzEditor();
  const holding = button('↗').emit('pointerdown', pointer());
  await tick(); await tick();
  f.clock.advance(700); await tick(); await tick();
  assert.deepEqual(commands.map(q => q.get('command')), ['0','4']);
  f.clock.advance(700); await tick(); await tick();
  assert.deepEqual(commands.map(q => q.get('command')), ['0','4','0']);
  button('↗').emit('pointerup', pointer());
  await holding;
  f.clock.advance(3000); await tick(); await tick();
  assert.equal(commands.length, 3);
  f.run('stopResources()');
});

test('held PTZ never overlaps slow requests or resumes after a missed sleep event', async () => {
  const {f, button} = await ptzEditor();
  const requests = [];
  f.ctx.fetch = pendingFetch(requests);
  const holding = button('↑').emit('pointerdown', pointer());
  await tick(); await tick();
  f.clock.advance(5000); await tick(); await tick();
  assert.equal(requests.length, 1);
  requests[0].resolve(reply('ok.'));
  await holding;
  assert.equal(button('↑').attrs['aria-pressed'], 'false');
  f.clock.advance(3000); await tick(); await tick();
  assert.equal(requests.length, 1);
  f.run('stopResources()');
});

test('release during a pending PTZ command prevents any follow-up even after it succeeds', async () => {
  const {f, button} = await ptzEditor();
  const requests = [];
  f.ctx.fetch = pendingFetch(requests);
  const holding = button('↗').emit('pointerdown', pointer());
  await tick(); await tick();
  button('↗').emit('pointerup', pointer());
  requests[0].resolve(reply('ok.'));
  await holding;
  f.clock.advance(3000); await tick(); await tick();
  assert.equal(requests.length, 1);
  f.run('stopResources()');
});

test('Image preview reuses a single stream and closes it when changing pages', async () => {
  const f = fixture();
  f.ctx.fetch = async url => reply(url.startsWith('get_camera_params.cgi')
    ? 'var brightness=128;var contrast=3;var resolution=32;var mode=0;var flip=0;'
    : 'var ptz_disable_preset=0;');
  f.run('navigateTo("image")');
  await tick();
  const first = f.ctx.document.getElementById('stream');
  assert.ok(first.src.startsWith('videostream.cgi?'));
  assert.equal(f.ctx.document.querySelectorAll('img').length, 1);
  assert.ok(f.ctx.document.getElementById('field_brightness'));
  f.run('navigateTo("live")');
  await tick();
  assert.equal(first.attrs.src, undefined);
  assert.equal(first.listenerCount('error'), 0);
  assert.equal(f.ctx.document.querySelectorAll('img').length, 1);
  f.run('stopResources()');
});

test('Image Save serializes camera writes and blocks double submission', async () => {
  const f = fixture(), commands = [];
  f.ctx.fetch = (url, options) => url.startsWith('get_camera_params.cgi')
    ? Promise.resolve(reply('var brightness=128;var contrast=3;var resolution=32;var mode=0;var flip=0;'))
    : pendingFetch(commands)(url, options);
  f.run('navigateTo("image")');
  await tick();
  const save = f.ctx.document.getElementById('form-image').closest('.card').querySelector('.actions').querySelector('button');
  const saving = save.emit('click');
  assert.equal(save.disabled, true);
  await save.emit('click');
  assert.equal(commands.length, 1);
  for (let i = 0; i < 5; i++) {
    assert.equal(commands.length, i + 1, 'only one image command in flight');
    commands[i].resolve(reply('ok.'));
    await tick();
  }
  await saving;
  assert.equal(save.disabled, false);
  assert.deepEqual(commands.map(c => Number(new URLSearchParams(c.url.split('?')[1]).get('param'))), [1, 2, 0, 3, 5]);
  f.run('stopResources()');
});

test('service-account setters separate camera authentication from external user/password', () => {
  const f = fixture();
  f.run('setAuth("camera user", "camera&secret")');
  for (const endpoint of ['set_ddns.cgi', 'set_mail.cgi', 'set_ftp.cgi']) {
    const url = f.run(`cgi(${JSON.stringify(endpoint)}, "user=service%26user&pwd=service%2Bsecret")`);
    const query = new URLSearchParams(url.split('?')[1]);
    assert.deepEqual(query.getAll('user'), ['service&user']);
    assert.deepEqual(query.getAll('pwd'), ['service+secret']);
    assert.equal(query.get('cam_user'), 'camera user');
    assert.equal(query.get('cam_pwd'), 'camera&secret');
  }
  const normal = new URLSearchParams(f.run('cgi("get_status.cgi")').split('?')[1]);
  assert.equal(normal.get('user'), 'camera user');
  assert.equal(normal.get('pwd'), 'camera&secret');
  assert.equal(normal.has('cam_pwd'), false);
});

test('commands require an actual ok response and expose only the recognized illegal-params error', async () => {
  const f = fixture();
  f.ctx.fetch = async () => reply('error: illegal params');
  await assert.rejects(f.run('fireGet("set_ddns.cgi")'), /set_ddns.cgi: illegal params/);
  f.ctx.fetch = async () => reply('not ok. synthetic-secret');
  await assert.rejects(f.run('fireGet("set_ddns.cgi")'), error => {
    assert.equal(error.message, 'set_ddns.cgi: command not acknowledged');
    assert.ok(!error.message.includes('synthetic-secret'));
    return true;
  });
});

async function notificationEditor(section) {
  const f = fixture(), writes = [];
  f.run('setAuth("camera-user", "synthetic-camera")');
  f.ctx.fetch = async url => {
    if (url.startsWith('get_params.cgi')) return reply(
      "var mail_svr='smtp.example.invalid';var mail_port=587;var mail_tls=2;" +
      "var mail_user='smtp-user';var mail_pwd='synthetic-smtp';var mail_inet_ip=1;" +
      "var mail_sender='from@example.invalid';var mail_receiver1='to@example.invalid';" +
      "var ftp_svr='ftp.example.invalid';var ftp_port=21;var ftp_user='ftp-user';" +
      "var ftp_pwd='synthetic-ftp';var ftp_dir='/camera';var ftp_mode=1;var ftp_upload_interval=60;");
    assert.ok(url.startsWith('set_' + section + '.cgi'), 'must not change alarm settings');
    writes.push(new URLSearchParams(url.split('?')[1]));
    return reply('ok.');
  };
  f.run('navigateTo(' + JSON.stringify(section) + ')');
  await tick();
  return {f, writes, save: () => f.run('customSavers.' + section + 'Save(SECTIONS.find(s => s.id === ' + JSON.stringify(section) + '))')};
}

test('SMTP uses the OEM tls and mail_inet_ip fields and separate camera credentials', async () => {
  const {f, writes, save} = await notificationEditor('mail');
  await save();
  assert.equal(writes.length, 1);
  const q = writes[0];
  assert.deepEqual([...q.keys()].sort(), ['cam_user','cam_pwd','svr','port','tls','mail_inet_ip','user','pwd','sender','receiver1','receiver2','receiver3','receiver4'].sort());
  assert.equal(q.get('tls'), '2');
  assert.equal(q.get('mail_inet_ip'), '1');
  assert.equal(q.get('cam_pwd'), 'synthetic-camera');
  assert.equal(q.get('pwd'), 'synthetic-smtp');
  assert.equal(q.get('receiver1'), 'to@example.invalid');
  f.run('stopResources()');
});

test('SMTP without authentication sends empty service credentials', async () => {
  const {f, writes, save} = await notificationEditor('mail');
  const auth = f.ctx.document.getElementById('field_auth');
  auth.checked = false;
  auth.emit('change');
  await save();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].get('user'), '');
  assert.equal(writes[0].get('pwd'), '');
  assert.equal(f.ctx.document.getElementById('field_pwd').closest('.row').style.display, 'none');
  f.run('stopResources()');
});

test('active authenticated SMTP and named FTP still reject a missing service password', async () => {
  for (const section of ['mail', 'ftp']) {
    const {f, writes, save} = await notificationEditor(section);
    f.ctx.document.getElementById('field_pwd').value = '';
    await save();
    assert.equal(writes.length, 0);
    f.run('stopResources()');
  }
});

test('Clear settings is local until Save and sends complete empty mail/FTP blocks without touching alarms', async () => {
  for (const section of ['mail', 'ftp']) {
    const {f, writes, save} = await notificationEditor(section);
    const clear = f.nodes.find(n => n.tag === 'button' && n.children.some(c => c.textContent === '⌫ Clear settings'));
    clear.emit('click');
    assert.equal(writes.length, 0);
    await save();
    assert.equal(writes.length, 1);
    const q = writes[0];
    for (const key of ['svr', 'user', 'pwd']) assert.equal(q.get(key), '');
    assert.equal(q.get('port'), section === 'mail' ? '25' : '21');
    if (section === 'mail') {
      for (const key of ['sender','receiver1','receiver2','receiver3','receiver4']) assert.equal(q.get(key), '');
      assert.equal(q.get('tls'), '0');
      assert.equal(q.get('mail_inet_ip'), '0');
    } else {
      assert.equal(q.get('dir'), '');
      assert.equal(q.get('upload_interval'), '0');
      assert.equal(q.get('filename'), '');
      assert.equal(q.get('numberoffiles'), '0');
    }
    f.run('stopResources()');
  }
});

test('saving only an empty FTP host also normalizes stale credentials and periodic uploads', async () => {
  const {f, writes, save} = await notificationEditor('ftp');
  f.ctx.document.getElementById('field_svr').value = '  ';
  f.ctx.document.getElementById('field_pwd').value = '';
  await save();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].get('user'), '');
  assert.equal(writes[0].get('upload_interval'), '0');
  f.run('stopResources()');
});

async function ddnsEditor(service = 2, factoryPassword = 'synthetic-factory') {
  const f = fixture(), writes = [];
  f.run('setAuth("camera-user", "synthetic-camera")');
  f.ctx.fetch = async (url, options) => {
    if (url.startsWith('get_params.cgi')) return reply(
      "var ddns_service=" + service + ";var ddns_user='service-user';var ddns_pwd='synthetic-service';" +
      "var ddns_host='cam.example.invalid';var ddns_proxy_svr='proxy.example.invalid';var ddns_proxy_port=80;");
    if (url.startsWith('get_factory_ddns.cgi')) return reply(
      "var factory_ddns_user='factory-user';var factory_ddns_pwd='" + factoryPassword + "';" +
      "var factory_ddns_host='factory.example.invalid';var factory_ddns_proxy_svr='factory-proxy.example.invalid';");
    assert.ok(url.startsWith('set_ddns.cgi'));
    writes.push(new URLSearchParams(url.split('?')[1]));
    return reply('ok.');
  };
  f.run('navigateTo("ddns")');
  await tick();
  return {f, writes, save: () => f.run('customSavers.ddnsSave(SECTIONS.find(s => s.id === "ddns"))')};
}

test('DDNS sends the complete OEM parameter set with camera and provider credentials kept separate', async () => {
  const {f, writes, save} = await ddnsEditor();
  await save();
  assert.equal(writes.length, 1);
  const query = writes[0];
  assert.deepEqual([...query.keys()].sort(), ['cam_user', 'cam_pwd', 'service', 'user', 'pwd', 'host', 'proxy_svr', 'proxy_port'].sort());
  assert.equal(query.get('cam_user'), 'camera-user');
  assert.equal(query.get('pwd'), 'synthetic-service');
  assert.equal(query.get('host'), 'cam.example.invalid');
  assert.equal(query.get('proxy_svr'), 'proxy.example.invalid');
  assert.equal(query.get('proxy_port'), '80');
  f.run('stopResources()');
});

test('DDNS None requires no provider password and clears all provider parameters', async () => {
  const {f, writes, save} = await ddnsEditor(0);
  f.ctx.document.getElementById('field_pwd').value = '';
  await save();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].get('service'), '0');
  for (const key of ['user', 'pwd', 'host', 'proxy_svr']) assert.equal(writes[0].get(key), '');
  assert.equal(writes[0].get('proxy_port'), '0');
  f.run('stopResources()');
});

test('DDNS providers without a proxy normalize hidden proxy fields like the stock UI', async () => {
  const {f, writes, save} = await ddnsEditor(17);
  await save();
  assert.equal(writes[0].get('proxy_svr'), '');
  assert.equal(writes[0].get('proxy_port'), '0');
  f.run('stopResources()');
});

test('factory DDNS uses provisioned fields and refuses unavailable factory credentials', async () => {
  for (const password of ['synthetic-factory', '']) {
    const {f, writes, save} = await ddnsEditor(18, password);
    await save();
    assert.equal(writes.length, password ? 1 : 0);
    if (password) {
      assert.equal(writes[0].get('user'), 'factory-user');
      assert.equal(writes[0].get('pwd'), password);
      assert.equal(writes[0].get('host'), 'factory.example.invalid');
      assert.equal(writes[0].get('proxy_port'), '0');
    }
    f.run('stopResources()');
  }
});

test('missing DDNS hostname or invalid proxy port never sends a settings command', async () => {
  for (const [field, value] of [['host', ''], ['proxy_port', '65536']]) {
    const {f, writes, save} = await ddnsEditor();
    f.ctx.document.getElementById('field_' + field).value = value;
    await save();
    assert.equal(writes.length, 0);
    f.run('stopResources()');
  }
});

test('unsupported configured DDNS service is preserved until an explicit supported choice is made', async () => {
  const {f, writes, save} = await ddnsEditor(99);
  assert.equal(f.ctx.document.getElementById('field_service').value, '99');
  await save();
  assert.equal(writes.length, 0, 'do not silently replace an unknown service with None');
  f.run('stopResources()');
});

test('disabled camera presets are explained and no misleading set/go commands are sent', async () => {
  const f = fixture(), commands = [];
  f.ctx.fetch = async url => {
    if (url.startsWith('get_misc.cgi')) return reply('var ptz_disable_preset=1;');
    commands.push(url);
    return reply('ok.');
  };
  f.run('navigateTo("live")');
  await tick();
  for (let i = 1; i <= 16; i++) {
    assert.equal(f.ctx.document.getElementById('presetGo' + i).disabled, true);
    assert.equal(f.ctx.document.getElementById('presetSet' + i).disabled, true);
  }
  const status = f.ctx.document.getElementById('presetStatus');
  assert.equal(status.hidden, false);
  assert.match(status.textContent, /turn off Disable presets, save and reboot/);
  await f.ctx.document.getElementById('presetSet1').emit('click');
  await f.ctx.document.getElementById('presetGo1').emit('click');
  assert.equal(commands.length, 0);
});

test('enabled presets keep the OEM set/go mapping for all 16 positions', async () => {
  const f = fixture(), commands = [];
  f.ctx.fetch = async url => {
    if (url.startsWith('get_misc.cgi')) return reply('var ptz_disable_preset=0;');
    commands.push(Number(new URLSearchParams(url.split('?')[1]).get('command')));
    return reply('ok.');
  };
  f.run('navigateTo("live")');
  await tick();
  assert.equal(f.ctx.document.getElementById('presetStatus').hidden, true);
  for (let i = 1; i <= 16; i++) {
    const set = f.ctx.document.getElementById('presetSet' + i);
    const go = f.ctx.document.getElementById('presetGo' + i);
    assert.equal(set.disabled, false);
    await set.emit('click');
    await go.emit('click');
  }
  assert.deepEqual(commands, Array.from({length:32}, (_, i) => 30 + i));
});

test('preset availability is rechecked before a command after settings change elsewhere', async () => {
  const f = fixture(), commands = [];
  let disabled = 0;
  f.ctx.fetch = async url => {
    if (url.startsWith('get_misc.cgi')) return reply('var ptz_disable_preset=' + disabled + ';');
    commands.push(url);
    return reply('ok.');
  };
  f.run('navigateTo("live")');
  await tick();
  disabled = 1;
  await f.ctx.document.getElementById('presetGo1').emit('click');
  assert.equal(commands.length, 0);
  assert.equal(f.ctx.document.getElementById('presetGo1').disabled, true);
  assert.equal(f.ctx.document.getElementById('presetStatus').hidden, false);
});

test('leaving Wi-Fi stops scan polling without repeating the scan command', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = async (url, options) => {
    requests.push({url, options});
    if (url.startsWith('get_params.cgi')) return reply("var wifi_enable=1;var wifi_ssid='Test';var wifi_encrypt=4;");
    if (url.startsWith('wifi_scan.cgi')) return reply('ok.');
    if (url.startsWith('get_wifi_scan_result.cgi')) return reply('var ap_number=0;');
    throw Error('unexpected endpoint');
  };
  f.run('navigateTo("wifi")');
  await tick();
  const scan = f.nodes.find(n => n.tag === 'button' && n.children.some(c => c.textContent === 'Scan Wi-Fi'));
  const scanning = scan.emit('click');
  await tick();
  f.clock.advance(5000);
  await tick();
  assert.equal(requests.filter(r => r.url.startsWith('get_wifi_scan_result.cgi')).length, 1);
  f.run('navigateTo("system")');
  await scanning;
  f.clock.advance(60000);
  assert.equal(requests.filter(r => r.url.startsWith('get_wifi_scan_result.cgi')).length, 1);
  assert.equal(requests.filter(r => r.url.startsWith('wifi_scan.cgi')).length, 1);
  assert.equal(f.clock.tasks.size, 0);
});

test('leaving the clock view clears its ticking timer', async () => {
  const f = fixture();
  f.ctx.fetch = async url => reply(url.startsWith('get_status.cgi')
    ? 'var now=1795287600;var tz=-3600;' : 'var daylight_saving_time=0;');
  f.run('navigateTo("time")');
  await tick();
  // timeNow performs two sequential reads after the schema's initial read.
  await tick();
  assert.equal(f.clock.tasks.size, 1);
  f.run('navigateTo("system")');
  f.clock.advance(60000);
  assert.equal(f.clock.tasks.size, 0);
});

test('header polling does not overlap and shutdown aborts its pending read', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = pendingFetch(requests);
  f.run('setAuth("test", "synthetic"); globalThis.poll=pollHeader()');
  f.run('refreshHeader()');
  assert.equal(requests.length, 1);
  requests[0].resolve(reply("var alias='Test';var app_ver='2.4.10.13';var sys_ver='11.37.2.65';var wifi_status=0;var alarm_status=0;"));
  await f.ctx.poll;
  assert.equal(f.ctx.document.title, 'Test · Foscam revive');
  f.clock.advance(15000);
  assert.equal(requests.length, 2);
  f.run('stopResources()');
  await tick();
  assert.equal(requests[1].options.signal.aborted, true);
  assert.equal(f.clock.tasks.size, 0);
});

test('hour-level alarm behavior is preserved and its document listener is removed', () => {
  const f = fixture();
  f.ctx.host = f.element('div');
  const collect = f.run('globalThis.scope=new ResourceScope();renderScheduleEditor(host, {alarm_schedule_mon_0:1}, "alarm_schedule", scope)');
  assert.equal(collect().schedule_mon_0, 15, 'hour cells still expand to four quarters');
  assert.equal(f.documentEvents.listenerCount('pointerup'), 1);
  f.run('scope.dispose()');
  assert.equal(f.documentEvents.listenerCount('pointerup'), 0);
  assert.ok(html.indexOf('"Config restore"') < html.indexOf('"Web-UI upgrade"'), 'preserve owner section ordering');
});

async function userEditor() {
  const f = fixture(), writes = [];
  f.ctx.fetch = async url => {
    if (url.startsWith('get_params.cgi')) return reply(
      "var user1_name='owner';var user1_pwd='synthetic-owner';var user1_pri=2;" +
      "var user2_name='second';var user2_pwd='synthetic-second';var user2_pri=2;");
    assert.ok(url.startsWith('set_users.cgi'));
    writes.push(new URLSearchParams(url.split('?')[1]));
    return reply('ok.');
  };
  f.run('navigateTo("users")');
  await tick();
  return {f, writes};
}

test('delete-user button clears only its row and requires Save users to send deletion', async () => {
  const {f, writes} = await userEditor();
  const card = f.ctx.document.getElementById('users-wrap').closest('.card');
  assert.equal(card.children[0].tag, 'h3');
  assert.match(card.children[1].children[0].textContent, /^Delete clears a row locally/);
  assert.equal(card.children[2].id, 'users-wrap');
  const button = f.nodes.find(n => n.attrs['aria-label'] === 'Delete user 2');
  assert.equal(button.attrs.title, 'Delete user');
  assert.equal(button.children[0].textContent, '⌫');
  button.emit('click');
  assert.equal(f.ctx.document.getElementById('u_user2').value, '');
  assert.equal(f.ctx.document.getElementById('u_pwd2').value, '');
  assert.equal(f.ctx.document.getElementById('u_pri2').value, '0');
  assert.equal(f.ctx.document.getElementById('u_user1').value, 'owner');
  assert.equal(writes.length, 0, 'clearing a row is local only');
  f.run('customSavers.usersSave()');
  await tick();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].get('user2'), '');
  assert.equal(writes[0].get('pwd2'), '');
  assert.equal(writes[0].get('pri2'), '0');
  assert.equal(writes[0].get('pri1'), '2');
});

test('manually clearing a username also drops its old password and privileges from the saved payload', async () => {
  const {f, writes} = await userEditor();
  f.ctx.document.getElementById('u_user2').value = '';
  f.run('customSavers.usersSave()');
  await tick();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].get('pwd2'), '');
  assert.equal(writes[0].get('pri2'), '0');
  assert.equal(f.ctx.document.getElementById('u_pwd2').value, '');
});

test('delete buttons cannot bypass the last-administrator save guard', async () => {
  const {f, writes} = await userEditor();
  for (const number of [1, 2]) {
    f.nodes.find(n => n.attrs['aria-label'] === 'Delete user ' + number).emit('click');
  }
  f.run('customSavers.usersSave()');
  await tick();
  assert.equal(writes.length, 0);
  assert.match(f.fixed.toast.textContent, /at least one named Administrator/);
});

function uploadFile(corrupt = false) {
  const name = Buffer.from('/index.htm');
  const content = Buffer.from('<html>synthetic fixture</html>');
  const entry = Buffer.alloc(4 + name.length + 1 + 4 + content.length);
  entry.writeUInt32LE(name.length, 0);
  name.copy(entry, 4);
  entry[4 + name.length] = 1;
  entry.writeUInt32LE(content.length, 5 + name.length);
  content.copy(entry, 9 + name.length);
  const body = Buffer.concat([Buffer.from([2, 4, 10, 13]), entry]);
  const data = Buffer.alloc(12 + body.length);
  data.set([0xbd, 0x9a, 0x0c, 0x44]);
  data.writeUInt32LE(body.reduce((sum, b) => sum + b, 0) + Number(corrupt), 4);
  data.writeUInt32LE(data.length, 8);
  body.copy(data, 12);
  return {name: 'fixture.bin', arrayBuffer: async () => Uint8Array.from(data).buffer};
}

function prepareUpload(f, file = uploadFile()) {
  f.run('navigateTo("system")');
  const card = f.nodes.find(n => n.className === 'card warning-zone');
  assert.ok(card, 'upload card must be orange warning-zone');
  const form = card.querySelector('form');
  assert.equal(form.attrs.action, undefined, 'no authenticated native form action');
  form.querySelector('input').files = [file];
  return {form, button: form.querySelector('button')};
}

function assertCleanReload(f) {
  assert.equal(f.reloads.length, 1, 'explicit document reload, even for the same URL/hash');
  assert.deepEqual(f.replacements, [], 'no cache-busting query or hash-only replacement');
}

test('countdown starts only after a slow upload is accepted, followed by a real document reload', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = pendingFetch(requests);
  f.run('setAuth("test", "synthetic");');
  const {form, button} = prepareUpload(f);
  let prevented = false;
  const uploading = form.emit('submit', {preventDefault() { prevented = true; }});
  await tick();
  assert.equal(prevented, true);
  assert.equal(requests.length, 1);
  assert.ok(requests[0].url.startsWith('upgrade_htmls.cgi?'));
  assert.equal(requests[0].options.method, 'POST');
  assert.equal(requests[0].options.redirect, 'error');
  assert.equal(requests[0].options.body.entries.length, 1);
  assert.equal(requests[0].options.body.entries[0].name, 'file');
  assert.equal(button.disabled, true);
  assert.equal(f.header.inert, true);
  assert.equal(f.app.inert, true);
  await form.emit('submit');
  await f.run('refreshHeader()');
  assert.equal(requests.length, 1, 'neither duplicate upload nor header read during update');
  assert.deepEqual(f.replacements, []);
  const timer = f.nodes.find(n => n.className === 'update-countdown');
  assert.equal(timer.hidden, true);
  f.clock.advance(175000);
  assert.equal(timer.textContent, '', 'upload time must not consume the three-minute wait');
  assert.equal(requests.length, 1, 'no availability probes before the wait');
  requests[0].resolve(reply('ok.'));
  await uploading;
  assert.equal(timer.hidden, false);
  assert.equal(timer.textContent, 'Reload in 3:00');
  f.clock.advance(179000);
  assert.equal(timer.textContent, 'Reload in 0:01');
  assert.deepEqual(f.replacements, []);
  f.clock.advance(1000);
  assert.equal(requests.length, 2, 'read-only availability probe after the safety wait');
  assert.equal(requests[1].options.method, undefined);
  assert.equal(requests[1].url, '/');
  assert.ok(!requests[1].url.includes('pwd='));
  requests[1].resolve(reply('<html><body>Camera UI</body></html>'));
  await tick();
  assertCleanReload(f);
  assert.equal(requests.filter(r => r.options.method === 'POST').length, 1);
  assert.equal(f.clock.tasks.size, 0);
});

test('invalid local Web UI checksum is rejected before any camera request', async () => {
  const f = fixture();
  const {form, button} = prepareUpload(f, uploadFile(true));
  await form.emit('submit');
  assert.equal(f.run('webUiUpdateBusy'), false);
  assert.equal(button.disabled, false);
  assert.equal(Boolean(f.app.inert), false);
  assert.equal(f.fixed.main.querySelector('form').attrs.action.includes('restore_params.cgi'), true);
  assert.equal(f.clock.tasks.size, 0);
  assert.deepEqual(f.replacements, []);
  assert.ok(f.nodes.some(n => n.textContent.includes('checksum is invalid')));
});

test('explicit camera checksum/auth rejection releases controls without a reload', async () => {
  for (const response of [reply('error: error checksum'), {ok: false, status: 401}]) {
    const f = fixture();
    f.ctx.fetch = async () => response;
    const {form, button} = prepareUpload(f);
    await form.emit('submit');
    assert.equal(f.run('webUiUpdateBusy'), false);
    assert.equal(button.disabled, false);
    assert.equal(Boolean(f.app.inert), false);
    f.clock.advance(180000);
    assert.deepEqual(f.replacements, []);
    assert.equal(f.clock.tasks.size, 0);
  }
});

test('lost or unexpected upload response never exposes server data or retries the upload', async () => {
  for (const fail of [true, false]) {
    const f = fixture();
    let calls = 0;
    f.ctx.fetch = async (url, options) => {
      if (options.method !== 'POST') return reply('<html>Camera UI</html>');
      calls++;
      if (fail) throw Error('URL containing synthetic-secret');
      return reply('unexpected response containing synthetic-secret');
    };
    const {form, button} = prepareUpload(f);
    await form.emit('submit');
    assert.equal(button.disabled, true);
    assert.equal(f.run('webUiUpdateBusy'), true);
    assert.equal(f.nodes.find(n => n.className === 'update-countdown').hidden, true, 'no acceptance countdown for an unconfirmed upload');
    assert.ok(f.nodes.every(n => !n.textContent.includes('synthetic-secret')));
    f.clock.advance(180000);
    await tick();
    assertCleanReload(f);
    assert.equal(calls, 1);
  }
});

test('stalled POST has its own five-minute deadline, followed by an unconfirmed-upload safety wait', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = pendingFetch(requests);
  const {form} = prepareUpload(f);
  const uploading = form.emit('submit');
  await tick();
  f.clock.advance(180000);
  assert.equal(requests[0].options.signal.aborted, false);
  assert.equal(f.nodes.find(n => n.className === 'update-countdown').hidden, true);
  f.clock.advance(120000);
  await uploading;
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(requests.length, 1);
  assert.deepEqual(f.replacements, []);
  f.clock.advance(180000);
  assert.equal(requests.length, 2);
  requests[1].resolve(reply('<html>Camera UI</html>'));
  await tick();
  assertCleanReload(f);
  assert.equal(requests.filter(r => r.options.method === 'POST').length, 1);
});

test('camera still rebooting at zero is polled until the server responds, without repeating the POST', async () => {
  const f = fixture();
  let posts = 0, probes = 0;
  f.ctx.fetch = async (url, options) => {
    if (options.method === 'POST') { posts++; return reply('ok.'); }
    probes++;
    if (probes === 1) throw Error('camera rebooting');
    return reply('<html>Camera UI</html>');
  };
  const {form} = prepareUpload(f);
  await form.emit('submit');
  f.clock.advance(180000);
  await tick();
  assert.deepEqual(f.replacements, []);
  assert.equal(f.nodes.find(n => n.className === 'update-countdown').hidden, true);
  assert.ok(f.nodes.some(n => n.textContent.includes('Checking again in 5 s')));
  f.clock.advance(5000);
  await tick();
  assertCleanReload(f);
  assert.equal(posts, 1);
  assert.equal(probes, 2);
  assert.equal(f.clock.tasks.size, 0);
});

test('the reported 404 counts as server availability and triggers explicit reload without query parameters', async () => {
  const f = fixture(), probes = [];
  let posts = 0, bodyRead = false;
  f.ctx.fetch = async (url, options) => {
    if (options.method === 'POST') { posts++; return reply('ok.'); }
    probes.push({url, options});
    return {ok:false, status:404, text:async () => {
      bodyRead = true;
      return '<HTML><HEAD><TITLE>404 Not Found</TITLE></HEAD><BODY>File not found.</BODY></HTML>';
    }};
  };
  const {form} = prepareUpload(f);
  await form.emit('submit');
  f.clock.advance(180000);
  await tick();
  assert.equal(probes.length, 1);
  assert.equal(probes[0].url, '/');
  assert.equal(probes[0].options.cache, 'no-store');
  assert.equal(probes[0].options.signal.aborted, true, 'release unused response body');
  assert.equal(bodyRead, false, 'headers are enough; do not block waiting for an error body');
  assertCleanReload(f);
  assert.equal(posts, 1);
  assert.equal(f.clock.tasks.size, 0);
});

test('temporary HTTP 503 keeps waiting and the manual recovery link also performs an explicit reload', async () => {
  const f = fixture();
  f.ctx.fetch = async (url, options) => options.method === 'POST'
    ? reply('ok.') : {ok:false, status:503};
  const {form} = prepareUpload(f);
  await form.emit('submit');
  f.clock.advance(180000);
  await tick();
  assert.equal(f.reloads.length, 0);
  const link = f.nodes.find(n => n.tag === 'a' && n.children.some(c => c.textContent === 'Open camera page'));
  assert.equal(link.hidden, false);
  assert.equal(link.attrs.href, '/');
  let prevented = false;
  link.emit('click', {preventDefault() { prevented = true; }});
  assert.equal(prevented, true);
  assertCleanReload(f);
  f.run('stopResources()');
});

test('a stalled availability probe times out without overlapping probes and is cancelled on page close', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = (url, options) => options.method === 'POST'
    ? Promise.resolve(reply('ok.')) : pendingFetch(requests)(url, options);
  const {form} = prepareUpload(f);
  await form.emit('submit');
  f.clock.advance(180000);
  assert.equal(requests.length, 1);
  f.clock.advance(10000);
  await tick();
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(requests.length, 1);
  f.clock.advance(5000);
  assert.equal(requests.length, 2);
  f.run('stopResources()');
  await tick();
  assert.equal(requests[1].options.signal.aborted, true);
  assert.equal(f.clock.tasks.size, 0);
});

test('upload aborts a pending header read without displaying a false offline status', async () => {
  const f = fixture(), requests = [];
  f.ctx.fetch = pendingFetch(requests);
  f.fixed.statText.textContent = 'before upload';
  f.run('setAuth("test", "synthetic"); globalThis.headerRead=refreshHeader()');
  const {form} = prepareUpload(f);
  const uploading = form.emit('submit');
  await tick();
  await f.ctx.headerRead;
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(f.fixed.statText.textContent, 'before upload');
  requests[1].resolve(reply('ok.'));
  await uploading;
  f.run('stopResources()');
  assert.equal(f.clock.tasks.size, 0);
});
