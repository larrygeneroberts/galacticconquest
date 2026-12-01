async function check(name, run) { await run(); console.log(`PASS: ${name}`); }
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../src/galactic_conquest/web_static/app.js', import.meta.url), 'utf8');
new vm.Script(source);
const prefix = source.slice(0, source.indexOf('$("#new-game-form input[name=players]").addEventListener'));

function browser() {
  const nodes = new Map();
  const node = () => ({value: '', dataset: {}, options: [], children: [], style: {},
    classList: {add() {}, remove() {}},
    replaceChildren(...children) { this.children = [...children]; this.options = [...children]; this.value = children[0]?.value || ''; },
    add(child) { this.options.push(child); }, append(child) { this.children.push(child); },
  });
  const storage = () => { const data = new Map(); return {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, String(value)), removeItem: key => data.delete(key),
  }; };
  const sandbox = {window: {}, URLSearchParams, URL, Date,
    document: {querySelector(key) { if (!nodes.has(key)) nodes.set(key, node()); return nodes.get(key); }, createElement: node},
    Option: function(text, value) { this.textContent = text; this.value = value; },
    localStorage: storage(), sessionStorage: storage(),
  };
  vm.createContext(sandbox);
  vm.runInContext(prefix, sandbox);
  vm.runInContext('renderMap=fillEmpire=fillPlanetList=fillFleetList=fillTicker=fillOrders=syncMapPlanetSelection=()=>{};', sandbox);
  sandbox.stateInput = {name: 'Friday', playMode: 'multiple_devices', status: 'lobby',
    viewerPlayerId: null, activePlayerId: null, players: [
      {id: 0, name: 'Alice', team: 0, ready: true}, {id: 1, name: 'Bob', team: 1, ready: false}],
    settings: {}, reports: [], achievements: [], chat: [], planets: [], fleets: [], turn: 1};
  return {sandbox, el: key => sandbox.document.querySelector(key), run: code => vm.runInContext(code, sandbox)};
}

await check('saving a seat replaces the form with a durable confirmation', () => {
  const b = browser();
  b.run('render(stateInput)');
  assert.equal(b.el('#player-name-form').hidden, false);
  b.sandbox.stateInput.viewerPlayerId = 0;
  b.run('render(stateInput)');
  assert.equal(b.el('#player-name-form').hidden, true);
  assert.match(b.el('#seat-confirmation').textContent, /Alice.*Seat 1/);
  b.run('render(stateInput)');
  assert.equal(b.el('#player-name-form').hidden, true);
});

await check('private rejoin fragments restore the seat and are removed from the URL', async () => {
  const b = browser();
  const code = 'a'.repeat(32);
  b.sandbox.location = {hash: `#game=${code}&player=1&seat=private-seat-token`, pathname: '/', search: ''};
  let cleanUrl, loaded;
  b.sandbox.history = {replaceState: (...args) => { cleanUrl = args[2]; }};
  b.sandbox.apiMock = async () => ({requiresAccessCode: false});
  b.sandbox.loadedMock = async value => { loaded = value; };
  b.run('api=apiMock; loadGame=loadedMock;');
  b.run(source.slice(source.indexOf('async function initialize()'), source.lastIndexOf('\ninitialize();')));
  await b.run('initialize()');
  assert.equal(b.sandbox.sessionStorage.getItem(`gc-seat-${code}`), '1');
  assert.equal(b.sandbox.sessionStorage.getItem(`gc-seat-token-${code}`), 'private-seat-token');
  assert.equal(loaded, code);
  assert.equal(cleanUrl, '/');
});

await check('turn notifications are opt-in and emitted once per turn', () => {
  const b = browser();
  const alerts = [];
  b.sandbox.Notification = function(title, options) { alerts.push({title, ...options}); };
  b.sandbox.Notification.permission = 'granted';
  b.sandbox.window.Notification = b.sandbox.Notification;
  Object.assign(b.sandbox.stateInput, {viewerPlayerId: 0, activePlayerId: 0, status: 'playing'});
  b.sandbox.localStorage.setItem('gc-turn-notifications', 'on');
  b.run('gameCode="room"; state=stateInput; renderEngagement(); renderEngagement();');
  assert.equal(alerts.length, 1);
  assert.match(b.sandbox.document.title, /Your turn/);
  b.sandbox.stateInput.activePlayerId = 1;
  b.run('renderEngagement()');
  assert.equal(alerts.length, 1);
});

await check('allied fleets remain visible without showing opposing fleets', () => {
  const b = browser();
  b.sandbox.input = {status: 'playing', playMode: 'multiple_devices', viewerPlayerId: 0, activePlayerId: 2,
    players: [{id: 0, team: 0}, {id: 1, team: 0}, {id: 2, team: 2}],
    planets: [], fleets: [{ownerId: 0, progress: 0}, {ownerId: 1, progress: .5}, {ownerId: 2, progress: .5}]};
  assert.equal(b.run('fleetsVisibleToCurrentPlayer(input)').length, 2);
});

