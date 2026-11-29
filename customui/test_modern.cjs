// Exercise the real page's save handlers with a fake DOM and network.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const version = fs.readFileSync(__dirname + '/BUILD_VERSION', 'utf8').trim();
const html = fs.readFileSync(__dirname + '/build_modern/index.htm', 'utf8').replace('__BUILD_VERSION__', version);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
new vm.Script(script); // Includes boot code: syntax-check the complete script.
const fields = {};
const writes = [];
const messages = [];
const confirmations = [];
const context = vm.createContext({
  AbortController, DOMException,
  location: {search: '', hash: '', pathname: '/'}, history: {replaceState() {}},
  localStorage: {removeItem() {}, setItem() {throw Error('storage write');}},
  document: {getElementById: id => fields[id] || null},
  confirm: () => { confirmations.push(true); return true; }, writes, messages, console,
});
vm.runInContext(script.split('document.getElementById("refresh").onclick')[0], context);
vm.runInContext(`
  toast = (message) => messages.push(message);
  fireGet = async (endpoint, query) => { writes.push({endpoint, query}); return 'ok.'; };
  getVars = async () => ({});
  setAuth('test', 'synthetic-test-password');
`, context);

(async () => {
  assert.equal(vm.runInContext('webUiVersion("2.4.10.13")', context), `2.4.10.13 (${version})`);
  assert.equal(vm.runInContext('SECTIONS.some(s => s.id === "console")', context), false);
  fields.field_pwd = {value: ''};
  const saveMail = 'saveSchemaSection(SECTIONS.find(s => s.id === "mail"))';
  await vm.runInContext(saveMail, context);
  assert.equal(writes.length, 0, 'unknown password must block writes');
  fields.field_pwd.value = 'synthetic-test-password';
  await vm.runInContext(saveMail, context);
  assert.equal(writes.length, 1, 'explicit password can be saved');
  writes.length = 0;
  for (let i = 1; i <= 8; i++) {
    fields['u_user' + i] = {value: i === 1 ? 'test' : ''};
    fields['u_pwd' + i] = {value: ''};
    fields['u_pri' + i] = {value: '2'};
  }
  vm.runInContext('customSavers.usersSave()', context);
  assert.equal(writes.length, 0, 'named account without password must block writes');
  fields.u_pwd1.value = 'synthetic-test-password';
  vm.runInContext('customSavers.usersSave()', context);
  assert.equal(writes.length, 1);
  writes.length = 0;
  // Empty slots marked Administrator do not count. Reject demoting the last
  // named administrator before confirmation and before any network write.
  fields.u_pri1.value = '0';
  confirmations.length = 0;
  vm.runInContext('customSavers.usersSave()', context);
  assert.equal(writes.length, 0, 'last administrator cannot be demoted');
  assert.equal(confirmations.length, 0);
  fields.u_user1.value = '';
  vm.runInContext('customSavers.usersSave()', context);
  assert.equal(writes.length, 0, 'last administrator cannot be deleted');
  fields.u_user1.value = '   ';
  fields.u_pri1.value = '2';
  vm.runInContext('customSavers.usersSave()', context);
  assert.equal(writes.length, 0, 'whitespace-only account is not an administrator');
  // Permit transferring administration to another slot in the same save.
  fields.u_user1.value = 'test';
  fields.u_pwd1.value = 'synthetic-test-password';
  fields.u_pri1.value = '1';
  fields.u_user8.value = 'replacement';
  fields.u_pwd8.value = 'synthetic-test-password';
  fields.u_pri8.value = '2';
  vm.runInContext('customSavers.usersSave()', context);
  assert.equal(writes.length, 1, 'replacement administrator permits complete save');
  const accounts = new URLSearchParams(writes[0].query);
  assert.equal(accounts.get('pri1'), '1');
  assert.equal(accounts.get('pri8'), '2');
  assert.equal(accounts.get('user8'), 'replacement');
  writes.length = 0;
  fields.field_wifi_enable = {checked: true};
  fields.field_wifi_encrypt = {value: '4'};
  fields.field_wifi_wpa_psk = {value: ''};
  const saveWifi = 'customSavers.wifiSave(SECTIONS.find(s => s.id === "wifi"))';
  await vm.runInContext(saveWifi, context);
  assert.equal(writes.length, 0, 'unknown WPA password must block writes');
  fields.field_wifi_wpa_psk.value = 'synthetic-test-password';
  await vm.runInContext(saveWifi, context);
  assert.equal(writes.length, 1);
  writes.length = 0;
  fields.field_wifi_encrypt.value = '1';
  fields.field_wifi_defkey = {value: '0'};
  fields.field_wifi_key1 = {value: ''};
  await vm.runInContext(saveWifi, context);
  assert.equal(writes.length, 0, 'missing selected WEP key must block writes');
  vm.runInContext('clearAuth()', context);
  assert.equal(vm.runInContext('AUTH.pwd', context), '');
  console.log('PASS: page syntax, calendar version, memory-only auth, no console, password guards, last-administrator protection and valid administrator transfer.');
})().catch(error => { console.error(error); process.exitCode = 1; });
