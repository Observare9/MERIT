/* MERIT Travel. This file accepts plain data only. No providers, network or UI dependencies. */
(() => {
  'use strict';

  const KEY = 'merit.travel.workspace.v1';
  const IMPORTED = 'Imported-checkpoint';
  const seed = window.MERIT_SEED || {};
  const now = () => new Date().toISOString();
  const clone = data => JSON.parse(JSON.stringify(data));
  const size = text => [...text].length;
  const hex = bytes => Array.from(bytes, n => n.toString(16).padStart(2, '0')).join('');
  const newId = () => hex(window.crypto.getRandomValues(new Uint8Array(16)));
  const check = (ok, message = 'Invalid journal bundle. Nothing was saved.') => {
    if (!ok) throw Error(message);
  };
  const empty = () => ({
    format:'merit-journal', version:1, project:'Travel', runs:[], events:[], documents:[]
  });

  // One atomic storage key, containing only journal data and a local demo pointer.
  let storage, raw = null, demo = null, db = empty();
  try {
    storage = window.localStorage;
    raw = storage.getItem(KEY);
    if (raw === null) {
      const probe = KEY + '.check';
      storage.setItem(probe, '1');
      storage.removeItem(probe);
    }
  } catch {
    storage = null;
  }
  const warning = 'Browser storage is unavailable. Your changes last only in this tab. Export a backup before closing.';
  const secret = /-----BEGIN [A-Z ]*PRIVATE KEY|(?:sk-|ghp_|github_pat_|gh[ours]_|xox[baprs]-|AIza|AKIA)[\p{L}\p{N}_-]{12,}|S[UAO][A-Z2-7]{54,}|bearer\s+\S+|(?:api[_-]?key|password|token)\s*[:=]\s*\S+|:\/\/[^\s/:]+:[^\s/]+@|[?&](?:access_token|signature|sig|key)=[^\s&]+/iu;
  function text(value, max = 4000) {
    check(typeof value === 'string' && value.trim() && value.length <= max * 2 && size(value) <= max,
      'Enter nonempty text up to ' + max + ' characters.');
    check(!/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\ud800-\udfff]/u.test(value) && !secret.test(value),
      'Possible credential or control character. Remove it before saving.');
    return value;
  }
  function id(value) {
    check(/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(text(value,80)),
      'Use a short label with letters, digits, dots, underscores or dashes.');
    return value;
  }
  async function documentId(title, body) {
    check(window.crypto?.subtle,'Document storage requires Web Crypto. Open this file in a current browser.');
    const bytes = new TextEncoder().encode(text(title,140) + '\0' + text(body,250000));
    return hex(new Uint8Array(await window.crypto.subtle.digest('SHA-256',bytes)));
  }
  function keys(obj, fields) {
    check(obj && typeof obj === 'object' && !Array.isArray(obj) &&
      Object.keys(obj).sort().join(' ') === fields.split(' ').sort().join(' ') &&
      fields.split(' ').every(key => Object.hasOwn(obj,key)));
  }
  function stamp(s) {
    check(typeof s === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/.test(s) &&
      !s.startsWith('0000') && Number.isFinite(Date.parse(s)) && new Date(s).toISOString() === s);
  }
  function receiptActor(e) {
    return e.kind === 'checkpoint' ? IMPORTED : e.client;
  }
  async function validate(bundle) {
    keys(bundle,'format version project runs events documents');
    check(bundle.format === 'merit-journal' && bundle.version === 1);
    text(bundle.project,100);
    check([bundle.runs,bundle.events,bundle.documents].every(Array.isArray));
    const runs = new Map(), prior = new Map(), receipts = new Set(), docs = new Set();
    for (const r of bundle.runs) {
      keys(r,'id title created origin');
      check(!runs.has(id(r.id)));
      runs.set(r.id,[]);
      text(r.title,140); text(r.origin,100); stamp(r.created);
    }
    let last = 0;
    for (const e of bundle.events) {
      keys(e,'seq run client request_id kind body thread source created');
      check(Number.isSafeInteger(e.seq) && e.seq > last);
      last = e.seq;
      check(runs.has(id(e.run)));
      stamp(e.created); id(e.client); id(e.request_id); text(e.body);
      if (e.thread !== '') id(e.thread);
      if (e.kind === 'checkpoint') check(e.client === 'operator' && e.source !== null);
      else check(e.kind === 'note' && e.client !== 'operator');
      const actor = receiptActor(e);
      if (e.source !== null) check(actor === IMPORTED && prior.get(e.source) === e.run);
      const receipt = JSON.stringify([e.run,actor,e.request_id]);
      check(!receipts.has(receipt));
      receipts.add(receipt);
      if (e.kind === 'note') prior.set(e.seq,e.run);
      runs.get(e.run).push(e);
    }
    for (const d of bundle.documents) {
      keys(d,'id title body created');
      check(d.id === await documentId(d.title,d.body) && !docs.has(d.id));
      stamp(d.created);
      docs.add(d.id);
    }
    return runs;
  }
  function signature(events) {
    const pos = new Map(events.map((e,i) => [e.seq,i]));
    return JSON.stringify(events.map(e => [receiptActor(e),e.request_id,e.body,e.thread,e.created,pos.get(e.source)]));
  }
  function next(journal) {
    const seq = (journal.events.at(-1)?.seq || 0) + 1;
    check(Number.isSafeInteger(seq),'This sequence is too large for a browser. Use the desktop app.');
    return seq;
  }
  async function merge(journal, bundle) {
    const grouped = await validate(bundle);
    const result = {runs:0,events:0,documents:0,skipped:0,untrusted_checkpoints:0,run_ids:[]};
    const existing = new Map(journal.runs.map(r => [r.id,r]));
    const byRun = new Map(journal.runs.map(r => [r.id,[]]));
    for (const e of journal.events) byRun.get(e.run).push(e);
    const added = new Set(), remap = new Map();
    for (const r of bundle.runs) {
      const local = existing.get(r.id);
      if (local) {
        const incoming = grouped.get(r.id);
        check(['title','created','origin'].every(k => local[k] === r[k]) &&
          signature(byRun.get(r.id).slice(0,incoming.length)) === signature(incoming),
          'An existing run differs from this backup. Nothing was changed.');
        result.skipped++;
      } else {
        journal.runs.push(r);
        added.add(r.id);
        result.run_ids.push(r.id);
        result.runs++;
      }
    }
    for (const e of bundle.events) {
      if (!added.has(e.run)) continue;
      const seq = next(journal);
      if (e.kind === 'checkpoint') result.untrusted_checkpoints++;
      journal.events.push({...e, client:receiptActor(e), kind:'note',seq,source:remap.get(e.source) ?? null});
      remap.set(e.seq,seq);
      result.events++;
    }
    const docs = new Set(journal.documents.map(d => d.id));
    for (const d of bundle.documents) {
      if (docs.has(d.id)) result.skipped++;
      else {journal.documents.push(d); result.documents++;}
    }
    return result;
  }

  function run(journal,rid) {
    const row = journal.runs.find(r => r.id === rid);
    check(row,'Run missing from this workspace.');
    return row;
  }
  function create(journal,title) {
    const rid = newId();
    journal.runs.push({id:rid,title:text(title,140),created:now(),origin:'Travel'});
    return rid;
  }
  function record(journal,rid,client,key,body,thread = '',source = null) {
    run(journal,rid); id(client); id(key); text(body);
    if (thread !== '') id(thread);
    const kind = source === null ? 'note' : 'checkpoint';
    if (kind === 'checkpoint') {
      check(client === 'operator' && journal.events.some(e => e.seq === source && e.run === rid && e.kind === 'note'),
        'Choose a source note from this run.');
    } else check(client !== 'operator','The operator label is reserved.');
    const old = journal.events.find(e => e.run === rid && e.request_id === key &&
      (e.client === client || ([IMPORTED,'operator'].includes(client) && receiptActor(e) === IMPORTED)));
    if (old) {
      check(old.client === client && old.body === body && old.thread === thread && old.source === source,
        'This request ID has already been used.');
      return old.seq;
    }
    const seq = next(journal);
    journal.events.push({seq,run:rid,client,request_id:key,body,kind,thread,source,created:now()});
    return seq;
  }
  function meta(d) {
    return {id:d.id,title:d.title,created:d.created,chars:size(d.body),kind:'document',
      citation:'Document ' + d.id.slice(0,16) + ' · ' + d.title};
  }
  const words = value => value.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  function search(journal, query, kind, answering = false) {
    let terms = [...new Set(words(text(query,answering ? 4000 : 140)))];
    check(terms.length,'Enter a search term.');
    if (answering) {
      const ignored = new Set('what when does is the of a an in it and or where how are do my me about please was can you find did on to for'.split(' '));
      const important = terms.filter(t => !ignored.has(t));
      terms = (important.length ? important : terms).slice(0,24);
    }
    const labels = new Map(journal.runs.map(r => [r.id,r.title]));
    const found = [];
    function score(item,row,title = '') {
      const tokens = new Set(words(row.body));
      const heading = new Set(words(title));
      const hits = terms.filter(t => tokens.has(t) || heading.has(t));
      if (!hits.length || (!answering && hits.length !== terms.length)) return;
      const first = row.body.matchAll(/[\p{L}\p{N}]+/gu);
      let offset = 0;
      for (const m of first) {
        if (hits.includes(m[0].toLowerCase())) {offset = Math.max(0,m.index-95); break;}
      }
      // Slice by Unicode code points so exported excerpts preserve valid UTF-8.
      const excerpt = Array.from(row.body.slice(offset).replace(/^[\uDC00-\uDFFF]/,'')).slice(0,420).join('');
      found.push({item:{...item,excerpt},score:hits.length*100 + hits.filter(t => heading.has(t)).length});
    }
    for (const e of journal.events) {
      if (e.kind !== (kind === 'note' ? 'note' : 'checkpoint')) continue;
      const title = labels.get(e.run);
      score({run:e.run,seq:e.seq,client:e.client,thread:e.thread,source:e.source,
        id:e.run+':'+e.seq,kind:e.kind,title,created:e.created,
        citation:(e.kind === 'checkpoint' ? 'Checkpoint' : 'Note')+' #'+e.seq+' · '+title},e);
    }
    if (kind === 'find') {
      for (const d of journal.documents) score({...meta(d),seq:null,run:null},d,d.title);
    }
    return found.sort((a,b) => b.score-a.score || b.item.created.localeCompare(a.item.created))
      .slice(0,kind === 'find' ? 30 : 12).map(x => x.item);
  }
  function answer(journal,data) {
    const {run:rid,request_id:key} = data;
    const question = text(data.question,3200).trim();
    check(id(key).length <= 70,'Request key too long.');
    const prior = journal.events.find(e => e.run === rid && e.client === 'Library' && e.request_id === key);
    if (prior) {
      check(journal.events.some(e => e.run === rid && e.client === 'You' && e.request_id === key &&
        e.body === question && e.seq+1 === prior.seq),'Conflicting lookup request.');
      return {seq:prior.seq};
    }
    const hits = search(journal,question,'find',true).slice(0,4);
    const body = hits.length ? 'Local keyword matches · Check the quoted sources for relevance.\n\n' +
      hits.map(h => h.citation + '\n“' + h.excerpt + '”').join('\n\n') :
      'No matching documents or checkpoints found. Try another keyword or add a source to your library.';
    record(journal,rid,'You',key,question,'library');
    return {seq:record(journal,rid,'Library',key,body,'offline-search')};
  }

  async function handle(path,data) {
    const [name,params] = path.split('?');
    const p = new URLSearchParams(params || '');
    const rid = p.get('id');
    const stored = storage ? storage.getItem(KEY) : null;
    if (stored !== raw || (raw !== null && db === null)) {
      if (stored === null) {
        db = empty(); demo = null;
      } else {
        const saved = JSON.parse(stored);
        await validate(saved.journal);
        db = saved.journal;
        demo = saved.demo;
      }
      raw = stored;
    }
    if (name === 'state') {
      const latest = new Map(db.events.map(e => [e.run,e]));
      const dates = r => latest.get(r.id)?.created || r.created;
      const runs = [...db.runs].reverse().sort((a,b) => dates(b).localeCompare(dates(a)))
        .map(({id,title,created}) => ({id,title,created,latest_seq:latest.get(id)?.seq ?? null}));
      return {runs,project:'Travel',skills:seed.skills || [],token:'',providers:[],profiles:[],
        desktop:false,documents:db.documents.length,version:'Travel',volatile:!storage,warning:storage ? '' : warning};
    }
    if (name === 'run') {
      const {id,title,created} = run(db,rid);
      return {run:{id,title,created},coverage:'Only saved entries are shown. Gaps are unknown.',
        events:db.events.filter(e => e.run === rid).map(({run,request_id,...rest}) => rest)};
    }
    if (name === 'library') return {documents:db.documents.map(meta).reverse().sort((a,b) => b.created.localeCompare(a.created))};
    if (name === 'document' && (rid || !data)) {
      const doc = db.documents.find(d => d.id === rid);
      check(doc,'Document missing from this workspace.');
      return {...meta(doc),body:doc.body};
    }
    if (name === 'find' || name === 'search')
      return {matches:search(db,p.get('q'),name === 'find' ? 'find' : p.get('raw') === '1' ? 'note' : 'checkpoint')};
    if (name === 'backup') return db;

    // Mutate a detached copy and commit only after all validation and persistence succeed.
    const journal = clone(db);
    let result, nextDemo = demo;
    switch(name) {
      case 'create':
        result = {run:create(journal,data.title)};
        break;
      case 'rename':
        run(journal,data.run).title = text(data.title,140);
        result = {run:data.run};
        break;
      case 'note':
        result = {seq:record(journal,data.run,data.client,data.request_id,data.text,data.thread)};
        break;
      case 'checkpoint':
        check(Number.isSafeInteger(data.source),'Choose a source note.');
        result = {seq:record(journal,data.run,'operator',data.request_id,data.text,'',data.source)};
        break;
      case 'document': {
        const {title,body} = data;
        const id = await documentId(title,body);
        const existing = journal.documents.find(d => d.id === id);
        const doc = existing || {title,body,id,created:now()};
        if (!existing) journal.documents.push(doc);
        result = {...meta(doc),duplicate:!!existing};
        break;
      }
      case 'restore':
        result = await merge(journal,data.bundle);
        break;
      case 'answer':
        result = answer(journal,data);
        break;
      case 'demo':
        if (!journal.runs.some(r => r.id === demo)) {
          nextDemo = create(journal,'pstack · Is it worth adopting?');
          for (const [client,thread,body] of seed.example || [])
            record(journal,nextDemo,client,newId(),body,thread);
        }
        result = {run:nextDemo};
        break;
      default:
        throw Error('This action requires the desktop workspace.');
    }
    if (storage) {
      const serialized = JSON.stringify({journal,demo:nextDemo});
      check(storage.getItem(KEY) === raw,'The journal changed in another tab. Refresh and retry.');
      try {storage.setItem(KEY,serialized);}
      catch {throw Error('Storage is full or unavailable. Nothing was saved. Export a backup before continuing.');}
      raw = serialized;
    }
    db = journal;
    demo = nextDemo;
    return result;
  }

  if (raw !== null) db = null;
  // Serialize local writes, including asynchronous document hashing.
  let queue = Promise.resolve();
  window.portableApi = async function(path,data) {
    const payload = data == null ? undefined : clone(data);
    const call = async () => clone(await handle(path,payload));
    // Some file previews expose the Web Locks API but disallow access on opaque origins.
    const current = queue.then(async () => {
      let entered = false;
      try {
        const locks = window.navigator?.locks;
        if (locks) return await locks.request(KEY, () => {entered = true; return call();});
      } catch (err) {
        if (entered || err.name !== 'SecurityError') throw err;
      }
      return call();
    });
    queue = current.catch(() => {});
    return current;
  };
})();