await check('ownership replay preserves selected frame across polling', () => {
  const b = browser();
  const replayCode = source.slice(source.indexOf('function drawReplay()'), source.indexOf('$("#replay-round").addEventListener'));
  b.run(replayCode);
  const maps = [];
  b.sandbox.saveMap = planets => maps.push(planets);
  b.run('renderMap=saveMap; gameCode="room";');
  Object.assign(b.sandbox.stateInput, {status: 'finished', viewerPlayerId: 0,
    finalScores: [{name: 'Alice', value: 100}],
    planets: [{label: 'Q', ownerId: 1}], replay: [{round: 1, planets: [{label: 'Q', ownerId: 0}]}]});
  b.el('#replay-round').dataset.active = 'room';
  b.el('#replay-round').value = '0';
  b.run('state=stateInput; renderEngagement(); renderEngagement();');
  assert.equal(maps.length, 2);
  assert.equal(maps[1][0].ownerId, 0);
  assert.match(b.el('#replay-label').textContent, /round 1/);
});

await check('notification opt-in keeps background polling active', async () => {
  const b = browser();
  b.sandbox.document.hidden = true;
  let polls = 0, interval;
  b.sandbox.apiMock = async path => path === '/api/games/join' ? {code: 'a'.repeat(32)} : (polls++, b.sandbox.stateInput);
  b.sandbox.setInterval = callback => { interval = callback; return 1; };
  b.sandbox.clearInterval = () => {};
  b.run('api=apiMock; render=()=>{};');
  await b.run('loadGame("Friday")');
  assert.equal(polls, 1);
  await interval();
  assert.equal(polls, 1);
  b.sandbox.localStorage.setItem('gc-turn-notifications', 'on');
  await interval();
  assert.equal(polls, 2);
});

await check('rename fields are available to the player and preserve edits while polling', () => {
  const b = browser();
  b.run('state=stateInput; renderEngagement()');
  assert.equal(b.el('#rename-panel').hidden, true);
  b.sandbox.stateInput.viewerPlayerId = 0;
  b.run('renderEngagement()');
  assert.equal(b.el('#rename-panel').hidden, false);
  assert.equal(b.el('#rename-name').value, 'Alice');
  b.el('#rename-name').value = 'Typing new name';
  b.run('renderEngagement()');
  assert.equal(b.el('#rename-name').value, 'Typing new name');
});

await check('failed game switch preserves the current room and unsaved lobby input', async () => {
  const b = browser();
  b.sandbox.apiMock = async path => {
    if (path === '/api/games/join') return {code: 'b'.repeat(32)};
    throw new Error('Room expired');
  };
  b.run('api=apiMock; gameCode="original-room";');
  b.el('#player-name').value = 'Draft name';
  await assert.rejects(b.run('loadGame("New room")'), /Room expired/);
  assert.equal(b.run('gameCode'), 'original-room');
  assert.equal(b.el('#player-name').value, 'Draft name');
});

await check('shared-screen private rejoin links restore host credentials', async () => {
  const b = browser();
  const code = 'a'.repeat(32), host = 'h'.repeat(32);
  b.sandbox.location = {hash: `#game=${code}&host=${host}`, pathname: '/', search: ''};
  b.sandbox.history = {replaceState() {}};
  b.sandbox.apiMock = async () => ({requiresAccessCode: false});
  b.sandbox.loadedMock = async () => {};
  b.run('api=apiMock; loadGame=loadedMock;');
  b.run(source.slice(source.indexOf('async function initialize()'), source.lastIndexOf('\ninitialize();')));
  await b.run('initialize()');
  assert.equal(b.sandbox.sessionStorage.getItem(`gc-host-${code}`), host);
  Object.assign(b.sandbox.stateInput, {playMode: 'shared_screen', isHost: true, viewerPlayerId: 0});
  b.run('state=stateInput; renderEngagement()');
  assert.equal(b.el('#copy-rejoin').disabled, false);
  assert.equal(b.el('#delete-game').hidden, false);
});

await check('API requests send the stored host token for pass-and-play', async () => {
  const b = browser();
  const code = 'a'.repeat(32), host = 'h'.repeat(32);
  b.sandbox.Headers = Headers;
  let received;
  b.sandbox.fetch = async (_path, options) => { received = options.headers; return {status:200, ok:true, json:async()=>({})}; };
  b.sandbox.sessionStorage.setItem(`gc-host-${code}`, host);
  b.run(`gameCode=${JSON.stringify(code)};`);
  await b.run('api("/api/game")');
  assert.equal(received.get('X-Host-Token'), host);
  assert.equal(received.get('X-Game-Code'), code);
});
