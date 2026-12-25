const test=require('node:test'),assert=require('node:assert/strict');
const S=require('../static/scene_builder.js'),G=require('../static/production_geometry.js');
const actor=(id,x,y)=>({id,kind:'character',x,y,width:.5,depth:.35,height:1.7,angle:90});
test('coverage retains original stage and recommends both actors',()=>{
  const stage=G.newShot();stage.objects=[actor('a',5,3),actor('b',7,3)];stage.axis=['a','b'];
  const snapshot=JSON.stringify(stage),suggestions=S.coverage(stage,G,'a');
  assert.equal(JSON.stringify(stage),snapshot);
  assert.ok(suggestions.length>=5);
  assert.ok(suggestions.some(x=>x.id==='reverse'));
  for(const c of suggestions){assert.ok(c.camera.x>=0&&c.camera.x<=stage.room.width);assert.ok(c.camera.y>=3||Math.abs(c.camera.y-3)<1e-8);assert.ok(Number.isFinite(c.camera.pitch));}
});
test('occlusion respects segment, height and rotation',()=>{
  const c={x:0,y:2,height:1.5},target={x:8,y:2,height:1.5},wall={x:4,y:2,width:.2,depth:4,height:3,angle:90};
  assert.equal(S.blocked(c,target,wall),true);
  assert.equal(S.blocked(c,target,{...wall,height:.5}),false);
  assert.equal(S.blocked(c,target,{...wall,x:9}),false);
  assert.equal(S.blocked(c,target,{...wall,y:4.5}),false);
});
test('GLB dimensions keep units within limits and report constraints',()=>{
  assert.deepEqual(S.fittedSize([6,3,4]),{width:6,height:3,depth:4,adjusted:false});
  assert.deepEqual(S.fittedSize([40,10,20]),{width:20,height:5,depth:10,adjusted:true});
  assert.equal(S.fittedSize([NaN,1,2]),null);
  assert.equal(S.fittedSize([.01,1,2]).adjusted,true);
});
test('coverage works without actors and flags missing subjects',()=>{
  const suggestions=S.coverage(G.newShot(),G,'camera');
  assert.ok(suggestions.length>=1);
  assert.ok(suggestions.every(x=>x.warning.includes('尚无演员')));
});
