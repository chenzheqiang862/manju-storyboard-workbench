const test = require('node:test');
const assert = require('node:assert/strict');
const G = require('../static/production_geometry.js');

test('moving the camera changes projected positions and distances', () => {
  const c={x:3,y:6,tx:6,ty:3,height:1.5,pitch:0,lens:35,aspect:'16:9'};
  const point=[5,3,1.5], p=G.project(point,c,800,450);
  const moved=G.project(point,{...c,x:9},800,450);
  assert.ok(p && moved);
  assert.notEqual(p.x,moved.x);
  assert.notEqual(p.z,moved.z);
  assert.equal(G.project([2,7,1.5],c,800,450),null);
});

test('focal length, camera pitch and portrait ratio use perspective', () => {
  const c={x:0,y:0,tx:5,ty:0,height:1,pitch:0,lens:35,aspect:'16:9'};
  let p=G.project([5,1,1],c,800,450);
  let zoom=G.project([5,1,1],{...c,lens:85},800,450);
  assert.ok(zoom.x>p.x);
  assert.ok(G.basis({...c,lens:85}).hfov<G.basis(c).hfov);
  const tilt=G.project([5,0,1],{...c,pitch:15},800,450);
  assert.ok(tilt.y<225);
  assert.equal(G.basis({...c,aspect:'9:16'}).aspect,9/16);
  assert.ok(G.projectLine([-1,0,1],[3,0,1],c,800,450));
});

test('person-facing labels reflect camera position',()=>{
  const a={x:5,y:5,angle:0};
  assert.equal(G.facing({x:8,y:5},a),'正面');
  assert.equal(G.facing({x:2,y:5},a),'背面');
  assert.equal(G.facing({x:5,y:8},a),'侧面');
});

function layout(y,reverse=false){
  const r=G.newShot();r.sceneId='hall';r.transition='continuous';r.camera.y=y;
  r.objects=[{id:'one',assetId:'a',x:4,y:4},{id:'two',assetId:'b',x:8,y:4}];
  r.axis=reverse?['two','one']:['one','two'];return r;
}

test('axis check handles opposite camera sides, reversed axis IDs and context gaps',()=>{
  const a=layout(6),b=layout(2);assert.equal(G.axisReview(b,a).level,'warn');
  assert.equal(G.axisReview(layout(6,true),a).level,'ok');
  b.transition='reset';assert.equal(G.axisReview(b,a).level,'muted');
  b.transition='continuous';b.sample=true;assert.equal(G.axisReview(b,a).level,'muted');
});

test('continuity is evidence based and skips explicit scene/time jumps',()=>{
  const a=G.newShot(),b=G.newShot();a.states.hero={start:{},end:{wardrobe:'grey'}};b.states.hero={start:{wardrobe:'red'},end:{}};b.transition='continuous';
  const doc={assets:[{id:'hero',name:'Hero'}],shots:{a,b}}, flat=[{shot:{id:'a'},label:'E1'},{shot:{id:'b'},label:'E2'}];
  const findings=G.continuityReview(flat,doc);assert.equal(findings.length,1);assert.match(findings[0].text,/grey.*red/);
  b.transition='reset';assert.equal(G.continuityReview(flat,doc).length,0);
});

test('prompt preserves source dialogue and omits unadopted sample staging',()=>{
  const r=G.newShot();r.duration=4;r.sample=true;r.objects=[{id:'sample',name:'placeholder person',assetId:'',x:5,y:4,angle:0}];
  const sh={id:'s',shot_code:'01',dialogue_items:[{speaker:'A',text:'确切台词，别改！'}],subject_action:'开场',estimated_duration_sec:2,locked:true};
  const p=G.promptForShots([sh],{assets:[],shots:{s:r}});
  assert.match(p,/0—4 秒/);assert.match(p,/确切台词，别改！/);assert.match(p,/原分镜锁定/);assert.doesNotMatch(p,/placeholder person/);
});

test('cost totals include historic attempts, pending attempts excluded from waste rate',()=>{
  const a=G.newShot(),b=G.newShot();a.status='accepted';a.attempts=[{cost:2,result:'accepted'},{cost:1,result:'pending'}];b.attempts=[{cost:3,result:'rejected'}];
  const m=G.productionSummary([{shot:{id:'a'}}],{shots:{a,b}});
  assert.equal(m.cost,6);assert.equal(m.done,1);assert.equal(m.archivedCost,3);assert.equal(m.rejectRate,.5);assert.equal(m.attempts,3);
});

test('explicit yaw controls the view independently of target; roll rotates the projected image',()=>{const c={...G.newShot().camera,x:0,y:0,tx:0,ty:5,height:1.6,yaw:0,roll:0};const p=G.project([5,1,1.6],c,960,540);assert.ok(p.x>480);c.roll=90;const q=G.project([5,1,1.6],c,960,540);assert.ok(Math.abs(q.x-480)<1e-8);assert.ok(q.y>270);c.yaw=null;assert.ok(Math.abs(G.project([5,1,1.6],c,960,540).z-1)<1e-8);});
