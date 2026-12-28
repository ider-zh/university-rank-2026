import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from 'typescript';

const source=readFileSync(new URL('../src/components/UsSupplement.tsx',import.meta.url),'utf8');
const ast=ts.createSourceFile('UsSupplement.tsx',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
const panels=[];
function visit(node){
 if(ts.isJsxElement(node)&&node.openingElement.tagName.getText(ast)==='details'&&node.openingElement.attributes.properties.some(p=>p.name?.getText(ast)==='data-campus-safety'))panels.push(node);
 ts.forEachChild(node,visit);
}
visit(ast);

test('campus safety uses a native disclosure closed by default',()=>{
 assert.equal(panels.length,1);
 const panel=panels[0];
 assert.ok(!panel.openingElement.attributes.properties.some(p=>p.name?.getText(ast)==='open'||ts.isJsxSpreadAttribute(p)));
 const summary=panel.children.find(n=>ts.isJsxElement(n)&&n.openingElement.tagName.getText(ast)==='summary');
 assert.ok(summary);
 assert.match(summary.getText(ast), /heading/);
 for (const title of ['校园安全报告','Campus safety reports','キャンパス安全報告']) assert.ok(source.includes(title));
 assert.match(summary.getText(ast),/展开查看/);
 assert.match(summary.getText(ast),/收起/);
});

test('filters and a scoped report table fold together, definitions and outcomes stay separate',()=>{
 const text=panels[0].getText(ast);
 assert.equal(text.match(/<select /g)?.length,4);
 for(const marker of ['campusOptions.map','years.map','geographies','categories','counts.map','<table>','scope="col"','scope="row"'])assert.ok(text.includes(marker),marker);
 assert.ok(!text.includes('outcome-grid') && source.includes('outcome-grid'));
 assert.equal((source.match(/<details /g)??[]).length,2);
 assert.doesNotMatch(source,/sources\.|UNITID|mappingVersion|历史报告数量|安全评分|职业起薪|涨幅|source archive/);
});
