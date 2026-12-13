#!/usr/bin/env node
/* Read the Med Reviewer Hub registry straight out of public/index.html and the data files.
   Usage: node site_registry.js <repo> [--banks NAME,NAME,...]
   Prints JSON: {subjects, categories, exams, dataFiles:{file:[constNames]}, banks:{NAME:[rows]}, footer, versions}
   - categories: {id:{subject,parent,fixed,title,desc,icon}} in file order (array `catOrder`)
   - exams: {id:{subject,category,title,short,desc,raw}} in file order (array `examOrder`) */
const fs = require('fs'), path = require('path'), vm = require('vm');
const repo = process.argv[2];
const want = (process.argv.indexOf('--banks') > 0) ? process.argv[process.argv.indexOf('--banks') + 1].split(',').filter(Boolean) : null;
const html = fs.readFileSync(path.join(repo, 'public/index.html'), 'utf8');

function objLiteral(name) {
  const i = html.indexOf('const ' + name + '={');
  if (i < 0) throw new Error('registry object not found: ' + name);
  let j = html.indexOf('{', i), depth = 0, inStr = null, k = j;
  for (; k < html.length; k++) {
    const c = html[k];
    if (inStr) { if (c === '\\') { k++; continue; } if (c === inStr) inStr = null; continue; }
    if (c === '"' || c === "'" || c === '`') { inStr = c; continue; }
    if (c === '/' && html[k + 1] === '*') { k = html.indexOf('*/', k + 2) + 1; continue; }
    if (c === '{') depth++;
    else if (c === '}') { depth--; if (depth === 0) break; }
  }
  return html.slice(j, k + 1);
}
const ctx = { rawBank: n => ({ __raw: n, map() { return this; } }), toQ: x => x };
vm.createContext(ctx);
const ev = s => vm.runInContext('(' + s + ')', ctx);
const subjects = ev(objLiteral('SUBJECTS'));
const categories = ev(objLiteral('CATEGORIES'));
const examsRaw = ev(objLiteral('EXAMS'));
const exams = {};
for (const [k, e] of Object.entries(examsRaw)) {
  exams[k] = { subject: e.subject, category: e.category, title: e.title, short: e.short, desc: e.desc, icon: e.icon,
               raw: e.data && e.data.__raw || null };
}
const cats = {};
for (const [k, c] of Object.entries(categories)) cats[k] = { subject: c.subject, parent: c.parent || null, fixed: !!c.fixed, title: c.title, desc: c.desc || '', icon: c.icon };

// data files and the consts they define
const dataFiles = {}, versions = {};
const re = /<script src="data\/([\w.-]+\.js)\?v=([\w-]+)"><\/script>/g;
let m;
while ((m = re.exec(html))) {
  versions[m[1]] = m[2];
  const src = fs.readFileSync(path.join(repo, 'public/data', m[1]), 'utf8');
  dataFiles[m[1]] = [...src.matchAll(/^const ([A-Z0-9_]+)\s*=/gm)].map(x => x[1]);
}
const banks = {};
if (want) {
  for (const [f, names] of Object.entries(dataFiles)) {
    const need = want.filter(n => names.includes(n));
    if (!need.length) continue;
    const c2 = { window: {} }; c2.window = c2; vm.createContext(c2);
    vm.runInContext(fs.readFileSync(path.join(repo, 'public/data', f), 'utf8') + ';this.__o={' + need.map(n => JSON.stringify(n) + ':' + n).join(',') + '}', c2);
    Object.assign(banks, c2.__o);
  }
}
const foot = (html.match(/Last updated: ([A-Z][a-z]{2} \d{1,2}, \d{4})/) || [])[1] || null;
console.log(JSON.stringify({ subjects, categories: cats, catOrder: Object.keys(categories), exams, examOrder: Object.keys(examsRaw),
  dataFiles, versions, banks, footer: foot }));
