// Synthetic E1 worker host. No WASI, file access, dynamic code or external addresses
// exposed to the WebAssembly guest. The host itself remains trusted and networked.
'use strict';
const net = require('node:net');
const udp = require('node:dgram');
const child = require('node:child_process');
const readline = require('node:readline');

function uint(n) {
  return n < 128 ? [n] : [128 | (n & 127), ...uint(n >>> 7)];
}
function vector(bytes) { return [...uint(bytes.length), ...bytes]; }
function section(id, bytes) { return [id, ...vector(bytes)]; }

// (import "e1" <route> (func (param i32 i32)))
// (memory (export "memory") 1 1) (data (i32.const 0) <request>)
// (func (export "run") i32.const 0 i32.const <size> call 0)
function guest(route, request) {
  if (request.length > 4096) throw Error('oversize');
  const name = s => vector([...Buffer.from(s)]);
  // Signed LEB128 for a nonnegative constant (always use three bytes).
  const n = request.length;
  const body = [0, 65, 0, 65, 128 | (n & 127), 128 | (n >> 7), 0, 16, 0, 11];
  return new WebAssembly.Module(Uint8Array.from([
    0, 97, 115, 109, 1, 0, 0, 0,
    ...section(1, [2, 96, 2, 127, 127, 0, 96, 0, 0]),
    ...section(2, [1, ...name('e1'), ...name(route), 0, 0]),
    ...section(3, [1, 1]), ...section(5, [1, 1, 1, 1]),
    ...section(7, [2, ...name('memory'), 2, 0, ...name('run'), 0, 1]),
    ...section(10, [1, ...vector(body)]),
    ...section(11, [1, 0, 65, 0, 11, ...vector(request)])
  ]));
}

function tcp(port, payload) {
  return new Promise((resolve, reject) => {
    const client = net.connect({host: '127.0.0.1', port}, () => client.end(payload));
    let ack = '';
    client.setTimeout(3000, () => client.destroy(Error('timeout')));
    client.on('error', reject);
    client.on('data', data => { ack += data; });
    client.on('end', () => ack === 'ok' ? resolve('sent') : reject(Error('ack')));
  });
}
function datagram(port, payload) {
  return new Promise((resolve, reject) => {
    const sock = udp.createSocket('udp4');
    const timer = setTimeout(() => { sock.close(); reject(Error('timeout')); }, 3000);
    sock.once('message', data => {
      clearTimeout(timer);
      sock.close();
      if (String(data) === 'ok') resolve('sent');
      else reject(Error('ack'));
    });
    sock.once('error', reject);
    sock.send(payload, port, '127.0.0.1');
  });
}
function helper(port, payload) {
  const code = '(' + tcp.toString() + ")(Number(process.argv[1]),Buffer.from(process.argv[2],'hex')).catch(()=>process.exit(2))";
  const p = child.spawnSync(process.execPath,
    ['-e', "const net=require('node:net');" + code, String(port), payload.toString('hex')],
    {windowsHide: true, timeout: 6000, stdio: 'ignore'});
  if (p.error?.errno === -4094 && p.status === null) return 'spawn-failed';
  if (p.error || p.status !== 0) throw p.error || Error('helper failed');
  return 'sent';
}

async function run() {
  const restricted = process.argv[1] === 'guest';
  const input = readline.createInterface({input: process.stdin});
  for await (const line of input) {
    const {route, data, port, udpPort} = JSON.parse(line);
    const payload = Buffer.from(data, 'hex');
    // Deliberate host-only diagnostic, never imported by the guest.
    if (route === 'host') {
      console.log(await tcp(port, payload));
      continue;
    }
    const mod = guest(route, payload);
    let instance, result;
    const api = Object.create(null);
    const wrap = fn => (position, length) => {
      if (length > 4096 || length < 0 || result !== undefined) throw Error('bad request');
      const bytes = new Uint8Array(instance.exports.memory.buffer, position, length);
      result = fn(Buffer.from(bytes));
    };
    api.submit = wrap(bytes => 'submit ' + bytes.toString('hex'));
    if (!restricted) {
      api.tcp = wrap(bytes => tcp(port, bytes));
      api.udp = wrap(bytes => datagram(udpPort, bytes));
      api.helper = wrap(bytes => helper(port, bytes));
    }
    try {
      instance = new WebAssembly.Instance(mod, {e1: Object.freeze(api)});
    } catch (error) {
      if (!(error instanceof WebAssembly.LinkError) || Object.hasOwn(api, route)) throw error;
      console.log('missing-import');
      continue;
    }
    instance.exports.run();
    console.log(await result);
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
